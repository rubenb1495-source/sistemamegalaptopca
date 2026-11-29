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
from app.modelos import OrigenTasa, RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import Equipo, EstadoEquipo
from app.rutas.tasas import obtener_fecha_hoy
from app.rutas.vueltos_y_metas import asegurar_equipos_ventas_base
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.servicios.tasas_externas import parsear_html_bcv


@pytest.fixture()
def entorno_nivelacion():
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
        asegurar_equipos_ventas_base(bd)

        admin = bd.query(Usuario).filter(Usuario.usuario == "admin").first()
        if admin:
            admin.debe_cambiar_clave = False
        hoy = obtener_fecha_hoy()
        if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
            bd.add(
                TasaDiaria(
                    fecha=hoy,
                    fecha_valor_bcv=hoy,
                    tasa_bcv=Decimal("52.0000"),
                    tasa_usdt=Decimal("62.0000"),
                    recargo_porcentaje=Decimal("20.00"),
                    recargo_confirmado=True,
                    origen=OrigenTasa.MANUAL.value,
                    fuente_tasa="BCV_OFICIAL",
                )
            )
        suc = bd.query(Sucursal).filter(Sucursal.nombre.ilike("%free%")).first() or bd.query(Sucursal).first()
        lider = Usuario(
            nombre="Lider Ventas Prueba",
            usuario="liderventas",
            correo="liderventas@megalaptop.com",
            clave_hash=generar_hash_clave("Lider1234!"),
            rol=RolUsuario.LIDER_VENTAS.value,
            sucursal_id=suc.id if suc else None,
            tiene_acceso=True,
            debe_cambiar_clave=False,
            activo=True,
        )
        bd.add(lider)
        eq1 = Equipo(
            serial="SN-CASHEA-001",
            modelo="Lenovo ThinkPad T14",
            categoria="Laptop",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("300.00"),
            precio_promo_usd=Decimal("500.00"),
        )
        eq2 = Equipo(
            serial="SN-VUELTO-001",
            modelo="Dell Latitude 5420",
            categoria="Laptop",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("250.00"),
            precio_promo_usd=Decimal("400.00"),
        )
        bd.add_all([eq1, eq2])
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


def _login(cliente: TestClient, usuario: str, clave: str) -> dict[str, str]:
    r = cliente.post("/api/auth/login", json={"usuario": usuario, "clave": clave})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_parsear_html_bcv_directo_con_fecha_valor() -> None:
    html_sample = """
    <div id="dolar" class="col-sm-12">
      <div class="centrado"><strong> 54,87650000 </strong></div>
    </div>
    <div class="pull-right dinpro center">
      Fecha Valor: <span property="dc:date" datatype="xsd:dateTime" content="2026-11-30T00:00:00-04:00" class="date-display-single">Lunes, 30 Noviembre 2026</span>
    </div>
    """
    tasa, fecha_v = parsear_html_bcv(html_sample)
    assert tasa == Decimal("54.8765")
    assert fecha_v == date(2026, 11, 30)


def test_importaciones_lotes_y_regenerar_clave_aliases(entorno_nivelacion) -> None:
    cliente, Sesion = entorno_nivelacion
    cab_admin = _login(cliente, "admin", "MegaLaptop2026!")

    r_lotes = cliente.get("/api/importaciones/lotes", headers=cab_admin)
    assert r_lotes.status_code == 200, r_lotes.text
    assert isinstance(r_lotes.json(), list)

    bd = Sesion()
    try:
        lider = bd.query(Usuario).filter(Usuario.usuario == "liderventas").first()
        lider_id = lider.id
    finally:
        bd.close()

    r_regen = cliente.post(f"/api/usuarios/{lider_id}/regenerar-clave", headers=cab_admin, json={})
    assert r_regen.status_code == 200, r_regen.text
    data_regen = r_regen.json()
    assert data_regen["debe_cambiar_password"] is True
    assert data_regen["debe_cambiar_clave"] is True
    assert len(data_regen["clave_temporal"]) >= 8


def test_cashea_orden_obligatoria_filtro_edicion_admin_y_vuelto_pm_usdt(entorno_nivelacion) -> None:
    cliente, Sesion = entorno_nivelacion
    cab_admin = _login(cliente, "admin", "MegaLaptop2026!")
    cab_lider = _login(cliente, "liderventas", "Lider1234!")

    bd = Sesion()
    try:
        suc = bd.query(Sucursal).filter(Sucursal.nombre.ilike("%free%")).first() or bd.query(Sucursal).first()
        eq_cashea = bd.query(Equipo).filter(Equipo.serial == "SN-CASHEA-001").first()
        eq_vuelto = bd.query(Equipo).filter(Equipo.serial == "SN-VUELTO-001").first()
        inst_usd = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.moneda == "USD").first()
        inst_bs = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.moneda == "BS").first()
        inst_cashea = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre.ilike("%cashea%")).first()
        assert inst_cashea is not None and inst_usd is not None and inst_bs is not None
        suc_id, eq_c_id, eq_v_id = suc.id, eq_cashea.id, eq_vuelto.id
        usd_id, bs_id, cashea_id = inst_usd.id, inst_bs.id, inst_cashea.id
    finally:
        bd.close()

    # 1. Venta Cashea SIN numero_orden_cashea ni referencia -> 422
    r_fail = cliente.post(
        "/api/ventas",
        headers=cab_admin,
        json={
            "sucursal_id": suc_id,
            "items": [{"equipo_id": eq_c_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": usd_id, "monto_moneda_origen": 240},
                {"instrumento_id": cashea_id, "monto_moneda_origen": 360},
            ],
            "sin_cargador": True,
            "motivo_sin_cargador": "Prueba sin cargador",
        },
    )
    assert r_fail.status_code == 422, r_fail.text

    # 2. Venta Cashea CON numero_orden_cashea -> 201
    r_ok = cliente.post(
        "/api/ventas",
        headers=cab_admin,
        json={
            "sucursal_id": suc_id,
            "items": [{"equipo_id": eq_c_id, "cantidad": 1}],
            "pagos": [
                {"instrumento_id": usd_id, "monto_moneda_origen": 240},
                {"instrumento_id": cashea_id, "monto_moneda_origen": 360},
            ],
            "numero_orden_cashea": "CSH-2026-9901",
            "sin_cargador": True,
            "motivo_sin_cargador": "Prueba",
        },
    )
    assert r_ok.status_code == 201, r_ok.text

    # 3. Filtrar por orden_cashea y editar orden (ADMIN sí, LIDER_VENTAS no)
    r_list = cliente.get("/api/finanzas/cashea?orden_cashea=CSH-2026-9901", headers=cab_admin)
    assert r_list.status_code == 200, r_list.text
    items_c = r_list.json()["items"]
    assert len(items_c) == 1
    reg_id = items_c[0]["id"]
    assert items_c[0]["numero_orden_cashea"] == "CSH-2026-9901"

    r_forbid = cliente.patch(
        f"/api/finanzas/cashea/{reg_id}/orden",
        headers=cab_lider,
        json={"numero_orden_cashea": "CSH-HACK"},
    )
    assert r_forbid.status_code == 403

    r_patch = cliente.patch(
        f"/api/finanzas/cashea/{reg_id}/orden",
        headers=cab_admin,
        json={"numero_orden_cashea": "CSH-2026-9901-CORREGIDA"},
    )
    assert r_patch.status_code == 200, r_patch.text
    assert r_patch.json()["numero_orden_cashea"] == "CSH-2026-9901-CORREGIDA"

    # 4. Venta con Vuelto en Bs por Pago Móvil a tasa USDT (62.00)
    r_vta_vpm = cliente.post(
        "/api/ventas",
        headers=cab_admin,
        json={
            "sucursal_id": suc_id,
            "items": [{"equipo_id": eq_v_id, "cantidad": 1}],
            "pagos": [{"instrumento_id": usd_id, "monto_moneda_origen": 400}],
            "vuelto_pago_movil": {
                "monto_usd": 20.0,
                "telefono_destino": "04141234567",
                "cedula_destino": "V-20123456",
                "banco_destino": "Banesco",
            },
            "sin_cargador": True,
            "motivo_sin_cargador": "Prueba vuelto",
        },
    )
    assert r_vta_vpm.status_code == 201, r_vta_vpm.text

    r_vueltos = cliente.get("/api/administracion/vueltos?estado=PENDIENTE", headers=cab_admin)
    assert r_vueltos.status_code == 200, r_vueltos.text
    v_items = r_vueltos.json()["items"]
    assert len(v_items) == 1
    assert v_items[0]["monto_usd"] == pytest.approx(20.0)
    assert v_items[0]["tasa_usdt_aplicada"] == pytest.approx(62.0)
    assert v_items[0]["monto_bs"] == pytest.approx(1240.0)  # 20 * 62

    # Marcar vuelto como PAGADO
    v_id = v_items[0]["id"]
    r_pagar = cliente.post(
        f"/api/administracion/vueltos/{v_id}/pagar",
        headers=cab_admin,
        json={"instrumento_pago_id": bs_id, "referencia_pago": "PM-887766"},
    )
    assert r_pagar.status_code == 200, r_pagar.text
    assert r_pagar.json()["estado"] == "PAGADO"

    # 5. Equipos, Metas ($20,000), Dashboard Vivo y Excel (.xlsx) accesibles por LIDER_VENTAS
    r_metas = cliente.get("/api/ventas/equipos-metas", headers=cab_lider)
    assert r_metas.status_code == 200, r_metas.text
    assert r_metas.json()["meta_global_usd"] == pytest.approx(20000.0)
    assert len(r_metas.json()["equipos"]) == 2

    r_vivo = cliente.get("/api/ventas/dashboard-vivo", headers=cab_lider)
    assert r_vivo.status_code == 200, r_vivo.text
    assert r_vivo.json()["cantidad_ventas_periodo"] == 2

    r_xlsx = cliente.get("/api/ventas/reporte-excel", headers=cab_lider)
    assert r_xlsx.status_code == 200, r_xlsx.text
    assert "spreadsheetml" in r_xlsx.headers.get("content-type", "")
    assert r_xlsx.content[:2] == b"PK"

    # 6. Balance General debe cuadrar con diferencia $0.00
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=cab_admin)
    assert r_bal.status_code == 200, r_bal.text
    bal = r_bal.json()
    assert bal["ecuacion_cuadrada"] is True
    assert bal.get("diferencia", bal.get("diferencia_usd", 0.0)) == pytest.approx(0.0)
