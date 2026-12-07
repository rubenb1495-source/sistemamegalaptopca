"""Pruebas integrales de practicidad operativa (Prioridad 1) en MegaLaptop."""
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
from app.modelos import RolUsuario, Sucursal, Usuario  # noqa: E402
from app.modelos_admin import FacturaGastoFiscal  # noqa: E402
from app.modelos_finanzas import (  # noqa: E402
    EstadoVenta,
    ExtractoBancario,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
)
from app.seguridad import crear_token_acceso  # noqa: E402
from test_fase5 import cliente  # noqa: E402, F401


def _sesion():
    return next(app.dependency_overrides[obtener_bd]())


def _headers_dir(bd) -> dict[str, str]:
    u_dir = (
        bd.query(Usuario)
        .filter(Usuario.rol == RolUsuario.DIRECCION.value, Usuario.activo.is_(True))
        .first()
    )
    assert u_dir is not None
    return {"Authorization": f"Bearer {crear_token_acceso(u_dir)}"}


def test_prioridad1_corregir_venta_cxc_tesoreria_gastos_y_conciliacion(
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
        inst_usd = (
            bd.query(InstrumentoFinanciero)
            .filter(
                InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value,
                InstrumentoFinanciero.activo.is_(True),
            )
            .first()
        )
        assert inst_usd is not None
        inst_bs = (
            bd.query(InstrumentoFinanciero)
            .filter(
                InstrumentoFinanciero.moneda == MonedaInstrumento.BS.value,
                InstrumentoFinanciero.activo.is_(True),
            )
            .first()
        )
        assert inst_bs is not None

        # 1. Crear venta + pago para probar corrección rápida
        v = Venta(
            numero_venta="N-TEST-P1-001",
            sucursal_id=suc.id,
            fecha=date(2026, 12, 1),
            tasa_bcv_aplicada=Decimal("50.00"),
            tasa_usdt_aplicada=Decimal("55.00"),
            total_promo_usd=Decimal("500.00"),
            total_regular_usd=Decimal("550.00"),
            estado=EstadoVenta.CUADRADA.value,
            creado_por_id=u_dir.id,
        )
        bd.add(v)
        bd.flush()
        p_vta = Pago(
            venta_id=v.id,
            instrumento_id=inst_usd.id,
            fecha=date(2026, 12, 1),
            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
            tipo_documento=TipoDocumentoPago.VENTA.value,
            monto_moneda_origen=Decimal("500.00"),
            moneda=inst_usd.moneda,
            tasa_bcv_dia=Decimal("50.00"),
            tasa_usdt_dia=Decimal("55.00"),
            usd_nominal=Decimal("500.00"),
            usd_real=Decimal("500.00"),
            cubre_promo_usd=Decimal("500.00"),
            referencia="REF-ORIG",
        )
        bd.add(p_vta)

        # Gasto fiscal para editar/eliminar
        gasto = FacturaGastoFiscal(
            rif_proveedor="J-12345678-9",
            razon_social="Proveedor Prueba P1",
            numero_factura="FAC-P1-001",
            fecha_emision=date(2026, 12, 1),
            categoria="Servicios",
            tasa_bcv_fecha=Decimal("50.00"),
            monto_total_bs=Decimal("2500.00"),
            monto_total_usd=Decimal("50.00"),
            estado="PENDIENTE",
        )
        bd.add(gasto)

        # Extracto bancario para registrar-y-conciliar
        ext = ExtractoBancario(
            instrumento_id=inst_bs.id,
            fecha=date(2026, 12, 2),
            referencia="COM-BCO-999",
            descripcion="Comisión mantenimiento POS",
            monto_con_signo=Decimal("-250.00"),
            conciliado=False,
        )
        bd.add(ext)
        bd.commit()
        venta_id, pago_id, gasto_id, ext_id = v.id, p_vta.id, gasto.id, ext.id
        inst_usd_id = inst_usd.id
    finally:
        bd.close()

    # 1. Corregir venta
    r_corr = cliente.patch(
        f"/api/ventas/{venta_id}/corregir",
        headers=headers,
        json={
            "fecha": "2026-12-03",
            "pagos": [{"pago_id": pago_id, "referencia": "REF-CORREGIDA"}],
        },
    )
    assert r_corr.status_code == 200, r_corr.text
    assert r_corr.json()["fecha"] == "2026-12-03"

    # 2. Alta manual CxC + Editar + Excel
    r_cxc = cliente.post(
        "/api/finanzas/cuentas-por-cobrar",
        headers=headers,
        json={
            "cliente_nombre": "Cliente CxC Manual Test",
            "monto_original_usd": 120.0,
            "nro_nota_anterior": "ANT-009",
            "observaciones": "Saldo pendiente prueba",
        },
    )
    assert r_cxc.status_code == 201, r_cxc.text
    cxc_id = r_cxc.json()["id"]

    r_cxc_edit = cliente.patch(
        f"/api/finanzas/cuentas-por-cobrar/{cxc_id}",
        headers=headers,
        json={"saldo_pendiente_usd": 80.0, "observaciones": "Ajustado"},
    )
    assert r_cxc_edit.status_code == 200, r_cxc_edit.text
    assert r_cxc_edit.json()["saldo_pendiente_usd"] == 80.0

    r_cxc_xlsx = cliente.get("/api/finanzas/cuentas-por-cobrar/excel", headers=headers)
    assert r_cxc_xlsx.status_code == 200
    assert "MegaLaptop" in r_cxc_xlsx.headers.get("content-disposition", "")

    # 3. Tesorería: movimiento directo + anulación + Excel
    r_mov = cliente.post(
        "/api/finanzas/tesoreria/movimiento-directo",
        headers=headers,
        json={
            "instrumento_id": inst_usd_id,
            "tipo_movimiento": "INGRESO",
            "monto_moneda_origen": 45.5,
            "categoria": "APORTE_SOCIO",
            "referencia": "MOV-TEST-1",
            "nota": "Ingreso de prueba",
        },
    )
    assert r_mov.status_code == 201, r_mov.text
    mov_id = r_mov.json()["id"]

    r_del_mov = cliente.delete(f"/api/finanzas/tesoreria/movimientos/{mov_id}", headers=headers)
    assert r_del_mov.status_code == 200, r_del_mov.text

    r_tes_xlsx = cliente.get("/api/finanzas/tesoreria/excel", headers=headers)
    assert r_tes_xlsx.status_code == 200
    assert "MegaLaptop" in r_tes_xlsx.headers.get("content-disposition", "")

    # 4. Gasto: editar + eliminar
    r_g_edit = cliente.patch(
        f"/api/finanzas/gastos/{gasto_id}",
        headers=headers,
        json={"categoria": "Internet", "monto_total_usd": 65.0},
    )
    assert r_g_edit.status_code == 200, r_g_edit.text
    assert r_g_edit.json()["monto_total_usd"] == 65.0

    r_g_del = cliente.delete(f"/api/finanzas/gastos/{gasto_id}", headers=headers)
    assert r_g_del.status_code == 200, r_g_del.text

    # 5. Conciliación: registrar y conciliar en un clic
    r_conc = cliente.post(
        f"/api/finanzas/conciliacion/extractos/{ext_id}/registrar-y-conciliar",
        headers=headers,
        json={
            "categoria": "COMISION_BANCARIA",
            "nota": "Comisión POS",
            "registrar_como_gasto": True,
        },
    )
    assert r_conc.status_code == 200, r_conc.text
    assert r_conc.json()["gasto_id"] is not None
