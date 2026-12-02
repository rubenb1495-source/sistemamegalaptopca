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
    CatalogoPrecio,
    RolUsuario,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_contabilidad import AsientoContable
from app.modelos_finanzas import InstrumentoFinanciero, MonedaInstrumento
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
    tasa = bd.query(TasaDiaria).filter(TasaDiaria.fecha == hoy).first()
    if tasa is None:
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("50.00"),
                tasa_usdt=Decimal("55.00"),
                recargo_porcentaje=Decimal("20.00"),
            )
        )
        bd.commit()
    else:
        tasa.tasa_bcv = Decimal("50.00")
        tasa.tasa_usdt = Decimal("55.00")
        tasa.recargo_porcentaje = Decimal("20.00")
        bd.commit()

    cliente = TestClient(app)
    r_login = cliente.post(
        "/api/auth/login",
        json={"correo": "admin", "clave": "MegaLaptop2026!"},
    )
    assert r_login.status_code == 200, r_login.text
    headers = {"Authorization": f"Bearer {r_login.json()['token']}"}

    yield cliente, headers, bd
    bd.close()
    app.dependency_overrides.clear()


def test_cashea_bloqueado_como_instrumento_liquido_en_gastos_nomina_y_tesoreria(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).first()
    inst_cashea = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre.ilike("%cashea%"))
        .first()
    )
    inst_efec = (
        bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value,
            InstrumentoFinanciero.es_liquido.is_(True),
        )
        .first()
    )
    assert suc is not None and inst_cashea is not None and inst_efec is not None
    assert inst_cashea.es_liquido is False
    assert inst_cashea.activo_tesoreria is False

    # GET /api/finanzas/instrumentos?solo_liquidos=true debe excluir Cashea y CxC
    r_liq = cliente.get("/api/finanzas/instrumentos?solo_liquidos=true", headers=headers)
    assert r_liq.status_code == 200
    nombres_liq = [i["nombre"].lower() for i in r_liq.json()]
    assert not any("cashea" in n or "cuenta por cobrar" in n for n in nombres_liq)

    # 1) Crear un gasto y tratar de pagarlo usando CASHEA -> 400 Bad Request
    r_g = cliente.post(
        "/api/admin/gastos",
        headers=headers,
        json={
            "rif_proveedor": "J-12345678-9",
            "razon_social": "Servicios Eléctricos",
            "numero_factura": "FAC-001",
            "categoria": "Servicios",
            "fecha_emision": date.today().isoformat(),
            "subtotal_usd": 50.0,
            "iva_usd": 0.0,
            "monto_total_usd": 50.0,
            "tasa_bcv": 50.0,
        },
    )
    assert r_g.status_code == 201, r_g.text
    gasto_id = r_g.json()["id"]
    r_pg = cliente.post(
        f"/api/admin/gastos/{gasto_id}/pagar",
        headers=headers,
        json={"instrumento_pago_id": inst_cashea.id, "monto_usd": 50.0},
    )
    assert r_pg.status_code == 400, r_pg.text

    # 2) Intentar traslado en Tesorería usando CASHEA -> 400 Bad Request
    r_tes = cliente.post(
        "/api/tesoreria/movimientos",
        headers=headers,
        json={
            "tipo": "TRASLADO",
            "cuenta_origen_id": inst_cashea.id,
            "cuenta_destino_id": inst_efec.id,
            "monto_salida": 50.0,
            "concepto": "Intento inválido",
        },
    )
    assert r_tes.status_code == 400, r_tes.text

    # 3) Intentar pago rápido de nómina usando CASHEA -> 400 Bad Request
    emp = Usuario(
        nombre="Empleado Prueba Cashea",
        correo="emp.cashea@megalaptop.com",
        usuario="emp.cashea",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        salario_base_usd=Decimal("400.00"),
        activo=True,
    )
    bd.add(emp)
    bd.commit()
    bd.refresh(emp)
    r_nom = cliente.post(
        "/api/admin/nominas/pago-rapido",
        headers=headers,
        json={
            "usuario_id": emp.id,
            "tipo_pago": "ADELANTO",
            "monto_usd": 40.0,
            "instrumento_id": inst_cashea.id,
        },
    )
    assert r_nom.status_code == 400, r_nom.text


def test_doble_momento_contable_cashea_balance_y_cierre_diario(entorno):
    cliente, headers, bd = entorno
    suc = bd.query(Sucursal).first()
    inst_cashea = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre.ilike("%cashea%"))
        .first()
    )
    inst_efec = (
        bd.query(InstrumentoFinanciero)
        .filter(
            InstrumentoFinanciero.moneda == MonedaInstrumento.USD.value,
            InstrumentoFinanciero.es_liquido.is_(True),
        )
        .first()
    )
    assert suc is not None and inst_cashea is not None and inst_efec is not None

    tec = Usuario(
        nombre="Técnico Cashea Test",
        correo="tec.cashea@megalaptop.com",
        usuario="tec.cashea",
        clave_hash=generar_hash_clave("Clave123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add(tec)
    # Precio promo $250 -> con 20% recargo = Precio Regular $300 exacto
    srv = CatalogoArticulo(
        sku="SRV-CASHEA-2MOM",
        descripcion="Servicio Premium Cashea",
        tipo=TipoArticulo.SERVICIO.value,
        categoria="SERVICIO",
        activo=True,
    )
    bd.add(srv)
    bd.flush()
    bd.add(CatalogoPrecio(articulo_id=srv.id, precio_promo_usd=Decimal("250.00"), fecha_vigencia=date.today()))
    bd.commit()
    bd.refresh(tec)
    bd.refresh(srv)

    # MOMENTO 1: Venta Cashea por $300 Regular = Inicial $100 Efectivo + Financiado $200 Cashea
    r_vta = cliente.post(
        "/api/ventas",
        headers=headers,
        json={
            "sucursal_id": suc.id,
            "tecnico_id": tec.id,
            "numero_orden_cashea": "CSH-2MOM-001",
            "items": [{"articulo_id": srv.id, "cantidad": 1, "precio_pactado_usd": 250.0}],
            "pagos": [
                {"instrumento_id": inst_efec.id, "monto_moneda_origen": 100.0},
                {"instrumento_id": inst_cashea.id, "monto_moneda_origen": 200.0},
            ],
        },
    )
    assert r_vta.status_code == 201, r_vta.text

    # Verificar Balance General tras Momento 1:
    # - 1.1.01 Cajas y Bancos = $100.00 (NO $300.00)
    # - 1.1.02.02 Cuentas por Cobrar — Cashea = $200.00 (100% financiado)
    # - Cuadre = $0.00
    r_bal1 = cliente.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal1.status_code == 200, r_bal1.text
    bal1 = r_bal1.json()
    assert bal1["diferencia_cuadre_usd"] == 0.0
    assert bal1["ecuacion_cuadrada"] is True
    activos_map1 = {d["codigo"]: d["saldo_usd"] for d in bal1["activos"]["detalle"]}
    assert activos_map1["1.1.01"] == 100.0
    assert activos_map1["1.1.02.02"] == 200.0
    assert activos_map1["1.1.02"] == 0.0

    # Verificar asiento de Momento 1: NO debe tener gastos de comisión Cashea (8.1.01 / 9.1.01)
    asiento_vta = bd.query(AsientoContable).filter(AsientoContable.origen_tipo == "VENTA").order_by(AsientoContable.id.desc()).first()
    assert asiento_vta is not None
    codigos_m1 = {d.cuenta.codigo for d in asiento_vta.detalles if d.cuenta}
    assert "1.1.02.02" in codigos_m1
    assert "8.1.01" not in codigos_m1
    assert "9.1.01" not in codigos_m1

    # Verificar que Conciliación Cashea coincide exactamente con 1.1.02.02 ($200.00)
    r_csh = cliente.get("/api/finanzas/cashea", headers=headers)
    assert r_csh.status_code == 200
    csh_data = r_csh.json()
    assert csh_data["resumen"]["total_financiado_pendiente_usd"] == activos_map1["1.1.02.02"]
    cashea_id = csh_data["items"][0]["id"]

    # Verificar Cierre Diario: recibido_por_instrumento suma solo $100 (NO $300), y Cashea aparece aparte
    r_cie = cliente.get(f"/api/cierre-diario?sucursal_id={suc.id}", headers=headers)
    assert r_cie.status_code == 200
    cie = r_cie.json()
    assert cie["recibido_por_instrumento"]["total_usd"] == 100.0
    assert cie["ventas_dia"]["cashea_financiado_usd"] == 200.0

    # MOMENTO 2: Liquidación en lote depositando $175.00 netos reales en banco ($25.00 comisión real)
    r_liq = cliente.post(
        "/api/finanzas/cashea/importar-reporte/confirmar",
        headers=headers,
        json={
            "nombre_archivo": "reporte_cashea.xlsx",
            "instrumento_destino_id": inst_efec.id,
            "referencia_bancaria": "DEP-CASHEA-001",
            "ordenes": [
                {
                    "cashea_id": cashea_id,
                    "cashea_numero_orden": "CSH-2MOM-001",
                    "monto_pagado_real_usd": 175.0,
                }
            ],
        },
    )
    assert r_liq.status_code == 200, r_liq.text

    # Verificar asiento de Momento 2:
    # Debe 1.1.01 = $175.00 | Debe 8.1.01 = $25.00 | Haber 1.1.02.02 = $200.00
    asiento_m2 = bd.query(AsientoContable).filter(AsientoContable.origen_tipo == "COBRO_CASHEA_LOTE").order_by(AsientoContable.id.desc()).first()
    assert asiento_m2 is not None
    debe_1101 = sum((Decimal(d.debe_usd) for d in asiento_m2.detalles if d.cuenta and d.cuenta.codigo == "1.1.01"), Decimal("0"))
    debe_8101 = sum((Decimal(d.debe_usd) for d in asiento_m2.detalles if d.cuenta and d.cuenta.codigo == "8.1.01"), Decimal("0"))
    haber_110202 = sum((Decimal(d.haber_usd) for d in asiento_m2.detalles if d.cuenta and d.cuenta.codigo == "1.1.02.02"), Decimal("0"))
    assert debe_1101 == Decimal("175.00")
    assert debe_8101 == Decimal("25.00")
    assert haber_110202 == Decimal("200.00")

    # Verificar Balance General tras Momento 2:
    # - 1.1.01 Cajas y Bancos = $275.00 ($100 inicial + $175 depósito Cashea)
    # - 1.1.02.02 CxC Cashea = $0.00
    # - Cuadre = $0.00
    r_bal2 = cliente.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal2.status_code == 200
    bal2 = r_bal2.json()
    assert bal2["diferencia_cuadre_usd"] == 0.0
    assert bal2["ecuacion_cuadrada"] is True
    activos_map2 = {d["codigo"]: d["saldo_usd"] for d in bal2["activos"]["detalle"]}
    assert activos_map2["1.1.01"] == 275.0
    assert activos_map2["1.1.02.02"] == 0.0
