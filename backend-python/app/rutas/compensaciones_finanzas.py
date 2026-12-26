from __future__ import annotations

import io
import json
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import Sucursal, Usuario
from app.modelos_admin import AuditLog
from app.modelos_contabilidad import AsientoContable, AsientoDetalle
from app.modelos_finanzas import (
    CuentaPorCobrar,
    CuentaPorPagar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    Pago,
    TipoCuentaPorCobrar,
    Venta,
)
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    HistorialProcesoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.administracion import registrar_auditoria
from app.rutas.logistica import generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_admin
from app.servicios.contabilidad import crear_asiento_contable


enrutador = APIRouter(prefix="/api/finanzas", tags=["Compensaciones CxC / CxP"])


def _q2(v: Decimal | float | int) -> Decimal:
    return Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal | float | int) -> float:
    return float(_q2(v))


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def _generar_codigo_compensacion(bd: Session, prefijo: str) -> str:
    hoy_str = obtener_fecha_hoy().strftime("%Y%m%d")
    base_prefijo = f"{prefijo}-{hoy_str}-"
    count = (
        bd.query(AuditLog)
        .filter(
            AuditLog.modulo == "COMPENSACIONES",
            AuditLog.entidad_id.like(f"{base_prefijo}%"),
        )
        .count()
    )
    seq = count + 1
    while (
        bd.query(AuditLog)
        .filter(
            AuditLog.modulo == "COMPENSACIONES",
            AuditLog.entidad_id == f"{base_prefijo}{seq:04d}",
        )
        .first()
        is not None
    ):
        seq += 1
    return f"{base_prefijo}{seq:04d}"


def _resolver_sucursal_recepcion(bd: Session, sucursal_id: int | None, usuario: Usuario, fallback_id: int | None) -> int:
    for candidato in (sucursal_id, fallback_id, usuario.sucursal_id):
        if candidato:
            s = bd.query(Sucursal).filter(Sucursal.id == int(candidato)).first()
            if s is not None:
                return s.id
    primera = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
    if primera is None:
        raise HTTPException(status_code=400, detail="No existe una sucursal/almacén activo para recibir el inventario.")
    return primera.id


# ==============================================================================
# Esquemas Pydantic
# ==============================================================================


class EquipoRecibidoCxcItem(BaseModel):
    marca: str = Field(min_length=1, max_length=80)
    modelo: str = Field(min_length=1, max_length=160)
    serial: str = Field(min_length=2, max_length=100)
    trae_cargador: bool = False
    valor_acordado_usd: Decimal = Field(gt=Decimal("0"))
    observaciones: str = Field(default="", max_length=500)


class CobrarCxcMercanciaEntrada(BaseModel):
    equipos: list[EquipoRecibidoCxcItem] = Field(min_length=1)
    sucursal_id: int | None = None
    generar_saldo_a_favor: bool = False
    motivo: str = Field(default="", max_length=300)


class EquipoEntregadoCxpItem(BaseModel):
    equipo_id: int | None = None
    serial: str | None = None
    valor_acordado_usd: Decimal | None = Field(default=None, gt=Decimal("0"))


class AbonarCxpMercanciaEntrada(BaseModel):
    modo: Literal["AL_COSTO", "PRECIO_ACORDADO"] = "AL_COSTO"
    equipos: list[EquipoEntregadoCxpItem] = Field(min_length=1)
    motivo: str = Field(default="", max_length=300)


class CruzarCxcCxpEntrada(BaseModel):
    cxc_id: int
    cxp_id: int
    monto_usd: Decimal = Field(gt=Decimal("0"))
    motivo: str = Field(min_length=3, max_length=300)


# ==============================================================================
# 1. Cobrar CxC recibiendo Mercancía (100% No Líquido — NO toca 1.1.01)
# ==============================================================================


@enrutador.post("/cxc/{cxc_id}/cobrar-con-mercancia", status_code=status.HTTP_201_CREATED)
def cobrar_cxc_con_mercancia(
    cxc_id: int,
    datos: CobrarCxcMercanciaEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxc = (
        bd.query(CuentaPorCobrar)
        .options(
            joinedload(CuentaPorCobrar.cliente),
            joinedload(CuentaPorCobrar.venta),
            joinedload(CuentaPorCobrar.sucursal),
        )
        .filter(CuentaPorCobrar.id == cxc_id)
        .first()
    )
    if cxc is None:
        raise HTTPException(status_code=404, detail="Cuenta por cobrar no encontrada.")
    if cxc.estado != EstadoCuentaPorCobrar.PENDIENTE.value or Decimal(cxc.saldo_pendiente_usd or 0) <= Decimal("0.00"):
        raise HTTPException(status_code=400, detail="Esta cuenta por cobrar ya no está pendiente.")

    saldo_anterior = _q2(Decimal(cxc.saldo_pendiente_usd or 0))

    # Normalizar y validar seriales únicos (dentro del lote y contra inventario existente)
    seriales_vistos: set[str] = set()
    items_norm: list[dict[str, Any]] = []
    total_acordado = Decimal("0.00")

    for it in datos.equipos:
        serial_norm = it.serial.strip().upper()
        if not serial_norm:
            raise HTTPException(status_code=400, detail="Todos los equipos deben tener un serial válido.")
        if serial_norm in seriales_vistos:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El serial '{serial_norm}' está repetido en el lote.",
            )
        seriales_vistos.add(serial_norm)

        existente = bd.query(Equipo).filter(func.upper(Equipo.serial) == serial_norm).first()
        if existente is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El serial '{serial_norm}' ya existe en inventario (ID #{existente.id}, estado {existente.estado}).",
            )
        val = _q2(it.valor_acordado_usd)
        total_acordado += val
        items_norm.append(
            {
                "marca": it.marca.strip(),
                "modelo": it.modelo.strip(),
                "serial": serial_norm,
                "trae_cargador": bool(it.trae_cargador),
                "valor_acordado_usd": val,
                "observaciones": it.observaciones.strip(),
            }
        )

    total_acordado = _q2(total_acordado)
    if total_acordado > saldo_anterior + Decimal("0.01") and not datos.generar_saldo_a_favor:
        raise HTTPException(
            status_code=400,
            detail=(
                f"El valor total acordado (${_r2(total_acordado):.2f}) excede el saldo pendiente de la CxC "
                f"(${_r2(saldo_anterior):.2f}). Activa 'Generar saldo a favor (CxP)' si deseas registrar el excedente."
            ),
        )

    hoy = obtener_fecha_hoy()
    ahora = _ahora_caracas()
    codigo_comp = _generar_codigo_compensacion(bd, "COMP-CXC")
    cliente_nombre = (
        cxc.cliente.nombre
        if cxc.cliente
        else (cxc.nro_nota_anterior or f"CxC #{cxc.id}")
    )
    sucursal_destino_id = _resolver_sucursal_recepcion(
        bd,
        datos.sucursal_id,
        usuario_actual,
        cxc.venta.sucursal_id if cxc.venta else cxc.sucursal_id,
    )

    # 1. Crear Compra COMPENSACION_CXC y equipos en POR_PREPARAR
    codigo_compra = generar_correlativo(bd, Compra, Compra.numero_compra, "CMP")
    compra = Compra(
        numero_compra=codigo_compra,
        origen="COMPENSACION_CXC",
        proveedor_nombre=cliente_nombre,
        factura_orden=f"CXC-{cxc.id} / {codigo_comp}",
        fecha=hoy,
        fecha_recepcion=ahora,
        recibido_por_id=usuario_actual.id,
        estado=EstadoCompra.RECIBIDA.value,
        monto_mercancia_usd=total_acordado,
        costo_total_aterrizado_usd=total_acordado,
        cantidad_equipos_esperados=len(items_norm),
        creado_por_id=usuario_actual.id,
        nota=datos.motivo.strip() or f"Cobro CxC #{cxc.id} ({cliente_nombre}) con mercancía ({codigo_comp})",
    )
    bd.add(compra)
    bd.flush()

    equipos_creados: list[dict[str, Any]] = []
    for it in items_norm:
        eq = Equipo(
            serial=it["serial"],
            compra_id=compra.id,
            marca=it["marca"],
            modelo=it["modelo"],
            trae_cargador=it["trae_cargador"],
            ubicacion_id=sucursal_destino_id,
            estado=EstadoEquipo.POR_PREPARAR.value,
            costo_compra_usd=it["valor_acordado_usd"],
            primer_costo_usd=it["valor_acordado_usd"],
            costo_final_usd=it["valor_acordado_usd"],
            recibido_por_id=usuario_actual.id,
            fecha_recepcion=hoy,
            nota=it["observaciones"] or f"Ingreso por cobro CxC #{cxc.id} ({codigo_comp})",
        )
        bd.add(eq)
        bd.flush()

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                equipo_id=eq.id,
                sucursal_id=sucursal_destino_id,
                cantidad=1,
                costo_unitario_usd=it["valor_acordado_usd"],
                documento_ref=codigo_comp,
                motivo=f"Cobro CxC #{cxc.id} ({cliente_nombre}) con mercancía",
                usuario_id=usuario_actual.id,
            )
        )
        bd.add(
            HistorialProcesoEquipo(
                equipo_id=eq.id,
                estado_anterior=EstadoEquipo.EN_TRANSITO.value,
                estado_nuevo=EstadoEquipo.POR_PREPARAR.value,
                usuario_id=usuario_actual.id,
                nota=f"Ingreso por compensación CxC #{cxc.id} ({codigo_comp})",
            )
        )
        equipos_creados.append(
            {
                "id": eq.id,
                "serial": eq.serial,
                "marca": eq.marca,
                "modelo": eq.modelo,
                "trae_cargador": eq.trae_cargador,
                "valor_acordado_usd": _r2(it["valor_acordado_usd"]),
                "observaciones": it["observaciones"],
            }
        )

    # 2. Aplicar abono no líquido (MERCANCIA) a la CxC y crear CxP excedente si aplica
    monto_aplicado_cxc = min(total_acordado, saldo_anterior)
    excedente_cxp = max(Decimal("0.00"), _q2(total_acordado - saldo_anterior))
    nuevo_saldo_cxc = max(Decimal("0.00"), _q2(saldo_anterior - monto_aplicado_cxc))

    estado_anterior_cxc = cxc.estado
    cxc.saldo_pendiente_usd = nuevo_saldo_cxc
    liquidada = False
    if nuevo_saldo_cxc <= Decimal("0.01"):
        cxc.saldo_pendiente_usd = Decimal("0.00")
        cxc.estado = EstadoCuentaPorCobrar.PAGADA.value
        liquidada = True
        if cxc.venta_id:
            venta = bd.query(Venta).filter(Venta.id == cxc.venta_id).first()
            if venta and venta.estado == EstadoVenta.CON_SALDO.value:
                venta.estado = EstadoVenta.CUADRADA.value

    traza_cxc = (
        f"[{hoy.isoformat()} · MERCANCIA {codigo_comp}] "
        f"Abono no líquido ${_r2(monto_aplicado_cxc):.2f} ({len(equipos_creados)} equipo(s): "
        f"{', '.join(e['serial'] for e in equipos_creados)})."
    )
    cxc.observaciones = f"{(cxc.observaciones or '').strip()}\n{traza_cxc}".strip()

    cxp_creada_id: int | None = None
    if excedente_cxp > Decimal("0.01") and datos.generar_saldo_a_favor:
        cxp_excedente = CuentaPorPagar(
            proveedor_nombre=cliente_nombre,
            concepto=f"Saldo a favor por cobro CxC #{cxc.id} con mercancía ({codigo_comp})",
            referencia=codigo_comp,
            fecha_vencimiento=hoy,
            monto_original_usd=excedente_cxp,
            monto_pendiente_usd=excedente_cxp,
            estado="PENDIENTE",
            origen_tipo="COMPENSACION_CXC",
            origen_id=cxc.id,
        )
        bd.add(cxp_excedente)
        bd.flush()
        cxp_creada_id = cxp_excedente.id

    # 3. Asiento Contable en Partida Doble (PROHIBIDO tocar 1.1.01)
    cta_cxc = "1.1.02.02" if cxc.tipo == TipoCuentaPorCobrar.CASHEA.value else "1.1.02"
    lineas_asiento: list[dict[str, Any]] = [
        {
            "cuenta_codigo": "1.1.04",
            "debe_usd": total_acordado,
            "haber_usd": Decimal("0.00"),
            "nota": f"Ingreso mercancía cobro CxC #{cxc.id} ({codigo_comp})",
        },
        {
            "cuenta_codigo": cta_cxc,
            "debe_usd": Decimal("0.00"),
            "haber_usd": monto_aplicado_cxc,
            "nota": f"Rebaja CxC #{cxc.id} ({cliente_nombre}) por mercancía",
        },
    ]
    if excedente_cxp > Decimal("0.01"):
        lineas_asiento.append(
            {
                "cuenta_codigo": "2.1.01",
                "debe_usd": Decimal("0.00"),
                "haber_usd": excedente_cxp,
                "nota": f"Saldo a favor CxP #{cxp_creada_id} ({cliente_nombre})",
            }
        )

    asiento = crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=hoy,
        descripcion=f"Cobro CxC #{cxc.id} con Mercancía ({codigo_comp}) — {cliente_nombre}",
        origen_tipo="COMPENSACION_CXC",
        origen_id=codigo_comp,
        lineas=lineas_asiento,
    )

    # 4. Auditoría CRITICA (y respaldo completo para Comprobante PDF)
    payload_pdf = {
        "severidad": "CRITICA",
        "tipo_operacion": "COBRO_CXC_MERCANCIA",
        "codigo": codigo_comp,
        "fecha_hora_caracas": ahora.strftime("%Y-%m-%d %I:%M %p"),
        "responsable": usuario_actual.nombre,
        "contraparte": cliente_nombre,
        "cxc_id": cxc.id,
        "cxc_documento": cxc.venta.numero_venta if cxc.venta else (cxc.nro_nota_anterior or f"CxC #{cxc.id}"),
        "compra_codigo": compra.numero_compra,
        "saldo_anterior_usd": _r2(saldo_anterior),
        "valor_acordado_total_usd": _r2(total_acordado),
        "monto_aplicado_cxc_usd": _r2(monto_aplicado_cxc),
        "excedente_cxp_usd": _r2(excedente_cxp),
        "cxp_generada_id": cxp_creada_id,
        "nuevo_saldo_usd": _r2(cxc.saldo_pendiente_usd),
        "estado_nuevo": "COBRADA" if liquidada else cxc.estado,
        "asiento_id": asiento.id,
        "motivo": datos.motivo.strip(),
        "equipos": equipos_creados,
    }
    registrar_auditoria(
        bd,
        usuario_actual,
        "COMPENSACIONES",
        "COBRO_CXC_MERCANCIA",
        codigo_comp,
        datos_anteriores={
            "cxc_id": cxc.id,
            "estado": estado_anterior_cxc,
            "saldo_pendiente_usd": _r2(saldo_anterior),
        },
        datos_nuevos=payload_pdf,
    )
    bd.commit()

    return {
        "codigo": codigo_comp,
        "cxc_id": cxc.id,
        "compra_id": compra.id,
        "compra_codigo": compra.numero_compra,
        "tipo_abono": "MERCANCIA",
        "valor_acordado_total_usd": _r2(total_acordado),
        "monto_aplicado_cxc_usd": _r2(monto_aplicado_cxc),
        "saldo_anterior_usd": _r2(saldo_anterior),
        "saldo_pendiente_usd": _r2(cxc.saldo_pendiente_usd),
        "estado": cxc.estado,
        "estado_visual": "COBRADA" if liquidada else cxc.estado,
        "liquidada": liquidada,
        "cxp_generada_id": cxp_creada_id,
        "excedente_cxp_usd": _r2(excedente_cxp),
        "asiento_id": asiento.id,
        "equipos_creados": equipos_creados,
        "comprobante_pdf_url": f"/api/finanzas/compensaciones/{codigo_comp}/pdf",
    }


# ==============================================================================
# 2. Abonar CxP entregando Mercancía (100% No Líquido — NO toca 1.1.01)
# ==============================================================================


@enrutador.post("/cxp/{cxp_id}/abonar-con-mercancia", status_code=status.HTTP_201_CREATED)
def abonar_cxp_con_mercancia(
    cxp_id: int,
    datos: AbonarCxpMercanciaEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxp = bd.query(CuentaPorPagar).filter(CuentaPorPagar.id == cxp_id).first()
    if cxp is None:
        raise HTTPException(status_code=404, detail="Cuenta por pagar no encontrada.")
    if cxp.estado == "PAGADA" or Decimal(cxp.monto_pendiente_usd or 0) <= Decimal("0.00"):
        raise HTTPException(status_code=400, detail="Esta cuenta por pagar ya está liquidada.")

    saldo_anterior = _q2(Decimal(cxp.monto_pendiente_usd or 0))
    estados_permitidos = {EstadoEquipo.LISTO.value, EstadoEquipo.POR_PREPARAR.value}

    ids_vistos: set[int] = set()
    equipos_resueltos: list[tuple[Equipo, Decimal, Decimal]] = []
    total_acordado = Decimal("0.00")
    total_costo_real = Decimal("0.00")

    for it in datos.equipos:
        eq: Equipo | None = None
        if it.equipo_id is not None:
            eq = bd.query(Equipo).filter(Equipo.id == it.equipo_id).first()
        elif it.serial:
            eq = bd.query(Equipo).filter(func.upper(Equipo.serial) == it.serial.strip().upper()).first()
        else:
            raise HTTPException(status_code=400, detail="Cada equipo debe indicar 'equipo_id' o 'serial'.")

        if eq is None:
            raise HTTPException(status_code=404, detail=f"Equipo no encontrado ({it.serial or it.equipo_id}).")
        if eq.id in ids_vistos:
            raise HTTPException(status_code=409, detail=f"El equipo '{eq.serial}' está duplicado en la entrega.")
        ids_vistos.add(eq.id)

        if eq.estado not in estados_permitidos:
            raise HTTPException(
                status_code=400,
                detail=f"El equipo '{eq.serial}' tiene estado '{eq.estado}'. Solo se pueden entregar equipos LISTO o POR_PREPARAR.",
            )

        costo_real = _q2(
            Decimal(eq.costo_final_usd or 0)
            if Decimal(eq.costo_final_usd or 0) > 0
            else Decimal(eq.costo_compra_usd or 0)
        )
        if datos.modo == "AL_COSTO":
            valor_acordado = costo_real if costo_real > 0 else _q2(it.valor_acordado_usd or 0)
            if valor_acordado <= 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"El equipo '{eq.serial}' no tiene costo registrado (> $0). Usa modo PRECIO_ACORDADO o indica un valor.",
                )
        else:
            if it.valor_acordado_usd is None or it.valor_acordado_usd <= 0:
                raise HTTPException(
                    status_code=400,
                    detail=f"En modo PRECIO_ACORDADO debes indicar valor_acordado_usd > 0 para '{eq.serial}'.",
                )
            valor_acordado = _q2(it.valor_acordado_usd)

        total_acordado += valor_acordado
        total_costo_real += costo_real
        equipos_resueltos.append((eq, costo_real, valor_acordado))

    total_acordado = _q2(total_acordado)
    total_costo_real = _q2(total_costo_real)
    if total_acordado > saldo_anterior + Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=(
                f"El valor acordado (${_r2(total_acordado):.2f}) excede el saldo pendiente de la CxP "
                f"(${_r2(saldo_anterior):.2f})."
            ),
        )

    hoy = obtener_fecha_hoy()
    ahora = _ahora_caracas()
    codigo_comp = _generar_codigo_compensacion(bd, "COMP-CXP")

    equipos_detalle: list[dict[str, Any]] = []
    for eq, costo_real, valor_acordado in equipos_resueltos:
        estado_prev = eq.estado
        eq.estado = EstadoEquipo.ENTREGADO_COMPENSACION.value
        eq.nota = f"{(eq.nota or '').strip()}\n[{hoy.isoformat()}] Entregado en abono CxP #{cxp.id} ({cxp.proveedor_nombre}) — {codigo_comp}".strip()

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.BAJA.value,
                equipo_id=eq.id,
                sucursal_id=eq.ubicacion_id,
                cantidad=1,
                costo_unitario_usd=costo_real,
                documento_ref=codigo_comp,
                motivo=f"Abono CxP #{cxp.id} ({cxp.proveedor_nombre}) con mercancía ({datos.modo})",
                usuario_id=usuario_actual.id,
            )
        )
        bd.add(
            HistorialProcesoEquipo(
                equipo_id=eq.id,
                estado_anterior=estado_prev,
                estado_nuevo=EstadoEquipo.ENTREGADO_COMPENSACION.value,
                usuario_id=usuario_actual.id,
                nota=f"Entregado en compensación CxP #{cxp.id} ({codigo_comp})",
            )
        )
        equipos_detalle.append(
            {
                "id": eq.id,
                "serial": eq.serial,
                "marca": eq.marca or "",
                "modelo": eq.modelo or "",
                "trae_cargador": bool(eq.trae_cargador),
                "costo_real_usd": _r2(costo_real),
                "valor_acordado_usd": _r2(valor_acordado),
            }
        )

    estado_anterior_cxp = cxp.estado
    nuevo_pendiente = max(Decimal("0.00"), _q2(saldo_anterior - total_acordado))
    cxp.monto_pendiente_usd = nuevo_pendiente
    cxp.estado = "PAGADA" if nuevo_pendiente <= Decimal("0.01") else "PARCIAL"
    if nuevo_pendiente <= Decimal("0.01"):
        cxp.monto_pendiente_usd = Decimal("0.00")

    # Partida Doble (PROHIBIDO tocar 1.1.01)
    # Débito 2.1.01 por valor_acordado, Crédito 1.1.04 por costo_real, diferencia exacta a 8.1.04
    diferencia = _q2(total_acordado - total_costo_real)
    lineas_asiento: list[dict[str, Any]] = [
        {
            "cuenta_codigo": "2.1.01",
            "debe_usd": total_acordado,
            "haber_usd": Decimal("0.00"),
            "nota": f"Rebaja CxP #{cxp.id} ({cxp.proveedor_nombre}) con mercancía",
        }
    ]
    if total_costo_real > Decimal("0.00"):
        lineas_asiento.append(
            {
                "cuenta_codigo": "1.1.04",
                "debe_usd": Decimal("0.00"),
                "haber_usd": total_costo_real,
                "nota": f"Salida inventario por compensación CxP #{cxp.id} ({codigo_comp})",
            }
        )
    if diferencia > Decimal("0.00"):
        lineas_asiento.append(
            {
                "cuenta_codigo": "8.1.04",
                "debe_usd": Decimal("0.00"),
                "haber_usd": diferencia,
                "nota": f"Ganancia por compensación mercancía CxP #{cxp.id} ({codigo_comp})",
            }
        )
    elif diferencia < Decimal("0.00"):
        lineas_asiento.append(
            {
                "cuenta_codigo": "8.1.04",
                "debe_usd": abs(diferencia),
                "haber_usd": Decimal("0.00"),
                "nota": f"Pérdida por compensación mercancía CxP #{cxp.id} ({codigo_comp})",
            }
        )

    asiento = crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=hoy,
        descripcion=f"Abono CxP #{cxp.id} con Mercancía ({codigo_comp}) — {cxp.proveedor_nombre}",
        origen_tipo="COMPENSACION_CXP",
        origen_id=codigo_comp,
        lineas=lineas_asiento,
    )

    payload_pdf = {
        "severidad": "CRITICA",
        "tipo_operacion": "ABONO_CXP_MERCANCIA",
        "codigo": codigo_comp,
        "fecha_hora_caracas": ahora.strftime("%Y-%m-%d %I:%M %p"),
        "responsable": usuario_actual.nombre,
        "contraparte": cxp.proveedor_nombre,
        "cxp_id": cxp.id,
        "cxp_concepto": cxp.concepto,
        "modo": datos.modo,
        "saldo_anterior_usd": _r2(saldo_anterior),
        "valor_acordado_total_usd": _r2(total_acordado),
        "costo_real_total_usd": _r2(total_costo_real),
        "diferencia_compensacion_usd": _r2(diferencia),
        "nuevo_saldo_usd": _r2(cxp.monto_pendiente_usd),
        "estado_nuevo": cxp.estado,
        "asiento_id": asiento.id,
        "motivo": datos.motivo.strip(),
        "equipos": equipos_detalle,
    }
    registrar_auditoria(
        bd,
        usuario_actual,
        "COMPENSACIONES",
        "ABONO_CXP_MERCANCIA",
        codigo_comp,
        datos_anteriores={
            "cxp_id": cxp.id,
            "estado": estado_anterior_cxp,
            "monto_pendiente_usd": _r2(saldo_anterior),
        },
        datos_nuevos=payload_pdf,
    )
    bd.commit()

    return {
        "codigo": codigo_comp,
        "cxp_id": cxp.id,
        "proveedor_nombre": cxp.proveedor_nombre,
        "tipo_abono": "MERCANCIA",
        "modo": datos.modo,
        "valor_acordado_total_usd": _r2(total_acordado),
        "costo_real_total_usd": _r2(total_costo_real),
        "diferencia_compensacion_usd": _r2(diferencia),
        "saldo_anterior_usd": _r2(saldo_anterior),
        "monto_pendiente_usd": _r2(cxp.monto_pendiente_usd),
        "estado": cxp.estado,
        "asiento_id": asiento.id,
        "equipos_entregados": equipos_detalle,
        "comprobante_pdf_url": f"/api/finanzas/compensaciones/{codigo_comp}/pdf",
    }


# ==============================================================================
# 3. Cruzar CxC existente contra CxP existente (100% No Líquido — NO toca 1.1.01)
# ==============================================================================


@enrutador.post("/cruzar-cxc-cxp", status_code=status.HTTP_201_CREATED)
def cruzar_cxc_vs_cxp(
    datos: CruzarCxcCxpEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxc = (
        bd.query(CuentaPorCobrar)
        .options(joinedload(CuentaPorCobrar.cliente), joinedload(CuentaPorCobrar.venta))
        .filter(CuentaPorCobrar.id == datos.cxc_id)
        .first()
    )
    if cxc is None:
        raise HTTPException(status_code=404, detail="Cuenta por cobrar no encontrada.")
    if cxc.estado != EstadoCuentaPorCobrar.PENDIENTE.value or Decimal(cxc.saldo_pendiente_usd or 0) <= Decimal("0.00"):
        raise HTTPException(status_code=400, detail="La CxC seleccionada ya no está pendiente.")

    cxp = bd.query(CuentaPorPagar).filter(CuentaPorPagar.id == datos.cxp_id).first()
    if cxp is None:
        raise HTTPException(status_code=404, detail="Cuenta por pagar no encontrada.")
    if cxp.estado == "PAGADA" or Decimal(cxp.monto_pendiente_usd or 0) <= Decimal("0.00"):
        raise HTTPException(status_code=400, detail="La CxP seleccionada ya está liquidada.")

    saldo_cxc_ant = _q2(Decimal(cxc.saldo_pendiente_usd or 0))
    saldo_cxp_ant = _q2(Decimal(cxp.monto_pendiente_usd or 0))
    max_cruce = min(saldo_cxc_ant, saldo_cxp_ant)
    monto = _q2(datos.monto_usd)

    if monto > max_cruce + Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=(
                f"El monto del cruce (${_r2(monto):.2f}) excede el máximo permitido "
                f"min(CxC ${_r2(saldo_cxc_ant):.2f}, CxP ${_r2(saldo_cxp_ant):.2f}) = ${_r2(max_cruce):.2f}."
            ),
        )
    monto_aplicado = min(monto, max_cruce)

    hoy = obtener_fecha_hoy()
    ahora = _ahora_caracas()
    codigo_comp = _generar_codigo_compensacion(bd, "CRUCE")
    cliente_nombre = cxc.cliente.nombre if cxc.cliente else (cxc.nro_nota_anterior or f"CxC #{cxc.id}")

    estado_cxc_ant = cxc.estado
    estado_cxp_ant = cxp.estado

    nuevo_saldo_cxc = max(Decimal("0.00"), _q2(saldo_cxc_ant - monto_aplicado))
    cxc.saldo_pendiente_usd = nuevo_saldo_cxc
    cxc_liquidada = False
    if nuevo_saldo_cxc <= Decimal("0.01"):
        cxc.saldo_pendiente_usd = Decimal("0.00")
        cxc.estado = EstadoCuentaPorCobrar.PAGADA.value
        cxc_liquidada = True
        if cxc.venta_id:
            venta = bd.query(Venta).filter(Venta.id == cxc.venta_id).first()
            if venta and venta.estado == EstadoVenta.CON_SALDO.value:
                venta.estado = EstadoVenta.CUADRADA.value

    traza_cxc = (
        f"[{hoy.isoformat()} · CRUCE {codigo_comp}] "
        f"Compensación contra CxP #{cxp.id} ({cxp.proveedor_nombre}) por ${_r2(monto_aplicado):.2f}. Motivo: {datos.motivo.strip()}"
    )
    cxc.observaciones = f"{(cxc.observaciones or '').strip()}\n{traza_cxc}".strip()

    nuevo_saldo_cxp = max(Decimal("0.00"), _q2(saldo_cxp_ant - monto_aplicado))
    cxp.monto_pendiente_usd = nuevo_saldo_cxp
    cxp.estado = "PAGADA" if nuevo_saldo_cxp <= Decimal("0.01") else "PARCIAL"
    if nuevo_saldo_cxp <= Decimal("0.01"):
        cxp.monto_pendiente_usd = Decimal("0.00")

    cta_cxc = "1.1.02.02" if cxc.tipo == TipoCuentaPorCobrar.CASHEA.value else "1.1.02"
    asiento = crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=hoy,
        descripcion=f"Cruce CxC #{cxc.id} vs CxP #{cxp.id} ({codigo_comp}) — {datos.motivo.strip()[:120]}",
        origen_tipo="CRUCE_CXC_CXP",
        origen_id=codigo_comp,
        lineas=[
            {
                "cuenta_codigo": "2.1.01",
                "debe_usd": monto_aplicado,
                "haber_usd": Decimal("0.00"),
                "nota": f"Rebaja CxP #{cxp.id} ({cxp.proveedor_nombre}) por cruce {codigo_comp}",
            },
            {
                "cuenta_codigo": cta_cxc,
                "debe_usd": Decimal("0.00"),
                "haber_usd": monto_aplicado,
                "nota": f"Rebaja CxC #{cxc.id} ({cliente_nombre}) por cruce {codigo_comp}",
            },
        ],
    )

    payload_pdf = {
        "severidad": "CRITICA",
        "tipo_operacion": "CRUCE_CXC_CXP",
        "codigo": codigo_comp,
        "fecha_hora_caracas": ahora.strftime("%Y-%m-%d %I:%M %p"),
        "responsable": usuario_actual.nombre,
        "contraparte": f"{cliente_nombre} ↔ {cxp.proveedor_nombre}",
        "cxc_id": cxc.id,
        "cxc_documento": cxc.venta.numero_venta if cxc.venta else (cxc.nro_nota_anterior or f"CxC #{cxc.id}"),
        "cxp_id": cxp.id,
        "cxp_concepto": cxp.concepto,
        "monto_cruzado_usd": _r2(monto_aplicado),
        "cxc_saldo_anterior_usd": _r2(saldo_cxc_ant),
        "cxc_nuevo_saldo_usd": _r2(cxc.saldo_pendiente_usd),
        "cxp_saldo_anterior_usd": _r2(saldo_cxp_ant),
        "cxp_nuevo_saldo_usd": _r2(cxp.monto_pendiente_usd),
        "asiento_id": asiento.id,
        "motivo": datos.motivo.strip(),
        "equipos": [],
    }
    registrar_auditoria(
        bd,
        usuario_actual,
        "COMPENSACIONES",
        "CRUCE_CXC_CXP",
        codigo_comp,
        datos_anteriores={
            "cxc_id": cxc.id,
            "cxc_estado": estado_cxc_ant,
            "cxc_saldo_usd": _r2(saldo_cxc_ant),
            "cxp_id": cxp.id,
            "cxp_estado": estado_cxp_ant,
            "cxp_saldo_usd": _r2(saldo_cxp_ant),
        },
        datos_nuevos=payload_pdf,
    )
    bd.commit()

    return {
        "codigo": codigo_comp,
        "cxc_id": cxc.id,
        "cxp_id": cxp.id,
        "monto_cruzado_usd": _r2(monto_aplicado),
        "cxc_saldo_pendiente_usd": _r2(cxc.saldo_pendiente_usd),
        "cxc_estado": cxc.estado,
        "cxc_liquidada": cxc_liquidada,
        "cxp_monto_pendiente_usd": _r2(cxp.monto_pendiente_usd),
        "cxp_estado": cxp.estado,
        "asiento_id": asiento.id,
        "comprobante_pdf_url": f"/api/finanzas/compensaciones/{codigo_comp}/pdf",
    }


# ==============================================================================
# 4. Comprobante PDF de Compensación / Cruce (ReportLab — MegaLaptop C.A.)
# ==============================================================================


@enrutador.get("/compensaciones/{codigo}/pdf")
def descargar_comprobante_compensacion_pdf(
    codigo: str,
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from app.core.brand import MARCA_MEGALAPTOP as EMPRESA

    aud = (
        bd.query(AuditLog)
        .filter(
            AuditLog.modulo == "COMPENSACIONES",
            AuditLog.entidad_id == codigo,
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    if aud is None or not aud.datos_nuevos_json:
        raise HTTPException(status_code=404, detail=f"Comprobante '{codigo}' no encontrado.")

    payload = json.loads(aud.datos_nuevos_json) if isinstance(aud.datos_nuevos_json, str) else aud.datos_nuevos_json
    tipo_op = payload.get("tipo_operacion", "")
    equipos = payload.get("equipos") or []

    titulos = {
        "COBRO_CXC_MERCANCIA": "COMPROBANTE DE COBRO DE CxC CON MERCANCÍA",
        "ABONO_CXP_MERCANCIA": "COMPROBANTE DE ABONO DE CxP CON MERCANCÍA",
        "CRUCE_CXC_CXP": "COMPROBANTE DE CRUCE CONTABLE CxC vs. CxP",
    }
    titulo_doc = titulos.get(tipo_op, "COMPROBANTE DE COMPENSACIÓN")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.65 * inch,
        title=f"Comprobante {codigo}",
    )
    base = getSampleStyleSheet()
    azul_osc = colors.HexColor("#152652")
    azul_pri = colors.HexColor("#1F3673")

    st_title = ParagraphStyle("T", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=13, textColor=colors.white, leading=16)
    st_sub = ParagraphStyle("S", parent=base["Normal"], fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#CBE8F6"))
    st_body = ParagraphStyle("B", parent=base["Normal"], fontName="Helvetica", fontSize=8.8, leading=12, textColor=colors.HexColor("#1E293B"))
    st_hdr = ParagraphStyle("H", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.2, textColor=colors.white)
    st_cell = ParagraphStyle("C", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=11, textColor=colors.HexColor("#1E293B"))

    nombre_empresa = EMPRESA.get("razon_social") or EMPRESA.get("nombre") or "MEGALAPTOP C.A."
    rif_empresa = EMPRESA.get("rif") or "J-506463940"
    elementos: list[Any] = []
    enc_tbl = Table(
        [
            [
                Paragraph(f"{nombre_empresa} · {rif_empresa}", st_sub),
                Paragraph(f"<b>{codigo}</b>", ParagraphStyle("R", parent=st_sub, alignment=2)),
            ],
            [Paragraph(titulo_doc, st_title), ""],
        ],
        colWidths=[5.1 * inch, 2.2 * inch],
    )
    enc_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), azul_osc),
                ("SPAN", (0, 1), (1, 1)),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    elementos.append(enc_tbl)
    elementos.append(Spacer(1, 0.18 * inch))

    # Bloque de resumen
    filas_info: list[list[Any]] = [
        [
            Paragraph(f"<b>Fecha (Venezuela):</b> {payload.get('fecha_hora_caracas', '—')}", st_body),
            Paragraph(f"<b>Responsable:</b> {payload.get('responsable', '—')}", st_body),
        ],
        [
            Paragraph(f"<b>Contraparte:</b> {payload.get('contraparte', '—')}", st_body),
            Paragraph(f"<b>Asiento Contable:</b> #{payload.get('asiento_id', '—')} (No líquido)", st_body),
        ],
    ]
    if tipo_op == "COBRO_CXC_MERCANCIA":
        filas_info.append(
            [
                Paragraph(f"<b>CxC:</b> #{payload.get('cxc_id')} ({payload.get('cxc_documento', '—')})", st_body),
                Paragraph(f"<b>Compra generada:</b> {payload.get('compra_codigo', '—')}", st_body),
            ]
        )
        filas_info.append(
            [
                Paragraph(
                    f"<b>Saldo Anterior:</b> ${float(payload.get('saldo_anterior_usd', 0)):,.2f} · "
                    f"<b>Aplicado:</b> ${float(payload.get('monto_aplicado_cxc_usd', 0)):,.2f}",
                    st_body,
                ),
                Paragraph(
                    f"<b>Nuevo Saldo CxC:</b> ${float(payload.get('nuevo_saldo_usd', 0)):,.2f} ({payload.get('estado_nuevo', '')})",
                    st_body,
                ),
            ]
        )
        if float(payload.get("excedente_cxp_usd", 0)) > 0:
            filas_info.append(
                [
                    Paragraph(
                        f"<b>Saldo a Favor (CxP #{payload.get('cxp_generada_id')}):</b> "
                        f"${float(payload.get('excedente_cxp_usd', 0)):,.2f}",
                        st_body,
                    ),
                    Paragraph("", st_body),
                ]
            )
    elif tipo_op == "ABONO_CXP_MERCANCIA":
        filas_info.append(
            [
                Paragraph(f"<b>CxP:</b> #{payload.get('cxp_id')} ({payload.get('cxp_concepto', '—')})", st_body),
                Paragraph(f"<b>Modalidad:</b> {payload.get('modo', 'AL_COSTO')}", st_body),
            ]
        )
        filas_info.append(
            [
                Paragraph(
                    f"<b>Saldo Anterior:</b> ${float(payload.get('saldo_anterior_usd', 0)):,.2f} · "
                    f"<b>Valor Acordado:</b> ${float(payload.get('valor_acordado_total_usd', 0)):,.2f}",
                    st_body,
                ),
                Paragraph(
                    f"<b>Nuevo Saldo CxP:</b> ${float(payload.get('nuevo_saldo_usd', 0)):,.2f} ({payload.get('estado_nuevo', '')})",
                    st_body,
                ),
            ]
        )
    elif tipo_op == "CRUCE_CXC_CXP":
        filas_info.append(
            [
                Paragraph(
                    f"<b>CxC #{payload.get('cxc_id')}:</b> ${float(payload.get('cxc_saldo_anterior_usd', 0)):,.2f} → "
                    f"<b>${float(payload.get('cxc_nuevo_saldo_usd', 0)):,.2f}</b>",
                    st_body,
                ),
                Paragraph(
                    f"<b>CxP #{payload.get('cxp_id')}:</b> ${float(payload.get('cxp_saldo_anterior_usd', 0)):,.2f} → "
                    f"<b>${float(payload.get('cxp_nuevo_saldo_usd', 0)):,.2f}</b>",
                    st_body,
                ),
            ]
        )
        filas_info.append(
            [
                Paragraph(f"<b>Monto Cruzado (No líquido):</b> ${float(payload.get('monto_cruzado_usd', 0)):,.2f}", st_body),
                Paragraph("", st_body),
            ]
        )

    if payload.get("motivo"):
        filas_info.append([Paragraph(f"<b>Motivo / Observaciones:</b> {payload.get('motivo')}", st_body), ""])

    info_tbl = Table(filas_info, colWidths=[3.8 * inch, 3.5 * inch])
    info_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    elementos.append(info_tbl)
    elementos.append(Spacer(1, 0.16 * inch))

    if equipos:
        rows: list[list[Any]] = [
            [
                Paragraph("#", st_hdr),
                Paragraph("Serial", st_hdr),
                Paragraph("Marca / Modelo", st_hdr),
                Paragraph("Cargador", st_hdr),
                Paragraph("Valor Acordado", ParagraphStyle("HR", parent=st_hdr, alignment=2)),
            ]
        ]
        total_eq = 0.0
        for idx, eq in enumerate(equipos, start=1):
            val = float(eq.get("valor_acordado_usd", 0) or 0)
            total_eq += val
            rows.append(
                [
                    Paragraph(str(idx), st_cell),
                    Paragraph(str(eq.get("serial", "")), st_cell),
                    Paragraph(f"{eq.get('marca', '')} {eq.get('modelo', '')}".strip(), st_cell),
                    Paragraph("Sí" if eq.get("trae_cargador") else "No", st_cell),
                    Paragraph(f"${val:,.2f}", ParagraphStyle("CR", parent=st_cell, alignment=2)),
                ]
            )
        rows.append(
            [
                "",
                "",
                Paragraph("<b>TOTAL MERCANCÍA</b>", st_cell),
                "",
                Paragraph(f"<b>${total_eq:,.2f}</b>", ParagraphStyle("CRB", parent=st_cell, alignment=2)),
            ]
        )
        eq_tbl = Table(rows, colWidths=[0.4 * inch, 1.55 * inch, 3.15 * inch, 0.85 * inch, 1.35 * inch])
        eq_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), azul_pri),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EEF4FB")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        elementos.append(eq_tbl)
        elementos.append(Spacer(1, 0.35 * inch))

    firmas = Table(
        [
            ["_______________________________", "_______________________________"],
            [
                Paragraph("<b>Entregado / Autorizado por</b>", ParagraphStyle("FC", parent=st_cell, alignment=1)),
                Paragraph("<b>Recibido / Conforme por</b>", ParagraphStyle("FC2", parent=st_cell, alignment=1)),
            ],
        ],
        colWidths=[3.65 * inch, 3.65 * inch],
    )
    firmas.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("TOPPADDING", (0, 0), (-1, -1), 6)]))
    elementos.append(firmas)

    doc.build(elementos)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Comprobante_{codigo}.pdf"'},
    )


def _token_contraparte(nombre: str | None) -> str | None:
    if not nombre:
        return None
    for palabra in nombre.strip().upper().replace(",", " ").replace(".", " ").split():
        if len(palabra) >= 4 and palabra not in ("CLIENTE", "GENERAL", "PROVEEDOR", "TIENDA", "COMPRA"):
            return palabra
    return None


def _serializar_asiento_detalle(asiento: AsientoContable) -> dict[str, Any]:
    lineas = []
    total_debe = Decimal("0")
    total_haber = Decimal("0")
    toca_caja_bancos = False
    for d in asiento.detalles:
        cod = d.cuenta.codigo if d.cuenta else ""
        nom = d.cuenta.nombre if d.cuenta else ""
        debe = Decimal(d.debe_usd or 0)
        haber = Decimal(d.haber_usd or 0)
        total_debe += debe
        total_haber += haber
        if cod.startswith("1.1.01"):
            toca_caja_bancos = True
        lineas.append(
            {
                "cuenta_codigo": cod,
                "cuenta_nombre": nom,
                "debe_usd": _r2(debe),
                "haber_usd": _r2(haber),
                "nota": d.nota or "",
            }
        )
    return {
        "id": asiento.id,
        "fecha": asiento.fecha.isoformat() if asiento.fecha else None,
        "origen_tipo": asiento.origen_tipo,
        "origen_id": asiento.origen_id,
        "descripcion": asiento.descripcion,
        "creado_por": asiento.creado_por,
        "toca_caja_bancos": toca_caja_bancos,
        "total_debe_usd": _r2(total_debe),
        "total_haber_usd": _r2(total_haber),
        "detalles": lineas,
    }


def _serializar_pago_detalle(p: Pago) -> dict[str, Any]:
    return {
        "id": p.id,
        "fecha": p.fecha.isoformat() if p.fecha else None,
        "tipo_movimiento": p.tipo_movimiento,
        "tipo_documento": p.tipo_documento,
        "instrumento": p.instrumento.nombre if p.instrumento else "",
        "moneda": p.moneda,
        "monto_moneda_origen": _r2(p.monto_moneda_origen or 0),
        "usd_nominal": _r2(p.usd_nominal or 0),
        "usd_real": _r2(p.usd_real or 0),
        "referencia": p.referencia or "",
        "estado_verificacion": p.estado_verificacion,
        "nota": p.nota or "",
    }


def _serializar_audit_detalle(a: AuditLog) -> dict[str, Any]:
    resumen = ""
    severidad = "NORMAL"
    try:
        datos = json.loads(a.datos_nuevos_json or "{}")
        if isinstance(datos, dict):
            resumen = str(
                datos.get("motivo")
                or datos.get("resumen")
                or datos.get("concepto")
                or datos.get("descripcion")
                or datos.get("observaciones")
                or ""
            )
            if datos.get("severidad"):
                severidad = str(datos.get("severidad"))
            if not resumen:
                partes = [f"{k}: {v}" for k, v in list(datos.items())[:4] if v not in (None, "", [])]
                resumen = " · ".join(partes)
    except Exception:
        resumen = (a.datos_nuevos_json or "")[:200]
    return {
        "id": a.id,
        "fecha": a.fecha_hora.isoformat() if a.fecha_hora else None,
        "modulo": a.modulo,
        "accion": a.accion,
        "entidad_id": a.entidad_id,
        "usuario": a.usuario_nombre or "",
        "resumen": resumen,
        "severidad": severidad,
    }


@enrutador.get("/cxc/{cxc_id}/detalle")
def obtener_detalle_cxc(
    cxc_id: int,
    _: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxc = (
        bd.query(CuentaPorCobrar)
        .options(
            joinedload(CuentaPorCobrar.venta).joinedload(Venta.sucursal),
            joinedload(CuentaPorCobrar.cliente),
            joinedload(CuentaPorCobrar.sucursal),
        )
        .filter(CuentaPorCobrar.id == cxc_id)
        .first()
    )
    if not cxc:
        raise HTTPException(status_code=404, detail="Cuenta por cobrar no encontrada.")

    cliente_nombre = cxc.cliente.nombre if cxc.cliente else "Cliente general"
    nro_nota = (cxc.venta.numero_venta if cxc.venta else (cxc.nro_nota_anterior or "")).strip()
    token = _token_contraparte(cliente_nombre)
    es_apertura_o_conc = (cxc.nro_nota_anterior or "").upper().startswith(("APERTURA-", "CONC-"))

    # 1. Pagos / Abonos líquidos o registrados en tabla pagos
    cond_pagos = [
        (Pago.origen_tipo.in_(["ABONO_CXC", "CUENTA_POR_COBRAR", "CXC"])) & (Pago.origen_id == cxc.id),
        Pago.nota.ilike(f"%CXC#{cxc.id}%"),
        Pago.nota.ilike(f"%CXC #{cxc.id}%"),
    ]
    if cxc.venta_id:
        cond_pagos.append(
            (Pago.venta_id == cxc.venta_id) & (Pago.tipo_documento == "ABONO")
        )
    if nro_nota and len(nro_nota) >= 4:
        cond_pagos.append(Pago.nota.ilike(f"%{nro_nota}%"))

    pagos = (
        bd.query(Pago)
        .options(joinedload(Pago.instrumento))
        .filter(Pago.anulado.is_(False), or_(*cond_pagos))
        .order_by(Pago.fecha.asc(), Pago.id.asc())
        .all()
    )

    # 2. Asientos contables de abonos, cruces, mercancía y conciliación
    cond_asientos = [
        (AsientoContable.origen_id == str(cxc.id))
        & (
            AsientoContable.origen_tipo.in_(
                [
                    "ABONO_CXC",
                    "COMPENSACION_CXC",
                    "CRUCE_CXC_CXP",
                    "COMPENSACION_CXC_CXP",
                    "CUENTA_POR_COBRAR",
                    "CXC",
                ]
            )
        ),
        AsientoContable.descripcion.ilike(f"%CXC#{cxc.id}%"),
        AsientoContable.descripcion.ilike(f"%CXC #{cxc.id}%"),
    ]
    if nro_nota and len(nro_nota) >= 4:
        cond_asientos.append(AsientoContable.origen_id.ilike(f"%{nro_nota}%"))
        cond_asientos.append(AsientoContable.descripcion.ilike(f"%{nro_nota}%"))
    if es_apertura_o_conc and token:
        cond_asientos.append(
            AsientoContable.origen_tipo.in_(
                [
                    "COMPENSACION_CXC_CXP",
                    "COMPENSACION_CXC",
                    "CRUCE_CXC_CXP",
                    "AJUSTE_CXC",
                    "PAGO_CXP",
                ]
            )
            & or_(
                AsientoContable.descripcion.ilike(f"%{token}%"),
                AsientoContable.origen_id.ilike(f"%{token}%"),
            )
        )

    asientos = (
        bd.query(AsientoContable)
        .options(joinedload(AsientoContable.detalles).joinedload(AsientoDetalle.cuenta))
        .filter(or_(*cond_asientos))
        .order_by(AsientoContable.fecha.asc(), AsientoContable.id.asc())
        .all()
    )

    # 3. Auditoría relacionada
    cond_audit = [
        AuditLog.entidad_id == str(cxc.id),
        AuditLog.datos_nuevos_json.ilike(f'%"cxc_id": {cxc.id}%'),
        AuditLog.datos_nuevos_json.ilike(f"%CXC#{cxc.id}%"),
        AuditLog.datos_nuevos_json.ilike(f"%CXC #{cxc.id}%"),
    ]
    if nro_nota and len(nro_nota) >= 4:
        cond_audit.append(AuditLog.datos_nuevos_json.ilike(f"%{nro_nota}%"))
    if es_apertura_o_conc and token:
        cond_audit.append(
            (AuditLog.modulo.in_(["COMPENSACIONES", "FINANZAS", "CONCILIACION"]))
            & AuditLog.datos_nuevos_json.ilike(f"%{token}%")
        )

    auditoria = (
        bd.query(AuditLog)
        .filter(or_(*cond_audit))
        .order_by(AuditLog.fecha_hora.desc())
        .limit(30)
        .all()
    )

    # 4. Cuentas relacionadas del mismo tercero (ej. CxP nacida de la conciliación)
    cxp_relacionadas: list[dict[str, Any]] = []
    if token:
        for p in (
            bd.query(CuentaPorPagar)
            .filter(CuentaPorPagar.proveedor_nombre.ilike(f"%{token}%"))
            .order_by(CuentaPorPagar.id.desc())
            .limit(10)
            .all()
        ):
            cxp_relacionadas.append(
                {
                    "id": p.id,
                    "tipo": "CXP",
                    "contraparte": p.proveedor_nombre,
                    "referencia": p.referencia or f"CxP #{p.id}",
                    "concepto": p.concepto,
                    "monto_original_usd": _r2(p.monto_original_usd),
                    "monto_pendiente_usd": _r2(p.monto_pendiente_usd),
                    "estado": p.estado,
                }
            )

    monto_orig = Decimal(cxc.monto_original_usd or 0)
    saldo_pend = Decimal(cxc.saldo_pendiente_usd or 0)
    return {
        "tipo_cuenta": "CXC",
        "cuenta": {
            "id": cxc.id,
            "contraparte": cliente_nombre,
            "referencia": nro_nota or f"CxC #{cxc.id}",
            "sucursal": (
                cxc.venta.sucursal.nombre
                if cxc.venta and cxc.venta.sucursal
                else (cxc.sucursal.nombre if cxc.sucursal else "Sin sucursal")
            ),
            "fecha": (
                cxc.venta.fecha.isoformat()
                if cxc.venta
                else (cxc.fecha_venta_original.isoformat() if cxc.fecha_venta_original else None)
            ),
            "fecha_vencimiento": cxc.fecha_vencimiento.isoformat() if cxc.fecha_vencimiento else None,
            "estado": cxc.estado,
            "monto_original_usd": _r2(monto_orig),
            "monto_abonado_usd": _r2(max(Decimal("0"), monto_orig - saldo_pend)),
            "saldo_pendiente_usd": _r2(saldo_pend),
            "observaciones": cxc.observaciones or "",
        },
        "pagos": [_serializar_pago_detalle(p) for p in pagos],
        "asientos": [_serializar_asiento_detalle(a) for a in asientos],
        "auditoria": [_serializar_audit_detalle(a) for a in auditoria],
        "cuentas_relacionadas": cxp_relacionadas,
    }


@enrutador.get("/cxp/{cxp_id}/detalle")
def obtener_detalle_cxp(
    cxp_id: int,
    _: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cxp = bd.query(CuentaPorPagar).filter(CuentaPorPagar.id == cxp_id).first()
    if not cxp:
        raise HTTPException(status_code=404, detail="Cuenta por pagar no encontrada.")

    ref = (cxp.referencia or "").strip()
    token = _token_contraparte(cxp.proveedor_nombre)
    es_apertura_o_conc = ref.upper().startswith(("APERTURA-", "CONC-"))

    # 1. Pagos vinculados
    cond_pagos = [
        (Pago.origen_tipo.in_(["PAGO_CXP", "CXP", "CUENTA_POR_PAGAR"])) & (Pago.origen_id == cxp.id),
        Pago.nota.ilike(f"%CxP#{cxp.id}%"),
        Pago.nota.ilike(f"%CXP #{cxp.id}%"),
    ]
    if ref and len(ref) >= 4:
        cond_pagos.append(Pago.nota.ilike(f"%{ref}%"))
        cond_pagos.append(Pago.referencia.ilike(f"%{ref}%"))

    pagos = (
        bd.query(Pago)
        .options(joinedload(Pago.instrumento))
        .filter(Pago.anulado.is_(False), or_(*cond_pagos))
        .order_by(Pago.fecha.asc(), Pago.id.asc())
        .all()
    )

    # 2. Asientos contables vinculados
    cond_asientos = [
        (AsientoContable.origen_id == str(cxp.id))
        & (
            AsientoContable.origen_tipo.in_(
                [
                    "PAGO_CXP",
                    "COMPENSACION_CXP",
                    "CRUCE_CXC_CXP",
                    "COMPENSACION_CXC_CXP",
                    "CUENTA_POR_PAGAR",
                    "CXP",
                ]
            )
        ),
        AsientoContable.descripcion.ilike(f"%CxP#{cxp.id}%"),
        AsientoContable.descripcion.ilike(f"%CXP #{cxp.id}%"),
    ]
    if ref and len(ref) >= 4:
        cond_asientos.append(AsientoContable.origen_id.ilike(f"%{ref}%"))
        cond_asientos.append(AsientoContable.descripcion.ilike(f"%{ref}%"))
    if es_apertura_o_conc and token:
        cond_asientos.append(
            AsientoContable.origen_tipo.in_(
                [
                    "COMPENSACION_CXC_CXP",
                    "COMPENSACION_CXP",
                    "CRUCE_CXC_CXP",
                    "PAGO_CXP",
                ]
            )
            & or_(
                AsientoContable.descripcion.ilike(f"%{token}%"),
                AsientoContable.origen_id.ilike(f"%{token}%"),
            )
        )

    asientos = (
        bd.query(AsientoContable)
        .options(joinedload(AsientoContable.detalles).joinedload(AsientoDetalle.cuenta))
        .filter(or_(*cond_asientos))
        .order_by(AsientoContable.fecha.asc(), AsientoContable.id.asc())
        .all()
    )

    # 3. Auditoría relacionada
    cond_audit = [
        AuditLog.entidad_id == str(cxp.id),
        AuditLog.datos_nuevos_json.ilike(f'%"cxp_id": {cxp.id}%'),
        AuditLog.datos_nuevos_json.ilike(f"%CxP#{cxp.id}%"),
        AuditLog.datos_nuevos_json.ilike(f"%CXP #{cxp.id}%"),
    ]
    if ref and len(ref) >= 4:
        cond_audit.append(AuditLog.datos_nuevos_json.ilike(f"%{ref}%"))
    if es_apertura_o_conc and token:
        cond_audit.append(
            (AuditLog.modulo.in_(["COMPENSACIONES", "FINANZAS", "CONCILIACION"]))
            & AuditLog.datos_nuevos_json.ilike(f"%{token}%")
        )

    auditoria = (
        bd.query(AuditLog)
        .filter(or_(*cond_audit))
        .order_by(AuditLog.fecha_hora.desc())
        .limit(30)
        .all()
    )

    # 4. CxC relacionadas del mismo tercero
    cxc_relacionadas: list[dict[str, Any]] = []
    if token:
        for c in (
            bd.query(CuentaPorCobrar)
            .options(joinedload(CuentaPorCobrar.cliente), joinedload(CuentaPorCobrar.venta))
            .filter(CuentaPorCobrar.tipo == TipoCuentaPorCobrar.CLIENTE.value)
            .order_by(CuentaPorCobrar.id.desc())
            .all()
        ):
            cli_nom = c.cliente.nombre if c.cliente else ""
            if token in cli_nom.upper() or token in (c.nro_nota_anterior or "").upper():
                cxc_relacionadas.append(
                    {
                        "id": c.id,
                        "tipo": "CXC",
                        "contraparte": cli_nom or "Cliente",
                        "referencia": (c.venta.numero_venta if c.venta else (c.nro_nota_anterior or f"CxC #{c.id}")),
                        "concepto": c.observaciones or "",
                        "monto_original_usd": _r2(c.monto_original_usd),
                        "monto_pendiente_usd": _r2(c.saldo_pendiente_usd),
                        "estado": c.estado,
                    }
                )
            if len(cxc_relacionadas) >= 10:
                break

    monto_orig = Decimal(cxp.monto_original_usd or 0)
    saldo_pend = Decimal(cxp.monto_pendiente_usd or 0)
    return {
        "tipo_cuenta": "CXP",
        "cuenta": {
            "id": cxp.id,
            "contraparte": cxp.proveedor_nombre,
            "referencia": ref or f"CxP #{cxp.id}",
            "sucursal": "Administración",
            "fecha": cxp.creado_en.date().isoformat() if cxp.creado_en else None,
            "fecha_vencimiento": cxp.fecha_vencimiento.isoformat() if cxp.fecha_vencimiento else None,
            "estado": cxp.estado,
            "monto_original_usd": _r2(monto_orig),
            "monto_abonado_usd": _r2(max(Decimal("0"), monto_orig - saldo_pend)),
            "saldo_pendiente_usd": _r2(saldo_pend),
            "observaciones": cxp.concepto or "",
        },
        "pagos": [_serializar_pago_detalle(p) for p in pagos],
        "asientos": [_serializar_asiento_detalle(a) for a in asientos],
        "auditoria": [_serializar_audit_detalle(a) for a in auditoria],
        "cuentas_relacionadas": cxc_relacionadas,
    }
