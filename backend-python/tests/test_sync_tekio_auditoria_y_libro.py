from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.base_datos import SesionLocal
from app.main import app
from app.modelos import Sucursal
from app.modelos_finanzas import (
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoMovimientoPago,
)


def _login_admin(cliente: TestClient) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"correo": "admin", "clave": "MegaLaptop2026!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_auditoria_editar_y_quitar_serial_mal_tipeado() -> None:
    with TestClient(app) as cliente:
        h = _login_admin(cliente)
        sucs = cliente.get("/api/sucursales", headers=h).json()
        assert sucs
        suc_id = sucs[0]["id"]

        r_aud = cliente.post(
            "/api/logistica/auditoria-inventario",
            headers=h,
            json={"sucursal_id": suc_id, "conteo_ciego": False, "observaciones": "Test edit/delete"},
        )
        assert r_aud.status_code == 201, r_aud.text
        aud_id = r_aud.json()["id"]

        # Escanear un serial sobrante mal tipeado
        r_scan = cliente.post(
            f"/api/logistica/auditoria-inventario/{aud_id}/escanear-serial",
            headers=h,
            json={"serial": "SERIAL-MAL-999"},
        )
        assert r_scan.status_code == 200, r_scan.text

        det_resp = cliente.get(f"/api/logistica/auditoria-inventario/{aud_id}", headers=h).json()
        det_sobrante = next(
            (d for d in det_resp["detalles"] if (d.get("serial") or "") == "SERIAL-MAL-999"),
            None,
        )
        assert det_sobrante is not None

        # Editar serial mal tipeado
        r_edit = cliente.patch(
            f"/api/logistica/auditoria-inventario/{aud_id}/detalles/{det_sobrante['id']}",
            headers=h,
            json={"serial": "SERIAL-CORREGIDO-999", "observacion": "Tipeo corregido"},
        )
        assert r_edit.status_code == 200, r_edit.text
        assert r_edit.json()["serial"] == "SERIAL-CORREGIDO-999"

        # Quitar sobrante mal tipeado
        r_del = cliente.delete(
            f"/api/logistica/auditoria-inventario/{aud_id}/detalles/{det_sobrante['id']}",
            headers=h,
        )
        assert r_del.status_code == 200, r_del.text
        assert r_del.json()["eliminado"] is True


def test_libro_movimientos_bancos_y_cajas() -> None:
    with TestClient(app) as cliente:
        h = _login_admin(cliente)
        r = cliente.get("/api/finanzas/tesoreria/libro-movimientos", headers=h)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "saldos_cuentas" in body
        assert "movimientos" in body
        assert "resumen" in body
        assert isinstance(body["saldos_cuentas"], list)

        # Filtro por búsqueda y tipo
        r2 = cliente.get(
            "/api/finanzas/tesoreria/libro-movimientos?tipo_movimiento=INGRESO&busqueda=prueba",
            headers=h,
        )
        assert r2.status_code == 200, r2.text
        assert "resumen" in r2.json()


def test_cierre_recibir_caja_no_deja_efectivo_tienda_negativo() -> None:
    with TestClient(app) as cliente:
        h = _login_admin(cliente)
        bd = SesionLocal()
        try:
            suc = bd.query(Sucursal).first()
            assert suc is not None
            suc_id = suc.id
        finally:
            bd.close()

        r_c = cliente.post(
            "/api/cierre-diario/cerrar",
            headers=h,
            json={
                "fecha": date(2026, 11, 20).isoformat(),
                "sucursal_id": suc_id,
                "efectivo_declarado_usd": 120.0,
                "observaciones": "Cierre historico prueba",
            },
        )
        if r_c.status_code in (200, 201):
            cierre_id = r_c.json()["id"]
            r_rec = cliente.post(
                f"/api/cierre-diario/{cierre_id}/recibir-caja",
                headers=h,
                json={"monto_usd": 120.0, "observacion": "Test sin saldo negativo"},
            )
            assert r_rec.status_code == 200, r_rec.text

            bd = SesionLocal()
            try:
                inst = (
                    bd.query(InstrumentoFinanciero)
                    .filter(InstrumentoFinanciero.nombre.ilike("%efectivo tienda%"))
                    .first()
                )
                if inst is not None:
                    pagos = (
                        bd.query(Pago)
                        .filter(
                            Pago.instrumento_id == inst.id,
                            Pago.anulado.is_(False),
                            Pago.estado_verificacion != "ANULADO",
                        )
                        .all()
                    )
                    saldo = Decimal(str(getattr(inst, "saldo_inicial", 0) or 0))
                    for p in pagos:
                        v = Decimal(str(p.monto_moneda_origen or 0))
                        saldo = (saldo - v) if p.tipo_movimiento == TipoMovimientoPago.EGRESO.value else (saldo + v)
                    assert saldo >= Decimal("0.00")
            finally:
                bd.close()
