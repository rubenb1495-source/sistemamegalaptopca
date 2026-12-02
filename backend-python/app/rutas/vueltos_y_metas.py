from __future__ import annotations

import io
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_finanzas import (
    EquipoVentas,
    EstadoVenta,
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
    VueltoPagoMovil,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import (
    puede_ver_costos,
    requerir_admin,
    requerir_direccion_lectura,
    requerir_roles,
)
from app.servicios.contabilidad import crear_asiento_contable

enrutador = APIRouter(tags=["Vueltos Pago Móvil, Metas de Equipos y Ventas en Vivo"])

ROLES_VENTAS_VIVO = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.DIRECTOR,
    RolUsuario.LIDER_VENTAS,
)


def _q2(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal | float | int | None) -> float:
    return float(_q2(v))


# ==============================================================================
# 1. VUELTOS EN BS POR PAGO MÓVIL (TASA USDT)
# ==============================================================================

def _serializar_vuelto(v: VueltoPagoMovil) -> dict[str, Any]:
    return {
        "id": v.id,
        "venta_id": v.venta_id,
        "numero_venta": v.venta.numero_venta if v.venta else f"#{v.venta_id}",
        "sucursal_id": v.sucursal_id,
        "sucursal": v.sucursal.nombre if v.sucursal else "",
        "cliente_id": v.cliente_id,
        "cliente": v.cliente.nombre if v.cliente else "Cliente general",
        "fecha_venta": v.fecha_venta.isoformat(),
        "fecha_limite_pago": v.fecha_limite_pago.isoformat(),
        "monto_usd": _r2(v.monto_usd),
        "tasa_usdt_aplicada": float(v.tasa_usdt_aplicada or 0),
        "monto_bs": _r2(v.monto_bs),
        "telefono_destino": v.telefono_destino or "",
        "cedula_destino": v.cedula_destino or "",
        "banco_destino": v.banco_destino or "",
        "nota": v.nota or "",
        "estado": v.estado,
        "fecha_pago": v.fecha_pago.isoformat() if v.fecha_pago else None,
        "instrumento_pago_id": v.instrumento_pago_id,
        "instrumento_pago": v.instrumento_pago.nombre if v.instrumento_pago else "",
        "pago_id": v.pago_id,
        "referencia_pago": v.referencia_pago or "",
        "pagado_por": v.pagado_por.nombre if v.pagado_por else "",
    }


@enrutador.get("/api/administracion/vueltos")
def listar_vueltos_pago_movil(
    estado: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista los vueltos en Bs por Pago Móvil calculados a tasa USDT. Solo DIRECCION/ADMIN/DIRECTOR."""
    q = bd.query(VueltoPagoMovil).options(
        joinedload(VueltoPagoMovil.venta),
        joinedload(VueltoPagoMovil.sucursal),
        joinedload(VueltoPagoMovil.cliente),
        joinedload(VueltoPagoMovil.instrumento_pago),
        joinedload(VueltoPagoMovil.pagado_por),
    )
    if estado and estado.strip():
        q = q.filter(VueltoPagoMovil.estado == estado.strip().upper())
    if sucursal_id is not None:
        q = q.filter(VueltoPagoMovil.sucursal_id == sucursal_id)
    if fecha_inicio is not None:
        q = q.filter(VueltoPagoMovil.fecha_venta >= fecha_inicio)
    if fecha_fin is not None:
        q = q.filter(VueltoPagoMovil.fecha_venta <= fecha_fin)

    filas = q.order_by(VueltoPagoMovil.fecha_limite_pago.asc(), VueltoPagoMovil.id.desc()).all()
    pendientes = [f for f in filas if f.estado == "PENDIENTE"]
    pagados = [f for f in filas if f.estado == "PAGADO"]
    hoy_v = obtener_fecha_hoy()
    vencidos = [f for f in pendientes if f.fecha_limite_pago < hoy_v]
    cuentas_bs = (
        bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.activo.is_(True),
            InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value,
        )
        .order_by(InstrumentoFinanciero.nombre.asc())
        .all()
    )
    tasa_reciente = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= hoy_v)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )

    return {
        "resumen": {
            "total_registros": len(filas),
            "cantidad_pendientes": len(pendientes),
            "cantidad_vencidos": len(vencidos),
            "cantidad_pagados": len(pagados),
            "total_pendiente_usd": _r2(sum((Decimal(f.monto_usd or 0) for f in pendientes), Decimal("0"))),
            "total_pendiente_bs": _r2(sum((Decimal(f.monto_bs or 0) for f in pendientes), Decimal("0"))),
            "total_pagado_usd": _r2(sum((Decimal(f.monto_usd or 0) for f in pagados), Decimal("0"))),
            "total_pagado_bs": _r2(sum((Decimal(f.monto_bs or 0) for f in pagados), Decimal("0"))),
        },
        "tasa_bcv_hoy": float(tasa_reciente.tasa_bcv) if tasa_reciente and tasa_reciente.tasa_bcv else 0.0,
        "tasa_usdt_hoy": float(tasa_reciente.tasa_usdt) if tasa_reciente and tasa_reciente.tasa_usdt else 0.0,
        "items": [_serializar_vuelto(f) for f in filas],
        "cuentas_bs_disponibles": [
            {"id": c.id, "nombre": c.nombre, "moneda": c.moneda} for c in cuentas_bs
        ],
    }


class PagarVueltoEntrada(BaseModel):
    instrumento_pago_id: int | None = None
    cuenta_salida_id: int | None = None
    referencia_pago: str = Field(default="", max_length=120)
    fecha_pago: date | None = None
    nota: str = Field(default="", max_length=300)
    tipo_tasa: Literal["ORIGINAL", "USDT", "BCV", "BS_EXACTO"] = "ORIGINAL"
    monto_bs_override: Decimal | None = Field(default=None, gt=0)


@enrutador.post("/api/administracion/vueltos/{vuelto_id}/pagar")
def marcar_vuelto_pagado(
    vuelto_id: int,
    datos: PagarVueltoEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Marca un vuelto Pago Móvil como PAGADO, registra el egreso en Tesorería y cuadra Contabilidad (2.1.01 vs 1.1.01)."""
    vuelto = (
        bd.query(VueltoPagoMovil)
        .options(
            joinedload(VueltoPagoMovil.venta),
            joinedload(VueltoPagoMovil.sucursal),
            joinedload(VueltoPagoMovil.cliente),
        )
        .filter(VueltoPagoMovil.id == vuelto_id)
        .first()
    )
    if vuelto is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vuelto Pago Móvil no encontrado.")
    if vuelto.estado == "PAGADO":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Este vuelto ya fue pagado y conciliado.")
    if vuelto.estado == "ANULADO":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Este vuelto se encuentra anulado.")

    inst_id = datos.instrumento_pago_id or datos.cuenta_salida_id
    if not inst_id:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Debes indicar el instrumento bancario de salida.")
    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == inst_id, InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Instrumento bancario no encontrado.")

    fecha_op = datos.fecha_pago or obtener_fecha_hoy()
    tasa_reciente = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_op)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    tasa_bcv_dia = Decimal(str(tasa_reciente.tasa_bcv)) if tasa_reciente and tasa_reciente.tasa_bcv else Decimal("0")
    tasa_usdt_dia = Decimal(str(tasa_reciente.tasa_usdt)) if tasa_reciente and tasa_reciente.tasa_usdt else Decimal(str(vuelto.tasa_usdt_aplicada or 0))

    tipo_tasa_op = (datos.tipo_tasa or "ORIGINAL").upper()
    if tipo_tasa_op == "BCV":
        if tasa_bcv_dia <= 0:
            raise HTTPException(status_code=400, detail="No hay tasa BCV registrada para calcular el vuelto.")
        vuelto.tasa_usdt_aplicada = tasa_bcv_dia
        vuelto.monto_bs = _q2(Decimal(vuelto.monto_usd or 0) * tasa_bcv_dia)
    elif tipo_tasa_op == "USDT":
        if tasa_usdt_dia <= 0:
            raise HTTPException(status_code=400, detail="No hay tasa USDT registrada para calcular el vuelto.")
        vuelto.tasa_usdt_aplicada = tasa_usdt_dia
        vuelto.monto_bs = _q2(Decimal(vuelto.monto_usd or 0) * tasa_usdt_dia)
    elif tipo_tasa_op == "BS_EXACTO":
        if datos.monto_bs_override is None or Decimal(datos.monto_bs_override) <= 0:
            raise HTTPException(status_code=422, detail="Debes indicar un monto_bs_override mayor a 0 para BS_EXACTO.")
        vuelto.monto_bs = _q2(datos.monto_bs_override)
        if Decimal(vuelto.monto_usd or 0) > 0:
            vuelto.tasa_usdt_aplicada = _q2(vuelto.monto_bs / Decimal(vuelto.monto_usd))

    es_bs = inst.moneda == MonedaInstrumento.BS.value
    monto_origen = _q2(vuelto.monto_bs) if es_bs else _q2(vuelto.monto_usd)
    numero_vta = vuelto.venta.numero_venta if vuelto.venta else f"#{vuelto.venta_id}"

    pago = Pago(
        venta_id=vuelto.venta_id,
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.GASTO.value,
        monto_moneda_origen=monto_origen,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa_bcv_dia,
        tasa_usdt_dia=Decimal(vuelto.tasa_usdt_aplicada or 0),
        usd_nominal=_q2(vuelto.monto_usd),
        usd_real=_q2(vuelto.monto_usd),
        cubre_promo_usd=Decimal("0"),
        referencia=datos.referencia_pago.strip() or f"VUELTO-PM-{numero_vta}",
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        conciliado=True,
        anulado=False,
        categoria="Vuelto Pago Móvil",
        origen_tipo="VUELTO_PAGO_MOVIL",
        origen_id=vuelto.id,
        nota=datos.nota.strip() or f"Pago de vuelto Pago Móvil nota {numero_vta} ({vuelto.telefono_destino})",
    )
    bd.add(pago)
    bd.flush()

    vuelto.estado = "PAGADO"
    vuelto.fecha_pago = fecha_op
    vuelto.instrumento_pago_id = inst.id
    vuelto.pago_id = pago.id
    vuelto.referencia_pago = pago.referencia
    vuelto.pagado_por_id = usuario_actual.id
    if datos.nota.strip():
        vuelto.nota = f"{vuelto.nota} | {datos.nota.strip()}".strip(" |")

    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_op,
        descripcion=f"Pago Vuelto Pago Móvil {numero_vta}",
        origen_tipo="VUELTO_PAGO_MOVIL",
        origen_id=vuelto.id,
        lineas=[
            {
                "cuenta_codigo": "2.1.01",
                "debe_usd": _q2(vuelto.monto_usd),
                "haber_usd": Decimal("0"),
                "nota": f"Cancelación vuelto Pago Móvil {numero_vta}",
            },
            {
                "cuenta_codigo": "1.1.01",
                "debe_usd": Decimal("0"),
                "haber_usd": _q2(vuelto.monto_usd),
                "nota": f"Egreso {inst.nombre} ({pago.referencia})",
            },
        ],
    )

    bd.commit()
    bd.refresh(vuelto)
    return _serializar_vuelto(vuelto)


# ==============================================================================
# 2. EQUIPOS DE VENTAS, METAS ($20,000 GLOBAL), DASHBOARD VIVO Y EXCEL
# ==============================================================================

def asegurar_equipos_ventas_base(bd: Session) -> list[EquipoVentas]:
    existentes = bd.query(EquipoVentas).order_by(EquipoVentas.id.asc()).all()
    if existentes:
        return existentes
    sucs = bd.query(Sucursal).order_by(Sucursal.id.asc()).all()
    suc_fm = next((s for s in sucs if "free" in s.nombre.lower()), sucs[0] if sucs else None)
    suc_gb = next((s for s in sucs if "gran" in s.nombre.lower()), sucs[1] if len(sucs) > 1 else suc_fm)
    e1 = EquipoVentas(
        codigo="EQUIPO_A",
        nombre="Equipo A · Free Market",
        sucursal_id=suc_fm.id if suc_fm else None,
        meta_mensual_usd=Decimal("10000.00"),
        color_hex="#0FA8E0",
        activo=True,
    )
    e2 = EquipoVentas(
        codigo="EQUIPO_B",
        nombre="Equipo B · Gran Bazar",
        sucursal_id=suc_gb.id if suc_gb else None,
        meta_mensual_usd=Decimal("10000.00"),
        color_hex="#1F3673",
        activo=True,
    )
    bd.add_all([e1, e2])
    bd.commit()
    return [e1, e2]


def _resolver_equipo_de_venta(
    venta: Venta,
    equipos: list[EquipoVentas],
    mapa_usuario_equipo: dict[int, int],
) -> int | None:
    if venta.asesor_id and venta.asesor_id in mapa_usuario_equipo:
        return mapa_usuario_equipo[venta.asesor_id]
    for eq in equipos:
        if eq.sucursal_id and venta.sucursal_id == eq.sucursal_id:
            return eq.id
    return equipos[0].id if equipos else None


def _calcular_metricas_equipos(
    bd: Session,
    fecha_inicio: date,
    fecha_fin: date,
) -> dict[str, Any]:
    equipos = asegurar_equipos_ventas_base(bd)
    usuarios = bd.query(Usuario).filter(Usuario.activo.is_(True)).all()
    mapa_usuario_equipo = {
        u.id: u.equipo_ventas_id for u in usuarios if getattr(u, "equipo_ventas_id", None) is not None
    }

    ventas_periodo = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.detalles),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha >= fecha_inicio,
            Venta.fecha <= fecha_fin,
        )
        .order_by(Venta.fecha.desc(), Venta.id.desc())
        .all()
    )

    acum_equipo: dict[int, dict[str, Any]] = {
        eq.id: {
            "ventas_count": 0,
            "equipos_vendidos": 0,
            "total_usd": Decimal("0.00"),
        }
        for eq in equipos
    }
    acum_asesor: dict[int, dict[str, Any]] = {}

    for v in ventas_periodo:
        monto_v = Decimal(v.total_promo_usd or 0)
        eq_id = _resolver_equipo_de_venta(v, equipos, mapa_usuario_equipo)
        unidades_eq = sum(1 for d in (v.detalles or []) if d.equipo_id is not None)
        if eq_id is not None and eq_id in acum_equipo:
            acum_equipo[eq_id]["ventas_count"] += 1
            acum_equipo[eq_id]["equipos_vendidos"] += unidades_eq
            acum_equipo[eq_id]["total_usd"] += monto_v

        aid = v.asesor_id or 0
        if aid not in acum_asesor:
            acum_asesor[aid] = {
                "asesor_id": v.asesor_id,
                "nombre": v.asesor.nombre if v.asesor else "Tienda",
                "equipo_id": eq_id,
                "ventas_count": 0,
                "total_usd": Decimal("0.00"),
            }
        acum_asesor[aid]["ventas_count"] += 1
        acum_asesor[aid]["total_usd"] += monto_v

    meta_global = sum((Decimal(eq.meta_mensual_usd or 0) for eq in equipos if eq.activo), Decimal("0.00"))
    total_global = sum((Decimal(v.total_promo_usd or 0) for v in ventas_periodo), Decimal("0.00"))
    pct_global = float((total_global / meta_global * Decimal("100")).quantize(Decimal("0.01"))) if meta_global > 0 else 0.0

    equipos_out = []
    for eq in equipos:
        stat = acum_equipo.get(eq.id, {"ventas_count": 0, "equipos_vendidos": 0, "total_usd": Decimal("0.00")})
        meta_eq = Decimal(eq.meta_mensual_usd or 0)
        tot_eq = stat["total_usd"]
        pct_eq = float((tot_eq / meta_eq * Decimal("100")).quantize(Decimal("0.01"))) if meta_eq > 0 else 0.0
        miembros = [
            {"id": u.id, "nombre": u.nombre, "rol": u.rol}
            for u in usuarios
            if getattr(u, "equipo_ventas_id", None) == eq.id
        ]
        equipos_out.append(
            {
                "id": eq.id,
                "codigo": eq.codigo,
                "nombre": eq.nombre,
                "lider_id": eq.lider_id,
                "lider_nombre": eq.lider.nombre if eq.lider else None,
                "sucursal_id": eq.sucursal_id,
                "sucursal_nombre": eq.sucursal.nombre if eq.sucursal else None,
                "color_hex": eq.color_hex,
                "activo": eq.activo,
                "meta_mensual_usd": _r2(meta_eq),
                "total_vendido_usd": _r2(tot_eq),
                "falta_meta_usd": _r2(max(Decimal("0.00"), meta_eq - tot_eq)),
                "progreso_porcentaje": pct_eq,
                "cantidad_ventas": stat["ventas_count"],
                "equipos_vendidos": stat["equipos_vendidos"],
                "miembros": miembros,
            }
        )

    ranking = sorted(
        [
            {
                "asesor_id": r["asesor_id"],
                "nombre": r["nombre"],
                "equipo_id": r["equipo_id"],
                "cantidad_ventas": r["ventas_count"],
                "total_usd": _r2(r["total_usd"]),
            }
            for r in acum_asesor.values()
        ],
        key=lambda x: x["total_usd"],
        reverse=True,
    )

    return {
        "fecha_inicio": fecha_inicio.isoformat(),
        "fecha_fin": fecha_fin.isoformat(),
        "meta_global_usd": _r2(meta_global),
        "total_global_usd": _r2(total_global),
        "falta_meta_global_usd": _r2(max(Decimal("0.00"), meta_global - total_global)),
        "progreso_global_porcentaje": pct_global,
        "cantidad_ventas_periodo": len(ventas_periodo),
        "equipos": equipos_out,
        "ranking_asesores": ranking,
        "ventas_periodo": ventas_periodo,
    }


@enrutador.get("/api/ventas/equipos-metas")
def obtener_equipos_y_metas(
    anio: int | None = Query(default=None),
    mes: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_VENTAS_VIVO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve los 2 equipos de ventas, sus metas configurables (global $20,000.00) y avance del mes."""
    hoy = obtener_fecha_hoy()
    y = anio or hoy.year
    m = mes or hoy.month
    inicio = date(y, m, 1)
    fin = date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)
    from datetime import timedelta

    fin_mes = fin - timedelta(days=1)
    res = _calcular_metricas_equipos(bd, inicio, fin_mes)
    res.pop("ventas_periodo", None)
    return res


class ActualizarEquipoMetaEntrada(BaseModel):
    nombre: str | None = Field(default=None, min_length=2, max_length=120)
    lider_id: int | None = None
    sucursal_id: int | None = None
    meta_mensual_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    color_hex: str | None = Field(default=None, max_length=20)
    activo: bool | None = None


@enrutador.put("/api/ventas/equipos-metas/{equipo_id}")
def actualizar_equipo_meta(
    equipo_id: int,
    datos: ActualizarEquipoMetaEntrada,
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Permite a DIRECCION o ADMINISTRACION configurar nombre, líder y meta mensual de cada equipo."""
    asegurar_equipos_ventas_base(bd)
    eq = bd.query(EquipoVentas).filter(EquipoVentas.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo de ventas no encontrado.")
    if datos.nombre is not None:
        eq.nombre = datos.nombre.strip()
    if datos.lider_id is not None:
        eq.lider_id = datos.lider_id
    if datos.sucursal_id is not None:
        eq.sucursal_id = datos.sucursal_id
    if datos.meta_mensual_usd is not None:
        eq.meta_mensual_usd = _q2(datos.meta_mensual_usd)
    if datos.color_hex is not None:
        eq.color_hex = datos.color_hex.strip()
    if datos.activo is not None:
        eq.activo = datos.activo
    bd.commit()
    bd.refresh(eq)
    return {
        "id": eq.id,
        "codigo": eq.codigo,
        "nombre": eq.nombre,
        "lider_id": eq.lider_id,
        "sucursal_id": eq.sucursal_id,
        "meta_mensual_usd": _r2(eq.meta_mensual_usd),
        "color_hex": eq.color_hex,
        "activo": eq.activo,
    }


@enrutador.get("/api/ventas/dashboard-vivo")
def dashboard_ventas_en_vivo(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_VENTAS_VIVO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Dashboard en tiempo real optimizado para TV / Líder de Ventas (sin exponer costos internos)."""
    from datetime import timedelta

    hoy = obtener_fecha_hoy()
    inicio_mes = date(hoy.year, hoy.month, 1)
    fin_mes = date(hoy.year + (1 if hoy.month == 12 else 0), 1 if hoy.month == 12 else hoy.month + 1, 1) - timedelta(days=1)

    res = _calcular_metricas_equipos(bd, inicio_mes, fin_mes)
    ventas_mes: list[Venta] = res.pop("ventas_periodo")

    ventas_hoy = [v for v in ventas_mes if v.fecha == hoy]
    total_hoy_usd = sum((Decimal(v.total_promo_usd or 0) for v in ventas_hoy), Decimal("0.00"))
    equipos_hoy = sum(sum(1 for d in (v.detalles or []) if d.equipo_id is not None) for v in ventas_hoy)

    ultimas_ventas = [
        {
            "id": v.id,
            "numero_venta": v.numero_venta,
            "fecha": v.fecha.isoformat(),
            "hora": v.creado_en.strftime("%H:%M") if v.creado_en else "",
            "sucursal": v.sucursal.nombre if v.sucursal else "",
            "asesor": v.asesor.nombre if v.asesor else "Tienda",
            "cliente": v.cliente.nombre if v.cliente else "Cliente general",
            "total_usd": _r2(v.total_promo_usd),
            "items_count": len(v.detalles or []),
            "origen_venta": getattr(v, "origen_venta", "PASILLO") or "PASILLO",
            "es_cashea": bool(getattr(v, "es_cashea", False)),
        }
        for v in ventas_mes[:15]
    ]

    return {
        **res,
        "fecha_hoy": hoy.isoformat(),
        "ventas_hoy_count": len(ventas_hoy),
        "ventas_hoy_usd": _r2(total_hoy_usd),
        "equipos_vendidos_hoy": equipos_hoy,
        "ultimas_ventas": ultimas_ventas,
    }


@enrutador.get("/api/ventas/reporte-excel")
def exportar_reporte_ventas_excel(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_VENTAS_VIVO)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    """Exporta reporte Excel (.xlsx) de ventas del período. Oculta costos para roles sin permiso de costos."""
    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or date(hoy.year, hoy.month, 1)
    f_fin = fecha_fin or hoy
    ver_costos = puede_ver_costos(usuario_actual.rol)

    q = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.detalles),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
        )
    )
    if sucursal_id is not None:
        q = q.filter(Venta.sucursal_id == sucursal_id)
    ventas = q.order_by(Venta.fecha.desc(), Venta.id.desc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Ventas MegaLaptop"

    encabezados = [
        "Fecha",
        "N° Nota",
        "Sede",
        "Asesor",
        "Cliente",
        "Origen",
        "Cashea",
        "Sin Cargador",
        "Total Promo (USD)",
        "Total Regular (USD)",
        "Estado",
    ]
    if ver_costos:
        encabezados.extend(["Costo Total (USD)", "Margen Bruto (USD)"])

    ws.append(encabezados)
    header_fill = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for v in ventas:
        fila: list[Any] = [
            v.fecha.isoformat(),
            v.numero_venta,
            v.sucursal.nombre if v.sucursal else "",
            v.asesor.nombre if v.asesor else "Tienda",
            v.cliente.nombre if v.cliente else "Cliente general",
            getattr(v, "origen_venta", "PASILLO") or "PASILLO",
            "Sí" if getattr(v, "es_cashea", False) else "No",
            "Sí" if getattr(v, "sin_cargador", False) else "No",
            _r2(v.total_promo_usd),
            _r2(v.total_regular_usd),
            v.estado,
        ]
        if ver_costos:
            costo = sum((Decimal(d.costo_total_snapshot_usd or 0) for d in (v.detalles or [])), Decimal("0.00"))
            margen = Decimal(v.total_promo_usd or 0) - costo
            fila.extend([_r2(costo), _r2(margen)])
        ws.append(fila)

    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 36)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    nombre_archivo = f"MegaLaptop_Ventas_{f_ini.isoformat()}_{f_fin.isoformat()}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )
