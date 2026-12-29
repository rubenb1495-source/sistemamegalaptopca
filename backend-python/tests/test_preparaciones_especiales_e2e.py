from __future__ import annotations

import json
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
from app.modelos_contabilidad import AsientoContable, AsientoDetalle
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.modelos_taller import Preparacion
from app.rutas.logistica import obtener_bodega
from app.rutas.preparacion_masiva import COLUMNAS_OFICIALES_28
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

    hoy = date.today()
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
        nombre="Jorvys Tecnico",
        correo="jorvys.e2e@megalaptop.local",
        clave_hash=generar_hash_clave("ClaveTest123!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=bodega.id,
        activo=True,
    )
    bd.add(tec)

    art_eq = CatalogoArticulo(
        sku="EQ-E2E-5420",
        descripcion="Dell Latitude 5420 E2E",
        tipo=TipoArticulo.EQUIPO.value,
        activo=True,
    )
    art_ram = CatalogoArticulo(
        sku="RAM-E2E-8GB",
        descripcion="RAM 8GB DDR4 E2E",
        tipo=TipoArticulo.COMPONENTE.value,
        activo=True,
    )
    bd.add_all([art_eq, art_ram])
    bd.flush()

    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.COMPRA.value,
            articulo_id=art_ram.id,
            equipo_id=None,
            sucursal_id=bodega.id,
            cantidad=5,
            costo_unitario_usd=Decimal("15.00"),
            documento_ref="COMP-E2E-RAM",
            motivo="Stock inicial E2E",
            usuario_id=None,
        )
    )

    eq_esp = Equipo(
        serial="SN-E2E-ESP-01",
        articulo_id=art_eq.id,
        modelo="Dell Latitude 5420 Base",
        ubicacion_id=bodega.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("180.00"),
        primer_costo_usd=Decimal("180.00"),
        costo_final_usd=Decimal("180.00"),
    )
    eq_std = Equipo(
        serial="SN-E2E-STD-02",
        articulo_id=art_eq.id,
        modelo="Lenovo T14 Base",
        ubicacion_id=bodega.id,
        estado=EstadoEquipo.POR_PREPARAR.value,
        costo_compra_usd=Decimal("200.00"),
        primer_costo_usd=Decimal("200.00"),
        costo_final_usd=Decimal("200.00"),
    )
    bd.add_all([eq_esp, eq_std])
    bd.commit()

    cliente = TestClient(app)
    tok_admin = cliente.post(
        "/api/auth/login", json={"correo": "admin", "clave": "MegaLaptop2026!"}
    ).json()["access_token"]
    tok_tec = cliente.post(
        "/api/auth/login",
        json={"correo": "jorvys.e2e@megalaptop.local", "clave": "ClaveTest123!"},
    ).json()["access_token"]

    yield {
        "cliente": cliente,
        "bd": bd,
        "hdr_admin": {"Authorization": f"Bearer {tok_admin}"},
        "hdr_tec": {"Authorization": f"Bearer {tok_tec}"},
        "tec_id": tec.id,
        "eq_esp_id": eq_esp.id,
        "eq_std_id": eq_std.id,
        "hoy": hoy,
    }

    bd.close()
    app.dependency_overrides.clear()


def _construir_csv(fila_dict: dict[str, str]) -> bytes:
    header = ";".join(COLUMNAS_OFICIALES_28)
    row = ";".join(fila_dict.get(col, "") for col in COLUMNAS_OFICIALES_28)
    return f"{header}\n{row}\n".encode("utf-8")


def test_mapeo_estricto_tecnico_aprobacion_especial_y_anulacion(entorno):
    cliente: TestClient = entorno["cliente"]
    bd = entorno["bd"]
    hdr_admin = entorno["hdr_admin"]
    hdr_tec = entorno["hdr_tec"]
    tec_id = entorno["tec_id"]
    eq_esp_id = entorno["eq_esp_id"]
    hoy: date = entorno["hoy"]

    csv_bytes = _construir_csv(
        {
            "Fecha": hoy.isoformat(),
            "Tecnico": "TECNICO_QUE_NO_EXISTE",
            "Marca": "Dell",
            "Modelo": "Latitude 5420",
            "Serial": "SN-E2E-ESP-01",
            "Procesador": "Intel Core i5-1145G7",
            "RAM_Detectada_Placa": "8GB DDR4",
            "Disco_Detectado_Placa": "256GB SSD",
            "Precio_Especial_Preparacion_USD": "12.00",
            "Detalle_Reparacion_Adicional": "Reconstrucción bisagra + pin de carga",
        }
    )

    # 1. Preview sin mapeo -> marca tecnico_requiere_mapeo y bloquea confirmar (sin fallback silencioso)
    r_prev = cliente.post(
        "/api/preparacion/carga-masiva/preview",
        headers=hdr_admin,
        files={"archivo": ("mesh.csv", csv_bytes, "text/csv")},
    )
    assert r_prev.status_code == 200, r_prev.text
    p_data = r_prev.json()
    assert p_data["errores_count"] == 1
    assert p_data["filas"][0]["tecnico_requiere_mapeo"] is True
    assert any(t["id"] == tec_id for t in p_data["tecnicos_activos"])

    r_conf_fail = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_admin,
        files={"archivo": ("mesh.csv", csv_bytes, "text/csv")},
    )
    assert r_conf_fail.status_code == 400

    # 2. Confirmar con tecnicos_json mapeado -> 201, pero ESPECIAL queda PENDIENTE de aprobación
    tec_map_str = json.dumps({"SN-E2E-ESP-01": tec_id})
    r_conf_ok = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_admin,
        files={"archivo": ("mesh.csv", csv_bytes, "text/csv")},
        data={"tecnicos_json": tec_map_str},
    )
    assert r_conf_ok.status_code == 201, r_conf_ok.text

    bd.expire_all()
    prep = bd.query(Preparacion).filter(Preparacion.equipo_id == eq_esp_id).first()
    assert prep is not None
    assert prep.tecnico_id == tec_id
    assert prep.tipo == "ESPECIAL"
    assert prep.aprobada_especial is False
    assert float(prep.pago_tecnico_usd) == 12.0

    eq_esp = bd.query(Equipo).filter(Equipo.id == eq_esp_id).first()
    assert float(eq_esp.comision_preparacion_usd) == 0.0  # Aún no aprobada
    assert float(eq_esp.costo_final_usd) == 180.0

    # No debe aparecer en resumen técnico ni comisiones antes de aprobar
    r_res_antes = cliente.get(f"/api/taller/resumen-tecnico?mes={hoy.month}&anio={hoy.year}&tecnico_id={tec_id}", headers=hdr_admin)
    assert r_res_antes.status_code == 200
    assert r_res_antes.json()["pago_preparaciones_usd"] == 0.0

    # 3. Técnico intenta aprobar su propia especial -> HTTP 403
    r_forb = cliente.patch(
        f"/api/taller/preparaciones/{prep.id}/aprobar-especial",
        headers=hdr_tec,
        json={"aprobada": True},
    )
    assert r_forb.status_code == 403

    # 4. Dirección aprueba -> suma $12 al costo del equipo, genera asiento 2.1.02 y aparece en comisiones
    r_apr = cliente.patch(
        f"/api/taller/preparaciones/{prep.id}/aprobar-especial",
        headers=hdr_admin,
        json={"aprobada": True},
    )
    assert r_apr.status_code == 200, r_apr.text
    assert r_apr.json()["aprobada_especial"] is True

    bd.expire_all()
    eq_esp = bd.query(Equipo).filter(Equipo.id == eq_esp_id).first()
    assert float(eq_esp.comision_preparacion_usd) == 12.0
    assert float(eq_esp.costo_final_usd) == 192.0
    assert eq_esp.modelo == "Dell Latitude 5420 Base"

    asiento_esp = (
        bd.query(AsientoContable)
        .filter(AsientoContable.origen_tipo == "PREPARACION_ESPECIAL", AsientoContable.origen_id == str(prep.id))
        .first()
    )
    assert asiento_esp is not None

    r_res_desp = cliente.get(f"/api/taller/resumen-tecnico?mes={hoy.month}&anio={hoy.year}&tecnico_id={tec_id}", headers=hdr_admin)
    assert r_res_desp.status_code == 200
    assert r_res_desp.json()["pago_preparaciones_usd"] == 12.0

    # 5. Dirección anula la preparación -> revierte costo a $180, excluye de comisiones y genera asiento inverso
    r_anu = cliente.patch(
        f"/api/taller/preparaciones/{prep.id}/anular",
        headers=hdr_admin,
        json={"motivo": "Monto cargado por error de prueba"},
    )
    assert r_anu.status_code == 200, r_anu.text
    assert r_anu.json()["anulada"] is True
    assert r_anu.json()["estado_comision"] == "ANULADA"

    bd.expire_all()
    eq_esp = bd.query(Equipo).filter(Equipo.id == eq_esp_id).first()
    assert float(eq_esp.comision_preparacion_usd) == 0.0
    assert float(eq_esp.costo_final_usd) == 180.0

    r_res_fin = cliente.get(f"/api/taller/resumen-tecnico?mes={hoy.month}&anio={hoy.year}&tecnico_id={tec_id}", headers=hdr_admin)
    assert r_res_fin.json()["pago_preparaciones_usd"] == 0.0

    # Partida doble global en $0.00
    tot_debe, tot_haber = bd.query(
        func.coalesce(func.sum(AsientoDetalle.debe_usd), 0),
        func.coalesce(func.sum(AsientoDetalle.haber_usd), 0),
    ).first()
    assert Decimal(str(tot_debe)) == Decimal(str(tot_haber))


def test_paridad_movimiento_inventario_carga_masiva(entorno):
    cliente: TestClient = entorno["cliente"]
    bd = entorno["bd"]
    hdr_admin = entorno["hdr_admin"]
    eq_std_id = entorno["eq_std_id"]
    hoy: date = entorno["hoy"]

    csv_bytes = _construir_csv(
        {
            "Fecha": hoy.isoformat(),
            "Tecnico": "Jorvys",
            "Marca": "Lenovo",
            "Modelo": "T14",
            "Serial": "SN-E2E-STD-02",
            "Procesador": "Intel Core i5-1145G7",
            "RAM_Agregada": "RAM-E2E-8GB",
            "RAM_Almacen": "Almacén Cristal",
        }
    )
    r = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_admin,
        files={"archivo": ("mesh_std.csv", csv_bytes, "text/csv")},
    )
    assert r.status_code == 201, r.text

    bd.expire_all()
    mov = (
        bd.query(MovimientoInventario)
        .filter(
            MovimientoInventario.equipo_id == eq_std_id,
            MovimientoInventario.documento_ref == "CARGA-MASIVA-PREP",
        )
        .first()
    )
    assert mov is not None
    # $15 componente + $1 comisión estándar = $16.00 (paridad con taller.py)
    assert float(mov.costo_unitario_usd) == 16.0
