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
from app.modelos import (
    CatalogoArticulo,
    CatalogoPrecio,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_admin import PrestamoPersonal
from app.modelos_finanzas import (
    InstrumentoFinanciero,
    MonedaInstrumento,
)
from app.modelos_taller import CasoPostventa
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    def _override():
        bd = Sesion()
        try:
            yield bd
        finally:
            bd.close()

    app.dependency_overrides[obtener_bd] = _override
    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    ejecutar_semilla_contabilidad(bd)

    hoy = date.today()
    tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first()
    if tasa is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("50.00"),
                tasa_usdt=Decimal("60.00"),
                recargo_porcentaje=Decimal("30.00"),
            )
        )
        bd.commit()
    else:
        tasa.tasa_bcv = Decimal("50.00")
        tasa.tasa_usdt = Decimal("60.00")
        tasa.recargo_porcentaje = Decimal("30.00")
        bd.commit()

    cliente = TestClient(app)
    r_login = cliente.post(
        "/api/auth/login",
        json={"correo": "admin", "clave": "MegaLaptop2026!"},
    )
    assert r_login.status_code == 200, r_login.text
    token = r_login.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    yield cliente, headers, bd

    bd.close()
    app.dependency_overrides.clear()


def test_nomina_pago_rapido_prestamo_quincena_fifo_y_balance(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).first()
    inst_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .first()
    )
    assert suc is not None and inst_usd is not None

    emp = Usuario(
        nombre="Carlos Nómina Prueba",
        correo="carlos.nomina@megalaptop.com",
        usuario="carlos.nomina",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        cedula="V-20999888",
        salario_base_usd=Decimal("500.00"),
        activo=True,
    )
    bd.add(emp)
    bd.commit()
    bd.refresh(emp)

    # 1) Buscar por cédula
    r_pers = cliente.get(
        "/api/admin/nominas/personal-rapido?q=20999888",
        headers=headers,
    )
    assert r_pers.status_code == 200, r_pers.text
    lista = r_pers.json()
    assert len(lista) == 1
    assert lista[0]["quincena_sugerida_usd"] == 250.0
    assert lista[0]["saldo_prestamos_adelantos_usd"] == 0.0

    # 2) Otorgar préstamo de $100
    r_prest = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "PRESTAMO",
            "monto_usd": 100.0,
            "instrumento_id": inst_usd.id,
            "notas": "Préstamo médico",
        },
    )
    assert r_prest.status_code == 201, r_prest.text
    assert r_prest.json()["neto_desembolsado_usd"] == 100.0
    assert r_prest.json()["tipo_pago"] == "PRESTAMO"

    # 3) Pagar quincena de $250 con descuento parcial de $40 -> neto $210, deuda queda $60
    r_q1 = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "monto_usd": 250.0,
            "descuento_deuda_usd": 40.0,
            "instrumento_id": inst_usd.id,
            "notas": "1ra quincena",
        },
    )
    assert r_q1.status_code == 201, r_q1.text
    d1 = r_q1.json()
    assert d1["neto_desembolsado_usd"] == 210.0
    assert d1["descuento_deuda_usd"] == 40.0
    r_chk1 = cliente.get("/api/admin/nominas/personal-rapido?q=20999888", headers=headers)
    assert r_chk1.status_code == 200
    assert r_chk1.json()[0]["saldo_prestamos_adelantos_usd"] == 60.0

    # 4) Pagar segunda quincena descontando el resto ($60) -> deuda $0 y estado DESCONTADO
    r_q2 = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q2",
            "monto_usd": 250.0,
            "descuento_deuda_usd": 60.0,
            "instrumento_id": inst_usd.id,
            "notas": "2da quincena",
        },
    )
    assert r_q2.status_code == 201, r_q2.text
    r_chk2 = cliente.get("/api/admin/nominas/personal-rapido?q=20999888", headers=headers)
    assert r_chk2.status_code == 200
    assert r_chk2.json()[0]["saldo_prestamos_adelantos_usd"] == 0.0
    prest_db = bd.query(PrestamoPersonal).filter(PrestamoPersonal.usuario_id == emp.id).first()
    assert prest_db is not None and prest_db.estado == "PAGADO"

    # 5) Balance General cuadrado ($0.00)
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal.status_code == 200, r_bal.text
    assert r_bal.json()["diferencia_cuadre_usd"] == 0.0
    assert r_bal.json()["ecuacion_cuadrada"] is True


def test_vueltos_pm_selector_tasa_bcv_y_bs_exacto(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).first()
    inst_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .first()
    )
    inst_bs = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value)
        .first()
    )
    assert suc is not None and inst_usd is not None and inst_bs is not None

    tec = Usuario(
        nombre="Técnico Vuelto",
        correo="tec.vuelto@megalaptop.com",
        usuario="tec.vuelto",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add(tec)
    srv = CatalogoArticulo(
        sku="SRV-VUELTO-TEST",
        descripcion="Mantenimiento Express",
        tipo=TipoArticulo.SERVICIO.value,
        categoria="SERVICIO",
        activo=True,
    )
    bd.add(srv)
    bd.flush()
    bd.add(CatalogoPrecio(articulo_id=srv.id, precio_promo_usd=Decimal("80.00"), fecha_vigencia=date.today()))
    bd.commit()
    bd.refresh(tec)
    bd.refresh(srv)

    # Venta con vuelto Pago Móvil de $20 calculado a tasa BCV (50 Bs/$ = 1000 Bs)
    r_vta = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc.id,
            "tecnico_id": tec.id,
            "items": [{"articulo_id": srv.id, "cantidad": 1, "precio_pactado_usd": 80.0}],
            "pagos": [{"instrumento_id": inst_usd.id, "monto_moneda_origen": 100.0}],
            "vuelto_pago_movil": {
                "monto_usd": 20.0,
                "tipo_tasa": "BCV",
                "telefono_destino": "04141234567",
                "cedula_destino": "V-12345678",
                "banco_destino": "Banesco",
            },
        },
    )
    assert r_vta.status_code == 201, r_vta.text

    # Consultar panel de vueltos: debe traer tasa_bcv_hoy=50, tasa_usdt_hoy=60 y monto_bs=1000
    r_list = cliente.get("/api/administracion/vueltos?estado=PENDIENTE", headers=headers)
    assert r_list.status_code == 200, r_list.text
    data_list = r_list.json()
    assert data_list["tasa_bcv_hoy"] == 50.0
    assert data_list["tasa_usdt_hoy"] == 60.0
    assert len(data_list["items"]) >= 1
    vuelto = data_list["items"][0]
    assert vuelto["monto_bs"] == 1000.0
    assert vuelto["tasa_usdt_aplicada"] == 50.0

    # Pagar el vuelto sobrescribiendo con BS_EXACTO = 1150.00 Bs
    r_pagar = cliente.post(
        f"/api/administracion/vueltos/{vuelto['id']}/pagar",
        headers=headers,
        json={
            "instrumento_pago_id": inst_bs.id,
            "referencia_pago": "PM-998877",
            "tipo_tasa": "BS_EXACTO",
            "monto_bs_override": 1150.0,
        },
    )
    assert r_pagar.status_code == 200, r_pagar.text
    pagado = r_pagar.json()
    assert pagado["estado"] == "PAGADO"
    assert pagado["monto_bs"] == 1150.0

    r_bal = cliente.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal.status_code == 200
    assert r_bal.json()["diferencia_cuadre_usd"] == 0.0
    assert r_bal.json()["ecuacion_cuadrada"] is True


def test_cierre_diario_recibir_caja_excluido_y_precio_regular(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).first()
    insts_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .all()
    )
    inst_bs = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value)
        .first()
    )
    assert suc is not None and len(insts_usd) >= 2 and inst_bs is not None

    # 1) Trasladar $50 de caja tienda a caja admin
    r_tras = cliente.post(
        "/api/cierre-diario/recibir-caja",
        headers=headers,
        json={
            "sucursal_id": suc.id,
            "instrumento_origen_id": insts_usd[0].id,
            "instrumento_destino_id": insts_usd[1].id,
            "monto_origen": 50.0,
            "nota": "Entrega efectivo cierre",
        },
    )
    assert r_tras.status_code == 201, r_tras.text

    # 2) Venta pagada en Bs (Precio Regular)
    tec = Usuario(
        nombre="Técnico Cierre",
        correo="tec.cierre@megalaptop.com",
        usuario="tec.cierre",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add(tec)
    srv = CatalogoArticulo(
        sku="SRV-REG-CIERRE",
        descripcion="Instalación OS",
        tipo=TipoArticulo.SERVICIO.value,
        categoria="SERVICIO",
        activo=True,
    )
    bd.add(srv)
    bd.flush()
    bd.add(CatalogoPrecio(articulo_id=srv.id, precio_promo_usd=Decimal("50.00"), fecha_vigencia=date.today()))
    bd.commit()
    bd.refresh(tec)
    bd.refresh(srv)

    # 65 USD * 50 Bs/USD = 3250 Bs
    r_vta = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc.id,
            "tecnico_id": tec.id,
            "items": [{"articulo_id": srv.id, "cantidad": 1, "precio_pactado_usd": 50.0}],
            "pagos": [{"instrumento_id": inst_bs.id, "monto_moneda_origen": 3250.0}],
        },
    )
    assert r_vta.status_code == 201, r_vta.text

    # 3) Verificar Cierre Diario: TRASLADO_CAJA_ADMIN no infla recibido_por_instrumento y muestra ventas regulares
    r_cierre = cliente.get(f"/api/cierre-diario?sucursal_id={suc.id}", headers=headers)
    assert r_cierre.status_code == 200, r_cierre.text
    cierre = r_cierre.json()
    assert cierre["ventas_dia"]["cantidad_ventas_regular"] >= 1
    assert cierre["ventas_dia"]["total_ventas_regular_usd"] >= 65.0
    assert "Ventas a Precio Regular" in cierre["mensaje_whatsapp"]
    # El ingreso de $50 del traslado no debe figurar como ingreso de ventas en insts_usd[1]
    recibidos = cierre["recibido_por_instrumento"]
    assert recibidos.get(insts_usd[1].nombre, 0.0) == 0.0


def test_evita_doble_comision_st_cuando_caso_vinculado_a_venta(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).first()
    inst_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .first()
    )
    assert suc is not None and inst_usd is not None

    tec = Usuario(
        nombre="Técnico Sin Doble Comisión",
        correo="tec.nodoble@megalaptop.com",
        usuario="tec.nodoble",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add(tec)
    srv = CatalogoArticulo(
        sku="SRV-ST-NODOBLE",
        descripcion="Reparación Placa",
        tipo=TipoArticulo.SERVICIO.value,
        categoria="SERVICIO",
        activo=True,
    )
    bd.add(srv)
    bd.flush()
    bd.add(CatalogoPrecio(articulo_id=srv.id, precio_promo_usd=Decimal("100.00"), fecha_vigencia=date.today()))
    bd.commit()
    bd.refresh(tec)
    bd.refresh(srv)

    # Crear venta POS de ST de $100 con el técnico (comisión 50% = $50)
    r_vta = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc.id,
            "tecnico_id": tec.id,
            "items": [{"articulo_id": srv.id, "cantidad": 1, "precio_pactado_usd": 100.0}],
            "pagos": [{"instrumento_id": inst_usd.id, "monto_moneda_origen": 100.0}],
        },
    )
    assert r_vta.status_code == 201, r_vta.text

    # Consultar reporte de comisiones del mes: debe dar exactamente $50.00 (50% de $100)
    hoy = date.today()
    r_com = cliente.get(
        f"/api/finanzas/comisiones?anio={hoy.year}&mes={hoy.month}",
        headers=headers,
    )
    assert r_com.status_code == 200, r_com.text
    com_data = r_com.json()
    resumen_tec = next(
        (t for t in com_data.get("comisiones", []) if t.get("usuario_id") == tec.id),
        None,
    )
    assert resumen_tec is not None
    assert resumen_tec["comision_servicios_50_usd"] == 50.0
