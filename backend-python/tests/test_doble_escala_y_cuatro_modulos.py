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
from app.modelos import EstadoSucursal, RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_finanzas import EstadoComision, EstadoVenta, OrigenVenta, Venta
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


@pytest.fixture()
def entorno():
    motor = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=motor)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    def _override():
        bd = Sesion()
        try:
            yield bd
        finally:
            bd.close()

    app.dependency_overrides[obtener_bd] = _override
    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    ejecutar_semilla_contabilidad(bd)

    hoy = date.today()
    if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("50.00"),
                tasa_usdt=Decimal("55.00"),
                recargo_porcentaje=Decimal("20.00"),
            )
        )
        bd.commit()

    cliente = TestClient(app)
    r_login = cliente.post("/api/auth/login", json={"correo": "admin", "clave": "MegaLaptop2026!"})
    assert r_login.status_code == 200, r_login.text
    h_admin = {"Authorization": f"Bearer {r_login.json()['token']}"}

    yield cliente, h_admin, bd
    bd.close()
    app.dependency_overrides.clear()


def test_doble_escala_comisiones_ficha_y_calculo_dinamico(entorno):
    cliente, h_admin, bd = entorno
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()
    hoy = date.today()

    # 1. Guardar y leer sueldo_base_usd, comision_pasillo_pct y comision_leads_pct en ASESORA, ENCARGADO_TIENDA y LIDER_VENTAS
    creados: dict[str, int] = {}
    for rol, nombre, sueldo, p_pas, p_lead in (
        ("ASESORA", "Asesora Doble Escala", 220.0, 2.5, 9.5),
        ("ENCARGADO_TIENDA", "Encargado Doble Escala", 350.0, 4.0, 7.5),
        ("LIDER_VENTAS", "Lider Doble Escala", 450.0, 3.0, 6.0),
    ):
        r = cliente.post(
            "/api/nomina/nuevo-ingreso",
            headers=h_admin,
            json={
                "nombre": nombre,
                "rol": rol,
                "sucursal_id": suc.id if suc else None,
                "sueldo_base_usd": sueldo,
                "comision_pasillo_pct": p_pas,
                "comision_leads_pct": p_lead,
                "tiene_acceso": False,
            },
        )
        assert r.status_code == 201, r.text
        data = r.json()
        assert data["sueldo_base_usd"] == pytest.approx(sueldo, abs=0.01)
        assert data["comision_pasillo_pct"] == pytest.approx(p_pas, abs=0.01)
        assert data["comision_leads_pct"] == pytest.approx(p_lead, abs=0.01)
        creados[rol] = data["usuario_id"]

        r_f = cliente.get(f"/api/nomina/ficha/{data['usuario_id']}", headers=h_admin)
        assert r_f.status_code == 200
        paq = r_f.json()["paquete_salarial"]
        assert paq["comision_pasillo_pct"] == pytest.approx(p_pas, abs=0.01)
        assert paq["comision_leads_pct"] == pytest.approx(p_lead, abs=0.01)

    # 2. Motor dinámico de comisiones usa exactamente los % de la ficha (2.5% Pasillo vs 9.5% Lead para la asesora)
    as_id = creados["ASESORA"]
    admin_u = bd.query(Usuario).first()
    bd.add_all([
        Venta(
            numero_venta="VTA-ESC-001",
            sucursal_id=suc.id,
            fecha=hoy,
            asesor_id=as_id,
            creado_por_id=admin_u.id,
            origen_venta=OrigenVenta.PASILLO.value,
            total_promo_usd=Decimal("400.00"),
            total_regular_usd=Decimal("480.00"),
            estado=EstadoVenta.CUADRADA.value,
            estado_comision=EstadoComision.PENDIENTE.value,
        ),
        Venta(
            numero_venta="VTA-ESC-002",
            sucursal_id=suc.id,
            fecha=hoy,
            asesor_id=as_id,
            creado_por_id=admin_u.id,
            origen_venta=OrigenVenta.LEAD.value,
            total_promo_usd=Decimal("400.00"),
            total_regular_usd=Decimal("480.00"),
            estado=EstadoVenta.CUADRADA.value,
            estado_comision=EstadoComision.PENDIENTE.value,
        ),
    ])
    bd.commit()

    r_pas = cliente.get(
        f"/api/ventas/lider/comisiones?desde={hoy.isoformat()}&hasta={hoy.isoformat()}&asesor_id={as_id}&origen_venta=PASILLO",
        headers=h_admin,
    )
    assert r_pas.status_code == 200
    assert r_pas.json()["totales"]["comision_total_usd"] == pytest.approx(10.00, abs=0.01)  # 2.5% de $400

    r_lead = cliente.get(
        f"/api/ventas/lider/comisiones?desde={hoy.isoformat()}&hasta={hoy.isoformat()}&asesor_id={as_id}&origen_venta=LEAD",
        headers=h_admin,
    )
    assert r_lead.status_code == 200
    assert r_lead.json()["totales"]["comision_total_usd"] == pytest.approx(38.00, abs=0.01)  # 9.5% de $400


def test_rbac_cuatro_modulos_admin_200_y_operativos_403(entorno):
    cliente, h_admin, bd = entorno
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()

    asesora = Usuario(
        nombre="Asesora RBAC 4M",
        correo="asesora_4m@megalaptop.ve",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id if suc else None,
        activo=True,
    )
    bd.add(asesora)
    bd.commit()
    r_al = cliente.post("/api/auth/login", json={"correo": "asesora_4m@megalaptop.ve", "clave": "Clave123!"})
    h_op = {"Authorization": f"Bearer {r_al.json()['token']}"}

    # Rutas representativas de los 4 módulos: Fiscal, Laboral, Contable, Auditoría
    rutas_admin = (
        "/api/admin/fiscal/retenciones",       # Fiscal
        "/api/admin/nominas/deudas-empleados", # Laboral
        "/api/contabilidad/balance-general",   # Contable
        "/api/admin/auditoria",                # Auditoría
    )
    for ruta in rutas_admin:
        assert cliente.get(ruta, headers=h_admin).status_code == 200, f"Admin falló en {ruta}"
        assert cliente.get(ruta, headers=h_op).status_code == 403, f"Operativo no bloqueado en {ruta}"
