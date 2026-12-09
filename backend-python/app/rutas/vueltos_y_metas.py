from __future__ import annotations

import io
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload, selectinload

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


ROLES_EXPORTAR_VENTAS = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.DIRECTOR,
    RolUsuario.LIDER_VENTAS,
    RolUsuario.LIDER,
    RolUsuario.ENCARGADO_TIENDA,
)


def _aplicar_estilo_hoja_ventas(
    ws: Any,
    encabezados: list[str],
    cols_usd: set[int],
    cols_monto: set[int] | None = None,
    cols_tasa: set[int] | None = None,
    cols_pct: set[int] | None = None,
    cols_sumar: set[int] | None = None,
    etiqueta_total_col: int = 1,
) -> None:
    """Aplica estilo corporativo MegaLaptop, formatos numéricos, autofiltro y fila de totales."""
    cols_monto = cols_monto or set()
    cols_tasa = cols_tasa or set()
    cols_pct = cols_pct or set()
    cols_sumar = cols_sumar or set()

    header_fill = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=10)
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    total_fill = PatternFill(start_color="EEF4FB", end_color="EEF4FB", fill_type="solid")
    total_font = Font(bold=True, color="1F3673", size=10)
    thin_side = Side(style="thin", color="E2E8F0")
    med_navy = Side(style="medium", color="1F3673")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    total_border = Border(left=thin_side, right=thin_side, top=med_navy, bottom=med_navy)

    ws.row_dimensions[1].height = 28
    for col_idx, cell in enumerate(ws[1], start=1):
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = cell_border

    ultima_fila_datos = ws.max_row
    for r_idx in range(2, ultima_fila_datos + 1):
        es_par = r_idx % 2 == 0
        for c_idx in range(1, len(encabezados) + 1):
            cell = ws.cell(row=r_idx, column=c_idx)
            cell.border = cell_border
            if es_par:
                cell.fill = zebra_fill
            if c_idx in cols_usd:
                cell.number_format = "$#,##0.00"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in cols_monto:
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in cols_tasa:
                cell.number_format = "#,##0.0000"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in cols_pct:
                cell.number_format = "0.0%"
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(vertical="center", wrap_text=False)

    if ultima_fila_datos >= 2 and cols_sumar:
        fila_tot = ultima_fila_datos + 1
        ws.row_dimensions[fila_tot].height = 24
        for c_idx in range(1, len(encabezados) + 1):
            cell = ws.cell(row=fila_tot, column=c_idx)
            cell.fill = total_fill
            cell.font = total_font
            cell.border = total_border
            if c_idx == etiqueta_total_col:
                cell.value = f"TOTALES ({ultima_fila_datos - 1})"
                cell.alignment = Alignment(horizontal="left", vertical="center")
            elif c_idx in cols_sumar:
                col_ltr = get_column_letter(c_idx)
                cell.value = f"=SUM({col_ltr}2:{col_ltr}{ultima_fila_datos})"
                if c_idx in cols_usd:
                    cell.number_format = "$#,##0.00"
                elif c_idx in cols_monto:
                    cell.number_format = "#,##0.00"
                else:
                    cell.number_format = "#,##0"
                cell.alignment = Alignment(horizontal="right", vertical="center")

    ws.freeze_panes = "A2"
    if ws.max_row >= 1 and len(encabezados) >= 1:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(encabezados))}{ultima_fila_datos}"

    for c_idx in range(1, len(encabezados) + 1):
        col_ltr = get_column_letter(c_idx)
        max_len = len(str(encabezados[c_idx - 1]))
        for r_idx in range(2, ultima_fila_datos + 1):
            val = ws.cell(row=r_idx, column=c_idx).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        ws.column_dimensions[col_ltr].width = min(max(max_len + 3, 12), 46)


@enrutador.get("/api/ventas/reporte-excel")
def exportar_reporte_ventas_excel(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    incluir_anuladas: bool = Query(default=False),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_EXPORTAR_VENTAS)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    """Exporta reporte Excel (.xlsx) completo de ventas en 3 hojas: Resumen, Detalle de Ítems y Detalle de Pagos."""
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
            joinedload(Venta.tecnico),
            selectinload(Venta.detalles).joinedload(VentaDetalle.equipo),
            selectinload(Venta.detalles).joinedload(VentaDetalle.articulo),
            selectinload(Venta.pagos).joinedload(Pago.instrumento),
            selectinload(Venta.cuentas_por_cobrar),
        )
        .filter(
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
        )
    )
    if not incluir_anuladas:
        q = q.filter(Venta.estado != EstadoVenta.ANULADA.value)
    if sucursal_id is not None:
        q = q.filter(Venta.sucursal_id == sucursal_id)

    ventas = q.order_by(Venta.fecha.desc(), Venta.id.desc()).all()

    if busqueda and busqueda.strip():
        needle = busqueda.strip().lower()
        ventas = [
            v
            for v in ventas
            if needle in (v.numero_venta or "").lower()
            or needle in (v.cliente.nombre if v.cliente else "").lower()
            or needle in (v.asesor.nombre if v.asesor else "").lower()
            or needle in (v.sucursal.nombre if v.sucursal else "").lower()
            or any(
                needle in (d.descripcion or "").lower()
                or needle in (d.equipo.serial if d.equipo else "").lower()
                or needle in (d.articulo.sku if d.articulo else "").lower()
                for d in (v.detalles or [])
            )
        ]

    wb = Workbook()

    # ==========================================================================
    # HOJA 1: RESUMEN DE VENTAS (1 fila por nota de venta)
    # ==========================================================================
    ws_res = wb.active
    ws_res.title = "Resumen de Ventas"

    enc_res = [
        "Fecha",
        "N° Nota",
        "Sede",
        "Estado",
        "Tipo Doc.",
        "N° Control",
        "Cliente",
        "Cédula / RIF",
        "Teléfono",
        "Asesor",
        "Técnico",
        "Canal / Origen",
        "Tipo Entrega",
        "Cant. Ítems",
        "Productos / Seriales (Resumen)",
        "Métodos de Pago (Resumen)",
        "Total Promo (USD)",
        "Total Regular (USD)",
        "Cobrado (USD Real)",
        "Saldo CxC (USD)",
        "Cashea",
        "Cashea Inicial (USD)",
        "Cashea Financiado (USD)",
        "Vuelto Caja Chica (USD)",
        "Tasa BCV",
        "Tasa USDT",
        "Sin Cargador",
        "Observaciones / Nota",
    ]
    if ver_costos:
        enc_res.extend(["Costo Total (USD)", "Margen Bruto (USD)", "% Margen"])

    ws_res.append(enc_res)

    # ==========================================================================
    # HOJA 2: DETALLE DE ÍTEMS (1 fila por equipo / componente / servicio)
    # ==========================================================================
    ws_items = wb.create_sheet(title="Detalle de Ítems")
    enc_items = [
        "Fecha",
        "N° Nota",
        "Sede",
        "Asesor",
        "Cliente",
        "Estado Venta",
        "Tipo Ítem",
        "Serial / SKU",
        "Descripción / Modelo",
        "Especificaciones",
        "Cantidad",
        "Precio Promo Unit. (USD)",
        "Precio Regular Unit. (USD)",
        "Precio Pactado (USD)",
        "Subtotal Promo (USD)",
    ]
    if ver_costos:
        enc_items.extend(["Costo Total Ítem (USD)", "Margen Ítem (USD)"])

    ws_items.append(enc_items)

    # ==========================================================================
    # HOJA 3: DETALLE DE PAGOS (1 fila por pago registrado)
    # ==========================================================================
    ws_pagos = wb.create_sheet(title="Detalle de Pagos")
    enc_pagos = [
        "Fecha Venta",
        "Fecha Pago",
        "N° Nota",
        "Sede",
        "Cliente",
        "Instrumento / Banco / Caja",
        "Moneda",
        "Monto Original",
        "Tasa BCV",
        "Tasa USDT",
        "USD Nominal (USD)",
        "USD Real (USD)",
        "Cubre Promo (USD)",
        "Referencia",
        "Estado Verificación",
        "Conciliado",
        "Nota Pago",
    ]
    ws_pagos.append(enc_pagos)

    for v in ventas:
        detalles = list(v.detalles or [])
        pagos_activos = [p for p in (v.pagos or []) if not getattr(p, "anulado", False)]
        cxc_pend = sum(
            (Decimal(c.saldo_pendiente_usd or 0) for c in (v.cuentas_por_cobrar or []) if c.estado != "ANULADA"),
            Decimal("0.00"),
        )
        cobrado_real = sum((Decimal(p.usd_real or 0) for p in pagos_activos), Decimal("0.00"))
        cant_items = sum(int(d.cantidad or 1) for d in detalles)

        # Resumen legible de productos / seriales
        resumen_prods: list[str] = []
        for d in detalles:
            qty = int(d.cantidad or 1)
            desc = (d.descripcion or d.descripcion_servicio or "").strip()
            if d.equipo is not None:
                ident = f"SN: {d.equipo.serial}"
                desc = desc or d.equipo.modelo or "Equipo"
            elif d.articulo is not None:
                ident = f"SKU: {d.articulo.sku}"
                desc = desc or d.articulo.nombre or "Componente"
            else:
                ident = "Servicio"
            pref = f"{qty}x " if qty > 1 else ""
            resumen_prods.append(f"{pref}{desc} ({ident})")

        # Resumen legible de métodos de pago
        resumen_pagos: list[str] = []
        for p in pagos_activos:
            inst_nom = p.instrumento.nombre if p.instrumento else "Pago"
            ref_txt = f" Ref:{p.referencia}" if (p.referencia or "").strip() else ""
            resumen_pagos.append(f"{inst_nom}: {p.moneda} {_r2(p.monto_moneda_origen):,.2f}{ref_txt}")
        if not resumen_pagos and cxc_pend > Decimal("0.00"):
            resumen_pagos.append(f"Crédito / CxC (${_r2(cxc_pend):,.2f})")

        cliente_nom = v.cliente.nombre if v.cliente else "Cliente general"
        cliente_doc = ""
        cliente_tel = ""
        if v.cliente:
            cliente_doc = (v.cliente.rif_cedula or v.cliente.documento or "").strip()
            cliente_tel = (v.cliente.telefono or "").strip()

        tasa_bcv = float(v.tasa_bcv_aplicada or v.tasa_bcv_snapshot or 0)
        tasa_usdt = float(v.tasa_usdt_aplicada or v.tasa_usdt_snapshot or 0)
        canal_origen = f"{v.canal_visita or 'Tienda'} / {getattr(v, 'origen_venta', 'PASILLO') or 'PASILLO'}"

        fila_res: list[Any] = [
            v.fecha.isoformat(),
            v.numero_venta,
            v.sucursal.nombre if v.sucursal else "",
            v.estado,
            "Factura" if getattr(v, "es_factura", False) else "Nota",
            getattr(v, "numero_control", "") or "",
            cliente_nom,
            cliente_doc,
            cliente_tel,
            v.asesor.nombre if v.asesor else "Tienda",
            v.tecnico.nombre if v.tecnico else "",
            canal_origen,
            v.tipo_entrega or "Tienda",
            cant_items,
            " | ".join(resumen_prods),
            " | ".join(resumen_pagos),
            _r2(v.total_promo_usd),
            _r2(v.total_regular_usd),
            _r2(cobrado_real),
            _r2(cxc_pend),
            "Sí" if getattr(v, "es_cashea", False) else "No",
            _r2(getattr(v, "cashea_inicial_usd", 0)),
            _r2(getattr(v, "cashea_financiado_usd", 0)),
            _r2(getattr(v, "vuelto_caja_chica_usd", 0)),
            tasa_bcv,
            tasa_usdt,
            "Sí" if getattr(v, "sin_cargador", False) else "No",
            (v.nota or "").strip(),
        ]
        if ver_costos:
            costo = sum((Decimal(d.costo_total_snapshot_usd or 0) for d in detalles), Decimal("0.00"))
            total_promo = Decimal(v.total_promo_usd or 0)
            margen = total_promo - costo
            pct_margen = float(margen / total_promo) if total_promo > Decimal("0.00") else 0.0
            fila_res.extend([_r2(costo), _r2(margen), pct_margen])
        ws_res.append(fila_res)

        # Poblar Hoja 2: Detalle de Ítems
        for d in detalles:
            qty = int(d.cantidad or 1)
            if d.equipo is not None:
                tipo_item = "Equipo"
                ident = d.equipo.serial or ""
                desc = (d.descripcion or d.equipo.modelo or "").strip()
                espec = " · ".join(
                    p for p in [d.equipo.configuracion, d.equipo.ram_detectada, d.equipo.disco_detectado] if (p or "").strip()
                )
            elif d.articulo is not None:
                tipo_item = "Componente / Accesorio"
                ident = d.articulo.sku or ""
                desc = (d.descripcion or d.articulo.nombre or "").strip()
                espec = ""
            else:
                tipo_item = "Servicio"
                ident = ""
                desc = (d.descripcion or d.descripcion_servicio or "Servicio").strip()
                espec = (d.descripcion_servicio or "").strip()

            p_promo_unit = Decimal(d.precio_promo_usd or 0)
            p_reg_unit = Decimal(d.precio_regular_usd or 0)
            p_pactado = Decimal(d.precio_pactado_usd) if d.precio_pactado_usd is not None else p_promo_unit
            subtotal_promo = p_pactado * Decimal(qty)

            fila_item: list[Any] = [
                v.fecha.isoformat(),
                v.numero_venta,
                v.sucursal.nombre if v.sucursal else "",
                v.asesor.nombre if v.asesor else "Tienda",
                cliente_nom,
                v.estado,
                tipo_item,
                ident,
                desc,
                espec,
                qty,
                _r2(p_promo_unit),
                _r2(p_reg_unit),
                _r2(p_pactado),
                _r2(subtotal_promo),
            ]
            if ver_costos:
                c_item = Decimal(d.costo_total_snapshot_usd or 0)
                m_item = subtotal_promo - c_item
                fila_item.extend([_r2(c_item), _r2(m_item)])
            ws_items.append(fila_item)

        # Poblar Hoja 3: Detalle de Pagos
        for p in pagos_activos:
            ws_pagos.append(
                [
                    v.fecha.isoformat(),
                    p.fecha.isoformat() if p.fecha else v.fecha.isoformat(),
                    v.numero_venta,
                    v.sucursal.nombre if v.sucursal else "",
                    cliente_nom,
                    p.instrumento.nombre if p.instrumento else "",
                    p.moneda,
                    _r2(p.monto_moneda_origen),
                    float(p.tasa_bcv_dia or 0),
                    float(p.tasa_usdt_dia or 0),
                    _r2(p.usd_nominal),
                    _r2(p.usd_real),
                    _r2(p.cubre_promo_usd),
                    (p.referencia or "").strip(),
                    p.estado_verificacion,
                    "Sí" if p.conciliado else "No",
                    (p.nota or "").strip(),
                ]
            )

    # Aplicar estilos, formatos numéricos y totales por hoja
    cols_usd_res = {17, 18, 19, 20, 22, 23, 24}
    cols_sum_res = {14, 17, 18, 19, 20, 22, 23, 24}
    cols_pct_res: set[int] = set()
    if ver_costos:
        cols_usd_res.update({29, 30})
        cols_sum_res.update({29, 30})
        cols_pct_res.add(31)
    _aplicar_estilo_hoja_ventas(
        ws_res,
        enc_res,
        cols_usd=cols_usd_res,
        cols_tasa={25, 26},
        cols_pct=cols_pct_res,
        cols_sumar=cols_sum_res,
        etiqueta_total_col=1,
    )

    cols_usd_items = {12, 13, 14, 15}
    cols_sum_items = {11, 15}
    if ver_costos:
        cols_usd_items.update({16, 17})
        cols_sum_items.update({16, 17})
    _aplicar_estilo_hoja_ventas(
        ws_items,
        enc_items,
        cols_usd=cols_usd_items,
        cols_sumar=cols_sum_items,
        etiqueta_total_col=1,
    )

    _aplicar_estilo_hoja_ventas(
        ws_pagos,
        enc_pagos,
        cols_usd={11, 12, 13},
        cols_monto={8},
        cols_tasa={9, 10},
        cols_sumar={11, 12, 13},
        etiqueta_total_col=1,
    )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    nombre_archivo = f"MegaLaptop_Ventas_Detallado_{f_ini.isoformat()}_{f_fin.isoformat()}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )
