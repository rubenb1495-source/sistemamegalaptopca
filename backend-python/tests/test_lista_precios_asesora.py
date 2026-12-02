from __future__ import annotations

import base64
from decimal import Decimal
import io
import re
import zlib

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.core.brand import MARCA_MEGALAPTOP
from app.main import app
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


def _extraer_texto_pdf(pdf_bytes: bytes) -> str:
    """Extrae texto legible de los streams (ASCII85 + FlateDecode o planos) de un PDF ReportLab."""
    partes: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", pdf_bytes, re.DOTALL):
        bruto = match.group(1).strip()
        if bruto.endswith(b"~>"):
            try:
                a85 = base64.a85decode(bruto[:-2], adobe=False)
                partes.append(zlib.decompress(a85).decode("latin-1", errors="ignore"))
                continue
            except Exception:
                pass
        try:
            partes.append(zlib.decompress(bruto).decode("latin-1", errors="ignore"))
        except Exception:
            partes.append(bruto.decode("latin-1", errors="ignore"))
    return "\n".join(partes)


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

    suc_fm = bd.query(Sucursal).filter(Sucursal.nombre == "MegaLaptop Free Market").first()
    suc_gb = bd.query(Sucursal).filter(Sucursal.nombre == "MegaLaptop Gran Bazar").first()
    assert suc_fm is not None and suc_gb is not None

    asesora_con_tel = Usuario(
        nombre="María Ventas",
        usuario="maria_asesora",
        correo="maria.asesora@megalaptop.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol=RolUsuario.ASESORA.value,
        telefono="0412-9988776",
        sucursal_id=suc_fm.id,
        activo=True,
    )
    asesora_sin_tel = Usuario(
        nombre="Carla Gran Bazar",
        usuario="carla_asesora",
        correo="carla.asesora@megalaptop.com",
        clave_hash=generar_hash_clave("Asesora2026!"),
        rol=RolUsuario.ASESORA.value,
        telefono="",
        sucursal_id=suc_gb.id,
        activo=True,
    )
    eq = Equipo(
        serial="SN-LP-TEST-001",
        modelo="Dell Latitude 5420",
        configuracion="i5 11va / 16GB / 256GB SSD",
        estado=EstadoEquipo.LISTO.value,
        ubicacion_id=suc_fm.id,
        precio_promo_usd=Decimal("320.00"),
    )
    bd.add_all([asesora_con_tel, asesora_sin_tel, eq])
    bd.commit()
    asesora_id = asesora_con_tel.id
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    cliente = TestClient(app)
    yield {"cliente": cliente, "asesora_id": asesora_id}
    app.dependency_overrides.clear()


def _login(cliente: TestClient, correo: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"correo": correo, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_lista_precios_pdf_excel_y_json_usa_telefono_de_asesora_y_nunca_admin(entorno):
    cliente: TestClient = entorno["cliente"]
    asesora_id: int = entorno["asesora_id"]
    tel_admin = MARCA_MEGALAPTOP["telefono_administracion"]
    tel_deposito = MARCA_MEGALAPTOP["telefono_almacen_taller"]

    hdr_asesora = _login(cliente, "maria.asesora@megalaptop.com", "Asesora2026!")
    hdr_sin_tel = _login(cliente, "carla.asesora@megalaptop.com", "Asesora2026!")
    hdr_admin = _login(cliente, "megalaptop.ve@gmail.com", "MegaLaptop2026!")

    # 1. JSON como ASESORA con teléfono -> su nombre y teléfono
    r_json = cliente.get("/api/catalogo/lista-precios", headers=hdr_asesora)
    assert r_json.status_code == 200, r_json.text
    data = r_json.json()
    assert data["contacto_asesora"]["nombre"] == "María Ventas"
    assert data["contacto_asesora"]["telefono"] == "0412-9988776"
    assert tel_admin not in data["contacto_asesora"]["texto_pdf"]

    # 2. PDF como ASESORA -> contiene su teléfono y condiciones Refurbished, NO teléfono de Administración ni Depósito
    r_pdf = cliente.get("/api/inventario/lista-precios/pdf", headers=hdr_asesora)
    assert r_pdf.status_code == 200, r_pdf.text
    assert r_pdf.headers["content-type"].startswith("application/pdf")
    texto_pdf = _extraer_texto_pdf(r_pdf.content)
    assert "0412-9988776" in texto_pdf
    assert "Refurbished" in texto_pdf
    assert "6 meses de garant" in texto_pdf
    assert "2 horas" in texto_pdf
    assert tel_admin not in texto_pdf
    assert tel_deposito not in texto_pdf

    # 3. Excel (.xlsx) como ASESORA -> contiene su nombre y teléfono, NO Administración
    r_xlsx = cliente.get("/api/catalogo/lista-precios-excel", headers=hdr_asesora)
    assert r_xlsx.status_code == 200, r_xlsx.text
    wb = load_workbook(io.BytesIO(r_xlsx.content))
    ws = wb.active
    celdas = " ".join(str(c.value or "") for row in ws.iter_rows() for c in row)
    assert "María Ventas" in celdas
    assert "0412-9988776" in celdas
    assert "Refurbished" in celdas
    assert tel_admin not in celdas

    # 4. ASESORA sin teléfono -> respaldo comercial de su sucursal (Gran Bazar), nunca Administración
    r_fallback = cliente.get("/api/catalogo/lista-precios", headers=hdr_sin_tel)
    assert r_fallback.status_code == 200
    assert r_fallback.json()["contacto_asesora"]["telefono"] == MARCA_MEGALAPTOP["telefono_gran_bazar"]
    assert r_fallback.json()["contacto_asesora"]["telefono"] != tel_admin

    # 5. DIRECCION eligiendo ?asesora_id=... -> imprime el teléfono de esa asesora
    r_admin_sel = cliente.get(
        f"/api/catalogo/lista-precios-pdf?asesora_id={asesora_id}",
        headers=hdr_admin,
    )
    assert r_admin_sel.status_code == 200
    texto_admin_pdf = _extraer_texto_pdf(r_admin_sel.content)
    assert "0412-9988776" in texto_admin_pdf
    assert tel_admin not in texto_admin_pdf
