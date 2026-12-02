from __future__ import annotations

import hashlib
import json
import os
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.esquemas import LoginSalida
from app.modelos import AuthMagicLink, RolUsuario, Usuario, UsuarioPasskey
from app.rutas.administracion import registrar_auditoria
from app.rutas.autenticacion import _serializar_usuario_con_permisos
from app.seguridad import crear_token_acceso, obtener_usuario_actual


enrutador = APIRouter(prefix="/api/auth", tags=["Acceso Propietario (Passkey / Magic Link)"])
ZONA_CARACAS = ZoneInfo("America/Caracas")
MAGIC_LINK_TTL_MINUTOS = 5

# Caché en memoria como fallback local (en Vercel Serverless se usa el challenge_token JWT firmado)
_CHALLENGES_MEMORIA: dict[str, tuple[bytes, datetime]] = {}


def _es_creator_email(email: str | None) -> bool:
    creator = configuracion.creator_email_efectivo
    if not creator or not email:
        return False
    return email.strip().lower() == creator


def _puede_gestionar_passkeys(usuario: Usuario) -> bool:
    return _es_creator_email(usuario.correo) or usuario.rol == RolUsuario.DIRECCION.value


def _rp_id_y_origin(request: Request | None = None) -> tuple[str, str]:
    """Devuelve (rp_id, rp_origin) desde env vars con fallback seguro para localhost / Preview."""
    rp_origin = configuracion.rp_origin_efectivo
    rp_id = configuracion.rp_id_efectivo
    if request is not None and not (os.getenv("RP_ORIGIN", "").strip() or configuracion.RP_ORIGIN.strip()):
        origin_hdr = (request.headers.get("origin") or "").strip().rstrip("/")
        if origin_hdr.startswith("http://") or origin_hdr.startswith("https://"):
            from urllib.parse import urlparse

            host = (urlparse(origin_hdr).hostname or "").strip()
            if host:
                rp_origin = origin_hdr
                if not (os.getenv("RP_ID", "").strip() or configuracion.RP_ID.strip()):
                    rp_id = host
    return rp_id, rp_origin


def _crear_challenge_token(challenge: bytes, purpose: str, usuario_id: int | None = None) -> str:
    b64 = bytes_to_base64url(challenge)
    exp = datetime.now(timezone.utc) + timedelta(minutes=5)
    payload: dict[str, Any] = {
        "ch": b64,
        "purpose": purpose,
        "exp": exp,
    }
    if usuario_id is not None:
        payload["uid"] = usuario_id
    token = jwt.encode(payload, configuracion.secreto_jwt_efectivo, algorithm=configuracion.ALGORITMO_JWT)
    clave_mem = f"{purpose}:{usuario_id or 'anon'}"
    _CHALLENGES_MEMORIA[clave_mem] = (challenge, exp)
    return token


def _extraer_challenge(
    challenge_token: str | None,
    purpose: str,
    usuario_id: int | None = None,
) -> bytes:
    if challenge_token:
        try:
            payload = jwt.decode(
                challenge_token,
                configuracion.secreto_jwt_efectivo,
                algorithms=[configuracion.ALGORITMO_JWT],
            )
            if payload.get("purpose") != purpose:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="El challenge WebAuthn no corresponde a esta operación.",
                )
            if usuario_id is not None and payload.get("uid") not in (None, usuario_id):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="El challenge WebAuthn pertenece a otro usuario.",
                )
            return base64url_to_bytes(str(payload["ch"]))
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="El reto biométrico (challenge) expiró o es inválido. Intenta nuevamente.",
            )

    clave_mem = f"{purpose}:{usuario_id or 'anon'}"
    item = _CHALLENGES_MEMORIA.pop(clave_mem, None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No hay un reto biométrico activo. Inicia el proceso nuevamente.",
        )
    challenge_bytes, exp = item
    if datetime.now(timezone.utc) > exp:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El reto biométrico expiró. Intenta nuevamente.",
        )
    return challenge_bytes


def resolver_usuario_creador_y_desbloquear(
    bd: Session,
    email: str,
    *,
    accion_auditoria: str,
    detalle_extra: dict[str, Any] | None = None,
    google_sub: str | None = None,
) -> Usuario:
    """
    Protección de Cuenta de Creador (`CREATOR_EMAIL`):
    - Garantiza rol DIRECCION, activo=True, tiene_acceso=True.
    - Reinicia intentos_fallidos=0, cuenta_bloqueada=False, omite debe_cambiar_clave.
    - Actualiza ultimo_acceso_en en America/Caracas y registra auditoría.
    """
    correo_norm = email.strip().lower()
    usuario = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(func.lower(Usuario.correo) == correo_norm)
        .first()
    )
    ahora_caracas = datetime.now(ZONA_CARACAS)

    if usuario is None:
        base_username = correo_norm.split("@")[0][:60] or "propietario"
        usuario = Usuario(
            nombre="Propietario MegaLaptop",
            usuario=base_username,
            correo=correo_norm,
            clave_hash=None,
            rol=RolUsuario.DIRECCION.value,
            modalidad="PRESENCIAL",
            tiene_acceso=True,
            activo=True,
            intentos_fallidos=0,
            cuenta_bloqueada=False,
            fecha_bloqueo=None,
            debe_cambiar_clave=False,
            google_sub=google_sub or None,
            ultimo_acceso_en=ahora_caracas,
        )
        bd.add(usuario)
        bd.flush()
    else:
        usuario.rol = RolUsuario.DIRECCION.value
        usuario.activo = True
        usuario.tiene_acceso = True
        usuario.intentos_fallidos = 0
        usuario.cuenta_bloqueada = False
        usuario.fecha_bloqueo = None
        usuario.debe_cambiar_clave = False
        if google_sub and not usuario.google_sub:
            usuario.google_sub = google_sub
        usuario.ultimo_acceso_en = ahora_caracas

    registrar_auditoria(
        bd,
        usuario,
        "SEGURIDAD",
        accion_auditoria,
        usuario.id,
        datos_anteriores={},
        datos_nuevos={
            "correo": correo_norm,
            "creator_account": True,
            "ultimo_acceso_en": ahora_caracas.isoformat(),
            **(detalle_extra or {}),
        },
    )
    return usuario


# =====================================================================
# 1. PASSKEY (WEBAUTHN: FaceID / Huella / Windows Hello)
# =====================================================================


class PasskeyRegisterOptionsEntrada(BaseModel):
    nombre_dispositivo: str = Field(default="", max_length=160)


class PasskeyRegisterVerifyEntrada(BaseModel):
    credential: dict[str, Any]
    nombre_dispositivo: str = Field(default="Dispositivo Passkey", max_length=160)
    challenge_token: str | None = None


class PasskeyLoginOptionsEntrada(BaseModel):
    email: str = Field(default="", max_length=180)


class PasskeyLoginVerifyEntrada(BaseModel):
    credential: dict[str, Any]
    challenge_token: str | None = None


@enrutador.post("/passkey/register/options")
def passkey_register_options(
    request: Request,
    _datos: PasskeyRegisterOptionsEntrada | None = None,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if not _puede_gestionar_passkeys(usuario_actual):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el propietario (CREATOR_EMAIL) o Dirección puede registrar dispositivos Passkey.",
        )

    rp_id, _rp_origin = _rp_id_y_origin(request)
    existentes = (
        bd.query(UsuarioPasskey)
        .filter(UsuarioPasskey.usuario_id == usuario_actual.id)
        .all()
    )
    exclude_creds: list[PublicKeyCredentialDescriptor] = []
    for pk in existentes:
        try:
            exclude_creds.append(
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(pk.credential_id))
            )
        except Exception:
            continue

    options = generate_registration_options(
        rp_id=rp_id,
        rp_name=configuracion.RP_NAME,
        user_id=str(usuario_actual.id).encode("utf-8"),
        user_name=usuario_actual.correo or usuario_actual.usuario or usuario_actual.nombre,
        user_display_name=usuario_actual.nombre,
        exclude_credentials=exclude_creds,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )

    challenge_token = _crear_challenge_token(
        options.challenge, purpose="passkey_reg", usuario_id=usuario_actual.id
    )
    payload = json.loads(options_to_json(options))
    payload["challenge_token"] = challenge_token
    return payload


@enrutador.post("/passkey/register/verify")
def passkey_register_verify(
    request: Request,
    datos: PasskeyRegisterVerifyEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if not _puede_gestionar_passkeys(usuario_actual):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el propietario (CREATOR_EMAIL) o Dirección puede registrar dispositivos Passkey.",
        )

    expected_challenge = _extraer_challenge(
        datos.challenge_token, purpose="passkey_reg", usuario_id=usuario_actual.id
    )
    rp_id, rp_origin = _rp_id_y_origin(request)

    try:
        verificacion = verify_registration_response(
            credential=datos.credential,
            expected_challenge=expected_challenge,
            expected_origin=rp_origin,
            expected_rp_id=rp_id,
            require_user_verification=False,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pudo verificar la credencial Passkey: {exc}",
        )

    cred_id_b64 = bytes_to_base64url(verificacion.credential_id)
    pub_key_b64 = bytes_to_base64url(verificacion.credential_public_key)

    ya_existe = (
        bd.query(UsuarioPasskey)
        .filter(UsuarioPasskey.credential_id == cred_id_b64)
        .first()
    )
    if ya_existe is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este dispositivo Passkey ya se encuentra registrado.",
        )

    nombre_disp = (datos.nombre_dispositivo or "").strip() or "Dispositivo Passkey"
    ahora_caracas = datetime.now(ZONA_CARACAS)
    nuevo = UsuarioPasskey(
        usuario_id=usuario_actual.id,
        credential_id=cred_id_b64,
        public_key=pub_key_b64,
        sign_count=int(getattr(verificacion, "sign_count", 0) or 0),
        nombre_dispositivo=nombre_disp,
        creado_en=ahora_caracas,
        ultimo_uso_en=None,
    )
    bd.add(nuevo)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "SEGURIDAD",
        "REGISTRAR_PASSKEY",
        nuevo.id,
        datos_anteriores={},
        datos_nuevos={"nombre_dispositivo": nombre_disp, "passkey_id": nuevo.id},
    )
    bd.commit()
    bd.refresh(nuevo)

    return {
        "id": nuevo.id,
        "nombre_dispositivo": nuevo.nombre_dispositivo,
        "sign_count": nuevo.sign_count,
        "creado_en": nuevo.creado_en.isoformat() if nuevo.creado_en else None,
        "ultimo_uso_en": nuevo.ultimo_uso_en.isoformat() if nuevo.ultimo_uso_en else None,
    }


@enrutador.get("/passkey/dispositivos")
def listar_dispositivos_passkey(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    if not _puede_gestionar_passkeys(usuario_actual):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el propietario (CREATOR_EMAIL) o Dirección puede consultar dispositivos Passkey.",
        )
    dispositivos = (
        bd.query(UsuarioPasskey)
        .filter(UsuarioPasskey.usuario_id == usuario_actual.id)
        .order_by(UsuarioPasskey.id.desc())
        .all()
    )
    return [
        {
            "id": d.id,
            "nombre_dispositivo": d.nombre_dispositivo,
            "sign_count": d.sign_count,
            "creado_en": d.creado_en.isoformat() if d.creado_en else None,
            "ultimo_uso_en": d.ultimo_uso_en.isoformat() if d.ultimo_uso_en else None,
        }
        for d in dispositivos
    ]


@enrutador.delete("/passkey/dispositivos/{dispositivo_id}")
def eliminar_dispositivo_passkey(
    dispositivo_id: int,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if not _puede_gestionar_passkeys(usuario_actual):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permisos para revocar dispositivos Passkey.",
        )
    dispositivo = (
        bd.query(UsuarioPasskey)
        .filter(
            UsuarioPasskey.id == dispositivo_id,
            UsuarioPasskey.usuario_id == usuario_actual.id,
        )
        .first()
    )
    if dispositivo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dispositivo Passkey no encontrado.",
        )
    nombre_prev = dispositivo.nombre_dispositivo
    bd.delete(dispositivo)
    registrar_auditoria(
        bd,
        usuario_actual,
        "SEGURIDAD",
        "REVOCAR_PASSKEY",
        dispositivo_id,
        datos_anteriores={"nombre_dispositivo": nombre_prev},
        datos_nuevos={"revocado": True},
    )
    bd.commit()
    return {"mensaje": f"Dispositivo '{nombre_prev}' revocado correctamente.", "id": dispositivo_id}


@enrutador.post("/passkey/login/options")
def passkey_login_options(
    request: Request,
    datos: PasskeyLoginOptionsEntrada | None = None,
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    rp_id, _rp_origin = _rp_id_y_origin(request)
    email = (datos.email if datos else "").strip().lower()

    allow_creds: list[PublicKeyCredentialDescriptor] = []
    if email:
        usr = bd.query(Usuario).filter(func.lower(Usuario.correo) == email).first()
        if usr is not None:
            for pk in bd.query(UsuarioPasskey).filter(UsuarioPasskey.usuario_id == usr.id).all():
                try:
                    allow_creds.append(
                        PublicKeyCredentialDescriptor(id=base64url_to_bytes(pk.credential_id))
                    )
                except Exception:
                    continue
    else:
        for pk in bd.query(UsuarioPasskey).all():
            try:
                allow_creds.append(
                    PublicKeyCredentialDescriptor(id=base64url_to_bytes(pk.credential_id))
                )
            except Exception:
                continue

    options = generate_authentication_options(
        rp_id=rp_id,
        allow_credentials=allow_creds if allow_creds else None,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    challenge_token = _crear_challenge_token(options.challenge, purpose="passkey_login")
    payload = json.loads(options_to_json(options))
    payload["challenge_token"] = challenge_token
    return payload


@enrutador.post("/passkey/login/verify", response_model=LoginSalida)
def passkey_login_verify(
    request: Request,
    datos: PasskeyLoginVerifyEntrada,
    bd: Session = Depends(obtener_bd),
) -> LoginSalida:
    expected_challenge = _extraer_challenge(datos.challenge_token, purpose="passkey_login")
    rp_id, rp_origin = _rp_id_y_origin(request)

    cred_id = str(datos.credential.get("id") or datos.credential.get("rawId") or "").strip()
    if not cred_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La credencial Passkey no incluye credential_id.",
        )

    passkey = (
        bd.query(UsuarioPasskey)
        .options(joinedload(UsuarioPasskey.usuario).joinedload(Usuario.sucursal))
        .filter(UsuarioPasskey.credential_id == cred_id)
        .first()
    )
    if passkey is None or passkey.usuario is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Dispositivo Passkey no reconocido o revocado.",
        )

    try:
        verificacion = verify_authentication_response(
            credential=datos.credential,
            expected_challenge=expected_challenge,
            expected_rp_id=rp_id,
            expected_origin=rp_origin,
            credential_public_key=base64url_to_bytes(passkey.public_key),
            credential_current_sign_count=int(passkey.sign_count or 0),
            require_user_verification=False,
        )
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firma biométrica Passkey inválida o rechazada.",
        )

    usuario = passkey.usuario
    ahora_caracas = datetime.now(ZONA_CARACAS)
    passkey.sign_count = int(getattr(verificacion, "new_sign_count", passkey.sign_count) or 0)
    passkey.ultimo_uso_en = ahora_caracas

    if _es_creator_email(usuario.correo):
        usuario = resolver_usuario_creador_y_desbloquear(
            bd,
            usuario.correo or "",
            accion_auditoria="LOGIN_PASSKEY",
            detalle_extra={
                "passkey_id": passkey.id,
                "nombre_dispositivo": passkey.nombre_dispositivo,
            },
        )
    else:
        if not usuario.activo or not usuario.tiene_acceso:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tu cuenta se encuentra inactiva o sin acceso al sistema.",
            )
        if usuario.cuenta_bloqueada:
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="Cuenta bloqueada. Contacta a Dirección o Administración.",
            )
        usuario.intentos_fallidos = 0
        usuario.ultimo_acceso_en = ahora_caracas
        registrar_auditoria(
            bd,
            usuario,
            "SEGURIDAD",
            "LOGIN_PASSKEY",
            usuario.id,
            datos_anteriores={},
            datos_nuevos={
                "passkey_id": passkey.id,
                "nombre_dispositivo": passkey.nombre_dispositivo,
                "ultimo_acceso_en": ahora_caracas.isoformat(),
            },
        )

    bd.commit()
    bd.refresh(usuario)

    token = crear_token_acceso(usuario)
    return LoginSalida(
        token=token,
        access_token=token,
        token_type="bearer",
        debe_cambiar_clave=bool(getattr(usuario, "debe_cambiar_clave", False)),
        usuario=_serializar_usuario_con_permisos(usuario),
    )


# =====================================================================
# 2. MAGIC LINK (Enlace Mágico de 1 Solo Uso, 5 min, solo CREATOR_EMAIL)
# =====================================================================


class MagicLinkSolicitarEntrada(BaseModel):
    email: str = Field(min_length=3, max_length=180)


class MagicLinkVerificarEntrada(BaseModel):
    token: str = Field(min_length=10, max_length=256)


def enviar_correo_magic_link(destinatario: str, enlace: str) -> bool:
    """Envía el enlace mágico mediante Resend (si RESEND_API_KEY) o SMTP (fallback)."""
    resend_key = (configuracion.RESEND_API_KEY or os.getenv("RESEND_API_KEY", "")).strip()
    remitente = (
        configuracion.EMAIL_FROM
        or os.getenv("EMAIL_FROM", "")
        or "MegaLaptop C.A. <no-reply@megalaptop-web.vercel.app>"
    ).strip()

    asunto = "Tu enlace mágico de acceso — MegaLaptop C.A."
    texto_plano = (
        "Hola,\n\n"
        "Has solicitado un enlace mágico de acceso sin contraseña para MegaLaptop C.A.\n\n"
        f"Enlace de un solo uso (válido por {MAGIC_LINK_TTL_MINUTOS} minutos):\n"
        f"{enlace}\n\n"
        "Si no solicitaste este acceso, puedes ignorar este mensaje."
    )
    html_cuerpo = (
        "<div style='font-family:Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;'>"
        "<h2 style='color:#152652;margin-bottom:8px;'>Acceso sin contraseña — MegaLaptop C.A.</h2>"
        f"<p style='color:#444;font-size:14px;'>Haz clic en el botón para iniciar sesión. "
        f"Este enlace es de <strong>un solo uso</strong> y vence en <strong>{MAGIC_LINK_TTL_MINUTOS} minutos</strong>.</p>"
        f"<p style='margin:24px 0;'><a href='{enlace}' "
        "style='background:#1F3673;color:#fff;padding:12px 22px;border-radius:10px;text-decoration:none;font-weight:bold;'>"
        "Entrar a MegaLaptop C.A.</a></p>"
        f"<p style='color:#777;font-size:12px;word-break:break-all;'>Enlace directo: {enlace}</p>"
        "</div>"
    )

    if resend_key:
        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {resend_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": remitente,
                    "to": [destinatario],
                    "subject": asunto,
                    "html": html_cuerpo,
                    "text": texto_plano,
                },
                timeout=10.0,
            )
            if 200 <= resp.status_code < 300:
                return True
        except Exception:
            pass

    smtp_host = (configuracion.SMTP_HOST or os.getenv("SMTP_HOST", "")).strip()
    smtp_user = (configuracion.SMTP_USER or os.getenv("SMTP_USER", "")).strip()
    smtp_pass = (
        configuracion.SMTP_PASS
        or configuracion.SMTP_PASSWORD
        or os.getenv("SMTP_PASS", "")
        or os.getenv("SMTP_PASSWORD", "")
    ).strip()
    smtp_port = int(os.getenv("SMTP_PORT", str(configuracion.SMTP_PORT or 587)) or "587")
    smtp_from = (configuracion.SMTP_FROM or os.getenv("SMTP_FROM", "") or smtp_user).strip()

    if smtp_host and smtp_user and smtp_pass:
        try:
            msg = EmailMessage()
            msg["Subject"] = asunto
            msg["From"] = smtp_from
            msg["To"] = destinatario
            msg.set_content(texto_plano)
            msg.add_alternative(html_cuerpo, subtype="html")
            with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as srv:
                srv.starttls()
                srv.login(smtp_user, smtp_pass)
                srv.send_message(msg)
            return True
        except Exception:
            return False

    return False


@enrutador.post("/magic-link/solicitar")
def solicitar_magic_link(
    datos: MagicLinkSolicitarEntrada,
    bd: Session = Depends(obtener_bd),
) -> dict[str, str]:
    """
    Responde siempre 200 OK con mensaje genérico para no exponer correos.
    Solo genera token y envía correo si `email.lower() == CREATOR_EMAIL.lower()`.
    """
    mensaje_generico = (
        "Si el correo está autorizado, recibirás un enlace de acceso en breve."
    )
    email_norm = datos.email.strip().lower()

    if not _es_creator_email(email_norm):
        return {"mensaje": mensaje_generico}

    token_plano = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token_plano.encode("utf-8")).hexdigest()
    ahora_utc = datetime.now(timezone.utc)
    expira_en = ahora_utc + timedelta(minutes=MAGIC_LINK_TTL_MINUTOS)

    registro = AuthMagicLink(
        email=email_norm,
        token_hash=token_hash,
        expira_en=expira_en,
        usado=False,
        creado_en=datetime.now(ZONA_CARACAS),
    )
    bd.add(registro)
    bd.commit()

    enlace = f"{configuracion.url_frontend_efectiva}/login/magic?token={token_plano}"
    enviar_correo_magic_link(email_norm, enlace)
    return {"mensaje": mensaje_generico}


@enrutador.post("/magic-link/verificar", response_model=LoginSalida)
def verificar_magic_link(
    datos: MagicLinkVerificarEntrada,
    bd: Session = Depends(obtener_bd),
) -> LoginSalida:
    token_limpio = datos.token.strip()
    token_hash = hashlib.sha256(token_limpio.encode("utf-8")).hexdigest()

    registro = (
        bd.query(AuthMagicLink)
        .filter(AuthMagicLink.token_hash == token_hash)
        .first()
    )
    if registro is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El enlace mágico es inválido o no existe.",
        )
    if registro.usado:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Este enlace mágico ya fue utilizado. Solicita uno nuevo.",
        )

    expira = registro.expira_en
    if expira.tzinfo is None:
        expira = expira.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expira:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="El enlace mágico ha expirado (validez de 5 minutos). Solicita uno nuevo.",
        )

    if not _es_creator_email(registro.email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El correo del enlace mágico ya no está autorizado como propietario.",
        )

    # Marcar como usado inmediatamente (1 solo uso)
    registro.usado = True

    usuario = resolver_usuario_creador_y_desbloquear(
        bd,
        registro.email,
        accion_auditoria="LOGIN_MAGIC_LINK",
        detalle_extra={"magic_link_id": registro.id},
    )
    bd.commit()
    bd.refresh(usuario)

    token = crear_token_acceso(usuario)
    return LoginSalida(
        token=token,
        access_token=token,
        token_type="bearer",
        debe_cambiar_clave=bool(getattr(usuario, "debe_cambiar_clave", False)),
        usuario=_serializar_usuario_con_permisos(usuario),
    )
