from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import (
    CatalogoArticulo,
    EstadoSucursal,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_contabilidad import AsientoDetalle
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    HistorialProcesoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.logistica import calcular_stock_componente, obtener_bodega
from app.seguridad import generar_hash_clave
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas
from app.servicios.tabulador_precios import asegurar_semilla_tabulador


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
    asegurar_semilla_tabulador(bd)

    hoy = date(2026, 12, 29)
    if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("949.2226"),
                tasa_usdt=Decimal("1123.2900"),
                recargo_porcentaje=Decimal("15.00"),
            )
        )

    bodega = obtener_bodega(bd)
    if bodega is None:
        bodega = Sucursal(
            nombre="Almacén Cristal",
            codigo="CRISTAL",
            es_bodega=True,
            estado=EstadoSucursal.ACTIVA.value,
        )
        bd.add(bodega)
        bd.flush()

    tec = Usuario(
        nombre="Tecnico Auditoria",
        correo="tec.auditoria@megalaptop.local",
        clave_hash=generar_hash_clave("ClaveTest123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=bodega.id,
        activo=True,
    )
    bd.add(tec)

    art_eq = CatalogoArticulo(
        sku="EQ-DELL-5420",
        descripcion="Dell Latitude 5420 Base",
        tipo=TipoArticulo.EQUIPO.value,
        activo=True,
    )
    art_ram = CatalogoArticulo(
        sku="RAM-DDR4-8GB-TEST",
        descripcion="Memoria RAM 8GB DDR4",
        tipo=TipoArticulo.COMPONENTE.value,
        activo=True,
    )
    bd.add_all([art_eq, art_ram])
    bd.flush()

    # Ingresar stock inicial de 5 RAM DDR4 a $15.00 en Almacén Cristal
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.COMPRA.value,
            articulo_id=art_ram.id,
            equipo_id=None,
            sucursal_id=bodega.id,
            cantidad=5,
            costo_unitario_usd=Decimal("15.00"),
            documento_ref="COMP-INIT-RAM",
            motivo="Stock inicial test auditoria",
            usuario_id=None,
        )
    )

    eq1 = Equipo(
        serial="SN-AUD-ESP-001",
        articulo_id=art_eq.id,
        modelo="Dell Latitude 5420 Original",
        configuracion="Intel Core i5-1145G7 / 8GB / 256GB",
        marca_cpu="INTEL",
        familia_cpu="CORE_I5",
        generacion_cpu="11va",
        ram_gb=8,
        ssd_gb=256,
        pantalla_pulgadas='14"',
        ubicacion_id=bodega.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("180.00"),
        costo_flete_usd=Decimal("10.00"),
        primer_costo_usd=Decimal("190.00"),
        costo_final_usd=Decimal("190.00"),
    )
    eq2 = Equipo(
        serial="SN-AUD-HOSP-002",
        articulo_id=art_eq.id,
        modelo="Lenovo ThinkPad T14 Original",
        ubicacion_id=bodega.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("200.00"),
        primer_costo_usd=Decimal("200.00"),
        costo_final_usd=Decimal("200.00"),
    )
    eq3 = Equipo(
        serial="SN-AUD-CEM-003",
        articulo_id=art_eq.id,
        modelo="HP EliteBook 840 Original",
        ubicacion_id=bodega.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("120.00"),
        primer_costo_usd=Decimal("120.00"),
        costo_final_usd=Decimal("120.00"),
    )
    bd.add_all([eq1, eq2, eq3])
    bd.commit()

    cliente = TestClient(app)
    tok_admin = cliente.post(
        "/api/auth/login", json={"correo": "admin", "clave": "MegaLaptop2026!"}
    ).json()["access_token"]
    tok_tec = cliente.post(
        "/api/auth/login",
        json={"correo": "tec.auditoria@megalaptop.local", "clave": "ClaveTest123!"},
    ).json()["access_token"]

    yield {
        "cliente": cliente,
        "bd": bd,
        "hdr_admin": {"Authorization": f"Bearer {tok_admin}"},
        "hdr_tec": {"Authorization": f"Bearer {tok_tec}"},
        "bodega_id": bodega.id,
        "art_eq_id": art_eq.id,
        "art_ram_id": art_ram.id,
        "eq1_id": eq1.id,
        "eq2_id": eq2.id,
        "eq3_id": eq3.id,
    }

    bd.close()
    app.dependency_overrides.clear()


def test_preparacion_especial_inmutabilidad_modelo_y_cierre_vendible(entorno):
    cliente: TestClient = entorno["cliente"]
    bd = entorno["bd"]
    hdr_admin = entorno["hdr_admin"]
    eq1_id = entorno["eq1_id"]
    art_eq_id = entorno["art_eq_id"]
    art_ram_id = entorno["art_ram_id"]

    r = cliente.post(
        "/api/taller/preparaciones",
        headers=hdr_admin,
        json={
            "equipo_id": eq1_id,
            "tipo": "ESPECIAL",
            "pago_tecnico_usd": 8.00,
            "resultado": "LISTO",
            "nota": "Reconstrucción de bisagra + upgrade RAM",
            "componentes_usados": [{"articulo_id": art_ram_id, "cantidad": 1}],
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["resultado"] == "LISTO"
    assert data["costo_componentes_usd"] == 15.0
    assert data["comision_preparacion_usd"] == 8.0
    assert data["costo_final_usd"] == 213.0  # 190 + 15 + 8

    bd.expire_all()
    eq1 = bd.query(Equipo).filter(Equipo.id == eq1_id).first()
    assert eq1 is not None
    # Inmutabilidad estricta de ficha base
    assert eq1.modelo == "Dell Latitude 5420 Original"
    assert eq1.articulo_id == art_eq_id
    assert float(eq1.costo_compra_usd) == 180.0
    assert float(eq1.primer_costo_usd) == 190.0
    # Precio promocional actualizado automáticamente por Tabulador 2026 al pasar a LISTO
    assert eq1.precio_tabulador_usd is not None and float(eq1.precio_tabulador_usd) > 0
    assert float(eq1.precio_promo_usd) == float(eq1.precio_tabulador_usd)

    # Partida doble global en $0.00
    tot_debe, tot_haber = bd.query(
        func.coalesce(func.sum(AsientoDetalle.debe_usd), 0),
        func.coalesce(func.sum(AsientoDetalle.haber_usd), 0),
    ).first()
    assert Decimal(str(tot_debe)) == Decimal(str(tot_haber))
    assert Decimal(str(tot_debe)) > Decimal("0")


def test_requisicion_aprobacion_obligatoria_stock_y_devolucion(entorno):
    cliente: TestClient = entorno["cliente"]
    bd = entorno["bd"]
    hdr_admin = entorno["hdr_admin"]
    hdr_tec = entorno["hdr_tec"]
    bodega_id = entorno["bodega_id"]
    art_ram_id = entorno["art_ram_id"]
    eq2_id = entorno["eq2_id"]

    stock_inicial = calcular_stock_componente(bd, art_ram_id, bodega_id)
    assert stock_inicial == 5

    # 1. Técnico crea requisición ligada al serial -> estado PENDIENTE, stock INTACTO
    r_crea = cliente.post(
        "/api/compras/requisiciones-repuestos",
        headers=hdr_tec,
        json={
            "serial_equipo": "SN-AUD-HOSP-002",
            "articulo_id": art_ram_id,
            "cantidad": 2,
            "prioridad": "ALTA",
            "observaciones_tecnico": "Requiere 2 módulos RAM DDR4",
        },
    )
    assert r_crea.status_code == 201, r_crea.text
    req = r_crea.json()
    assert req["estado"] == "PENDIENTE"
    assert req["serial_equipo"] == "SN-AUD-HOSP-002"
    assert req["stock_descontado"] is False
    assert calcular_stock_componente(bd, art_ram_id, bodega_id) == 5

    # 2. Técnico intenta auto-aprobar -> BLOQUEADO (HTTP 403)
    r_forb = cliente.post(
        f"/api/compras/requisiciones-repuestos/{req['id']}/aprobar",
        headers=hdr_tec,
    )
    assert r_forb.status_code == 403
    assert calcular_stock_componente(bd, art_ram_id, bodega_id) == 5

    # 3. Dirección aprueba -> descuenta 2 unidades de stock y suma $30 al equipo
    r_apr = cliente.post(
        f"/api/compras/requisiciones-repuestos/{req['id']}/aprobar",
        headers=hdr_admin,
    )
    assert r_apr.status_code == 200, r_apr.text
    assert r_apr.json()["estado"] == "APROBADO"
    assert r_apr.json()["stock_descontado"] is True
    assert calcular_stock_componente(bd, art_ram_id, bodega_id) == 3

    bd.expire_all()
    eq2 = bd.query(Equipo).filter(Equipo.id == eq2_id).first()
    assert float(eq2.costo_componentes_usd) == 30.0
    assert float(eq2.costo_final_usd) == 230.0
    assert eq2.modelo == "Lenovo ThinkPad T14 Original"

    # 4. Devolución de componente no utilizado -> restaura stock a 5 y revierte $30 del equipo
    r_dev = cliente.post(
        f"/api/compras/requisiciones-repuestos/{req['id']}/devolver?motivo=Slot+danado",
        headers=hdr_admin,
    )
    assert r_dev.status_code == 200, r_dev.text
    assert r_dev.json()["estado"] == "DEVUELTO"
    assert r_dev.json()["stock_descontado"] is False
    assert calcular_stock_componente(bd, art_ram_id, bodega_id) == 5

    bd.expire_all()
    eq2 = bd.query(Equipo).filter(Equipo.id == eq2_id).first()
    assert float(eq2.costo_componentes_usd) == 0.0
    assert float(eq2.costo_final_usd) == 200.0

    # Partida doble global sigue en $0.00
    tot_debe, tot_haber = bd.query(
        func.coalesce(func.sum(AsientoDetalle.debe_usd), 0),
        func.coalesce(func.sum(AsientoDetalle.haber_usd), 0),
    ).first()
    assert Decimal(str(tot_debe)) == Decimal(str(tot_haber))


def test_cierre_preparacion_hospital_y_cementerio(entorno):
    cliente: TestClient = entorno["cliente"]
    bd = entorno["bd"]
    hdr_admin = entorno["hdr_admin"]
    eq2_id = entorno["eq2_id"]
    eq3_id = entorno["eq3_id"]

    # Hospital (Incidencias)
    r_hosp = cliente.post(
        "/api/taller/preparaciones",
        headers=hdr_admin,
        json={
            "equipo_id": eq2_id,
            "tipo": "ESTANDAR",
            "resultado": "HOSPITAL",
            "nota": "Falta teclado español",
            "repuestos_faltantes": [{"descripcion": "Teclado T14 ES", "cantidad": 1}],
        },
    )
    assert r_hosp.status_code == 201, r_hosp.text
    assert r_hosp.json()["resultado"] == "HOSPITAL"

    # Cementerio
    r_cem = cliente.post(
        "/api/taller/preparaciones",
        headers=hdr_admin,
        json={
            "equipo_id": eq3_id,
            "tipo": "ESTANDAR",
            "resultado": "CEMENTERIO",
            "nota": "Placa madre en corto irreparable",
        },
    )
    assert r_cem.status_code == 201, r_cem.text
    assert r_cem.json()["resultado"] == "CEMENTERIO"

    bd.expire_all()
    eq2 = bd.query(Equipo).filter(Equipo.id == eq2_id).first()
    eq3 = bd.query(Equipo).filter(Equipo.id == eq3_id).first()
    assert eq2.estado == EstadoEquipo.HOSPITAL.value
    assert eq3.estado == EstadoEquipo.CEMENTERIO.value
    assert eq2.modelo == "Lenovo ThinkPad T14 Original"
    assert eq3.modelo == "HP EliteBook 840 Original"
    assert bd.query(HistorialProcesoEquipo).filter(HistorialProcesoEquipo.equipo_id == eq2_id).count() >= 1
    assert bd.query(HistorialProcesoEquipo).filter(HistorialProcesoEquipo.equipo_id == eq3_id).count() >= 1
