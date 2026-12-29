from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import (
    CatalogoArticulo,
    CatalogoPrecio,
    EstadoSucursal,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    EstadoTraslado,
    MovimientoInventario,
    TipoMovimientoInventario,
    Traslado,
)
from app.modelos_prestamos_inventario import (
    EstadoPrestamoInventario,
    PrestamoInventario,
    PrestamoItem,
    TipoDestinatarioPrestamo,
    TipoItemPrestamo,
)
from app.modelos_taller import (
    CasoPostventa,
    EstadoCasoPostventa,
    TipoCasoPostventa,
)
from app.rutas.ventas import obtener_fecha_hoy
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

    hoy = obtener_fecha_hoy()
    ahora = datetime.now(timezone.utc)
    if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("950.0000"),
                tasa_usdt=Decimal("1120.0000"),
                recargo_porcentaje=Decimal("15.00"),
            )
        )

    sucs = bd.query(Sucursal).all()
    if len(sucs) < 2:
        s1 = Sucursal(nombre="Free Market", estado=EstadoSucursal.ACTIVA.value)
        s2 = Sucursal(nombre="Gran Bazar", estado=EstadoSucursal.ACTIVA.value)
        bd.add_all([s1, s2])
        bd.flush()
    else:
        s1, s2 = sucs[0], sucs[1]

    admin = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
    if admin is None:
        admin = Usuario(
            nombre="Admin Test",
            correo="admin.qr@megalaptop.local",
            clave_hash=generar_hash_clave("MegaLaptop2026!"),
            rol=RolUsuario.DIRECCION.value,
            activo=True,
        )
        bd.add(admin)
        bd.flush()

    eq1 = Equipo(
        serial="SN-QR-001",
        marca="Dell",
        modelo="Latitude 5420",
        configuracion="i5 11th / 16GB / 256GB",
        ram_gb=16,
        ssd_gb=256,
        ubicacion_id=s1.id,
        estado=EstadoEquipo.EN_PRESTAMO.value,
        costo_compra_usd=Decimal("160.00"),
        precio_promo_usd=Decimal("320.00"),
        fecha_recepcion=hoy,
    )
    bd.add(eq1)
    bd.flush()

    comp = CatalogoArticulo(
        sku="SKU-QR-BAT-01",
        descripcion="Batería Dell 5420 Original",
        tipo=TipoArticulo.COMPONENTE.value,
        categoria="Baterías",
    )
    bd.add(comp)
    bd.flush()
    bd.add(
        CatalogoPrecio(
            articulo_id=comp.id,
            precio_promo_usd=Decimal("45.00"),
            costo_referencia_usd=Decimal("22.00"),
            fecha_vigencia=hoy,
        )
    )
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
            articulo_id=comp.id,
            sucursal_id=s1.id,
            cantidad=5,
            costo_unitario_usd=Decimal("22.00"),
            documento_ref="INIT-QR",
            motivo="Stock inicial",
            usuario_id=admin.id,
        )
    )

    # 1. Préstamo vencido (ROJO) + Préstamo por vencer mañana (AMARILLO)
    pr_rojo = PrestamoInventario(
        codigo="PR-9001",
        tipo_destinatario=TipoDestinatarioPrestamo.CLIENTE.value,
        destinatario_nombre="Cliente Vencido",
        sede_origen_id=s1.id,
        responsable_id=admin.id,
        fecha_prestamo=hoy - timedelta(days=5),
        fecha_estimada_devolucion=hoy - timedelta(days=2),
        estado=EstadoPrestamoInventario.ACTIVO.value,
    )
    bd.add(pr_rojo)
    bd.flush()
    bd.add(
        PrestamoItem(
            prestamo_id=pr_rojo.id,
            tipo_item=TipoItemPrestamo.EQUIPO.value,
            equipo_id=eq1.id,
            serial=eq1.serial,
            descripcion=eq1.modelo,
            cantidad_prestada=1,
        )
    )

    pr_amarillo = PrestamoInventario(
        codigo="PR-9002",
        tipo_destinatario=TipoDestinatarioPrestamo.EMPLEADO_TECNICO.value,
        destinatario_nombre="Técnico Mañana",
        sede_origen_id=s1.id,
        responsable_id=admin.id,
        fecha_prestamo=hoy - timedelta(days=1),
        fecha_estimada_devolucion=hoy + timedelta(days=1),
        estado=EstadoPrestamoInventario.ACTIVO.value,
    )
    bd.add(pr_amarillo)
    bd.flush()
    bd.add(
        PrestamoItem(
            prestamo_id=pr_amarillo.id,
            tipo_item=TipoItemPrestamo.COMPONENTE.value,
            componente_id=comp.id,
            sku=comp.sku,
            descripcion=comp.descripcion,
            cantidad_prestada=1,
        )
    )

    # 2. Garantía >72h (ROJO) y Servicio Técnico >48h (AMARILLO)
    caso_gt = CasoPostventa(
        numero_caso="GT-9001",
        tipo=TipoCasoPostventa.GARANTIA.value,
        sucursal_id=s1.id,
        serial_o_codigo=eq1.serial,
        descripcion_equipo="Dell Latitude 5420",
        falla_reportada="No enciende",
        estado=EstadoCasoPostventa.EN_DIAGNOSTICO.value,
        fecha_ingreso=ahora - timedelta(hours=80),
    )
    caso_st = CasoPostventa(
        numero_caso="ST-9001",
        tipo=TipoCasoPostventa.SERVICIO.value,
        sucursal_id=s1.id,
        serial_o_codigo="SN-ST-002",
        descripcion_equipo="HP ProBook",
        falla_reportada="Cambio teclado",
        estado=EstadoCasoPostventa.RECIBIDO.value,
        fecha_ingreso=ahora - timedelta(hours=52),
    )
    bd.add_all([caso_gt, caso_st])

    # 3. Traslado >24h en tránsito (ROJO)
    tras = Traslado(
        numero_traslado="TRS-9001",
        origen_id=s1.id,
        destino_id=s2.id,
        estado=EstadoTraslado.EN_TRANSITO.value,
        enviado_por_id=admin.id,
        fecha_envio=ahora - timedelta(hours=30),
    )
    bd.add(tras)
    bd.commit()

    client = TestClient(app)
    login = client.post("/api/auth/login", json={"correo": admin.correo, "clave": "MegaLaptop2026!"})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    yield {
        "client": client,
        "headers": headers,
        "Sesion": Sesion,
        "eq1": eq1,
        "comp": comp,
        "pr_rojo": pr_rojo,
        "tras": tras,
    }

    bd.close()
    app.dependency_overrides.clear()


def test_motor_alertas_deduplicacion_autoresolucion_y_whatsapp(entorno):
    client = entorno["client"]
    hdr = entorno["headers"]

    # Primera evaluación: debe crear 5 alertas (2 préstamos, 1 garantía, 1 servicio, 1 traslado)
    r1 = client.post("/api/alertas/evaluar", headers=hdr)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["creadas"] == 5
    assert d1["total_activas"] == 5
    assert d1["total_criticas"] == 3  # pr_rojo, caso_gt, tras

    # Segunda evaluación repetida: NO debe duplicar (creadas == 0)
    r2 = client.post("/api/alertas/evaluar", headers=hdr)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["creadas"] == 0
    assert d2["total_activas"] == 5

    # Resumen WhatsApp agrupado
    r_wa = client.get("/api/alertas/resumen-whatsapp", headers=hdr)
    assert r_wa.status_code == 200
    wa = r_wa.json()
    assert "PR-9001" in wa["mensaje_whatsapp"]
    assert "GT-9001" in wa["mensaje_whatsapp"]
    assert "ST-9001" in wa["mensaje_whatsapp"]
    assert "TRS-9001" in wa["mensaje_whatsapp"]

    # Auto-resolución: cerramos el préstamo vencido y el traslado
    s = entorno["Sesion"]()
    p_db = s.query(PrestamoInventario).filter(PrestamoInventario.id == entorno["pr_rojo"].id).first()
    p_db.estado = EstadoPrestamoInventario.DEVUELTO.value
    t_db = s.query(Traslado).filter(Traslado.id == entorno["tras"].id).first()
    t_db.estado = EstadoTraslado.RECIBIDO.value
    s.commit()
    s.close()

    r3 = client.post("/api/alertas/evaluar", headers=hdr)
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["resueltas"] == 2
    assert d3["total_activas"] == 3


def test_qr_pdfs_individuales_masivos_y_lookup(entorno):
    client = entorno["client"]
    hdr = entorno["headers"]
    eq1 = entorno["eq1"]
    comp = entorno["comp"]

    # Evaluar primero para que existan alertas vinculadas
    client.post("/api/alertas/evaluar", headers=hdr)

    # PDF individual equipo
    r_eq = client.get(f"/api/qr/equipo/{eq1.serial}/etiqueta-pdf", headers=hdr)
    assert r_eq.status_code == 200
    assert r_eq.headers["content-type"] == "application/pdf"
    assert r_eq.content.startswith(b"%PDF")

    # PDF individual componente
    r_comp = client.get(f"/api/qr/componente/{comp.sku}/etiqueta-pdf?copias=2", headers=hdr)
    assert r_comp.status_code == 200
    assert r_comp.headers["content-type"] == "application/pdf"
    assert r_comp.content.startswith(b"%PDF")

    # PDF masivo TERMICA_50X25 y CARTA_GRID
    for fmt in ("TERMICA_50X25", "CARTA_GRID"):
        r_mas = client.post(
            "/api/qr/etiquetas-masivas-pdf",
            headers=hdr,
            json={
                "seriales": [eq1.serial],
                "componentes": [{"sku": comp.sku, "copias": 3}],
                "formato": fmt,
            },
        )
        assert r_mas.status_code == 200, r_mas.text
        assert r_mas.headers["content-type"] == "application/pdf"
        assert r_mas.content.startswith(b"%PDF")

    # Lookup equipo con estado, préstamo, caso y alertas activas
    lk_eq = client.get(f"/api/qr/lookup/eq/{eq1.serial}", headers=hdr)
    assert lk_eq.status_code == 200, lk_eq.text
    j_eq = lk_eq.json()
    assert j_eq["equipo"]["serial"] == eq1.serial
    assert j_eq["equipo"]["estado"] == "EN_PRESTAMO"
    assert j_eq["prestamo_activo"]["codigo"] == "PR-9001"
    assert j_eq["caso_activo"]["numero_caso"] == "GT-9001"
    assert len(j_eq["alertas_activas"]) >= 2

    # Lookup componente con stock y alertas activas
    lk_comp = client.get(f"/api/qr/lookup/comp/{comp.sku}", headers=hdr)
    assert lk_comp.status_code == 200, lk_comp.text
    j_comp = lk_comp.json()
    assert j_comp["componente"]["sku"] == comp.sku
    assert j_comp["componente"]["stock_total"] == 5
    assert len(j_comp["prestamos_activos"]) == 1
    assert len(j_comp["alertas_activas"]) >= 1
