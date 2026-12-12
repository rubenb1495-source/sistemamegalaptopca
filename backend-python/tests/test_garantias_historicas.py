from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401
from app.base_datos import Base
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_admin import AuditLog
from app.modelos_contabilidad import AsientoContable, AsientoDetalle
from app.modelos_finanzas import Venta
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
)
from app.rutas.garantias_historicas import (
    GarantiaCrearEntrada,
    GarantiaResolverEntrada,
    crear_garantia,
    generar_comprobante_garantia_pdf,
    listar_garantias,
    resolver_garantia,
)
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.rutas.tasas import obtener_fecha_hoy


@pytest.fixture()
def entorno():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    bd = SessionLocal()
    try:
        ejecutar_semilla_contabilidad(bd)

        suc = Sucursal(nombre="Free Market")
        bd.add(suc)
        bd.flush()

        director = Usuario(
            nombre="Director Test",
            correo="dir@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.DIRECCION.value,
            activo=True,
        )
        asesora = Usuario(
            nombre="Asesora Test",
            correo="ase@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.ASESORA.value,
            activo=True,
        )
        bd.add_all([director, asesora])
        bd.flush()

        cliente = Tercero(
            nombre="Cliente Histórico",
            tipo=TipoTercero.CLIENTE.value,
            documento="V-12345678",
            telefono="0414-0001122",
        )
        bd.add(cliente)
        bd.flush()

        eq_sust = Equipo(
            serial="SUST-DELL-5420",
            modelo="Dell Latitude 5420 i5 8GB 256GB",
            configuracion="i5 / 8GB / 256GB",
            ubicacion_id=suc.id,
            estado=EstadoEquipo.LISTO.value,
            costo_compra_usd=Decimal("180.00"),
            primer_costo_usd=Decimal("180.00"),
            costo_final_usd=Decimal("195.00"),
            precio_promo_usd=Decimal("320.00"),
        )
        bd.add(eq_sust)

        art_bat = CatalogoArticulo(
            sku="BAT-GJKNX-01",
            descripcion="Batería Dell GJKNX",
            tipo=TipoArticulo.COMPONENTE.value,
        )
        bd.add(art_bat)
        bd.flush()

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=art_bat.id,
                sucursal_id=suc.id,
                cantidad=5,
                costo_unitario_usd=Decimal("22.50"),
                documento_ref="COMP-INIT",
                motivo="Stock inicial test",
                usuario_id=director.id,
            )
        )
        bd.commit()
        yield {
            "bd": bd,
            "suc": suc,
            "director": director,
            "asesora": asesora,
            "cliente": cliente,
            "eq_sust": eq_sust,
            "art_bat": art_bat,
        }
    finally:
        bd.close()


def test_registro_garantia_historica_equipo_y_componente_sin_ventas_ni_comisiones(entorno):
    bd = entorno["bd"]
    suc = entorno["suc"]
    asesora = entorno["asesora"]
    hoy = obtener_fecha_hoy()
    hace_90_dias = hoy - timedelta(days=90)

    # 1. Equipo histórico con cliente rápido
    resp_eq = crear_garantia(
        datos=GarantiaCrearEntrada(
            es_venta_historica=True,
            sucursal_id=suc.id,
            cliente_nombre="Carlos Pérez",
            cliente_cedula="V-18999000",
            cliente_telefono="0412-5550001",
            tipo_item="EQUIPO",
            fecha_compra_original=hace_90_dias,
            nro_nota_historica="NOTA-FISICA-089",
            serial_historico="  hist-sn-9988  ",
            marca_modelo_historico="Dell Latitude 5410 i5 8GB 256GB",
            sucursal_venta_original="Free Market",
            trae_cargador=True,
            falla_reportada="No enciende al desconectar cargador",
            estado_fisico="Carcasa en buen estado",
        ),
        usuario_actual=asesora,
        bd=bd,
    )

    assert resp_eq["es_venta_historica"] is True
    assert resp_eq["venta_id"] is None
    assert resp_eq["serial_historico"] == "HIST-SN-9988"
    assert resp_eq["vigencia_estado"] == "VIGENTE"
    assert resp_eq["dias_transcurridos"] == 90
    assert resp_eq["trae_cargador"] is True

    # 2. Componente histórico sin venta_id
    resp_comp = crear_garantia(
        datos=GarantiaCrearEntrada(
            es_venta_historica=True,
            sucursal_id=suc.id,
            cliente_id=entorno["cliente"].id,
            tipo_item="COMPONENTE",
            fecha_compra_original=hace_90_dias,
            nro_nota_historica="NOTA-FISICA-090",
            descripcion_componente_historico="Batería Dell GJKNX 68Wh",
            falla_reportada="No retiene carga",
        ),
        usuario_actual=asesora,
        bd=bd,
    )

    assert resp_comp["es_venta_historica"] is True
    assert resp_comp["venta_id"] is None
    assert resp_comp["tipo_item"] == "COMPONENTE"
    assert resp_comp["vigencia_estado"] == "VIGENTE"

    # Cero ventas y cero asientos de ingresos/comisiones creados
    assert bd.query(Venta).count() == 0
    assert bd.query(AsientoContable).count() == 0

    # Listado solo históricas
    lista = listar_garantias(solo_historicas=True, estado=None, busqueda=None, _usuario=asesora, bd=bd)
    assert len(lista) == 2

    # Comprobante PDF imprimible
    pdf_resp = generar_comprobante_garantia_pdf(garantia_id=resp_eq["id"], _usuario=asesora, bd=bd)
    assert pdf_resp.media_type == "application/pdf"
    assert pdf_resp.body.startswith(b"%PDF")


def test_validacion_vigencia_mayor_180_dias_y_excepcion_rbac(entorno):
    bd = entorno["bd"]
    suc = entorno["suc"]
    asesora = entorno["asesora"]
    director = entorno["director"]
    cliente = entorno["cliente"]
    hace_210_dias = obtener_fecha_hoy() - timedelta(days=210)

    # Sin excepcion_fuera_plazo -> HTTP 400
    with pytest.raises(HTTPException) as exc_400:
        crear_garantia(
            datos=GarantiaCrearEntrada(
                es_venta_historica=True,
                sucursal_id=suc.id,
                cliente_id=cliente.id,
                tipo_item="EQUIPO",
                fecha_compra_original=hace_210_dias,
                serial_historico="SN-VENCIDO-1",
                marca_modelo_historico="HP EliteBook 840",
                falla_reportada="Teclado con fallas",
                excepcion_fuera_plazo=False,
            ),
            usuario_actual=director,
            bd=bd,
        )
    assert exc_400.value.status_code == 400

    # Asesora intentando aprobar excepción -> HTTP 403
    with pytest.raises(HTTPException) as exc_403:
        crear_garantia(
            datos=GarantiaCrearEntrada(
                es_venta_historica=True,
                sucursal_id=suc.id,
                cliente_id=cliente.id,
                tipo_item="EQUIPO",
                fecha_compra_original=hace_210_dias,
                serial_historico="SN-VENCIDO-2",
                marca_modelo_historico="HP EliteBook 840",
                falla_reportada="Teclado con fallas",
                excepcion_fuera_plazo=True,
            ),
            usuario_actual=asesora,
            bd=bd,
        )
    assert exc_403.value.status_code == 403

    # Dirección aprobando excepción -> éxito + registro en auditoria_sistema
    resp_ok = crear_garantia(
        datos=GarantiaCrearEntrada(
            es_venta_historica=True,
            sucursal_id=suc.id,
            cliente_id=cliente.id,
            tipo_item="EQUIPO",
            fecha_compra_original=hace_210_dias,
            serial_historico="SN-VENCIDO-3",
            marca_modelo_historico="HP EliteBook 840",
            falla_reportada="Teclado con fallas",
            excepcion_fuera_plazo=True,
        ),
        usuario_actual=director,
        bd=bd,
    )
    assert resp_ok["excepcion_fuera_plazo"] is True
    assert resp_ok["vigencia_estado"] == "EXCEPCION_APROBADA"

    aud = (
        bd.query(AuditLog)
        .filter(AuditLog.accion == "EXCEPCION_GARANTIA_FUERA_PLAZO")
        .first()
    )
    assert aud is not None
    assert aud.modulo == "GARANTIAS"


def test_resolucion_cambio_equipo_ingresa_hospital_y_descuenta_sustituto(entorno):
    bd = entorno["bd"]
    suc = entorno["suc"]
    director = entorno["director"]
    cliente = entorno["cliente"]
    eq_sust = entorno["eq_sust"]
    hace_60_dias = obtener_fecha_hoy() - timedelta(days=60)

    gar = crear_garantia(
        datos=GarantiaCrearEntrada(
            es_venta_historica=True,
            sucursal_id=suc.id,
            cliente_id=cliente.id,
            tipo_item="EQUIPO",
            fecha_compra_original=hace_60_dias,
            serial_historico="SN-DANADO-HIST-01",
            marca_modelo_historico="Dell Latitude 5420",
            falla_reportada="Falla de placa madre",
        ),
        usuario_actual=director,
        bd=bd,
    )

    res = resolver_garantia(
        garantia_id=gar["id"],
        datos=GarantiaResolverEntrada(
            resolucion="CAMBIO_EQUIPO",
            equipo_sustituto_id=eq_sust.id,
            trabajo_realizado="Se entrega equipo sustituto al cliente",
        ),
        usuario_actual=director,
        bd=bd,
    )

    assert res["estado"] == "ENTREGADO"
    assert res["resolucion_garantia"] == "CAMBIO_EQUIPO"
    assert res["costo_garantia_usd"] == 195.0

    # Equipo dañado ingresó a HOSPITAL
    eq_hosp = bd.query(Equipo).filter(Equipo.serial == "SN-DANADO-HIST-01").first()
    assert eq_hosp is not None
    assert eq_hosp.estado == EstadoEquipo.HOSPITAL.value
    assert "garantía histórica" in eq_hosp.nota.lower()

    # Equipo sustituto descontado del stock disponible
    bd.refresh(eq_sust)
    assert eq_sust.estado == "ENTREGADO_GARANTIA"

    # Partida doble en 6.1.03 (Gasto Garantías) vs 1.1.03 (Inv. Equipos) sin tocar ventas
    assert bd.query(Venta).count() == 0
    lineas = bd.query(AsientoDetalle).all()
    assert len(lineas) == 2
    debe_total = sum((Decimal(str(l.debe_usd)) for l in lineas), Decimal("0.00"))
    haber_total = sum((Decimal(str(l.haber_usd)) for l in lineas), Decimal("0.00"))
    assert debe_total == Decimal("195.00")
    assert haber_total == Decimal("195.00")
