"""Pruebas integrales de practicidad operativa (Prioridad 2) en MegaLaptop."""
from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.base_datos import obtener_bd  # noqa: E402
from app.main import app  # noqa: E402
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TipoArticulo, Usuario  # noqa: E402
from app.modelos_contabilidad import PrestamoFinanciamiento  # noqa: E402
from app.modelos_logistica import Equipo, EstadoEquipo  # noqa: E402
from app.seguridad import crear_token_acceso  # noqa: E402
from test_fase5 import cliente  # noqa: E402, F401


def _sesion():
    return next(app.dependency_overrides[obtener_bd]())


def test_prioridad2_prestamos_cierre_inventario_y_catalogo(
    cliente: TestClient,  # noqa: F811
) -> None:
    bd = _sesion()
    try:
        u_dir = (
            bd.query(Usuario)
            .filter(Usuario.rol == RolUsuario.DIRECCION.value, Usuario.activo.is_(True))
            .first()
        )
        assert u_dir is not None
        headers = {"Authorization": f"Bearer {crear_token_acceso(u_dir)}"}
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        assert suc is not None

        pr = PrestamoFinanciamiento(
            codigo="PREST-P2-001",
            acreedor="Acreedor Prueba P2",
            concepto="Capital trabajo",
            fecha_desembolso=date(2026, 12, 1),
            capital_original_usd=Decimal("1000.00"),
            saldo_capital_usd=Decimal("1000.00"),
            tasa_interes_mensual_pct=Decimal("2.50"),
            estado="ACTIVO",
        )
        bd.add(pr)

        eq = Equipo(
            serial="SN-P2-TEST-001",
            modelo="Lenovo ThinkPad T14",
            configuracion="i5 / 16GB / 512GB",
            categoria="Laptop",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            precio_promo_usd=Decimal("420.00"),
            costo_compra_usd=Decimal("280.00"),
            costo_final_usd=Decimal("280.00"),
        )
        bd.add(eq)

        art = CatalogoArticulo(
            sku="SKU-P2-TEST-01",
            descripcion="SSD NVMe 512GB Prueba",
            tipo=TipoArticulo.COMPONENTE.value,
            categoria="Almacenamiento",
            stock_minimo=3,
            activo=True,
        )
        bd.add(art)
        bd.flush()
        bd.add(
            CatalogoPrecio(
                articulo_id=art.id,
                precio_promo_usd=Decimal("45.00"),
                costo_referencia_usd=Decimal("25.00"),
                fecha_vigencia=date(2026, 12, 1),
            )
        )
        bd.commit()
        pr_id, eq_id, art_id = pr.id, eq.id, art.id
    finally:
        bd.close()

    # 1. Préstamos: editar + Excel + eliminar
    r_pr_edit = cliente.patch(
        f"/api/finanzas/prestamos/{pr_id}",
        headers=headers,
        json={"acreedor": "Acreedor Actualizado", "tasa_interes_mensual_pct": 3.0},
    )
    assert r_pr_edit.status_code == 200, r_pr_edit.text
    assert r_pr_edit.json()["acreedor"] == "Acreedor Actualizado"

    r_pr_xlsx = cliente.get("/api/finanzas/prestamos/excel", headers=headers)
    assert r_pr_xlsx.status_code == 200
    assert "MegaLaptop" in r_pr_xlsx.headers.get("content-disposition", "")

    r_pr_del = cliente.delete(f"/api/finanzas/prestamos/{pr_id}", headers=headers)
    assert r_pr_del.status_code == 200, r_pr_del.text

    # 2. Cierres de caja: Excel
    r_cierre_xlsx = cliente.get("/api/finanzas/cierre-caja/excel", headers=headers)
    assert r_cierre_xlsx.status_code == 200
    assert "MegaLaptop" in r_cierre_xlsx.headers.get("content-disposition", "")

    # 3. Inventario equipos: editar + Excel
    r_eq_edit = cliente.patch(
        f"/api/inventario/equipos/{eq_id}",
        headers=headers,
        json={"precio_promo_usd": 450.0, "grado_estetico": "GRADO A+"},
    )
    assert r_eq_edit.status_code == 200, r_eq_edit.text
    assert r_eq_edit.json()["precio_promo_usd"] == 450.0

    r_eq_xlsx = cliente.get("/api/inventario/equipos/excel", headers=headers)
    assert r_eq_xlsx.status_code == 200
    assert "MegaLaptop" in r_eq_xlsx.headers.get("content-disposition", "")

    # 4. Catálogo: editar + Excel
    r_art_edit = cliente.patch(
        f"/api/catalogo/{art_id}",
        headers=headers,
        json={"descripcion": "SSD NVMe 512GB Gen4", "precio_promo_usd": 52.0},
    )
    assert r_art_edit.status_code == 200, r_art_edit.text
    assert r_art_edit.json()["descripcion"] == "SSD NVMe 512GB Gen4"

    r_art_xlsx = cliente.get("/api/catalogo/excel", headers=headers)
    assert r_art_xlsx.status_code == 200
    assert "MegaLaptop" in r_art_xlsx.headers.get("content-disposition", "")
