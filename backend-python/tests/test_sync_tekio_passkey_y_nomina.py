from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.configuracion import configuracion
from app.main import app
from app.modelos import AuthMagicLink, EstadoSucursal, RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
from app.rutas import auth_creator
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno(monkeypatch):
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
    if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("50.00"),
                tasa_usdt=Decimal("55.00"),
                recargo_porcentaje=Decimal("20.00"),
            )
        )
        bd.commit()

    monkeypatch.setattr(configuracion, "CREATOR_EMAIL", "owner@megalaptop.ve")

    cliente = TestClient(app)
    r_login = cliente.post(
        "/api/auth/login",
        json={"correo": "admin", "clave": "MegaLaptop2026!"},
    )
    assert r_login.status_code == 200, r_login.text
    headers = {"Authorization": f"Bearer {r_login.json()['token']}"}

    yield cliente, headers, bd
    bd.close()
    app.dependency_overrides.clear()


def test_magic_link_un_solo_uso_y_passkey_rbac(entorno, monkeypatch):
    cliente, headers, bd = entorno
    enlaces_enviados: list[str] = []

    def _fake_enviar(dest: str, enlace: str) -> bool:
        enlaces_enviados.append(enlace)
        return True

    monkeypatch.setattr(auth_creator, "enviar_correo_magic_link", _fake_enviar)

    # Correo no autorizado responde 200 genérico sin generar token
    r_no = cliente.post("/api/auth/magic-link/solicitar", json={"email": "intruso@ejemplo.com"})
    assert r_no.status_code == 200
    assert bd.query(AuthMagicLink).count() == 0
    assert len(enlaces_enviados) == 0

    # Correo CREATOR_EMAIL genera token y envía enlace
    r_ok = cliente.post("/api/auth/magic-link/solicitar", json={"email": "owner@megalaptop.ve"})
    assert r_ok.status_code == 200
    assert bd.query(AuthMagicLink).count() == 1
    assert len(enlaces_enviados) == 1
    token_plano = enlaces_enviados[0].split("token=")[-1]

    # Verificar enlace mágico: otorga sesión DIRECCION
    r_ver = cliente.post("/api/auth/magic-link/verificar", json={"token": token_plano})
    assert r_ver.status_code == 200, r_ver.text
    data_ver = r_ver.json()
    assert data_ver["usuario"]["rol"] == RolUsuario.DIRECCION.value
    assert data_ver["usuario"]["correo"] == "owner@megalaptop.ve"

    # Reutilizar mismo enlace mágico devuelve 401
    r_reuso = cliente.post("/api/auth/magic-link/verificar", json={"token": token_plano})
    assert r_reuso.status_code == 401

    # Passkey register options permitido para DIRECCION, bloqueado 403 para ASESORA
    r_opt = cliente.post("/api/auth/passkey/register/options", headers=headers, json={})
    assert r_opt.status_code == 200, r_opt.text
    assert "challenge_token" in r_opt.json()

    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()
    asesora = Usuario(
        nombre="Asesora Passkey",
        correo="asesora_pk@megalaptop.ve",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id if suc else None,
        activo=True,
    )
    bd.add(asesora)
    bd.commit()
    r_al = cliente.post("/api/auth/login", json={"correo": "asesora_pk@megalaptop.ve", "clave": "Clave123!"})
    h_al = {"Authorization": f"Bearer {r_al.json()['token']}"}
    assert cliente.post("/api/auth/passkey/register/options", headers=h_al, json={}).status_code == 403

    # Passkey login options público
    r_lopt = cliente.post("/api/auth/passkey/login/options", json={})
    assert r_lopt.status_code == 200
    assert "challenge_token" in r_lopt.json()


def test_gastos_referencia_subservicio_y_nomina_quincenal_bloqueo_pdf(entorno):
    cliente, headers, bd = entorno

    # 1. Gasto con subcategoria_servicio y referencia_pago
    r_gas = cliente.post(
        "/api/admin/gastos",
        headers=headers,
        json={
            "razon_social": "Fibra Óptica VE C.A.",
            "rif_proveedor": "J-40123456-7",
            "numero_factura": "FAC-8821",
            "categoria": "Servicios",
            "subcategoria_servicio": "Internet",
            "referencia_pago": "REF-INT-9981",
            "base_imponible_bs": 2500.00,
            "alicuota_iva": 16.0,
        },
    )
    assert r_gas.status_code == 201, r_gas.text
    g = r_gas.json()
    assert g["subcategoria_servicio"] == "Internet"
    assert g["referencia_pago"] == "REF-INT-9981"

    r_list_g = cliente.get("/api/admin/gastos?subcategoria_servicio=Internet", headers=headers)
    assert r_list_g.status_code == 200
    assert any(x["referencia_pago"] == "REF-INT-9981" for x in r_list_g.json())

    # 2. Control quincenal, bloqueo de doble pago, adelanto y PDF en nómina
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()
    emp = Usuario(
        nombre="Colaborador Quincena",
        correo="colab_q@megalaptop.ve",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id if suc else None,
        salario_base_usd=Decimal("400.00"),
        bono_alimentacion_usd=Decimal("100.00"),
        activo=True,
    )
    bd.add(emp)
    bd.commit()

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.es_liquido.is_(True), InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    assert inst is not None

    q_cod = "2026-12-Q1"
    r_est = cliente.get(
        f"/api/admin/nominas/estado-quincena?usuario_id={emp.id}&quincena={q_cod}",
        headers=headers,
    )
    assert r_est.status_code == 200, r_est.text
    est = r_est.json()
    assert est["sueldo_quincenal_asignado"] == pytest.approx(250.00, abs=0.01)
    assert est["faltante_sueldo"] == pytest.approx(250.00, abs=0.01)
    assert est["quincena_pagada_completa"] is False

    # Pago quincenal 100%
    r_pag = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "QUINCENA",
            "quincena": q_cod,
            "instrumento_id": inst.id,
            "referencia_pago": "Q1-TEST-01",
        },
    )
    assert r_pag.status_code == 201, r_pag.text
    pag = r_pag.json()
    assert pag["monto_bruto_usd"] == pytest.approx(250.00, abs=0.01)
    assert pag["comprobante_pdf_url"]

    # Descargar comprobante PDF
    r_pdf = cliente.get(pag["comprobante_pdf_url"], headers=headers)
    assert r_pdf.status_code == 200
    assert r_pdf.content[:4] == b"%PDF"

    # Segundo pago en la misma quincena debe ser bloqueado (400)
    r_dup = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "QUINCENA",
            "quincena": q_cod,
            "monto_usd": 50.00,
            "instrumento_id": inst.id,
        },
    )
    assert r_dup.status_code == 400
    assert "ya está pagada al 100%" in r_dup.text

    # ADELANTO_SUELDO sí permitido y visible en deudas-empleados
    r_adl = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "ADELANTO_SUELDO",
            "monto_usd": 60.00,
            "instrumento_id": inst.id,
        },
    )
    assert r_adl.status_code == 201, r_adl.text

    r_deudas = cliente.get("/api/admin/nominas/deudas-empleados", headers=headers)
    assert r_deudas.status_code == 200
    fila_emp = next(d for d in r_deudas.json() if d["usuario_id"] == emp.id)
    assert fila_emp["total_adelantos_otorgados_usd"] == pytest.approx(60.00, abs=0.01)
    assert fila_emp["saldo_pendiente_usd"] == pytest.approx(60.00, abs=0.01)
