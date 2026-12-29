from __future__ import annotations

from datetime import date, timedelta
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
from app.modelos_finanzas import InstrumentoFinanciero
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.logistica import calcular_stock_componente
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
    if bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first() is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("950.0000"),
                tasa_usdt=Decimal("1120.0000"),
                recargo_porcentaje=Decimal("15.00"),
            )
        )

    suc = bd.query(Sucursal).first()
    if suc is None:
        suc = Sucursal(nombre="Free Market", estado=EstadoSucursal.ACTIVA.value)
        bd.add(suc)
        bd.flush()

    admin = bd.query(Usuario).filter(Usuario.rol == RolUsuario.DIRECCION.value).first()
    if admin is None:
        admin = Usuario(
            nombre="Admin Test",
            correo="admin.test@megalaptop.local",
            clave_hash=generar_hash_clave("MegaLaptop2026!"),
            rol=RolUsuario.DIRECCION.value,
            activo=True,
        )
        bd.add(admin)
        bd.flush()

    # Crear 2 equipos disponibles en suc
    eq1 = Equipo(
        serial="SN-PREST-001",
        modelo="Dell Latitude 5411",
        configuracion="i5 10th / 16GB / 256GB",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("150.00"),
        primer_costo_usd=Decimal("150.00"),
        costo_final_usd=Decimal("150.00"),
        precio_promo_usd=Decimal("300.00"),
        fecha_recepcion=hoy,
    )
    eq2 = Equipo(
        serial="SN-PREST-002",
        modelo="Lenovo ThinkPad T14",
        configuracion="i5 10th / 16GB / 512GB",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("180.00"),
        primer_costo_usd=Decimal("180.00"),
        costo_final_usd=Decimal("180.00"),
        precio_promo_usd=Decimal("340.00"),
        fecha_recepcion=hoy,
    )
    bd.add_all([eq1, eq2])

    # Crear 1 componente con stock = 10 en suc
    comp = CatalogoArticulo(
        sku="COMP-RAM-16GB-TEST",
        descripcion="Memoria RAM 16GB DDR4 Test",
        tipo=TipoArticulo.COMPONENTE.value,
        categoria="RAM",
    )
    bd.add(comp)
    bd.flush()
    bd.add(
        CatalogoPrecio(
            articulo_id=comp.id,
            precio_promo_usd=Decimal("35.00"),
            costo_referencia_usd=Decimal("18.00"),
            fecha_vigencia=hoy,
        )
    )
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
            articulo_id=comp.id,
            equipo_id=None,
            sucursal_id=suc.id,
            cantidad=10,
            costo_unitario_usd=Decimal("18.00"),
            documento_ref="APERTURA-TEST",
            motivo="Stock inicial test",
            usuario_id=admin.id,
        )
    )
    bd.commit()

    client = TestClient(app)
    login = client.post("/api/auth/login", json={"correo": admin.correo, "clave": "MegaLaptop2026!"})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    inst_usd = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.moneda == "USD").first()

    yield {
        "client": client,
        "headers": headers,
        "bd": bd,
        "Sesion": Sesion,
        "suc": suc,
        "eq1": eq1,
        "eq2": eq2,
        "comp": comp,
        "inst_usd": inst_usd,
        "hoy": hoy,
    }

    bd.close()
    app.dependency_overrides.clear()


def test_1_crear_prestamo_mixto_y_bloquear_serial(entorno):
    client = entorno["client"]
    hdr = entorno["headers"]
    suc = entorno["suc"]
    eq1 = entorno["eq1"]
    comp = entorno["comp"]
    hoy = entorno["hoy"]

    # 1. Crear préstamo mixto (1 equipo + 3 componentes)
    resp = client.post(
        "/api/prestamos",
        headers=hdr,
        json={
            "tipo_destinatario": "CLIENTE",
            "destinatario_nombre": "Carlos Prueba",
            "destinatario_documento": "V-12345678",
            "destinatario_telefono": "04141234567",
            "sede_origen_id": suc.id,
            "fecha_estimada_devolucion": (hoy + timedelta(days=3)).isoformat(),
            "mensaje": "Prueba por 3 días",
            "nota": "Entregado con funda y cargador",
            "items": [
                {"tipo_item": "EQUIPO", "equipo_id": eq1.id, "estado_entrega": "OPERATIVO"},
                {"tipo_item": "COMPONENTE", "componente_id": comp.id, "cantidad_prestada": 3},
            ],
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["codigo"].startswith("PR-")
    assert data["estado"] == "ACTIVO"
    assert len(data["items"]) == 2

    # Verificar estado EN_PRESTAMO y descuento de componente (10 -> 7)
    s = entorno["Sesion"]()
    eq_db = s.query(Equipo).filter(Equipo.id == eq1.id).first()
    assert eq_db.estado == EstadoEquipo.EN_PRESTAMO.value
    assert eq_db.modelo == "Dell Latitude 5411"
    assert calcular_stock_componente(s, comp.id, suc.id) == 7
    s.close()

    # 2. Bloqueo al intentar prestar de nuevo el mismo serial
    r_dup = client.post(
        "/api/prestamos",
        headers=hdr,
        json={
            "tipo_destinatario": "CLIENTE",
            "destinatario_nombre": "Otro Cliente",
            "sede_origen_id": suc.id,
            "fecha_estimada_devolucion": (hoy + timedelta(days=2)).isoformat(),
            "items": [{"tipo_item": "EQUIPO", "serial": eq1.serial}],
        },
    )
    assert r_dup.status_code == 400
    assert "EN_PRESTAMO" in r_dup.text

    # 2b. Bloqueo al intentar vender por fuera un serial EN_PRESTAMO
    r_vta = client.post(
        "/api/ventas",
        headers=hdr,
        json={
            "sucursal_id": suc.id,
            "items": [{"equipo_id": eq1.id, "cantidad": 1}],
            "queda_con_saldo": True,
            "sin_cargador": True,
        },
    )
    assert r_vta.status_code == 400
    assert "EN_PRESTAMO" in r_vta.text

    # 5. Validar PDF y Mensaje WhatsApp
    r_pdf = client.get(f"/api/prestamos/{data['id']}/nota-pdf", headers=hdr)
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"] == "application/pdf"
    assert r_pdf.content.startswith(b"%PDF")

    r_msg = client.get(f"/api/prestamos/{data['id']}/mensaje", headers=hdr)
    assert r_msg.status_code == 200
    msg_json = r_msg.json()
    assert data["codigo"] in msg_json["mensaje_whatsapp"]
    assert eq1.serial in msg_json["mensaje_whatsapp"]
    assert "wa.me/584141234567" in msg_json["url_whatsapp"]


def test_2_conversion_directa_prenota_sin_doble_descuento(entorno):
    client = entorno["client"]
    hdr = entorno["headers"]
    suc = entorno["suc"]
    eq1 = entorno["eq1"]
    comp = entorno["comp"]
    hoy = entorno["hoy"]

    p = client.post(
        "/api/prestamos",
        headers=hdr,
        json={
            "tipo_destinatario": "CLIENTE",
            "destinatario_nombre": "Ana Prenota",
            "destinatario_documento": "V-20111222",
            "sede_origen_id": suc.id,
            "fecha_estimada_devolucion": (hoy + timedelta(days=2)).isoformat(),
            "items": [
                {"tipo_item": "EQUIPO", "equipo_id": eq1.id},
                {"tipo_item": "COMPONENTE", "componente_id": comp.id, "cantidad_prestada": 2},
            ],
        },
    ).json()

    s = entorno["Sesion"]()
    assert calcular_stock_componente(s, comp.id, suc.id) == 8
    s.close()

    # Convertir todo a PRENOTA
    conv = client.post(
        f"/api/prestamos/{p['id']}/convertir",
        headers=hdr,
        json={
            "destino": "PRENOTA",
            "items": [
                {"item_id": p["items"][0]["id"], "cantidad_convertir": 1, "precio_unitario_usd": 310},
                {"item_id": p["items"][1]["id"], "cantidad_convertir": 2, "precio_unitario_usd": 35},
            ],
        },
    )
    assert conv.status_code == 200, conv.text
    res = conv.json()
    assert res["documento"]["tipo"] == "PRENOTA"
    assert res["documento"]["numero"].startswith("COT-")
    assert res["prestamo"]["estado"] == "CONVERTIDO_PRENOTA"
    assert res["prestamo"]["prenota_id"] == res["documento"]["id"]

    # Verificar equipo RESERVADO y stock componente SIGUE en 8 (sin doble descuento)
    s = entorno["Sesion"]()
    eq_db = s.query(Equipo).filter(Equipo.id == eq1.id).first()
    assert eq_db.estado == EstadoEquipo.RESERVADO.value
    assert calcular_stock_componente(s, comp.id, suc.id) == 8
    s.close()


def test_3_devolucion_parcial_y_conversion_a_nota_venta_sin_doble_descuento(entorno):
    client = entorno["client"]
    hdr = entorno["headers"]
    suc = entorno["suc"]
    eq2 = entorno["eq2"]
    comp = entorno["comp"]
    inst_usd = entorno["inst_usd"]
    hoy = entorno["hoy"]

    # Prestar 1 equipo + 4 componentes (stock 10 -> 6)
    p = client.post(
        "/api/prestamos",
        headers=hdr,
        json={
            "tipo_destinatario": "ALIADO_CONSIGNACION",
            "destinatario_nombre": "Aliado Comercial CA",
            "destinatario_documento": "J-500001112",
            "sede_origen_id": suc.id,
            "fecha_estimada_devolucion": (hoy + timedelta(days=5)).isoformat(),
            "items": [
                {"tipo_item": "EQUIPO", "equipo_id": eq2.id},
                {"tipo_item": "COMPONENTE", "componente_id": comp.id, "cantidad_prestada": 4},
            ],
        },
    ).json()

    item_eq = next(i for i in p["items"] if i["tipo_item"] == "EQUIPO")
    item_comp = next(i for i in p["items"] if i["tipo_item"] == "COMPONENTE")

    s = entorno["Sesion"]()
    assert calcular_stock_componente(s, comp.id, suc.id) == 6
    s.close()

    # Devolución parcial: devuelve 2 de los 4 componentes (stock 6 -> 8)
    dev = client.patch(
        f"/api/prestamos/{p['id']}/devolver",
        headers=hdr,
        json={
            "items": [{"item_id": item_comp["id"], "cantidad_devolver": 2, "nota_devolucion": "No se usaron 2"}]
        },
    )
    assert dev.status_code == 200, dev.text
    assert dev.json()["estado"] == "DEVUELTO_PARCIAL"

    s = entorno["Sesion"]()
    assert calcular_stock_componente(s, comp.id, suc.id) == 8
    s.close()

    # Conversión del resto (1 equipo + 2 componentes pendientes) a NOTA_VENTA
    pagos = []
    if inst_usd is not None:
        pagos = [
            {
                "instrumento_id": inst_usd.id,
                "monto_moneda_origen": "410.00",
                "referencia": "CASH-PREST-CONV",
            }
        ]
    conv = client.post(
        f"/api/prestamos/{p['id']}/convertir",
        headers=hdr,
        json={
            "destino": "NOTA_VENTA",
            "items": [
                {"item_id": item_eq["id"], "cantidad_convertir": 1, "precio_unitario_usd": 340},
                {"item_id": item_comp["id"], "cantidad_convertir": 2, "precio_unitario_usd": 35},
            ],
            "pagos": pagos,
            "queda_con_saldo": len(pagos) == 0,
            "sin_cargador": True,
        },
    )
    assert conv.status_code == 200, conv.text
    res = conv.json()
    assert res["documento"]["tipo"] == "NOTA_VENTA"
    assert res["documento"]["numero"].startswith("N-")
    assert res["prestamo"]["estado"] == "CONVERTIDO_VENTA"
    assert res["prestamo"]["nota_venta_id"] == res["documento"]["id"]
    assert res["prestamo"]["cantidad_pendiente_total"] == 0

    # Verificar equipo VENDIDO y stock componente SIGUE en 8 (10 inicial - 4 prestados + 2 devueltos = 8, SIN doble descuento!)
    s = entorno["Sesion"]()
    eq_db = s.query(Equipo).filter(Equipo.id == eq2.id).first()
    assert eq_db.estado == EstadoEquipo.VENDIDO.value
    assert calcular_stock_componente(s, comp.id, suc.id) == 8
    s.close()
