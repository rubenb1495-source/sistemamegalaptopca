from __future__ import annotations

import re
import secrets
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import CatalogoArticulo, RolUsuario, Usuario
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    Traslado,
    TrasladoDetalle,
)
from app.modelos_operaciones import EscanerSesion
from app.seguridad import obtener_usuario_actual, requerir_roles
from app.servicios.etiquetas_pdf import (
    generar_etiquetas_articulos_pdf,
    generar_etiquetas_pdf,
    generar_qr_svg,
)

enrutador = APIRouter(prefix="/api", tags=["Escáner QR y Etiquetas 50x30"])

ROLES_ETIQUETA_PDF = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.TECNICO.value,
    RolUsuario.ASESORA.value,
)


def _ahora_caracas_naive() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA)).replace(tzinfo=None)


def _r2(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _normalizar_serial(raw: str) -> str:
    return re.sub(r"\s+", "", (raw or "").strip()).upper()


def _extraer_serial_de_entrada(entrada: str) -> str:
    texto = (entrada or "").strip()
    if not texto:
        return ""
    m_qr = re.search(r"/q/(?:eq|comp)/([^/?#\s]+)", texto, flags=re.IGNORECASE)
    if m_qr:
        return _normalizar_serial(unquote(m_qr.group(1)))
    if "serial=" in texto.lower() or "sku=" in texto.lower():
        try:
            parsed = urlparse(texto)
            qs = parse_qs(parsed.query)
            for k, vals in qs.items():
                if k.lower() in ("serial", "sku") and vals and vals[0].strip():
                    return _normalizar_serial(vals[0])
        except Exception:
            pass
        m = re.search(r"(?:serial|sku)=([^&\s]+)", texto, flags=re.IGNORECASE)
        if m:
            return _normalizar_serial(m.group(1))
    return _normalizar_serial(texto)


def _datos_etiqueta_desde_equipo(eq: Equipo) -> dict[str, Any]:
    from app.utils.normalizador_specs import perfil_comercial_equipo

    perfil = perfil_comercial_equipo(eq)
    lote_txt = ""
    if getattr(eq, "compra", None) is not None:
        lote_txt = eq.compra.numero_compra or ""
    fecha_ing = ""
    if eq.fecha_recepcion:
        fecha_ing = eq.fecha_recepcion.isoformat()
    elif eq.creado_en:
        fecha_ing = eq.creado_en.date().isoformat()
    qr_url = f"{configuracion.url_frontend_efectiva}/escaner?serial={eq.serial}"
    return {
        "serial": eq.serial,
        "serial_provisional": bool(getattr(eq, "serial_provisional", False)),
        "especificaciones_verificadas": bool(getattr(eq, "especificaciones_verificadas", True)),
        "marca": perfil["marca"] or "",
        "modelo": perfil["modelo"] or (eq.modelo or "Equipo"),
        "procesador": perfil["procesador"] or "",
        "ram": perfil["ram"] or (eq.ram_detectada or ""),
        "ram_detectada": eq.ram_detectada or "",
        "disco": perfil["almacenamiento"] or (eq.disco_detectado or ""),
        "disco_detectado": eq.disco_detectado or "",
        "configuracion": eq.configuracion or "",
        "numero_compra": lote_txt,
        "lote": lote_txt,
        "fecha_recepcion": fecha_ing,
        "fecha_ingreso": fecha_ing,
        "incluye_cargador": True,
        "estado": eq.estado or "",
        "grado": eq.grado_estetico or "",
        "version_etiqueta": int(getattr(eq, "version_etiqueta", 1) or 1),
        "version": int(getattr(eq, "version_etiqueta", 1) or 1),
        "qr_contenido": qr_url,
    }


def _buscar_equipo_por_id_o_serial(bd: Session, id_o_serial: str) -> Equipo:
    raw = (id_o_serial or "").strip()
    q = bd.query(Equipo).options(joinedload(Equipo.compra), joinedload(Equipo.ubicacion))
    eq = None
    if raw.isdigit():
        eq = q.filter(Equipo.id == int(raw)).first()
    if eq is None:
        eq = q.filter(Equipo.serial == _normalizar_serial(raw)).first()
    if eq is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Equipo '{raw}' no encontrado.")
    return eq


@enrutador.get("/inventario/equipos/etiquetas-lote-pdf")
def obtener_etiquetas_pdf_en_serie(
    formato: Literal["termica", "carta"] = Query(default="termica"),
    tipo: Literal["auto", "recepcion", "final"] = Query(default="auto"),
    ids: str = Query(default=""),
    modelo: str = Query(default=""),
    compra_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    estado: str = Query(default=""),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(Equipo).options(joinedload(Equipo.compra), joinedload(Equipo.ubicacion))
    ids_lista = [int(x.strip()) for x in (ids or "").split(",") if x.strip().isdigit()]
    if ids_lista:
        q = q.filter(Equipo.id.in_(ids_lista))
    else:
        if modelo.strip():
            q = q.filter(Equipo.modelo.ilike(f"%{modelo.strip()}%"))
        if compra_id is not None:
            q = q.filter(Equipo.compra_id == compra_id)
        if sucursal_id is not None:
            q = q.filter(Equipo.ubicacion_id == sucursal_id)
        if estado.strip():
            q = q.filter(Equipo.estado == estado.strip().upper())
        else:
            q = q.filter(Equipo.estado.notin_([EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value]))

    equipos = q.order_by(Equipo.modelo.asc(), Equipo.serial.asc()).limit(500).all()
    if not equipos:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No se encontraron equipos para imprimir etiquetas.")

    ahora = _ahora_caracas_naive()
    for eq in equipos:
        if eq.etiqueta_impresa_en is not None:
            eq.version_etiqueta = int(eq.version_etiqueta or 1) + 1
        elif not eq.version_etiqueta:
            eq.version_etiqueta = 1
        eq.etiqueta_impresa_en = ahora
    bd.commit()

    pdf_bytes = generar_etiquetas_pdf([_datos_etiqueta_desde_equipo(eq) for eq in equipos], formato=formato, tipo=tipo)
    nombre_archivo = f"etiquetas-serie-{len(equipos)}uds-{tipo}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiquetas-Total": str(len(equipos)),
            "X-Etiqueta-Tipo": tipo,
        },
    )


@enrutador.get("/inventario/equipos/{id_o_serial}/etiqueta-pdf")
def obtener_etiqueta_pdf_equipo(
    id_o_serial: str,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    tipo: Literal["auto", "recepcion", "final"] = Query(default="auto"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    equipo = _buscar_equipo_por_id_o_serial(bd, id_o_serial)
    if equipo.etiqueta_impresa_en is not None:
        equipo.version_etiqueta = int(equipo.version_etiqueta or 1) + 1
    elif not equipo.version_etiqueta:
        equipo.version_etiqueta = 1
    equipo.etiqueta_impresa_en = _ahora_caracas_naive()
    bd.commit()
    bd.refresh(equipo)

    pdf_bytes = generar_etiquetas_pdf([_datos_etiqueta_desde_equipo(equipo)], formato=formato, tipo=tipo)
    nombre_archivo = f"etiqueta-{equipo.serial}-{tipo}-v{equipo.version_etiqueta}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{nombre_archivo}"',
            "X-Etiqueta-Version": str(equipo.version_etiqueta),
            "X-Etiqueta-Tipo": tipo,
        },
    )


@enrutador.get("/inventario/articulos/{id_o_sku}/etiqueta-pdf")
def obtener_etiqueta_pdf_articulo_sku(
    id_o_sku: str,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    copias: int = Query(default=1, ge=1, le=100),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera etiqueta(s) PDF (Code128 + QR por SKU) para un componente o accesorio."""
    clave = (id_o_sku or "").strip()
    art: CatalogoArticulo | None = None
    if clave.isdigit():
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == int(clave)).first()
    if art is None:
        art = (
            bd.query(CatalogoArticulo)
            .filter(func.upper(CatalogoArticulo.sku) == clave.upper())
            .first()
        )
    if art is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No se encontró el componente/accesorio '{clave}' en el catálogo.",
        )

    datos_art = {
        "sku": art.sku,
        "descripcion": art.descripcion,
        "tipo": art.tipo,
        "categoria": art.categoria or "General",
    }
    pdf_bytes = generar_etiquetas_articulos_pdf(
        [datos_art] * int(copias),
        formato=formato,
    )
    nombre_archivo = f"etiqueta-sku-{art.sku}-{formato}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{nombre_archivo}"'},
    )


@enrutador.get("/compras/{compra_id}/etiquetas-pdf")
def obtener_etiquetas_pdf_lote_compra(
    compra_id: int,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    tipo: Literal["auto", "recepcion", "final"] = Query(default="recepcion"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    compra = bd.query(Compra).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra no encontrada.")
    equipos = (
        bd.query(Equipo)
        .options(joinedload(Equipo.compra))
        .filter(Equipo.compra_id == compra.id)
        .order_by(Equipo.id.asc())
        .all()
    )
    if not equipos:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Esta compra aún no tiene equipos recibidos.")

    ahora = _ahora_caracas_naive()
    for eq in equipos:
        if eq.etiqueta_impresa_en is not None:
            eq.version_etiqueta = int(eq.version_etiqueta or 1) + 1
        elif not eq.version_etiqueta:
            eq.version_etiqueta = 1
        eq.etiqueta_impresa_en = ahora
    bd.commit()

    pdf_bytes = generar_etiquetas_pdf([_datos_etiqueta_desde_equipo(eq) for eq in equipos], formato=formato, tipo=tipo)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="etiquetas-{compra.numero_compra}-{tipo}-{formato}.pdf"',
            "X-Etiqueta-Tipo": tipo,
        },
    )


@enrutador.get("/logistica/traslados/{traslado_id}/etiquetas-pdf")
def obtener_etiquetas_pdf_nota_traslado(
    traslado_id: int,
    formato: Literal["termica", "carta"] = Query(default="termica"),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    traslado = (
        bd.query(Traslado)
        .options(
            joinedload(Traslado.detalles)
            .joinedload(TrasladoDetalle.equipo)
            .joinedload(Equipo.compra)
        )
        .filter(Traslado.id == traslado_id)
        .first()
    )
    if traslado is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nota de traslado no encontrada.")
    vistos: set[int] = set()
    equipos: list[Equipo] = []
    for det in traslado.detalles or []:
        if det.equipo is not None and det.equipo.id not in vistos:
            vistos.add(det.equipo.id)
            equipos.append(det.equipo)
    if not equipos:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Esta nota de traslado no contiene equipos con serial.")

    equipos.sort(key=lambda e: ((e.modelo or "").upper(), (e.serial or "").upper()))
    ahora = _ahora_caracas_naive()
    for eq in equipos:
        if eq.etiqueta_impresa_en is not None:
            eq.version_etiqueta = int(eq.version_etiqueta or 1) + 1
        elif not eq.version_etiqueta:
            eq.version_etiqueta = 1
        eq.etiqueta_impresa_en = ahora
    bd.commit()

    pdf_bytes = generar_etiquetas_pdf([_datos_etiqueta_desde_equipo(eq) for eq in equipos], formato=formato)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="etiquetas-{traslado.numero_traslado}-{formato}.pdf"',
            "X-Etiquetas-Total": str(len(equipos)),
        },
    )


# ---------------- Escáner QR Móvil -> Windows ----------------

def _construir_respuesta_serial_pos(bd: Session, serial_raw: str) -> dict[str, Any]:
    sn = _extraer_serial_de_entrada(serial_raw)
    if not sn:
        return {
            "encontrado": False,
            "tipo_item": "DESCONOCIDO",
            "serial": "",
            "sku": "",
            "listo_para_venta": False,
            "estado": "NO_ENCONTRADO",
            "motivo_bloqueo": "Código vacío o ilegible.",
            "equipo": None,
            "articulo": None,
        }
    eq = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion), joinedload(Equipo.articulo))
        .filter(func.upper(Equipo.serial) == sn)
        .first()
    )
    if eq is None:
        art = (
            bd.query(CatalogoArticulo)
            .filter(func.upper(CatalogoArticulo.sku) == sn)
            .first()
        )
        if art is not None:
            from app.rutas.tasas import obtener_fecha_hoy as _hoy_art
            from app.rutas.ventas import obtener_precio_y_costo_articulo as _precio_art

            stock_total = int(
                bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
                .filter(
                    MovimientoInventario.articulo_id == art.id,
                    MovimientoInventario.equipo_id.is_(None),
                )
                .scalar()
                or 0
            )
            precio_promo, _, _ = _precio_art(bd, art.id, _hoy_art())
            disponible = bool(art.activo) and stock_total > 0
            motivo_art = (
                ""
                if disponible
                else (
                    f"El {art.tipo.lower()} '{art.descripcion}' ({art.sku}) no tiene stock disponible en inventario."
                    if art.activo
                    else f"El artículo '{art.descripcion}' ({art.sku}) está inactivo en catálogo."
                )
            )
            return {
                "encontrado": True,
                "tipo_item": "ARTICULO",
                "serial": art.sku,
                "sku": art.sku,
                "listo_para_venta": disponible,
                "estado": "LISTO" if disponible else "SIN_STOCK",
                "motivo_bloqueo": motivo_art,
                "equipo": None,
                "articulo": {
                    "id": art.id,
                    "sku": art.sku,
                    "descripcion": art.descripcion,
                    "tipo": art.tipo,
                    "categoria": art.categoria or "General",
                    "precio_promo_usd": float(_r2(precio_promo)),
                    "stock_total": stock_total,
                },
            }

        return {
            "encontrado": False,
            "tipo_item": "DESCONOCIDO",
            "serial": sn,
            "sku": "",
            "listo_para_venta": False,
            "estado": "NO_ENCONTRADO",
            "motivo_bloqueo": f"El código '{sn}' no existe como serial de equipo ni como SKU de componente/accesorio.",
            "equipo": None,
            "articulo": None,
        }
    estado = (eq.estado or "").upper()
    listo = estado == EstadoEquipo.LISTO.value
    motivo_bloqueo = ""
    if estado == EstadoEquipo.VENDIDO.value:
        motivo_bloqueo = f"El equipo {eq.serial} ya figura como VENDIDO."
    elif estado != EstadoEquipo.LISTO.value:
        motivo_bloqueo = f"El equipo {eq.serial} está en estado '{estado}' y NO está listo para venta."

    return {
        "encontrado": True,
        "tipo_item": "EQUIPO",
        "serial": eq.serial,
        "sku": "",
        "listo_para_venta": listo,
        "estado": estado,
        "motivo_bloqueo": motivo_bloqueo,
        "articulo": None,
        "equipo": {
            "id": eq.id,
            "serial": eq.serial,
            "modelo": eq.modelo or "",
            "configuracion": eq.configuracion or "",
            "ram_detectada": eq.ram_detectada or "",
            "disco_detectado": eq.disco_detectado or "",
            "categoria": eq.categoria or "",
            "articulo_id": eq.articulo_id,
            "ubicacion_id": eq.ubicacion_id,
            "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "",
            "estado": estado,
            "precio_promo_usd": float(_r2(eq.precio_promo_usd)),
        },
    }


@enrutador.get("/ventas/buscar-serial/{serial_o_qr:path}")
def buscar_serial_para_venta_pos(
    serial_o_qr: str,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _construir_respuesta_serial_pos(bd, serial_o_qr)


def _obtener_o_crear_sesion_escaner(
    bd: Session, usuario_actual: Usuario, regenerar: bool = False
) -> dict[str, Any]:
    sesion: EscanerSesion | None = None
    if not regenerar:
        sesion = (
            bd.query(EscanerSesion)
            .filter(EscanerSesion.usuario_id == usuario_actual.id)
            .order_by(EscanerSesion.id.desc())
            .first()
        )
    if sesion is None:
        codigo = f"SCN-{secrets.token_hex(3).upper()}"
        while bd.query(EscanerSesion).filter(EscanerSesion.codigo == codigo).first() is not None:
            codigo = f"SCN-{secrets.token_hex(3).upper()}"
        sesion = EscanerSesion(
            codigo=codigo,
            usuario_id=usuario_actual.id,
            sucursal_id=usuario_actual.sucursal_id,
            ultimo_serial="",
            ultimo_evento_id=0,
            actualizado_en=_ahora_caracas_naive(),
        )
        bd.add(sesion)
        bd.commit()
        bd.refresh(sesion)

    url_vincular = f"{configuracion.url_frontend_efectiva}/escaner?sesion={sesion.codigo}"
    qr_svg = generar_qr_svg(url_vincular, size_px=210)
    return {
        "codigo": sesion.codigo,
        "url_vincular": url_vincular,
        "qr_svg": qr_svg,
        "ultimo_evento_id": int(sesion.ultimo_evento_id or 0),
        "ultimo_serial": sesion.ultimo_serial or "",
    }


@enrutador.get("/ventas/escaner-sesion/mi-sesion")
def obtener_mi_sesion_escaner_permanente(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _obtener_o_crear_sesion_escaner(bd, usuario_actual, regenerar=False)


class FichaTecnicaEquipoEntrada(BaseModel):
    serial: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, max_length=160)
    configuracion: str | None = Field(default=None, max_length=255)
    ram: str | None = Field(default=None, max_length=120)
    ram_detectada: str | None = Field(default=None, max_length=200)
    almacenamiento: str | None = Field(default=None, max_length=120)
    disco_detectado: str | None = Field(default=None, max_length=255)
    gpu_video: str | None = Field(default=None, max_length=160)
    windows_os: str | None = Field(default=None, max_length=160)
    licencia_bios: str | None = Field(default=None, max_length=120)
    bateria_salud_real: str | None = Field(default=None, max_length=120)
    observaciones_tecnico: str | None = Field(default=None, max_length=1000)
    especificaciones_verificadas: bool | None = None
    confirmar_cambio_modelo: bool = False
    # Campos estructurados del Tabulador de Precios 2026
    marca_cpu: str | None = Field(default=None, max_length=20)
    familia_cpu: str | None = Field(default=None, max_length=30)
    generacion_cpu: str | None = Field(default=None, max_length=40)
    es_serie_h: bool | None = None
    ram_gb: int | None = Field(default=None, ge=1, le=256)
    tipo_ram: str | None = Field(default=None, max_length=12)
    ssd_gb: int | None = Field(default=None, ge=32, le=8192)
    pantalla_pulgadas: str | None = Field(default=None, max_length=12)
    es_tactil: bool | None = None
    tiene_grafica_dedicada: bool | None = None


@enrutador.patch("/inventario/equipos/{id_o_serial}/ficha-tecnica")
def actualizar_ficha_tecnica_equipo(
    id_o_serial: str,
    datos: FichaTecnicaEquipoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ETIQUETA_PDF)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Completa o corrige la ficha técnica en Preparación y permite reemplazar un serial provisional PROV-... con auditoría."""
    from app.modelos_logistica import HistorialProcesoEquipo
    from app.rutas.administracion import registrar_auditoria

    equipo = _buscar_equipo_por_id_o_serial(bd, id_o_serial)
    serial_ant = equipo.serial
    antes = {
        "serial": equipo.serial,
        "serial_provisional": bool(getattr(equipo, "serial_provisional", False)),
        "modelo": equipo.modelo,
        "configuracion": equipo.configuracion,
        "ram_detectada": equipo.ram_detectada,
        "disco_detectado": equipo.disco_detectado,
        "especificaciones_verificadas": bool(getattr(equipo, "especificaciones_verificadas", True)),
    }

    serial_cambio = False
    if datos.serial is not None:
        sn_nuevo = _normalizar_serial(datos.serial)
        if not sn_nuevo:
            raise HTTPException(status_code=400, detail="El serial no puede quedar vacío.")
        if sn_nuevo != equipo.serial:
            dup = (
                bd.query(Equipo)
                .filter(func.upper(Equipo.serial) == sn_nuevo, Equipo.id != equipo.id)
                .first()
            )
            if dup is not None:
                raise HTTPException(
                    status_code=409,
                    detail=f"El serial '{sn_nuevo}' ya está registrado en otro equipo (ID {dup.id}).",
                )
            equipo.serial = sn_nuevo
            serial_cambio = True
            if not sn_nuevo.startswith("PROV-"):
                equipo.serial_provisional = False

    modelo_cambio = False
    modelo_anterior = (equipo.modelo or "").strip()
    if datos.modelo is not None and datos.modelo.strip():
        modelo_nuevo = datos.modelo.strip()
        es_vacio_o_generico = (
            not modelo_anterior
            or modelo_anterior.lower() in ("sin modelo", "equipo", "equipo sin modelo", "generico", "genérico", "n/a")
        )
        if modelo_nuevo != modelo_anterior and (
            es_vacio_o_generico
            or datos.confirmar_cambio_modelo
            or usuario_actual.rol == RolUsuario.DIRECCION.value
        ):
            equipo.modelo = modelo_nuevo
            modelo_cambio = True
    if datos.configuracion is not None:
        equipo.configuracion = datos.configuracion.strip()
    ram_val = datos.ram if datos.ram is not None else datos.ram_detectada
    if ram_val is not None:
        equipo.ram_detectada = ram_val.strip()
    disco_val = datos.almacenamiento if datos.almacenamiento is not None else datos.disco_detectado
    if disco_val is not None:
        equipo.disco_detectado = disco_val.strip()
    if datos.gpu_video is not None:
        equipo.gpu_video = datos.gpu_video.strip()
    if datos.windows_os is not None:
        equipo.windows_os = datos.windows_os.strip()
    if datos.licencia_bios is not None:
        equipo.licencia_bios = datos.licencia_bios.strip()
    if datos.bateria_salud_real is not None:
        equipo.bateria_salud_real = datos.bateria_salud_real.strip()
    if datos.observaciones_tecnico is not None:
        equipo.observaciones_tecnico = datos.observaciones_tecnico.strip()
    if datos.especificaciones_verificadas is not None:
        equipo.especificaciones_verificadas = bool(datos.especificaciones_verificadas)
    else:
        equipo.especificaciones_verificadas = True

    # Campos estructurados del Tabulador de Precios 2026
    if datos.marca_cpu is not None:
        equipo.marca_cpu = datos.marca_cpu.strip().upper() or None
    if datos.familia_cpu is not None:
        equipo.familia_cpu = datos.familia_cpu.strip().upper() or None
    if datos.generacion_cpu is not None:
        equipo.generacion_cpu = datos.generacion_cpu.strip() or None
    if datos.es_serie_h is not None:
        equipo.es_serie_h = bool(datos.es_serie_h)
    if datos.ram_gb is not None:
        equipo.ram_gb = int(datos.ram_gb)
    if datos.tipo_ram is not None and datos.tipo_ram.strip():
        equipo.tipo_ram = datos.tipo_ram.strip().upper()
    if datos.ssd_gb is not None:
        equipo.ssd_gb = int(datos.ssd_gb)
    if datos.pantalla_pulgadas is not None and datos.pantalla_pulgadas.strip():
        equipo.pantalla_pulgadas = datos.pantalla_pulgadas.strip()
    if datos.es_tactil is not None:
        equipo.es_tactil = bool(datos.es_tactil)
    if datos.tiene_grafica_dedicada is not None:
        equipo.tiene_grafica_dedicada = bool(datos.tiene_grafica_dedicada)

    from app.servicios.tabulador_precios import aplicar_tabulador_a_equipo

    res_tabulador = aplicar_tabulador_a_equipo(bd, equipo)

    if serial_cambio:
        bd.add(
            HistorialProcesoEquipo(
                equipo_id=equipo.id,
                estado_anterior=equipo.estado,
                estado_nuevo=equipo.estado,
                usuario_id=usuario_actual.id,
                nota=f"Reemplazo de serial en ficha técnica: {serial_ant} → {equipo.serial}",
            )
        )

    if modelo_cambio:
        bd.add(
            HistorialProcesoEquipo(
                equipo_id=equipo.id,
                estado_anterior=equipo.estado,
                estado_nuevo=equipo.estado,
                usuario_id=usuario_actual.id,
                nota=f"Corrección explícita de modelo en ficha técnica: '{modelo_anterior}' → '{equipo.modelo}'",
            )
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "TALLER_FICHA",
        "CAMBIO_MODELO_EQUIPO" if modelo_cambio else "ACTUALIZAR_FICHA_TECNICA",
        equipo.id,
        datos_anteriores=antes,
        datos_nuevos={
            "serial": equipo.serial,
            "serial_provisional": bool(equipo.serial_provisional),
            "modelo": equipo.modelo,
            "configuracion": equipo.configuracion,
            "ram_detectada": equipo.ram_detectada,
            "disco_detectado": equipo.disco_detectado,
            "especificaciones_verificadas": bool(equipo.especificaciones_verificadas),
        },
    )
    bd.commit()
    puede_ver_alertas = usuario_actual.rol in (
        RolUsuario.DIRECCION.value,
        RolUsuario.ADMINISTRACION.value,
    )
    respuesta_ficha: dict[str, Any] = {
        "id": equipo.id,
        "serial": equipo.serial,
        "serial_cambio": serial_cambio,
        "serial_provisional": bool(equipo.serial_provisional),
        "modelo": equipo.modelo,
        "configuracion": equipo.configuracion,
        "ram_detectada": equipo.ram_detectada,
        "disco_detectado": equipo.disco_detectado,
        "especificaciones_verificadas": bool(equipo.especificaciones_verificadas),
        "version_etiqueta": int(equipo.version_etiqueta or 1),
        "precio_venta_usd": float(equipo.precio_promo_usd or 0),
        "precio_tabulador_usd": (
            float(equipo.precio_tabulador_usd)
            if equipo.precio_tabulador_usd is not None
            else None
        ),
        "precio_personalizado": bool(equipo.precio_personalizado),
        "tabulador": res_tabulador if puede_ver_alertas else {
            "encontrado": res_tabulador.get("encontrado", False),
            "precio_tabulador_usd": res_tabulador.get("precio_tabulador_usd"),
            "desglose": res_tabulador.get("desglose", {}),
        },
        "etiqueta_pdf_url": f"/api/inventario/equipos/{equipo.serial}/etiqueta-pdf?formato=termica",
    }
    if puede_ver_alertas:
        respuesta_ficha["alerta_margen_bajo"] = bool(equipo.alerta_margen_bajo)
        respuesta_ficha["tipo_alerta_margen"] = res_tabulador.get("tipo_alerta_margen")
        respuesta_ficha["margen_bruto_pct"] = res_tabulador.get("margen_bruto_pct")
    return respuesta_ficha


@enrutador.post("/ventas/escaner-sesion", status_code=status.HTTP_201_CREATED)
def crear_sesion_escaner_movil(
    regenerar: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _obtener_o_crear_sesion_escaner(bd, usuario_actual, regenerar=regenerar)


class EscanerEnviarSerialEntrada(BaseModel):
    serial: str = Field(min_length=1, max_length=300)


@enrutador.post("/ventas/escaner-sesion/{codigo}/enviar")
def enviar_serial_desde_movil(
    codigo: str,
    datos: EscanerEnviarSerialEntrada,
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cod_norm = (codigo or "").strip().upper()
    sesion = bd.query(EscanerSesion).filter(EscanerSesion.codigo == cod_norm).first()
    if sesion is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sesión de escáner no encontrada. Vuelve a escanear el QR de vinculación en la PC.",
        )
    res = _construir_respuesta_serial_pos(bd, datos.serial)
    sn = res["serial"] or _extraer_serial_de_entrada(datos.serial)
    sesion.ultimo_serial = sn
    sesion.ultimo_evento_id = int(sesion.ultimo_evento_id or 0) + 1
    sesion.actualizado_en = _ahora_caracas_naive()
    bd.commit()
    return {"ok": True, "codigo": sesion.codigo, "evento_id": sesion.ultimo_evento_id, **res}


@enrutador.get("/ventas/escaner-sesion/{codigo}/estado")
def consultar_estado_sesion_escaner(
    codigo: str,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cod_norm = (codigo or "").strip().upper()
    sesion = bd.query(EscanerSesion).filter(EscanerSesion.codigo == cod_norm).first()
    if sesion is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sesión de escáner no encontrada.")
    if sesion.usuario_id != usuario_actual.id and usuario_actual.rol != RolUsuario.DIRECCION.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Esta sesión pertenece a otro usuario.")
    return {
        "codigo": sesion.codigo,
        "ultimo_evento_id": int(sesion.ultimo_evento_id or 0),
        "ultimo_serial": sesion.ultimo_serial or "",
        "actualizado_en": sesion.actualizado_en.isoformat() if sesion.actualizado_en else None,
    }


# ---------------- Reporte Diario de Equipos Recibidos y Preparados ----------------

def _construir_reporte_diario_equipos(
    bd: Session,
    fecha_obj: datetime | Any,
    sucursal_id: int | None = None,
) -> dict[str, Any]:
    from datetime import date as _date, timedelta, timezone
    from app.modelos_logistica import HistorialEstadoEquipo, MovimientoInventario
    from app.modelos_taller import Preparacion

    if not isinstance(fecha_obj, _date):
        fecha_obj = _ahora_caracas_naive().date()

    tz_caracas = ZoneInfo(configuracion.ZONA_HORARIA)
    dt_ini_utc = datetime(fecha_obj.year, fecha_obj.month, fecha_obj.day, 0, 0, 0, tzinfo=tz_caracas).astimezone(timezone.utc)
    dt_fin_utc = (datetime(fecha_obj.year, fecha_obj.month, fecha_obj.day, 0, 0, 0, tzinfo=tz_caracas) + timedelta(days=1)).astimezone(timezone.utc)

    # 1. Equipos recibidos en la fecha (creados o con fecha_recepcion == fecha_obj)
    q_rec = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion), joinedload(Equipo.compra), joinedload(Equipo.recibido_por))
        .filter(
            (Equipo.fecha_recepcion == fecha_obj)
            | ((Equipo.creado_en >= dt_ini_utc) & (Equipo.creado_en < dt_fin_utc))
        )
    )
    if sucursal_id is not None:
        q_rec = q_rec.filter(Equipo.ubicacion_id == sucursal_id)
    recibidos_eqs = q_rec.order_by(Equipo.id.asc()).all()

    recibidos_out = []
    por_compra: dict[str, int] = {}
    por_estado_rec: dict[str, int] = {}
    for eq in recibidos_eqs:
        comp_num = eq.compra.numero_compra if eq.compra else "Ingreso Directo"
        por_compra[comp_num] = por_compra.get(comp_num, 0) + 1
        por_estado_rec[eq.estado] = por_estado_rec.get(eq.estado, 0) + 1
        recibidos_out.append(
            {
                "equipo_id": eq.id,
                "serial": eq.serial,
                "modelo": eq.modelo or "",
                "configuracion": eq.configuracion or "",
                "estado": eq.estado,
                "sucursal": eq.ubicacion.nombre if eq.ubicacion else "",
                "compra": comp_num,
                "recibido_por": eq.recibido_por.nombre if eq.recibido_por else "",
            }
        )

    # 2. Equipos preparados en la fecha (Preparacion + HistorialEstadoEquipo a LISTO/EN_REVISION/POR_INCIDENCIA)
    q_prep = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo).joinedload(Equipo.ubicacion),
            joinedload(Preparacion.tecnico),
        )
        .filter(Preparacion.fecha >= dt_ini_utc, Preparacion.fecha < dt_fin_utc)
    )
    preps_rows = q_prep.order_by(Preparacion.id.asc()).all()

    preparados_map: dict[int, dict[str, Any]] = {}
    for pr in preps_rows:
        eq = pr.equipo
        if eq is None:
            continue
        if sucursal_id is not None and eq.ubicacion_id != sucursal_id:
            continue
        preparados_map[eq.id] = {
            "equipo_id": eq.id,
            "serial": eq.serial,
            "modelo": eq.modelo or "",
            "configuracion": eq.configuracion or "",
            "estado": eq.estado,
            "resultado": pr.resultado,
            "tecnico": pr.tecnico.nombre if pr.tecnico else "Taller",
            "sucursal": eq.ubicacion.nombre if eq.ubicacion else "",
            "nota": pr.nota or "",
        }

    # También incluir cambios directos a LISTO / EN_REVISION / POR_INCIDENCIA en HistorialEstadoEquipo
    q_hist = (
        bd.query(HistorialEstadoEquipo)
        .options(
            joinedload(HistorialEstadoEquipo.equipo).joinedload(Equipo.ubicacion),
            joinedload(HistorialEstadoEquipo.usuario),
        )
        .filter(
            HistorialEstadoEquipo.fecha >= dt_ini_utc,
            HistorialEstadoEquipo.fecha < dt_fin_utc,
            HistorialEstadoEquipo.estado_nuevo.in_(["LISTO", "EN_REVISION", "POR_INCIDENCIA", "HOSPITAL"]),
        )
    )
    for h in q_hist.all():
        eq = h.equipo
        if eq is None or eq.id in preparados_map:
            continue
        if sucursal_id is not None and eq.ubicacion_id != sucursal_id:
            continue
        preparados_map[eq.id] = {
            "equipo_id": eq.id,
            "serial": eq.serial,
            "modelo": eq.modelo or "",
            "configuracion": eq.configuracion or "",
            "estado": eq.estado,
            "resultado": h.estado_nuevo,
            "tecnico": h.usuario.nombre if h.usuario else "Sistema",
            "sucursal": eq.ubicacion.nombre if eq.ubicacion else "",
            "nota": h.nota_tecnica or "",
        }

    preparados_out = list(preparados_map.values())
    por_tecnico: dict[str, int] = {}
    for p in preparados_out:
        t = p["tecnico"] or "Taller"
        por_tecnico[t] = por_tecnico.get(t, 0) + 1

    # Resumen WhatsApp
    lineas_wa = [
        f"📦 *REPORTE DIARIO DE EQUIPOS — MEGALAPTOP C.A.*",
        f"📅 Fecha: *{fecha_obj.isoformat()}*",
        f"📥 Recibidos hoy: *{len(recibidos_out)}*",
        f"🛠️ Preparados hoy: *{len(preparados_out)}*",
    ]
    if por_tecnico:
        lineas_wa.append("\n👤 *Preparados por Técnico:*")
        for t, cnt in sorted(por_tecnico.items(), key=lambda x: -x[1]):
            lineas_wa.append(f"• {t}: {cnt}")
    if por_compra:
        lineas_wa.append("\n📋 *Recibidos por Compra:*")
        for c, cnt in sorted(por_compra.items(), key=lambda x: -x[1]):
            lineas_wa.append(f"• {c}: {cnt}")

    return {
        "fecha": fecha_obj.isoformat(),
        "total_recibidos": len(recibidos_out),
        "total_preparados": len(preparados_out),
        "recibidos": recibidos_out,
        "preparados": preparados_out,
        "desglose_recibidos_por_compra": por_compra,
        "desglose_recibidos_por_estado": por_estado_rec,
        "desglose_preparados_por_tecnico": por_tecnico,
        "mensaje_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/inventario/equipos/reporte-diario")
def obtener_reporte_diario_equipos(
    fecha: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    from datetime import date as _date

    fecha_obj = _date.fromisoformat(fecha) if fecha else _ahora_caracas_naive().date()
    return _construir_reporte_diario_equipos(bd, fecha_obj, sucursal_id)


@enrutador.get("/inventario/equipos/reporte-diario/excel")
def exportar_reporte_diario_equipos_excel(
    fecha: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    import io
    from datetime import date as _date
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    fecha_obj = _date.fromisoformat(fecha) if fecha else _ahora_caracas_naive().date()
    rep = _construir_reporte_diario_equipos(bd, fecha_obj, sucursal_id)

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Recibidos"
    ws1.append(["Serial", "Modelo", "Configuración", "Estado", "Sucursal", "Compra", "Recibido Por"])
    for r in rep["recibidos"]:
        ws1.append([r["serial"], r["modelo"], r["configuracion"], r["estado"], r["sucursal"], r["compra"], r["recibido_por"]])

    ws2 = wb.create_sheet("Preparados")
    ws2.append(["Serial", "Modelo", "Configuración", "Resultado", "Estado Actual", "Técnico", "Sucursal", "Nota"])
    for p in rep["preparados"]:
        ws2.append([p["serial"], p["modelo"], p["configuracion"], p["resultado"], p["estado"], p["tecnico"], p["sucursal"], p["nota"]])

    hdr_fill = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    hdr_font = Font(bold=True, color="FFFFFF")
    for ws in (ws1, ws2):
        for cell in ws[1]:
            cell.fill = hdr_fill
            cell.font = hdr_font

    buf = io.BytesIO()
    wb.save(buf)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="MegaLaptop_Equipos_{fecha_obj.isoformat()}.xlsx"'},
    )


@enrutador.get("/inventario/equipos/reporte-diario/pdf")
def exportar_reporte_diario_equipos_pdf(
    fecha: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    import io
    from datetime import date as _date
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    fecha_obj = _date.fromisoformat(fecha) if fecha else _ahora_caracas_naive().date()
    rep = _construir_reporte_diario_equipos(bd, fecha_obj, sucursal_id)

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    y = h - 42
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, y, f"MegaLaptop C.A. — Reporte Diario de Equipos ({fecha_obj.isoformat()})")
    y -= 20
    c.setFont("Helvetica", 10)
    c.drawString(40, y, f"Recibidos: {rep['total_recibidos']}   |   Preparados: {rep['total_preparados']}")
    y -= 22

    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, y, "Equipos Preparados")
    y -= 15
    c.setFont("Helvetica", 8.5)
    for p in rep["preparados"][:35]:
        c.drawString(44, y, f"{p['serial']} | {p['modelo'][:34]} | {p['resultado']} | {p['tecnico'][:22]}")
        y -= 12
        if y < 60:
            c.showPage()
            y = h - 42
            c.setFont("Helvetica", 8.5)

    y -= 10
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, y, "Equipos Recibidos")
    y -= 15
    c.setFont("Helvetica", 8.5)
    for r in rep["recibidos"][:35]:
        c.drawString(44, y, f"{r['serial']} | {r['modelo'][:34]} | {r['estado']} | {r['compra']}")
        y -= 12
        if y < 60:
            c.showPage()
            y = h - 42
            c.setFont("Helvetica", 8.5)

    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="reporte_equipos_{fecha_obj.isoformat()}.pdf"'},
    )
