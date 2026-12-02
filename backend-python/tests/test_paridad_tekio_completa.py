from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import Sucursal, TasaDiaria
from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento
from app.modelos_logistica import Compra, Equipo, EstadoCompra, EstadoEquipo, Tercero, TipoTercero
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
        bd.add(TasaDiaria(fecha=hoy, tasa_bcv=Decimal("50.00"), tasa_usdt=Decimal("60.00"), recargo_porcentaje=Decimal("10.00")))
        bd.commit()

    cliente = TestClient(app)
    r_login = cliente.post("/api/auth/login", json={"correo": "admin", "clave": "MegaLaptop2026!"})
    assert r_login.status_code == 200, r_login.text
    headers = {"Authorization": f"Bearer {r_login.json()['token']}"}

    yield cliente, headers, bd
    bd.close()
    app.dependency_overrides.clear()


def test_socios_reparto_utilidades_pdf_y_balance(entorno):
    cliente, headers, bd = entorno
    inst_usd = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value)
        .first()
    )
    assert inst_usd is not None

    # Crear 2 socios (60% y 40%)
    r1 = cliente.post("/api/contabilidad/socios", headers=headers, json={"nombre": "Socio A", "porcentaje_participacion": 60, "activo": True})
    assert r1.status_code == 201, r1.text
    r2 = cliente.post("/api/contabilidad/socios", headers=headers, json={"nombre": "Socio B", "porcentaje_participacion": 40, "activo": True})
    assert r2.status_code == 201, r2.text

    # No permitir superar 100%
    r_ex = cliente.post("/api/contabilidad/socios", headers=headers, json={"nombre": "Socio C", "porcentaje_participacion": 10, "activo": True})
    assert r_ex.status_code == 400

    # Simular reparto de $1000
    mes_actual = date.today().strftime("%Y-%m")
    r_sim = cliente.get(f"/api/contabilidad/utilidades/simular?periodo_mes={mes_actual}&monto_distribuir_usd=1000", headers=headers)
    assert r_sim.status_code == 200, r_sim.text
    sim = r_sim.json()
    assert sim["porcentaje_total_socios"] == 100.0
    assert sim["distribucion"][0]["monto_usd"] == 600.0
    assert sim["distribucion"][1]["monto_usd"] == 400.0

    # Registrar reparto y descargar PDF
    r_rep = cliente.post(
        "/api/contabilidad/utilidades/repartos",
        headers=headers,
        json={"periodo_mes": mes_actual, "monto_distribuido_usd": 500.0, "instrumento_id": inst_usd.id, "notas": "Dividendo prueba"},
    )
    assert r_rep.status_code == 201, r_rep.text
    rep_id = r_rep.json()["id"]
    assert r_rep.json()["monto_distribuido_usd"] == 500.0

    r_pdf = cliente.get(f"/api/contabilidad/utilidades/repartos/{rep_id}/pdf", headers=headers)
    assert r_pdf.status_code == 200
    assert r_pdf.content[:4] == b"%PDF"

    # Balance General cuadrado y exportable en Excel y PDF
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal.status_code == 200
    assert r_bal.json()["diferencia_cuadre_usd"] == 0.0
    assert cliente.get("/api/contabilidad/balance-general/export?formato=xlsx", headers=headers).status_code == 200
    assert cliente.get("/api/contabilidad/balance-general/export?formato=pdf", headers=headers).content[:4] == b"%PDF"


def test_resumen_ejecutivo_pl_auditoria_export_y_conciliacion_pdf(entorno):
    cliente, headers, _bd = entorno

    r_res = cliente.get("/api/admin/estado-resultados/resumen-ejecutivo", headers=headers)
    assert r_res.status_code == 200, r_res.text
    assert "RESUMEN EJECUTIVO P&L" in r_res.json()["texto_whatsapp"]

    r_aud_xlsx = cliente.get("/api/admin/auditoria/exportar/xlsx", headers=headers)
    assert r_aud_xlsx.status_code == 200
    assert r_aud_xlsx.content[:2] == b"PK"

    r_aud_csv = cliente.get("/api/admin/auditoria/exportar/csv", headers=headers)
    assert r_aud_csv.status_code == 200

    r_conc_pdf = cliente.get("/api/admin/conciliacion/pdf", headers=headers)
    assert r_conc_pdf.status_code == 200
    assert r_conc_pdf.content[:4] == b"%PDF"


def test_recepcion_masiva_compras_y_estado_masivo_equipos(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).first()
    assert suc is not None

    prov = Tercero(nombre="Proveedor Test Excel", tipo=TipoTercero.PROVEEDOR.value, rif_cedula="J-99999999-1", activo=True)
    bd.add(prov)
    bd.flush()
    compra = Compra(
        numero_compra="CMP-TEST-XLS",
        origen="NACIONAL",
        proveedor_id=prov.id,
        fecha=date.today(),
        monto_mercancia_usd=Decimal("400.00"),
        envio_usd=Decimal("20.00"),
        otros_gastos_usd=Decimal("0.00"),
        estado=EstadoCompra.PENDIENTE.value,
    )
    bd.add(compra)
    bd.commit()
    bd.refresh(compra)

    # Plantilla .xlsx
    r_tpl = cliente.get("/api/logistica/compras/plantilla-recepcion.xlsx", headers=headers)
    assert r_tpl.status_code == 200
    assert r_tpl.content[:2] == b"PK"

    # Crear Excel de prueba con 2 equipos
    wb = Workbook()
    ws = wb.active
    ws.append(["serial", "sku", "sku_o_modelo", "categoria", "ram", "almacenamiento", "condicion_llegada", "incluye_cargador", "observaciones_llegada", "estado_inicial", "cantidad"])
    ws.append(["SN-MAS-001", "", "Lenovo T14", "Laptop", "16GB", "512GB", "EXCELENTE", "SI", "OK", "POR_PREPARAR", 1])
    ws.append(["SN-MAS-002", "", "Dell 5420", "Laptop", "8GB", "256GB", "BUENO", "SI", "OK", "POR_PREPARAR", 1])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    r_prev = cliente.post(
        f"/api/logistica/compras/{compra.id}/recibir/preview",
        headers=headers,
        files={"archivo": ("rec.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_prev.status_code == 200, r_prev.text
    assert r_prev.json()["validas"] == 2

    # Confirmar recepción masiva
    r_conf = cliente.post(
        f"/api/logistica/compras/{compra.id}/recibir/confirmar",
        headers=headers,
        json={
            "sucursal_destino_id": suc.id,
            "cerrar_compra": True,
            "equipos": [
                {"serial": "SN-MAS-001", "modelo": "Lenovo T14", "ram": "16GB", "almacenamiento": "512GB", "estado_inicial": "POR_PREPARAR"},
                {"serial": "SN-MAS-002", "modelo": "Dell 5420", "ram": "8GB", "almacenamiento": "256GB", "estado_inicial": "POR_PREPARAR"},
            ],
            "componentes": [],
        },
    )
    assert r_conf.status_code == 201, r_conf.text
    assert r_conf.json()["equipos_recibidos"] == 2
    assert r_conf.json()["estado_compra"] == "RECIBIDA"

    # Cambio de estado masivo de ambos equipos a HOSPITAL
    eq_ids = [e.id for e in bd.query(Equipo).filter(Equipo.serial.in_(["SN-MAS-001", "SN-MAS-002"])).all()]
    assert len(eq_ids) == 2
    r_est = cliente.post(
        "/api/logistica/equipos/estado-masivo",
        headers=headers,
        json={"equipo_ids": eq_ids, "nuevo_estado": "HOSPITAL", "nota": "Lote a revisión"},
    )
    assert r_est.status_code == 200, r_est.text
    assert r_est.json()["actualizados"] == 2
    bd.expire_all()
    estados = {e.estado for e in bd.query(Equipo).filter(Equipo.id.in_(eq_ids)).all()}
    assert estados == {EstadoEquipo.HOSPITAL.value}
