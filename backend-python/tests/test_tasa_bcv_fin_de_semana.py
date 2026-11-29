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
from app.modelos import OrigenTasa, Sucursal, TasaDiaria, Usuario
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import Equipo, EstadoEquipo
from app.rutas import tasas as ruta_tasas
from app.rutas import ventas as ruta_ventas
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.servicios.tasas_externas import (
    FERIADOS_BANCARIOS_ADICIONALES,
    calcular_fecha_valor_bcv,
    formatear_etiqueta_vigencia_bcv,
)


@pytest.fixture()
def entorno_fin_semana():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)
    Base.metadata.create_all(bind=motor)

    bd_seed = Sesion()
    try:
        ejecutar_semilla(bd_seed)
        ejecutar_semilla_finanzas(bd_seed)
        ejecutar_semilla_contabilidad(bd_seed)
        admin = bd_seed.query(Usuario).filter(Usuario.usuario == "admin").first()
        if admin is not None:
            admin.debe_cambiar_clave = False
            bd_seed.commit()
    finally:
        bd_seed.close()

    def obtener_bd_prueba():
        bd = Sesion()
        try:
            yield bd
        finally:
            bd.close()

    app.dependency_overrides[obtener_bd] = obtener_bd_prueba
    with TestClient(app) as client:
        yield client, Sesion
    app.dependency_overrides.clear()


def _login_admin(cliente: TestClient) -> dict[str, str]:
    resp = cliente.post(
        "/api/auth/login",
        json={"usuario": "admin", "clave": "MegaLaptop2026!"},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


def test_calculo_fecha_valor_viernes_sabado_domingo_y_lunes_feriado() -> None:
    viernes = date(2026, 11, 27)   # Viernes
    sabado = date(2026, 11, 28)    # Sábado
    domingo = date(2026, 11, 29)   # Domingo
    lunes = date(2026, 11, 30)     # Lunes
    martes = date(2026, 12, 1)     # Martes

    assert calcular_fecha_valor_bcv(viernes) == viernes
    assert calcular_fecha_valor_bcv(sabado) == lunes
    assert calcular_fecha_valor_bcv(domingo) == lunes
    assert formatear_etiqueta_vigencia_bcv(sabado, lunes) == "Próximo día hábil: Lun 30/11"

    # Simular lunes feriado -> debe avanzar al martes
    assert calcular_fecha_valor_bcv(sabado, feriados_extra={lunes}) == martes
    assert calcular_fecha_valor_bcv(domingo, feriados_extra={lunes}) == martes
    assert formatear_etiqueta_vigencia_bcv(sabado, martes) == "Próximo día hábil: Mar 01/12"


def test_viernes_usa_tasa_viernes_y_sabado_domingo_usan_tasa_lunes(
    entorno_fin_semana, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, Sesion = entorno_fin_semana
    cab = _login_admin(cliente)

    viernes = date(2026, 11, 27)
    sabado = date(2026, 11, 28)
    domingo = date(2026, 11, 29)
    lunes = date(2026, 11, 30)

    # Sembrar tasa del viernes (50.00) y tasa publicada el viernes en la tarde con fecha valor del lunes (54.00)
    bd = Sesion()
    try:
        bd.add_all(
            [
                TasaDiaria(
                    fecha=viernes,
                    fecha_valor_bcv=viernes,
                    tasa_bcv=Decimal("50.0000"),
                    tasa_usdt=Decimal("60.0000"),
                    recargo_porcentaje=Decimal("10.00"),
                    recargo_confirmado=True,
                    origen=OrigenTasa.MANUAL.value,
                    fuente_tasa="MANUAL",
                ),
                TasaDiaria(
                    fecha=lunes,
                    fecha_valor_bcv=lunes,
                    tasa_bcv=Decimal("54.0000"),
                    tasa_usdt=Decimal("64.8000"),
                    recargo_porcentaje=Decimal("12.00"),
                    recargo_confirmado=True,
                    origen=OrigenTasa.AUTOMATICO.value,
                    fuente_tasa="API_VIVO",
                ),
            ]
        )
        bd.commit()
    finally:
        bd.close()

    # 1. En viernes -> debe devolver la tasa del viernes (50.00)
    monkeypatch.setattr(ruta_tasas, "obtener_fecha_hoy", lambda: viernes)
    r_vie = cliente.get("/api/tasas/hoy", headers=cab)
    assert r_vie.status_code == 200
    d_vie = r_vie.json()
    assert d_vie["tasa_bcv"] == pytest.approx(50.0)
    assert d_vie["fecha_valor_bcv"] == viernes.isoformat()
    assert d_vie["es_tasa_proximo_dia_habil"] is False

    # 2. En sábado -> debe activar la tasa del lunes (54.00) y NO la del viernes (50.00)
    monkeypatch.setattr(ruta_tasas, "obtener_fecha_hoy", lambda: sabado)
    r_sab = cliente.get("/api/tasas/hoy", headers=cab)
    assert r_sab.status_code == 200
    d_sab = r_sab.json()
    assert d_sab["tasa_bcv"] == pytest.approx(54.0)
    assert d_sab["fecha_operacion"] == sabado.isoformat()
    assert d_sab["fecha_valor_bcv"] == lunes.isoformat()
    assert d_sab["es_tasa_proximo_dia_habil"] is True
    assert "Lun 30/11" in d_sab["etiqueta_vigencia_bcv"]

    # 3. En domingo -> también debe usar la tasa del lunes (54.00)
    monkeypatch.setattr(ruta_tasas, "obtener_fecha_hoy", lambda: domingo)
    r_dom = cliente.get("/api/tasas/hoy", headers=cab)
    assert r_dom.status_code == 200
    d_dom = r_dom.json()
    assert d_dom["tasa_bcv"] == pytest.approx(54.0)
    assert d_dom["fecha_valor_bcv"] == lunes.isoformat()
    assert d_dom["es_tasa_proximo_dia_habil"] is True


def test_lunes_feriado_usa_tasa_del_martes(
    entorno_fin_semana, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, Sesion = entorno_fin_semana
    cab = _login_admin(cliente)

    sabado = date(2026, 11, 28)
    lunes = date(2026, 11, 30)
    martes = date(2026, 12, 1)

    FERIADOS_BANCARIOS_ADICIONALES.add(lunes)
    try:
        bd = Sesion()
        try:
            bd.add(
                TasaDiaria(
                    fecha=martes,
                    fecha_valor_bcv=martes,
                    tasa_bcv=Decimal("56.5000"),
                    tasa_usdt=Decimal("67.8000"),
                    recargo_porcentaje=Decimal("15.00"),
                    recargo_confirmado=True,
                    origen=OrigenTasa.AUTOMATICO.value,
                    fuente_tasa="API_VIVO",
                )
            )
            bd.commit()
        finally:
            bd.close()

        monkeypatch.setattr(ruta_tasas, "obtener_fecha_hoy", lambda: sabado)
        r = cliente.get("/api/tasas/hoy", headers=cab)
        assert r.status_code == 200
        d = r.json()
        assert d["tasa_bcv"] == pytest.approx(56.5)
        assert d["fecha_valor_bcv"] == martes.isoformat()
        assert "Mar 01/12" in d["etiqueta_vigencia_bcv"]
    finally:
        FERIADOS_BANCARIOS_ADICIONALES.discard(lunes)


def test_venta_sabado_usa_tasa_lunes_y_balance_cuadra_en_cero(
    entorno_fin_semana, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, Sesion = entorno_fin_semana
    cab = _login_admin(cliente)

    sabado = date(2026, 11, 28)
    lunes = date(2026, 11, 30)

    monkeypatch.setattr(ruta_tasas, "obtener_fecha_hoy", lambda: sabado)
    monkeypatch.setattr(ruta_ventas, "obtener_fecha_hoy", lambda: sabado)

    # Confirmar apertura del sábado con tasa del lunes (BCV 55.00, USDT 66.00, recargo 10%)
    r_conf = cliente.post(
        "/api/tasas/hoy/confirmar",
        headers=cab,
        json={
            "porcentaje_recargo": 10.0,
            "tasa_bcv": 55.0,
            "tasa_usdt": 66.0,
            "fecha_valor_bcv": lunes.isoformat(),
        },
    )
    assert r_conf.status_code == 200, r_conf.text
    assert r_conf.json()["fecha_valor_bcv"] == lunes.isoformat()

    bd = Sesion()
    try:
        suc = bd.query(Sucursal).filter(Sucursal.nombre == "MegaLaptop Free Market").first()
        inst_bs = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.moneda == "BS").first()
        eq = Equipo(
            serial="SAB-BCV-001",
            modelo="Dell Latitude 5420",
            configuracion="i5/16/256",
            estado=EstadoEquipo.LISTO.value,
            ubicacion_id=suc.id,
            costo_compra_usd=Decimal("200.00"),
            primer_costo_usd=Decimal("200.00"),
            costo_final_usd=Decimal("200.00"),
            precio_promo_usd=Decimal("300.00"),
        )
        bd.add(eq)
        bd.commit()
        suc_id, inst_bs_id, eq_id = suc.id, inst_bs.id, eq.id
    finally:
        bd.close()

    # Venta de $300 promo con recargo 10% = $330 regular -> a tasa BCV lunes (55.00) son Bs 18,150.00
    r_vta = cliente.post(
        "/api/ventas",
        headers=cab,
        json={
            "sucursal_id": suc_id,
            "fecha": sabado.isoformat(),
            "items": [{"equipo_id": eq_id, "cantidad": 1}],
            "pagos": [{"instrumento_id": inst_bs_id, "monto_moneda_origen": 18150.00, "referencia": "PM-SAB-01"}],
            "sin_cargador": True,
            "motivo_sin_cargador": "Prueba fin de semana",
        },
    )
    assert r_vta.status_code == 201, r_vta.text
    vta = r_vta.json()
    assert vta["tasa_bcv_snapshot"] == pytest.approx(55.0)
    assert vta["total_regular_usd"] == pytest.approx(330.0)
    assert vta["estado"] == "CUADRADA"

    # Verificar Balance General cuadrado a $0.00
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=cab)
    assert r_bal.status_code == 200, r_bal.text
    bal = r_bal.json()
    assert bal["ecuacion_cuadrada"] is True
    assert abs(float(bal["diferencia_cuadre_usd"])) < 0.01
