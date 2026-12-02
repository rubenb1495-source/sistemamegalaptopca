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

    cliente = TestClient(app)
    r_login = cliente.post("/api/auth/login", json={"correo": "admin", "clave": "MegaLaptop2026!"})
    assert r_login.status_code == 200, r_login.text
    headers = {"Authorization": f"Bearer {r_login.json()['token']}"}

    yield cliente, headers, bd
    bd.close()
    app.dependency_overrides.clear()


def test_prorrateo_ingreso_extras_faltas_bloqueo_y_pdf(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()
    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.es_liquido.is_(True), InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    assert inst is not None

    # Empleado con $300/mes ($10/día, $1.25/hora) que ingresa el día 6 de la Q1 -> 10 días laborados
    emp = Usuario(
        nombre="Empleado Prorrateo Ingreso",
        correo="prorr_ing@megalaptop.ve",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id if suc else None,
        cedula="V-22111222",
        cargo="Asesora",
        fecha_ingreso=date(2026, 12, 6),
        horas_jornada_diaria=Decimal("8.00"),
        salario_base_usd=Decimal("300.00"),
        activo=True,
    )
    bd.add(emp)
    bd.commit()

    # 1. Validar cálculo en vivo vía GET /api/nomina/estado-quincena
    r_est = cliente.get(
        f"/api/nomina/estado-quincena?usuario_id={emp.id}&quincena=2026-12-Q1"
        "&dias_extras=1&factor_dia_extra=1.0&horas_extras=4&factor_hora_extra=1.5&dias_no_trabajados=1",
        headers=headers,
    )
    assert r_est.status_code == 200, r_est.text
    est = r_est.json()
    calc = est["calculo"]
    assert calc["salario_diario_usd"] == pytest.approx(10.00, abs=0.01)
    assert calc["salario_hora_usd"] == pytest.approx(1.25, abs=0.001)
    assert calc["dias_laborados_prorrateo"] == pytest.approx(10.0, abs=0.01)
    assert calc["prorrateo_automatico"] is True
    assert calc["prorrateo_motivo"] == "INGRESO"
    assert calc["monto_prorrateado_usd"] == pytest.approx(100.00, abs=0.01)
    assert calc["monto_dias_extras_usd"] == pytest.approx(10.00, abs=0.01)
    assert calc["monto_horas_extras_usd"] == pytest.approx(7.50, abs=0.01)
    assert calc["monto_descuento_faltas_usd"] == pytest.approx(10.00, abs=0.01)
    assert calc["sueldo_neto_quincena_usd"] == pytest.approx(107.50, abs=0.01)

    # 2. Registrar pago vía POST /api/nomina/pagos sin monto manual -> toma exactamente $107.50
    r_pag = cliente.post(
        "/api/nomina/pagos",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "dias_extras": 1,
            "factor_dia_extra": 1.0,
            "horas_extras": 4,
            "factor_hora_extra": 1.5,
            "dias_no_trabajados": 1,
            "detalle_novedades": "Faltó 08/12, hizo 4 horas extras el 10/12 y 1 día extra",
            "instrumento_id": inst.id,
            "referencia_pago": "NOM-PRORR-001",
        },
    )
    assert r_pag.status_code == 201, r_pag.text
    pag = r_pag.json()
    assert pag["neto_desembolsado_usd"] == pytest.approx(107.50, abs=0.01)
    assert pag["comprobante_pdf_url"] == f"/api/nomina/pagos/{pag['detalle_id']}/comprobante-pdf"

    # 3. Bloqueo 400 al intentar pagar otra QUINCENA cuando el neto prorrateado ya se cubrió al 100%
    r_dup = cliente.post(
        "/api/nomina/pagos",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "QUINCENA",
            "quincena": "2026-12-Q1",
            "monto_usd": 20.00,
            "instrumento_id": inst.id,
        },
    )
    assert r_dup.status_code == 400
    assert "ya está pagada al 100%" in r_dup.text

    # ADELANTO_SUELDO sí está permitido
    r_adl = cliente.post(
        "/api/nomina/pagos",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "ADELANTO_SUELDO",
            "monto_usd": 30.00,
            "instrumento_id": inst.id,
        },
    )
    assert r_adl.status_code == 201, r_adl.text

    # 4. Comprobante PDF 200 OK
    r_pdf = cliente.get(pag["comprobante_pdf_url"], headers=headers)
    assert r_pdf.status_code == 200
    assert "application/pdf" in r_pdf.headers.get("content-type", "")
    assert r_pdf.content[:4] == b"%PDF"


def test_prorrateo_automatico_por_fecha_egreso(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()

    # Empleado con $300/mes que egresa el 08/12 (Q1: del 01 al 08 -> 8 días laborados = $80.00)
    emp = Usuario(
        nombre="Empleado Prorrateo Egreso",
        correo="prorr_egr@megalaptop.ve",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id if suc else None,
        fecha_ingreso=date(2026, 1, 10),
        fecha_egreso=date(2026, 12, 8),
        horas_jornada_diaria=Decimal("8.00"),
        salario_base_usd=Decimal("300.00"),
        activo=True,
    )
    bd.add(emp)
    bd.commit()

    r_est = cliente.get(
        f"/api/nomina/estado-quincena?usuario_id={emp.id}&quincena=2026-12-Q1",
        headers=headers,
    )
    assert r_est.status_code == 200, r_est.text
    calc = r_est.json()["calculo"]
    assert calc["dias_laborados_prorrateo"] == pytest.approx(8.0, abs=0.01)
    assert calc["prorrateo_automatico"] is True
    assert calc["prorrateo_motivo"] == "EGRESO"
    assert calc["monto_prorrateado_usd"] == pytest.approx(80.00, abs=0.01)
    assert calc["sueldo_neto_quincena_usd"] == pytest.approx(80.00, abs=0.01)


def test_registro_unificado_nuevo_ingreso_y_ficha_integral(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()

    r_new = cliente.post(
        "/api/nomina/nuevo-ingreso",
        headers=headers,
        json={
            "nombre": "Andrea Ingreso Unificado",
            "cedula": "V-27888999",
            "telefono": "0414-7778899",
            "rol": "ASESORA",
            "modalidad": "PRESENCIAL",
            "sucursal_id": suc.id if suc else None,
            "cargo": "Asesora de Ventas",
            "fecha_ingreso": "2026-12-01",
            "horas_jornada_diaria": 8.0,
            "salario_base_usd": 360.00,
            "bono_alimentacion_usd": 40.00,
            "cuenta_bancaria_pago": "Banesco 0134-0000",
            "tiene_acceso": True,
            "usuario": "Andrea Unificado",
            "correo": "andrea.unif@megalaptop.ve",
            "clave": "ClaveSegura123!",
        },
    )
    assert r_new.status_code == 201, r_new.text
    uid = r_new.json()["usuario_id"]

    r_ficha = cliente.get(f"/api/nomina/ficha/{uid}", headers=headers)
    assert r_ficha.status_code == 200, r_ficha.text
    ficha = r_ficha.json()
    assert ficha["perfil"]["nombre"] == "Andrea Ingreso Unificado"
    assert ficha["perfil"]["cuenta_bancaria_pago"] == "Banesco 0134-0000"
    assert ficha["paquete_salarial"]["total_mensual_usd"] == pytest.approx(400.00, abs=0.01)
    assert ficha["paquete_salarial"]["quincena_base_usd"] == pytest.approx(200.00, abs=0.01)
    assert "estado_quincena_actual" in ficha
    assert "historial_pagos_nomina" in ficha
    assert "resumen_deudas" in ficha
    assert "resumen_comercial" in ficha
