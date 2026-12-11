from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TasaDiaria, TipoArticulo, Usuario
from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento
from app.modelos_logistica import Equipo, EstadoEquipo, Tercero, TipoTercero
from app.seguridad import crear_token_acceso


@pytest.fixture()
def entorno_ventas_wa():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Sesion = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def _override_bd():
        bd = Sesion()
        try:
            yield bd
        finally:
            bd.close()

    app.dependency_overrides[obtener_bd] = _override_bd

    bd = Sesion()
    suc = Sucursal(nombre="MegaLaptop Free Market")
    bd.add(suc)
    bd.flush()

    admin = Usuario(
        nombre="Admin Ventas",
        correo="admin.wa@megalaptop.com",
        clave_hash="scrypt$test$test",
        rol=RolUsuario.DIRECCION.value,
        activo=True,
        sucursal_id=suc.id,
    )
    bd.add(admin)
    bd.flush()

    hoy = date.today()
    bd.add(
        TasaDiaria(
            fecha=hoy,
            tasa_bcv=Decimal("50.00"),
            tasa_usdt=Decimal("60.00"),
            recargo_porcentaje=Decimal("20.00"),
        )
    )

    inst_usd = InstrumentoFinanciero(
        nombre="Efectivo divisas Free Market",
        moneda=MonedaInstrumento.USD.value,
        tipo_precio="PROMO",
        es_liquido=True,
        activo_tesoreria=True,
        activo=True,
    )
    inst_cashea = InstrumentoFinanciero(
        nombre="Cashea · financiado",
        moneda=MonedaInstrumento.USD.value,
        tipo_precio="REGULAR",
        liquida_en_bs=True,
        es_liquido=False,
        activo_tesoreria=False,
        activo=True,
    )
    bd.add_all([inst_usd, inst_cashea])
    bd.flush()

    cli = Tercero(nombre="Cliente Prueba WA", tipo=TipoTercero.CLIENTE.value, activo=True)
    bd.add(cli)
    bd.flush()

    eq1 = Equipo(
        serial="SN-WA-CASHEA-01",
        modelo="Dell Latitude 5420",
        configuracion="16GB / 512GB",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("180.00"),
        precio_promo_usd=Decimal("300.00"),
    )
    eq2 = Equipo(
        serial="SN-WA-DESC-02",
        modelo="Lenovo ThinkPad T14",
        configuracion="8GB / 256GB",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("170.00"),
        precio_promo_usd=Decimal("250.00"),
    )
    bd.add_all([eq1, eq2])
    bd.flush()

    datos = {
        "suc_id": suc.id,
        "cli_id": cli.id,
        "inst_usd_id": inst_usd.id,
        "inst_cashea_id": inst_cashea.id,
        "eq1_id": eq1.id,
        "eq2_id": eq2.id,
        "token": crear_token_acceso(admin),
    }
    bd.commit()
    bd.close()

    cliente = TestClient(app)
    headers = {"Authorization": f"Bearer {datos['token']}"}
    yield {**datos, "cliente": cliente, "headers": headers}
    app.dependency_overrides.clear()


def test_venta_cashea_sin_descuento_y_venta_con_descuento_autorizado(entorno_ventas_wa):
    cliente = entorno_ventas_wa["cliente"]
    headers = entorno_ventas_wa["headers"]

    # Caso 1: Venta con Cashea sin descuento (Promo $300 -> Regular $360 con 20% recargo; Inicial 40% = $144, Financiado $216 = Bs 10,800)
    r_cashea = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": entorno_ventas_wa["suc_id"],
            "cliente_id": entorno_ventas_wa["cli_id"],
            "items": [{"equipo_id": entorno_ventas_wa["eq1_id"], "cantidad": 1}],
            "pagos": [
                {"instrumento_id": entorno_ventas_wa["inst_usd_id"], "monto_moneda_origen": 144.0, "referencia": "INI-01"},
                {"instrumento_id": entorno_ventas_wa["inst_cashea_id"], "monto_moneda_origen": 216.0, "referencia": "CSH-998877"},
            ],
            "numero_orden_cashea": "CSH-998877",
            "sin_cargador": True,
            "motivo_sin_cargador": "Prueba",
        },
    )
    assert r_cashea.status_code == 201, r_cashea.text
    vc = r_cashea.json()
    assert vc["es_cashea"] is True
    assert vc["numero_orden_cashea"] == "CSH-998877"
    assert vc["cashea_inicial_porcentaje"] == pytest.approx(40.0, abs=0.5)
    assert vc["cashea_base_cobrada"] == "REGULAR"
    assert vc["descuento_usd"] == 0.0
    assert vc["tasa_bcv_snapshot"] == 50.0
    assert vc["tasa_usdt_snapshot"] == 60.0

    # Caso 2A: Venta con descuento SIN autorizador -> debe bloquear con 422
    r_desc_err = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": entorno_ventas_wa["suc_id"],
            "cliente_id": entorno_ventas_wa["cli_id"],
            "items": [{"equipo_id": entorno_ventas_wa["eq2_id"], "cantidad": 1}],
            "pagos": [{"instrumento_id": entorno_ventas_wa["inst_usd_id"], "monto_moneda_origen": 250.0}],
            "descuento_usd": 20.0,
            "descuento_autorizado_por": "",
            "sin_cargador": True,
            "motivo_sin_cargador": "Prueba",
        },
    )
    assert r_desc_err.status_code == 422

    # Caso 2B: Venta con descuento CON autorizador -> 201 Created y retorna autorizador
    r_desc_ok = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": entorno_ventas_wa["suc_id"],
            "cliente_id": entorno_ventas_wa["cli_id"],
            "items": [{"equipo_id": entorno_ventas_wa["eq2_id"], "cantidad": 1}],
            "pagos": [{"instrumento_id": entorno_ventas_wa["inst_usd_id"], "monto_moneda_origen": 250.0}],
            "descuento_usd": 20.0,
            "descuento_autorizado_por": "Rubén Bonilla (Dirección)",
            "sin_cargador": True,
            "motivo_sin_cargador": "Prueba",
        },
    )
    assert r_desc_ok.status_code == 201, r_desc_ok.text
    vd = r_desc_ok.json()
    assert vd["descuento_usd"] == 20.0
    assert vd["descuento_porcentaje"] > 0
    assert vd["descuento_autorizado_por"] == "Rubén Bonilla (Dirección)"
