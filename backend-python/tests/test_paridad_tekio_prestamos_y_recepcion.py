from __future__ import annotations

from decimal import Decimal

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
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

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    ejecutar_semilla_contabilidad(bd)

    suc = bd.query(Sucursal).filter(Sucursal.nombre == "MegaLaptop Free Market").first()
    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.moneda == "USD").first()
    assert suc is not None and inst is not None

    asesora = Usuario(
        nombre="Sofía Asesora",
        usuario="sofia_as",
        correo="sofia.as@megalaptop.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id,
        activo=True,
    )
    lider_v = Usuario(
        nombre="Andrés Líder Ventas",
        usuario="andres_lv",
        correo="andres.lv@megalaptop.com",
        clave_hash=generar_hash_clave("Lider2026!"),
        rol=RolUsuario.LIDER_VENTAS.value,
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add_all([asesora, lider_v])
    bd.commit()
    inst_id = inst.id
    suc_id = suc.id
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    cliente = TestClient(app)
    yield {"cliente": cliente, "inst_id": inst_id, "suc_id": suc_id}
    app.dependency_overrides.clear()


def _login(cliente: TestClient, correo: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"correo": correo, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_prestamos_modalidades_mensuales_y_recepcion_tecnica_asesora(entorno):
    cliente: TestClient = entorno["cliente"]
    inst_id: int = entorno["inst_id"]
    suc_id: int = entorno["suc_id"]

    hdr_admin = _login(cliente, "megalaptop.ve@gmail.com", "MegaLaptop2026!")
    hdr_as = _login(cliente, "sofia.as@megalaptop.com", "Asesora2026!")
    hdr_lv = _login(cliente, "andres.lv@megalaptop.com", "Lider2026!")

    # 1. Crear préstamo con tasa mensual 3% sobre $1,000 -> interés sugerido $30.00
    r_pre = cliente.post(
        "/api/contabilidad/prestamos",
        headers=hdr_admin,
        json={
            "acreedor": "Socio Inversionista",
            "concepto": "Capital de trabajo",
            "capital_usd": 1000,
            "tasa_interes_mensual_pct": 3,
            "instrumento_ingreso_id": inst_id,
        },
    )
    assert r_pre.status_code == 201, r_pre.text
    prestamo_id = r_pre.json()["id"]

    r_list = cliente.get("/api/contabilidad/prestamos", headers=hdr_admin)
    assert r_list.status_code == 200
    p_info = next(x for x in r_list.json() if x["id"] == prestamo_id)
    assert p_info["tasa_interes_mensual_pct"] == 3.0
    assert p_info["interes_mensual_sugerido_usd"] == 30.0

    # 2. Pago SOLO_INTERES -> capital sigue en $1,000, intereses pagados $30
    r_si = cliente.post(
        f"/api/contabilidad/prestamos/{prestamo_id}/pagar",
        headers=hdr_admin,
        json={
            "modalidad_pago": "SOLO_INTERES",
            "monto_capital_usd": 0,
            "monto_interes_usd": 30,
            "instrumento_pago_id": inst_id,
            "referencia": "INT-MES-1",
        },
    )
    assert r_si.status_code == 200, r_si.text
    assert r_si.json()["saldo_capital_usd"] == 1000.0
    assert r_si.json()["total_intereses_pagados_usd"] == 30.0
    assert r_si.json()["estado"] == "ACTIVO"

    # 3. Pago ABONO_CAPITAL parcial ($400 + $30 interés) -> saldo $600
    r_ab = cliente.post(
        f"/api/contabilidad/prestamos/{prestamo_id}/pagar",
        headers=hdr_admin,
        json={
            "modalidad_pago": "ABONO_CAPITAL",
            "monto_capital_usd": 400,
            "monto_interes_usd": 30,
            "instrumento_pago_id": inst_id,
            "referencia": "ABONO-1",
        },
    )
    assert r_ab.status_code == 200, r_ab.text
    assert r_ab.json()["saldo_capital_usd"] == 600.0
    assert r_ab.json()["estado"] == "ACTIVO"

    # 4. Liquidar saldo restante ($600 + $18 interés) -> estado PAGADO
    r_liq = cliente.post(
        f"/api/contabilidad/prestamos/{prestamo_id}/pagar",
        headers=hdr_admin,
        json={
            "modalidad_pago": "ABONO_CAPITAL",
            "monto_capital_usd": 600,
            "monto_interes_usd": 18,
            "instrumento_pago_id": inst_id,
            "referencia": "LIQ-FINAL",
        },
    )
    assert r_liq.status_code == 200, r_liq.text
    assert r_liq.json()["saldo_capital_usd"] == 0.0
    assert r_liq.json()["estado"] == "PAGADO"

    # Balance General cuadrado en $0.00
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=hdr_admin)
    assert r_bal.status_code == 200
    assert r_bal.json()["ecuacion_cuadrada"] is True

    # 5. ASESORA y LIDER_VENTAS pueden listar, registrar recepción técnica ST y descargar PDF
    for hdr, cli_nom in ((hdr_as, "Cliente Asesora"), (hdr_lv, "Cliente Líder Ventas")):
        r_get = cliente.get("/api/recepcion-tecnica", headers=hdr)
        assert r_get.status_code == 200, r_get.text
        r_new = cliente.post(
            "/api/recepcion-tecnica",
            headers=hdr,
            json={
                "tipo_orden": "SERVICIO_TECNICO",
                "sucursal_id": suc_id,
                "cliente_nombre": cli_nom,
                "cliente_telefono": "0414-0001122",
                "marca": "Dell",
                "modelo": "Latitude 5420",
                "serial": f"SN-ST-{cli_nom[:3].upper()}",
                "falla_declarada_cliente": "Mantenimiento preventivo",
                "condiciones_aceptadas": True,
            },
        )
        assert r_new.status_code == 201, r_new.text
        orden_id = r_new.json()["id"]
        r_pdf = cliente.get(f"/api/recepcion-tecnica/{orden_id}/pdf", headers=hdr)
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b"%PDF")
