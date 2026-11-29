from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import Usuario
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def cliente_staging():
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

    def _override():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_health_expone_entorno_y_protege_reset_en_produccion(
    cliente_staging: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. Por defecto APP_ENV -> production
    monkeypatch.delenv("APP_ENV", raising=False)
    r_prod = cliente_staging.get("/api/health")
    assert r_prod.status_code == 200
    assert r_prod.json()["entorno"] == "production"

    r_login = cliente_staging.post(
        "/api/auth/login", json={"usuario": "admin", "clave": "MegaLaptop2026!"}
    )
    cab = {"Authorization": f"Bearer {r_login.json()['token']}"}

    # En producción, reset-cero SIN frase de confirmación debe fallar (400)
    r_blk = cliente_staging.post(
        "/api/apertura/reset-cero",
        headers=cab,
        json={"password": "MegaLaptop2026!", "frase_confirmacion": ""},
    )
    assert r_blk.status_code == 400

    # 2. En staging, /api/health devuelve "staging" y permite reset rápido sin frase
    monkeypatch.setenv("APP_ENV", "staging")
    r_stg = cliente_staging.get("/api/health")
    assert r_stg.status_code == 200
    assert r_stg.json()["entorno"] == "staging"

    r_ok = cliente_staging.post(
        "/api/apertura/reset-cero",
        headers=cab,
        json={"password": "MegaLaptop2026!", "frase_confirmacion": ""},
    )
    assert r_ok.status_code == 200, r_ok.text
