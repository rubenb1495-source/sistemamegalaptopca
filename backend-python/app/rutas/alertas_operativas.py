from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Usuario
from app.modelos_alertas_operativas import (
    AlertaOperativa,
    EstadoAlertaOperativa,
    ModuloAlertaOperativa,
    SeveridadAlertaOperativa,
)
from app.modelos_logistica import EstadoTraslado, Traslado
from app.modelos_prestamos_inventario import (
    EstadoPrestamoInventario,
    PrestamoInventario,
)
from app.modelos_taller import (
    CasoPostventa,
    EstadoCasoPostventa,
    RequisicionRepuesto,
    TipoCasoPostventa,
)
from app.rutas.ventas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual


enrutador = APIRouter(prefix="/api/alertas", tags=["Centro de Alarmas Operativas"])


OFFSET_REQUISICION_ID = 1_000_000

TITULOS_MODULO = {
    ModuloAlertaOperativa.PRESTAMO.value: "Préstamos de Equipos y Componentes",
    ModuloAlertaOperativa.GARANTIA.value: "Seguimiento de Garantías",
    ModuloAlertaOperativa.SERVICIO_TECNICO.value: "Servicio Técnico (Taller)",
    ModuloAlertaOperativa.TRASLADO_COMPONENTE.value: "Traslados y Requisiciones de Componentes",
}


class PosponerAlertaEntrada(BaseModel):
    horas: int = Field(default=2, ge=1, le=168)


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def _horas_desde(dt: datetime | None, ahora: datetime) -> float:
    if dt is None:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (ahora - dt).total_seconds() / 3600.0)


def _url_modulo(alerta: AlertaOperativa) -> str:
    if alerta.modulo == ModuloAlertaOperativa.PRESTAMO.value:
        return "/dashboard/prestamos"
    if alerta.modulo == ModuloAlertaOperativa.GARANTIA.value:
        return "/dashboard/taller/casos"
    if alerta.modulo == ModuloAlertaOperativa.SERVICIO_TECNICO.value:
        return "/dashboard/taller/casos"
    if alerta.modulo == ModuloAlertaOperativa.TRASLADO_COMPONENTE.value:
        if alerta.referencia_id >= OFFSET_REQUISICION_ID:
            return "/dashboard/taller/repuestos"
        return "/dashboard/logistica/traslados"
    return "/dashboard/alertas"


def _serializar_alerta(a: AlertaOperativa) -> dict[str, Any]:
    return {
        "id": a.id,
        "modulo": a.modulo,
        "referencia_id": a.referencia_id,
        "referencia_codigo": a.referencia_codigo,
        "severidad": a.severidad,
        "titulo": a.titulo,
        "descripcion": a.descripcion,
        "sede_id": a.sede_id,
        "sede": a.sede.nombre if a.sede else None,
        "rol_destino": a.rol_destino,
        "estado": a.estado,
        "pospuesta_hasta": a.pospuesta_hasta.isoformat() if a.pospuesta_hasta else None,
        "resuelta_por_id": a.resuelta_por_id,
        "resuelta_por": a.resuelta_por.nombre if a.resuelta_por else None,
        "resuelta_en": a.resuelta_en.isoformat() if a.resuelta_en else None,
        "creada_en": a.creada_en.isoformat() if a.creada_en else None,
        "actualizada_en": a.actualizada_en.isoformat() if a.actualizada_en else None,
        "url_destino": _url_modulo(a),
    }


def evaluar_alertas_operativas_db(
    bd: Session, ahora: datetime | None = None
) -> dict[str, int]:
    """Evalúa los 4 frentes operativos sin duplicar alertas y auto-resuelve las cerradas."""
    now = ahora or _ahora_utc()
    hoy = obtener_fecha_hoy()

    # Mapa de alertas que DEBEN estar activas: (modulo, referencia_id) -> dict de campos
    objetivo: dict[tuple[str, int], dict[str, Any]] = {}

    # 1. PRÉSTAMOS
    prestamos_abiertos = (
        bd.query(PrestamoInventario)
        .options(joinedload(PrestamoInventario.items))
        .filter(
            PrestamoInventario.estado.in_(
                [
                    EstadoPrestamoInventario.ACTIVO.value,
                    EstadoPrestamoInventario.DEVUELTO_PARCIAL.value,
                    EstadoPrestamoInventario.VENCIDO.value,
                ]
            )
        )
        .all()
    )
    for p in prestamos_abiertos:
        pend = sum(
            max(0, int(i.cantidad_prestada) - int(i.cantidad_devuelta) - int(i.cantidad_convertida))
            for i in p.items
        )
        if pend <= 0:
            continue
        dias_rest = (p.fecha_estimada_devolucion - hoy).days
        if dias_rest < 0:
            objetivo[(ModuloAlertaOperativa.PRESTAMO.value, p.id)] = {
                "referencia_codigo": p.codigo,
                "severidad": SeveridadAlertaOperativa.ROJO.value,
                "titulo": f"Préstamo vencido {p.codigo} — {p.destinatario_nombre}",
                "descripcion": (
                    f"Venció el {p.fecha_estimada_devolucion.strftime('%d/%m/%Y')} "
                    f"({abs(dias_rest)} día(s) de atraso). {pend} ítem(s) pendiente(s) de devolución o venta."
                ),
                "sede_id": p.sede_origen_id,
                "rol_destino": "ALL",
            }
        elif dias_rest <= 1:
            objetivo[(ModuloAlertaOperativa.PRESTAMO.value, p.id)] = {
                "referencia_codigo": p.codigo,
                "severidad": SeveridadAlertaOperativa.AMARILLO.value,
                "titulo": f"Préstamo por vencer {p.codigo} — {p.destinatario_nombre}",
                "descripcion": (
                    f"Vence {'hoy' if dias_rest == 0 else 'mañana'} "
                    f"({p.fecha_estimada_devolucion.strftime('%d/%m/%Y')}). {pend} ítem(s) pendiente(s)."
                ),
                "sede_id": p.sede_origen_id,
                "rol_destino": "ALL",
            }

    # 2. GARANTÍAS y 3. SERVICIO TÉCNICO
    estados_cerrados_caso = {
        EstadoCasoPostventa.ENTREGADO.value,
        EstadoCasoPostventa.RECHAZADO.value,
    }
    casos_abiertos = (
        bd.query(CasoPostventa)
        .filter(CasoPostventa.estado.notin_(list(estados_cerrados_caso)))
        .all()
    )
    for c in casos_abiertos:
        hrs = _horas_desde(c.fecha_ingreso, now)
        ref_cod = c.serial_o_codigo or c.numero_caso
        if c.tipo == TipoCasoPostventa.GARANTIA.value:
            if hrs >= 72:
                objetivo[(ModuloAlertaOperativa.GARANTIA.value, c.id)] = {
                    "referencia_codigo": c.numero_caso,
                    "severidad": SeveridadAlertaOperativa.ROJO.value,
                    "titulo": f"Garantía atrasada {c.numero_caso} ({ref_cod})",
                    "descripcion": (
                        f"Lleva {int(hrs)}h abierta (>72h) en estado {c.estado}. "
                        f"Equipo: {c.descripcion_equipo}."
                    ),
                    "sede_id": c.sucursal_id,
                    "rol_destino": "TECNICO",
                }
            elif hrs >= 48:
                objetivo[(ModuloAlertaOperativa.GARANTIA.value, c.id)] = {
                    "referencia_codigo": c.numero_caso,
                    "severidad": SeveridadAlertaOperativa.AMARILLO.value,
                    "titulo": f"Seguimiento garantía {c.numero_caso} ({ref_cod})",
                    "descripcion": (
                        f"Lleva {int(hrs)}h sin cierre (>48h) en estado {c.estado}. "
                        f"Equipo: {c.descripcion_equipo}."
                    ),
                    "sede_id": c.sucursal_id,
                    "rol_destino": "TECNICO",
                }
        else:
            # SERVICIO_TECNICO
            es_listo = c.estado in (
                EstadoCasoPostventa.TERMINADO.value,
                EstadoCasoPostventa.LISTO_PARA_ENTREGAR.value,
            )
            if es_listo and hrs >= 168:
                objetivo[(ModuloAlertaOperativa.SERVICIO_TECNICO.value, c.id)] = {
                    "referencia_codigo": c.numero_caso,
                    "severidad": SeveridadAlertaOperativa.ROJO.value,
                    "titulo": f"Equipo listo sin retirar {c.numero_caso} ({ref_cod})",
                    "descripcion": (
                        f"Marcado {c.estado} con {int(hrs // 24)} días (>7 días) sin retiro del cliente. "
                        f"Equipo: {c.descripcion_equipo}."
                    ),
                    "sede_id": c.sucursal_id,
                    "rol_destino": "ENCARGADO",
                }
            elif hrs >= 120:
                objetivo[(ModuloAlertaOperativa.SERVICIO_TECNICO.value, c.id)] = {
                    "referencia_codigo": c.numero_caso,
                    "severidad": SeveridadAlertaOperativa.ROJO.value,
                    "titulo": f"Orden taller +5 días {c.numero_caso} ({ref_cod})",
                    "descripcion": (
                        f"Lleva {int(hrs // 24)} días en taller sin cierre (estado: {c.estado}). "
                        f"Equipo: {c.descripcion_equipo}."
                    ),
                    "sede_id": c.sucursal_id,
                    "rol_destino": "TECNICO",
                }
            elif hrs >= 48:
                objetivo[(ModuloAlertaOperativa.SERVICIO_TECNICO.value, c.id)] = {
                    "referencia_codigo": c.numero_caso,
                    "severidad": SeveridadAlertaOperativa.AMARILLO.value,
                    "titulo": f"Taller sin avance {c.numero_caso} ({ref_cod})",
                    "descripcion": (
                        f"Lleva {int(hrs)}h en taller sin cierre (estado: {c.estado}). "
                        f"Equipo: {c.descripcion_equipo}."
                    ),
                    "sede_id": c.sucursal_id,
                    "rol_destino": "TECNICO",
                }

    # 4A. TRASLADOS EN TRÁNSITO
    traslados_transito = (
        bd.query(Traslado)
        .options(joinedload(Traslado.origen), joinedload(Traslado.destino))
        .filter(Traslado.estado == EstadoTraslado.EN_TRANSITO.value)
        .all()
    )
    for t in traslados_transito:
        hrs = _horas_desde(t.fecha_envio, now)
        orig_nom = t.origen.nombre if t.origen else f"Sede #{t.origen_id}"
        dest_nom = t.destino.nombre if t.destino else f"Sede #{t.destino_id}"
        if hrs >= 24:
            objetivo[(ModuloAlertaOperativa.TRASLADO_COMPONENTE.value, t.id)] = {
                "referencia_codigo": t.numero_traslado,
                "severidad": SeveridadAlertaOperativa.ROJO.value,
                "titulo": f"Traslado sin confirmar {t.numero_traslado} ({orig_nom} → {dest_nom})",
                "descripcion": f"Lleva {int(hrs)}h en tránsito (>24h) sin recepción confirmada en {dest_nom}.",
                "sede_id": t.destino_id,
                "rol_destino": "ENCARGADO",
            }
        elif hrs >= 12:
            objetivo[(ModuloAlertaOperativa.TRASLADO_COMPONENTE.value, t.id)] = {
                "referencia_codigo": t.numero_traslado,
                "severidad": SeveridadAlertaOperativa.AMARILLO.value,
                "titulo": f"Traslado pendiente {t.numero_traslado} ({orig_nom} → {dest_nom})",
                "descripcion": f"Lleva {int(hrs)}h pendiente de recepción en {dest_nom}.",
                "sede_id": t.destino_id,
                "rol_destino": "ENCARGADO",
            }

    # 4B. REQUISICIONES DE COMPONENTES APROBADAS SIN DESPACHO (>12h)
    reqs_pend = (
        bd.query(RequisicionRepuesto)
        .filter(RequisicionRepuesto.estado.in_(["PENDIENTE", "APROBADO"]))
        .all()
    )
    for r in reqs_pend:
        hrs = _horas_desde(r.fecha_actualizacion or r.fecha_solicitud, now)
        if hrs >= 12:
            objetivo[(ModuloAlertaOperativa.TRASLADO_COMPONENTE.value, OFFSET_REQUISICION_ID + r.id)] = {
                "referencia_codigo": r.codigo,
                "severidad": SeveridadAlertaOperativa.AMARILLO.value,
                "titulo": f"Requisición sin despacho {r.codigo} ({r.serial_equipo})",
                "descripcion": (
                    f"Repuesto '{r.repuesto_solicitado}' en estado {r.estado} "
                    f"desde hace {int(hrs)}h (>12h)."
                ),
                "sede_id": r.sucursal_id,
                "rol_destino": "ENCARGADO",
            }

    # Conciliar contra alertas existentes (ACTIVA o POSPUESTA) sin duplicar
    existentes = (
        bd.query(AlertaOperativa)
        .filter(
            AlertaOperativa.estado.in_(
                [EstadoAlertaOperativa.ACTIVA.value, EstadoAlertaOperativa.POSPUESTA.value]
            )
        )
        .all()
    )
    mapa_exist: dict[tuple[str, int], AlertaOperativa] = {}
    for ex in existentes:
        clave = (ex.modulo, ex.referencia_id)
        if clave in mapa_exist:
            # Deduplicar si hubiese alguna repetida
            ex.estado = EstadoAlertaOperativa.RESUELTA.value
            ex.resuelta_en = now
        else:
            mapa_exist[clave] = ex

    creadas = 0
    actualizadas = 0
    resueltas = 0

    for clave, payload in objetivo.items():
        ex = mapa_exist.get(clave)
        if ex is None:
            bd.add(
                AlertaOperativa(
                    modulo=clave[0],
                    referencia_id=clave[1],
                    referencia_codigo=payload["referencia_codigo"],
                    severidad=payload["severidad"],
                    titulo=payload["titulo"],
                    descripcion=payload["descripcion"],
                    sede_id=payload["sede_id"],
                    rol_destino=payload["rol_destino"],
                    estado=EstadoAlertaOperativa.ACTIVA.value,
                )
            )
            creadas += 1
        else:
            cambio = False
            if ex.severidad != payload["severidad"]:
                # Si escala a ROJO mientras estaba pospuesta, reactivarla
                if payload["severidad"] == SeveridadAlertaOperativa.ROJO.value:
                    ex.estado = EstadoAlertaOperativa.ACTIVA.value
                    ex.pospuesta_hasta = None
                ex.severidad = payload["severidad"]
                cambio = True
            if ex.titulo != payload["titulo"] or ex.descripcion != payload["descripcion"]:
                ex.titulo = payload["titulo"]
                ex.descripcion = payload["descripcion"]
                cambio = True
            if ex.estado == EstadoAlertaOperativa.POSPUESTA.value and ex.pospuesta_hasta:
                ph = ex.pospuesta_hasta
                if ph.tzinfo is None:
                    ph = ph.replace(tzinfo=timezone.utc)
                if ph <= now:
                    ex.estado = EstadoAlertaOperativa.ACTIVA.value
                    ex.pospuesta_hasta = None
                    cambio = True
            if cambio:
                actualizadas += 1

    # Auto-resolución de alertas cuyo origen ya se cerró/devolvió/recibió
    for clave, ex in mapa_exist.items():
        if clave not in objetivo:
            ex.estado = EstadoAlertaOperativa.RESUELTA.value
            ex.resuelta_en = now
            resueltas += 1

    bd.commit()

    activas = (
        bd.query(AlertaOperativa)
        .filter(AlertaOperativa.estado == EstadoAlertaOperativa.ACTIVA.value)
        .all()
    )
    total_criticas = sum(1 for a in activas if a.severidad == SeveridadAlertaOperativa.ROJO.value)
    return {
        "creadas": creadas,
        "actualizadas": actualizadas,
        "resueltas": resueltas,
        "total_activas": len(activas),
        "total_criticas": total_criticas,
    }


def _aplica_a_usuario(alerta: AlertaOperativa, usuario: Usuario) -> bool:
    if usuario.rol in (
        RolUsuario.DIRECCION.value,
        RolUsuario.ADMINISTRACION.value,
        RolUsuario.DIRECTOR.value,
        RolUsuario.LOGISTICA.value,
        RolUsuario.LIDER.value,
        RolUsuario.LIDER_VENTAS.value,
    ):
        return True
    if alerta.rol_destino == "ALL":
        return True
    if alerta.rol_destino == "TECNICO" and usuario.rol == RolUsuario.TECNICO.value:
        return True
    if alerta.rol_destino == "ENCARGADO" and usuario.rol in (
        RolUsuario.ENCARGADO_TIENDA.value,
        RolUsuario.ASESORA.value,
    ):
        return True
    return False


@enrutador.post("/evaluar")
def evaluar_alertas_endpoint(
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    res = evaluar_alertas_operativas_db(bd)
    return {"ok": True, **res}


@enrutador.get("")
def listar_alertas_operativas(
    modulo: str | None = Query(default=None),
    severidad: str | None = Query(default=None),
    sede_id: int | None = Query(default=None),
    incluir_resueltas: bool = Query(default=False),
    evaluar: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if evaluar:
        evaluar_alertas_operativas_db(bd)

    now = _ahora_utc()
    # Reactivar alertas pospuestas cuyo pospuesta_hasta ya venció
    pospuestas = (
        bd.query(AlertaOperativa)
        .filter(
            AlertaOperativa.estado == EstadoAlertaOperativa.POSPUESTA.value,
            AlertaOperativa.pospuesta_hasta.is_not(None),
        )
        .all()
    )
    reactivo = False
    for a in pospuestas:
        ph = a.pospuesta_hasta
        if ph is not None:
            if ph.tzinfo is None:
                ph = ph.replace(tzinfo=timezone.utc)
            if ph <= now:
                a.estado = EstadoAlertaOperativa.ACTIVA.value
                a.pospuesta_hasta = None
                reactivo = True
    if reactivo:
        bd.commit()

    consulta = (
        bd.query(AlertaOperativa)
        .options(
            joinedload(AlertaOperativa.sede),
            joinedload(AlertaOperativa.resuelta_por),
        )
        .order_by(AlertaOperativa.id.desc())
    )
    if not incluir_resueltas:
        consulta = consulta.filter(AlertaOperativa.estado == EstadoAlertaOperativa.ACTIVA.value)
    if modulo and modulo.strip():
        consulta = consulta.filter(AlertaOperativa.modulo == modulo.strip().upper())
    if severidad and severidad.strip():
        consulta = consulta.filter(AlertaOperativa.severidad == severidad.strip().upper())
    if sede_id is not None:
        consulta = consulta.filter(AlertaOperativa.sede_id == sede_id)

    todas = [a for a in consulta.all() if _aplica_a_usuario(a, usuario_actual)]
    # Ordenar ROJO primero, luego AMARILLO
    todas.sort(
        key=lambda x: (
            0 if x.estado == EstadoAlertaOperativa.ACTIVA.value else 1,
            0 if x.severidad == SeveridadAlertaOperativa.ROJO.value else 1,
            -x.id,
        )
    )

    activas = [a for a in todas if a.estado == EstadoAlertaOperativa.ACTIVA.value]
    por_modulo: dict[str, int] = {m.value: 0 for m in ModuloAlertaOperativa}
    for a in activas:
        por_modulo[a.modulo] = por_modulo.get(a.modulo, 0) + 1

    return {
        "total": len(activas),
        "total_criticas": sum(1 for a in activas if a.severidad == SeveridadAlertaOperativa.ROJO.value),
        "total_amarillas": sum(1 for a in activas if a.severidad == SeveridadAlertaOperativa.AMARILLO.value),
        "por_modulo": por_modulo,
        "alertas": [_serializar_alerta(a) for a in todas],
    }


@enrutador.patch("/{alerta_id}/posponer")
def posponer_alerta(
    alerta_id: int,
    datos: PosponerAlertaEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    alerta = (
        bd.query(AlertaOperativa)
        .options(joinedload(AlertaOperativa.sede), joinedload(AlertaOperativa.resuelta_por))
        .filter(AlertaOperativa.id == alerta_id)
        .first()
    )
    if alerta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alerta no encontrada.")
    alerta.estado = EstadoAlertaOperativa.POSPUESTA.value
    alerta.pospuesta_hasta = _ahora_utc() + timedelta(hours=datos.horas)
    bd.commit()
    bd.refresh(alerta)
    return _serializar_alerta(alerta)


@enrutador.patch("/{alerta_id}/resolver")
def resolver_alerta(
    alerta_id: int,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    alerta = (
        bd.query(AlertaOperativa)
        .options(joinedload(AlertaOperativa.sede), joinedload(AlertaOperativa.resuelta_por))
        .filter(AlertaOperativa.id == alerta_id)
        .first()
    )
    if alerta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Alerta no encontrada.")
    alerta.estado = EstadoAlertaOperativa.RESUELTA.value
    alerta.resuelta_por_id = usuario_actual.id
    alerta.resuelta_en = _ahora_utc()
    bd.commit()
    bd.refresh(alerta)
    return _serializar_alerta(alerta)


@enrutador.get("/resumen-whatsapp")
def obtener_resumen_whatsapp_alertas(
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    activas = (
        bd.query(AlertaOperativa)
        .options(joinedload(AlertaOperativa.sede))
        .filter(AlertaOperativa.estado == EstadoAlertaOperativa.ACTIVA.value)
        .order_by(AlertaOperativa.id.desc())
        .all()
    )
    activas = [a for a in activas if _aplica_a_usuario(a, usuario_actual)]

    rojas = sum(1 for a in activas if a.severidad == SeveridadAlertaOperativa.ROJO.value)
    amarillas = sum(1 for a in activas if a.severidad == SeveridadAlertaOperativa.AMARILLO.value)

    lineas = [
        f"*RESUMEN DE ALARMAS OPERATIVAS — MEGALAPTOP C.A.*",
        f"Fecha: {hoy.strftime('%d/%m/%Y')} | Críticas (ROJO): {rojas} | Próximas (AMARILLO): {amarillas}",
    ]

    if not activas:
        lineas.extend(["", "Sin alertas operativas activas al momento."])
    else:
        for mod in (
            ModuloAlertaOperativa.PRESTAMO.value,
            ModuloAlertaOperativa.GARANTIA.value,
            ModuloAlertaOperativa.SERVICIO_TECNICO.value,
            ModuloAlertaOperativa.TRASLADO_COMPONENTE.value,
        ):
            grupo = [a for a in activas if a.modulo == mod]
            if not grupo:
                continue
            grupo.sort(key=lambda x: (0 if x.severidad == "ROJO" else 1, -x.id))
            lineas.extend(["", f"*{TITULOS_MODULO[mod]} ({len(grupo)}):*"])
            for a in grupo:
                icono = "🔴" if a.severidad == "ROJO" else "🟡"
                sede_txt = f" [{a.sede.nombre}]" if a.sede else ""
                lineas.append(f"{icono} {a.titulo}{sede_txt} — {a.descripcion}")

    texto = "\n".join(lineas)
    return {
        "total_activas": len(activas),
        "total_criticas": rojas,
        "total_amarillas": amarillas,
        "mensaje_whatsapp": texto,
        "url_whatsapp": f"https://wa.me/?text={quote(texto)}",
    }
