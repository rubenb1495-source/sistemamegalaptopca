from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401
from app.base_datos import Base, obtener_bd
from app.modelos import RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin import AuditLog
from app.modelos_contabilidad import AsientoDetalle, PlanCuenta
from app.modelos_finanzas import (
    CuentaPorCobrar,
    CuentaPorPagar,
    EstadoCuentaPorCobrar,
    TipoCuentaPorCobrar,
)
from app.modelos_logistica import Compra, Equipo, EstadoEquipo, MovimientoInventario, Tercero, TipoTercero
from app.rutas.compensaciones_finanzas import (
    AbonarCxpMercanciaEntrada,
    CobrarCxcMercanciaEntrada,
    CruzarCxcCxpEntrada,
    EquipoEntregadoCxpItem,
    EquipoRecibidoCxcItem,
    abonar_cxp_con_mercancia,
    cobrar_cxc_con_mercancia,
    cruzar_cxc_vs_cxp,
    descargar_comprobante_compensacion_pdf,
)
from app.seguridad import crear_token_acceso
from app.semilla_contabilidad import ejecutar_semilla_contabilidad


@pytest.fixture()
def entorno_comp():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    bd = SessionLocal()
    try:
        ejecutar_semilla_contabilidad(bd)

        suc = Sucursal(nombre="MegaLaptop Free Market")
        bd.add(suc)
        bd.flush()

        hoy = date(2026, 12, 17)
        bd.add(
            TasaDiaria(
                fecha=hoy,
                tasa_bcv=Decimal("939.92"),
                tasa_usdt=Decimal("1059.91"),
                recargo_porcentaje=Decimal("30.00"),
            )
        )

        director = Usuario(
            nombre="Director Comp",
            correo="dir_comp@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.DIRECCION.value,
            sucursal_id=suc.id,
            activo=True,
        )
        asesora = Usuario(
            nombre="Asesora Comp",
            correo="ase_comp@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.ASESORA.value,
            sucursal_id=suc.id,
            activo=True,
        )
        tecnico = Usuario(
            nombre="Tecnico Comp",
            correo="tec_comp@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.TECNICO.value,
            sucursal_id=suc.id,
            activo=True,
        )
        bd.add_all([director, asesora, tecnico])
        bd.flush()

        cliente = Tercero(
            nombre="Aliado Comercial Test",
            tipo=TipoTercero.CLIENTE.value,
            documento="V-18000001",
            telefono="0414-1112233",
        )
        bd.add(cliente)
        bd.flush()

        yield {
            "bd": bd,
            "suc": suc,
            "director": director,
            "asesora": asesora,
            "tecnico": tecnico,
            "cliente": cliente,
            "hoy": hoy,
            "SessionLocal": SessionLocal,
        }
    finally:
        bd.close()


def _verificar_balance_y_sin_caja(bd):
    detalles = bd.query(AsientoDetalle).all()
    total_debe = sum((Decimal(d.debe_usd) for d in detalles), Decimal("0.00"))
    total_haber = sum((Decimal(d.haber_usd) for d in detalles), Decimal("0.00"))
    assert abs(total_debe - total_haber) <= Decimal("0.01"), f"Descuadre: Debe {total_debe} != Haber {total_haber}"

    cta_caja = bd.query(PlanCuenta).filter(PlanCuenta.codigo == "1.1.01").first()
    movs_caja = bd.query(AsientoDetalle).filter(AsientoDetalle.cuenta_contable_id == cta_caja.id).all()
    assert len(movs_caja) == 0, "PROHIBIDO: Se tocó la cuenta 1.1.01 (Caja y Bancos) en una compensación no líquida"


def test_cobrar_cxc_con_mercancia_duplicado_excedente_y_pdf(entorno_comp):
    bd = entorno_comp["bd"]
    director = entorno_comp["director"]
    suc = entorno_comp["suc"]
    cliente = entorno_comp["cliente"]
    hoy = entorno_comp["hoy"]

    cxc = CuentaPorCobrar(
        sucursal_id=suc.id,
        tipo=TipoCuentaPorCobrar.CLIENTE.value,
        cliente_id=cliente.id,
        nro_nota_anterior="N-HIST-001",
        fecha_venta_original=hoy,
        monto_original_usd=Decimal("500.00"),
        saldo_pendiente_usd=Decimal("500.00"),
        estado=EstadoCuentaPorCobrar.PENDIENTE.value,
    )
    bd.add(cxc)
    bd.flush()

    # 1. Cobro con excedente sin flag -> 400
    with pytest.raises(HTTPException) as exc_exc:
        cobrar_cxc_con_mercancia(
            cxc_id=cxc.id,
            datos=CobrarCxcMercanciaEntrada(
                equipos=[
                    EquipoRecibidoCxcItem(
                        marca="Dell",
                        modelo="Latitude 5420",
                        serial="SN-COMP-001",
                        trae_cargador=True,
                        valor_acordado_usd=Decimal("600.00"),
                    )
                ],
                generar_saldo_a_favor=False,
            ),
            usuario_actual=director,
            bd=bd,
        )
    assert exc_exc.value.status_code == 400

    # 2. Cobro con excedente + generar_saldo_a_favor=True -> liquida CxC y crea CxP por $100
    resp = cobrar_cxc_con_mercancia(
        cxc_id=cxc.id,
        datos=CobrarCxcMercanciaEntrada(
            equipos=[
                EquipoRecibidoCxcItem(
                    marca="Dell",
                    modelo="Latitude 5420",
                    serial="sn-comp-001",
                    trae_cargador=True,
                    valor_acordado_usd=Decimal("600.00"),
                    observaciones="Buen estado",
                )
            ],
            generar_saldo_a_favor=True,
            motivo="Acuerdo con aliado",
        ),
        usuario_actual=director,
        bd=bd,
    )
    assert resp["saldo_pendiente_usd"] == 0.0
    assert resp["liquidada"] is True
    assert resp["excedente_cxp_usd"] == 100.0
    assert resp["cxp_generada_id"] is not None

    eq = bd.query(Equipo).filter(Equipo.serial == "SN-COMP-001").first()
    assert eq is not None
    assert eq.estado == EstadoEquipo.POR_PREPARAR.value
    assert eq.costo_compra_usd == Decimal("600.00")
    assert eq.primer_costo_usd == Decimal("600.00")
    assert eq.costo_final_usd == Decimal("600.00")

    compra = bd.query(Compra).filter(Compra.id == eq.compra_id).first()
    assert compra is not None and compra.origen == "COMPENSACION_CXC"

    cxp_fav = bd.query(CuentaPorPagar).filter(CuentaPorPagar.id == resp["cxp_generada_id"]).first()
    assert cxp_fav is not None and cxp_fav.monto_pendiente_usd == Decimal("100.00")

    # 3. Serial duplicado -> HTTP 409
    cxc2 = CuentaPorCobrar(
        sucursal_id=suc.id,
        tipo=TipoCuentaPorCobrar.CLIENTE.value,
        cliente_id=cliente.id,
        monto_original_usd=Decimal("300.00"),
        saldo_pendiente_usd=Decimal("300.00"),
        estado=EstadoCuentaPorCobrar.PENDIENTE.value,
    )
    bd.add(cxc2)
    bd.flush()
    with pytest.raises(HTTPException) as exc_dup:
        cobrar_cxc_con_mercancia(
            cxc_id=cxc2.id,
            datos=CobrarCxcMercanciaEntrada(
                equipos=[
                    EquipoRecibidoCxcItem(
                        marca="Dell",
                        modelo="Latitude 5420",
                        serial="SN-COMP-001",
                        valor_acordado_usd=Decimal("200.00"),
                    )
                ]
            ),
            usuario_actual=director,
            bd=bd,
        )
    assert exc_dup.value.status_code == 409

    # 4. Auditoría CRITICA + PDF + Balance cuadrado sin 1.1.01
    aud = bd.query(AuditLog).filter(AuditLog.entidad_id == resp["codigo"]).first()
    assert aud is not None and '"severidad": "CRITICA"' in aud.datos_nuevos_json
    pdf_resp = descargar_comprobante_compensacion_pdf(resp["codigo"], _usuario=director, bd=bd)
    assert pdf_resp.media_type == "application/pdf"
    _verificar_balance_y_sin_caja(bd)


def test_abonar_cxp_con_mercancia_al_costo_y_precio_acordado(entorno_comp):
    bd = entorno_comp["bd"]
    director = entorno_comp["director"]
    suc = entorno_comp["suc"]
    hoy = entorno_comp["hoy"]

    cxp = CuentaPorPagar(
        proveedor_nombre="Proveedor Aliado",
        concepto="Factura equipos a crédito",
        referencia="FAC-99",
        fecha_vencimiento=hoy,
        monto_original_usd=Decimal("1000.00"),
        monto_pendiente_usd=Decimal("1000.00"),
        estado="PENDIENTE",
    )
    eq1 = Equipo(
        serial="SN-ENT-001",
        marca="Lenovo",
        modelo="ThinkPad T495",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.LISTO.value,
        costo_compra_usd=Decimal("250.00"),
        primer_costo_usd=Decimal("250.00"),
        costo_final_usd=Decimal("250.00"),
    )
    eq2 = Equipo(
        serial="SN-ENT-002",
        marca="HP",
        modelo="EliteBook 840",
        ubicacion_id=suc.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("300.00"),
        primer_costo_usd=Decimal("300.00"),
        costo_final_usd=Decimal("300.00"),
    )
    bd.add_all([cxp, eq1, eq2])
    bd.flush()

    # 1. Abono AL_COSTO ($250)
    r1 = abonar_cxp_con_mercancia(
        cxp_id=cxp.id,
        datos=AbonarCxpMercanciaEntrada(
            modo="AL_COSTO",
            equipos=[EquipoEntregadoCxpItem(equipo_id=eq1.id)],
            motivo="Entrega al costo",
        ),
        usuario_actual=director,
        bd=bd,
    )
    assert r1["valor_acordado_total_usd"] == 250.0
    assert r1["diferencia_compensacion_usd"] == 0.0
    assert r1["monto_pendiente_usd"] == 750.0
    assert r1["estado"] == "PARCIAL"
    bd.refresh(eq1)
    assert eq1.estado == EstadoEquipo.ENTREGADO_COMPENSACION.value

    # 2. Abono PRECIO_ACORDADO ($350 acordado vs $300 costo -> ganancia $50 en 8.1.04)
    r2 = abonar_cxp_con_mercancia(
        cxp_id=cxp.id,
        datos=AbonarCxpMercanciaEntrada(
            modo="PRECIO_ACORDADO",
            equipos=[EquipoEntregadoCxpItem(serial="SN-ENT-002", valor_acordado_usd=Decimal("350.00"))],
            motivo="Entrega a precio acordado",
        ),
        usuario_actual=director,
        bd=bd,
    )
    assert r2["valor_acordado_total_usd"] == 350.0
    assert r2["costo_real_total_usd"] == 300.0
    assert r2["diferencia_compensacion_usd"] == 50.0
    assert r2["monto_pendiente_usd"] == 400.0

    movs = bd.query(MovimientoInventario).filter(MovimientoInventario.equipo_id.in_([eq1.id, eq2.id])).all()
    assert len(movs) == 2
    _verificar_balance_y_sin_caja(bd)


def test_cruce_cxc_vs_cxp_y_rbac_403(entorno_comp):
    bd = entorno_comp["bd"]
    director = entorno_comp["director"]
    asesora = entorno_comp["asesora"]
    tecnico = entorno_comp["tecnico"]
    suc = entorno_comp["suc"]
    cliente = entorno_comp["cliente"]
    hoy = entorno_comp["hoy"]

    cxc = CuentaPorCobrar(
        sucursal_id=suc.id,
        tipo=TipoCuentaPorCobrar.CLIENTE.value,
        cliente_id=cliente.id,
        monto_original_usd=Decimal("400.00"),
        saldo_pendiente_usd=Decimal("400.00"),
        estado=EstadoCuentaPorCobrar.PENDIENTE.value,
    )
    cxp = CuentaPorPagar(
        proveedor_nombre="Aliado Comercial Test",
        concepto="Deuda equipos",
        fecha_vencimiento=hoy,
        monto_original_usd=Decimal("250.00"),
        monto_pendiente_usd=Decimal("250.00"),
        estado="PENDIENTE",
    )
    bd.add_all([cxc, cxp])
    bd.commit()

    # Excede min(400, 250) -> 400
    with pytest.raises(HTTPException) as exc_max:
        cruzar_cxc_vs_cxp(
            datos=CruzarCxcCxpEntrada(cxc_id=cxc.id, cxp_id=cxp.id, monto_usd=Decimal("300.00"), motivo="Cruce excesivo"),
            usuario_actual=director,
            bd=bd,
        )
    assert exc_max.value.status_code == 400

    # Cruce válido de $250 -> CxP queda PAGADA ($0), CxC queda en $150
    res = cruzar_cxc_vs_cxp(
        datos=CruzarCxcCxpEntrada(cxc_id=cxc.id, cxp_id=cxp.id, monto_usd=Decimal("250.00"), motivo="Compensación mutua"),
        usuario_actual=director,
        bd=bd,
    )
    assert res["cxc_saldo_pendiente_usd"] == 150.0
    assert res["cxp_monto_pendiente_usd"] == 0.0
    assert res["cxp_estado"] == "PAGADA"
    _verificar_balance_y_sin_caja(bd)

    # RBAC HTTP 403 para ASESORA y TECNICO vía TestClient
    def _override_bd():
        yield bd

    app.main.app.dependency_overrides[obtener_bd] = _override_bd
    try:
        client = TestClient(app.main.app)
        for user in (asesora, tecnico):
            token = crear_token_acceso(user)
            headers = {"Authorization": f"Bearer {token}"}
            r_cxc = client.post(
                f"/api/finanzas/cxc/{cxc.id}/cobrar-con-mercancia",
                json={"equipos": [{"marca": "HP", "modelo": "840", "serial": "SN-403", "valor_acordado_usd": 100}]},
                headers=headers,
            )
            r_cxp = client.post(
                f"/api/finanzas/cxp/{cxp.id}/abonar-con-mercancia",
                json={"modo": "AL_COSTO", "equipos": [{"serial": "SN-403"}]},
                headers=headers,
            )
            r_cruce = client.post(
                "/api/finanzas/cruzar-cxc-cxp",
                json={"cxc_id": cxc.id, "cxp_id": cxp.id, "monto_usd": 10, "motivo": "Intento RBAC"},
                headers=headers,
            )
            assert r_cxc.status_code == 403
            assert r_cxp.status_code == 403
            assert r_cruce.status_code == 403
    finally:
        app.main.app.dependency_overrides.clear()
