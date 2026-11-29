from __future__ import annotations

import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, Sucursal, Usuario
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas
from utils.sku import generar_sku_desde_descripcion


@pytest.fixture()
def entorno_sku():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)
    Base.metadata.create_all(bind=motor)

    bd = Sesion()
    try:
        ejecutar_semilla(bd)
        ejecutar_semilla_finanzas(bd)
        ejecutar_semilla_contabilidad(bd)
        admin = bd.query(Usuario).filter(Usuario.usuario == "admin").first()
        if admin:
            admin.debe_cambiar_clave = False
            bd.commit()
    finally:
        bd.close()

    def obtener_bd_prueba():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = obtener_bd_prueba
    with TestClient(app) as client:
        yield client, Sesion
    app.dependency_overrides.clear()


def _login_admin(cliente: TestClient) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"usuario": "admin", "clave": "MegaLaptop2026!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_generar_sku_limpio_tildes_espacios_simbolos_y_prefijos() -> None:
    assert generar_sku_desde_descripcion(None, "Batería Dell 3190 Original") == "BAT-DELL-3190-ORIGINAL"
    assert generar_sku_desde_descripcion(None, "Batería Dell 3190 Original", "BAT") == "BAT-DELL-3190-ORIGINAL"
    assert (
        generar_sku_desde_descripcion(None, "Memoria RAM DDR4 8GB Kingston", "RAM")
        == "RAM-DDR4-8GB-KINGSTON"
    )
    assert (
        generar_sku_desde_descripcion(None, "Cargador Lenovo 65W Tipo C!", "CARG")
        == "CARG-LENOVO-65W-TIPO-C"
    )
    assert (
        generar_sku_desde_descripcion(None, "Disco SSD de 512GB para Laptop (NVMe)", "SSD")
        == "SSD-512GB-LAPTOP-NVME"
    )
    # Longitud máxima legible sin terminar en guion
    largo = generar_sku_desde_descripcion(
        None, "Adaptador Universal de Corriente 19.5V 65W Punta Fina Azul Especial", "CARG"
    )
    assert len(largo) <= 28
    assert not largo.endswith("-")


def test_duplicados_correlativo_02_y_sku_manual_respetado(entorno_sku) -> None:
    cliente, _Sesion = entorno_sku
    cab = _login_admin(cliente)

    # 1. Vista previa en tiempo real
    r_prev = cliente.get(
        "/api/inventario/componentes/sugerir-sku",
        params={"descripcion": "Batería Dell 3190 Original", "categoria": "BAT"},
        headers=cab,
    )
    assert r_prev.status_code == 200, r_prev.text
    assert r_prev.json()["sku_sugerido"] == "BAT-DELL-3190-ORIGINAL"

    # 2. Crear primer componente sin SKU -> BAT-DELL-3190-ORIGINAL
    r1 = cliente.post(
        "/api/inventario/componentes",
        headers=cab,
        json={
            "descripcion": "Batería Dell 3190 Original",
            "tipo": "COMPONENTE",
            "categoria": "BAT",
            "precio_promo_usd": 35.0,
        },
    )
    assert r1.status_code == 201, r1.text
    assert r1.json()["sku"] == "BAT-DELL-3190-ORIGINAL"

    # 3. Crear segundo componente con descripción equivalente y SKU vacío -> BAT-DELL-3190-ORIGINAL-02
    r2 = cliente.post(
        "/api/inventario/componentes",
        headers=cab,
        json={
            "sku": "",
            "descripcion": "Batería para Dell 3190 Original",
            "tipo": "COMPONENTE",
            "categoria": "BAT",
            "precio_promo_usd": 36.0,
        },
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["sku"] == "BAT-DELL-3190-ORIGINAL-02"

    # 4. Respeto de SKU manual cuando el usuario sí lo ingresa
    r3 = cliente.post(
        "/api/catalogo",
        headers=cab,
        json={
            "sku": "MI-SKU-MANUAL-99",
            "descripcion": "Mouse Inalámbrico Logitech M185",
            "tipo": "ACCESORIO",
            "categoria": "ACC",
            "precio_promo_usd": 18.0,
        },
    )
    assert r3.status_code == 201, r3.text
    assert r3.json()["sku"] == "MI-SKU-MANUAL-99"

    # 5. SKU manual duplicado sigue rechazándose con 409
    r_dup = cliente.post(
        "/api/catalogo",
        headers=cab,
        json={
            "sku": "MI-SKU-MANUAL-99",
            "descripcion": "Otro Mouse",
            "tipo": "ACCESORIO",
            "categoria": "ACC",
            "precio_promo_usd": 18.0,
        },
    )
    assert r_dup.status_code == 409


def test_carga_masiva_xlsx_con_sku_vacio_genera_skus_unicos(entorno_sku) -> None:
    cliente, Sesion = entorno_sku
    cab = _login_admin(cliente)

    bd = Sesion()
    try:
        suc = bd.query(Sucursal).filter(Sucursal.nombre.ilike("%cristal%")).first() or bd.query(Sucursal).first()
        suc_id = suc.id
    finally:
        bd.close()

    wb = Workbook()
    ws = wb.active
    ws.title = "Datos"
    ws.append(
        ["sku", "descripcion", "categoria", "serial", "cantidad", "costo_unitario_usd", "precio_venta_usd", "estado_inicial", "nota"]
    )
    ws.append(["", "Cargador Lenovo 65W Tipo C", "CARG", "", 5, 12.0, 25.0, "DISPONIBLE", "Lote 1"])
    ws.append(["", "Cargador Lenovo 65W Tipo C", "CARG", "", 3, 12.5, 25.0, "DISPONIBLE", "Lote 2"])
    ws.append(["", "Memoria RAM DDR4 8GB Kingston", "RAM", "", 10, 15.0, 30.0, "DISPONIBLE", "Memorias"])
    ws.append(["SKU-MANUAL-XLSX", "Funda Neopreno 14 Pulgadas", "ACC", "", 8, 4.0, 10.0, "DISPONIBLE", "Manual"])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    r_conf = cliente.post(
        "/api/logistica/importar/COMPRA_NACIONAL/confirmar",
        headers=cab,
        data={
            "almacen_destino_id": str(suc_id),
            "proveedor_nombre": "Importadora Componentes VE",
            "referencia_factura": "FAC-SKU-001",
        },
        files={
            "archivo": (
                "componentes_sin_sku.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_conf.status_code == 201, r_conf.text
    assert r_conf.json()["filas_procesadas"] == 4

    bd = Sesion()
    try:
        skus = {a.sku for a in bd.query(CatalogoArticulo).all()}
        assert "CARG-LENOVO-65W-TIPO-C" in skus
        assert "CARG-LENOVO-65W-TIPO-C-02" in skus
        assert "RAM-DDR4-8GB-KINGSTON" in skus
        assert "SKU-MANUAL-XLSX" in skus
    finally:
        bd.close()
