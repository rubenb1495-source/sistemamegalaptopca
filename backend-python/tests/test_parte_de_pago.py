from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401
from app.base_datos import Base
from app.esquemas_finanzas import ItemVentaEntrada, PagoVentaEntrada, VentaCrearEntrada
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_contabilidad import AsientoContable, AsientoDetalle, PlanCuenta
from app.modelos_finanzas import (
    InstrumentoFinanciero,
    MonedaInstrumento,
    TipoPrecioInstrumento,
)
from app.modelos_logistica import Equipo, EstadoEquipo, Tercero, TipoTercero
from app.rutas.lider_comercial import _construir_cierre_diario_comercial
from app.rutas.logistica_avanzada import (
    IngresoInventarioCrearEntrada,
    ItemIngresoEntrada,
    PagoCompraIngresoEntrada,
    crear_ingreso_inventario,
)
from app.rutas.ventas import crear_venta
from app.semilla_contabilidad import ejecutar_semilla_contabilidad


@pytest.fixture()
def entorno_pdp():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    bd = SessionLocal()
    try:
        ejecutar_semilla_contabilidad(bd)

        suc = Sucursal(nombre="MegaLaptop Free Market")
        bd.add(suc)
        bd.flush()

        hoy = date(2026, 12, 13)
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("940.00"),
                tasa_usdt=Decimal("1090.00"),
                recargo_porcentaje=Decimal("30.00"),
            )
        )

        director = Usuario(
            nombre="Director Test",
            correo="dir@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.DIRECCION.value,
            activo=True,
        )
        asesor = Usuario(
            nombre="Asesor Test",
            correo="ase@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.ASESORA.value,
            sucursal_id=suc.id,
            comision_pasillo_pct=Decimal("1.00"),
            comision_leads_pct=Decimal("2.00"),
            activo=True,
        )
        bd.add_all([director, asesor])
        bd.flush()

        cliente = Tercero(
            nombre="Cliente Canje Test",
            tipo=TipoTercero.CLIENTE.value,
            documento="V-20111222",
            telefono="0414-0001111",
        )
        bd.add(cliente)
        bd.flush()

        inst_efec = InstrumentoFinanciero(
            nombre="Efectivo divisas Free Market",
            moneda=MonedaInstrumento.USD.value,
            tipo_precio=TipoPrecioInstrumento.PROMO.value,
            tipo_instrumento="Efectivo",
            es_liquido=True,
            activo_tesoreria=True,
            activo=True,
        )
        inst_pdp = InstrumentoFinanciero(
            nombre="Equipo como parte de pago",
            moneda=MonedaInstrumento.USD.value,
            tipo_precio=TipoPrecioInstrumento.PROMO.value,
            tipo_instrumento="Transitoria",
            cuenta_contable="Cuentas transitorias",
            es_liquido=False,
            activo_tesoreria=False,
            activo=True,
        )
        inst_cashea = InstrumentoFinanciero(
            nombre="Cashea · financiado",
            moneda=MonedaInstrumento.USD.value,
            tipo_precio=TipoPrecioInstrumento.REGULAR.value,
            tipo_instrumento="Cashea",
            es_liquido=False,
            activo_tesoreria=False,
            activo=True,
        )
        bd.add_all([inst_efec, inst_pdp, inst_cashea])
        bd.flush()

        eq1 = Equipo(
            serial="VTA-EQ-001",
            modelo="Dell Latitude 5420",
            configuracion="i5 16GB 512GB",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("200.00"),
            primer_costo_usd=Decimal("200.00"),
            costo_final_usd=Decimal("200.00"),
            precio_promo_usd=Decimal("350.00"),
        )
        eq2 = Equipo(
            serial="VTA-EQ-002",
            modelo="HP EliteBook 840",
            configuracion="i7 16GB 512GB",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("200.00"),
            primer_costo_usd=Decimal("200.00"),
            costo_final_usd=Decimal("200.00"),
            precio_promo_usd=Decimal("269.23"),  # * 1.30 = 350.00 regular
        )
        bd.add_all([eq1, eq2])
        bd.commit()

        yield {
            "bd": bd,
            "hoy": hoy,
            "suc": suc,
            "director": director,
            "asesor": asesor,
            "cliente": cliente,
            "inst_efec": inst_efec,
            "inst_pdp": inst_pdp,
            "inst_cashea": inst_cashea,
            "eq1": eq1,
            "eq2": eq2,
        }
    finally:
        bd.close()


def test_pago_compra_con_parte_de_pago_rechazado_400(entorno_pdp):
    bd = entorno_pdp["bd"]
    director = entorno_pdp["director"]
    inst_pdp = entorno_pdp["inst_pdp"]
    suc = entorno_pdp["suc"]

    with pytest.raises(HTTPException) as exc:
        crear_ingreso_inventario(
            datos=IngresoInventarioCrearEntrada(
                tipo_ingreso="COMPRA_NACIONAL",
                proveedor_nombre="Proveedor Test",
                almacen_destino_id=suc.id,
                items=[
                    ItemIngresoEntrada(
                        tipo_item="EQUIPO",
                        serial="CMP-BLOQ-001",
                        modelo="Lenovo T490",
                        descripcion="Lenovo T490",
                        cantidad=1,
                        costo_unitario_usd=Decimal("150.00"),
                    )
                ],
                pagos_compra=[
                    PagoCompraIngresoEntrada(
                        tipo="CONTADO",
                        monto_usd=Decimal("150.00"),
                        instrumento_id=inst_pdp.id,
                    )
                ],
            ),
            usuario_actual=director,
            bd=bd,
        )
    assert exc.value.status_code == 400


def test_venta_contado_con_parte_de_pago_asiento_costos_y_cierre_comercial(entorno_pdp):
    bd = entorno_pdp["bd"]
    director = entorno_pdp["director"]
    asesor = entorno_pdp["asesor"]
    suc = entorno_pdp["suc"]
    cliente = entorno_pdp["cliente"]
    eq1 = entorno_pdp["eq1"]
    inst_efec = entorno_pdp["inst_efec"]
    inst_pdp = entorno_pdp["inst_pdp"]

    res = crear_venta(
        datos=VentaCrearEntrada(
            sucursal_id=suc.id,
            fecha=entorno_pdp["hoy"],
            cliente_id=cliente.id,
            asesor_id=asesor.id,
            sin_cargador=True,
            items=[ItemVentaEntrada(equipo_id=eq1.id, cantidad=1)],
            pagos=[
                PagoVentaEntrada(
                    instrumento_id=inst_efec.id,
                    monto_moneda_origen=Decimal("250.00"),
                ),
                PagoVentaEntrada(
                    instrumento_id=inst_pdp.id,
                    monto_moneda_origen=Decimal("100.00"),
                    parte_pago_marca="Dell",
                    parte_pago_modelo="Latitude 5400",
                    parte_pago_serial="CANJE-SN-001",
                    parte_pago_trae_cargador=True,
                    parte_pago_observaciones="Carcasa con leve desgaste",
                ),
            ],
        ),
        usuario_actual=director,
        bd=bd,
    )

    # 1. Equipo recibido en POR_PREPARAR con marca, modelo, serial, cargador y 3 costos = 100
    eq_pp = bd.query(Equipo).filter(Equipo.serial == "CANJE-SN-001").first()
    assert eq_pp is not None
    assert eq_pp.estado == EstadoEquipo.POR_PREPARAR.value
    assert eq_pp.marca == "Dell"
    assert eq_pp.modelo == "Latitude 5400"
    assert eq_pp.trae_cargador is True
    assert Decimal(eq_pp.costo_compra_usd) == Decimal("100.00")
    assert Decimal(eq_pp.primer_costo_usd) == Decimal("100.00")
    assert Decimal(eq_pp.costo_final_usd) == Decimal("100.00")
    assert "Carcasa con leve desgaste" in eq_pp.nota

    # 2. Asiento contable: Debe 1.1.01 = 250, Debe 1.1.04 = 100, Haber 4.1.01 = 350, cuadrado
    asiento = (
        bd.query(AsientoContable)
        .filter(AsientoContable.origen_id == str(res["id"]))
        .first()
    )
    assert asiento is not None
    detalles = (
        bd.query(AsientoDetalle, PlanCuenta.codigo)
        .join(PlanCuenta, PlanCuenta.id == AsientoDetalle.cuenta_contable_id)
        .filter(AsientoDetalle.asiento_id == asiento.id)
        .all()
    )
    debe_por_cta: dict[str, Decimal] = {}
    haber_por_cta: dict[str, Decimal] = {}
    for det, cod in detalles:
        debe_por_cta[cod] = debe_por_cta.get(cod, Decimal("0")) + Decimal(det.debe_usd)
        haber_por_cta[cod] = haber_por_cta.get(cod, Decimal("0")) + Decimal(det.haber_usd)

    assert debe_por_cta.get("1.1.01") == Decimal("250.00")
    assert debe_por_cta.get("1.1.04") == Decimal("100.00")
    assert haber_por_cta.get("4.1.01") == Decimal("350.00")
    assert sum(debe_por_cta.values()) == sum(haber_por_cta.values())

    # 3. Cierre Diario Comercial: Equipo como parte de pago separado de por_metodo_pago
    cierre = _construir_cierre_diario_comercial(bd, entorno_pdp["hoy"], suc.id, None)
    assert "Equipo como parte de pago" not in cierre["totales"]["por_metodo_pago"]
    assert cierre["totales"]["por_metodo_pago"].get("Efectivo divisas Free Market") == 250.0
    assert cierre["totales"]["canjes_parte_pago_usd"] == 100.0
    assert "Canjes / No Líquidos" in cierre["texto_whatsapp"]


def test_venta_mixta_cashea_con_parte_de_pago_asiento_cuadrado(entorno_pdp):
    bd = entorno_pdp["bd"]
    director = entorno_pdp["director"]
    asesor = entorno_pdp["asesor"]
    suc = entorno_pdp["suc"]
    cliente = entorno_pdp["cliente"]
    eq2 = entorno_pdp["eq2"]
    inst_efec = entorno_pdp["inst_efec"]
    inst_pdp = entorno_pdp["inst_pdp"]
    inst_cashea = entorno_pdp["inst_cashea"]

    res = crear_venta(
        datos=VentaCrearEntrada(
            sucursal_id=suc.id,
            fecha=entorno_pdp["hoy"],
            cliente_id=cliente.id,
            asesor_id=asesor.id,
            numero_orden_cashea="CASHEA-PDP-999",
            sin_cargador=True,
            items=[ItemVentaEntrada(equipo_id=eq2.id, cantidad=1)],
            pagos=[
                PagoVentaEntrada(
                    instrumento_id=inst_cashea.id,
                    monto_moneda_origen=Decimal("150.00"),
                    referencia="CASHEA-PDP-999",
                ),
                PagoVentaEntrada(
                    instrumento_id=inst_efec.id,
                    monto_moneda_origen=Decimal("100.00"),
                ),
                PagoVentaEntrada(
                    instrumento_id=inst_pdp.id,
                    monto_moneda_origen=Decimal("100.00"),
                    parte_pago_marca="HP",
                    parte_pago_modelo="ProBook 440",
                    parte_pago_serial="CANJE-MIX-002",
                    parte_pago_trae_cargador=False,
                ),
            ],
        ),
        usuario_actual=director,
        bd=bd,
    )

    asiento = (
        bd.query(AsientoContable)
        .filter(AsientoContable.origen_id == str(res["id"]))
        .first()
    )
    assert asiento is not None
    detalles = (
        bd.query(AsientoDetalle, PlanCuenta.codigo)
        .join(PlanCuenta, PlanCuenta.id == AsientoDetalle.cuenta_contable_id)
        .filter(AsientoDetalle.asiento_id == asiento.id)
        .all()
    )
    debe_por_cta: dict[str, Decimal] = {}
    haber_por_cta: dict[str, Decimal] = {}
    for det, cod in detalles:
        debe_por_cta[cod] = debe_por_cta.get(cod, Decimal("0")) + Decimal(det.debe_usd)
        haber_por_cta[cod] = haber_por_cta.get(cod, Decimal("0")) + Decimal(det.haber_usd)

    assert debe_por_cta.get("1.1.02.02") == Decimal("150.00")
    assert debe_por_cta.get("1.1.01") == Decimal("100.00")
    assert debe_por_cta.get("1.1.04") == Decimal("100.00")
    assert haber_por_cta.get("4.1.01") == Decimal("350.00")
    assert sum(debe_por_cta.values()) == sum(haber_por_cta.values())
