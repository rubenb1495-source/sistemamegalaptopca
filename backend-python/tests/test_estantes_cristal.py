from __future__ import annotations

import io
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_admin import AuditLog
from app.modelos_logistica import Equipo, EstadoEquipo, HistorialProcesoEquipo
from app.seguridad import crear_token_acceso


@pytest.fixture()
def entorno_estantes():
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
    suc_cristal = Sucursal(nombre="Almacén Cristal")
    suc_tienda = Sucursal(nombre="MegaLaptop Free Market")
    bd.add_all([suc_cristal, suc_tienda])
    bd.flush()

    admin = Usuario(
        nombre="Admin Estantes",
        correo="admin.estantes@megalaptop.com",
        clave_hash="scrypt$test$test",
        rol=RolUsuario.DIRECCION.value,
        activo=True,
        sucursal_id=suc_cristal.id,
    )
    bd.add(admin)
    bd.flush()

    art = CatalogoArticulo(
        sku="LAP-DELL-5420",
        descripcion="Dell Latitude 5420",
        tipo=TipoArticulo.EQUIPO.value,
        categoria="Laptop",
        activo=True,
    )
    bd.add(art)
    bd.flush()

    eq1 = Equipo(
        serial="SN-CRISTAL-001",
        articulo_id=art.id,
        modelo="Dell Latitude 5420",
        configuracion="16GB / 512GB",
        ubicacion_id=suc_cristal.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        estante_ubicacion="A-01",
        costo_compra_usd=Decimal("180.00"),
        costo_final_usd=Decimal("195.00"),
        precio_promo_usd=Decimal("350.00"),
    )
    eq2 = Equipo(
        serial="SN-CRISTAL-002",
        articulo_id=art.id,
        modelo="Lenovo ThinkPad T14",
        configuracion="8GB / 256GB",
        ubicacion_id=suc_cristal.id,
        estado=EstadoEquipo.LISTO.value,
        estante_ubicacion=None,
        costo_compra_usd=Decimal("200.00"),
        costo_final_usd=Decimal("220.00"),
        precio_promo_usd=Decimal("390.00"),
    )
    eq_vendido = Equipo(
        serial="SN-CRISTAL-VENDIDO",
        articulo_id=art.id,
        modelo="HP EliteBook",
        ubicacion_id=suc_cristal.id,
        estado=EstadoEquipo.VENDIDO.value,
        costo_compra_usd=Decimal("150.00"),
    )
    eq_otra_sede = Equipo(
        serial="SN-TIENDA-999",
        articulo_id=art.id,
        modelo="Dell Precision 3551",
        ubicacion_id=suc_tienda.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("165.00"),
    )
    bd.add_all([eq1, eq2, eq_vendido, eq_otra_sede])
    suc_cristal_id = suc_cristal.id
    art_id = art.id
    token = crear_token_acceso(admin)
    bd.commit()
    bd.close()

    cliente = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}

    yield {
        "cliente": cliente,
        "headers": headers,
        "Sesion": Sesion,
        "suc_cristal_id": suc_cristal_id,
        "art_id": art_id,
    }

    app.dependency_overrides.clear()


def _construir_xlsx(filas: list[list[object]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Inventario_Cristal"
    ws.append(["MEGALAPTOP C.A. — Planilla Test"])
    ws.append(
        [
            "SERIAL",
            "SKU",
            "MODELO_DESCRIPCION",
            "ESTADO_PROCESO",
            "ESTANTE_ACTUAL",
            "NUEVO_ESTANTE",
            "OBSERVACION",
        ]
    )
    for f in filas:
        ws.append(f)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_descarga_plantilla_prellenada_almacen_cristal(entorno_estantes):
    cliente = entorno_estantes["cliente"]
    headers = entorno_estantes["headers"]

    resp = cliente.get("/api/inventario/almacen-cristal/plantilla-estantes", headers=headers)
    assert resp.status_code == 200, resp.text
    assert "spreadsheetml" in resp.headers["content-type"]

    wb = load_workbook(io.BytesIO(resp.content))
    assert wb.sheetnames == ["Inventario_Cristal", "Instrucciones"]

    ws = wb["Inventario_Cristal"]
    headers_row = [ws.cell(row=2, column=i).value for i in range(1, 8)]
    assert headers_row == [
        "SERIAL",
        "SKU",
        "MODELO_DESCRIPCION",
        "ESTADO_PROCESO",
        "ESTANTE_ACTUAL",
        "NUEVO_ESTANTE",
        "OBSERVACION",
    ]
    seriales_en_hoja = [ws.cell(row=r, column=1).value for r in range(3, ws.max_row + 1)]
    assert set(seriales_en_hoja) == {"SN-CRISTAL-001", "SN-CRISTAL-002"}
    assert "SN-CRISTAL-VENDIDO" not in seriales_en_hoja
    assert "SN-TIENDA-999" not in seriales_en_hoja


def test_validar_dry_run_y_aplicar_atomico_sin_perder_datos(entorno_estantes):
    cliente = entorno_estantes["cliente"]
    headers = entorno_estantes["headers"]
    Sesion = entorno_estantes["Sesion"]

    # 1. Dry-run con errores (duplicado, otra sede, inexistente, formato invalido)
    xlsx_err = _construir_xlsx(
        [
            ["SN-CRISTAL-001", "", "", "", "A-01", " a-01 ", ""],  # sin cambios
            ["SN-CRISTAL-002", "", "", "", "", " b-03 ", "Reubicado"],  # valido
            ["SN-CRISTAL-002", "", "", "", "", "C-01", ""],  # duplicado fila 5
            ["SN-NO-EXISTE", "", "", "", "", "A-02", ""],  # inexistente fila 6
            ["SN-TIENDA-999", "", "", "", "", "A-03", ""],  # otra sede fila 7
        ]
    )
    r_val = cliente.post(
        "/api/inventario/almacen-cristal/estantes/validar",
        headers=headers,
        files={"archivo": ("planilla.xlsx", io.BytesIO(xlsx_err), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_val.status_code == 200, r_val.text
    v = r_val.json()
    assert v["listos_count"] == 1
    assert v["sin_cambios_count"] == 1
    assert v["errores_count"] == 3
    assert v["puede_aplicar"] is False
    assert [e["fila"] for e in v["errores"]] == [5, 6, 7]

    # Confirmar que dry-run NO modifico la BD
    bd = Sesion()
    eq2_antes = bd.query(Equipo).filter(Equipo.serial == "SN-CRISTAL-002").first()
    assert eq2_antes.estante_ubicacion is None
    bd.close()

    # Confirmar que /aplicar bloquea con 400 cuando hay errores
    r_block = cliente.post(
        "/api/inventario/almacen-cristal/estantes/aplicar",
        headers=headers,
        files={"archivo": ("planilla.xlsx", io.BytesIO(xlsx_err), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_block.status_code == 400

    # 2. Planilla limpia -> Dry-run + Aplicar atomico
    xlsx_ok = _construir_xlsx(
        [
            ["SN-CRISTAL-001", "", "", "", "A-01", " e1-n2 ", "Nivel medio"],
            ["SN-CRISTAL-002", "", "", "", "", " b-03 ", "Pasillo B"],
        ]
    )
    r_val_ok = cliente.post(
        "/api/inventario/almacen-cristal/estantes/validar",
        headers=headers,
        files={"archivo": ("ok.xlsx", io.BytesIO(xlsx_ok), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_val_ok.status_code == 200
    assert r_val_ok.json()["puede_aplicar"] is True
    assert r_val_ok.json()["listos_count"] == 2

    r_app = cliente.post(
        "/api/inventario/almacen-cristal/estantes/aplicar",
        headers=headers,
        files={"archivo": ("ok.xlsx", io.BytesIO(xlsx_ok), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_app.status_code == 200, r_app.text
    res = r_app.json()
    assert res["ok"] is True
    assert res["actualizados_count"] == 2
    assert res["respaldo_anterior"] == {"SN-CRISTAL-001": "A-01", "SN-CRISTAL-002": None}

    # 3. Verificar integridad total: SOLO cambio estante_ubicacion; costos/estado/SKU/ubicacion intactos
    bd = Sesion()
    eq1 = bd.query(Equipo).filter(Equipo.serial == "SN-CRISTAL-001").first()
    eq2 = bd.query(Equipo).filter(Equipo.serial == "SN-CRISTAL-002").first()
    assert eq1.estante_ubicacion == "E1-N2"
    assert eq1.estado == EstadoEquipo.POR_PREPARAR.value
    assert Decimal(eq1.costo_compra_usd) == Decimal("180.00")
    assert Decimal(eq1.costo_final_usd) == Decimal("195.00")
    assert Decimal(eq1.precio_promo_usd) == Decimal("350.00")
    assert eq1.articulo_id == entorno_estantes["art_id"]
    assert eq1.ubicacion_id == entorno_estantes["suc_cristal_id"]

    assert eq2.estante_ubicacion == "B-03"
    assert eq2.estado == EstadoEquipo.LISTO.value
    assert Decimal(eq2.costo_compra_usd) == Decimal("200.00")

    hist = bd.query(HistorialProcesoEquipo).filter(HistorialProcesoEquipo.equipo_id == eq1.id).all()
    assert len(hist) == 1
    assert "Reestructuración Almacén Cristal" in hist[0].nota
    assert "A-01 → E1-N2" in hist[0].nota

    logs = bd.query(AuditLog).filter(AuditLog.accion == "REESTRUCTURACION_ESTANTES_CRISTAL").all()
    assert len(logs) == 1
    bd.close()
