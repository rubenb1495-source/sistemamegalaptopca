from __future__ import annotations

from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401 — registra todos los modelos en Base.metadata
from app.base_datos import Base
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario, TipoMovimientoInventario
from app.rutas.inventario_exportar import exportar_inventario_unificado


@pytest.fixture()
def bd_prueba():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    bd = SessionLocal()
    try:
        suc = Sucursal(nombre="Almacén Cristal")
        bd.add(suc)
        bd.flush()

        director = Usuario(
            nombre="Director Test",
            correo="dir@test.com",
            clave_hash="x",
            rol=RolUsuario.DIRECCION.value,
            activo=True,
        )
        asesora = Usuario(
            nombre="Asesora Test",
            correo="ase@test.com",
            clave_hash="x",
            rol=RolUsuario.ASESORA.value,
            activo=True,
        )
        tecnico = Usuario(
            nombre="Tecnico Test",
            correo="tec@test.com",
            clave_hash="x",
            rol=RolUsuario.TECNICO.value,
            activo=True,
        )
        bd.add_all([director, asesora, tecnico])
        bd.flush()

        # 1. Equipo serializado
        eq = Equipo(
            serial="EXP-SN-001",
            modelo="Lenovo ThinkPad T495",
            configuracion="Ryzen 5 / 16GB / 512GB",
            ubicacion_id=suc.id,
            estante_ubicacion="A-01",
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("180.00"),
            costo_flete_usd=Decimal("10.00"),
            primer_costo_usd=Decimal("190.00"),
            costo_taller_usd=Decimal("15.00"),
            costo_final_usd=Decimal("205.00"),
            precio_promo_usd=Decimal("350.00"),
        )
        bd.add(eq)

        # 2. Componente
        art_comp = CatalogoArticulo(
            sku="SSD-M2-256",
            descripcion="Disco SSD M.2 256GB",
            tipo=TipoArticulo.COMPONENTE.value,
            categoria="Almacenamiento",
            stock_minimo=5,
            activo=True,
        )
        bd.add(art_comp)
        bd.flush()
        bd.add(
            CatalogoPrecio(
                articulo_id=art_comp.id,
                precio_promo_usd=Decimal("25.00"),
                costo_referencia_usd=Decimal("12.00"),
                fecha_vigencia=date(2026, 12, 1),
            )
        )
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                articulo_id=art_comp.id,
                sucursal_id=suc.id,
                cantidad=10,
                costo_unitario_usd=Decimal("12.00"),
                usuario_id=director.id,
            )
        )

        # 3. Accesorio
        art_acc = CatalogoArticulo(
            sku="CARG-TIPO-C-65W",
            descripcion="Cargador USB-C 65W Original",
            tipo=TipoArticulo.ACCESORIO.value,
            categoria="Cargadores",
            stock_minimo=3,
            activo=True,
        )
        bd.add(art_acc)
        bd.flush()
        bd.add(
            CatalogoPrecio(
                articulo_id=art_acc.id,
                precio_promo_usd=Decimal("20.00"),
                costo_referencia_usd=Decimal("8.50"),
                fecha_vigencia=date(2026, 12, 1),
            )
        )
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                articulo_id=art_acc.id,
                sucursal_id=suc.id,
                cantidad=4,
                costo_unitario_usd=Decimal("8.50"),
                usuario_id=director.id,
            )
        )
        bd.commit()
        yield bd, director, asesora, tecnico
    finally:
        bd.close()


def test_exportar_todos_excel_con_costo_y_sin_costo(bd_prueba):
    bd, director, _, _ = bd_prueba

    # 1. CON COSTO (4 pestañas y valoraciones exactas)
    resp_con = exportar_inventario_unificado(
        formato="xlsx", con_costo=True, tipo="todos",
        ubicacion_id=None, estado=None, proceso=None, estante=None, busqueda=None,
        usuario_actual=director, bd=bd,
    )
    assert resp_con.status_code == 200
    assert "Inventario_MegaLaptop_Completo_ConCosto_" in resp_con.headers["Content-Disposition"]
    wb = load_workbook(BytesIO(resp_con.body), data_only=False)
    assert wb.sheetnames == ["Resumen", "Equipos", "Componentes", "Accesorios"]

    ws_res = wb["Resumen"]
    assert ws_res["D5"].value == 205.0   # Equipo: $205
    assert ws_res["D6"].value == 120.0   # Componente: 10 * $12 = $120
    assert ws_res["D7"].value == 34.0    # Accesorio: 4 * $8.50 = $34
    assert str(ws_res["D8"].value).startswith("=SUM(")

    # 2. SIN COSTO (ninguna columna de costo en ninguna hoja)
    resp_sin = exportar_inventario_unificado(
        formato="xlsx", con_costo=False, tipo="todos",
        ubicacion_id=None, estado=None, proceso=None, estante=None, busqueda=None,
        usuario_actual=director, bd=bd,
    )
    wb_sin = load_workbook(BytesIO(resp_sin.body), data_only=False)
    for nombre in wb_sin.sheetnames:
        ws = wb_sin[nombre]
        headers = [ws.cell(row=4, column=c).value or "" for c in range(1, ws.max_column + 1)]
        for h in headers:
            assert "costo" not in h.lower(), f"Columna de costo filtrada en {nombre}: {h}"


@pytest.mark.parametrize("tipo", ["equipos", "componentes", "accesorios", "todos"])
@pytest.mark.parametrize("formato", ["xlsx", "pdf"])
def test_exportar_todos_los_tipos_y_formatos(bd_prueba, tipo, formato):
    bd, director, _, _ = bd_prueba
    resp = exportar_inventario_unificado(
        formato=formato, con_costo=False, tipo=tipo,
        ubicacion_id=None, estado=None, proceso=None, estante=None, busqueda=None,
        usuario_actual=director, bd=bd,
    )
    assert resp.status_code == 200
    if formato == "pdf":
        assert resp.body.startswith(b"%PDF")
    else:
        wb = load_workbook(BytesIO(resp.body))
        assert len(wb.sheetnames) >= 1


def test_seguridad_rol_con_costo_bloqueado(bd_prueba):
    bd, _, asesora, tecnico = bd_prueba

    # Asesora y Técnico bloqueados con 403 si piden con_costo=True
    for usr in (asesora, tecnico):
        with pytest.raises(HTTPException) as exc:
            exportar_inventario_unificado(
                formato="xlsx", con_costo=True, tipo="equipos",
                ubicacion_id=None, estado=None, proceso=None, estante=None, busqueda=None,
                usuario_actual=usr, bd=bd,
            )
        assert exc.value.status_code == 403

        # Pero SÍ pueden exportar Sin Costo
        ok = exportar_inventario_unificado(
            formato="pdf", con_costo=False, tipo="equipos",
            ubicacion_id=None, estado=None, proceso=None, estante=None, busqueda=None,
            usuario_actual=usr, bd=bd,
        )
        assert ok.status_code == 200
        assert ok.body.startswith(b"%PDF")
