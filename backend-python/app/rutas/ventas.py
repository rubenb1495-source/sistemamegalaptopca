from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas_finanzas import (
    DevolucionCrearEntrada,
    VentaAnularEntrada,
    VentaCrearEntrada,
    VentaSimularEntrada,
)
from app.esquemas_logistica import ClienteRapidoCrearEntrada, TerceroSalida, normalizar_serial
from app.modelos import (
    CatalogoArticulo,
    CatalogoPrecio,
    EstadoSucursal,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_finanzas import (
    CierreMensual,
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    NotaCredito,
    OrigenVenta,
    Pago,
    TipoCuentaPorCobrar,
    TipoDocumentoPago,
    TipoMovimientoPago,
    TipoPrecioInstrumento,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    OrigenCompra,
    Tercero,
    TipoMovimientoInventario,
    TipoPersona,
    TipoTercero,
)
from app.rutas.logistica import calcular_stock_componente, generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual, puede_ver_costos, requerir_admin, requerir_escritura_operativa
from app.servicios.pdf_nota import generar_pdf_nota_entrega


enrutador = APIRouter(prefix="/api", tags=["Ventas y Devoluciones"])


def redondear_usd(valor: Decimal) -> float:
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _es_item_equipo(detalle: dict[str, Any]) -> bool:
    if detalle.get("equipo") is not None:
        return True
    art = detalle.get("articulo")
    if art is not None:
        tipo = (getattr(art, "tipo", "") or "").upper()
        cat = (getattr(art, "categoria", "") or "").lower()
        if tipo == TipoArticulo.EQUIPO.value or "equipo" in cat or "laptop" in cat:
            return True
    return False


def _es_item_cargador(detalle: dict[str, Any]) -> bool:
    art = detalle.get("articulo")
    if art is not None:
        sku = (getattr(art, "sku", "") or "").strip().upper()
        cat = (getattr(art, "categoria", "") or "").strip().lower()
        desc = (getattr(art, "descripcion", "") or "").strip().lower()
        if sku.startswith("AC-CARG") or "cargador" in cat or "cargador" in desc:
            return True
    desc_det = (detalle.get("descripcion") or "").strip().lower()
    return "cargador" in desc_det


def verificar_mes_abierto(bd: Session, fecha_op: date) -> None:
    cierre = (
        bd.query(CierreMensual)
        .filter(
            CierreMensual.anio == fecha_op.year,
            CierreMensual.mes == fecha_op.month,
            CierreMensual.bloqueado.is_(True),
        )
        .first()
    )
    if cierre is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"El período {fecha_op.month:02d}/{fecha_op.year} está cerrado y bloqueado. No se permiten cambios.",
        )


def generar_correlativo_corto(bd: Session, modelo: type, columna: Any, prefijo: str) -> str:
    cantidad = bd.query(func.count(modelo.id)).scalar() or 0
    secuencia = int(cantidad) + 1
    while True:
        candidato = f"{prefijo}-{secuencia:04d}"
        if not bd.query(modelo.id).filter(columna == candidato).first():
            return candidato
        secuencia += 1


def obtener_precio_y_costo_articulo(
    bd: Session, articulo_id: int, fecha_ref: date
) -> tuple[Decimal, Decimal | None, Decimal]:
    precio = (
        bd.query(CatalogoPrecio)
        .filter(
            CatalogoPrecio.articulo_id == articulo_id,
            CatalogoPrecio.fecha_vigencia <= fecha_ref,
        )
        .order_by(CatalogoPrecio.fecha_vigencia.desc(), CatalogoPrecio.id.desc())
        .first()
    )
    if precio is None:
        return Decimal("0"), None, Decimal("0")
    return (
        precio.precio_promo_usd,
        precio.precio_regular_fijo_usd,
        precio.costo_referencia_usd or Decimal("0"),
    )


def evaluar_venta(
    bd: Session,
    sucursal_id: int,
    fecha_op: date,
    items: list[Any],
    pagos: list[Any],
    recargo_especial: Decimal | None,
    vuelto_usd: Decimal,
    validar_disponibilidad: bool,
) -> dict[str, Any]:
    sucursal = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
    if sucursal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sucursal no encontrada.")
    if sucursal.estado != EstadoSucursal.ACTIVA.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"La sucursal '{sucursal.nombre}' está CERRADA. No se permiten nuevas ventas.",
        )

    tasa_dia = bd.query(TasaDiaria).filter(TasaDiaria.fecha == fecha_op).first()
    ultima_tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()

    tasa_bcv = tasa_dia.tasa_bcv if tasa_dia else Decimal("0")
    tasa_usdt = tasa_dia.tasa_usdt if tasa_dia else Decimal("0")
    recargo_base = (
        tasa_dia.recargo_porcentaje
        if tasa_dia
        else (ultima_tasa.recargo_porcentaje if ultima_tasa else Decimal("0"))
    )
    recargo_pct = recargo_especial if recargo_especial is not None else recargo_base
    factor_regular = Decimal("1") + (recargo_pct / Decimal("100"))

    # Resolver instrumentos de pagos
    instrumentos_ids = [p.instrumento_id for p in pagos]
    instrumentos_map = (
        {
            i.id: i
            for i in bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.id.in_(instrumentos_ids))
            .all()
        }
        if instrumentos_ids
        else {}
    )

    usa_bs_o_cashea = False
    usa_cashea = False
    for p in pagos:
        inst = instrumentos_map.get(p.instrumento_id)
        if inst is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Instrumento financiero ID {p.instrumento_id} no encontrado.",
            )
        if inst.moneda == MonedaInstrumento.BS.value or "cashea" in inst.nombre.lower():
            usa_bs_o_cashea = True
        if "cashea" in inst.nombre.lower():
            usa_cashea = True

    if usa_bs_o_cashea and tasa_dia is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No existe tasa del día registrada. Los cobros en bolívares y Cashea están bloqueados.",
        )

    # Evaluar ítems
    detalles_calc: list[dict[str, Any]] = []
    total_promo = Decimal("0")
    total_regular = Decimal("0")
    tiene_servicio_tecnico = False

    for it in items:
        if it.equipo_id is not None:
            equipo = bd.query(Equipo).filter(Equipo.id == it.equipo_id).first()
            if equipo is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Equipo ID {it.equipo_id} no encontrado.",
                )
            if validar_disponibilidad:
                if equipo.estado != EstadoEquipo.LISTO.value:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"El serial '{equipo.serial}' no está disponible para venta (estado actual: {equipo.estado}).",
                    )
                if equipo.ubicacion_id != sucursal_id:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"El serial '{equipo.serial}' pertenece a otra sucursal y no puede venderse aquí.",
                    )
            promo_unit = it.precio_pactado_usd if it.precio_pactado_usd is not None else equipo.precio_promo_usd
            reg_unit = (promo_unit * factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            costo_base_eq = equipo.costo_compra_usd + equipo.costo_flete_usd + equipo.costo_taller_usd
            costo_final_eq = getattr(equipo, "costo_final_usd", None) or Decimal("0")
            costo_total = costo_final_eq if costo_final_eq > Decimal("0") else costo_base_eq
            detalles_calc.append(
                {
                    "equipo": equipo,
                    "articulo": None,
                    "articulo_id": equipo.articulo_id,
                    "descripcion": equipo.modelo or equipo.serial,
                    "descripcion_servicio": (getattr(it, "descripcion_servicio", "") or "").strip(),
                    "cantidad": 1,
                    "precio_promo_usd": promo_unit,
                    "precio_regular_usd": reg_unit,
                    "precio_pactado_usd": it.precio_pactado_usd,
                    "costo_total_snapshot_usd": costo_total,
                }
            )
            total_promo += promo_unit
            total_regular += reg_unit
        elif it.articulo_id is not None:
            art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == it.articulo_id).first()
            if art is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Artículo ID {it.articulo_id} no encontrado en catálogo.",
                )
            if art.tipo == TipoArticulo.SERVICIO.value:
                tiene_servicio_tecnico = True
            if validar_disponibilidad and art.tipo != TipoArticulo.SERVICIO.value:
                stock = calcular_stock_componente(bd, art.id, sucursal_id)
                if stock < it.cantidad:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Stock insuficiente de '{art.sku}' en esta sucursal (disponible: {stock}).",
                    )
            promo_cat, reg_fijo, costo_ref = obtener_precio_y_costo_articulo(bd, art.id, fecha_op)
            promo_unit = it.precio_pactado_usd if it.precio_pactado_usd is not None else promo_cat
            reg_unit = (
                reg_fijo
                if (reg_fijo is not None and it.precio_pactado_usd is None)
                else (promo_unit * factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            )
            detalles_calc.append(
                {
                    "equipo": None,
                    "articulo": art,
                    "articulo_id": art.id,
                    "descripcion": f"{art.sku} - {art.descripcion}",
                    "descripcion_servicio": (getattr(it, "descripcion_servicio", "") or "").strip(),
                    "cantidad": it.cantidad,
                    "precio_promo_usd": promo_unit,
                    "precio_regular_usd": reg_unit,
                    "precio_pactado_usd": it.precio_pactado_usd,
                    "costo_total_snapshot_usd": costo_ref * Decimal(it.cantidad),
                    "costo_unitario_kardex_usd": costo_ref,
                }
            )
            total_promo += promo_unit * Decimal(it.cantidad)
            total_regular += reg_unit * Decimal(it.cantidad)
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cada ítem debe indicar equipo_id o articulo_id.",
            )

    # Imputación de costo de obsequios ($0) al equipo principal sin duplicar costos en utilidad total
    lineas_equipo = [d for d in detalles_calc if d["equipo"] is not None]
    lineas_obsequio = [
        d
        for d in detalles_calc
        if d["equipo"] is None
        and d["articulo"] is not None
        and d["articulo"].tipo != TipoArticulo.SERVICIO.value
        and d["precio_promo_usd"] == Decimal("0")
    ]
    if lineas_equipo and lineas_obsequio:
        costo_total_obsequios = sum(
            (d["costo_total_snapshot_usd"] for d in lineas_obsequio), Decimal("0")
        )
        if costo_total_obsequios > 0:
            cantidad_equipos = len(lineas_equipo)
            cuota_base = (costo_total_obsequios / Decimal(cantidad_equipos)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            acumulado = Decimal("0")
            for idx_eq, det_eq in enumerate(lineas_equipo):
                if idx_eq == cantidad_equipos - 1:
                    ajuste = costo_total_obsequios - acumulado
                else:
                    ajuste = cuota_base
                    acumulado += cuota_base
                det_eq["costo_total_snapshot_usd"] = (
                    det_eq["costo_total_snapshot_usd"] + ajuste
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        for det_obs in lineas_obsequio:
            det_obs["costo_total_snapshot_usd"] = Decimal("0")

    # Evaluar pagos mixtos
    pagos_calc: list[dict[str, Any]] = []
    cubierto_promo = Decimal("0")
    cubierto_regular = Decimal("0")
    iniciales_regular_usd = Decimal("0")
    total_cashea_usd = Decimal("0")

    for p in pagos:
        inst = instrumentos_map[p.instrumento_id]
        monto = p.monto_moneda_origen
        es_cashea_fila = "cashea" in inst.nombre.lower()

        if es_cashea_fila:
            # Cashea se registra en USD Regular (monto financiado) y se liquida en Bs a tasa BCV
            usd_nominal = monto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            usd_real = (
                ((usd_nominal * tasa_bcv) / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if (tasa_bcv > 0 and tasa_usdt > 0)
                else usd_nominal
            )
            cubre_promo = (usd_nominal / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif inst.moneda == MonedaInstrumento.BS.value:
            usd_nominal = (monto / tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            usd_real = (
                (monto / tasa_usdt).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if tasa_usdt > 0
                else usd_nominal
            )
            cubre_promo = (usd_nominal / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            usd_nominal = monto.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            usd_real = usd_nominal
            if usa_cashea or inst.tipo_precio == TipoPrecioInstrumento.REGULAR.value:
                cubre_promo = (usd_nominal / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            else:
                cubre_promo = usd_nominal

        if es_cashea_fila:
            total_cashea_usd += usd_nominal
        else:
            iniciales_regular_usd += usd_nominal

        cubierto_promo += cubre_promo
        cubierto_regular += usd_nominal
        pagos_calc.append(
            {
                "entrada": p,
                "instrumento": inst,
                "usd_nominal": usd_nominal,
                "usd_real": usd_real,
                "cubre_promo_usd": cubre_promo,
            }
        )

    if usa_cashea:
        # Regla estricta Cashea: toda la venta se calcula exclusivamente a Precio Regular,
        # sin importar el método de la inicial (divisas/USDT descuentan 1:1 y Bs a tasa BCV sobre Total Regular).
        cubierto_regular_neto = cubierto_regular - vuelto_usd
        diferencia_regular = total_regular - cubierto_regular_neto
        falta_regular = max(Decimal("0"), diferencia_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        sobra_regular = max(Decimal("0"), -diferencia_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        falta_promo = falta_regular
        sobra_promo = sobra_regular
        cubierto_neto = (
            (cubierto_regular_neto / factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if factor_regular > 0
            else cubierto_regular_neto
        )
        falta_bs = (
            (falta_regular * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_bcv > 0
            else None
        )
        cashea_sugerido_usd = max(
            Decimal("0"), total_regular - (iniciales_regular_usd - vuelto_usd)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cashea_sugerido_bs = (
            (cashea_sugerido_usd * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_bcv > 0
            else None
        )
        estado = (
            EstadoVenta.CUADRADA.value
            if falta_regular <= Decimal("0.50")
            else EstadoVenta.CON_SALDO.value
        )
    else:
        cubierto_neto = cubierto_promo - vuelto_usd
        cubierto_regular_neto = cubierto_regular - vuelto_usd
        diferencia = total_promo - cubierto_neto
        falta_promo = max(Decimal("0"), diferencia).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        sobra_promo = max(Decimal("0"), -diferencia).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        falta_regular = (falta_promo * factor_regular).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        falta_bs = (
            (falta_regular * tasa_bcv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if tasa_bcv > 0
            else None
        )
        cashea_sugerido_usd = Decimal("0")
        cashea_sugerido_bs = None
        estado = (
            EstadoVenta.CUADRADA.value
            if falta_promo <= Decimal("0.50")
            else EstadoVenta.CON_SALDO.value
        )

    return {
        "sucursal": sucursal,
        "tasa_bcv": tasa_bcv,
        "tasa_usdt": tasa_usdt,
        "recargo_pct": recargo_pct,
        "usa_cashea": usa_cashea,
        "total_promo_usd": total_promo,
        "total_regular_usd": total_regular,
        "cubierto_promo_usd": cubierto_neto,
        "cubierto_regular_usd": cubierto_regular_neto,
        "falta_usd_promo": falta_promo,
        "sobra_usd_promo": sobra_promo,
        "falta_usd_regular": falta_regular,
        "falta_bs": falta_bs,
        "total_cashea_usd": total_cashea_usd,
        "cashea_financiado_sugerido_usd": cashea_sugerido_usd,
        "cashea_financiado_sugerido_bs": cashea_sugerido_bs,
        "tiene_servicio_tecnico": tiene_servicio_tecnico,
        "estado": estado,
        "detalles": detalles_calc,
        "pagos": pagos_calc,
    }


def serializar_venta(venta: Venta, incluir_costos: bool) -> dict[str, Any]:
    datos: dict[str, Any] = {
        "id": venta.id,
        "numero_venta": venta.numero_venta,
        "sucursal_id": venta.sucursal_id,
        "sucursal": venta.sucursal.nombre if venta.sucursal else None,
        "fecha": venta.fecha.isoformat(),
        "cliente_id": venta.cliente_id,
        "cliente": venta.cliente.nombre if venta.cliente else "Cliente general",
        "cliente_rif": (
            f"{venta.cliente.tipo_documento}-{venta.cliente.documento}"
            if venta.cliente and venta.cliente.tipo_documento and venta.cliente.documento
            else (venta.cliente.rif_cedula if venta.cliente and venta.cliente.rif_cedula else "")
        ),
        "cliente_telefono": venta.cliente.telefono if venta.cliente and venta.cliente.telefono else "",
        "cliente_direccion": venta.cliente.direccion if venta.cliente and venta.cliente.direccion else "",
        "cliente_tipo_persona": (
            venta.cliente.tipo_persona
            if venta.cliente and getattr(venta.cliente, "tipo_persona", None)
            else "NATURAL"
        ),
        "asesor_id": venta.asesor_id,
        "asesor": venta.asesor.nombre if venta.asesor else "Tienda",
        "tecnico_id": venta.tecnico_id,
        "tecnico": venta.tecnico.nombre if venta.tecnico else None,
        "canal_visita": venta.canal_visita,
        "origen_venta": getattr(venta, "origen_venta", OrigenVenta.PASILLO.value) or OrigenVenta.PASILLO.value,
        "tipo_entrega": venta.tipo_entrega,
        "datos_entrega": (
            json.loads(venta.datos_entrega_json)
            if getattr(venta, "datos_entrega_json", "")
            else None
        ),
        "tasa_bcv_snapshot": float(venta.tasa_bcv_snapshot),
        "tasa_usdt_snapshot": float(venta.tasa_usdt_snapshot),
        "recargo_porcentaje_snapshot": float(venta.recargo_porcentaje_snapshot),
        "total_promo_usd": redondear_usd(venta.total_promo_usd),
        "total_regular_usd": redondear_usd(venta.total_regular_usd),
        "es_cashea": bool(getattr(venta, "es_cashea", False)),
        "numero_orden_cashea": getattr(venta, "numero_orden_cashea", "") or "",
        "cashea_inicial_usd": redondear_usd(getattr(venta, "cashea_inicial_usd", Decimal("0")) or Decimal("0")),
        "cashea_financiado_usd": redondear_usd(getattr(venta, "cashea_financiado_usd", Decimal("0")) or Decimal("0")),
        "cashea_inicial_porcentaje": float(getattr(venta, "cashea_inicial_porcentaje", Decimal("0")) or Decimal("0")),
        "cashea_base_cobrada": getattr(venta, "cashea_base_cobrada", "") or "",
        "descuento_usd": redondear_usd(getattr(venta, "descuento_usd", Decimal("0")) or Decimal("0")),
        "descuento_porcentaje": float(getattr(venta, "descuento_porcentaje", Decimal("0")) or Decimal("0")),
        "descuento_autorizado_por": getattr(venta, "descuento_autorizado_por", "") or "",
        "vuelto_caja_chica_usd": redondear_usd(venta.vuelto_caja_chica_usd),
        "creado_en": venta.creado_en.isoformat() if venta.creado_en else None,
        "estado": venta.estado,
        "motivo_anulacion": venta.motivo_anulacion,
        "sin_cargador": bool(getattr(venta, "sin_cargador", False)),
        "motivo_sin_cargador": getattr(venta, "motivo_sin_cargador", "") or "",
        "nota": venta.nota,
        "detalles": [
            {
                "id": d.id,
                "equipo_id": d.equipo_id,
                "serial": d.equipo.serial if d.equipo else None,
                "articulo_id": d.articulo_id,
                "descripcion": d.descripcion,
                "descripcion_servicio": d.descripcion_servicio or "",
                "es_servicio_tecnico": bool(d.articulo and d.articulo.tipo == TipoArticulo.SERVICIO.value),
                "cantidad": d.cantidad,
                "precio_promo_usd": redondear_usd(d.precio_promo_usd),
                "precio_regular_usd": redondear_usd(d.precio_regular_usd),
                **(
                    {"costo_total_snapshot_usd": redondear_usd(d.costo_total_snapshot_usd)}
                    if incluir_costos
                    else {}
                ),
            }
            for d in venta.detalles
        ],
        "pagos": [
            {
                "id": p.id,
                "instrumento": p.instrumento.nombre if p.instrumento else None,
                "monto_moneda_origen": redondear_usd(p.monto_moneda_origen),
                "moneda": p.moneda,
                "usd_nominal": redondear_usd(p.usd_nominal),
                "usd_real": redondear_usd(p.usd_real),
                "cubre_promo_usd": redondear_usd(p.cubre_promo_usd),
                "referencia": p.referencia,
                "estado_verificacion": p.estado_verificacion,
                "anulado": p.anulado,
            }
            for p in venta.pagos
        ],
    }
    if incluir_costos:
        from app.servicios.nomina_calculo import obtener_porcentaje_comision_empleado

        total_costo = sum((d.costo_total_snapshot_usd for d in venta.detalles), Decimal("0"))
        total_real = sum((p.usd_real for p in venta.pagos if not p.anulado), Decimal("0"))
        cargos_c = Decimal(getattr(venta, "cashea_total_cargos_usd", 0) or 0)
        pct_com = (
            obtener_porcentaje_comision_empleado(
                venta.asesor, getattr(venta, "origen_venta", "PASILLO") or "PASILLO"
            )
            if venta.asesor is not None
            else Decimal("0.00")
        )
        com_asesor = (
            (Decimal(venta.total_promo_usd or 0) * pct_com / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if pct_com > Decimal("0")
            else Decimal("0.00")
        )
        datos["costo_total_usd"] = redondear_usd(total_costo)
        datos["comision_asesora_usd"] = redondear_usd(com_asesor)
        datos["utilidad_real_usd"] = redondear_usd(total_real - total_costo - cargos_c - com_asesor)
        if getattr(venta, "es_cashea", False):
            datos["es_cashea"] = True
            datos["desglose_cashea"] = {
                "total_precio_regular_usd": redondear_usd(venta.total_regular_usd),
                "inicial_cobrada_usd": redondear_usd(venta.cashea_inicial_usd),
                "monto_financiado_usd": redondear_usd(venta.cashea_financiado_usd),
                "cashea_comision_venta_usd": redondear_usd(venta.cashea_comision_venta_usd),
                "cashea_comision_financiado_usd": redondear_usd(venta.cashea_comision_financiado_usd),
                "cashea_iva_usd": redondear_usd(venta.cashea_iva_usd),
                "cashea_islr_usd": redondear_usd(venta.cashea_islr_usd),
                "cashea_total_cargos_usd": redondear_usd(venta.cashea_total_cargos_usd),
                "cashea_neto_por_cobrar_usd": redondear_usd(venta.cashea_neto_por_cobrar_usd),
                "tasa_bcv_aplicada": float(venta.tasa_bcv_aplicada or 0),
                "tasa_usdt_aplicada": float(venta.tasa_usdt_aplicada or 0),
            }
    return datos


@enrutador.get("/clientes", response_model=list[TerceroSalida])
def listar_clientes(
    busqueda: str | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[TerceroSalida]:
    """Lista clientes activos (accesible para todos los roles del POS)."""
    consulta = bd.query(Tercero).filter(
        Tercero.activo.is_(True),
        Tercero.tipo == TipoTercero.CLIENTE.value,
    )
    if busqueda and busqueda.strip():
        patron = f"%{busqueda.strip()}%"
        consulta = consulta.filter(
            Tercero.nombre.ilike(patron)
            | Tercero.documento.ilike(patron)
            | Tercero.rif_cedula.ilike(patron)
            | Tercero.telefono.ilike(patron)
        )
    filas = consulta.order_by(Tercero.nombre.asc()).all()
    return [TerceroSalida.model_validate(f) for f in filas]


def _registrar_cliente_rapido(
    datos: ClienteRapidoCrearEntrada,
    bd: Session,
) -> TerceroSalida:
    tipo_persona = datos.tipo_persona.value
    tipo_doc = datos.tipo_documento.value
    doc_limpio = datos.documento

    if tipo_persona == TipoPersona.NATURAL.value and tipo_doc not in ("V", "E", "P"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Para Persona Natural el tipo de documento debe ser V, E o P.",
        )
    if tipo_persona == TipoPersona.JURIDICO.value and tipo_doc not in ("J", "G"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Para Persona Jurídica el tipo de documento debe ser J o G.",
        )

    rif_completo = f"{tipo_doc}-{doc_limpio}"
    existente = (
        bd.query(Tercero)
        .filter(
            Tercero.tipo == TipoTercero.CLIENTE.value,
            (
                ((Tercero.tipo_documento == tipo_doc) & (Tercero.documento == doc_limpio))
                | (Tercero.rif_cedula == rif_completo)
            ),
        )
        .first()
    )
    if existente is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ya existe un cliente registrado con el documento {rif_completo}: '{existente.nombre}'.",
        )

    nuevo = Tercero(
        nombre=datos.nombre.strip(),
        tipo=TipoTercero.CLIENTE.value,
        tipo_persona=tipo_persona,
        tipo_documento=tipo_doc,
        documento=doc_limpio,
        rif_cedula=rif_completo,
        telefono=datos.telefono.strip(),
        direccion=datos.direccion.strip(),
        activo=True,
    )
    bd.add(nuevo)
    bd.commit()
    bd.refresh(nuevo)
    return TerceroSalida.model_validate(nuevo)


@enrutador.post("/clientes", response_model=TerceroSalida, status_code=status.HTTP_201_CREATED)
@enrutador.post("/terceros", response_model=TerceroSalida, status_code=status.HTTP_201_CREATED)
def crear_cliente_rapido(
    datos: ClienteRapidoCrearEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> TerceroSalida:
    """Crea un cliente Natural o Jurídico desde el POS (accesible para ASESORA, LIDER, TECNICO, LOGISTICA, ADMIN y DIRECCION)."""
    return _registrar_cliente_rapido(datos, bd)


@enrutador.post("/ventas/simular")
def simular_venta(
    datos: VentaSimularEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    calc = evaluar_venta(
        bd=bd,
        sucursal_id=datos.sucursal_id,
        fecha_op=hoy,
        items=datos.items,
        pagos=datos.pagos,
        recargo_especial=datos.recargo_especial,
        vuelto_usd=datos.vuelto_usd,
        validar_disponibilidad=False,
    )
    desglose_cashea = None
    if calc["usa_cashea"]:
        from app.servicios.cashea import calcular_desglose_cashea, serializar_desglose_cashea

        inicial_sim = max(
            Decimal("0"),
            Decimal(calc["total_regular_usd"] or 0) - Decimal(calc["total_cashea_usd"] or 0),
        )
        desglose_cashea = serializar_desglose_cashea(
            calcular_desglose_cashea(
                total_precio_regular_usd=calc["total_regular_usd"],
                inicial_cobrada_usd=inicial_sim,
                tasa_bcv=calc["tasa_bcv"],
                tasa_usdt=calc["tasa_usdt"],
            )
        )

    return {
        "total_promo_usd": redondear_usd(calc["total_promo_usd"]),
        "total_regular_usd": redondear_usd(calc["total_regular_usd"]),
        "cubierto_promo_usd": redondear_usd(calc["cubierto_promo_usd"]),
        "cubierto_regular_usd": redondear_usd(calc["cubierto_regular_usd"]),
        "falta_usd_promo": redondear_usd(calc["falta_usd_promo"]),
        "sobra_usd_promo": redondear_usd(calc["sobra_usd_promo"]),
        "falta_usd_regular": redondear_usd(calc["falta_usd_regular"]),
        "falta_bs": redondear_usd(calc["falta_bs"]) if calc["falta_bs"] is not None else None,
        "cashea_financiado_sugerido_usd": redondear_usd(calc["cashea_financiado_sugerido_usd"]),
        "cashea_financiado_sugerido_bs": (
            redondear_usd(calc["cashea_financiado_sugerido_bs"])
            if calc["cashea_financiado_sugerido_bs"] is not None
            else None
        ),
        "usa_cashea": calc["usa_cashea"],
        "desglose_cashea": desglose_cashea,
        "tasa_bcv": float(calc["tasa_bcv"]),
        "tasa_usdt": float(calc["tasa_usdt"]),
        "recargo_porcentaje": float(calc["recargo_pct"]),
        "estado": calc["estado"],
    }


@enrutador.get("/ventas")
def listar_ventas(
    sucursal_id: int | None = Query(default=None),
    estado: EstadoVenta | None = Query(default=None),
    limite: int = Query(default=1000, ge=1, le=5000),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    consulta = bd.query(Venta).options(
        joinedload(Venta.sucursal),
        joinedload(Venta.cliente),
        joinedload(Venta.asesor),
        joinedload(Venta.tecnico),
        joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
        joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
        joinedload(Venta.pagos).joinedload(Pago.instrumento),
    )
    if sucursal_id is not None:
        consulta = consulta.filter(Venta.sucursal_id == sucursal_id)
    if estado is not None:
        consulta = consulta.filter(Venta.estado == estado.value)

    ventas = consulta.order_by(Venta.id.desc()).limit(limite).all()
    return [serializar_venta(v, incluir_costos) for v in ventas]


def _ejecutar_creacion_venta(
    datos: VentaCrearEntrada,
    usuario_actual: Usuario,
    bd: Session,
    *,
    origen_prestamo_codigo: str | None = None,
    hacer_commit: bool = True,
) -> dict[str, Any]:
    fecha_op = datos.fecha or obtener_fecha_hoy()
    verificar_mes_abierto(bd, fecha_op)

    calc = evaluar_venta(
        bd=bd,
        sucursal_id=datos.sucursal_id,
        fecha_op=fecha_op,
        items=datos.items,
        pagos=datos.pagos,
        recargo_especial=datos.recargo_especial,
        vuelto_usd=datos.vuelto_usd,
        validar_disponibilidad=(origen_prestamo_codigo is None),
    )

    tiene_equipo = any(_es_item_equipo(d) for d in calc["detalles"])
    tiene_cargador = any(_es_item_cargador(d) for d in calc["detalles"])
    if tiene_equipo and not tiene_cargador and not datos.sin_cargador:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "¡Atención! Estás vendiendo un equipo sin cargador en el carrito. "
                "Agrega el cargador correspondiente o confirma el desbloqueo (sin_cargador=true) antes de finalizar."
            ),
        )

    if calc["tiene_servicio_tecnico"]:
        if datos.tecnico_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes seleccionar un Técnico responsable cuando la venta incluye Servicio Técnico / Mano de Obra.",
            )
        tecnico_obj = (
            bd.query(Usuario)
            .filter(Usuario.id == datos.tecnico_id, Usuario.activo.is_(True))
            .first()
        )
        if tecnico_obj is None or tecnico_obj.rol != RolUsuario.TECNICO.value:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El técnico seleccionado no existe o no tiene rol TECNICO activo.",
            )

    if calc["estado"] == EstadoVenta.CON_SALDO.value and not datos.queda_con_saldo:
        if calc["usa_cashea"]:
            mensaje_faltante = (
                f"Faltan ${redondear_usd(calc['falta_usd_regular']):.2f} USD Regular para cuadrar la venta con Cashea. "
                "Completa el pago o marca 'queda_con_saldo: true'."
            )
        else:
            mensaje_faltante = (
                f"Faltan ${redondear_usd(calc['falta_usd_promo']):.2f} USD Promo para cuadrar la venta. "
                "Completa el pago o marca 'queda_con_saldo: true'."
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=mensaje_faltante,
        )

    cashea_calc: dict[str, Any] | None = None
    orden_cashea_final = (datos.numero_orden_cashea or "").strip()
    if calc["usa_cashea"] and calc["total_cashea_usd"] > 0:
        if not orden_cashea_final:
            for p_calc in calc["pagos"]:
                inst_p = p_calc["instrumento"]
                if "cashea" in (inst_p.nombre or "").lower():
                    ref_p = (p_calc["entrada"].referencia or "").strip()
                    if ref_p:
                        orden_cashea_final = ref_p
                        break
        if not orden_cashea_final:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Para registrar una venta con Cashea es obligatorio indicar el N° de Orden Cashea (numero_orden_cashea).",
            )
        from app.servicios.cashea import calcular_desglose_cashea

        inicial_cobrada = max(
            Decimal("0"),
            Decimal(calc["total_regular_usd"] or 0) - Decimal(calc["total_cashea_usd"] or 0),
        )
        cashea_calc = calcular_desglose_cashea(
            total_precio_regular_usd=calc["total_regular_usd"],
            inicial_cobrada_usd=inicial_cobrada,
            tasa_bcv=calc["tasa_bcv"],
            tasa_usdt=calc["tasa_usdt"],
        )

    # Validar autorizador obligatorio si existe descuento aplicado
    descuento_usd_final = Decimal(datos.descuento_usd or 0).quantize(Decimal("0.01"))
    descuento_pct_final = Decimal(datos.descuento_porcentaje or 0).quantize(Decimal("0.01"))
    autorizador_desc = (datos.descuento_autorizado_por or "").strip()
    if (descuento_usd_final > Decimal("0") or descuento_pct_final > Decimal("0")) and not autorizador_desc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Debes indicar quién autorizó el descuento (descuento_autorizado_por es obligatorio cuando hay descuento).",
        )
    if descuento_usd_final > Decimal("0") and descuento_pct_final == Decimal("0") and calc["total_promo_usd"] > Decimal("0"):
        base_antes_desc = Decimal(calc["total_promo_usd"]) + descuento_usd_final
        if base_antes_desc > Decimal("0"):
            descuento_pct_final = (descuento_usd_final / base_antes_desc * Decimal("100")).quantize(Decimal("0.01"))

    cashea_inicial_pct_final = Decimal(datos.cashea_inicial_porcentaje or 0).quantize(Decimal("0.01"))
    cashea_base_final = (datos.cashea_base_cobrada or "").strip().upper()
    if cashea_calc is not None:
        if cashea_inicial_pct_final <= Decimal("0") and Decimal(calc["total_regular_usd"] or 0) > Decimal("0"):
            cashea_inicial_pct_final = (
                Decimal(cashea_calc["inicial_cobrada_usd"]) / Decimal(calc["total_regular_usd"]) * Decimal("100")
            ).quantize(Decimal("0.01"))
        if cashea_base_final not in ("PROMO", "REGULAR"):
            cashea_base_final = "REGULAR"

    numero_venta = generar_correlativo_corto(bd, Venta, Venta.numero_venta, "N")
    venta = Venta(
        numero_venta=numero_venta,
        sucursal_id=datos.sucursal_id,
        fecha=fecha_op,
        cliente_id=datos.cliente_id,
        asesor_id=datos.asesor_id,
        tecnico_id=datos.tecnico_id,
        canal_visita=datos.canal_visita.strip(),
        origen_venta=datos.origen_venta.value,
        tipo_entrega=datos.entrega.strip(),
        datos_entrega_json=(
            json.dumps(datos.datos_entrega, ensure_ascii=False)
            if datos.datos_entrega
            else ""
        ),
        origen_equipo=datos.origen_equipo.strip(),
        tasa_bcv_snapshot=calc["tasa_bcv"],
        tasa_usdt_snapshot=calc["tasa_usdt"],
        recargo_porcentaje_snapshot=calc["recargo_pct"],
        recargo_especial_porcentaje=datos.recargo_especial,
        total_promo_usd=calc["total_promo_usd"],
        total_regular_usd=calc["total_regular_usd"],
        es_cashea=bool(cashea_calc is not None),
        numero_orden_cashea=orden_cashea_final if cashea_calc is not None else "",
        cashea_inicial_porcentaje=cashea_inicial_pct_final if cashea_calc is not None else Decimal("0"),
        cashea_base_cobrada=cashea_base_final if cashea_calc is not None else "",
        cashea_inicial_usd=cashea_calc["inicial_cobrada_usd"] if cashea_calc else Decimal("0"),
        cashea_financiado_usd=cashea_calc["monto_financiado_usd"] if cashea_calc else Decimal("0"),
        cashea_comision_venta_usd=cashea_calc["cashea_comision_venta_usd"] if cashea_calc else Decimal("0"),
        cashea_comision_financiado_usd=cashea_calc["cashea_comision_financiado_usd"] if cashea_calc else Decimal("0"),
        cashea_iva_usd=cashea_calc["cashea_iva_usd"] if cashea_calc else Decimal("0"),
        cashea_islr_usd=cashea_calc["cashea_islr_usd"] if cashea_calc else Decimal("0"),
        cashea_total_cargos_usd=cashea_calc["cashea_total_cargos_usd"] if cashea_calc else Decimal("0"),
        cashea_neto_por_cobrar_usd=cashea_calc["cashea_neto_por_cobrar_usd"] if cashea_calc else Decimal("0"),
        tasa_bcv_aplicada=calc["tasa_bcv"],
        tasa_usdt_aplicada=calc["tasa_usdt"],
        descuento_usd=descuento_usd_final,
        descuento_porcentaje=descuento_pct_final,
        descuento_autorizado_por=autorizador_desc if (descuento_usd_final > Decimal("0") or descuento_pct_final > Decimal("0")) else "",
        vuelto_caja_chica_usd=datos.vuelto_usd,
        es_factura=datos.es_factura,
        numero_control=datos.numero_control.strip(),
        estado=calc["estado"],
        sin_cargador=bool(datos.sin_cargador) if (tiene_equipo and not tiene_cargador) else False,
        motivo_sin_cargador=(
            datos.motivo_sin_cargador.strip()
            if (bool(datos.sin_cargador) and tiene_equipo and not tiene_cargador)
            else ""
        ),
        nota=datos.nota.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(venta)
    bd.flush()

    for det in calc["detalles"]:
        bd.add(
            VentaDetalle(
                venta_id=venta.id,
                equipo_id=det["equipo"].id if det["equipo"] else None,
                articulo_id=det["articulo_id"],
                descripcion=det["descripcion"],
                descripcion_servicio=det["descripcion_servicio"],
                cantidad=det["cantidad"],
                precio_promo_usd=det["precio_promo_usd"],
                precio_regular_usd=det["precio_regular_usd"],
                precio_pactado_usd=det["precio_pactado_usd"],
                costo_total_snapshot_usd=det["costo_total_snapshot_usd"],
            )
        )
        if det["equipo"] is not None:
            eq = det["equipo"]
            estado_prev_eq = eq.estado
            eq.estado = EstadoEquipo.VENDIDO.value
            if origen_prestamo_codigo:
                from app.modelos_logistica import HistorialProcesoEquipo

                bd.add(
                    HistorialProcesoEquipo(
                        equipo_id=eq.id,
                        estado_anterior=estado_prev_eq,
                        estado_nuevo=EstadoEquipo.VENDIDO.value,
                        usuario_id=usuario_actual.id,
                        nota=f"Conversión de préstamo {origen_prestamo_codigo} a Nota de Venta {numero_venta}",
                    )
                )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.VENTA.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=datos.sucursal_id,
                    cantidad=-1,
                    costo_unitario_usd=det["costo_total_snapshot_usd"],
                    documento_ref=numero_venta,
                    motivo=(
                        f"Venta {numero_venta} (conversión desde préstamo {origen_prestamo_codigo})"
                        if origen_prestamo_codigo
                        else f"Venta {numero_venta}"
                    ),
                    usuario_id=usuario_actual.id,
                )
            )
        elif det["articulo"] is not None and det["articulo"].tipo != TipoArticulo.SERVICIO.value:
            # Si proviene de un préstamo activo, el stock físico ya fue descontado al crear el préstamo:
            # registramos reclasificación con cantidad=0 para trazabilidad sin doble descuento.
            cant_mov_comp = 0 if origen_prestamo_codigo else -det["cantidad"]
            motivo_mov_comp = (
                f"Reclasificación venta {numero_venta} desde préstamo {origen_prestamo_codigo} "
                f"({det['cantidad']} ud(s) ya descontadas en préstamo)"
                if origen_prestamo_codigo
                else (
                    f"Venta {numero_venta}"
                    + (" (Obsequio)" if det["precio_promo_usd"] == Decimal("0") else "")
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.VENTA.value,
                    articulo_id=det["articulo"].id,
                    equipo_id=None,
                    sucursal_id=datos.sucursal_id,
                    cantidad=cant_mov_comp,
                    costo_unitario_usd=det.get("costo_unitario_kardex_usd", det["costo_total_snapshot_usd"]),
                    documento_ref=numero_venta,
                    motivo=motivo_mov_comp,
                    usuario_id=usuario_actual.id,
                )
            )

    parte_pago_items_asiento: list[tuple[Decimal, str]] = []
    for p_calc in calc["pagos"]:
        inst: InstrumentoFinanciero = p_calc["instrumento"]
        ent = p_calc["entrada"]
        es_parte_pago = "parte de pago" in inst.nombre.lower()

        if es_parte_pago:
            if (
                not (ent.parte_pago_serial or "").strip()
                or not (ent.parte_pago_marca or "").strip()
                or not (ent.parte_pago_modelo or "").strip()
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Para 'Equipo como parte de pago' debes indicar parte_pago_marca, parte_pago_modelo y parte_pago_serial.",
                )
            serial_pp = normalizar_serial(ent.parte_pago_serial)
            if bd.query(Equipo.id).filter(Equipo.serial == serial_pp).first():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"El serial de parte de pago '{serial_pp}' ya existe en el inventario.",
                )
            if len(serial_pp) >= 8:
                eq_prefijo = (
                    bd.query(Equipo)
                    .filter(
                        Equipo.serial.like(f"{serial_pp}%")
                        | (Equipo.serial == serial_pp[:11])
                    )
                    .first()
                )
                if eq_prefijo is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Posible serial duplicado/truncado: '{serial_pp}' coincide con el serial "
                            f"existente '{eq_prefijo.serial}' ({eq_prefijo.estado}). Verifica el serial completo."
                        ),
                    )
            valor_pp_usd = Decimal(p_calc["usd_nominal"] or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            marca_pp = (ent.parte_pago_marca or "").strip()
            modelo_pp = (ent.parte_pago_modelo or "").strip()
            cpu_pp = (getattr(ent, "parte_pago_procesador", None) or "").strip()
            ram_pp = (getattr(ent, "parte_pago_ram", None) or "").strip()
            alm_pp = (getattr(ent, "parte_pago_almacenamiento", None) or "").strip()
            cfg_directa = (getattr(ent, "parte_pago_configuracion", None) or "").strip()
            partes_cfg = [x for x in (cpu_pp, ram_pp, alm_pp) if x]
            config_pp = cfg_directa or " / ".join(partes_cfg)

            ram_gb_pp: int | None = None
            if ram_pp:
                import re as _re_pp
                m_ram = _re_pp.search(r"(\d+)", ram_pp)
                if m_ram:
                    ram_gb_pp = int(m_ram.group(1))
            ssd_gb_pp: int | None = None
            if alm_pp and "hdd" not in alm_pp.lower() and "sin" not in alm_pp.lower():
                import re as _re_pp
                m_alm = _re_pp.search(r"(\d+)", alm_pp)
                if m_alm:
                    num_alm = int(m_alm.group(1))
                    ssd_gb_pp = 1024 if ("tb" in alm_pp.lower() and num_alm == 1) else (num_alm * 1024 if "tb" in alm_pp.lower() else num_alm)

            trae_cargador_pp = bool(getattr(ent, "parte_pago_trae_cargador", False))
            obs_pp = (getattr(ent, "parte_pago_observaciones", None) or "").strip()
            nota_eq_pp = (
                f"Parte de pago ({numero_venta}) · "
                f"{'Con cargador' if trae_cargador_pp else 'Sin cargador'}"
                + (f" · Cap: {config_pp}" if config_pp else "")
                + (f" · Obs: {obs_pp}" if obs_pp else "")
            )

            num_cmp = generar_correlativo(bd, Compra, Compra.numero_compra, "CMP")
            compra_pp = Compra(
                numero_compra=num_cmp,
                origen=OrigenCompra.PARTE_DE_PAGO.value,
                fecha=fecha_op,
                factura_orden=numero_venta,
                monto_mercancia_usd=valor_pp_usd,
                estado=EstadoCompra.RECIBIDA.value,
                nota=f"Equipo recibido como parte de pago en {numero_venta}",
                creado_por_id=usuario_actual.id,
            )
            bd.add(compra_pp)
            bd.flush()

            eq_pp = Equipo(
                serial=serial_pp,
                compra_id=compra_pp.id,
                marca=marca_pp,
                modelo=modelo_pp,
                configuracion=config_pp,
                ram_gb=ram_gb_pp,
                ssd_gb=ssd_gb_pp,
                trae_cargador=trae_cargador_pp,
                ubicacion_id=datos.sucursal_id,
                estado=EstadoEquipo.POR_PREPARAR.value,
                costo_compra_usd=valor_pp_usd,
                primer_costo_usd=valor_pp_usd,
                costo_final_usd=valor_pp_usd,
                nota=nota_eq_pp,
                recibido_por_id=usuario_actual.id,
                fecha_recepcion=fecha_op,
            )
            bd.add(eq_pp)
            bd.flush()
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.COMPRA.value,
                    equipo_id=eq_pp.id,
                    sucursal_id=datos.sucursal_id,
                    cantidad=1,
                    costo_unitario_usd=valor_pp_usd,
                    documento_ref=numero_venta,
                    motivo=f"Ingreso por parte de pago ({numero_venta})",
                    usuario_id=usuario_actual.id,
                )
            )
            parte_pago_items_asiento.append((valor_pp_usd, serial_pp))

        estado_verif = (
            EstadoVerificacionPago.PENDIENTE.value
            if inst.requiere_verificacion
            else EstadoVerificacionPago.CONFIRMADO.value
        )
        tipo_doc = (
            TipoDocumentoPago.PARTE_DE_PAGO.value
            if es_parte_pago
            else (TipoDocumentoPago.CASHEA.value if "cashea" in inst.nombre.lower() else TipoDocumentoPago.VENTA.value)
        )
        bd.add(
            Pago(
                venta_id=venta.id,
                instrumento_id=inst.id,
                fecha=fecha_op,
                tipo_movimiento=TipoMovimientoPago.INGRESO.value,
                tipo_documento=tipo_doc,
                monto_moneda_origen=ent.monto_moneda_origen,
                moneda=inst.moneda,
                tasa_bcv_dia=calc["tasa_bcv"],
                tasa_usdt_dia=calc["tasa_usdt"],
                usd_nominal=p_calc["usd_nominal"],
                usd_real=p_calc["usd_real"],
                cubre_promo_usd=p_calc["cubre_promo_usd"],
                referencia=ent.referencia.strip(),
                estado_verificacion=estado_verif,
            )
        )

    if calc["total_cashea_usd"] > 0:
        from app.modelos_finanzas import VentaCasheaFinanzas

        # Momento 1 Contable: CxC Cashea se registra por el 100% del monto financiado
        # (las comisiones/descuentos de Cashea se contabilizan en Momento 2 al liquidar/conciliar).
        monto_financiado_100 = Decimal(calc["total_cashea_usd"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        cxc_cashea = CuentaPorCobrar(
            venta_id=venta.id,
            tipo=TipoCuentaPorCobrar.CASHEA.value,
            cliente_id=datos.cliente_id,
            monto_original_usd=monto_financiado_100,
            saldo_pendiente_usd=monto_financiado_100,
            estado=EstadoCuentaPorCobrar.PENDIENTE.value,
        )
        bd.add(cxc_cashea)
        bd.flush()

        if cashea_calc is not None:
            bd.add(
                VentaCasheaFinanzas(
                    venta_id=venta.id,
                    cxc_id=cxc_cashea.id,
                    sucursal_id=datos.sucursal_id,
                    cliente_id=datos.cliente_id,
                    fecha_venta=fecha_op,
                    numero_nota=numero_venta,
                    numero_orden_cashea=orden_cashea_final,
                    tasa_bcv_aplicada=cashea_calc["tasa_bcv_aplicada"],
                    tasa_usdt_aplicada=cashea_calc["tasa_usdt_aplicada"],
                    total_precio_regular_usd=cashea_calc["total_precio_regular_usd"],
                    total_precio_regular_usdt=cashea_calc["total_precio_regular_usdt"],
                    total_precio_regular_bs=cashea_calc["total_precio_regular_bs"],
                    inicial_cobrada_usd=cashea_calc["inicial_cobrada_usd"],
                    monto_financiado_usd=cashea_calc["monto_financiado_usd"],
                    cashea_comision_venta_usd=cashea_calc["cashea_comision_venta_usd"],
                    cashea_comision_financiado_usd=cashea_calc["cashea_comision_financiado_usd"],
                    cashea_iva_usd=cashea_calc["cashea_iva_usd"],
                    cashea_islr_usd=cashea_calc["cashea_islr_usd"],
                    cashea_total_cargos_usd=cashea_calc["cashea_total_cargos_usd"],
                    cashea_neto_por_cobrar_usd=cashea_calc["cashea_neto_por_cobrar_usd"],
                    cashea_neto_usdt=cashea_calc["cashea_neto_usdt"],
                    cashea_neto_bs=cashea_calc["cashea_neto_bs"],
                    monto_cobrado_usd=Decimal("0"),
                    estado="PENDIENTE",
                )
            )

    if calc["estado"] == EstadoVenta.CON_SALDO.value and calc["falta_usd_promo"] > 0:
        bd.add(
            CuentaPorCobrar(
                venta_id=venta.id,
                tipo=TipoCuentaPorCobrar.CLIENTE.value,
                cliente_id=datos.cliente_id,
                monto_original_usd=calc["falta_usd_promo"],
                saldo_pendiente_usd=calc["falta_usd_promo"],
                estado=EstadoCuentaPorCobrar.PENDIENTE.value,
            )
        )

    if datos.cotizacion_id is not None:
        from app.modelos_operaciones import Cotizacion, EstadoCotizacion

        cot_origen = bd.query(Cotizacion).filter(Cotizacion.id == datos.cotizacion_id).first()
        if cot_origen is not None:
            cot_origen.estado = EstadoCotizacion.CONVERTIDA.value
            cot_origen.venta_id = venta.id

    # Asiento contable automático de la venta (Ingresos, COGS e impacto de comisiones)
    from app.servicios.contabilidad import crear_asiento_contable

    total_vta_usd = Decimal(calc["total_promo_usd"] or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    saldo_cxc_usd = (
        Decimal(calc["falta_usd_promo"] or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if calc["estado"] == EstadoVenta.CON_SALDO.value
        else Decimal("0.00")
    )
    total_cashea_fin_usd = Decimal(calc["total_cashea_usd"] or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    parte_pago_usd = sum(
        (monto_pp for monto_pp, _sn in parte_pago_items_asiento),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    lineas_vta: list[dict[str, Any]] = []
    if total_cashea_fin_usd > 0:
        # Momento 1 Cashea (incluyendo posible pago mixto con Equipo como parte de pago):
        # Debe 1.1.01 (solo inicial líquida recibida en tienda, descontando parte de pago)
        # Debe 1.1.04 (valor del equipo recibido como parte de pago)
        # Debe 1.1.02.02 (100% del monto financiado por Cashea)
        # Haber 4.1.01 (Ingresos por Ventas)
        inicial_bruta_usd = (
            Decimal(cashea_calc["inicial_cobrada_usd"] or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if cashea_calc is not None
            else max(Decimal("0.00"), total_vta_usd - total_cashea_fin_usd - saldo_cxc_usd)
        )
        caja_liq_usd = max(Decimal("0.00"), inicial_bruta_usd - parte_pago_usd).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        ingreso_cashea_total = (caja_liq_usd + parte_pago_usd + total_cashea_fin_usd + saldo_cxc_usd).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if caja_liq_usd > 0:
            lineas_vta.append({"cuenta_codigo": "1.1.01", "debe_usd": caja_liq_usd, "haber_usd": Decimal("0"), "nota": f"Inicial líquida Cashea {numero_venta}"})
        for monto_pp, sn_pp in parte_pago_items_asiento:
            if monto_pp > 0:
                lineas_vta.append({
                    "cuenta_codigo": "1.1.04",
                    "debe_usd": monto_pp,
                    "haber_usd": Decimal("0"),
                    "nota": f"Ingreso equipo parte de pago - Venta {numero_venta} - Serial {sn_pp}",
                })
        lineas_vta.append({"cuenta_codigo": "1.1.02.02", "debe_usd": total_cashea_fin_usd, "haber_usd": Decimal("0"), "nota": f"CxC Cashea 100% financiado {numero_venta}"})
        if saldo_cxc_usd > 0:
            lineas_vta.append({"cuenta_codigo": "1.1.02", "debe_usd": saldo_cxc_usd, "haber_usd": Decimal("0"), "nota": f"CxC Cliente {numero_venta}"})
        if ingreso_cashea_total > 0:
            lineas_vta.append({"cuenta_codigo": "4.1.01", "debe_usd": Decimal("0"), "haber_usd": ingreso_cashea_total, "nota": f"Ingreso venta Cashea {numero_venta}"})
    else:
        cobrado_bruto_usd = max(Decimal("0.00"), total_vta_usd - saldo_cxc_usd)
        caja_liq_usd = max(Decimal("0.00"), cobrado_bruto_usd - parte_pago_usd).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if caja_liq_usd > 0:
            lineas_vta.append({"cuenta_codigo": "1.1.01", "debe_usd": caja_liq_usd, "haber_usd": Decimal("0"), "nota": f"Cobro {numero_venta}"})
        for monto_pp, sn_pp in parte_pago_items_asiento:
            if monto_pp > 0:
                lineas_vta.append({
                    "cuenta_codigo": "1.1.04",
                    "debe_usd": monto_pp,
                    "haber_usd": Decimal("0"),
                    "nota": f"Ingreso equipo parte de pago - Venta {numero_venta} - Serial {sn_pp}",
                })
        if saldo_cxc_usd > 0:
            lineas_vta.append({"cuenta_codigo": "1.1.02", "debe_usd": saldo_cxc_usd, "haber_usd": Decimal("0"), "nota": f"CxC {numero_venta}"})
        ingreso_total_std = (caja_liq_usd + parte_pago_usd + saldo_cxc_usd).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if ingreso_total_std > 0:
            lineas_vta.append({"cuenta_codigo": "4.1.01", "debe_usd": Decimal("0"), "haber_usd": ingreso_total_std, "nota": f"Ingreso {numero_venta}"})

    costo_eq_vta = sum((Decimal(d["costo_total_snapshot_usd"] or 0) for d in calc["detalles"] if d["equipo"] is not None), Decimal("0"))
    costo_comp_vta = sum((Decimal(d["costo_total_snapshot_usd"] or 0) for d in calc["detalles"] if d["equipo"] is None), Decimal("0"))
    if costo_eq_vta > 0:
        lineas_vta.append({"cuenta_codigo": "5.1.01", "debe_usd": costo_eq_vta, "haber_usd": Decimal("0"), "nota": f"COGS Equipos {numero_venta}"})
        lineas_vta.append({"cuenta_codigo": "1.1.03", "debe_usd": Decimal("0"), "haber_usd": costo_eq_vta, "nota": f"Salida Inv. Equipos {numero_venta}"})
    if costo_comp_vta > 0:
        lineas_vta.append({"cuenta_codigo": "5.1.02", "debe_usd": costo_comp_vta, "haber_usd": Decimal("0"), "nota": f"COGS Productos {numero_venta}"})
        lineas_vta.append({"cuenta_codigo": "1.1.05", "debe_usd": Decimal("0"), "haber_usd": costo_comp_vta, "nota": f"Salida Inv. Prod. {numero_venta}"})

    # Comisión por pagar leyendo dinámicamente la doble escala de la ficha del empleado
    if datos.asesor_id is not None and total_vta_usd > 0:
        asesor_v = bd.query(Usuario).filter(Usuario.id == datos.asesor_id).first()
        if asesor_v is not None:
            from app.servicios.nomina_calculo import obtener_porcentaje_comision_empleado

            pct_100 = obtener_porcentaje_comision_empleado(asesor_v, datos.origen_venta.value)
            com_usd = (total_vta_usd * (pct_100 / Decimal("100"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if com_usd > 0:
                lineas_vta.append({"cuenta_codigo": "6.1.01", "debe_usd": com_usd, "haber_usd": Decimal("0"), "nota": f"Comisión {asesor_v.nombre}"})
                lineas_vta.append({"cuenta_codigo": "2.1.02", "debe_usd": Decimal("0"), "haber_usd": com_usd, "nota": f"Comisión por pagar {numero_venta}"})

    # Momento 1 Cashea: NO registrar gastos de comisiones Cashea al emitir la venta.
    # Las comisiones reales / impuestos / factoring de Cashea se contabilizan en Momento 2
    # cuando Cashea deposita y se liquida/concilia la orden en /api/finanzas/cashea.

    # Vuelto en Bs por Pago Móvil (calculado a tasa USDT, plazo próximo día hábil en la mañana)
    vuelto_pm_creado = None
    if datos.vuelto_pago_movil is not None and Decimal(datos.vuelto_pago_movil.monto_usd) > 0:
        from datetime import timedelta
        from app.modelos_finanzas import VueltoPagoMovil
        from app.servicios.tasas_externas import calcular_fecha_valor_bcv

        vpm_usd = Decimal(datos.vuelto_pago_movil.monto_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        tipo_tasa_vpm = (datos.vuelto_pago_movil.tipo_tasa or "USDT").upper()
        tasa_usdt_ref = Decimal(calc["tasa_usdt"] or calc["tasa_bcv"] or Decimal("1"))
        tasa_bcv_ref = Decimal(calc["tasa_bcv"] or calc["tasa_usdt"] or Decimal("1"))
        if tipo_tasa_vpm == "BCV":
            tasa_aplicada_vpm = tasa_bcv_ref
            vpm_bs = (vpm_usd * tasa_aplicada_vpm).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif tipo_tasa_vpm == "BS_EXACTO" and datos.vuelto_pago_movil.monto_bs is not None:
            vpm_bs = Decimal(datos.vuelto_pago_movil.monto_bs).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            tasa_aplicada_vpm = (vpm_bs / vpm_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if vpm_usd > 0 else tasa_usdt_ref
        else:
            tasa_aplicada_vpm = tasa_usdt_ref
            vpm_bs = (vpm_usd * tasa_aplicada_vpm).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        fecha_limite = calcular_fecha_valor_bcv(fecha_op + timedelta(days=1))
        vuelto_pm_creado = VueltoPagoMovil(
            venta_id=venta.id,
            sucursal_id=datos.sucursal_id,
            cliente_id=datos.cliente_id,
            fecha_venta=fecha_op,
            fecha_limite_pago=fecha_limite,
            monto_usd=vpm_usd,
            tasa_usdt_aplicada=tasa_aplicada_vpm,
            monto_bs=vpm_bs,
            telefono_destino=datos.vuelto_pago_movil.telefono_destino.strip(),
            cedula_destino=datos.vuelto_pago_movil.cedula_destino.strip(),
            banco_destino=datos.vuelto_pago_movil.banco_destino.strip(),
            nota=datos.vuelto_pago_movil.nota.strip() or f"Vuelto Pago Móvil nota {numero_venta} ({tipo_tasa_vpm})",
            estado="PENDIENTE",
        )
        bd.add(vuelto_pm_creado)
        lineas_vta.append(
            {
                "cuenta_codigo": "1.1.01",
                "debe_usd": vpm_usd,
                "haber_usd": Decimal("0"),
                "nota": f"Excedente recibido por vuelto Pago Móvil {numero_venta}",
            }
        )
        lineas_vta.append(
            {
                "cuenta_codigo": "2.1.01",
                "debe_usd": Decimal("0"),
                "haber_usd": vpm_usd,
                "nota": f"Vuelto por pagar Pago Móvil (Bs {vpm_bs:,.2f} a {tipo_tasa_vpm} {tasa_aplicada_vpm}) {numero_venta}",
            }
        )

    if len(lineas_vta) >= 2:
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"Venta {numero_venta}",
            origen_tipo="VENTA",
            origen_id=venta.id,
            lineas=lineas_vta,
        )

    if hacer_commit:
        bd.commit()
    else:
        bd.flush()

    venta_completa = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.tecnico),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(Venta.id == venta.id)
        .first()
    )
    return serializar_venta(venta_completa, puede_ver_costos(usuario_actual.rol))


@enrutador.post("/ventas", status_code=status.HTTP_201_CREATED)
def crear_venta(
    datos: VentaCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_escritura_operativa),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return _ejecutar_creacion_venta(datos, usuario_actual, bd)


@enrutador.get("/ventas/{venta_id}/nota-pdf")
def descargar_nota_entrega_pdf(
    venta_id: int,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    venta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.cliente),
            joinedload(Venta.asesor),
            joinedload(Venta.tecnico),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.detalles).joinedload(VentaDetalle.articulo),
            joinedload(Venta.pagos).joinedload(Pago.instrumento),
        )
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")

    pdf_bytes = generar_pdf_nota_entrega(venta)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Nota_{venta.numero_venta}.pdf"'},
    )


from pydantic import BaseModel, Field


class VentaCambiarClienteEntrada(BaseModel):
    cliente_id: int
    motivo: str = Field(default="Corrección de cliente", max_length=300)


@enrutador.patch("/ventas/{venta_id}/cliente")
def cambiar_cliente_venta(
    venta_id: int,
    datos: VentaCambiarClienteEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Corrige el cliente titular de una venta y sus CxC/asientos asociados sin alterar montos ni comisiones."""
    venta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.cliente),
            joinedload(Venta.cuentas_por_cobrar),
        )
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")

    nuevo_cliente = bd.query(Tercero).filter(Tercero.id == datos.cliente_id).first()
    if nuevo_cliente is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente destino no encontrado.")

    cliente_anterior_id = venta.cliente_id
    cliente_anterior_nombre = venta.cliente.nombre if venta.cliente else ""

    venta.cliente_id = nuevo_cliente.id
    cxc_actualizadas = 0
    for cxc in venta.cuentas_por_cobrar:
        cxc.cliente_id = nuevo_cliente.id
        if cliente_anterior_nombre and cliente_anterior_nombre in (cxc.observaciones or ""):
            cxc.observaciones = cxc.observaciones.replace(cliente_anterior_nombre, nuevo_cliente.nombre)
        cxc_actualizadas += 1

    from app.modelos_contabilidad import AsientoContable
    from app.rutas.administracion import registrar_auditoria

    asientos_actualizados = 0
    if cliente_anterior_nombre:
        asientos = (
            bd.query(AsientoContable)
            .filter(AsientoContable.origen_id == venta.numero_venta)
            .all()
        )
        for a in asientos:
            if cliente_anterior_nombre in (a.descripcion or ""):
                a.descripcion = a.descripcion.replace(cliente_anterior_nombre, nuevo_cliente.nombre)
                asientos_actualizados += 1

    registrar_auditoria(
        bd,
        usuario_actual,
        "VENTAS",
        "CAMBIAR_CLIENTE_VENTA",
        venta.numero_venta,
        {"cliente_id": cliente_anterior_id, "cliente": cliente_anterior_nombre},
        {"cliente_id": nuevo_cliente.id, "cliente": nuevo_cliente.nombre, "motivo": datos.motivo},
    )
    bd.commit()
    return {
        "venta_id": venta.id,
        "numero_venta": venta.numero_venta,
        "cliente_anterior": cliente_anterior_nombre,
        "cliente_nuevo_id": nuevo_cliente.id,
        "cliente_nuevo": nuevo_cliente.nombre,
        "cxc_actualizadas": cxc_actualizadas,
        "asientos_actualizados": asientos_actualizados,
    }


class VentaDetalleCantidadEntrada(BaseModel):
    nueva_cantidad: int = Field(..., ge=1, le=500)
    motivo: str = Field(default="Corrección de cantidad en obsequio", max_length=300)


@enrutador.patch("/ventas/{venta_id}/detalles/{detalle_id}/cantidad")
def ajustar_cantidad_detalle_obsequio(
    venta_id: int,
    detalle_id: int,
    datos: VentaDetalleCantidadEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Ajusta la cantidad de un artículo obsequio ($0.00) en una nota existente y descuenta/repone el stock."""
    venta = bd.query(Venta).filter(Venta.id == venta_id).first()
    if venta is None:
        raise HTTPException(status_code=404, detail="Venta no encontrada.")
    if venta.estado == EstadoVenta.ANULADA.value:
        raise HTTPException(status_code=400, detail="No se puede modificar una venta anulada.")

    det = (
        bd.query(VentaDetalle)
        .filter(VentaDetalle.id == detalle_id, VentaDetalle.venta_id == venta.id)
        .first()
    )
    if det is None:
        raise HTTPException(status_code=404, detail="Detalle de venta no encontrado.")
    if det.equipo_id is not None or det.articulo_id is None:
        raise HTTPException(
            status_code=400,
            detail="Solo se permite ajustar cantidad en artículos/accesorios (no equipos serializados).",
        )
    if Decimal(det.precio_promo_usd or 0) != Decimal("0") or Decimal(det.precio_regular_usd or 0) != Decimal("0"):
        raise HTTPException(
            status_code=400,
            detail="Solo se permite ajustar cantidad directamente en líneas de OBSEQUIO ($0.00) sin alterar montos cobrados.",
        )

    cantidad_anterior = int(det.cantidad or 0)
    delta = int(datos.nueva_cantidad) - cantidad_anterior
    if delta == 0:
        return {
            "ok": True,
            "venta_id": venta.id,
            "numero_venta": venta.numero_venta,
            "detalle_id": det.id,
            "cantidad_anterior": cantidad_anterior,
            "cantidad_nueva": cantidad_anterior,
            "delta_stock": 0,
        }

    stock_actual = int(
        bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(
            MovimientoInventario.articulo_id == det.articulo_id,
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.sucursal_id == venta.sucursal_id,
        )
        .scalar()
        or 0
    )
    if delta > 0 and stock_actual < delta:
        raise HTTPException(
            status_code=400,
            detail=f"Stock insuficiente en sucursal para '{det.descripcion}' (disponible: {stock_actual}, requerido: {delta}).",
        )

    det.cantidad = int(datos.nueva_cantidad)
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.VENTA.value if delta > 0 else TipoMovimientoInventario.AJUSTE_POSITIVO.value,
            articulo_id=det.articulo_id,
            equipo_id=None,
            sucursal_id=venta.sucursal_id,
            cantidad=-delta,
            costo_unitario_usd=Decimal("0.00"),
            documento_ref=venta.numero_venta,
            motivo=f"Corrección {venta.numero_venta}: {datos.motivo.strip()} ({cantidad_anterior} → {datos.nueva_cantidad})",
            usuario_id=usuario_actual.id,
        )
    )

    from app.rutas.administracion import registrar_auditoria

    registrar_auditoria(
        bd,
        usuario_actual,
        "VENTAS",
        "AJUSTAR_CANTIDAD_OBSEQUIO",
        venta.numero_venta,
        {"detalle_id": det.id, "descripcion": det.descripcion, "cantidad": cantidad_anterior},
        {"detalle_id": det.id, "descripcion": det.descripcion, "cantidad": datos.nueva_cantidad, "motivo": datos.motivo},
    )
    bd.commit()

    return {
        "ok": True,
        "venta_id": venta.id,
        "numero_venta": venta.numero_venta,
        "detalle_id": det.id,
        "descripcion": det.descripcion,
        "cantidad_anterior": cantidad_anterior,
        "cantidad_nueva": int(datos.nueva_cantidad),
        "stock_anterior_sede": stock_actual,
        "stock_nuevo_sede": stock_actual - delta,
    }


@enrutador.post("/ventas/{venta_id}/anular")
def anular_venta(
    venta_id: int,
    datos: VentaAnularEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    venta = (
        bd.query(Venta)
        .options(
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
            joinedload(Venta.pagos),
            joinedload(Venta.cuentas_por_cobrar),
        )
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")
    if venta.estado == EstadoVenta.ANULADA.value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="La venta ya está anulada.")

    verificar_mes_abierto(bd, venta.fecha)

    venta.estado = EstadoVenta.ANULADA.value
    venta.motivo_anulacion = datos.motivo.strip()

    for det in venta.detalles:
        if det.equipo is not None:
            det.equipo.estado = EstadoEquipo.LISTO.value
            det.equipo.ubicacion_id = venta.sucursal_id
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                    articulo_id=det.articulo_id,
                    equipo_id=det.equipo.id,
                    sucursal_id=venta.sucursal_id,
                    cantidad=1,
                    costo_unitario_usd=det.costo_total_snapshot_usd,
                    documento_ref=venta.numero_venta,
                    motivo=f"Reverso por anulación de {venta.numero_venta}: {datos.motivo.strip()}",
                    usuario_id=usuario_actual.id,
                )
            )
        elif det.articulo_id is not None:
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                    articulo_id=det.articulo_id,
                    equipo_id=None,
                    sucursal_id=venta.sucursal_id,
                    cantidad=det.cantidad,
                    costo_unitario_usd=det.costo_total_snapshot_usd,
                    documento_ref=venta.numero_venta,
                    motivo=f"Reverso por anulación de {venta.numero_venta}",
                    usuario_id=usuario_actual.id,
                )
            )

    for p in venta.pagos:
        p.anulado = True

    # Revertir equipos recibidos como 'Equipo como parte de pago' en esta venta para evitar duplicados fantasma
    compras_pp = (
        bd.query(Compra)
        .filter(
            Compra.origen == OrigenCompra.PARTE_DE_PAGO.value,
            Compra.factura_orden == venta.numero_venta,
        )
        .all()
    )
    for cmp_pp in compras_pp:
        eqs_pp = bd.query(Equipo).filter(Equipo.compra_id == cmp_pp.id).all()
        for eq_pp in eqs_pp:
            if eq_pp.estado in (EstadoEquipo.VENDIDO.value, EstadoEquipo.EN_PRESTAMO.value):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"No se puede anular {venta.numero_venta} porque el equipo recibido como parte de pago "
                        f"'{eq_pp.serial}' ya se encuentra en estado {eq_pp.estado}."
                    ),
                )
            bd.query(MovimientoInventario).filter(MovimientoInventario.equipo_id == eq_pp.id).delete(
                synchronize_session=False
            )
            from app.modelos_logistica import HistorialProcesoEquipo

            bd.query(HistorialProcesoEquipo).filter(HistorialProcesoEquipo.equipo_id == eq_pp.id).delete(
                synchronize_session=False
            )
            bd.delete(eq_pp)
        bd.delete(cmp_pp)
    for cxc in venta.cuentas_por_cobrar:
        cxc.estado = EstadoCuentaPorCobrar.ANULADA.value
        cxc.saldo_pendiente_usd = Decimal("0")

    # Anular también los asientos contables y registros Cashea vinculados a esta venta
    from app.modelos_contabilidad import AsientoContable
    from app.modelos_finanzas import VentaCasheaFinanzas

    asientos_vta = (
        bd.query(AsientoContable)
        .filter(
            AsientoContable.origen_tipo == "VENTA",
            AsientoContable.origen_id.in_([venta.numero_venta, str(venta.id)]),
            AsientoContable.estado != "ANULADO",
        )
        .all()
    )
    for asnt in asientos_vta:
        asnt.estado = "ANULADO"

    cashea_regs = (
        bd.query(VentaCasheaFinanzas)
        .filter(VentaCasheaFinanzas.venta_id == venta.id)
        .all()
    )
    for cr in cashea_regs:
        cr.estado = "ANULADA"

    bd.commit()
    return {
        "id": venta.id,
        "numero_venta": venta.numero_venta,
        "estado": venta.estado,
        "motivo_anulacion": venta.motivo_anulacion,
    }


# ---------------- Devoluciones (Notas de Crédito) ----------------

@enrutador.get("/devoluciones")
def listar_devoluciones(
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    notas = (
        bd.query(NotaCredito)
        .options(
            joinedload(NotaCredito.venta_original),
            joinedload(NotaCredito.equipo),
            joinedload(NotaCredito.articulo),
            joinedload(NotaCredito.autorizado_por),
        )
        .order_by(NotaCredito.id.desc())
        .all()
    )
    return [
        {
            "id": n.id,
            "numero_nc": n.numero_nc,
            "venta_original_id": n.venta_original_id,
            "numero_venta": n.venta_original.numero_venta if n.venta_original else None,
            "serial": n.equipo.serial if n.equipo else None,
            "sku": n.articulo.sku if n.articulo else None,
            "cantidad": n.cantidad,
            "monto_reconocido_promo_usd": redondear_usd(n.monto_reconocido_promo_usd),
            "motivo": n.motivo,
            "estado_reingreso": n.estado_reingreso,
            "autorizado_por": n.autorizado_por.nombre if n.autorizado_por else None,
            "fecha": n.fecha.isoformat(),
        }
        for n in notas
    ]


@enrutador.post("/devoluciones", status_code=status.HTTP_201_CREATED)
def registrar_devolucion(
    datos: DevolucionCrearEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    verificar_mes_abierto(bd, hoy)

    venta = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles))
        .filter(Venta.id == datos.venta_original_id)
        .first()
    )
    if venta is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Venta original no encontrada.",
        )

    detalle_match = next(
        (
            d
            for d in venta.detalles
            if (datos.equipo_id and d.equipo_id == datos.equipo_id)
            or (datos.articulo_id and d.articulo_id == datos.articulo_id)
        ),
        None,
    )
    monto_reconocido = (
        detalle_match.precio_promo_usd * Decimal(datos.cantidad)
        if detalle_match
        else Decimal("0")
    )

    if datos.equipo_id is not None:
        eq = bd.query(Equipo).filter(Equipo.id == datos.equipo_id).first()
        if eq is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")
        eq.estado = datos.estado_reingreso.value
        eq.ubicacion_id = venta.sucursal_id
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=eq.articulo_id,
                equipo_id=eq.id,
                sucursal_id=venta.sucursal_id,
                cantidad=1,
                costo_unitario_usd=eq.costo_compra_usd,
                documento_ref=venta.numero_venta,
                motivo=f"Devolución (NC) → {datos.estado_reingreso.value}: {datos.motivo.strip()}",
                usuario_id=usuario_actual.id,
            )
        )
    elif datos.articulo_id is not None:
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=datos.articulo_id,
                equipo_id=None,
                sucursal_id=venta.sucursal_id,
                cantidad=datos.cantidad,
                costo_unitario_usd=Decimal("0"),
                documento_ref=venta.numero_venta,
                motivo=f"Devolución de artículo (NC): {datos.motivo.strip()}",
                usuario_id=usuario_actual.id,
            )
        )

    numero_nc = generar_correlativo_corto(bd, NotaCredito, NotaCredito.numero_nc, "NC")
    nc = NotaCredito(
        numero_nc=numero_nc,
        venta_original_id=venta.id,
        equipo_id=datos.equipo_id,
        articulo_id=datos.articulo_id,
        cantidad=datos.cantidad,
        monto_reconocido_promo_usd=monto_reconocido,
        motivo=datos.motivo.strip(),
        estado_reingreso=datos.estado_reingreso.value,
        autorizado_por_id=usuario_actual.id,
        fecha=hoy,
    )
    bd.add(nc)
    bd.commit()
    bd.refresh(nc)

    return {
        "id": nc.id,
        "numero_nc": nc.numero_nc,
        "venta_original_id": venta.id,
        "estado_reingreso": nc.estado_reingreso,
        "monto_reconocido_promo_usd": redondear_usd(nc.monto_reconocido_promo_usd),
    }


@enrutador.get("/ventas/{venta_id}/etiqueta-envio")
@enrutador.get("/ventas/{venta_id}/etiqueta-envio-pdf")
def descargar_etiqueta_envio_pdf(
    venta_id: int,
    bultos: int | None = Query(default=None, ge=1, le=99),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera etiqueta tamaño Carta PDF 'FRÁGIL' para Delivery o Envío Nacional (sin precios ni costos)."""
    from app.servicios.pdf_etiqueta_envio import (
        generar_pdf_etiqueta_envio,
        normalizar_tipo_entrega,
    )

    venta = (
        bd.query(Venta)
        .options(joinedload(Venta.sucursal), joinedload(Venta.cliente))
        .filter(Venta.id == venta_id)
        .first()
    )
    if venta is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Venta no encontrada.")

    if normalizar_tipo_entrega(venta.tipo_entrega) == "RETIRO_TIENDA":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La etiqueta de envío FRÁGIL solo aplica para ventas con Delivery o Envío Nacional.",
        )

    pdf_bytes = generar_pdf_etiqueta_envio(venta, bultos=bultos)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Etiqueta_Envio_{venta.numero_venta}.pdf"'
        },
    )
