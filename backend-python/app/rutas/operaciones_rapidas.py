"""Endpoints de practicidad operativa (Prioridad 1 y Prioridad 2):
- Prioridad 1:
  - Corrección rápida de ventas (solo DIRECCION)
  - Alta manual y edición de Cuentas por Cobrar + exportación Excel
  - Ingreso / Egreso directo en Tesorería + anulación de movimientos manuales + exportación Excel
  - Edición y eliminación de Gastos / Facturas (FacturaGastoFiscal)
  - Registrar y Conciliar en un clic desde Conciliación Bancaria
- Prioridad 2:
  - Préstamos y Financiamientos: editar, eliminar y exportar Excel
  - Cierres de Caja / Diarios: exportar Excel
  - Inventario de Equipos: editar equipo y exportar Excel
  - Catálogo de Artículos: editar artículo y exportar Excel
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import (
    CatalogoArticulo,
    CatalogoPrecio,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_admin import FacturaGastoFiscal, RetencionFiscal
from app.modelos_contabilidad import PrestamoFinanciamiento, PrestamoPago
from app.modelos_finanzas import (
    CierreDiario,
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoCuentaPorCobrar,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
)
from app.modelos_logistica import Equipo, EstadoEquipo, Tercero, TipoTercero
from app.rutas.administracion import registrar_auditoria
from app.rutas.catalogo import (
    construir_articulo_salida,
    obtener_contexto_tasa,
    obtener_precio_vigente,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import (
    ROLES_ADMINISTRATIVOS,
    ROLES_LECTURA_EJECUTIVA,
    es_administrador,
    obtener_usuario_actual,
    requerir_roles,
)

enrutador = APIRouter(prefix="/api", tags=["Operaciones Rápidas"])

_TIPO_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _r2(val: Decimal | float | int | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _obtener_tasas_dia(bd: Session, fecha_obj: date) -> tuple[Decimal, Decimal]:
    tasa = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_obj)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    if tasa is None:
        tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    tasa_bcv = Decimal(tasa.tasa_bcv) if tasa and tasa.tasa_bcv else Decimal("1")
    tasa_usdt = Decimal(tasa.tasa_usdt) if tasa and tasa.tasa_usdt else tasa_bcv
    return tasa_bcv, tasa_usdt


def _estilo_encabezado_xlsx(ws: Any, columnas: list[str], color_hex: str = "1F3673") -> None:
    ws.append(columnas)
    fill = PatternFill(start_color=color_hex, end_color=color_hex, fill_type="solid")
    font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(columnas) + 1):
        celda = ws.cell(row=1, column=col_idx)
        celda.fill = fill
        celda.font = font
        celda.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"


def _autoajustar_xlsx(ws: Any) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            val = "" if cell.value is None else str(cell.value)
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 46)


def _respuesta_xlsx(wb: Workbook, nombre_archivo: str) -> Response:
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type=_TIPO_XLSX,
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )


# ==============================================================================
# 1. CORRECCIÓN RÁPIDA DE VENTAS (SOLO DIRECCIÓN)
# ==============================================================================
class PagoCorreccionItem(BaseModel):
    pago_id: int
    instrumento_id: int | None = None
    referencia: str | None = Field(default=None, max_length=120)
    nota: str | None = Field(default=None, max_length=300)


class VentaCorregirEntrada(BaseModel):
    fecha: date | None = None
    asesor_id: int | None = None
    tecnico_id: int | None = None
    cliente_id: int | None = None
    sucursal_id: int | None = None
    observaciones: str | None = Field(default=None, max_length=500)
    pagos: list[PagoCorreccionItem] = Field(default_factory=list)


@enrutador.get("/ventas/reporte-excel")
def exportar_ventas_excel(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(Venta).options(
        joinedload(Venta.sucursal),
        joinedload(Venta.cliente),
        joinedload(Venta.asesor),
    )
    if fecha_inicio is not None:
        q = q.filter(Venta.fecha >= fecha_inicio)
    if fecha_fin is not None:
        q = q.filter(Venta.fecha <= fecha_fin)
    if sucursal_id is not None:
        q = q.filter(Venta.sucursal_id == sucursal_id)
    filas = q.order_by(Venta.fecha.desc(), Venta.id.desc()).limit(2000).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Historial Ventas"
    _estilo_encabezado_xlsx(
        ws,
        [
            "Nota",
            "Fecha",
            "Sucursal",
            "Cliente",
            "Asesor",
            "Origen",
            "Promo USD",
            "Regular USD",
            "Estado",
        ],
    )
    for v in filas:
        ws.append(
            [
                v.numero_venta,
                v.fecha.isoformat(),
                v.sucursal.nombre if v.sucursal else "",
                v.cliente.nombre if v.cliente else "Cliente general",
                v.asesor.nombre if v.asesor else "Tienda",
                v.origen_venta or "PASILLO",
                float(_r2(v.total_promo_usd)),
                float(_r2(v.total_regular_usd)),
                v.estado,
            ]
        )
    _autoajustar_xlsx(ws)
    return _respuesta_xlsx(wb, "Ventas_MegaLaptop.xlsx")


@enrutador.patch("/ventas/{venta_id}/corregir")
def corregir_venta_direccion(
    venta_id: int,
    datos: VentaCorregirEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    venta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.pagos),
            joinedload(Venta.asesor),
            joinedload(Venta.cliente),
            joinedload(Venta.sucursal),
        )
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")
    if venta.estado == EstadoVenta.ANULADA.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se puede corregir una venta que ya está anulada.",
        )

    anterior: dict[str, Any] = {
        "fecha": venta.fecha.isoformat(),
        "asesor_id": venta.asesor_id,
        "tecnico_id": venta.tecnico_id,
        "cliente_id": venta.cliente_id,
        "sucursal_id": venta.sucursal_id,
        "observaciones": getattr(venta, "observaciones", "") or "",
        "pagos": [
            {"id": p.id, "instrumento_id": p.instrumento_id, "referencia": p.referencia}
            for p in venta.pagos
            if not p.anulado
        ],
    }

    if datos.fecha is not None:
        venta.fecha = datos.fecha
        for p in venta.pagos:
            if not p.anulado:
                p.fecha = datos.fecha
    if datos.asesor_id is not None:
        if datos.asesor_id == 0:
            venta.asesor_id = None
        else:
            asesor = bd.query(Usuario).filter(Usuario.id == datos.asesor_id).first()
            if asesor is None:
                raise HTTPException(status_code=404, detail="Asesor seleccionado no existe.")
            venta.asesor_id = asesor.id
    if datos.tecnico_id is not None:
        if datos.tecnico_id == 0:
            venta.tecnico_id = None
        else:
            tec = bd.query(Usuario).filter(Usuario.id == datos.tecnico_id).first()
            if tec is None:
                raise HTTPException(status_code=404, detail="Técnico seleccionado no existe.")
            venta.tecnico_id = tec.id
    if datos.cliente_id is not None:
        if datos.cliente_id == 0:
            venta.cliente_id = None
        else:
            cli = bd.query(Tercero).filter(Tercero.id == datos.cliente_id).first()
            if cli is None:
                raise HTTPException(status_code=404, detail="Cliente seleccionado no existe.")
            venta.cliente_id = cli.id
    if datos.sucursal_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
        if suc is None:
            raise HTTPException(status_code=404, detail="Sucursal seleccionada no existe.")
        venta.sucursal_id = suc.id
    if datos.observaciones is not None and hasattr(venta, "observaciones"):
        venta.observaciones = datos.observaciones.strip()

    pagos_por_id = {p.id: p for p in venta.pagos}
    for item in datos.pagos:
        pago = pagos_por_id.get(item.pago_id)
        if pago is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"El pago #{item.pago_id} no pertenece a esta venta.",
            )
        if item.instrumento_id is not None and item.instrumento_id != pago.instrumento_id:
            inst = (
                bd.query(InstrumentoFinanciero)
                .filter(InstrumentoFinanciero.id == item.instrumento_id)
                .first()
            )
            if inst is None:
                raise HTTPException(status_code=404, detail="Instrumento de pago no encontrado.")
            pago.instrumento_id = inst.id
            pago.moneda = inst.moneda
        if item.referencia is not None:
            pago.referencia = item.referencia.strip()
        if item.nota is not None:
            pago.nota = item.nota.strip()

    nuevo: dict[str, Any] = {
        "fecha": venta.fecha.isoformat(),
        "asesor_id": venta.asesor_id,
        "tecnico_id": venta.tecnico_id,
        "cliente_id": venta.cliente_id,
        "sucursal_id": venta.sucursal_id,
        "observaciones": getattr(venta, "observaciones", "") or "",
        "pagos": [
            {"id": p.id, "instrumento_id": p.instrumento_id, "referencia": p.referencia}
            for p in venta.pagos
            if not p.anulado
        ],
    }

    registrar_auditoria(
        bd,
        usuario_actual,
        "VENTAS",
        "CORREGIR_VENTA",
        venta.numero_venta,
        anterior,
        nuevo,
    )
    bd.commit()
    return {
        "ok": True,
        "venta_id": venta.id,
        "numero_venta": venta.numero_venta,
        "mensaje": f"Venta {venta.numero_venta} corregida correctamente.",
        **nuevo,
    }


# ==============================================================================
# 2. CUENTAS POR COBRAR (ALTA MANUAL, EDICIÓN DIRECCIÓN Y EXCEL)
# ==============================================================================
class CxcCrearManualEntrada(BaseModel):
    cliente_id: int | None = None
    cliente_nombre: str = Field(default="", max_length=160)
    sucursal_id: int | None = None
    monto_original_usd: Decimal = Field(gt=Decimal("0"))
    nro_nota_anterior: str = Field(default="", max_length=80)
    fecha_venta_original: date | None = None
    fecha_vencimiento: date | None = None
    observaciones: str = Field(default="", max_length=500)


class CxcEditarEntrada(BaseModel):
    monto_original_usd: Decimal | None = Field(default=None, gt=Decimal("0"))
    saldo_pendiente_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    nro_nota_anterior: str | None = Field(default=None, max_length=80)
    fecha_vencimiento: date | None = None
    observaciones: str | None = Field(default=None, max_length=500)
    estado: Literal["PENDIENTE", "PAGADA", "ANULADA"] | None = None


@enrutador.post("/finanzas/cuentas-por-cobrar", status_code=status.HTTP_201_CREATED)
def crear_cxc_manual(
    datos: CxcCrearManualEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cliente: Tercero | None = None
    if datos.cliente_id:
        cliente = bd.query(Tercero).filter(Tercero.id == datos.cliente_id).first()
        if cliente is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")
    elif datos.cliente_nombre.strip():
        nom = datos.cliente_nombre.strip()
        cliente = bd.query(Tercero).filter(Tercero.nombre.ilike(nom)).first()
        if cliente is None:
            cliente = Tercero(
                tipo=TipoTercero.CLIENTE.value,
                nombre=nom,
                rif_cedula="",
                telefono="",
                direccion="",
            )
            bd.add(cliente)
            bd.flush()
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes seleccionar un cliente o escribir el nombre del cliente.",
        )

    suc_id = datos.sucursal_id or usuario_actual.sucursal_id
    if suc_id is None:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        suc_id = suc.id if suc else None

    monto = _r2(datos.monto_original_usd)
    cxc = CuentaPorCobrar(
        venta_id=None,
        sucursal_id=suc_id,
        tipo=TipoCuentaPorCobrar.CLIENTE.value,
        cliente_id=cliente.id,
        nro_nota_anterior=datos.nro_nota_anterior.strip(),
        fecha_venta_original=datos.fecha_venta_original or obtener_fecha_hoy(),
        fecha_vencimiento=datos.fecha_vencimiento,
        monto_original_usd=monto,
        saldo_pendiente_usd=monto,
        observaciones=datos.observaciones.strip(),
        estado=EstadoCuentaPorCobrar.PENDIENTE.value,
    )
    bd.add(cxc)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "FINANZAS",
        "CREAR_CXC_MANUAL",
        f"CXC-{cxc.id}",
        {},
        {
            "cliente": cliente.nombre,
            "monto_usd": float(monto),
            "nro_nota_anterior": cxc.nro_nota_anterior,
        },
    )
    bd.commit()
    return {
        "id": cxc.id,
        "cliente": cliente.nombre,
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "mensaje": f"Cuenta por cobrar #{cxc.id} registrada para {cliente.nombre}.",
    }


@enrutador.patch("/finanzas/cuentas-por-cobrar/{cxc_id}")
def editar_cxc_direccion(
    cxc_id: int,
    datos: CxcEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxc = bd.query(CuentaPorCobrar).filter(CuentaPorCobrar.id == cxc_id).first()
    if cxc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cuenta por cobrar no encontrada.")

    anterior = {
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "nro_nota_anterior": cxc.nro_nota_anterior,
        "observaciones": cxc.observaciones,
    }

    if datos.monto_original_usd is not None:
        cxc.monto_original_usd = _r2(datos.monto_original_usd)
    if datos.saldo_pendiente_usd is not None:
        cxc.saldo_pendiente_usd = _r2(datos.saldo_pendiente_usd)
    if datos.nro_nota_anterior is not None:
        cxc.nro_nota_anterior = datos.nro_nota_anterior.strip()
    if datos.fecha_vencimiento is not None:
        cxc.fecha_vencimiento = datos.fecha_vencimiento
    if datos.observaciones is not None:
        cxc.observaciones = datos.observaciones.strip()
    if datos.estado is not None:
        cxc.estado = datos.estado
        if datos.estado in (EstadoCuentaPorCobrar.PAGADA.value, EstadoCuentaPorCobrar.ANULADA.value):
            cxc.saldo_pendiente_usd = Decimal("0.00")
    elif cxc.saldo_pendiente_usd == Decimal("0.00") and cxc.estado == EstadoCuentaPorCobrar.PENDIENTE.value:
        cxc.estado = EstadoCuentaPorCobrar.PAGADA.value

    nuevo = {
        "monto_original_usd": float(cxc.monto_original_usd),
        "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "nro_nota_anterior": cxc.nro_nota_anterior,
        "observaciones": cxc.observaciones,
    }
    registrar_auditoria(bd, usuario_actual, "FINANZAS", "EDITAR_CXC", f"CXC-{cxc.id}", anterior, nuevo)
    bd.commit()
    return {"ok": True, "id": cxc.id, **nuevo, "mensaje": f"Cuenta por cobrar #{cxc.id} actualizada."}


@enrutador.get("/finanzas/cuentas-por-cobrar/excel")
def exportar_cxc_excel(
    estado: str | None = Query(default=None),
    tipo: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(CuentaPorCobrar).options(
        joinedload(CuentaPorCobrar.cliente),
        joinedload(CuentaPorCobrar.venta).joinedload(Venta.sucursal),
        joinedload(CuentaPorCobrar.sucursal),
    )
    if estado:
        q = q.filter(CuentaPorCobrar.estado == estado.upper())
    if tipo:
        q = q.filter(CuentaPorCobrar.tipo == tipo.upper())
    filas = q.order_by(CuentaPorCobrar.id.desc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Cuentas por Cobrar"
    _estilo_encabezado_xlsx(
        ws,
        [
            "ID",
            "Tipo",
            "Nota / Venta",
            "Cliente",
            "Sucursal",
            "Fecha Venta",
            "Vencimiento",
            "Monto Original USD",
            "Abonado USD",
            "Saldo Pendiente USD",
            "Estado",
            "Observaciones",
        ],
    )
    for c in filas:
        abonado = max(Decimal("0.00"), _r2(c.monto_original_usd) - _r2(c.saldo_pendiente_usd))
        nota = c.venta.numero_venta if c.venta else (c.nro_nota_anterior or f"CXC-{c.id}")
        suc = (
            c.venta.sucursal.nombre
            if c.venta and c.venta.sucursal
            else (c.sucursal.nombre if c.sucursal else "General")
        )
        fecha_v = (
            c.venta.fecha.isoformat()
            if c.venta
            else (c.fecha_venta_original.isoformat() if c.fecha_venta_original else "")
        )
        ws.append(
            [
                c.id,
                c.tipo,
                nota,
                c.cliente.nombre if c.cliente else "Cliente general",
                suc,
                fecha_v,
                c.fecha_vencimiento.isoformat() if c.fecha_vencimiento else "",
                float(_r2(c.monto_original_usd)),
                float(abonado),
                float(_r2(c.saldo_pendiente_usd)),
                c.estado,
                c.observaciones or "",
            ]
        )
    _autoajustar_xlsx(ws)
    return _respuesta_xlsx(wb, "Cuentas_por_Cobrar_MegaLaptop.xlsx")


# ==============================================================================
# 3. TESORERÍA: INGRESO/EGRESO DIRECTO, ANULACIÓN MANUAL Y EXCEL
# ==============================================================================
class MovimientoDirectoEntrada(BaseModel):
    instrumento_id: int
    tipo_movimiento: Literal["INGRESO", "EGRESO"]
    monto_moneda_origen: Decimal = Field(gt=Decimal("0"))
    fecha: date | None = None
    categoria: str = Field(default="MOVIMIENTO_MANUAL", max_length=80)
    referencia: str = Field(default="", max_length=120)
    nota: str = Field(default="", max_length=400)


@enrutador.post("/finanzas/tesoreria/movimiento-directo", status_code=status.HTTP_201_CREATED)
def registrar_movimiento_directo_tesoreria(
    datos: MovimientoDirectoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_id)
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento financiero no encontrado.")

    fecha_op = datos.fecha or obtener_fecha_hoy()
    tasa_bcv, tasa_usdt = _obtener_tasas_dia(bd, fecha_op)
    monto_orig = _r2(datos.monto_moneda_origen)
    if inst.moneda == MonedaInstrumento.BS.value:
        usd_nom = _r2(monto_orig / tasa_bcv) if tasa_bcv > 0 else Decimal("0.00")
        usd_real = _r2(monto_orig / tasa_usdt) if tasa_usdt > 0 else usd_nom
    else:
        usd_nom = monto_orig
        usd_real = monto_orig

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=datos.tipo_movimiento,
        tipo_documento="OTRO",
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_usdt,
        usd_nominal=usd_nom,
        usd_real=usd_real,
        cubre_promo_usd=usd_nom,
        referencia=datos.referencia.strip() or f"MAN-{fecha_op.strftime('%Y%m%d')}",
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        anulado=False,
        categoria=(datos.categoria.strip() or "MOVIMIENTO_MANUAL").upper(),
        origen_tipo="MOVIMIENTO_MANUAL",
        nota=datos.nota.strip(),
    )
    bd.add(pago)
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "TESORERIA",
        f"MOVIMIENTO_DIRECTO_{datos.tipo_movimiento}",
        f"PAGO-{pago.id}",
        {},
        {
            "instrumento": inst.nombre,
            "moneda": inst.moneda,
            "monto": float(monto_orig),
            "usd_nominal": float(usd_nom),
            "referencia": pago.referencia,
            "nota": pago.nota,
        },
    )
    bd.commit()
    return {
        "id": pago.id,
        "instrumento": inst.nombre,
        "tipo_movimiento": pago.tipo_movimiento,
        "moneda": pago.moneda,
        "monto_moneda_origen": float(pago.monto_moneda_origen),
        "usd_nominal": float(pago.usd_nominal),
        "mensaje": f"{pago.tipo_movimiento} de {float(monto_orig):.2f} {inst.moneda} registrado en {inst.nombre}.",
    }


@enrutador.delete("/finanzas/tesoreria/movimientos/{pago_id}")
def anular_movimiento_manual_tesoreria(
    pago_id: int,
    motivo: str = Query(default="Anulación manual desde Tesorería", max_length=255),
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    pago = (
        bd.query(Pago)
        .options(joinedload(Pago.instrumento))
        .filter(Pago.id == pago_id)
        .first()
    )
    if pago is None:
        raise HTTPException(status_code=404, detail="Movimiento de tesorería no encontrado.")
    if pago.anulado:
        raise HTTPException(status_code=400, detail="Este movimiento ya está anulado.")
    if pago.venta_id is not None:
        raise HTTPException(
            status_code=400,
            detail="No se puede anular aquí un pago vinculado a una venta. Anula o corrige la venta desde el módulo de Ventas.",
        )

    pago.anulado = True
    pago.nota = f"{pago.nota} | [ANULADO: {motivo.strip()}]".strip(" |")
    registrar_auditoria(
        bd,
        usuario_actual,
        "TESORERIA",
        "ANULAR_MOVIMIENTO",
        f"PAGO-{pago.id}",
        {"anulado": False, "monto": float(pago.monto_moneda_origen)},
        {"anulado": True, "motivo": motivo.strip()},
    )
    bd.commit()
    return {
        "ok": True,
        "pago_id": pago.id,
        "mensaje": f"Movimiento #{pago.id} anulado correctamente.",
    }


@enrutador.get("/finanzas/tesoreria/excel")
def exportar_tesoreria_excel(
    instrumento_id: int | None = Query(default=None),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = (
        bd.query(Pago)
        .options(joinedload(Pago.instrumento), joinedload(Pago.venta))
        .filter(Pago.anulado.is_(False))
    )
    if instrumento_id is not None:
        q = q.filter(Pago.instrumento_id == instrumento_id)
    if fecha_inicio is not None:
        q = q.filter(Pago.fecha >= fecha_inicio)
    if fecha_fin is not None:
        q = q.filter(Pago.fecha <= fecha_fin)

    filas = q.order_by(Pago.fecha.desc(), Pago.id.desc()).limit(2000).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Movimientos Tesorería"
    _estilo_encabezado_xlsx(
        ws,
        [
            "ID",
            "Fecha",
            "Instrumento",
            "Tipo",
            "Moneda",
            "Monto Origen",
            "USD Nominal",
            "Categoría",
            "Referencia",
            "Nota / Documento",
            "Conciliado",
        ],
    )
    for p in filas:
        signo = 1 if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value else -1
        nota_txt = p.nota or (p.venta.numero_venta if p.venta else p.tipo_documento)
        ws.append(
            [
                p.id,
                p.fecha.isoformat(),
                p.instrumento.nombre if p.instrumento else f"Inst #{p.instrumento_id}",
                p.tipo_movimiento,
                p.moneda,
                float(_r2(p.monto_moneda_origen)) * signo,
                float(_r2(p.usd_nominal)) * signo,
                p.categoria or p.tipo_documento,
                p.referencia or "",
                nota_txt,
                "Sí" if p.conciliado else "No",
            ]
        )
    _autoajustar_xlsx(ws)
    return _respuesta_xlsx(wb, "Tesoreria_MegaLaptop.xlsx")


# ==============================================================================
# 4. GASTOS / FACTURAS FISCALES: EDITAR Y ELIMINAR (DIRECCIÓN / ADMIN)
# ==============================================================================
class GastoEditarEntrada(BaseModel):
    razon_social: str | None = Field(default=None, max_length=180)
    rif_proveedor: str | None = Field(default=None, max_length=40)
    numero_factura: str | None = Field(default=None, max_length=60)
    categoria: str | None = Field(default=None, max_length=80)
    subcategoria_servicio: str | None = Field(default=None, max_length=120)
    referencia_pago: str | None = Field(default=None, max_length=120)
    fecha_emision: date | None = None
    fecha_vencimiento: date | None = None
    monto_total_usd: Decimal | None = Field(default=None, gt=Decimal("0"))
    estado: Literal["PENDIENTE", "PARCIAL", "PAGADA", "ANULADA"] | None = None
    observaciones: str | None = Field(default=None, max_length=500)


def _editar_gasto_impl(
    gasto_id: int,
    datos: GastoEditarEntrada,
    usuario_actual: Usuario,
    bd: Session,
) -> dict[str, Any]:
    gasto = bd.query(FacturaGastoFiscal).filter(FacturaGastoFiscal.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=404, detail="Gasto / factura no encontrado.")

    anterior = {
        "razon_social": gasto.razon_social,
        "categoria": gasto.categoria,
        "monto_total_usd": float(gasto.monto_total_usd),
        "estado": gasto.estado,
        "observaciones": gasto.observaciones,
    }

    if datos.razon_social is not None:
        gasto.razon_social = datos.razon_social.strip()
    if datos.rif_proveedor is not None:
        gasto.rif_proveedor = datos.rif_proveedor.strip()
    if datos.numero_factura is not None:
        gasto.numero_factura = datos.numero_factura.strip()
    if datos.categoria is not None:
        gasto.categoria = datos.categoria.strip()
    if datos.subcategoria_servicio is not None:
        gasto.subcategoria_servicio = datos.subcategoria_servicio.strip() or None
    if datos.referencia_pago is not None:
        gasto.referencia_pago = datos.referencia_pago.strip() or None
    if datos.fecha_emision is not None:
        gasto.fecha_emision = datos.fecha_emision
    if datos.fecha_vencimiento is not None:
        gasto.fecha_vencimiento = datos.fecha_vencimiento
    if datos.monto_total_usd is not None:
        nuevo_usd = _r2(datos.monto_total_usd)
        gasto.monto_total_usd = nuevo_usd
        tasa_bcv = Decimal(gasto.tasa_bcv_fecha or 1)
        if tasa_bcv > 0:
            gasto.monto_total_bs = _r2(nuevo_usd * tasa_bcv)
        if gasto.estado == "PAGADA":
            gasto.monto_pagado_usd = nuevo_usd
            pagos_g = (
                bd.query(Pago)
                .filter(
                    Pago.origen_tipo.in_(("GASTO", "FACTURA_GASTO", "PAGO_GASTO")),
                    Pago.origen_id == gasto.id,
                    Pago.anulado.is_(False),
                )
                .all()
            )
            if len(pagos_g) == 1:
                pg = pagos_g[0]
                pg.usd_nominal = nuevo_usd
                pg.usd_real = nuevo_usd
                pg.cubre_promo_usd = nuevo_usd
                if pg.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0:
                    pg.monto_moneda_origen = _r2(nuevo_usd * tasa_bcv)
                else:
                    pg.monto_moneda_origen = nuevo_usd
                if datos.referencia_pago is not None:
                    pg.referencia = datos.referencia_pago.strip()
    if datos.estado is not None:
        gasto.estado = datos.estado
    if datos.observaciones is not None:
        gasto.observaciones = datos.observaciones.strip()

    nuevo = {
        "razon_social": gasto.razon_social,
        "categoria": gasto.categoria,
        "monto_total_usd": float(gasto.monto_total_usd),
        "estado": gasto.estado,
        "observaciones": gasto.observaciones,
    }
    registrar_auditoria(bd, usuario_actual, "GASTOS", "EDITAR_GASTO", f"GAS-{gasto.id}", anterior, nuevo)
    bd.commit()
    return {
        "ok": True,
        "id": gasto.id,
        **nuevo,
        "mensaje": f"Gasto #{gasto.id} actualizado correctamente.",
    }


def _eliminar_gasto_impl(
    gasto_id: int,
    usuario_actual: Usuario,
    bd: Session,
) -> dict[str, Any]:
    gasto = bd.query(FacturaGastoFiscal).filter(FacturaGastoFiscal.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=404, detail="Gasto / factura no encontrado.")

    # Anular pagos asociados si existen
    pagos_asoc = (
        bd.query(Pago)
        .filter(
            Pago.origen_tipo.in_(("GASTO", "FACTURA_GASTO", "PAGO_GASTO")),
            Pago.origen_id == gasto.id,
            Pago.anulado.is_(False),
        )
        .all()
    )
    for p in pagos_asoc:
        p.anulado = True
        p.nota = f"{p.nota} | [GASTO ELIMINADO #{gasto.id}]".strip(" |")

    from app.modelos_contabilidad import AsientoContable

    asientos_g = (
        bd.query(AsientoContable)
        .filter(
            AsientoContable.origen_tipo == "FACTURA_GASTO",
            AsientoContable.origen_id == str(gasto.id),
            AsientoContable.estado != "ANULADO",
        )
        .all()
    )
    for asnt in asientos_g:
        asnt.estado = "ANULADO"

    bd.query(RetencionFiscal).filter(RetencionFiscal.factura_gasto_id == gasto.id).update(
        {RetencionFiscal.factura_gasto_id: None}, synchronize_session=False
    )

    anterior = {
        "razon_social": gasto.razon_social,
        "numero_factura": gasto.numero_factura,
        "monto_total_usd": float(gasto.monto_total_usd),
    }
    bd.delete(gasto)
    registrar_auditoria(bd, usuario_actual, "GASTOS", "ELIMINAR_GASTO", f"GAS-{gasto_id}", anterior, {})
    bd.commit()
    return {
        "ok": True,
        "eliminado": True,
        "id": gasto_id,
        "mensaje": f"Gasto #{gasto_id} eliminado correctamente.",
    }


@enrutador.patch("/finanzas/gastos/{gasto_id}")
@enrutador.patch("/admin/gastos/{gasto_id}")
def editar_gasto(
    gasto_id: int,
    datos: GastoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _editar_gasto_impl(gasto_id, datos, usuario_actual, bd)


@enrutador.delete("/finanzas/gastos/{gasto_id}")
@enrutador.delete("/admin/gastos/{gasto_id}")
def eliminar_gasto(
    gasto_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _eliminar_gasto_impl(gasto_id, usuario_actual, bd)


# ==============================================================================
# 5. CONCILIACIÓN BANCARIA: REGISTRAR Y CONCILIAR EN UN CLIC
# ==============================================================================
class RegistrarYConciliarEntrada(BaseModel):
    categoria: str = Field(default="COMISION_BANCARIA", max_length=80)
    nota: str = Field(default="", max_length=300)
    registrar_como_gasto: bool = False
    proveedor_nombre: str = Field(default="Banco / Comisiones Bancarias", max_length=180)


@enrutador.post("/finanzas/conciliacion/extractos/{extracto_id}/registrar-y-conciliar")
def registrar_y_conciliar_extracto(
    extracto_id: int,
    datos: RegistrarYConciliarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ext = (
        bd.query(ExtractoBancario)
        .options(joinedload(ExtractoBancario.instrumento))
        .filter(ExtractoBancario.id == extracto_id)
        .first()
    )
    if ext is None:
        raise HTTPException(status_code=404, detail="Línea de extracto bancario no encontrada.")
    if ext.conciliado:
        raise HTTPException(status_code=400, detail="Esta línea de extracto ya está conciliada.")

    inst = ext.instrumento
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento bancario no encontrado.")

    monto_abs = _r2(abs(Decimal(ext.monto_con_signo)))
    es_ingreso = Decimal(ext.monto_con_signo) >= Decimal("0")
    tipo_mov = TipoMovimientoPago.INGRESO.value if es_ingreso else TipoMovimientoPago.EGRESO.value
    tasa_bcv, tasa_usdt = _obtener_tasas_dia(bd, ext.fecha)
    if inst.moneda == MonedaInstrumento.BS.value:
        usd_nom = _r2(monto_abs / tasa_bcv) if tasa_bcv > 0 else Decimal("0.00")
        usd_real = _r2(monto_abs / tasa_usdt) if tasa_usdt > 0 else usd_nom
    else:
        usd_nom = monto_abs
        usd_real = monto_abs

    nota_final = datos.nota.strip() or ext.descripcion or f"Extracto #{ext.id}"
    gasto_creado_id: int | None = None
    if datos.registrar_como_gasto and not es_ingreso:
        gasto = FacturaGastoFiscal(
            rif_proveedor="",
            razon_social=datos.proveedor_nombre.strip() or "Banco / Comisiones Bancarias",
            numero_factura=ext.referencia or f"EXT-{ext.id}",
            numero_control="",
            fecha_emision=ext.fecha,
            categoria=datos.categoria.strip() or "Comisiones Bancarias",
            referencia_pago=ext.referencia or f"EXT-{ext.id}",
            es_deducible=True,
            base_imponible_bs=monto_abs if inst.moneda == MonedaInstrumento.BS.value else _r2(usd_nom * tasa_bcv),
            monto_total_bs=monto_abs if inst.moneda == MonedaInstrumento.BS.value else _r2(usd_nom * tasa_bcv),
            tasa_bcv_fecha=tasa_bcv,
            monto_total_usd=usd_nom,
            monto_pagado_usd=usd_nom,
            estado="PAGADA",
            observaciones=nota_final,
            registrado_por_id=usuario_actual.id,
        )
        bd.add(gasto)
        bd.flush()
        gasto_creado_id = gasto.id

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=ext.fecha,
        tipo_movimiento=tipo_mov,
        tipo_documento=TipoDocumentoPago.GASTO.value if gasto_creado_id else "OTRO",
        monto_moneda_origen=monto_abs,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_usdt,
        usd_nominal=usd_nom,
        usd_real=usd_real,
        cubre_promo_usd=usd_nom,
        referencia=ext.referencia or f"EXT-{ext.id}",
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        conciliado=True,
        extracto_id=ext.id,
        anulado=False,
        categoria=(datos.categoria.strip() or "CONCILIACION_RAPIDA").upper(),
        origen_tipo="FACTURA_GASTO" if gasto_creado_id else "CONCILIACION_RAPIDA",
        origen_id=gasto_creado_id,
        nota=nota_final,
    )
    bd.add(pago)
    ext.conciliado = True
    bd.flush()

    registrar_auditoria(
        bd,
        usuario_actual,
        "CONCILIACION",
        "REGISTRAR_Y_CONCILIAR",
        f"EXT-{ext.id}",
        {"conciliado": False},
        {"conciliado": True, "pago_id": pago.id, "gasto_id": gasto_creado_id, "usd": float(usd_nom)},
    )
    bd.commit()
    return {
        "ok": True,
        "extracto_id": ext.id,
        "pago_id": pago.id,
        "gasto_id": gasto_creado_id,
        "usd_nominal": float(usd_nom),
        "mensaje": f"Extracto #{ext.id} registrado y conciliado automáticamente.",
    }


# ==============================================================================
# 6. PRÉSTAMOS: EXPORTAR EXCEL, EDITAR Y ELIMINAR (PRIORIDAD 2)
# ==============================================================================
class PrestamoEditarEntrada(BaseModel):
    acreedor: str | None = Field(default=None, max_length=160)
    concepto: str | None = Field(default=None, max_length=255)
    fecha_desembolso: date | None = None
    fecha_vencimiento: date | None = None
    capital_original_usd: Decimal | None = Field(default=None, gt=Decimal("0"))
    saldo_capital_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    tasa_interes_mensual_pct: Decimal | None = Field(default=None, ge=Decimal("0"))
    estado: Literal["ACTIVO", "PAGADO", "ANULADO"] | None = None


@enrutador.get("/finanzas/prestamos/excel")
@enrutador.get("/contabilidad/prestamos/excel")
def exportar_prestamos_excel(
    estado: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(PrestamoFinanciamiento).options(joinedload(PrestamoFinanciamiento.pagos))
    if estado:
        q = q.filter(PrestamoFinanciamiento.estado == estado.upper())
    filas = q.order_by(PrestamoFinanciamiento.id.desc()).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Préstamos"
    _estilo_encabezado_xlsx(
        ws,
        [
            "Código",
            "Acreedor",
            "Concepto",
            "Fecha Desembolso",
            "Vencimiento",
            "Capital Original USD",
            "Saldo Capital USD",
            "Tasa Mensual %",
            "Intereses Pagados USD",
            "Estado",
        ],
    )
    for pr in filas:
        ws.append(
            [
                pr.codigo,
                pr.acreedor,
                pr.concepto or "",
                pr.fecha_desembolso.isoformat(),
                pr.fecha_vencimiento.isoformat() if pr.fecha_vencimiento else "",
                float(_r2(pr.capital_original_usd)),
                float(_r2(pr.saldo_capital_usd)),
                float(_r2(pr.tasa_interes_mensual_pct)),
                float(_r2(pr.total_intereses_pagados_usd)),
                pr.estado,
            ]
        )
    _autoajustar_xlsx(ws)
    return _respuesta_xlsx(wb, "Prestamos_MegaLaptop.xlsx")


@enrutador.patch("/finanzas/prestamos/{prestamo_id}")
@enrutador.patch("/contabilidad/prestamos/{prestamo_id}")
def editar_prestamo(
    prestamo_id: int,
    datos: PrestamoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ADMINISTRATIVOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    pr = bd.query(PrestamoFinanciamiento).filter(PrestamoFinanciamiento.id == prestamo_id).first()
    if pr is None:
        raise HTTPException(status_code=404, detail="Préstamo no encontrado.")

    anterior = {
        "acreedor": pr.acreedor,
        "concepto": pr.concepto,
        "capital_original_usd": float(pr.capital_original_usd),
        "saldo_capital_usd": float(pr.saldo_capital_usd),
        "tasa_interes_mensual_pct": float(pr.tasa_interes_mensual_pct),
        "estado": pr.estado,
    }
    if datos.acreedor is not None:
        pr.acreedor = datos.acreedor.strip()
    if datos.concepto is not None:
        pr.concepto = datos.concepto.strip()
    if datos.fecha_desembolso is not None:
        pr.fecha_desembolso = datos.fecha_desembolso
    if datos.fecha_vencimiento is not None:
        pr.fecha_vencimiento = datos.fecha_vencimiento
    if datos.capital_original_usd is not None:
        pr.capital_original_usd = _r2(datos.capital_original_usd)
    if datos.saldo_capital_usd is not None:
        pr.saldo_capital_usd = _r2(datos.saldo_capital_usd)
    if datos.tasa_interes_mensual_pct is not None:
        pr.tasa_interes_mensual_pct = _r2(datos.tasa_interes_mensual_pct)
    if datos.estado is not None:
        pr.estado = datos.estado
        if datos.estado == "PAGADO":
            pr.saldo_capital_usd = Decimal("0.00")

    nuevo = {
        "acreedor": pr.acreedor,
        "concepto": pr.concepto,
        "capital_original_usd": float(pr.capital_original_usd),
        "saldo_capital_usd": float(pr.saldo_capital_usd),
        "tasa_interes_mensual_pct": float(pr.tasa_interes_mensual_pct),
        "estado": pr.estado,
    }
    registrar_auditoria(bd, usuario_actual, "PRESTAMOS", "EDITAR_PRESTAMO", pr.codigo, anterior, nuevo)
    bd.commit()
    return {"ok": True, "id": pr.id, "codigo": pr.codigo, **nuevo, "mensaje": f"Préstamo {pr.codigo} actualizado."}


@enrutador.delete("/finanzas/prestamos/{prestamo_id}")
@enrutador.delete("/contabilidad/prestamos/{prestamo_id}")
def eliminar_prestamo(
    prestamo_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    pr = (
        bd.query(PrestamoFinanciamiento)
        .options(joinedload(PrestamoFinanciamiento.pagos))
        .filter(PrestamoFinanciamiento.id == prestamo_id)
        .first()
    )
    if pr is None:
        raise HTTPException(status_code=404, detail="Préstamo no encontrado.")

    codigo = pr.codigo
    # Anular pagos vinculados en tesorería
    pago_ids = [pp.pago_id for pp in pr.pagos if pp.pago_id]
    if pago_ids:
        bd.query(Pago).filter(Pago.id.in_(pago_ids)).update(
            {Pago.anulado: True}, synchronize_session=False
        )
    bd.query(Pago).filter(
        Pago.origen_tipo == "PRESTAMO",
        Pago.origen_id == pr.id,
        Pago.anulado.is_(False),
    ).update({Pago.anulado: True}, synchronize_session=False)

    anterior = {"codigo": pr.codigo, "acreedor": pr.acreedor, "capital_original_usd": float(pr.capital_original_usd)}
    bd.delete(pr)
    registrar_auditoria(bd, usuario_actual, "PRESTAMOS", "ELIMINAR_PRESTAMO", codigo, anterior, {})
    bd.commit()
    return {"ok": True, "eliminado": True, "id": prestamo_id, "mensaje": f"Préstamo {codigo} eliminado."}


# ==============================================================================
# 7. CIERRE DIARIO DE CAJA: EXPORTAR EXCEL (PRIORIDAD 2)
# ==============================================================================
@enrutador.get("/finanzas/cierre-caja/excel")
@enrutador.get("/cierre-diario/excel")
def exportar_cierres_diarios_excel(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LECTURA_EJECUTIVA)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(CierreDiario).options(
        joinedload(CierreDiario.sucursal),
        joinedload(CierreDiario.cerrado_por),
    )
    if fecha_inicio is not None:
        q = q.filter(CierreDiario.fecha >= fecha_inicio)
    if fecha_fin is not None:
        q = q.filter(CierreDiario.fecha <= fecha_fin)
    if sucursal_id is not None:
        q = q.filter(CierreDiario.sucursal_id == sucursal_id)
    filas = q.order_by(CierreDiario.fecha.desc(), CierreDiario.id.desc()).limit(500).all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Cierres Diarios"
    _estilo_encabezado_xlsx(
        ws,
        [
            "ID",
            "Fecha",
            "Sucursal",
            "Encargado",
            "Tasa BCV",
            "Tasa USDT",
            "Ventas Promo USD",
            "Recibido Total USD",
            "Recepción Admin",
            "Cerrado Por",
            "Observaciones",
        ],
    )
    for c in filas:
        try:
            res = json.loads(c.resumen_json or "{}")
        except ValueError:
            res = {}
        ventas_usd = float((res.get("ventas_dia") or {}).get("total_promo_usd") or 0)
        recibido_usd = float((res.get("recibido_por_instrumento") or {}).get("total_usd") or 0)
        rec_admin = res.get("recepcion_administracion") or {}
        rec_txt = (
            f"Recibido ({rec_admin.get('recibido_por', '')})"
            if rec_admin.get("recibido")
            else "Pendiente"
        )
        ws.append(
            [
                c.id,
                c.fecha.isoformat(),
                c.sucursal.nombre if c.sucursal else "Administración General (Consolidado)",
                c.encargado_tienda_nombre,
                float(c.tasa_bcv),
                float(c.tasa_usdt),
                ventas_usd,
                recibido_usd,
                rec_txt,
                c.cerrado_por.nombre if c.cerrado_por else "",
                c.observaciones or "",
            ]
        )
    _autoajustar_xlsx(ws)
    return _respuesta_xlsx(wb, "Cierres_Diarios_MegaLaptop.xlsx")


# ==============================================================================
# 8. INVENTARIO DE EQUIPOS: EDITAR Y EXPORTAR EXCEL (PRIORIDAD 2)
# ==============================================================================
class EquipoEditarRapidoEntrada(BaseModel):
    modelo: str | None = Field(default=None, max_length=160)
    configuracion: str | None = Field(default=None, max_length=255)
    categoria: str | None = Field(default=None, max_length=100)
    ubicacion_id: int | None = None
    estado: str | None = None
    precio_promo_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    costo_compra_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    grado_estetico: str | None = Field(default=None, max_length=30)
    nota: str | None = Field(default=None, max_length=500)


@enrutador.get("/inventario/equipos/excel")
@enrutador.get("/logistica/equipos/excel")
def exportar_equipos_excel(
    estado: str | None = Query(default=None),
    ubicacion_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q = bd.query(Equipo).options(joinedload(Equipo.ubicacion))
    if estado:
        q = q.filter(Equipo.estado == estado.upper())
    if ubicacion_id is not None:
        q = q.filter(Equipo.ubicacion_id == ubicacion_id)
    filas = q.order_by(Equipo.id.desc()).limit(3000).all()

    ver_costos = es_administrador(usuario_actual)
    wb = Workbook()
    ws = wb.active
    ws.title = "Inventario Equipos"
    cols = ["ID", "Serial", "Modelo", "Configuración", "Categoría", "Ubicación", "Estado", "Precio Promo USD"]
    if ver_costos:
        cols.extend(["Costo Compra USD", "Costo Final USD"])
    cols.extend(["Grado", "Nota"])
    _estilo_encabezado_xlsx(ws, cols)

    for eq in filas:
        fila: list[Any] = [
            eq.id,
            eq.serial,
            eq.modelo,
            eq.configuracion or "",
            eq.categoria or "",
            eq.ubicacion.nombre if eq.ubicacion else "",
            eq.estado,
            float(_r2(eq.precio_promo_usd)),
        ]
        if ver_costos:
            fila.extend([float(_r2(eq.costo_compra_usd)), float(_r2(eq.costo_final_usd))])
        fila.extend([eq.grado_estetico or "", eq.nota or ""])
        ws.append(fila)
    _autoajustar_xlsx(ws)
    return _respuesta_xlsx(wb, "Inventario_Equipos_MegaLaptop.xlsx")


ROLES_PRECIO_MASIVO = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.ENCARGADO_TIENDA.value,
)


class PrecioMasivoEquiposEntrada(BaseModel):
    precio_promo_usd: Decimal = Field(ge=Decimal("0"))
    equipo_ids: list[int] | None = None
    modelo: str | None = Field(default=None, max_length=150)
    configuracion: str | None = Field(default=None, max_length=300)
    sucursal_id: int | None = None
    estado: str | None = None
    solo_sin_precio: bool = False
    motivo: str = Field(default="", max_length=300)


@enrutador.get("/inventario/equipos/grupos-precio")
def listar_grupos_precio_equipos(
    sucursal_id: int | None = Query(default=None),
    estado: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    solo_sin_precio: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Agrupa los equipos activos (excl. VENDIDO y CEMENTERIO) por modelo y especificaciones para asignar precios en lote."""
    from app.seguridad import puede_ver_costos
    from app.utils.normalizador_specs import perfil_comercial_equipo

    consulta = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(
            Equipo.estado.notin_(
                [EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value]
            )
        )
    )
    if sucursal_id:
        consulta = consulta.filter(Equipo.ubicacion_id == sucursal_id)
    if estado:
        consulta = consulta.filter(Equipo.estado == estado.strip().upper())

    equipos = consulta.order_by(Equipo.modelo.asc(), Equipo.serial.asc()).all()
    ver_costos = puede_ver_costos(usuario_actual.rol)
    texto_busq = (busqueda or "").strip().lower()

    grupos_map: dict[str, dict[str, Any]] = {}
    for eq in equipos:
        perfil = perfil_comercial_equipo(eq)
        clave_str = perfil["clave_str"]
        if texto_busq:
            blob = " ".join(
                [
                    perfil["marca"],
                    perfil["modelo"],
                    perfil["procesador"],
                    perfil["ram"],
                    perfil["almacenamiento"],
                    perfil["grafica"],
                    "tactil touch" if perfil["tactil"] else "",
                    perfil["caracteristicas"],
                    eq.configuracion or "",
                    eq.categoria or "",
                ]
            ).lower()
            if texto_busq not in blob:
                continue

        grp = grupos_map.get(clave_str)
        if grp is None:
            extras = [p for p in [perfil["grafica"], ("Pantalla Táctil" if perfil["tactil"] else "")] if p]
            grp = {
                "clave": clave_str,
                "marca": perfil["marca"],
                "modelo": perfil["modelo"],
                "procesador": perfil["procesador"],
                "ram": perfil["ram"],
                "almacenamiento": perfil["almacenamiento"],
                "configuracion": " · ".join(extras) if extras else perfil["caracteristicas"],
                "categoria": (eq.categoria or "").strip() or "Laptop",
                "cantidad": 0,
                "sin_precio": 0,
                "estados": {},
                "sucursales": {},
                "precios": [],
                "costos": [],
                "equipo_ids": [],
                "seriales_muestra": [],
            }
            grupos_map[clave_str] = grp

        precio_val = float(eq.precio_promo_usd or 0)
        grp["cantidad"] += 1
        if precio_val <= 0:
            grp["sin_precio"] += 1
        grp["estados"][eq.estado] = grp["estados"].get(eq.estado, 0) + 1
        nom_suc = eq.ubicacion.nombre if eq.ubicacion else "Sin sede"
        grp["sucursales"][nom_suc] = grp["sucursales"].get(nom_suc, 0) + 1
        grp["precios"].append(precio_val)
        grp["equipo_ids"].append(eq.id)
        if len(grp["seriales_muestra"]) < 5:
            grp["seriales_muestra"].append(eq.serial)
        if ver_costos:
            costo_tot = float(
                eq.costo_final_usd
                if (eq.costo_final_usd and eq.costo_final_usd > 0)
                else (
                    (eq.costo_compra_usd or 0)
                    + (eq.costo_flete_usd or 0)
                    + (eq.costo_taller_usd or 0)
                )
            )
            grp["costos"].append(costo_tot)

    resultado: list[dict[str, Any]] = []
    for grp in grupos_map.values():
        if solo_sin_precio and grp["sin_precio"] == 0:
            continue
        precios_pos = [p for p in grp["precios"] if p > 0]
        p_min = min(precios_pos) if precios_pos else 0.0
        p_max = max(precios_pos) if precios_pos else 0.0
        es_uniforme = (
            len(set(round(p, 2) for p in grp["precios"])) == 1
            and grp["precios"][0] > 0
        )
        item: dict[str, Any] = {
            "clave": grp["clave"],
            "marca": grp["marca"],
            "modelo": grp["modelo"],
            "procesador": grp["procesador"],
            "ram": grp["ram"],
            "almacenamiento": grp["almacenamiento"],
            "configuracion": grp["configuracion"],
            "categoria": grp["categoria"],
            "cantidad": grp["cantidad"],
            "sin_precio": grp["sin_precio"],
            "estados": grp["estados"],
            "sucursales": grp["sucursales"],
            "precio_min_usd": round(p_min, 2),
            "precio_max_usd": round(p_max, 2),
            "precio_uniforme": es_uniforme,
            "precio_sugerido_usd": round(p_max, 2) if p_max > 0 else 0.0,
            "equipo_ids": grp["equipo_ids"],
            "seriales_muestra": grp["seriales_muestra"],
        }
        if ver_costos:
            costos_pos = [c for c in grp["costos"] if c > 0]
            item["costo_promedio_usd"] = (
                round(sum(costos_pos) / len(costos_pos), 2) if costos_pos else 0.0
            )
        resultado.append(item)

    resultado.sort(key=lambda x: (-x["sin_precio"], -x["cantidad"], x["modelo"]))
    return resultado


@enrutador.patch("/inventario/equipos/precio-masivo")
@enrutador.patch("/logistica/equipos/precio-masivo")
def actualizar_precio_masivo_equipos(
    datos: PrecioMasivoEquiposEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PRECIO_MASIVO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Actualiza el precio_promo_usd en lote por grupo de modelo + especificaciones/características (excluye VENDIDO y CEMENTERIO)."""
    consulta = bd.query(Equipo).filter(
        Equipo.estado.notin_(
            [EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value]
        )
    )
    if datos.equipo_ids:
        consulta = consulta.filter(Equipo.id.in_(datos.equipo_ids))
    else:
        if not (datos.modelo and datos.modelo.strip()):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes indicar equipo_ids o un modelo para aplicar el precio masivo.",
            )
        consulta = consulta.filter(Equipo.modelo.ilike(datos.modelo.strip()))
        if datos.configuracion is not None and datos.configuracion.strip():
            consulta = consulta.filter(
                Equipo.configuracion.ilike(datos.configuracion.strip())
            )
        if datos.sucursal_id:
            consulta = consulta.filter(Equipo.ubicacion_id == datos.sucursal_id)
        if datos.estado:
            consulta = consulta.filter(Equipo.estado == datos.estado.strip().upper())

    if datos.solo_sin_precio:
        consulta = consulta.filter(
            (Equipo.precio_promo_usd.is_(None)) | (Equipo.precio_promo_usd <= 0)
        )

    equipos = consulta.all()
    if not equipos:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No se encontraron equipos elegibles para actualizar el precio.",
        )

    nuevo_precio = _r2(datos.precio_promo_usd)
    seriales_act: list[str] = []
    precios_previos: set[float] = set()
    for eq in equipos:
        precios_previos.add(float(eq.precio_promo_usd or 0))
        eq.precio_promo_usd = nuevo_precio
        seriales_act.append(eq.serial)

    modelo_ref = (datos.modelo or equipos[0].modelo or "LOTE").strip()
    registrar_auditoria(
        bd,
        usuario_actual,
        "INVENTARIO",
        "PRECIO_MASIVO_POR_MODELO",
        modelo_ref[:60],
        {"precios_previos_usd": sorted(precios_previos)[:10]},
        {
            "precio_nuevo_usd": float(nuevo_precio),
            "cantidad_actualizada": len(equipos),
            "solo_sin_precio": datos.solo_sin_precio,
            "motivo": datos.motivo.strip(),
            "seriales_muestra": seriales_act[:15],
        },
    )
    bd.commit()
    return {
        "ok": True,
        "actualizados": len(equipos),
        "precio_promo_usd": float(nuevo_precio),
        "modelo": modelo_ref,
        "seriales": seriales_act[:20],
    }


class RenombrarModeloLoteEntrada(BaseModel):
    equipo_ids: list[int] = Field(..., min_length=1)
    nuevo_modelo: str = Field(..., min_length=1, max_length=200)
    nueva_configuracion: str | None = Field(default=None, max_length=255)


@enrutador.patch("/inventario/equipos/renombrar-modelo")
def renombrar_modelo_equipos_lote(
    datos: RenombrarModeloLoteEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Permite a DIRECCION renombrar el modelo (y opcionalmente specs) de uno o varios equipos en lote."""
    nuevo_mod = datos.nuevo_modelo.strip()
    if not nuevo_mod:
        raise HTTPException(status_code=400, detail="El nuevo nombre de modelo no puede estar vacío.")

    equipos = bd.query(Equipo).filter(Equipo.id.in_(datos.equipo_ids)).all()
    if not equipos:
        raise HTTPException(status_code=404, detail="No se encontraron equipos para renombrar.")

    actualizados: list[str] = []
    for eq in equipos:
        ant = {"modelo": eq.modelo, "configuracion": eq.configuracion}
        eq.modelo = nuevo_mod
        if datos.nueva_configuracion is not None:
            eq.configuracion = datos.nueva_configuracion.strip()
        registrar_auditoria(
            bd,
            usuario_actual,
            "INVENTARIO",
            "RENOMBRAR_MODELO_LOTE",
            eq.serial,
            ant,
            {"modelo": eq.modelo, "configuracion": eq.configuracion},
        )
        actualizados.append(eq.serial)

    bd.commit()
    return {
        "ok": True,
        "actualizados": len(actualizados),
        "nuevo_modelo": nuevo_mod,
        "mensaje": f"Se actualizó el nombre a '{nuevo_mod}' en {len(actualizados)} equipo(s).",
    }


@enrutador.patch("/inventario/equipos/{equipo_id}")
@enrutador.patch("/logistica/equipos/{equipo_id}")
def editar_equipo_rapido(
    equipo_id: int,
    datos: EquipoEditarRapidoEntrada,
    usuario_actual: Usuario = Depends(
        requerir_roles(
            RolUsuario.DIRECCION.value,
            RolUsuario.ADMINISTRACION.value,
            RolUsuario.LOGISTICA.value,
            RolUsuario.ENCARGADO_TIENDA.value,
        )
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    eq = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if eq is None:
        raise HTTPException(status_code=404, detail="Equipo no encontrado.")

    anterior = {
        "modelo": eq.modelo,
        "configuracion": eq.configuracion,
        "ubicacion_id": eq.ubicacion_id,
        "estado": eq.estado,
        "precio_promo_usd": float(eq.precio_promo_usd),
        "costo_compra_usd": float(eq.costo_compra_usd),
    }

    if datos.modelo is not None:
        eq.modelo = datos.modelo.strip()
    if datos.configuracion is not None:
        eq.configuracion = datos.configuracion.strip()
    if datos.categoria is not None:
        eq.categoria = datos.categoria.strip()
    if datos.ubicacion_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == datos.ubicacion_id).first()
        if suc is None:
            raise HTTPException(status_code=404, detail="Sucursal destino no encontrada.")
        eq.ubicacion_id = suc.id
    if datos.estado is not None:
        estados_validos = {e.value for e in EstadoEquipo}
        est_u = datos.estado.strip().upper()
        if est_u not in estados_validos:
            raise HTTPException(status_code=400, detail=f"Estado inválido: {datos.estado}")
        eq.estado = est_u
    if datos.precio_promo_usd is not None:
        eq.precio_promo_usd = _r2(datos.precio_promo_usd)
    if datos.costo_compra_usd is not None and es_administrador(usuario_actual):
        eq.costo_compra_usd = _r2(datos.costo_compra_usd)
        eq.costo_final_usd = _r2(
            Decimal(eq.costo_compra_usd or 0)
            + Decimal(eq.costo_flete_usd or 0)
            + Decimal(eq.costo_taller_usd or 0)
            + Decimal(eq.costo_componentes_usd or 0)
            + Decimal(eq.comision_preparacion_usd or 0)
        )
    if datos.grado_estetico is not None:
        eq.grado_estetico = datos.grado_estetico.strip()
    if datos.nota is not None:
        eq.nota = datos.nota.strip()

    nuevo = {
        "modelo": eq.modelo,
        "configuracion": eq.configuracion,
        "ubicacion_id": eq.ubicacion_id,
        "estado": eq.estado,
        "precio_promo_usd": float(eq.precio_promo_usd),
        "costo_compra_usd": float(eq.costo_compra_usd),
    }
    registrar_auditoria(bd, usuario_actual, "INVENTARIO", "EDITAR_EQUIPO", eq.serial, anterior, nuevo)
    bd.commit()
    return {
        "ok": True,
        "id": eq.id,
        "serial": eq.serial,
        **nuevo,
        "mensaje": f"Equipo {eq.serial} actualizado correctamente.",
    }


# ==============================================================================
# 9. CATÁLOGO: EDITAR ARTÍCULO Y EXPORTAR EXCEL (PRIORIDAD 2)
# ==============================================================================
class CatalogoEditarEntrada(BaseModel):
    sku: str | None = Field(default=None, max_length=80)
    descripcion: str | None = Field(default=None, max_length=255)
    tipo: str | None = None
    categoria: str | None = Field(default=None, max_length=100)
    stock_minimo: int | None = Field(default=None, ge=0)
    activo: bool | None = None
    precio_promo_usd: Decimal | None = Field(default=None, gt=Decimal("0"))
    costo_referencia_usd: Decimal | None = Field(default=None, ge=Decimal("0"))


@enrutador.get("/catalogo/excel")
def exportar_catalogo_excel(
    solo_activos: bool = Query(default=False),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    hoy = obtener_fecha_hoy()
    porcentaje_recargo, tasa_bcv = obtener_contexto_tasa(bd, hoy)
    q = bd.query(CatalogoArticulo).options(joinedload(CatalogoArticulo.precios))
    if solo_activos:
        q = q.filter(CatalogoArticulo.activo.is_(True))
    articulos = q.order_by(CatalogoArticulo.sku.asc()).all()

    ver_costos = es_administrador(usuario_actual)
    wb = Workbook()
    ws = wb.active
    ws.title = "Catálogo Precios"
    cols = ["SKU", "Descripción", "Tipo", "Categoría", "Precio Promo USD", "Precio Regular USD", "Precio Bs"]
    if ver_costos:
        cols.append("Costo Ref. USD")
    cols.extend(["Stock Mínimo", "Activo"])
    _estilo_encabezado_xlsx(ws, cols)

    for art in articulos:
        pv = obtener_precio_vigente(art, hoy)
        data = construir_articulo_salida(
            art,
            pv,
            porcentaje_recargo,
            tasa_bcv,
            ver_costos,
        )
        fila: list[Any] = [
            data["sku"],
            data["descripcion"],
            data["tipo"],
            data["categoria"],
            data.get("precio_promo_usd") or 0,
            data.get("precio_regular_usd") or 0,
            data.get("precio_bs") or 0,
        ]
        if ver_costos:
            fila.append(data.get("costo_referencia_usd") or 0)
        fila.extend([data.get("stock_minimo", 0), "Sí" if data.get("activo") else "No"])
        ws.append(fila)
    _autoajustar_xlsx(ws)
    return _respuesta_xlsx(wb, "Catalogo_Precios_MegaLaptop.xlsx")


@enrutador.patch("/catalogo/{articulo_id}")
def editar_articulo_catalogo(
    articulo_id: int,
    datos: CatalogoEditarEntrada,
    usuario_actual: Usuario = Depends(
        requerir_roles(
            RolUsuario.DIRECCION.value,
            RolUsuario.ADMINISTRACION.value,
            RolUsuario.LOGISTICA.value,
        )
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    art = (
        bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .filter(CatalogoArticulo.id == articulo_id)
        .first()
    )
    if art is None:
        raise HTTPException(status_code=404, detail="Artículo no encontrado en catálogo.")

    anterior = {
        "sku": art.sku,
        "descripcion": art.descripcion,
        "categoria": art.categoria,
        "stock_minimo": art.stock_minimo,
        "activo": art.activo,
    }
    if datos.sku is not None and datos.sku.strip():
        sku_nuevo = datos.sku.strip().upper()
        if sku_nuevo != art.sku:
            dup = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku_nuevo).first()
            if dup is not None:
                raise HTTPException(status_code=409, detail=f"Ya existe un artículo con SKU {sku_nuevo}.")
            art.sku = sku_nuevo
    if datos.descripcion is not None and datos.descripcion.strip():
        art.descripcion = datos.descripcion.strip()
    if datos.tipo is not None:
        tipos_validos = {t.value for t in TipoArticulo}
        if datos.tipo.upper() not in tipos_validos:
            raise HTTPException(status_code=400, detail=f"Tipo de artículo inválido: {datos.tipo}")
        art.tipo = datos.tipo.upper()
    if datos.categoria is not None:
        art.categoria = datos.categoria.strip()
    if datos.stock_minimo is not None:
        art.stock_minimo = datos.stock_minimo
    if datos.activo is not None:
        art.activo = datos.activo

    hoy = obtener_fecha_hoy()
    if datos.precio_promo_usd is not None or datos.costo_referencia_usd is not None:
        pv = obtener_precio_vigente(art, hoy)
        promo_val = _r2(datos.precio_promo_usd) if datos.precio_promo_usd is not None else (
            pv.precio_promo_usd if pv else Decimal("0.00")
        )
        costo_val = (
            _r2(datos.costo_referencia_usd)
            if datos.costo_referencia_usd is not None and es_administrador(usuario_actual)
            else (pv.costo_referencia_usd if pv else None)
        )
        bd.add(
            CatalogoPrecio(
                articulo_id=art.id,
                precio_promo_usd=promo_val,
                precio_regular_fijo_usd=pv.precio_regular_fijo_usd if pv else None,
                costo_referencia_usd=costo_val,
                fecha_vigencia=hoy,
                creado_por_id=usuario_actual.id,
            )
        )

    nuevo = {
        "sku": art.sku,
        "descripcion": art.descripcion,
        "categoria": art.categoria,
        "stock_minimo": art.stock_minimo,
        "activo": art.activo,
    }
    registrar_auditoria(bd, usuario_actual, "CATALOGO", "EDITAR_ARTICULO", art.sku, anterior, nuevo)
    bd.commit()
    return {
        "ok": True,
        "id": art.id,
        **nuevo,
        "mensaje": f"Artículo {art.sku} actualizado correctamente.",
    }


# ==============================================================================
# 10. LIBRO DETALLADO DE BANCOS Y CAJAS (ENTRADAS Y SALIDAS CON BUSCADOR)
# ==============================================================================


@enrutador.get("/finanzas/tesoreria/libro-movimientos")
def libro_movimientos_bancos_y_cajas(
    instrumento_id: int | None = Query(default=None),
    tipo_movimiento: str | None = Query(default=None),
    tipo_documento: str | None = Query(default=None),
    fecha_desde: date | None = Query(default=None),
    fecha_hasta: date | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    limite: int = Query(default=500, ge=1, le=2000),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LECTURA_EJECUTIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Devuelve TODOS los movimientos (entradas y salidas) de bancos y cajas con todos sus detalles
    (cliente/proveedor, nro. venta, referencia, tasas, montos origen/USD, conciliación, nota)
    más los saldos actuales de cada banco/caja y los totales del filtro activo.
    """
    from app.servicios.tesoreria_guard import es_instrumento_liquido

    hoy = obtener_fecha_hoy()
    bcv_hoy, usdt_hoy = _obtener_tasas_dia(bd, hoy)
    tasa_conv = usdt_hoy if usdt_hoy > 0 else bcv_hoy

    instrumentos = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.nombre.asc())
        .all()
    )
    insts_liquidos = [i for i in instrumentos if es_instrumento_liquido(i)]

    gastos_por_id: dict[int, FacturaGastoFiscal] = {
        g.id: g for g in bd.query(FacturaGastoFiscal).all()
    }

    pagos_todos = (
        bd.query(Pago)
        .options(
            joinedload(Pago.instrumento),
            joinedload(Pago.venta).joinedload(Venta.cliente),
            joinedload(Pago.venta).joinedload(Venta.asesor),
            joinedload(Pago.venta).joinedload(Venta.creado_por),
            joinedload(Pago.venta).joinedload(Venta.sucursal),
            joinedload(Pago.verificado_por),
        )
        .filter(Pago.anulado.is_(False), Pago.estado_verificacion != "ANULADO")
        .order_by(Pago.fecha.desc(), Pago.id.desc())
        .all()
    )

    saldos_orig_map: dict[int, Decimal] = {
        i.id: Decimal(str(getattr(i, "saldo_inicial", 0) or 0)) for i in insts_liquidos
    }
    conteo_inst_map: dict[int, int] = {i.id: 0 for i in insts_liquidos}
    for p in pagos_todos:
        if p.instrumento_id not in saldos_orig_map:
            continue
        signo = Decimal("1") if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value else Decimal("-1")
        saldos_orig_map[p.instrumento_id] += signo * Decimal(str(p.monto_moneda_origen or 0))
        conteo_inst_map[p.instrumento_id] += 1

    saldos_cuentas: list[dict[str, Any]] = []
    for inst in insts_liquidos:
        s_orig = _r2(saldos_orig_map.get(inst.id, Decimal("0.00")))
        s_usd = (
            _r2(s_orig / tasa_conv)
            if inst.moneda == MonedaInstrumento.BS.value and tasa_conv > 0
            else s_orig
        )
        saldos_cuentas.append(
            {
                "id": inst.id,
                "nombre": inst.nombre,
                "moneda": inst.moneda,
                "tipo_instrumento": inst.tipo_instrumento or "",
                "sucursal_id": inst.sucursal_id,
                "saldo_moneda_origen": float(s_orig),
                "saldo_usd": float(s_usd),
                "cantidad_movimientos": conteo_inst_map.get(inst.id, 0),
            }
        )

    tipo_mov_norm = (tipo_movimiento or "").strip().upper()
    tipo_doc_norm = (tipo_documento or "").strip().upper()
    q_norm = (busqueda or "").strip().lower()
    q_num = q_norm.replace("$", "").replace("bs", "").replace(" ", "").replace(",", ".")

    movimientos_out: list[dict[str, Any]] = []
    total_ent_usd = Decimal("0.00")
    total_sal_usd = Decimal("0.00")
    total_ent_bs = Decimal("0.00")
    total_sal_bs = Decimal("0.00")
    cant_ent = 0
    cant_sal = 0

    for p in pagos_todos:
        if instrumento_id is not None and p.instrumento_id != instrumento_id:
            continue
        if tipo_mov_norm in ("INGRESO", "EGRESO") and p.tipo_movimiento != tipo_mov_norm:
            continue
        if tipo_doc_norm and (p.tipo_documento or "").upper() != tipo_doc_norm:
            continue
        if fecha_desde is not None and p.fecha < fecha_desde:
            continue
        if fecha_hasta is not None and p.fecha > fecha_hasta:
            continue

        inst_nom = p.instrumento.nombre if p.instrumento else f"Cuenta #{p.instrumento_id}"
        venta_num = p.venta.numero_venta if p.venta else None
        cliente_nom = p.venta.cliente.nombre if (p.venta and p.venta.cliente) else ""
        asesor_nom = ""
        if p.venta:
            if p.venta.asesor:
                asesor_nom = p.venta.asesor.nombre
            elif p.venta.creado_por:
                asesor_nom = p.venta.creado_por.nombre
        suc_nom = p.venta.sucursal.nombre if (p.venta and p.venta.sucursal) else ""
        gasto = None
        if getattr(p, "origen_tipo", None) in ("GASTO", "FACTURA_GASTO") and getattr(p, "origen_id", None):
            gasto = gastos_por_id.get(int(p.origen_id))
        tercero_nom = cliente_nom or (getattr(gasto, "razon_social", "") if gasto else "")
        categoria_gasto = (
            getattr(gasto, "categoria_gasto", "") if gasto else (getattr(p, "categoria", "") or "")
        )
        verif_nom = p.verificado_por.nombre if p.verificado_por else ""

        monto_orig = _r2(p.monto_moneda_origen)
        usd_nom = _r2(p.usd_nominal)
        usd_real = _r2(p.usd_real if p.usd_real and p.usd_real > 0 else p.usd_nominal)
        es_ingreso = p.tipo_movimiento == TipoMovimientoPago.INGRESO.value
        signo = Decimal("1") if es_ingreso else Decimal("-1")

        fecha_iso = p.fecha.isoformat()
        fecha_latam = p.fecha.strftime("%d/%m/%Y")

        if q_norm:
            haystack = " ".join(
                [
                    str(p.id),
                    fecha_iso,
                    fecha_latam,
                    inst_nom,
                    p.moneda or "",
                    p.tipo_movimiento or "",
                    "entrada ingreso" if es_ingreso else "salida egreso",
                    p.tipo_documento or "",
                    venta_num or "",
                    tercero_nom,
                    asesor_nom,
                    suc_nom,
                    categoria_gasto,
                    verif_nom,
                    p.referencia or "",
                    p.nota or "",
                    f"{float(monto_orig):.2f}",
                    f"{float(usd_real):.2f}",
                    f"{float(monto_orig):.2f}".replace(".", ","),
                    f"{float(usd_real):.2f}".replace(".", ","),
                ]
            ).lower()
            if q_norm not in haystack and (not q_num or q_num not in haystack):
                continue

        if es_ingreso:
            cant_ent += 1
            total_ent_usd += usd_real
            if p.moneda == MonedaInstrumento.BS.value:
                total_ent_bs += monto_orig
        else:
            cant_sal += 1
            total_sal_usd += usd_real
            if p.moneda == MonedaInstrumento.BS.value:
                total_sal_bs += monto_orig

        if len(movimientos_out) < limite:
            movimientos_out.append(
                {
                    "id": p.id,
                    "fecha": fecha_iso,
                    "tipo_movimiento": p.tipo_movimiento,
                    "tipo_documento": p.tipo_documento,
                    "instrumento_id": p.instrumento_id,
                    "instrumento": inst_nom,
                    "moneda": p.moneda,
                    "monto_moneda_origen": float(monto_orig),
                    "monto_firmado": float(_r2(signo * monto_orig)),
                    "usd_nominal": float(usd_nom),
                    "usd_real": float(usd_real),
                    "usd_firmado": float(_r2(signo * usd_real)),
                    "tasa_bcv_dia": float(_r2(p.tasa_bcv_dia)),
                    "tasa_usdt_dia": float(_r2(p.tasa_usdt_dia)),
                    "referencia": p.referencia or "",
                    "nota": p.nota or "",
                    "tercero_nombre": tercero_nom,
                    "venta_id": p.venta_id,
                    "numero_venta": venta_num,
                    "asesor": asesor_nom,
                    "sucursal": suc_nom,
                    "categoria_gasto": categoria_gasto,
                    "estado_verificacion": p.estado_verificacion,
                    "conciliado": bool(p.conciliado),
                    "verificado_por": verif_nom,
                }
            )

    return {
        "saldos_cuentas": saldos_cuentas,
        "movimientos": movimientos_out,
        "resumen": {
            "total_registros": cant_ent + cant_sal,
            "mostrados": len(movimientos_out),
            "cantidad_entradas": cant_ent,
            "cantidad_salidas": cant_sal,
            "total_entradas_usd": float(_r2(total_ent_usd)),
            "total_salidas_usd": float(_r2(total_sal_usd)),
            "neto_usd": float(_r2(total_ent_usd - total_sal_usd)),
            "total_entradas_bs": float(_r2(total_ent_bs)),
            "total_salidas_bs": float(_r2(total_sal_bs)),
            "neto_bs": float(_r2(total_ent_bs - total_sal_bs)),
        },
    }


# ==============================================================================
# 10. AUDITORÍA DE INTEGRIDAD MENSUAL (SOLO LECTURA — VERIFICACIÓN TOTAL DE BD)
# ==============================================================================
@enrutador.get("/finanzas/auditoria/integridad-mensual")
@enrutador.get("/admin/auditoria/integridad-mensual")
def verificar_integridad_mensual(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario_actual: Usuario = Depends(
        requerir_roles(
            RolUsuario.DIRECCION.value,
            RolUsuario.ADMINISTRACION.value,
            RolUsuario.DIRECTOR.value,
        )
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Ejecuta una auditoría completa de solo lectura sobre todas las tablas operativas y financieras del período."""
    from datetime import timedelta, timezone
    from zoneinfo import ZoneInfo

    from sqlalchemy import func as _func, or_ as _or

    from app.modelos_admin import ActivoFijo, AuditLog
    from app.modelos_finanzas import CuentaPorCobrar, VentaDetalle
    from app.modelos_logistica import Compra, Traslado
    from app.modelos_taller import CasoPostventa, OrdenRecepcionTecnica, Preparacion

    hoy = obtener_fecha_hoy()
    f_ini = fecha_inicio or hoy.replace(day=1)
    f_fin = fecha_fin or hoy

    tz_caracas = ZoneInfo("America/Caracas")
    dt_ini_utc = datetime(f_ini.year, f_ini.month, f_ini.day, 0, 0, 0, tzinfo=tz_caracas).astimezone(timezone.utc)
    dt_fin_utc = (
        datetime(f_fin.year, f_fin.month, f_fin.day, 0, 0, 0, tzinfo=tz_caracas) + timedelta(days=1)
    ).astimezone(timezone.utc)

    # 1. Ventas del período
    ventas_mes = (
        bd.query(Venta)
        .filter(Venta.fecha >= f_ini, Venta.fecha <= f_fin)
        .order_by(Venta.id.asc())
        .all()
    )
    ventas_activas = [v for v in ventas_mes if (v.estado or "").upper() != "ANULADA"]
    ventas_anuladas = [v for v in ventas_mes if (v.estado or "").upper() == "ANULADA"]
    total_ventas_usd = round(sum(float(v.total_promo_usd or 0) for v in ventas_activas), 2)
    ventas_sin_detalle = 0
    if ventas_activas:
        ids_v = [v.id for v in ventas_activas]
        con_det = {
            r[0]
            for r in bd.query(VentaDetalle.venta_id)
            .filter(VentaDetalle.venta_id.in_(ids_v))
            .distinct()
            .all()
        }
        ventas_sin_detalle = sum(1 for vid in ids_v if vid not in con_det)

    # 2. Pagos / Tesorería del período
    pagos_mes = (
        bd.query(Pago)
        .filter(Pago.fecha >= f_ini, Pago.fecha <= f_fin, Pago.anulado.is_(False))
        .all()
    )
    pagos_ingresos = [p for p in pagos_mes if (p.tipo_movimiento or "").upper() == "INGRESO"]
    pagos_egresos = [p for p in pagos_mes if (p.tipo_movimiento or "").upper() == "EGRESO"]
    pagos_sin_instrumento = sum(1 for p in pagos_mes if p.instrumento_id is None)
    instrumentos_activos = (
        bd.query(_func.count(InstrumentoFinanciero.id))
        .filter(InstrumentoFinanciero.activo.is_(True))
        .scalar()
        or 0
    )

    # 3. Compras del período
    compras_mes = (
        bd.query(Compra)
        .filter(Compra.fecha >= f_ini, Compra.fecha <= f_fin)
        .all()
    )
    compras_por_estado: dict[str, int] = {}
    total_compras_usd = 0.0
    for c in compras_mes:
        est = (getattr(c, "estado", None) or "REGISTRADA").upper()
        compras_por_estado[est] = compras_por_estado.get(est, 0) + 1
        total_compras_usd += float(
            getattr(c, "total_compra_usd", None)
            or getattr(c, "monto_mercancia_usd", None)
            or 0
        )

    # 4. Inventario de Equipos
    eq_estados_rows = (
        bd.query(Equipo.estado, _func.count(Equipo.id))
        .group_by(Equipo.estado)
        .all()
    )
    equipos_por_estado = {str(est): int(cnt) for est, cnt in eq_estados_rows}
    total_equipos = sum(equipos_por_estado.values())
    seriales_duplicados = (
        bd.query(Equipo.serial)
        .group_by(Equipo.serial)
        .having(_func.count(Equipo.id) > 1)
        .count()
    )
    equipos_sin_ubicacion = (
        bd.query(_func.count(Equipo.id))
        .filter(Equipo.ubicacion_id.is_(None))
        .scalar()
        or 0
    )
    equipos_recibidos_mes = (
        bd.query(_func.count(Equipo.id))
        .filter(Equipo.creado_en >= dt_ini_utc, Equipo.creado_en < dt_fin_utc)
        .scalar()
        or 0
    )
    preparaciones_mes = (
        bd.query(_func.count(Preparacion.id))
        .filter(Preparacion.fecha >= dt_ini_utc, Preparacion.fecha < dt_fin_utc)
        .scalar()
        or 0
    )
    catalogo_skus_activos = (
        bd.query(_func.count(CatalogoArticulo.id))
        .filter(CatalogoArticulo.activo.is_(True))
        .scalar()
        or 0
    )

    # 5. Traslados, Gastos, Activos Fijos, CxC y Taller
    col_fecha_tr = getattr(Traslado, "creado_en", None) or getattr(Traslado, "fecha_envio", None) or getattr(Traslado, "fecha", None)
    q_tr = bd.query(Traslado)
    if col_fecha_tr is not None:
        q_tr = q_tr.filter(col_fecha_tr >= dt_ini_utc, col_fecha_tr < dt_fin_utc)
    traslados_mes = q_tr.all()
    traslados_por_estado: dict[str, int] = {}
    for tr in traslados_mes:
        est = (tr.estado or "SIN_ESTADO").upper()
        traslados_por_estado[est] = traslados_por_estado.get(est, 0) + 1

    gastos_mes = (
        bd.query(FacturaGastoFiscal)
        .filter(
            FacturaGastoFiscal.fecha_emision >= f_ini,
            FacturaGastoFiscal.fecha_emision <= f_fin,
            FacturaGastoFiscal.estado != "ANULADA",
        )
        .all()
    )
    total_gastos_usd = round(sum(float(g.monto_total_usd or 0) for g in gastos_mes), 2)

    activos_fijos_total = bd.query(_func.count(ActivoFijo.id)).scalar() or 0
    cxc_todas = bd.query(CuentaPorCobrar).filter(CuentaPorCobrar.estado != "ANULADA").all()
    cxc_pendientes = [c for c in cxc_todas if (c.estado or "").upper() in ("PENDIENTE", "PARCIAL")]
    cxc_pagadas = [c for c in cxc_todas if (c.estado or "").upper() == "PAGADA"]
    cxc_saldo_total_usd = round(sum(float(c.saldo_pendiente_usd or 0) for c in cxc_pendientes), 2)

    ordenes_st_mes = (
        bd.query(_func.count(OrdenRecepcionTecnica.id))
        .filter(
            OrdenRecepcionTecnica.fecha_recepcion >= dt_ini_utc,
            OrdenRecepcionTecnica.fecha_recepcion < dt_fin_utc,
        )
        .scalar()
        or 0
    )
    casos_postventa_total = bd.query(_func.count(CasoPostventa.id)).scalar() or 0

    # 6. Bitácora de auditoría: eventos críticos
    col_aud_dt = getattr(AuditLog, "fecha", None) or getattr(AuditLog, "creado_en", None) or getattr(AuditLog, "timestamp", None)
    q_aud_cnt = bd.query(_func.count(AuditLog.id))
    q_aud_crit = bd.query(AuditLog).filter(
        _or(
            AuditLog.accion.ilike("%ANUL%"),
            AuditLog.accion.ilike("%ELIMIN%"),
            AuditLog.accion.ilike("%BAJA%"),
            AuditLog.accion.ilike("%RESET%"),
            AuditLog.accion.ilike("%CORR%"),
        )
    )
    if col_aud_dt is not None:
        q_aud_cnt = q_aud_cnt.filter(col_aud_dt >= dt_ini_utc, col_aud_dt < dt_fin_utc)
        q_aud_crit = q_aud_crit.filter(col_aud_dt >= dt_ini_utc, col_aud_dt < dt_fin_utc).order_by(col_aud_dt.desc())
    else:
        q_aud_crit = q_aud_crit.order_by(AuditLog.id.desc())
    aud_total_mes = q_aud_cnt.scalar() or 0
    aud_criticas_rows = q_aud_crit.limit(30).all()
    eventos_criticos = []
    for a in aud_criticas_rows:
        dt_val = getattr(a, "fecha", None) or getattr(a, "creado_en", None) or getattr(a, "timestamp", None)
        eventos_criticos.append(
            {
                "id": a.id,
                "fecha": dt_val.astimezone(tz_caracas).strftime("%Y-%m-%d %H:%M")
                if dt_val and getattr(dt_val, "tzinfo", None)
                else str(dt_val or ""),
                "usuario": a.usuario_nombre or "Sistema",
                "rol": a.rol or "",
                "modulo": a.modulo,
                "accion": a.accion,
                "entidad_id": a.entidad_id or "—",
            }
        )

    checks = [
        {
            "nombre": "Seriales únicos en Inventario",
            "estado": "OK" if seriales_duplicados == 0 else "ALERTA",
            "detalle": "0 seriales duplicados en toda la base de datos."
            if seriales_duplicados == 0
            else f"Se detectaron {seriales_duplicados} serial(es) duplicados.",
        },
        {
            "nombre": "Equipos con sucursal válida",
            "estado": "OK" if equipos_sin_ubicacion == 0 else "ALERTA",
            "detalle": f"Todos los {total_equipos} equipos tienen sucursal asignada."
            if equipos_sin_ubicacion == 0
            else f"{equipos_sin_ubicacion} equipo(s) sin ubicación.",
        },
        {
            "nombre": "Integridad de Notas de Venta",
            "estado": "OK" if ventas_sin_detalle == 0 else "ALERTA",
            "detalle": f"Las {len(ventas_activas)} notas activas del período tienen ítems válidos."
            if ventas_sin_detalle == 0
            else f"{ventas_sin_detalle} nota(s) sin detalle de ítems.",
        },
        {
            "nombre": "Movimientos de Tesorería / Pagos",
            "estado": "OK" if pagos_sin_instrumento == 0 else "ALERTA",
            "detalle": f"Los {len(pagos_mes)} movimientos del período están vinculados a cajas/bancos."
            if pagos_sin_instrumento == 0
            else f"{pagos_sin_instrumento} movimiento(s) sin caja/banco asociado.",
        },
    ]

    estado_general = "INTEGRO" if all(c["estado"] == "OK" for c in checks) else "CON_OBSERVACIONES"

    return {
        "fecha_inicio": f_ini.isoformat(),
        "fecha_fin": f_fin.isoformat(),
        "verificado_en": datetime.now(tz_caracas).strftime("%d/%m/%Y %H:%M:%S"),
        "estado_general": estado_general,
        "checks": checks,
        "resumen": {
            "ventas_activas": len(ventas_activas),
            "ventas_anuladas": len(ventas_anuladas),
            "ventas_total_promo_usd": total_ventas_usd,
            "primera_nota": ventas_mes[0].numero_venta if ventas_mes else "—",
            "ultima_nota": ventas_mes[-1].numero_venta if ventas_mes else "—",
            "pagos_total": len(pagos_mes),
            "pagos_ingresos": len(pagos_ingresos),
            "pagos_egresos": len(pagos_egresos),
            "instrumentos_activos": int(instrumentos_activos),
            "compras_mes": len(compras_mes),
            "compras_total_usd": round(total_compras_usd, 2),
            "compras_por_estado": compras_por_estado,
            "equipos_total_bd": total_equipos,
            "equipos_por_estado": equipos_por_estado,
            "equipos_recibidos_mes": int(equipos_recibidos_mes),
            "preparaciones_mes": int(preparaciones_mes),
            "catalogo_skus_activos": int(catalogo_skus_activos),
            "traslados_mes": len(traslados_mes),
            "traslados_por_estado": traslados_por_estado,
            "gastos_mes": len(gastos_mes),
            "gastos_total_usd": total_gastos_usd,
            "activos_fijos_total": int(activos_fijos_total),
            "cxc_pendientes": len(cxc_pendientes),
            "cxc_pagadas": len(cxc_pagadas),
            "cxc_saldo_pendiente_usd": cxc_saldo_total_usd,
            "ordenes_st_mes": int(ordenes_st_mes),
            "casos_postventa_total": int(casos_postventa_total),
            "auditoria_eventos_mes": int(aud_total_mes),
        },
        "eventos_criticos": eventos_criticos,
    }
