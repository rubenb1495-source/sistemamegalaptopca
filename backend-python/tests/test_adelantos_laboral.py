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
from app.modelos import EstadoSucursal, RolUsuario, Sucursal, TasaDiaria, Usuario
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

    hoy = date(2026, 12, 28)
    if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("949.2226"),
                tasa_usdt=Decimal("1123.2900"),
                recargo_porcentaje=Decimal("15.00"),
            )
        )

    suc = bd.query(Sucursal).first()
    if suc is None:
        suc = Sucursal(
            nombre="Free Market",
            codigo="FM",
            estado=EstadoSucursal.ACTIVA.value,
        )
        bd.add(suc)
        bd.flush()

    emp = Usuario(
        nombre="Empleado Prueba Adelanto",
        correo="emp.adelanto@megalaptop.local",
        clave_hash=generar_hash_clave("ClaveTest123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id,
        activo=True,
        cedula="V-25123456",
        cargo="Asesora",
        salario_base_usd=Decimal("300.00"),
        fecha_ingreso=date(2026, 1, 1),
    )
    bd.add(emp)
    bd.commit()
    bd.refresh(emp)

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True), InstrumentoFinanciero.moneda == "USD")
        .first()
    )
    assert inst is not None

    cliente = TestClient(app)
    r_login = cliente.post("/api/auth/login", json={"correo": "admin", "clave": "MegaLaptop2026!"})
    assert r_login.status_code == 200, r_login.text
    headers = {"Authorization": f"Bearer {r_login.json()['access_token']}"}

    yield {"cliente": cliente, "headers": headers, "emp_id": emp.id, "inst_id": inst.id}

    bd.close()
    app.dependency_overrides.clear()


def test_adelantos_permitidos_con_quincena_abierta_y_al_100_y_pdf(entorno):
    cliente: TestClient = entorno["cliente"]
    headers = entorno["headers"]
    emp_id = entorno["emp_id"]
    inst_id = entorno["inst_id"]

    # 1. Adelanto con quincena abierta -> 201 + comprobante PDF válido
    r_ad1 = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp_id,
            "tipo_pago": "ADELANTO",
            "quincena": "2026-12-Q2",
            "monto_usd": 25.00,
            "instrumento_id": inst_id,
            "fecha_pago": "2026-12-28",
            "notas": "Adelanto quincena abierta",
        },
    )
    assert r_ad1.status_code == 201, r_ad1.text
    d_ad1 = r_ad1.json()
    assert d_ad1["prestamo_personal_id"] is not None
    assert d_ad1["comprobante_pdf_url"] == f"/api/admin/nominas/prestamos/{d_ad1['prestamo_personal_id']}/comprobante-pdf"

    r_pdf1 = cliente.get(d_ad1["comprobante_pdf_url"], headers=headers)
    assert r_pdf1.status_code == 200
    assert r_pdf1.headers["content-type"].startswith("application/pdf")
    assert r_pdf1.content.startswith(b"%PDF")

    # 2. Pagar quincena al 100% (150 USD, descontando 25 USD del adelanto)
    r_q1 = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q2",
            "monto_usd": 150.00,
            "descuento_deuda_usd": 25.00,
            "instrumento_id": inst_id,
            "fecha_pago": "2026-12-28",
            "notas": "Pago 2da quincena completo",
        },
    )
    assert r_q1.status_code == 201, r_q1.text
    assert r_q1.json()["neto_desembolsado_usd"] == 125.0
    assert r_q1.json()["nuevo_saldo_deuda_usd"] == 0.0

    # 3. Intentar pagar la misma quincena otra vez -> BLOQUEADO (400)
    r_q_dup = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp_id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q2",
            "monto_usd": 50.00,
            "instrumento_id": inst_id,
            "fecha_pago": "2026-12-28",
        },
    )
    assert r_q_dup.status_code == 400
    assert "100%" in r_q_dup.json()["detail"]

    # 4. Registrar ADELANTO con quincena YA al 100% -> PERMITIDO (201) + PDF + saldo actualizado
    r_ad2 = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp_id,
            "tipo_pago": "ADELANTO",
            "quincena": "2026-12-Q2",
            "monto_usd": 40.00,
            "instrumento_id": inst_id,
            "fecha_pago": "2026-12-28",
            "notas": "Adelanto con quincena al 100%",
        },
    )
    assert r_ad2.status_code == 201, r_ad2.text
    d_ad2 = r_ad2.json()
    assert d_ad2["prestamo_personal_id"] is not None
    r_pdf2 = cliente.get(d_ad2["comprobante_pdf_url"], headers=headers)
    assert r_pdf2.status_code == 200
    assert r_pdf2.content.startswith(b"%PDF")

    # 5. Verificar saldo de deuda actualizado y comprobante_pdf_url en deudas-empleados
    r_deudas = cliente.get("/api/admin/nominas/deudas-empleados", headers=headers)
    assert r_deudas.status_code == 200
    fila_emp = next(d for d in r_deudas.json() if d["usuario_id"] == emp_id)
    assert fila_emp["total_adelantos_otorgados_usd"] == 65.0
    assert fila_emp["total_descontado_usd"] == 25.0
    assert fila_emp["saldo_pendiente_usd"] == 40.0
    assert len(fila_emp["historial"]) == 2
    assert all(p.get("comprobante_pdf_url") for p in fila_emp["historial"])
