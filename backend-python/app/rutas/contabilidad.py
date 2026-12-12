from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, RolUsuario, TasaDiaria, Usuario
from app.modelos_admin import ActivoFijo, FacturaGastoFiscal, Nomina, ObligacionLegal
from app.modelos_contabilidad import (
    AsientoContable,
    AsientoDetalle,
    EquipoComponenteInstalado,
    PlanCuenta,
    PrestamoFinanciamiento,
    PrestamoPago,
)
from app.modelos_finanzas import (
    CuentaPorCobrar,
    EstadoComision,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    OrigenVenta,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario
from app.rutas.administracion import registrar_auditoria
from app.rutas.logistica import generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_admin, requerir_direccion_lectura
from app.utils.permisos import require_permission
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.servicios.contabilidad import crear_asiento_contable


enrutador = APIRouter(prefix="/api/contabilidad", tags=["Motor Contable Integrado"])


def _q2(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal) -> float:
    return float(_q2(v))


def _tasa_bcv_hoy(bd: Session) -> Decimal:
    t = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    if t and t.tasa_bcv and t.tasa_bcv > 0:
        return Decimal(t.tasa_bcv)
    return Decimal("1")


# ---------------- 1. Plan de Cuentas ----------------


class CuentaCrearEntrada(BaseModel):
    codigo: str = Field(min_length=2, max_length=20)
    nombre: str = Field(min_length=2, max_length=160)
    tipo: str = Field(
        pattern="^(ACTIVO|PASIVO|PATRIMONIO|INGRESO|COSTO|GASTO_FIJO|GASTO_VARIABLE|GASTO_FINANCIERO|IMPUESTO)$"
    )
    naturaleza: str = Field(pattern="^(DEUDORA|ACREEDORA)$")
    cuenta_padre_id: int | None = None


@enrutador.get("/plan-cuentas")
def listar_plan_cuentas(
    _usuario: Usuario = Depends(require_permission("gestion_contable", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    ejecutar_semilla_contabilidad(bd)
    cuentas = bd.query(PlanCuenta).order_by(PlanCuenta.codigo.asc()).all()
    return [
        {
            "id": c.id,
            "codigo": c.codigo,
            "nombre": c.nombre,
            "tipo": c.tipo,
            "naturaleza": c.naturaleza,
            "cuenta_padre_id": c.cuenta_padre_id,
            "activa": c.activa,
        }
        for c in cuentas
    ]


@enrutador.post("/plan-cuentas", status_code=status.HTTP_201_CREATED)
def crear_cuenta_contable(
    datos: CuentaCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_contable", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cod = datos.codigo.strip()
    if bd.query(PlanCuenta).filter(PlanCuenta.codigo == cod).first():
        raise HTTPException(status_code=409, detail=f"La cuenta contable '{cod}' ya existe.")
    cta = PlanCuenta(
        codigo=cod,
        nombre=datos.nombre.strip(),
        tipo=datos.tipo,
        naturaleza=datos.naturaleza,
        cuenta_padre_id=datos.cuenta_padre_id,
        activa=True,
    )
    bd.add(cta)
    bd.flush()
    registrar_auditoria(bd, usuario_actual, "CONTABILIDAD", "CREAR", cta.id, datos_nuevos={"codigo": cod, "nombre": cta.nombre})
    bd.commit()
    return {"id": cta.id, "codigo": cta.codigo, "nombre": cta.nombre, "tipo": cta.tipo}


# ---------------- 2. Libro Diario (Asientos Contables) ----------------


class LineaAsientoEntrada(BaseModel):
    cuenta_codigo: str | None = None
    cuenta_contable_id: int | None = None
    debe_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    haber_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    nota: str = Field(default="", max_length=255)


class AsientoManualCrearEntrada(BaseModel):
    fecha: date | None = None
    descripcion: str = Field(min_length=3, max_length=255)
    lineas: list[LineaAsientoEntrada] = Field(min_length=2)


@enrutador.get("/asientos")
def listar_asientos(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    origen_tipo: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = (
        bd.query(AsientoContable)
        .options(joinedload(AsientoContable.detalles).joinedload(AsientoDetalle.cuenta))
        .order_by(AsientoContable.fecha.desc(), AsientoContable.id.desc())
    )
    if fecha_inicio:
        q = q.filter(AsientoContable.fecha >= fecha_inicio)
    if fecha_fin:
        q = q.filter(AsientoContable.fecha <= fecha_fin)
    if origen_tipo:
        q = q.filter(AsientoContable.origen_tipo == origen_tipo.upper())
    filas = q.limit(150).all()
    return [
        {
            "id": a.id,
            "fecha": a.fecha.isoformat(),
            "descripcion": a.descripcion,
            "origen_tipo": a.origen_tipo,
            "origen_id": a.origen_id,
            "estado": a.estado,
            "creado_por": a.creado_por,
            "total_debe_usd": _r2(sum((Decimal(d.debe_usd) for d in a.detalles), Decimal("0"))),
            "total_haber_usd": _r2(sum((Decimal(d.haber_usd) for d in a.detalles), Decimal("0"))),
            "detalles": [
                {
                    "id": d.id,
                    "cuenta_codigo": d.cuenta.codigo if d.cuenta else "",
                    "cuenta_nombre": d.cuenta.nombre if d.cuenta else "",
                    "debe_usd": _r2(d.debe_usd),
                    "haber_usd": _r2(d.haber_usd),
                    "nota": d.nota,
                }
                for d in a.detalles
            ],
        }
        for a in filas
    ]


@enrutador.post("/asientos", status_code=status.HTTP_201_CREATED)
def crear_asiento_manual(
    datos: AsientoManualCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_op = datos.fecha or obtener_fecha_hoy()
    asiento = crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_op,
        descripcion=datos.descripcion.strip(),
        origen_tipo="MANUAL",
        origen_id="MANUAL",
        lineas=[l.model_dump() for l in datos.lineas],
    )
    registrar_auditoria(bd, usuario_actual, "CONTABILIDAD", "CREAR", asiento.id, datos_nuevos={"descripcion": asiento.descripcion})
    bd.commit()
    return {"id": asiento.id, "fecha": asiento.fecha.isoformat(), "descripcion": asiento.descripcion, "estado": asiento.estado}


# ---------------- 3. Préstamos y Financiamientos ----------------


class PrestamoCrearEntrada(BaseModel):
    acreedor: str = Field(min_length=2, max_length=160)
    concepto: str = Field(default="", max_length=255)
    fecha_desembolso: date | None = None
    fecha_vencimiento: date | None = None
    capital_usd: Decimal = Field(gt=Decimal("0"))
    tasa_interes_mensual_pct: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    instrumento_ingreso_id: int


class PrestamoPagarEntrada(BaseModel):
    fecha: date | None = None
    modalidad_pago: Literal["SOLO_INTERES", "CUOTA_COMPLETA", "ABONO_CAPITAL"] | None = None
    monto_capital_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    monto_interes_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    instrumento_pago_id: int
    referencia: str = Field(default="", max_length=120)


@enrutador.get("/prestamos")
def listar_prestamos(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    filas = (
        bd.query(PrestamoFinanciamiento)
        .options(joinedload(PrestamoFinanciamiento.pagos))
        .order_by(PrestamoFinanciamiento.id.desc())
        .all()
    )
    return [
        {
            "id": p.id,
            "codigo": p.codigo,
            "acreedor": p.acreedor,
            "concepto": p.concepto,
            "fecha_desembolso": p.fecha_desembolso.isoformat(),
            "fecha_vencimiento": p.fecha_vencimiento.isoformat() if p.fecha_vencimiento else None,
            "capital_original_usd": _r2(p.capital_original_usd),
            "saldo_capital_usd": _r2(p.saldo_capital_usd),
            "tasa_interes_mensual_pct": float(p.tasa_interes_mensual_pct),
            "interes_mensual_sugerido_usd": _r2(
                (Decimal(p.saldo_capital_usd or 0) * Decimal(p.tasa_interes_mensual_pct or 0)) / Decimal("100")
            ),
            "total_intereses_pagados_usd": _r2(p.total_intereses_pagados_usd),
            "estado": p.estado,
            "pagos_realizados": len(p.pagos),
        }
        for p in filas
    ]


@enrutador.post("/prestamos", status_code=status.HTTP_201_CREATED)
def crear_prestamo(
    datos: PrestamoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_ingreso_id).first()
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento de ingreso no encontrado.")

    fecha_op = datos.fecha_desembolso or obtener_fecha_hoy()
    tasa = _tasa_bcv_hoy(bd)
    codigo = generar_correlativo(bd, PrestamoFinanciamiento, PrestamoFinanciamiento.codigo, "PRE")
    prest = PrestamoFinanciamiento(
        codigo=codigo,
        acreedor=datos.acreedor.strip(),
        concepto=datos.concepto.strip(),
        fecha_desembolso=fecha_op,
        fecha_vencimiento=datos.fecha_vencimiento,
        capital_original_usd=_q2(datos.capital_usd),
        saldo_capital_usd=_q2(datos.capital_usd),
        tasa_interes_mensual_pct=datos.tasa_interes_mensual_pct,
        instrumento_ingreso_id=inst.id,
        estado="ACTIVO",
        creado_por_id=usuario_actual.id,
    )
    bd.add(prest)
    bd.flush()

    monto_origen = _q2(datos.capital_usd * tasa) if inst.moneda == MonedaInstrumento.BS.value else _q2(datos.capital_usd)
    bd.add(
        Pago(
            instrumento_id=inst.id,
            fecha=fecha_op,
            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
            tipo_documento=TipoDocumentoPago.TESORERIA.value,
            monto_moneda_origen=monto_origen,
            moneda=inst.moneda,
            tasa_bcv_dia=tasa,
            tasa_usdt_dia=tasa,
            usd_nominal=_q2(datos.capital_usd),
            usd_real=_q2(datos.capital_usd),
            cubre_promo_usd=_q2(datos.capital_usd),
            referencia=codigo,
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            anulado=False,
            categoria="Préstamo Recibido",
            origen_tipo="PRESTAMO",
            origen_id=prest.id,
            nota=f"Desembolso préstamo {codigo} ({datos.acreedor})",
        )
    )

    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_op,
        descripcion=f"Desembolso préstamo {codigo} - {datos.acreedor}",
        origen_tipo="PRESTAMO",
        origen_id=prest.id,
        lineas=[
            {"cuenta_codigo": "1.1.01", "debe_usd": datos.capital_usd, "haber_usd": Decimal("0")},
            {"cuenta_codigo": "2.2.01", "debe_usd": Decimal("0"), "haber_usd": datos.capital_usd},
        ],
    )
    registrar_auditoria(bd, usuario_actual, "PRESTAMOS", "CREAR", prest.id, datos_nuevos={"codigo": codigo, "capital_usd": float(datos.capital_usd)})
    bd.commit()
    return {"id": prest.id, "codigo": prest.codigo, "saldo_capital_usd": _r2(prest.saldo_capital_usd), "estado": prest.estado}


@enrutador.post("/prestamos/{prestamo_id}/pagar")
def pagar_cuota_prestamo(
    prestamo_id: int,
    datos: PrestamoPagarEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    prest = bd.query(PrestamoFinanciamiento).filter(PrestamoFinanciamiento.id == prestamo_id).first()
    if prest is None:
        raise HTTPException(status_code=404, detail="Préstamo no encontrado.")
    if prest.estado != "ACTIVO":
        raise HTTPException(status_code=400, detail="El préstamo no está activo.")

    modalidad = datos.modalidad_pago
    monto_capital = _q2(datos.monto_capital_usd)
    monto_interes = _q2(datos.monto_interes_usd)

    if modalidad == "SOLO_INTERES":
        monto_capital = Decimal("0.00")
        if monto_interes <= 0:
            raise HTTPException(status_code=400, detail="En modalidad Solo Intereses el monto de interés debe ser mayor a 0.")
    elif modalidad == "ABONO_CAPITAL":
        if monto_capital <= 0:
            raise HTTPException(status_code=400, detail="En modalidad Abono a Capital debes indicar un monto de capital mayor a 0.")

    total_pago = _q2(monto_capital + monto_interes)
    if total_pago <= 0:
        raise HTTPException(status_code=400, detail="Debes indicar capital o interés mayor a 0.")
    if monto_capital > prest.saldo_capital_usd + Decimal("0.01"):
        raise HTTPException(status_code=400, detail="El abono a capital excede el saldo pendiente.")

    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_pago_id).first()
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento de pago no encontrado.")

    fecha_op = datos.fecha or obtener_fecha_hoy()
    tasa = _tasa_bcv_hoy(bd)
    monto_origen = _q2(total_pago * tasa) if inst.moneda == MonedaInstrumento.BS.value else total_pago
    etiqueta_mod = f" [{modalidad}]" if modalidad else ""

    pago = Pago(
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.GASTO.value,
        monto_moneda_origen=monto_origen,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa,
        tasa_usdt_dia=tasa,
        usd_nominal=total_pago,
        usd_real=total_pago,
        cubre_promo_usd=total_pago,
        referencia=datos.referencia or prest.codigo,
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        anulado=False,
        categoria="Pago Préstamo (Capital e Intereses)",
        origen_tipo="PRESTAMO_PAGO",
        origen_id=prest.id,
        nota=f"Pago {prest.codigo}{etiqueta_mod}: Capital ${monto_capital} + Interés ${monto_interes}",
    )
    bd.add(pago)
    bd.flush()

    bd.add(
        PrestamoPago(
            prestamo_id=prest.id,
            fecha=fecha_op,
            monto_capital_usd=monto_capital,
            monto_interes_usd=monto_interes,
            monto_total_usd=total_pago,
            instrumento_pago_id=inst.id,
            pago_id=pago.id,
            referencia=datos.referencia.strip(),
        )
    )

    prest.saldo_capital_usd = max(Decimal("0"), _q2(prest.saldo_capital_usd - monto_capital))
    prest.total_intereses_pagados_usd = _q2(prest.total_intereses_pagados_usd + monto_interes)
    if prest.saldo_capital_usd == 0:
        prest.estado = "PAGADO"

    lineas_p: list[dict[str, Any]] = []
    if monto_capital > 0:
        lineas_p.append({"cuenta_codigo": "2.2.01", "debe_usd": monto_capital, "haber_usd": Decimal("0"), "nota": f"Amortización capital {prest.codigo}"})
    if monto_interes > 0:
        lineas_p.append({"cuenta_codigo": "8.1.02", "debe_usd": monto_interes, "haber_usd": Decimal("0"), "nota": f"Intereses préstamo {prest.codigo}"})
    lineas_p.append({"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": total_pago, "nota": f"Salida caja {prest.codigo}"})

    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_op,
        descripcion=f"Pago préstamo {prest.codigo}{etiqueta_mod} ({prest.acreedor})",
        origen_tipo="PRESTAMO_PAGO",
        origen_id=pago.id,
        lineas=lineas_p,
    )
    registrar_auditoria(
        bd,
        usuario_actual,
        "PRESTAMOS",
        "PAGAR",
        prest.id,
        datos_nuevos={"modalidad": modalidad or "ESTANDAR", "capital_usd": float(monto_capital), "interes_usd": float(monto_interes), "saldo_restante": float(prest.saldo_capital_usd)},
    )
    bd.commit()
    return {
        "prestamo_id": prest.id,
        "modalidad_pago": modalidad or "CUOTA_COMPLETA",
        "saldo_capital_usd": _r2(prest.saldo_capital_usd),
        "total_intereses_pagados_usd": _r2(prest.total_intereses_pagados_usd),
        "estado": prest.estado,
    }


# ---------------- 4. Balance General y Estado de Resultados Contable ----------------


@enrutador.get("/balance-general")
def obtener_balance_general(
    _usuario: Usuario = Depends(require_permission("gestion_contable", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ejecutar_semilla_contabilidad(bd)
    tasa = _tasa_bcv_hoy(bd)

    # 1.1.01 Cajas y Bancos (SOLO instrumentos líquidos; excluye Cashea / CxC / Parte de Pago)
    from app.modelos_finanzas import TipoCuentaPorCobrar
    from app.servicios.tesoreria_guard import es_instrumento_liquido

    insts = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.activo.is_(True)).all()
    pagos = bd.query(Pago).filter(Pago.anulado.is_(False)).all()
    neto_inst: dict[int, Decimal] = {}
    for p in pagos:
        sig = Decimal("-1") if p.tipo_movimiento == TipoMovimientoPago.EGRESO.value else Decimal("1")
        neto_inst[p.instrumento_id] = neto_inst.get(p.instrumento_id, Decimal("0")) + (Decimal(p.monto_moneda_origen) * sig)
    cajas_usd = Decimal("0")
    for i in insts:
        if not es_instrumento_liquido(i):
            continue
        s = Decimal(i.saldo_inicial or 0) + neto_inst.get(i.id, Decimal("0"))
        cajas_usd += (s / tasa) if (i.moneda == MonedaInstrumento.BS.value and tasa > 0) else s

    # 1.1.02 CxC Clientes y 1.1.02.02 CxC Cashea (separadas estrictamente)
    cxc_pendientes = (
        bd.query(CuentaPorCobrar)
        .filter(CuentaPorCobrar.estado == EstadoCuentaPorCobrar.PENDIENTE.value)
        .all()
    )
    cxc_clientes_usd = sum(
        (Decimal(c.saldo_pendiente_usd or 0) for c in cxc_pendientes if c.tipo != TipoCuentaPorCobrar.CASHEA.value),
        Decimal("0"),
    )
    cxc_cashea_usd = sum(
        (Decimal(c.saldo_pendiente_usd or 0) for c in cxc_pendientes if c.tipo == TipoCuentaPorCobrar.CASHEA.value),
        Decimal("0"),
    )
    cxc_usd = cxc_clientes_usd + cxc_cashea_usd

    # 1.1.03 / 1.1.04 Inventario Equipos
    equipos = bd.query(Equipo).filter(Equipo.estado.notin_([EstadoEquipo.VENDIDO.value, EstadoEquipo.CEMENTERIO.value])).all()
    inv_disp_usd = Decimal("0")
    inv_prep_usd = Decimal("0")
    for e in equipos:
        costo_e = Decimal(e.costo_compra_usd or 0) + Decimal(e.costo_flete_usd or 0) + Decimal(e.costo_taller_usd or 0)
        if e.estado == EstadoEquipo.LISTO.value:
            inv_disp_usd += costo_e
        else:
            inv_prep_usd += costo_e

    # Sumar Lotes en Tránsito (sin serializar aún) a 1.1.04
    from app.modelos_logistica import LoteTransito

    lotes_trn_usd = sum(
        (Decimal(lt.total_en_transito_usd or 0) for lt in bd.query(LoteTransito).filter(LoteTransito.estado == "EN_TRANSITO").all()),
        Decimal("0"),
    )
    inv_prep_usd += lotes_trn_usd

    # 1.1.05 Inventario Componentes
    movs_c = (
        bd.query(MovimientoInventario.articulo_id, func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(MovimientoInventario.equipo_id.is_(None))
        .group_by(MovimientoInventario.articulo_id)
        .all()
    )
    art_map = {a.id: a for a in bd.query(CatalogoArticulo).options(joinedload(CatalogoArticulo.precios)).all()}
    inv_comp_usd = Decimal("0")
    for art_id, st in movs_c:
        if int(st or 0) > 0:
            art = art_map.get(art_id)
            c_ref = Decimal(art.precios[0].costo_referencia_usd or 0) if (art and art.precios) else Decimal("0")
            inv_comp_usd += c_ref * int(st)

    # 1.2.01 Propiedad, Planta y Equipo (Activos Fijos)
    hoy = obtener_fecha_hoy()
    activos_fijos_usd = Decimal("0")
    for af in bd.query(ActivoFijo).filter(ActivoFijo.estado != "DESINCORPORADO").all():
        valor_base = Decimal(getattr(af, "valor_total_usd", 0) or 0) or Decimal(af.costo_usd or 0)
        if getattr(af, "es_apertura_inicial", False):
            activos_fijos_usd += valor_base
        else:
            dep_m = valor_base / Decimal(af.vida_util_meses or 60)
            meses = max(0, int((hoy - af.fecha_compra).days / 30))
            activos_fijos_usd += max(Decimal("0"), valor_base - min(valor_base, dep_m * Decimal(meses)))

    total_activos = cajas_usd + cxc_usd + inv_disp_usd + inv_prep_usd + inv_comp_usd + activos_fijos_usd

    # PASIVOS
    cxp_gastos = sum(
        (max(Decimal("0"), Decimal(g.monto_total_usd) - Decimal(g.monto_pagado_usd)) for g in bd.query(FacturaGastoFiscal).filter(FacturaGastoFiscal.estado.in_(["PENDIENTE", "PARCIAL"])).all()),
        Decimal("0"),
    )
    consignaciones_vend = sum(
        (Decimal(e.costo_acordado_usd or e.costo_compra_usd or 0) for e in bd.query(Equipo).filter(Equipo.es_consignacion.is_(True), Equipo.estado == EstadoEquipo.VENDIDO.value).all()),
        Decimal("0"),
    )
    abonos_consignacion = sum(
        (Decimal(p.usd_real or p.usd_nominal or 0) for p in bd.query(Pago).filter(Pago.origen_tipo == "PAGO_CONSIGNACION", Pago.anulado.is_(False)).all()),
        Decimal("0"),
    )
    consignaciones_pend = max(Decimal("0"), consignaciones_vend - abonos_consignacion)
    from app.modelos_finanzas import CuentaPorPagar
    from app.modelos_admin import Nomina

    cxp_proveedores = sum(
        (
            Decimal(c.monto_pendiente_usd or 0)
            for c in bd.query(CuentaPorPagar)
            .filter(CuentaPorPagar.estado.in_(["PENDIENTE", "PARCIAL"]))
            .all()
        ),
        Decimal("0"),
    )
    cxp_total = cxp_gastos + consignaciones_pend + cxp_proveedores

    # 2.1.02 Comisiones por pagar
    com_pend = Decimal("0")
    for v in bd.query(Venta).options(joinedload(Venta.asesor)).filter(Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]), Venta.estado_comision == EstadoComision.PENDIENTE.value, Venta.asesor_id.isnot(None)).all():
        if v.asesor and v.asesor.rol == "ASESORA":
            pct = Decimal("0.01")
        elif v.origen_venta == OrigenVenta.LEAD.value:
            pct = Decimal("0.08")
        elif v.asesor and v.asesor.rol == "ENCARGADO_TIENDA":
            pct = Decimal("0.05")
        else:
            pct = Decimal("0")
        com_pend += Decimal(v.total_promo_usd or 0) * pct
    com_pend_apertura = sum(
        (
            Decimal(n.total_neto_usd or 0)
            for n in bd.query(Nomina)
            .filter(Nomina.estado == "BORRADOR", Nomina.tipo_periodo == "COMISIONES_PEND")
            .all()
        ),
        Decimal("0"),
    )
    com_pend = com_pend + com_pend_apertura

    # 2.1.03 Impuestos y Obligaciones Laborales por pagar
    imp_pend = sum(
        (Decimal(o.monto_estimado_usd or 0) for o in bd.query(ObligacionLegal).filter(ObligacionLegal.estado == "PENDIENTE").all()),
        Decimal("0"),
    )
    nomina_pend_ajuste = sum(
        (
            Decimal(n.total_neto_usd or 0)
            for n in bd.query(Nomina)
            .filter(Nomina.estado == "BORRADOR", Nomina.tipo_periodo == "DIAS_PENDIENTES")
            .all()
        ),
        Decimal("0"),
    )
    imp_pend = imp_pend + nomina_pend_ajuste
    # 2.2.01 Préstamos por pagar
    prestamos_pend = sum(
        (Decimal(pr.saldo_capital_usd or 0) for pr in bd.query(PrestamoFinanciamiento).filter(PrestamoFinanciamiento.estado == "ACTIVO").all()),
        Decimal("0"),
    )

    total_pasivos = cxp_total + com_pend + imp_pend + prestamos_pend
    patrimonio_neto = total_activos - total_pasivos

    # Desglose de Patrimonio desde asientos en 3.1.01 (Capital Social) y 3.2.01 (Dividendos / Repartición)
    capital_social = Decimal("0")
    reparticion_socios = Decimal("0")
    det_pat = (
        bd.query(AsientoDetalle)
        .join(AsientoContable, AsientoDetalle.asiento_id == AsientoContable.id)
        .join(PlanCuenta, AsientoDetalle.cuenta_contable_id == PlanCuenta.id)
        .options(joinedload(AsientoDetalle.cuenta))
        .filter(
            AsientoContable.estado == "CONTABILIZADO",
            PlanCuenta.codigo.in_(["3.1.01", "3.2.01"]),
        )
        .all()
    )
    for dp in det_pat:
        if dp.cuenta and dp.cuenta.codigo == "3.1.01":
            capital_social += Decimal(dp.haber_usd or 0) - Decimal(dp.debe_usd or 0)
        elif dp.cuenta and dp.cuenta.codigo == "3.2.01":
            reparticion_socios += Decimal(dp.debe_usd or 0) - Decimal(dp.haber_usd or 0)
    resultado_ejercicio = patrimonio_neto - capital_social + reparticion_socios
    detalle_patrimonio = [
        {"codigo": "3.1.01", "nombre": "Capital Social / Aportes de Socios", "saldo_usd": _r2(capital_social)},
        {"codigo": "3.2.01", "nombre": "Resultado del Ejercicio / Utilidades Acumuladas", "saldo_usd": _r2(resultado_ejercicio)},
    ]
    if reparticion_socios != 0:
        detalle_patrimonio.append(
            {"codigo": "3.2.01-DIV", "nombre": "(-) Repartición de Ganancias / Dividendos a Socios", "saldo_usd": _r2(-reparticion_socios)}
        )

    return {
        "fecha_corte": hoy.isoformat(),
        "activos": {
            "total_usd": _r2(total_activos),
            "detalle": [
                {"codigo": "1.1.01", "nombre": "Cajas y Bancos", "saldo_usd": _r2(cajas_usd)},
                {"codigo": "1.1.02", "nombre": "Cuentas por Cobrar — Clientes", "saldo_usd": _r2(cxc_clientes_usd)},
                {"codigo": "1.1.02.02", "nombre": "Cuentas por Cobrar — Cashea", "saldo_usd": _r2(cxc_cashea_usd)},
                {"codigo": "1.1.03", "nombre": "Inventario de Equipos Disponibles", "saldo_usd": _r2(inv_disp_usd)},
                {"codigo": "1.1.04", "nombre": "Inventario Equipos en Preparación / Tránsito", "saldo_usd": _r2(inv_prep_usd)},
                {"codigo": "1.1.05", "nombre": "Inventario Componentes y Accesorios", "saldo_usd": _r2(inv_comp_usd)},
                {"codigo": "1.2.01", "nombre": "Activos Fijos Netos", "saldo_usd": _r2(activos_fijos_usd)},
            ],
        },
        "pasivos": {
            "total_usd": _r2(total_pasivos),
            "detalle": [
                {"codigo": "2.1.01", "nombre": "Cuentas por Pagar Proveedores y Consignaciones", "saldo_usd": _r2(cxp_total)},
                {"codigo": "2.1.02", "nombre": "Comisiones por Pagar", "saldo_usd": _r2(com_pend)},
                {"codigo": "2.1.03", "nombre": "Impuestos y Obligaciones por Pagar", "saldo_usd": _r2(imp_pend)},
                {"codigo": "2.2.01", "nombre": "Préstamos y Financiamientos por Pagar (Capital)", "saldo_usd": _r2(prestamos_pend)},
            ],
        },
        "patrimonio": {
            "total_usd": _r2(patrimonio_neto),
            "detalle": detalle_patrimonio,
        },
        "diferencia_cuadre_usd": _r2(total_activos - (total_pasivos + patrimonio_neto)),
        "ecuacion_cuadrada": abs(total_activos - (total_pasivos + patrimonio_neto)) <= Decimal("0.01"),
    }


@enrutador.get("/estado-resultados")
def obtener_estado_resultados_contable(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    detalles = (
        bd.query(AsientoDetalle)
        .join(AsientoContable, AsientoDetalle.asiento_id == AsientoContable.id)
        .join(PlanCuenta, AsientoDetalle.cuenta_contable_id == PlanCuenta.id)
        .options(joinedload(AsientoDetalle.cuenta))
        .filter(
            AsientoContable.fecha >= f_ini,
            AsientoContable.fecha <= f_fin,
            AsientoContable.estado == "CONTABILIZADO",
            PlanCuenta.tipo.in_(["INGRESO", "COSTO", "GASTO_VARIABLE", "GASTO_FIJO", "GASTO_FINANCIERO", "IMPUESTO"]),
        )
        .all()
    )

    por_cuenta: dict[str, dict[str, Any]] = {}
    totales_tipo: dict[str, Decimal] = {
        "INGRESO": Decimal("0"),
        "COSTO": Decimal("0"),
        "GASTO_VARIABLE": Decimal("0"),
        "GASTO_FIJO": Decimal("0"),
        "GASTO_FINANCIERO": Decimal("0"),
        "IMPUESTO": Decimal("0"),
    }

    for d in detalles:
        c = d.cuenta
        if c is None:
            continue
        saldo_lin = (Decimal(d.haber_usd) - Decimal(d.debe_usd)) if c.naturaleza == "ACREEDORA" else (Decimal(d.debe_usd) - Decimal(d.haber_usd))
        totales_tipo[c.tipo] = totales_tipo.get(c.tipo, Decimal("0")) + saldo_lin
        bucket = por_cuenta.setdefault(
            c.codigo,
            {"codigo": c.codigo, "nombre": c.nombre, "tipo": c.tipo, "monto_usd": Decimal("0")},
        )
        bucket["monto_usd"] += saldo_lin

    utilidad_bruta = totales_tipo["INGRESO"] - totales_tipo["COSTO"]
    margen_contribucion = utilidad_bruta - totales_tipo["GASTO_VARIABLE"]
    utilidad_operativa_ebit = margen_contribucion - totales_tipo["GASTO_FIJO"]
    utilidad_neta = (
        utilidad_operativa_ebit
        - totales_tipo["GASTO_FINANCIERO"]
        - totales_tipo["IMPUESTO"]
    )

    return {
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "ingresos_usd": _r2(totales_tipo["INGRESO"]),
        "costo_ventas_usd": _r2(totales_tipo["COSTO"]),
        "utilidad_bruta_usd": _r2(utilidad_bruta),
        "gastos_variables_usd": _r2(totales_tipo["GASTO_VARIABLE"]),
        "margen_contribucion_usd": _r2(margen_contribucion),
        "gastos_fijos_usd": _r2(totales_tipo["GASTO_FIJO"]),
        "utilidad_operativa_ebit_usd": _r2(utilidad_operativa_ebit),
        "gastos_financieros_usd": _r2(totales_tipo["GASTO_FINANCIERO"]),
        "impuestos_usd": _r2(totales_tipo["IMPUESTO"]),
        "utilidad_neta_usd": _r2(utilidad_neta),
        "cuentas": sorted(
            [{**v, "monto_usd": _r2(v["monto_usd"])} for v in por_cuenta.values()],
            key=lambda x: x["codigo"],
        ),
    }


class MovimientoPatrimonialEntrada(BaseModel):
    tipo: str = Field(pattern="^(APORTE_CAPITAL|REPARTICION_GANANCIAS)$")
    instrumento_pago_id: int
    monto_usd: Decimal = Field(gt=Decimal("0"))
    socio_nombre: str = Field(default="", max_length=160)
    referencia: str = Field(default="", max_length=120)
    descripcion: str = Field(default="", max_length=255)
    fecha: date | None = None


@enrutador.post("/movimiento-patrimonial", status_code=status.HTTP_201_CREATED)
def registrar_movimiento_patrimonial(
    datos: MovimientoPatrimonialEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra aportes de capital (3.1.01) o repartición de ganancias/dividendos (3.2.01) con movimiento real en Tesorería."""
    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_pago_id, InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento financiero no encontrado.")

    fecha_op = datos.fecha or obtener_fecha_hoy()
    tasa = _tasa_bcv_hoy(bd)
    es_bs = inst.moneda == MonedaInstrumento.BS.value
    monto_orig = _q2(datos.monto_usd * tasa) if es_bs else _q2(datos.monto_usd)
    es_aporte = datos.tipo == "APORTE_CAPITAL"

    pago = Pago(
        venta_id=None,
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.INGRESO.value if es_aporte else TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.TESORERIA.value,
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa if es_bs else Decimal("0"),
        tasa_usdt_dia=Decimal("0"),
        usd_nominal=_q2(datos.monto_usd),
        usd_real=_q2(datos.monto_usd),
        cubre_promo_usd=Decimal("0"),
        referencia=datos.referencia.strip() or datos.tipo,
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        conciliado=False,
        anulado=False,
        categoria="Aporte de Capital" if es_aporte else "Repartición de Ganancias",
        origen_tipo=datos.tipo,
        origen_id=0,
        nota=datos.descripcion.strip() or f"{datos.tipo} · {datos.socio_nombre}",
    )
    bd.add(pago)
    bd.flush()

    desc_asiento = datos.descripcion.strip() or (
        f"Aporte de Capital Social ({datos.socio_nombre or 'Socios'})"
        if es_aporte
        else f"Repartición de Ganancias / Dividendos ({datos.socio_nombre or 'Socios'})"
    )
    lineas = (
        [
            {"cuenta_codigo": "1.1.01", "debe_usd": datos.monto_usd, "haber_usd": 0, "nota": f"Ingreso a {inst.nombre}"},
            {"cuenta_codigo": "3.1.01", "debe_usd": 0, "haber_usd": datos.monto_usd, "nota": datos.socio_nombre or "Capital Social"},
        ]
        if es_aporte
        else [
            {"cuenta_codigo": "3.2.01", "debe_usd": datos.monto_usd, "haber_usd": 0, "nota": f"Dividendo {datos.socio_nombre or 'Socios'}"},
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": datos.monto_usd, "nota": f"Egreso de {inst.nombre}"},
        ]
    )
    asiento = crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_op,
        descripcion=desc_asiento,
        origen_tipo=datos.tipo,
        origen_id=pago.id,
        lineas=lineas,
    )
    bd.commit()
    return {
        "pago_id": pago.id,
        "asiento_id": asiento.id,
        "tipo": datos.tipo,
        "monto_usd": _r2(datos.monto_usd),
        "instrumento": inst.nombre,
    }


@enrutador.get("/rentabilidad-ventas")
def obtener_rentabilidad_real_ventas(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Calcula la rentabilidad real por venta descontando costo base, flete, preparación y comisión."""
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    ventas = (
        bd.query(Venta)
        .options(
            joinedload(Venta.sucursal),
            joinedload(Venta.asesor),
            joinedload(Venta.detalles).joinedload(VentaDetalle.equipo),
        )
        .filter(
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
        .order_by(Venta.fecha.desc(), Venta.id.desc())
        .all()
    )

    filas: list[dict[str, Any]] = []
    tot_ventas = Decimal("0")
    tot_costos = Decimal("0")
    tot_comisiones = Decimal("0")
    tot_cargos_cashea = Decimal("0")
    tot_utilidad = Decimal("0")

    for v in ventas:
        precio_v = Decimal(v.total_promo_usd or 0)
        costo_base = Decimal("0")
        costo_flete = Decimal("0")
        costo_prep = Decimal("0")
        for d in v.detalles:
            if d.equipo is not None:
                costo_base += Decimal(d.equipo.costo_compra_usd or 0)
                costo_flete += Decimal(d.equipo.costo_flete_usd or 0)
                costo_prep += Decimal(d.equipo.costo_taller_usd or 0)
            else:
                costo_base += Decimal(d.costo_total_snapshot_usd or 0)

        costo_total = costo_base + costo_flete + costo_prep
        pct_com = Decimal("0")
        if v.asesor is not None:
            if v.asesor.rol == RolUsuario.ASESORA.value:
                pct_com = Decimal("0.01")
            elif v.origen_venta == OrigenVenta.LEAD.value:
                pct_com = Decimal("0.08")
            elif v.asesor.rol in (RolUsuario.ENCARGADO_TIENDA.value, RolUsuario.LIDER.value):
                pct_com = Decimal("0.05")
        com_usd = _q2(precio_v * pct_com)
        cargos_cashea = Decimal(getattr(v, "cashea_total_cargos_usd", 0) or 0)
        utilidad = precio_v - costo_total - com_usd - cargos_cashea
        margen = _q2((utilidad / precio_v) * Decimal("100")) if precio_v > 0 else Decimal("0")

        tot_ventas += precio_v
        tot_costos += costo_total
        tot_comisiones += com_usd
        tot_cargos_cashea += cargos_cashea
        tot_utilidad += utilidad

        filas.append(
            {
                "venta_id": v.id,
                "numero_venta": v.numero_venta,
                "fecha": v.fecha.isoformat(),
                "sucursal": v.sucursal.nombre if v.sucursal else "",
                "asesor": v.asesor.nombre if v.asesor else "Tienda",
                "origen_venta": v.origen_venta,
                "es_cashea": bool(getattr(v, "es_cashea", False)),
                "precio_venta_usd": _r2(precio_v),
                "costo_base_usd": _r2(costo_base),
                "costo_flete_usd": _r2(costo_flete),
                "costo_preparacion_usd": _r2(costo_prep),
                "costo_total_real_usd": _r2(costo_total),
                "comision_usd": _r2(com_usd),
                "cashea_total_cargos_usd": _r2(cargos_cashea),
                "utilidad_neta_usd": _r2(utilidad),
                "margen_neto_pct": float(margen),
            }
        )

    return {
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "resumen": {
            "total_ventas_usd": _r2(tot_ventas),
            "total_costos_reales_usd": _r2(tot_costos),
            "total_comisiones_usd": _r2(tot_comisiones),
            "total_cargos_cashea_usd": _r2(tot_cargos_cashea),
            "utilidad_neta_total_usd": _r2(tot_utilidad),
            "margen_neto_promedio_pct": float(
                _q2((tot_utilidad / tot_ventas) * Decimal("100")) if tot_ventas > 0 else Decimal("0")
            ),
        },
        "ventas": filas,
    }


# ---------------- 8. Balance General Export (Excel / PDF) ----------------

@enrutador.get("/balance-general/export")
def exportar_balance_general(
    formato: str = Query(default="xlsx", pattern="^(xlsx|pdf)$"),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Any:
    import io
    from fastapi.responses import Response, StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    from app.rutas.administracion import dibujar_encabezado_y_marca_agua

    bal = obtener_balance_general(usuario, bd)

    if formato == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Balance General"
        ws.append(["MEGALAPTOP C.A. — BALANCE GENERAL", f"Corte: {bal['fecha_corte']}", ""])
        ws.append(["Sección / Código", "Cuenta", "Saldo (USD)"])
        fill_hdr = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
        for cell in ws[2]:
            cell.fill = fill_hdr
            cell.font = Font(bold=True, color="FFFFFF")
            cell.alignment = Alignment(horizontal="center")

        for seccion, bloque in [
            ("ACTIVOS", bal["activos"]),
            ("PASIVOS", bal["pasivos"]),
            ("PATRIMONIO", bal["patrimonio"]),
        ]:
            ws.append([seccion, f"TOTAL {seccion}", bloque["total_usd"]])
            for d in bloque["detalle"]:
                ws.append([d["codigo"], d["nombre"], d["saldo_usd"]])
        ws.append(["CUADRE", "Diferencia Ecuación Contable", bal["diferencia_cuadre_usd"]])

        for col in ws.columns:
            max_len = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 48)
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return StreamingResponse(
            buf,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="balance_general_megalaptop_{bal["fecha_corte"]}.xlsx"'},
        )

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua(
        c,
        "BALANCE GENERAL",
        f"Fecha de corte: {bal['fecha_corte']} · Ecuación cuadrada: {'SÍ' if bal['ecuacion_cuadrada'] else 'NO'}",
    )
    for seccion, bloque in [
        ("ACTIVOS", bal["activos"]),
        ("PASIVOS", bal["pasivos"]),
        ("PATRIMONIO", bal["patrimonio"]),
    ]:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(45, y, f"{seccion}")
        c.drawRightString(555, y, f"$ {bloque['total_usd']:,.2f}")
        y -= 18
        c.setFont("Helvetica", 9.5)
        for d in bloque["detalle"]:
            if y < 70:
                c.showPage()
                y = 740
                c.setFont("Helvetica", 9.5)
            c.drawString(58, y, f"{d['codigo']}  {d['nombre']}")
            c.drawRightString(555, y, f"$ {d['saldo_usd']:,.2f}")
            y -= 15
        y -= 8
    c.setFont("Helvetica-Bold", 10)
    c.drawString(45, y, "Diferencia de Cuadre (Activos - Pasivos - Patrimonio)")
    c.drawRightString(555, y, f"$ {bal['diferencia_cuadre_usd']:,.2f}")
    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="balance_general_megalaptop_{bal["fecha_corte"]}.pdf"'},
    )


# ---------------- 9. Socios y Reparto de Utilidades ----------------

class SocioEntrada(BaseModel):
    nombre: str = Field(min_length=2, max_length=160)
    porcentaje_participacion: Decimal = Field(gt=0, le=100)
    activo: bool = True


class RepartoUtilidadEntrada(BaseModel):
    periodo_mes: str = Field(pattern=r"^\d{4}-\d{2}$")
    monto_distribuido_usd: Decimal = Field(gt=0)
    utilidad_neta_base_usd: Decimal | None = Field(default=None, ge=0)
    instrumento_id: int
    fecha_pago: date | None = None
    referencia_base: str = Field(default="", max_length=100)
    notas: str = Field(default="", max_length=300)


def _serializar_reparto(r: Any) -> dict[str, Any]:
    return {
        "id": r.id,
        "periodo_mes": r.periodo_mes,
        "utilidad_neta_base_usd": _r2(r.utilidad_neta_base_usd),
        "monto_distribuido_usd": _r2(r.monto_distribuido_usd),
        "fecha_pago": r.fecha_pago.isoformat(),
        "instrumento_id": r.instrumento_id,
        "instrumento": r.instrumento.nombre if r.instrumento else "",
        "pago_egreso_id": r.pago_egreso_id,
        "notas": r.notas,
        "creado_por": r.creado_por.nombre if r.creado_por else "",
        "detalles": [
            {
                "id": d.id,
                "socio_id": d.socio_id,
                "socio_nombre": d.socio.nombre if d.socio else "",
                "porcentaje_aplicado": float(d.porcentaje_aplicado),
                "monto_usd": _r2(d.monto_usd),
                "referencia": d.referencia,
            }
            for d in r.detalles
        ],
    }


@enrutador.get("/socios")
def listar_socios(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    from app.modelos_contabilidad import Socio

    filas = bd.query(Socio).order_by(Socio.id.asc()).all()
    return [
        {
            "id": s.id,
            "nombre": s.nombre,
            "porcentaje_participacion": float(s.porcentaje_participacion),
            "activo": s.activo,
        }
        for s in filas
    ]


@enrutador.post("/socios", status_code=status.HTTP_201_CREATED)
def crear_socio(
    datos: SocioEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    from app.modelos_contabilidad import Socio

    total_actual = sum(
        (Decimal(s.porcentaje_participacion) for s in bd.query(Socio).filter(Socio.activo.is_(True)).all()),
        Decimal("0.00"),
    )
    if datos.activo and (total_actual + datos.porcentaje_participacion) > Decimal("100.00"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La suma de participación de socios activos excedería el 100% (actual: {float(total_actual):.2f}%).",
        )
    socio = Socio(
        nombre=datos.nombre.strip(),
        porcentaje_participacion=_q2(datos.porcentaje_participacion),
        activo=datos.activo,
    )
    bd.add(socio)
    bd.flush()
    registrar_auditoria(bd, usuario_actual, "UTILIDADES", "CREAR_SOCIO", socio.id, datos_nuevos={"nombre": socio.nombre, "porcentaje": float(socio.porcentaje_participacion)})
    bd.commit()
    return {
        "id": socio.id,
        "nombre": socio.nombre,
        "porcentaje_participacion": float(socio.porcentaje_participacion),
        "activo": socio.activo,
    }


@enrutador.put("/socios/{socio_id}")
def actualizar_socio(
    socio_id: int,
    datos: SocioEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    from app.modelos_contabilidad import Socio

    socio = bd.query(Socio).filter(Socio.id == socio_id).first()
    if socio is None:
        raise HTTPException(status_code=404, detail="Socio no encontrado.")
    otros = sum(
        (Decimal(s.porcentaje_participacion) for s in bd.query(Socio).filter(Socio.activo.is_(True), Socio.id != socio_id).all()),
        Decimal("0.00"),
    )
    if datos.activo and (otros + datos.porcentaje_participacion) > Decimal("100.00"):
        raise HTTPException(
            status_code=400,
            detail=f"La suma de participación de socios activos excedería el 100% (otros: {float(otros):.2f}%).",
        )
    socio.nombre = datos.nombre.strip()
    socio.porcentaje_participacion = _q2(datos.porcentaje_participacion)
    socio.activo = datos.activo
    registrar_auditoria(bd, usuario_actual, "UTILIDADES", "ACTUALIZAR_SOCIO", socio.id, datos_nuevos={"nombre": socio.nombre, "porcentaje": float(socio.porcentaje_participacion), "activo": socio.activo})
    bd.commit()
    return {
        "id": socio.id,
        "nombre": socio.nombre,
        "porcentaje_participacion": float(socio.porcentaje_participacion),
        "activo": socio.activo,
    }


@enrutador.get("/utilidades/simular")
def simular_reparto_utilidades(
    periodo_mes: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    monto_distribuir_usd: Decimal | None = Query(default=None, ge=0),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    import calendar
    from app.modelos_contabilidad import Socio

    hoy = obtener_fecha_hoy()
    mes_str = periodo_mes or f"{hoy.year:04d}-{hoy.month:02d}"
    anio_n, mes_n = int(mes_str.split("-")[0]), int(mes_str.split("-")[1])
    ultimo_dia = calendar.monthrange(anio_n, mes_n)[1]
    er = obtener_estado_resultados_contable(date(anio_n, mes_n, 1), date(anio_n, mes_n, ultimo_dia), usuario, bd)
    utilidad_disp = max(Decimal("0.00"), Decimal(str(er.get("utilidad_neta_usd", 0))))
    base_reparto = _q2(monto_distribuir_usd) if monto_distribuir_usd is not None else utilidad_disp
    socios = bd.query(Socio).filter(Socio.activo.is_(True)).order_by(Socio.id.asc()).all()
    distribucion = [
        {
            "socio_id": s.id,
            "socio_nombre": s.nombre,
            "porcentaje_participacion": float(s.porcentaje_participacion),
            "monto_usd": _r2(_q2(base_reparto * Decimal(s.porcentaje_participacion) / Decimal("100"))),
        }
        for s in socios
    ]
    return {
        "periodo_mes": mes_str,
        "utilidad_neta_mes_usd": _r2(utilidad_disp),
        "monto_a_distribuir_usd": _r2(base_reparto),
        "porcentaje_total_socios": float(sum((Decimal(s.porcentaje_participacion) for s in socios), Decimal("0"))),
        "distribucion": distribucion,
    }


@enrutador.get("/utilidades/repartos")
def listar_repartos_utilidades(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    from app.modelos_contabilidad import RepartoUtilidad, RepartoUtilidadDetalle

    repartos = (
        bd.query(RepartoUtilidad)
        .options(
            joinedload(RepartoUtilidad.instrumento),
            joinedload(RepartoUtilidad.creado_por),
            joinedload(RepartoUtilidad.detalles).joinedload(RepartoUtilidadDetalle.socio),
        )
        .order_by(RepartoUtilidad.id.desc())
        .all()
    )
    return [_serializar_reparto(r) for r in repartos]


@enrutador.post("/utilidades/repartos", status_code=status.HTTP_201_CREATED)
def registrar_reparto_utilidades(
    datos: RepartoUtilidadEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    import calendar
    from app.modelos_contabilidad import RepartoUtilidad, RepartoUtilidadDetalle, Socio

    socios = bd.query(Socio).filter(Socio.activo.is_(True)).order_by(Socio.id.asc()).all()
    if not socios:
        raise HTTPException(status_code=400, detail="Debes registrar al menos un socio activo antes de distribuir utilidades.")
    from app.servicios.tesoreria_guard import exigir_instrumento_liquido

    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == datos.instrumento_id).first()
    exigir_instrumento_liquido(inst, "reparto de utilidades")

    fecha_op = datos.fecha_pago or obtener_fecha_hoy()
    anio_n, mes_n = int(datos.periodo_mes.split("-")[0]), int(datos.periodo_mes.split("-")[1])
    ultimo_dia = calendar.monthrange(anio_n, mes_n)[1]
    er = obtener_estado_resultados_contable(date(anio_n, mes_n, 1), date(anio_n, mes_n, ultimo_dia), usuario_actual, bd)
    utilidad_base = (
        _q2(datos.utilidad_neta_base_usd)
        if datos.utilidad_neta_base_usd is not None
        else max(Decimal("0.00"), Decimal(str(er.get("utilidad_neta_usd", 0))))
    )

    detalles_calc: list[tuple[Socio, Decimal]] = []
    total_repartido = Decimal("0.00")
    for s in socios:
        monto_s = _q2(datos.monto_distribuido_usd * Decimal(s.porcentaje_participacion) / Decimal("100"))
        if monto_s > Decimal("0.00"):
            detalles_calc.append((s, monto_s))
            total_repartido += monto_s
    if total_repartido <= Decimal("0.00"):
        raise HTTPException(status_code=400, detail="El monto calculado a distribuir entre los socios debe ser mayor que 0.")

    tasa = _tasa_bcv_hoy(bd)
    monto_orig = _q2(total_repartido * tasa) if inst.moneda == MonedaInstrumento.BS.value else total_repartido
    ref_base = datos.referencia_base.strip() or f"DIV-{datos.periodo_mes}"
    pago = Pago(
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.TESORERIA.value,
        monto_moneda_origen=monto_orig,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa,
        tasa_usdt_dia=tasa,
        usd_nominal=total_repartido,
        usd_real=total_repartido,
        cubre_promo_usd=Decimal("0"),
        referencia=ref_base,
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario_actual.id,
        anulado=False,
        categoria="Reparto de Utilidades",
        origen_tipo="REPARTO_UTILIDADES",
        nota=f"Reparto de utilidades {datos.periodo_mes}. {datos.notas.strip()}".strip(),
    )
    bd.add(pago)
    bd.flush()

    reparto = RepartoUtilidad(
        periodo_mes=datos.periodo_mes,
        utilidad_neta_base_usd=utilidad_base,
        monto_distribuido_usd=total_repartido,
        fecha_pago=fecha_op,
        instrumento_id=inst.id,
        pago_egreso_id=pago.id,
        notas=datos.notas.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(reparto)
    bd.flush()
    pago.origen_id = reparto.id

    for idx, (s, monto_s) in enumerate(detalles_calc, start=1):
        bd.add(
            RepartoUtilidadDetalle(
                reparto_id=reparto.id,
                socio_id=s.id,
                porcentaje_aplicado=s.porcentaje_participacion,
                monto_usd=monto_s,
                referencia=f"{ref_base}-S{idx}",
            )
        )

    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_op,
        descripcion=f"Distribución de utilidades a socios ({datos.periodo_mes})",
        origen_tipo="REPARTO_UTILIDADES",
        origen_id=reparto.id,
        lineas=[
            {"cuenta_codigo": "3.2.01", "debe_usd": total_repartido, "haber_usd": Decimal("0"), "nota": f"Reparto utilidades {datos.periodo_mes}"},
            {"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": total_repartido, "nota": f"Egreso {inst.nombre} ({ref_base})"},
        ],
    )
    registrar_auditoria(bd, usuario_actual, "UTILIDADES", "REGISTRAR_REPARTO", reparto.id, datos_nuevos={"periodo_mes": datos.periodo_mes, "monto_usd": _r2(total_repartido)})
    bd.commit()

    rep_full = (
        bd.query(RepartoUtilidad)
        .options(
            joinedload(RepartoUtilidad.instrumento),
            joinedload(RepartoUtilidad.creado_por),
            joinedload(RepartoUtilidad.detalles).joinedload(RepartoUtilidadDetalle.socio),
        )
        .filter(RepartoUtilidad.id == reparto.id)
        .first()
    )
    return _serializar_reparto(rep_full)


@enrutador.get("/utilidades/repartos/{reparto_id}/pdf")
def descargar_pdf_reparto_utilidades(
    reparto_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Any:
    import io
    from fastapi.responses import Response
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from app.modelos_contabilidad import RepartoUtilidad, RepartoUtilidadDetalle

    rep = (
        bd.query(RepartoUtilidad)
        .options(
            joinedload(RepartoUtilidad.instrumento),
            joinedload(RepartoUtilidad.creado_por),
            joinedload(RepartoUtilidad.detalles).joinedload(RepartoUtilidadDetalle.socio),
        )
        .filter(RepartoUtilidad.id == reparto_id)
        .first()
    )
    if rep is None:
        raise HTTPException(status_code=404, detail="Reparto de utilidades no encontrado.")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm)
    base = getSampleStyleSheet()
    st_sub = ParagraphStyle("MLRepSub", parent=base["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=4)
    st_tit = ParagraphStyle("MLRepTit", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=colors.HexColor("#152652"), spaceAfter=8)

    elementos: list[Any] = [
        Paragraph("MEGALAPTOP C.A. · Comprobante Oficial de Reparto de Utilidades", st_sub),
        Paragraph(f"Acta de Reparto de Utilidades #{rep.id}", st_tit),
        Paragraph(
            f"Período: {rep.periodo_mes} · Fecha de pago: {rep.fecha_pago.isoformat()} · "
            f"Instrumento: {rep.instrumento.nombre if rep.instrumento else 'N/D'}",
            st_sub,
        ),
        Paragraph(
            f"Utilidad Neta Base: ${float(rep.utilidad_neta_base_usd):,.2f} USD · "
            f"Total Distribuido: ${float(rep.monto_distribuido_usd):,.2f} USD",
            st_sub,
        ),
        Spacer(1, 0.3 * cm),
    ]
    filas = [["Socio / Accionista", "% Participación", "Referencia", "Monto (USD)"]]
    for d in rep.detalles:
        filas.append([
            d.socio.nombre if d.socio else f"Socio #{d.socio_id}",
            f"{float(d.porcentaje_aplicado):.2f}%",
            d.referencia,
            f"${float(d.monto_usd):,.2f}",
        ])
    filas.append(["TOTAL DISTRIBUIDO", "", "", f"${float(rep.monto_distribuido_usd):,.2f}"])

    tabla = Table(filas, colWidths=[6.8 * cm, 3.2 * cm, 4.2 * cm, 3.6 * cm])
    tabla.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#152652")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#1F3673")),
            ("TEXTCOLOR", (0, -1), (-1, -1), colors.white),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("ALIGN", (1, 0), (1, -1), "RIGHT"),
            ("ALIGN", (3, 0), (3, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    elementos.append(tabla)
    doc.build(elementos)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="reparto_utilidades_megalaptop_{rep.periodo_mes}_{rep.id}.pdf"'},
    )
