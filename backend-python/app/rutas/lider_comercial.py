from __future__ import annotations

import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, EstadoSucursal, RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import (
    EstadoComision,
    EstadoVenta,
    OrigenVenta,
    Pago,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario
from app.modelos_operaciones import DemandaSinStock
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_roles


enrutador = APIRouter(prefix="/api/ventas", tags=["Panel Líder Comercial y Demanda"])

TZ_CARACAS = ZoneInfo("America/Caracas")

ROLES_LIDER_COMERCIAL: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.LIDER.value,
)

ROLES_DEMANDA_ESCRITURA: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.LIDER.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.ASESORA.value,
)

ORIGENES_VENTA: tuple[str, ...] = (
    "LEAD",
    "PASILLO",
    "REFERIDO",
    "INSTAGRAM",
    "WHATSAPP",
    "RECOMPRA",
    "OTRO",
)

CATEGORIAS_DEMANDA: tuple[str, ...] = (
    "LAPTOP",
    "IPAD_TABLET",
    "COMPONENTE",
    "ACCESORIO",
    "OTRO",
)

MEDIOS_CONTACTO_DEMANDA: tuple[str, ...] = (
    "WHATSAPP",
    "INSTAGRAM",
    "PASILLO_TIENDA",
    "TIKTOK",
    "FACEBOOK",
    "LLAMADA",
    "REFERIDO",
    "OTRO",
)


def _q2(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal | float | int | None) -> float:
    return float(_q2(v))


def _norm_texto(txt: str | None) -> str:
    s = str(txt or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def _normalizar_origen(venta: Venta) -> str:
    raw = (getattr(venta, "origen_venta", "") or "").strip().upper()
    if raw in ORIGENES_VENTA:
        return raw
    canal = _norm_texto(getattr(venta, "canal_visita", ""))
    if "lead" in canal:
        return "LEAD"
    if "instagram" in canal or "ig" == canal:
        return "INSTAGRAM"
    if "whatsapp" in canal or "ws" == canal:
        return "WHATSAPP"
    if "referido" in canal:
        return "REFERIDO"
    if "recompra" in canal:
        return "RECOMPRA"
    if "pasillo" in canal or "tienda" in canal:
        return "PASILLO"
    return raw if raw else "OTRO"


def _resolver_sucursal_id(bd: Session, sucursal_id: int | None, sucursal: str | None) -> tuple[int | None, str]:
    if sucursal_id is not None:
        s = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        return (s.id, s.nombre) if s else (-1, sucursal or "")
    if sucursal and sucursal.strip() and sucursal.strip().upper() != "TODAS":
        obj = _norm_texto(sucursal)
        for s in bd.query(Sucursal).all():
            if _norm_texto(s.nombre) == obj or obj in _norm_texto(s.nombre):
                return s.id, s.nombre
        return -1, sucursal.strip()
    return None, "Todas las Sedes"


def _calcular_pct_y_comision(venta: Venta, origen_norm: str) -> tuple[Decimal, Decimal]:
    from app.servicios.nomina_calculo import obtener_porcentaje_comision_empleado

    total = _q2(venta.total_promo_usd)
    asesor = venta.asesor
    if asesor is None or total <= Decimal("0"):
        return Decimal("0.00"), Decimal("0.00")
    pct_100 = obtener_porcentaje_comision_empleado(asesor, origen_norm)
    return pct_100, _q2(total * (pct_100 / Decimal("100")))


def _descripcion_linea_venta(det: VentaDetalle) -> tuple[str, str]:
    if det.equipo is not None:
        partes = [det.equipo.modelo or det.descripcion or "Equipo"]
        if det.equipo.configuracion:
            partes.append(det.equipo.configuracion)
        return " · ".join(p for p in partes if p), det.equipo.serial or ""
    if det.articulo is not None:
        nombre = det.articulo.nombre or det.descripcion or "Producto"
        return nombre, det.articulo.sku or ""
    return (det.descripcion or det.descripcion_servicio or "Artículo"), ""


def _estilo_encabezado_xlsx(ws, fila: int, num_cols: int) -> None:
    fill = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    font = Font(bold=True, color="FFFFFF", size=10)
    for col in range(1, num_cols + 1):
        c = ws.cell(row=fila, column=col)
        c.fill = fill
        c.font = font
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[fila].height = 20


def _autoajustar_columnas_xlsx(ws, max_cols: int) -> None:
    for idx in range(1, max_cols + 1):
        col_letter = get_column_letter(idx)
        max_len = 12
        for cell in ws[col_letter]:
            if cell.value is not None:
                max_len = max(max_len, len(str(cell.value)))
        ws.column_dimensions[col_letter].width = min(max_len + 4, 42)


# =====================================================================
# 1. HISTORIAL DE COMISIONES POR ASESOR CON FILTRO POR ORIGEN DE VENTA
# =====================================================================


@enrutador.get("/lider/comisiones")
def obtener_comisiones_lider(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    asesor_id: int | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    equipo_ventas_id: int | None = Query(default=None),
    origen_venta: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_desde = desde or hoy.replace(day=1)
    f_hasta = hasta or hoy
    suc_id_res, _suc_nom = _resolver_sucursal_id(bd, sucursal_id, sucursal)

    consulta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha >= f_desde,
            Venta.fecha <= f_hasta,
        )
    )
    if suc_id_res is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_id_res)
    if asesor_id is not None:
        consulta = consulta.filter(Venta.asesor_id == asesor_id)

    ventas = consulta.order_by(Venta.fecha.desc(), Venta.id.desc()).all()
    origen_filtro = (origen_venta or "").strip().upper()

    resumen_map: dict[int, dict[str, Any]] = {}
    detalle: list[dict[str, Any]] = []
    totales_origen: dict[str, int] = {o: 0 for o in ORIGENES_VENTA}
    total_vendido = Decimal("0.00")
    total_comision = Decimal("0.00")
    total_liquidada = Decimal("0.00")
    total_pendiente = Decimal("0.00")

    for v in ventas:
        if equipo_ventas_id is not None:
            if not v.asesor or v.asesor.equipo_ventas_id != equipo_ventas_id:
                continue
        orig = _normalizar_origen(v)
        if origen_filtro and origen_filtro != "TODOS" and orig != origen_filtro:
            continue

        pct_aplicado, com_usd = _calcular_pct_y_comision(v, orig)
        monto_vta = _q2(v.total_promo_usd)
        est_com = (v.estado_comision or EstadoComision.PENDIENTE.value).upper()
        es_pagada = est_com == EstadoComision.PAGADA.value

        totales_origen[orig] = totales_origen.get(orig, 0) + 1
        total_vendido += monto_vta
        total_comision += com_usd
        if es_pagada:
            total_liquidada += com_usd
        else:
            total_pendiente += com_usd

        aid = v.asesor_id or 0
        anom = v.asesor.nombre if v.asesor else "Sin asesor"
        if aid not in resumen_map:
            resumen_map[aid] = {
                "asesor_id": aid,
                "asesor": anom,
                "rol": v.asesor.rol if v.asesor else "",
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "cantidad_ventas": 0,
                "monto_total_usd": Decimal("0.00"),
                "ventas_lead": 0,
                "ventas_pasillo": 0,
                "ventas_otros": 0,
                "desglose_origenes": {},
                "comision_acumulada_usd": Decimal("0.00"),
                "comision_liquidada_usd": Decimal("0.00"),
                "comision_pendiente_usd": Decimal("0.00"),
            }
        r = resumen_map[aid]
        r["cantidad_ventas"] += 1
        r["monto_total_usd"] += monto_vta
        if orig == "LEAD":
            r["ventas_lead"] += 1
        elif orig == "PASILLO":
            r["ventas_pasillo"] += 1
        else:
            r["ventas_otros"] += 1
        r["desglose_origenes"][orig] = r["desglose_origenes"].get(orig, 0) + 1
        r["comision_acumulada_usd"] += com_usd
        if es_pagada:
            r["comision_liquidada_usd"] += com_usd
        else:
            r["comision_pendiente_usd"] += com_usd

        equipos_txt = ", ".join(_descripcion_linea_venta(d)[0] for d in (v.detalles or [])) or "Venta general"
        detalle.append(
            {
                "venta_id": v.id,
                "numero_venta": v.numero_venta,
                "fecha": v.fecha.isoformat(),
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "asesor_id": aid,
                "asesor": anom,
                "cliente": v.cliente.nombre if v.cliente else "Consumidor Final",
                "equipo_producto": equipos_txt,
                "origen_venta": orig,
                "monto_venta_usd": _r2(monto_vta),
                "porcentaje_aplicado": _r2(pct_aplicado),
                "comision_usd": _r2(com_usd),
                "estado_comision": est_com,
            }
        )

    resumen_por_asesor = [
        {
            "asesor_id": x["asesor_id"],
            "asesor": x["asesor"],
            "rol": x["rol"],
            "sucursal": x["sucursal"],
            "cantidad_ventas": x["cantidad_ventas"],
            "monto_total_usd": _r2(x["monto_total_usd"]),
            "ventas_lead": x["ventas_lead"],
            "ventas_pasillo": x["ventas_pasillo"],
            "ventas_otros": x["ventas_otros"],
            "desglose_origenes": x["desglose_origenes"],
            "comision_acumulada_usd": _r2(x["comision_acumulada_usd"]),
            "comision_liquidada_usd": _r2(x["comision_liquidada_usd"]),
            "comision_pendiente_usd": _r2(x["comision_pendiente_usd"]),
        }
        for x in sorted(resumen_map.values(), key=lambda i: (-i["monto_total_usd"], i["asesor"]))
    ]

    asesores_disponibles = [
        {"id": u.id, "nombre": u.nombre, "rol": u.rol}
        for u in bd.query(Usuario)
        .filter(
            Usuario.activo.is_(True),
            Usuario.rol.in_(
                [
                    RolUsuario.ASESORA.value,
                    RolUsuario.ENCARGADO_TIENDA.value,
                    RolUsuario.LIDER.value,
                    RolUsuario.LIDER_VENTAS.value,
                    RolUsuario.TECNICO.value,
                ]
            ),
        )
        .order_by(Usuario.nombre.asc())
        .all()
    ]
    sucursales = [
        {"id": s.id, "nombre": s.nombre}
        for s in bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).order_by(Sucursal.id.asc()).all()
    ]

    return {
        "desde": f_desde.isoformat(),
        "hasta": f_hasta.isoformat(),
        "origen_filtro": origen_filtro or "TODOS",
        "origenes_disponibles": list(ORIGENES_VENTA),
        "asesores": asesores_disponibles,
        "sucursales": sucursales,
        "totales": {
            "cantidad_ventas": len(detalle),
            "monto_total_usd": _r2(total_vendido),
            "comision_total_usd": _r2(total_comision),
            "comision_liquidada_usd": _r2(total_liquidada),
            "comision_pendiente_usd": _r2(total_pendiente),
            "por_origen": totales_origen,
        },
        "resumen_por_asesor": resumen_por_asesor,
        "detalle": detalle,
    }


# =====================================================================
# 2. CIERRE DIARIO COMERCIAL (JSON, WHATSAPP, PDF Y EXCEL)
# =====================================================================


def _construir_cierre_diario_comercial(
    bd: Session,
    fecha_op: date,
    sucursal_id: int | None,
    sucursal: str | None,
) -> dict[str, Any]:
    suc_id_res, suc_nombre = _resolver_sucursal_id(bd, sucursal_id, sucursal)

    consulta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha == fecha_op,
        )
    )
    if suc_id_res is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_id_res)

    ventas = consulta.order_by(Venta.id.asc()).all()

    unidades_totales = 0
    monto_total = Decimal("0.00")
    por_origen: dict[str, dict[str, Any]] = {}
    por_metodo_pago: dict[str, Decimal] = {}
    canjes_parte_pago_usd = Decimal("0.00")
    canjes_no_liquidos: dict[str, Decimal] = {}
    asesores_map: dict[int, dict[str, Any]] = {}
    detalle: list[dict[str, Any]] = []

    for v in ventas:
        orig = _normalizar_origen(v)
        monto_v = _q2(v.total_promo_usd)
        monto_total += monto_v

        unidades_v = sum(int(d.cantidad or 1) for d in (v.detalles or [])) or 1
        unidades_totales += unidades_v

        if orig not in por_origen:
            por_origen[orig] = {"ventas": 0, "unidades": 0, "monto_usd": Decimal("0.00")}
        por_origen[orig]["ventas"] += 1
        por_origen[orig]["unidades"] += unidades_v
        por_origen[orig]["monto_usd"] += monto_v

        metodos_v: list[str] = []
        for p in (v.pagos or []):
            if p.anulado:
                continue
            nom_m = p.instrumento.nombre if p.instrumento else (p.moneda or "Pago")
            es_canje_pp = "parte de pago" in (nom_m or "").lower()
            if es_canje_pp:
                metodos_v.append("Canje (Parte de Pago · No Líquido)")
                canjes_parte_pago_usd += _q2(p.usd_nominal)
                canjes_no_liquidos[nom_m] = canjes_no_liquidos.get(nom_m, Decimal("0.00")) + _q2(p.usd_nominal)
            else:
                metodos_v.append(nom_m)
                por_metodo_pago[nom_m] = por_metodo_pago.get(nom_m, Decimal("0.00")) + _q2(p.usd_nominal)
        if v.es_cashea and _q2(v.cashea_financiado_usd) > Decimal("0"):
            metodos_v.append("Cashea (Financiado)")
            por_metodo_pago["Cashea (Financiado)"] = (
                por_metodo_pago.get("Cashea (Financiado)", Decimal("0.00")) + _q2(v.cashea_financiado_usd)
            )
        metodos_str = ", ".join(dict.fromkeys(metodos_v)) or "Contado"

        aid = v.asesor_id or 0
        anom = v.asesor.nombre if v.asesor else "Sin asesor"
        if aid not in asesores_map:
            asesores_map[aid] = {
                "asesor_id": aid,
                "asesor": anom,
                "sucursal": v.sucursal.nombre if v.sucursal else "General",
                "cantidad_ventas": 0,
                "unidades_vendidas": 0,
                "total_usd": Decimal("0.00"),
                "ventas_lead": 0,
                "ventas_pasillo": 0,
                "ventas_otros": 0,
                "meta_diaria_unidades": 2,
            }
        am = asesores_map[aid]
        am["cantidad_ventas"] += 1
        am["unidades_vendidas"] += unidades_v
        am["total_usd"] += monto_v
        if orig == "LEAD":
            am["ventas_lead"] += 1
        elif orig == "PASILLO":
            am["ventas_pasillo"] += 1
        else:
            am["ventas_otros"] += 1

        for d in (v.detalles or []):
            prod_txt, serial_sku = _descripcion_linea_venta(d)
            precio_linea = _q2((d.precio_pactado_usd or d.precio_promo_usd or Decimal("0")) * int(d.cantidad or 1))
            detalle.append(
                {
                    "venta_id": v.id,
                    "numero_nota": v.numero_venta,
                    "sucursal": v.sucursal.nombre if v.sucursal else "General",
                    "asesor": anom,
                    "cliente": v.cliente.nombre if v.cliente else "Consumidor Final",
                    "producto": prod_txt,
                    "serial": serial_sku,
                    "cantidad": int(d.cantidad or 1),
                    "origen_venta": orig,
                    "metodo_pago": metodos_str,
                    "monto_usd": _r2(precio_linea if precio_linea > 0 else monto_v),
                    "tipo_entrega": v.tipo_entrega or "Tienda",
                }
            )

    resumen_asesores = [
        {
            "asesor_id": x["asesor_id"],
            "asesor": x["asesor"],
            "sucursal": x["sucursal"],
            "cantidad_ventas": x["cantidad_ventas"],
            "unidades_vendidas": x["unidades_vendidas"],
            "total_usd": _r2(x["total_usd"]),
            "ventas_lead": x["ventas_lead"],
            "ventas_pasillo": x["ventas_pasillo"],
            "ventas_otros": x["ventas_otros"],
            "meta_diaria_unidades": x["meta_diaria_unidades"],
            "cumplimiento_meta_pct": _r2(
                (Decimal(x["unidades_vendidas"]) / Decimal(max(x["meta_diaria_unidades"], 1))) * Decimal("100")
            ),
        }
        for x in sorted(asesores_map.values(), key=lambda i: (-i["total_usd"], i["asesor"]))
    ]

    por_origen_out = {
        k: {"ventas": v["ventas"], "unidades": v["unidades"], "monto_usd": _r2(v["monto_usd"])}
        for k, v in por_origen.items()
    }
    por_metodo_out = {k: _r2(v) for k, v in sorted(por_metodo_pago.items(), key=lambda kv: -kv[1])}
    canjes_no_liq_out = {k: _r2(v) for k, v in sorted(canjes_no_liquidos.items(), key=lambda kv: -kv[1])}

    # Texto WhatsApp listo para Gerencia
    lineas_wa = [
        f"*CIERRE DIARIO COMERCIAL — MEGALAPTOP C.A.*",
        f"Fecha: {fecha_op.strftime('%d/%m/%Y')} (America/Caracas)",
        f"Sede: {suc_nombre}",
        "",
        "*RESUMEN GLOBAL*",
        f"• Ventas: {len(ventas)} | Unidades: {unidades_totales}",
        f"• Total Facturado: ${_r2(monto_total):,.2f}",
    ]
    if por_origen_out:
        orig_txt = " | ".join(f"{k}: {v['ventas']}" for k, v in por_origen_out.items())
        lineas_wa.append(f"• Por Origen: {orig_txt}")
    if por_metodo_out:
        met_txt = " | ".join(f"{k}: ${v:,.2f}" for k, v in por_metodo_out.items())
        lineas_wa.append(f"• Cobros Líquidos / Financiados: {met_txt}")
    if canjes_parte_pago_usd > Decimal("0"):
        lineas_wa.append(
            f"• Canjes / No Líquidos (Entran a Inventario): ${_r2(canjes_parte_pago_usd):,.2f}"
        )

    lineas_wa.append("")
    lineas_wa.append("*RESUMEN POR ASESOR*")
    if not resumen_asesores:
        lineas_wa.append("• Sin ventas registradas en la fecha.")
    else:
        for a in resumen_asesores:
            lineas_wa.append(
                f"• *{a['asesor']}*: {a['unidades_vendidas']} und. | ${a['total_usd']:,.2f} "
                f"(Lead: {a['ventas_lead']} / Pasillo: {a['ventas_pasillo']} / Otros: {a['ventas_otros']})"
            )

    if detalle:
        lineas_wa.append("")
        lineas_wa.append("*DETALLE DE EQUIPOS VENDIDOS*")
        for idx, d in enumerate(detalle[:40], start=1):
            sn = f" [SN: {d['serial']}]" if d["serial"] else ""
            lineas_wa.append(
                f"{idx}. {d['numero_nota']} · {d['asesor']} · {d['producto']}{sn} ({d['origen_venta']}) — ${d['monto_usd']:,.2f}"
            )

    return {
        "fecha": fecha_op.isoformat(),
        "sucursal": suc_nombre,
        "totales": {
            "cantidad_ventas": len(ventas),
            "unidades_vendidas": unidades_totales,
            "monto_total_usd": _r2(monto_total),
            "por_origen": por_origen_out,
            "por_metodo_pago": por_metodo_out,
            "canjes_parte_pago_usd": _r2(canjes_parte_pago_usd),
            "canjes_no_liquidos": canjes_no_liq_out,
        },
        "resumen_asesores": resumen_asesores,
        "detalle": detalle,
        "texto_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/lider/cierre-diario")
def obtener_cierre_diario_comercial(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = fecha or obtener_fecha_hoy()
    return _construir_cierre_diario_comercial(bd, fecha_op, sucursal_id, sucursal)


@enrutador.get("/lider/cierre-diario/excel")
def exportar_cierre_diario_comercial_excel(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    fecha_op = fecha or obtener_fecha_hoy()
    data = _construir_cierre_diario_comercial(bd, fecha_op, sucursal_id, sucursal)

    wb = Workbook()
    ws1 = wb.active
    ws1.title = "Resumen por Asesor"
    ws1.append([f"MEGALAPTOP C.A. — Cierre Diario Comercial ({data['fecha']} · {data['sucursal']})"])
    ws1["A1"].font = Font(bold=True, size=12, color="1F3673")
    ws1.append([
        "Asesor",
        "Sucursal",
        "Ventas",
        "Unidades",
        "Lead",
        "Pasillo",
        "Otros",
        "Meta Und.",
        "Total USD",
    ])
    _estilo_encabezado_xlsx(ws1, 2, 9)
    for a in data["resumen_asesores"]:
        ws1.append([
            a["asesor"],
            a["sucursal"],
            a["cantidad_ventas"],
            a["unidades_vendidas"],
            a["ventas_lead"],
            a["ventas_pasillo"],
            a["ventas_otros"],
            a["meta_diaria_unidades"],
            a["total_usd"],
        ])
    ws1.append([
        "TOTAL GLOBAL",
        data["sucursal"],
        data["totales"]["cantidad_ventas"],
        data["totales"]["unidades_vendidas"],
        "",
        "",
        "",
        "",
        data["totales"]["monto_total_usd"],
    ])
    if (data["totales"].get("canjes_parte_pago_usd") or 0) > 0:
        ws1.append([])
        ws1.append([
            "CANJES / NO LÍQUIDOS (ENTRAN A INVENTARIO)",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            data["totales"]["canjes_parte_pago_usd"],
        ])
    _autoajustar_columnas_xlsx(ws1, 9)

    ws2 = wb.create_sheet("Detalle de Ventas y Equipos")
    ws2.append([
        "N° Nota",
        "Sucursal",
        "Asesor",
        "Cliente",
        "Equipo / Producto",
        "Serial / SKU",
        "Cant.",
        "Origen",
        "Método Pago",
        "Monto USD",
    ])
    _estilo_encabezado_xlsx(ws2, 1, 10)
    for d in data["detalle"]:
        ws2.append([
            d["numero_nota"],
            d["sucursal"],
            d["asesor"],
            d["cliente"],
            d["producto"],
            d["serial"],
            d["cantidad"],
            d["origen_venta"],
            d["metodo_pago"],
            d["monto_usd"],
        ])
    _autoajustar_columnas_xlsx(ws2, 10)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="Cierre_Comercial_{data["fecha"]}.xlsx"'
        },
    )


@enrutador.get("/lider/cierre-diario/pdf")
def exportar_cierre_diario_comercial_pdf(
    fecha: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    fecha_op = fecha or obtener_fecha_hoy()
    data = _construir_cierre_diario_comercial(bd, fecha_op, sucursal_id, sucursal)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=1.4 * cm, rightMargin=1.4 * cm, topMargin=1.4 * cm, bottomMargin=1.4 * cm)
    styles = getSampleStyleSheet()
    azul = colors.HexColor("#1F3673")
    azul_osc = colors.HexColor("#152652")

    st_tit = ParagraphStyle("TitCierre", parent=styles["Heading1"], fontSize=14, textColor=azul_osc, spaceAfter=4)
    st_sub = ParagraphStyle("SubCierre", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=10)
    st_sec = ParagraphStyle("SecCierre", parent=styles["Heading2"], fontSize=10.5, textColor=azul, spaceBefore=8, spaceAfter=4)
    st_cel = ParagraphStyle("CelCierre", parent=styles["Normal"], fontSize=7.5, leading=9.5)

    elems: list[Any] = [
        Paragraph("MEGALAPTOP C.A. — CIERRE DIARIO COMERCIAL", st_tit),
        Paragraph(
            f"Fecha: <b>{data['fecha']}</b> (America/Caracas) · Sede: <b>{data['sucursal']}</b> · "
            f"Ventas: <b>{data['totales']['cantidad_ventas']}</b> · Unidades: <b>{data['totales']['unidades_vendidas']}</b> · "
            f"Total Facturado: <b>${data['totales']['monto_total_usd']:,.2f}</b>"
            + (
                f" · Canjes / No Líquidos (Inventario): <b>${data['totales']['canjes_parte_pago_usd']:,.2f}</b>"
                if (data["totales"].get("canjes_parte_pago_usd") or 0) > 0
                else ""
            ),
            st_sub,
        ),
        Paragraph("1. Resumen por Asesor", st_sec),
    ]

    t1_rows: list[list[Any]] = [["Asesor", "Sede", "Ventas", "Und.", "Lead", "Pasillo", "Otros", "Total USD"]]
    for a in data["resumen_asesores"]:
        t1_rows.append([
            Paragraph(a["asesor"], st_cel),
            Paragraph(a["sucursal"], st_cel),
            str(a["cantidad_ventas"]),
            str(a["unidades_vendidas"]),
            str(a["ventas_lead"]),
            str(a["ventas_pasillo"]),
            str(a["ventas_otros"]),
            f"${a['total_usd']:,.2f}",
        ])
    if len(t1_rows) == 1:
        t1_rows.append(["Sin ventas registradas", "", "0", "0", "0", "0", "0", "$0.00"])

    t1 = Table(t1_rows, colWidths=[4.2 * cm, 3.2 * cm, 1.5 * cm, 1.5 * cm, 1.4 * cm, 1.6 * cm, 1.4 * cm, 2.6 * cm])
    t1.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), azul),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ])
    )
    elems.append(t1)
    elems.append(Spacer(1, 0.35 * cm))
    elems.append(Paragraph("2. Detalle de Ventas y Equipos", st_sec))

    t2_rows: list[list[Any]] = [["Nota", "Asesor", "Cliente", "Equipo / Producto", "Origen", "Monto USD"]]
    for d in data["detalle"]:
        prod_sn = f"{d['producto']}" + (f" ({d['serial']})" if d["serial"] else "")
        t2_rows.append([
            Paragraph(d["numero_nota"], st_cel),
            Paragraph(d["asesor"], st_cel),
            Paragraph(d["cliente"], st_cel),
            Paragraph(prod_sn, st_cel),
            d["origen_venta"],
            f"${d['monto_usd']:,.2f}",
        ])
    if len(t2_rows) == 1:
        t2_rows.append(["—", "Sin movimientos", "—", "—", "—", "$0.00"])

    t2 = Table(t2_rows, colWidths=[2.2 * cm, 2.8 * cm, 3.0 * cm, 5.4 * cm, 1.8 * cm, 2.2 * cm])
    t2.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), azul_osc),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("ALIGN", (-1, 1), (-1, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ])
    )
    elems.append(t2)

    doc.build(elems)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Cierre_Comercial_{data["fecha"]}.pdf"'},
    )


# =====================================================================
# 3. RANKING DE EQUIPOS Y PRODUCTOS MÁS VENDIDOS
# =====================================================================


def _construir_ranking_mas_vendidos(
    bd: Session,
    desde: date,
    hasta: date,
    sucursal_id: int | None,
    sucursal: str | None,
) -> dict[str, Any]:
    suc_id_res, suc_nombre = _resolver_sucursal_id(bd, sucursal_id, sucursal)

    consulta = (
        bd.query(VentaDetalle)
        .join(Venta, VentaDetalle.venta_id == Venta.id)
        .options(
            joinedload(VentaDetalle.equipo),
            joinedload(VentaDetalle.articulo),
            joinedload(VentaDetalle.venta),
        )
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.fecha >= desde,
            Venta.fecha <= hasta,
        )
    )
    if suc_id_res is not None:
        consulta = consulta.filter(Venta.sucursal_id == suc_id_res)

    detalles = consulta.all()

    # Pre-cargar stock disponible real de equipos LISTO y componentes
    eq_q = bd.query(Equipo).filter(Equipo.estado == EstadoEquipo.LISTO.value)
    if suc_id_res is not None:
        eq_q = eq_q.filter(Equipo.ubicacion_id == suc_id_res)
    stock_eq_map: dict[str, int] = {}
    for eq in eq_q.all():
        clave_eq = _norm_texto(f"{eq.modelo} {eq.configuracion}")
        stock_eq_map[clave_eq] = stock_eq_map.get(clave_eq, 0) + 1

    st_q = bd.query(
        MovimientoInventario.articulo_id,
        func.coalesce(func.sum(MovimientoInventario.cantidad), 0),
    ).filter(MovimientoInventario.articulo_id.isnot(None))
    if suc_id_res is not None:
        st_q = st_q.filter(MovimientoInventario.sucursal_id == suc_id_res)
    stock_art_map: dict[int, int] = {
        int(aid): max(0, int(cant or 0))
        for aid, cant in st_q.group_by(MovimientoInventario.articulo_id).all()
    }

    grupos: dict[str, dict[str, Any]] = {}
    total_unidades = 0
    total_facturado = Decimal("0.00")

    for d in detalles:
        cant = int(d.cantidad or 1)
        precio_u = _q2(d.precio_pactado_usd or d.precio_promo_usd or Decimal("0"))
        subtotal = _q2(precio_u * cant)

        if d.equipo is not None:
            etiqueta = " · ".join(p for p in [d.equipo.modelo or d.descripcion, d.equipo.configuracion] if p) or "Equipo"
            clave = f"EQ::{_norm_texto(f'{d.equipo.modelo} {d.equipo.configuracion}')}"
            tipo = "EQUIPO"
            stock_disp = stock_eq_map.get(_norm_texto(f"{d.equipo.modelo} {d.equipo.configuracion}"), 0)
            sku_ref = d.equipo.categoria or "Laptop"
        elif d.articulo is not None:
            etiqueta = d.articulo.nombre or d.descripcion or "Producto"
            clave = f"ART::{d.articulo.id}"
            tipo = "PRODUCTO"
            stock_disp = stock_art_map.get(d.articulo.id, 0)
            sku_ref = d.articulo.sku or ""
        else:
            etiqueta = d.descripcion or d.descripcion_servicio or "Producto"
            clave = f"TXT::{_norm_texto(etiqueta)}"
            tipo = "PRODUCTO"
            stock_disp = 0
            sku_ref = ""

        total_unidades += cant
        total_facturado += subtotal
        if clave not in grupos:
            grupos[clave] = {
                "producto": etiqueta,
                "tipo": tipo,
                "sku_o_categoria": sku_ref,
                "unidades_vendidas": 0,
                "total_facturado_usd": Decimal("0.00"),
                "stock_actual": stock_disp,
            }
        grupos[clave]["unidades_vendidas"] += cant
        grupos[clave]["total_facturado_usd"] += subtotal

    ordenados = sorted(
        grupos.values(),
        key=lambda x: (-x["unidades_vendidas"], -x["total_facturado_usd"], x["producto"]),
    )

    items: list[dict[str, Any]] = []
    for idx, g in enumerate(ordenados, start=1):
        pct = (
            _r2((Decimal(g["unidades_vendidas"]) / Decimal(total_unidades)) * Decimal("100"))
            if total_unidades > 0
            else 0.0
        )
        alerta = "AGOTADO" if g["stock_actual"] <= 0 else ("BAJO" if g["stock_actual"] <= 2 else "OK")
        items.append(
            {
                "ranking": idx,
                "producto": g["producto"],
                "tipo": g["tipo"],
                "sku_o_categoria": g["sku_o_categoria"],
                "unidades_vendidas": g["unidades_vendidas"],
                "porcentaje_participacion": pct,
                "total_facturado_usd": _r2(g["total_facturado_usd"]),
                "stock_actual": g["stock_actual"],
                "alerta_stock": alerta,
            }
        )

    return {
        "desde": desde.isoformat(),
        "hasta": hasta.isoformat(),
        "sucursal": suc_nombre,
        "total_unidades": total_unidades,
        "total_facturado_usd": _r2(total_facturado),
        "items": items,
    }


@enrutador.get("/lider/mas-vendidos")
def obtener_mas_vendidos_lider(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    return _construir_ranking_mas_vendidos(bd, desde or hoy.replace(day=1), hasta or hoy, sucursal_id, sucursal)


@enrutador.get("/lider/mas-vendidos/excel")
def exportar_mas_vendidos_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LIDER_COMERCIAL)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    hoy = obtener_fecha_hoy()
    data = _construir_ranking_mas_vendidos(bd, desde or hoy.replace(day=1), hasta or hoy, sucursal_id, sucursal)

    wb = Workbook()
    ws = wb.active
    ws.title = "Mas Vendidos"
    ws.append([f"MEGALAPTOP C.A. — Ranking Más Vendidos ({data['desde']} al {data['hasta']} · {data['sucursal']})"])
    ws["A1"].font = Font(bold=True, size=12, color="1F3673")
    ws.append(["Ranking", "Producto / Modelo", "Tipo", "SKU / Cat.", "Unidades", "% Part.", "Facturado USD", "Stock Actual", "Alerta"])
    _estilo_encabezado_xlsx(ws, 2, 9)
    for it in data["items"]:
        ws.append([
            it["ranking"],
            it["producto"],
            it["tipo"],
            it["sku_o_categoria"],
            it["unidades_vendidas"],
            f"{it['porcentaje_participacion']:.2f}%",
            it["total_facturado_usd"],
            it["stock_actual"],
            it["alerta_stock"],
        ])
    _autoajustar_columnas_xlsx(ws, 9)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="Ranking_Mas_Vendidos_{data["desde"]}_{data["hasta"]}.xlsx"'},
    )


# =====================================================================
# 4. REGISTRO DE DEMANDA INSATISFECHA (PRODUCTOS MÁS PEDIDOS SIN STOCK)
# =====================================================================


class DemandaSinStockCrearEntrada(BaseModel):
    sucursal_id: int | None = None
    sucursal: str = Field(default="", max_length=120)
    categoria: Literal["LAPTOP", "IPAD_TABLET", "COMPONENTE", "ACCESORIO", "OTRO"] = "LAPTOP"
    producto_solicitado: str = Field(min_length=2, max_length=200)
    especificaciones_o_nota: str = Field(default="", max_length=600)
    cantidad_solicitada: int = Field(default=1, ge=1, le=500)
    medio_contacto: Literal[
        "WHATSAPP",
        "INSTAGRAM",
        "PASILLO_TIENDA",
        "TIKTOK",
        "FACEBOOK",
        "LLAMADA",
        "REFERIDO",
        "OTRO",
    ] = "WHATSAPP"
    telefono_cliente: str = Field(default="", max_length=60)


@enrutador.post("/demanda-sin-stock", status_code=status.HTTP_201_CREATED)
def registrar_demanda_sin_stock(
    datos: DemandaSinStockCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_ESCRITURA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    suc_id = datos.sucursal_id or usuario_actual.sucursal_id
    suc_nom = datos.sucursal.strip()
    if suc_id is not None:
        s = bd.query(Sucursal).filter(Sucursal.id == suc_id).first()
        if s is not None:
            suc_nom = s.nombre
    if not suc_nom:
        suc_nom = "General"

    prod_limpio = re.sub(r"\s+", " ", datos.producto_solicitado.strip())
    prod_norm = _norm_texto(prod_limpio)

    reg = DemandaSinStock(
        fecha=datetime.now(TZ_CARACAS),
        sucursal_id=suc_id,
        sucursal=suc_nom,
        usuario_id=usuario_actual.id,
        categoria=datos.categoria,
        producto_solicitado=prod_limpio,
        producto_normalizado=prod_norm,
        especificaciones_o_nota=datos.especificaciones_o_nota.strip(),
        cantidad_solicitada=datos.cantidad_solicitada,
        medio_contacto=datos.medio_contacto,
        telefono_cliente=datos.telefono_cliente.strip(),
    )
    bd.add(reg)
    bd.commit()
    bd.refresh(reg)

    return {
        "id": reg.id,
        "fecha": reg.fecha.isoformat() if reg.fecha else None,
        "sucursal_id": reg.sucursal_id,
        "sucursal": reg.sucursal,
        "usuario_id": reg.usuario_id,
        "usuario": usuario_actual.nombre,
        "categoria": reg.categoria,
        "producto_solicitado": reg.producto_solicitado,
        "especificaciones_o_nota": reg.especificaciones_o_nota,
        "cantidad_solicitada": reg.cantidad_solicitada,
        "medio_contacto": reg.medio_contacto,
        "telefono_cliente": reg.telefono_cliente,
    }


def _consultar_demandas_filtradas(
    bd: Session,
    desde: date | None,
    hasta: date | None,
    sucursal: str | None,
    categoria: str | None,
    medio_contacto: str | None,
    q: str | None = None,
) -> list[DemandaSinStock]:
    consulta = bd.query(DemandaSinStock).options(joinedload(DemandaSinStock.usuario))
    if desde is not None:
        consulta = consulta.filter(func.date(DemandaSinStock.fecha) >= desde)
    if hasta is not None:
        consulta = consulta.filter(func.date(DemandaSinStock.fecha) <= hasta)
    if sucursal and sucursal.strip() and sucursal.strip().upper() != "TODAS":
        consulta = consulta.filter(DemandaSinStock.sucursal.ilike(f"%{sucursal.strip()}%"))
    if categoria and categoria.strip() and categoria.strip().upper() != "TODAS":
        consulta = consulta.filter(DemandaSinStock.categoria == categoria.strip().upper())
    if medio_contacto and medio_contacto.strip() and medio_contacto.strip().upper() != "TODOS":
        consulta = consulta.filter(DemandaSinStock.medio_contacto == medio_contacto.strip().upper())
    if q and q.strip():
        pat = f"%{q.strip()}%"
        consulta = consulta.filter(
            DemandaSinStock.producto_solicitado.ilike(pat)
            | DemandaSinStock.especificaciones_o_nota.ilike(pat)
        )
    return consulta.order_by(DemandaSinStock.fecha.desc(), DemandaSinStock.id.desc()).all()


@enrutador.get("/demanda-sin-stock")
def listar_demanda_sin_stock(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_ESCRITURA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    filas = _consultar_demandas_filtradas(bd, desde, hasta, sucursal, categoria, medio_contacto, q)
    sugerencias = sorted(
        {
            r[0]
            for r in bd.query(DemandaSinStock.producto_solicitado).distinct().all()
            if r[0]
        }
    )
    return {
        "total": len(filas),
        "categorias": list(CATEGORIAS_DEMANDA),
        "medios_contacto": list(MEDIOS_CONTACTO_DEMANDA),
        "sugerencias": sugerencias,
        "items": [
            {
                "id": d.id,
                "fecha": d.fecha.isoformat() if d.fecha else None,
                "sucursal_id": d.sucursal_id,
                "sucursal": d.sucursal,
                "usuario_id": d.usuario_id,
                "usuario": d.usuario.nombre if d.usuario else "Equipo",
                "categoria": d.categoria,
                "producto_solicitado": d.producto_solicitado,
                "especificaciones_o_nota": d.especificaciones_o_nota,
                "cantidad_solicitada": d.cantidad_solicitada,
                "medio_contacto": d.medio_contacto,
                "telefono_cliente": d.telefono_cliente,
            }
            for d in filas
        ],
    }


def _construir_reporte_demanda(
    bd: Session,
    desde: date | None,
    hasta: date | None,
    sucursal: str | None,
    categoria: str | None,
    medio_contacto: str | None,
) -> dict[str, Any]:
    filas = _consultar_demandas_filtradas(bd, desde, hasta, sucursal, categoria, medio_contacto)
    grupos: dict[str, dict[str, Any]] = {}
    totales_medios: dict[str, int] = {}
    unidades_globales = 0

    for d in filas:
        clave = d.producto_normalizado or _norm_texto(d.producto_solicitado)
        if clave not in grupos:
            grupos[clave] = {
                "producto_solicitado": d.producto_solicitado,
                "categoria": d.categoria,
                "veces_pedido": 0,
                "unidades_totales": 0,
                "desglose_medios": {},
                "ultima_fecha": d.fecha.isoformat() if d.fecha else None,
                "sucursales": set(),
            }
        g = grupos[clave]
        g["veces_pedido"] += 1
        g["unidades_totales"] += int(d.cantidad_solicitada or 1)
        g["desglose_medios"][d.medio_contacto] = g["desglose_medios"].get(d.medio_contacto, 0) + 1
        g["sucursales"].add(d.sucursal)
        if d.fecha and (g["ultima_fecha"] is None or d.fecha.isoformat() > g["ultima_fecha"]):
            g["ultima_fecha"] = d.fecha.isoformat()

        totales_medios[d.medio_contacto] = totales_medios.get(d.medio_contacto, 0) + 1
        unidades_globales += int(d.cantidad_solicitada or 1)

    ordenados = sorted(
        grupos.values(),
        key=lambda x: (-x["veces_pedido"], -x["unidades_totales"], x["producto_solicitado"]),
    )
    items = [
        {
            "ranking": idx,
            "producto_solicitado": g["producto_solicitado"],
            "categoria": g["categoria"],
            "veces_pedido": g["veces_pedido"],
            "unidades_totales": g["unidades_totales"],
            "desglose_medios": g["desglose_medios"],
            "ultima_fecha": g["ultima_fecha"],
            "sucursales": sorted(g["sucursales"]),
        }
        for idx, g in enumerate(ordenados, start=1)
    ]

    lineas_wa = [
        "*REPORTE DE DEMANDA SIN STOCK (COMPRAS FUTURAS) — MEGALAPTOP C.A.*",
        f"Total solicitudes: {len(filas)} | Unidades pedidas: {unidades_globales}",
        "",
    ]
    for it in items[:25]:
        med_txt = ", ".join(f"{m}: {c}" for m, c in sorted(it["desglose_medios"].items(), key=lambda kv: -kv[1]))
        lineas_wa.append(
            f"{it['ranking']}. *{it['producto_solicitado']}* — {it['veces_pedido']} veces ({it['unidades_totales']} und.) [{med_txt}]"
        )

    return {
        "total_solicitudes": len(filas),
        "unidades_totales": unidades_globales,
        "totales_por_medio": totales_medios,
        "items": items,
        "texto_whatsapp": "\n".join(lineas_wa),
    }


@enrutador.get("/demanda-sin-stock/reporte")
def obtener_reporte_demanda_sin_stock(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_ESCRITURA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _construir_reporte_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto)


@enrutador.get("/demanda-sin-stock/reporte/excel")
def exportar_reporte_demanda_excel(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_ESCRITURA)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    rep = _construir_reporte_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto)

    wb = Workbook()
    ws = wb.active
    ws.title = "Demanda Sin Stock"
    ws.append(["MEGALAPTOP C.A. — Reporte de Productos Más Pedidos sin Stock (Compras Futuras)"])
    ws["A1"].font = Font(bold=True, size=12, color="1F3673")
    ws.append(["Ranking", "Producto Solicitado", "Categoría", "Veces Pedido", "Unidades Totales", "Desglose por Medio", "Última Fecha"])
    _estilo_encabezado_xlsx(ws, 2, 7)
    for it in rep["items"]:
        med_txt = " | ".join(f"{m}: {c}" for m, c in sorted(it["desglose_medios"].items(), key=lambda kv: -kv[1]))
        ws.append([
            it["ranking"],
            it["producto_solicitado"],
            it["categoria"],
            it["veces_pedido"],
            it["unidades_totales"],
            med_txt,
            (it["ultima_fecha"] or "")[:10],
        ])
    _autoajustar_columnas_xlsx(ws, 7)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Demanda_Sin_Stock_MegaLaptop.xlsx"'},
    )


@enrutador.get("/demanda-sin-stock/reporte/pdf")
def exportar_reporte_demanda_pdf(
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    sucursal: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    medio_contacto: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_DEMANDA_ESCRITURA)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    rep = _construir_reporte_demanda(bd, desde, hasta, sucursal, categoria, medio_contacto)
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=1.4 * cm, rightMargin=1.4 * cm, topMargin=1.4 * cm, bottomMargin=1.4 * cm)
    styles = getSampleStyleSheet()
    azul = colors.HexColor("#1F3673")
    azul_osc = colors.HexColor("#152652")
    st_tit = ParagraphStyle("TitDem", parent=styles["Heading1"], fontSize=14, textColor=azul_osc, spaceAfter=4)
    st_sub = ParagraphStyle("SubDem", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=10)
    st_cel = ParagraphStyle("CelDem", parent=styles["Normal"], fontSize=7.8, leading=10)

    elems: list[Any] = [
        Paragraph("MEGALAPTOP C.A. — DEMANDA INSATISFECHA (SIN STOCK)", st_tit),
        Paragraph(
            f"Total solicitudes: <b>{rep['total_solicitudes']}</b> · Unidades solicitadas: <b>{rep['unidades_totales']}</b> · "
            f"Generado: {obtener_fecha_hoy().isoformat()} (America/Caracas)",
            st_sub,
        ),
    ]

    rows: list[list[Any]] = [["#", "Producto Solicitado", "Cat.", "Veces", "Und.", "Desglose por Medio", "Última"]]
    for it in rep["items"]:
        med_txt = ", ".join(f"{m}: {c}" for m, c in sorted(it["desglose_medios"].items(), key=lambda kv: -kv[1]))
        rows.append([
            str(it["ranking"]),
            Paragraph(it["producto_solicitado"], st_cel),
            it["categoria"],
            str(it["veces_pedido"]),
            str(it["unidades_totales"]),
            Paragraph(med_txt, st_cel),
            (it["ultima_fecha"] or "")[:10],
        ])
    if len(rows) == 1:
        rows.append(["—", "Sin solicitudes registradas", "—", "0", "0", "—", "—"])

    tbl = Table(rows, colWidths=[1.0 * cm, 5.2 * cm, 2.2 * cm, 1.4 * cm, 1.3 * cm, 4.7 * cm, 2.0 * cm])
    tbl.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), azul),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("ALIGN", (3, 1), (4, -1), "RIGHT"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
        ])
    )
    elems.append(tbl)
    doc.build(elems)

    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="Demanda_Sin_Stock_MegaLaptop.pdf"'},
    )
