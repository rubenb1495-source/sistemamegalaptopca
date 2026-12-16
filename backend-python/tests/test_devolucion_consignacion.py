from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import Sucursal
from app.modelos_logistica import Equipo, EstadoEquipo
from app.semilla import ejecutar_semilla


@pytest.fixture()
def entorno_devolucion(tmp_path):
    bd_url = f"sqlite:///{tmp_path / 'dev_consig.db'}"
    motor = create_engine(bd_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)
    bd = Sesion()
    try:
        ejecutar_semilla(bd)
    finally:
        bd.close()

    def _override():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override
    with TestClient(app) as c:
        yield c, Sesion
    app.dependency_overrides.clear()
    motor.dispose()


def _login_dir(cliente: TestClient) -> dict[str, str]:
    r = cliente.post(
        "/api/auth/login",
        json={"correo": "megalaptop.ve@gmail.com", "clave": "MegaLaptop2026!"},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_devolver_equipos_consignacion_y_acta_pdf(entorno_devolucion):
    cliente, Sesion = entorno_devolucion
    cab = _login_dir(cliente)

    bd = Sesion()
    try:
        suc = bd.query(Sucursal).first()
        eq_stock = Equipo(
            serial="CONS-DEV-001",
            modelo="Lenovo ThinkPad T14",
            configuracion="i5 10ma / 16GB / 256GB",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("220.00"),
            costo_acordado_usd=Decimal("220.00"),
            precio_promo_usd=Decimal("320.00"),
            es_consignacion=True,
            consignante_nombre="Yeremi",
            fecha_recepcion=date.today(),
        )
        eq_vendido = Equipo(
            serial="CONS-VEND-002",
            modelo="HP EliteBook 840",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.VENDIDO.value,
            costo_compra_usd=Decimal("200.00"),
            costo_acordado_usd=Decimal("200.00"),
            precio_promo_usd=Decimal("300.00"),
            es_consignacion=True,
            consignante_nombre="Yeremi",
            fecha_recepcion=date.today(),
        )
        eq_propio = Equipo(
            serial="PROP-003",
            modelo="Dell Latitude 5420",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("180.00"),
            precio_promo_usd=Decimal("290.00"),
            es_consignacion=False,
            fecha_recepcion=date.today(),
        )
        bd.add_all([eq_stock, eq_vendido, eq_propio])
        bd.commit()
        id_stock, id_vendido, id_propio = eq_stock.id, eq_vendido.id, eq_propio.id
    finally:
        bd.close()

    # 1. CxP muestra 1 en stock y 1 vendido
    r_cxp1 = cliente.get("/api/admin/cxp", headers=cab)
    assert r_cxp1.status_code == 200, r_cxp1.text
    yeremi = [c for c in r_cxp1.json()["consignaciones"] if c["consignante_nombre"] == "Yeremi"][0]
    assert yeremi["equipos_en_stock_count"] == 1
    assert yeremi["equipos_vendidos_count"] == 1
    assert yeremi["equipos_en_stock"][0]["serial"] == "CONS-DEV-001"

    # 2. Bloquea devolver equipo propio o equipo ya vendido
    assert cliente.post(
        "/api/admin/cxp/consignaciones/devolver",
        headers=cab,
        json={"equipo_ids": [id_propio]},
    ).status_code == 400
    assert cliente.post(
        "/api/admin/cxp/consignaciones/devolver",
        headers=cab,
        json={"equipo_ids": [id_vendido]},
    ).status_code == 400

    # 3. Devolver equipo en consignación disponible -> 201 + Acta PDF
    r_dev = cliente.post(
        "/api/admin/cxp/consignaciones/devolver",
        headers=cab,
        json={
            "equipo_ids": [id_stock],
            "motivo": "Retiro solicitado por consignante",
            "recibido_por": "Yeremi",
        },
    )
    assert r_dev.status_code == 201, r_dev.text
    data_dev = r_dev.json()
    assert data_dev["cantidad_devuelta"] == 1
    assert data_dev["codigo_acta"].startswith("DEV-CONS-")

    # 4. No permite devolver dos veces el mismo equipo
    assert cliente.post(
        "/api/admin/cxp/consignaciones/devolver",
        headers=cab,
        json={"equipo_ids": [id_stock]},
    ).status_code == 400

    # 5. Descargar Acta PDF -> %PDF válido
    r_pdf = cliente.get(data_dev["acta_pdf_url"], headers=cab)
    assert r_pdf.status_code == 200
    assert r_pdf.content.startswith(b"%PDF")

    # 6. CxP ahora muestra 0 en stock, 1 devuelto, y saldo vendido intacto ($200)
    r_cxp2 = cliente.get("/api/admin/cxp", headers=cab)
    yeremi2 = [c for c in r_cxp2.json()["consignaciones"] if c["consignante_nombre"] == "Yeremi"][0]
    assert yeremi2["equipos_en_stock_count"] == 0
    assert yeremi2["equipos_devueltos_count"] == 1
    assert yeremi2["saldo_pendiente_usd"] == 200.0

    # 7. Balance General sigue cuadrado ($0.00)
    bg = cliente.get("/api/contabilidad/balance-general", headers=cab)
    assert bg.status_code == 200
    assert bg.json()["ecuacion_cuadrada"] is True
    assert bg.json()["diferencia_cuadre_usd"] == 0.0
