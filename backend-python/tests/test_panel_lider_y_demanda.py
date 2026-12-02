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
from app.modelos import (
    CatalogoArticulo,
    EstadoSucursal,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_finanzas import (
    EstadoComision,
    EstadoVenta,
    InstrumentoFinanciero,
    MonedaInstrumento,
    OrigenVenta,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
)
from app.modelos_logistica import Equipo, EstadoEquipo, Tercero, TipoTercero
from app.modelos_taller import CasoPostventa, EstadoCasoPostventa, TipoCasoPostventa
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

    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()
    lider = Usuario(
        nombre="Líder Comercial Test",
        correo="lider_ventas@megalaptop.ve",
        clave_hash=generar_hash_clave("Lider123!"),
        rol=RolUsuario.LIDER_VENTAS.value,
        sucursal_id=suc.id if suc else None,
        activo=True,
    )
    asesora = Usuario(
        nombre="Asesora Comercial Test",
        correo="asesora_lider@megalaptop.ve",
        clave_hash=generar_hash_clave("Asesora123!"),
        rol=RolUsuario.ASESORA.value,
        sucursal_id=suc.id if suc else None,
        activo=True,
    )
    bd.add_all([lider, asesora])
    bd.commit()

    cliente = TestClient(app)
    r_lid = cliente.post("/api/auth/login", json={"correo": "lider_ventas@megalaptop.ve", "clave": "Lider123!"})
    assert r_lid.status_code == 200, r_lid.text
    h_lider = {"Authorization": f"Bearer {r_lid.json()['token']}"}

    r_as = cliente.post("/api/auth/login", json={"correo": "asesora_lider@megalaptop.ve", "clave": "Asesora123!"})
    assert r_as.status_code == 200, r_as.text
    h_asesora = {"Authorization": f"Bearer {r_as.json()['token']}"}

    yield cliente, h_lider, h_asesora, bd, lider, asesora, suc
    bd.close()
    app.dependency_overrides.clear()


def _sembrar_ventas_y_casos(bd, suc, asesora, hoy):
    cli = Tercero(nombre="Cliente Demo", tipo=TipoTercero.CLIENTE.value, documento="V-12345678")
    bd.add(cli)
    bd.flush()

    eq1 = Equipo(
        serial="SN-TP-001",
        modelo="Lenovo ThinkPad T14",
        configuracion="i5 16GB 512GB",
        categoria="Laptop",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.VENDIDO.value,
        precio_promo_usd=Decimal("400.00"),
    )
    eq2 = Equipo(
        serial="SN-TP-002",
        modelo="Lenovo ThinkPad T14",
        configuracion="i5 16GB 512GB",
        categoria="Laptop",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.VENDIDO.value,
        precio_promo_usd=Decimal("400.00"),
    )
    eq_stock = Equipo(
        serial="SN-TP-STOCK",
        modelo="Lenovo ThinkPad T14",
        configuracion="i5 16GB 512GB",
        categoria="Laptop",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        precio_promo_usd=Decimal("400.00"),
    )
    eq3 = Equipo(
        serial="SN-DELL-001",
        modelo="Dell Latitude 5420",
        configuracion="i7 16GB 512GB",
        categoria="Laptop",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.VENDIDO.value,
        precio_promo_usd=Decimal("500.00"),
    )
    bd.add_all([eq1, eq2, eq_stock, eq3])
    bd.flush()

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.es_liquido.is_(True))
        .first()
    )

    v1 = Venta(
        numero_venta="VTA-LID-001",
        sucursal_id=suc.id,
        fecha=hoy,
        cliente_id=cli.id,
        asesor_id=asesora.id,
        creado_por_id=asesora.id,
        origen_venta=OrigenVenta.LEAD.value,
        total_promo_usd=Decimal("400.00"),
        total_regular_usd=Decimal("480.00"),
        estado=EstadoVenta.CUADRADA.value,
        estado_comision=EstadoComision.PENDIENTE.value,
    )
    v2 = Venta(
        numero_venta="VTA-LID-002",
        sucursal_id=suc.id,
        fecha=hoy,
        cliente_id=cli.id,
        asesor_id=asesora.id,
        creado_por_id=asesora.id,
        origen_venta=OrigenVenta.PASILLO.value,
        total_promo_usd=Decimal("900.00"),
        total_regular_usd=Decimal("1080.00"),
        estado=EstadoVenta.CUADRADA.value,
        estado_comision=EstadoComision.PAGADA.value,
    )
    bd.add_all([v1, v2])
    bd.flush()

    bd.add_all([
        VentaDetalle(venta_id=v1.id, equipo_id=eq1.id, descripcion="Lenovo ThinkPad T14", cantidad=1, precio_promo_usd=Decimal("400.00")),
        VentaDetalle(venta_id=v2.id, equipo_id=eq2.id, descripcion="Lenovo ThinkPad T14", cantidad=1, precio_promo_usd=Decimal("400.00")),
        VentaDetalle(venta_id=v2.id, equipo_id=eq3.id, descripcion="Dell Latitude 5420", cantidad=1, precio_promo_usd=Decimal("500.00")),
        Pago(
            venta_id=v1.id,
            instrumento_id=inst.id,
            fecha=hoy,
            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
            tipo_documento=TipoDocumentoPago.VENTA.value,
            monto_moneda_origen=Decimal("400.00"),
            moneda=MonedaInstrumento.USD.value,
            usd_nominal=Decimal("400.00"),
            usd_real=Decimal("400.00"),
            cubre_promo_usd=Decimal("400.00"),
            anulado=False,
        ),
        Pago(
            venta_id=v2.id,
            instrumento_id=inst.id,
            fecha=hoy,
            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
            tipo_documento=TipoDocumentoPago.VENTA.value,
            monto_moneda_origen=Decimal("900.00"),
            moneda=MonedaInstrumento.USD.value,
            usd_nominal=Decimal("900.00"),
            usd_real=Decimal("900.00"),
            cubre_promo_usd=Decimal("900.00"),
            anulado=False,
        ),
    ])

    # Casos GT y ST (Pendiente vs Entregado)
    bd.add_all([
        CasoPostventa(
            numero_caso="GT-001",
            tipo=TipoCasoPostventa.GARANTIA.value,
            sucursal_id=suc.id,
            cliente_id=cli.id,
            descripcion_equipo="Lenovo T14",
            serial_o_codigo="SN-GT-1",
            falla_reportada="Teclado no responde",
            estado=EstadoCasoPostventa.EN_DIAGNOSTICO.value,
            fecha_ingreso=hoy,
        ),
        CasoPostventa(
            numero_caso="GT-002",
            tipo=TipoCasoPostventa.GARANTIA.value,
            sucursal_id=suc.id,
            cliente_id=cli.id,
            descripcion_equipo="HP ProBook",
            serial_o_codigo="SN-GT-2",
            falla_reportada="Batería descargada",
            estado=EstadoCasoPostventa.ENTREGADO.value,
            fecha_ingreso=hoy,
        ),
        CasoPostventa(
            numero_caso="ST-001",
            tipo=TipoCasoPostventa.SERVICIO.value,
            sucursal_id=suc.id,
            cliente_id=cli.id,
            descripcion_equipo="MacBook Air",
            serial_o_codigo="SN-ST-1",
            falla_reportada="Mantenimiento preventivo",
            estado=EstadoCasoPostventa.RECIBIDO.value,
            fecha_ingreso=hoy,
        ),
        CasoPostventa(
            numero_caso="ST-002",
            tipo=TipoCasoPostventa.SERVICIO.value,
            sucursal_id=suc.id,
            cliente_id=cli.id,
            descripcion_equipo="Asus VivoBook",
            serial_o_codigo="SN-ST-2",
            falla_reportada="Cambio de pasta térmica",
            estado=EstadoCasoPostventa.ENTREGADO.value,
            fecha_ingreso=hoy,
        ),
    ])
    bd.commit()


def test_lider_ventas_visibilidad_comisiones_origen_y_bloqueo_costos_tesoreria(entorno):
    cliente, h_lider, _h_asesora, bd, _lider, asesora, suc = entorno
    hoy = date.today()
    _sembrar_ventas_y_casos(bd, suc, asesora, hoy)

    # 1. Ventas globales visibles SIN costos
    r_v = cliente.get("/api/ventas", headers=h_lider)
    assert r_v.status_code == 200
    assert len(r_v.json()) >= 2

    # 2. Garantías y Servicios Técnicos filtrados por PENDIENTES vs ENTREGADAS
    r_gt_p = cliente.get("/api/taller/casos?tipo=GARANTIA&grupo_estado=PENDIENTES", headers=h_lider)
    r_gt_e = cliente.get("/api/taller/casos?tipo=GARANTIA&grupo_estado=ENTREGADAS", headers=h_lider)
    assert r_gt_p.status_code == 200 and len(r_gt_p.json()) == 1
    assert r_gt_e.status_code == 200 and len(r_gt_e.json()) == 1

    r_st_p = cliente.get("/api/taller/casos?tipo=SERVICIO&grupo_estado=PENDIENTES", headers=h_lider)
    r_st_e = cliente.get("/api/taller/casos?tipo=SERVICIO&grupo_estado=ENTREGADAS", headers=h_lider)
    assert r_st_p.status_code == 200 and len(r_st_p.json()) == 1
    assert r_st_e.status_code == 200 and len(r_st_e.json()) == 1

    # 3. Comisiones filtradas por origen_venta (LEAD vs PASILLO)
    r_lead = cliente.get(
        f"/api/ventas/lider/comisiones?desde={hoy.isoformat()}&hasta={hoy.isoformat()}&origen_venta=LEAD",
        headers=h_lider,
    )
    assert r_lead.status_code == 200, r_lead.text
    d_lead = r_lead.json()
    assert d_lead["totales"]["cantidad_ventas"] == 1
    assert d_lead["totales"]["comision_total_usd"] == pytest.approx(32.00, abs=0.01)  # 8% de $400

    r_pas = cliente.get(
        f"/api/ventas/lider/comisiones?desde={hoy.isoformat()}&hasta={hoy.isoformat()}&origen_venta=PASILLO",
        headers=h_lider,
    )
    assert r_pas.status_code == 200
    d_pas = r_pas.json()
    assert d_pas["totales"]["cantidad_ventas"] == 1
    assert d_pas["totales"]["comision_total_usd"] == pytest.approx(9.00, abs=0.01)  # 1% de $900

    # 4. Restricción de seguridad intacta: 403 en tesorería, contabilidad y costos
    assert cliente.get("/api/tesoreria/movimientos", headers=h_lider).status_code == 403
    assert cliente.get("/api/contabilidad/balance-general", headers=h_lider).status_code == 403
    assert cliente.get("/api/activos-fijos", headers=h_lider).status_code == 403


def test_cierre_diario_comercial_json_pdf_excel_y_ranking_mas_vendidos(entorno):
    cliente, h_lider, _h_asesora, bd, _lider, asesora, suc = entorno
    hoy = date.today()
    _sembrar_ventas_y_casos(bd, suc, asesora, hoy)

    # Cierre Diario JSON
    r_json = cliente.get(f"/api/ventas/lider/cierre-diario?fecha={hoy.isoformat()}", headers=h_lider)
    assert r_json.status_code == 200, r_json.text
    c = r_json.json()
    assert c["totales"]["cantidad_ventas"] == 2
    assert c["totales"]["unidades_vendidas"] == 3
    assert c["totales"]["monto_total_usd"] == pytest.approx(1300.00, abs=0.01)
    assert "MEGALAPTOP C.A." in c["texto_whatsapp"]

    # Cierre Diario PDF
    r_pdf = cliente.get(f"/api/ventas/lider/cierre-diario/pdf?fecha={hoy.isoformat()}", headers=h_lider)
    assert r_pdf.status_code == 200
    assert "application/pdf" in r_pdf.headers.get("content-type", "")
    assert r_pdf.content[:4] == b"%PDF"

    # Cierre Diario Excel
    r_xls = cliente.get(f"/api/ventas/lider/cierre-diario/excel?fecha={hoy.isoformat()}", headers=h_lider)
    assert r_xls.status_code == 200
    assert r_xls.content[:2] == b"PK"

    # Ranking Más Vendidos
    r_rank = cliente.get(
        f"/api/ventas/lider/mas-vendidos?desde={hoy.isoformat()}&hasta={hoy.isoformat()}",
        headers=h_lider,
    )
    assert r_rank.status_code == 200, r_rank.text
    rk = r_rank.json()
    assert rk["total_unidades"] == 3
    assert rk["items"][0]["ranking"] == 1
    assert "Lenovo ThinkPad T14" in rk["items"][0]["producto"]
    assert rk["items"][0]["unidades_vendidas"] == 2
    assert rk["items"][0]["stock_actual"] == 1
    assert rk["items"][0]["alerta_stock"] == "BAJO"

    r_rxls = cliente.get(
        f"/api/ventas/lider/mas-vendidos/excel?desde={hoy.isoformat()}&hasta={hoy.isoformat()}",
        headers=h_lider,
    )
    assert r_rxls.status_code == 200 and r_rxls.content[:2] == b"PK"


def test_demanda_sin_stock_agrupado_por_producto_medios_y_exportaciones(entorno):
    cliente, h_lider, h_asesora, _bd, _lider, _asesora, suc = entorno

    # 3 solicitudes del mismo producto (con variaciones de mayúsculas/espacios) por 3 medios distintos
    for medio, prod, cant, h in (
        ("WHATSAPP", "Lenovo ThinkPad T14 i5 16GB", 1, h_asesora),
        ("PASILLO_TIENDA", "  lenovo thinkpad t14 i5 16gb ", 2, h_lider),
        ("INSTAGRAM", "Lenovo ThinkPad T14 i5 16GB", 1, h_asesora),
    ):
        r = cliente.post(
            "/api/ventas/demanda-sin-stock",
            headers=h,
            json={
                "sucursal_id": suc.id,
                "categoria": "LAPTOP",
                "producto_solicitado": prod,
                "cantidad_solicitada": cant,
                "medio_contacto": medio,
                "especificaciones_o_nota": "Busca SSD 512GB",
                "telefono_cliente": "0414-1234567",
            },
        )
        assert r.status_code == 201, r.text

    # Verificar reporte agrupado
    r_rep = cliente.get("/api/ventas/demanda-sin-stock/reporte", headers=h_lider)
    assert r_rep.status_code == 200, r_rep.text
    rep = r_rep.json()
    assert rep["total_solicitudes"] == 3
    assert rep["unidades_totales"] == 4
    assert len(rep["items"]) == 1
    item = rep["items"][0]
    assert item["veces_pedido"] == 3
    assert item["unidades_totales"] == 4
    assert item["desglose_medios"] == {
        "WHATSAPP": 1,
        "PASILLO_TIENDA": 1,
        "INSTAGRAM": 1,
    }

    # Exportaciones Excel y PDF
    r_xls = cliente.get("/api/ventas/demanda-sin-stock/reporte/excel", headers=h_lider)
    assert r_xls.status_code == 200 and r_xls.content[:2] == b"PK"

    r_pdf = cliente.get("/api/ventas/demanda-sin-stock/reporte/pdf", headers=h_lider)
    assert r_pdf.status_code == 200
    assert "application/pdf" in r_pdf.headers.get("content-type", "")
    assert r_pdf.content[:4] == b"%PDF"
