from __future__ import annotations

from datetime import date
from decimal import Decimal
import io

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
    TipoArticulo,
    Usuario,
)
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.modelos_taller import RequisicionRepuesto
from app.rutas.preparacion_masiva import COLUMNAS_OFICIALES_28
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

    bd = Sesion()
    ejecutar_semilla(bd)
    ejecutar_semilla_finanzas(bd)
    ejecutar_semilla_contabilidad(bd)

    suc = bd.query(Sucursal).filter(Sucursal.nombre == "MegaLaptop Free Market").first()
    assert suc is not None

    # Crear artículo SSD en catálogo con stock en almacén
    ssd = CatalogoArticulo(
        sku="SSD-256-NVME",
        descripcion="SSD 256GB NVMe",
        categoria="Almacenamiento",
        tipo=TipoArticulo.COMPONENTE.value,
        activo=True,
    )
    bd.add(ssd)
    bd.flush()
    bd.add(
        CatalogoPrecio(
            articulo_id=ssd.id,
            precio_promo_usd=Decimal("35.00"),
            costo_referencia_usd=Decimal("22.50"),
            fecha_vigencia=date(2026, 11, 30),
        )
    )
    admin_u = bd.query(Usuario).filter(Usuario.usuario == "admin").first()
    assert admin_u is not None

    # Ingresar 3 unidades del SSD al almacén
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.COMPRA.value,
            articulo_id=ssd.id,
            sucursal_id=suc.id,
            cantidad=3,
            costo_unitario_usd=Decimal("22.50"),
            documento_ref="COMPRA-INIT-SSD",
            motivo="Stock inicial de prueba",
            usuario_id=admin_u.id,
        )
    )

    # Crear 2 equipos en PENDIENTE_REVISION
    eq_listo = Equipo(
        serial="SN-DELL-3190-OK",
        modelo="Dell Latitude 3190",
        estado=EstadoEquipo.PENDIENTE_REVISION.value,
        ubicacion_id=suc.id,
        costo_compra_usd=Decimal("100.00"),
        costo_flete_usd=Decimal("10.00"),
        primer_costo_usd=Decimal("110.00"),
        costo_final_usd=Decimal("110.00"),
    )
    eq_incidencia = Equipo(
        serial="SN-HP-840-INC",
        modelo="HP EliteBook 840 G5",
        estado=EstadoEquipo.PENDIENTE_REVISION.value,
        ubicacion_id=suc.id,
        costo_compra_usd=Decimal("150.00"),
        costo_flete_usd=Decimal("15.00"),
        primer_costo_usd=Decimal("165.00"),
        costo_final_usd=Decimal("165.00"),
    )
    bd.add_all([eq_listo, eq_incidencia])

    # Usuario técnico para validar lectura de requisiciones y alertas
    tec = Usuario(
        nombre="Luis Técnico",
        usuario="tecnico_prep",
        correo="tecnico.prep@megalaptop.com",
        clave_hash=generar_hash_clave("Tecnico2026!"),
        rol=RolUsuario.TECNICO.value,
        sucursal_id=suc.id,
        activo=True,
    )
    bd.add(tec)
    bd.commit()
    suc_nombre = suc.nombre
    ssd_id = ssd.id
    suc_id = suc.id
    bd.close()

    def _override_bd():
        s = Sesion()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[obtener_bd] = _override_bd
    cliente = TestClient(app)
    yield {
        "cliente": cliente,
        "Sesion": Sesion,
        "suc_nombre": suc_nombre,
        "suc_id": suc_id,
        "ssd_id": ssd_id,
    }
    app.dependency_overrides.clear()


def _login(cliente: TestClient, correo: str, clave: str) -> dict[str, str]:
    resp = cliente.post(
        "/api/auth/login",
        json={"correo": correo, "clave": clave},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _construir_csv_punto_y_coma(filas: list[dict[str, str]]) -> bytes:
    header = ";".join(COLUMNAS_OFICIALES_28)
    lineas = [header]
    for f in filas:
        vals = [f.get(col, "") for col in COLUMNAS_OFICIALES_28]
        lineas.append(";".join(vals))
    # Incluir BOM utf-8-sig como generan los scripts de Windows/Excel
    return ("\ufeff" + "\n".join(lineas)).encode("utf-8")


def test_carga_masiva_limpieza_stock_requisiciones_balance_y_alerta(entorno):
    cliente: TestClient = entorno["cliente"]
    Sesion = entorno["Sesion"]
    suc_nombre: str = entorno["suc_nombre"]
    suc_id: int = entorno["suc_id"]
    ssd_id: int = entorno["ssd_id"]

    hdr_admin = _login(cliente, "megalaptop.ve@gmail.com", "MegaLaptop2026!")
    hdr_tec = _login(cliente, "tecnico.prep@megalaptop.com", "Tecnico2026!")

    # 0. Verificar descarga de plantilla de 28 columnas (xlsx y csv)
    r_xlsx = cliente.get(
        "/api/preparacion/carga-masiva/plantilla?formato=xlsx",
        headers=hdr_admin,
    )
    assert r_xlsx.status_code == 200
    assert len(r_xlsx.content) > 500

    r_csv = cliente.get(
        "/api/preparacion/carga-masiva/plantilla?formato=csv",
        headers=hdr_admin,
    )
    assert r_csv.status_code == 200
    primera_linea = r_csv.content.decode("utf-8-sig").splitlines()[0]
    assert "Repuesto_Faltante" in primera_linea
    assert "Prioridad" in primera_linea
    assert "Observaciones_Tecnico" in primera_linea
    assert "Precio_Especial_Preparacion_USD" in primera_linea
    assert "Detalle_Reparacion_Adicional" in primera_linea
    assert len(primera_linea.split(";")) == 31

    # 1. Construir CSV con delimitador ';', mojibake 'MÃ³dulo(s)' y USB 'Generic Flash Disk'
    csv_bytes = _construir_csv_punto_y_coma(
        [
            {
                "Fecha": "2026-11-30",
                "Tecnico": "Luis Técnico",
                "Marca": "Dell",
                "Modelo": "Latitude 3190",
                "Serial": "SN-DELL-3190-OK",
                "Windows": "Windows 11 Pro",
                "Licencia_BIOS": "OEM-BIOS-OK",
                "Procesador": "Intel Pentium N5030",
                "GPU_Video": "Intel UHD 605",
                "RAM_Detectada_Placa": "8 GB (1 MÃ³dulo(s) DDR4)",
                "Disco_Detectado_Placa": "NVMe 256 GB | Generic Flash Disk USB Device (32 GB)",
                "Bateria_Salud_Real": "88%",
                "MAC_Address": "AA:BB:CC:11:22:33",
                "Disco_Agregado": "SSD-256-NVME",
                "Disco_Almacen": suc_nombre,
                "Repuesto_Faltante": "",
                "Prioridad": "",
                "Observaciones_Tecnico": "Limpieza y pasta tÃ©rmica aplicada",
            },
            {
                "Fecha": "2026-11-30",
                "Tecnico": "Luis Técnico",
                "Marca": "HP",
                "Modelo": "EliteBook 840 G5",
                "Serial": "SN-HP-840-INC",
                "Windows": "Windows 11 Pro",
                "Licencia_BIOS": "OEM-BIOS-HP",
                "Procesador": "Intel Core i5-8350U",
                "GPU_Video": "Intel UHD 620",
                "RAM_Detectada_Placa": "16 GB (2 MÃ³dulo(s) DDR4)",
                "Disco_Detectado_Placa": "SanDisk Cruzer Blade USB Device (16 GB) | Samsung NVMe 512 GB",
                "Bateria_Salud_Real": "12%",
                "MAC_Address": "AA:BB:CC:44:55:66",
                "Repuesto_Faltante": "Batería, Teclado",
                "Prioridad": "ALTA",
                "Observaciones_Tecnico": "Batería hinchada y teclas A/S sin respuesta",
            },
        ]
    )

    # 2. Preview: validar limpieza automática, descuento de almacén y requisiciones
    r_prev = cliente.post(
        "/api/preparacion/carga-masiva/preview",
        headers=hdr_admin,
        files={"archivo": ("Inventario_Laptops.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["total_filas"] == 2
    assert prev["validas_count"] == 2
    assert prev["errores_count"] == 0
    assert prev["resumen_listo"] == 1
    assert prev["resumen_incidencia"] == 1
    assert prev["total_requisiciones_nuevas"] == 2

    fila_ok = prev["filas"][0]
    assert fila_ok["ram_detectada"] == "8 GB (1 Módulo(s) DDR4)"
    assert fila_ok["disco_detectado"] == "NVMe 256 GB"
    assert "Generic Flash Disk" not in fila_ok["disco_detectado"]
    assert fila_ok["estado_destino"] == "LISTO"
    assert len(fila_ok["componentes_a_descontar"]) == 1
    assert fila_ok["componentes_a_descontar"][0]["sku"] == "SSD-256-NVME"

    fila_inc = prev["filas"][1]
    assert fila_inc["ram_detectada"] == "16 GB (2 Módulo(s) DDR4)"
    assert fila_inc["disco_detectado"] == "Samsung NVMe 512 GB"
    assert fila_inc["estado_destino"] == "POR_INCIDENCIA"
    assert len(fila_inc["requisiciones_a_crear"]) == 2
    assert {r["repuesto_solicitado"] for r in fila_inc["requisiciones_a_crear"]} == {
        "Batería",
        "Teclado",
    }
    assert all(r["prioridad"] == "ALTA" for r in fila_inc["requisiciones_a_crear"])

    # 3. Confirmar en transacción atómica
    r_conf = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_admin,
        files={"archivo": ("Inventario_Laptops.csv", io.BytesIO(csv_bytes), "text/csv")},
    )
    assert r_conf.status_code in (200, 201), r_conf.text
    conf = r_conf.json()
    assert conf["equipos_listos"] == 1
    assert conf["equipos_por_incidencia"] == 1
    assert conf["componentes_descontados"] == 1
    assert len(conf["requisiciones_creadas"]) == 2

    # Verificar BD: estados, limpieza, costos COGS, stock descontado y requisiciones
    bd = Sesion()
    try:
        eq1 = bd.query(Equipo).filter(Equipo.serial == "SN-DELL-3190-OK").first()
        eq2 = bd.query(Equipo).filter(Equipo.serial == "SN-HP-840-INC").first()
        assert eq1 is not None and eq2 is not None

        assert eq1.estado == EstadoEquipo.LISTO.value
        assert eq1.ram_detectada == "8 GB (1 Módulo(s) DDR4)"
        assert eq1.disco_detectado == "NVMe 256 GB"
        assert eq1.observaciones_tecnico == "Limpieza y pasta térmica aplicada"
        assert Decimal(eq1.costo_componentes_usd) == Decimal("22.50")
        assert Decimal(eq1.costo_taller_usd) == Decimal("23.50")
        assert Decimal(eq1.costo_final_usd) == Decimal("133.50")

        assert eq2.estado == EstadoEquipo.POR_INCIDENCIA.value
        assert eq2.disco_detectado == "Samsung NVMe 512 GB"

        # Stock del SSD debe haber bajado de 3 a 2
        movs = (
            bd.query(MovimientoInventario)
            .filter(
                MovimientoInventario.articulo_id == ssd_id,
                MovimientoInventario.sucursal_id == suc_id,
            )
            .all()
        )
        stock_final = sum(int(m.cantidad) for m in movs)
        assert stock_final == 2

        # 2 requisiciones en PENDIENTE casadas con SN-HP-840-INC
        reqs = (
            bd.query(RequisicionRepuesto)
            .filter(RequisicionRepuesto.serial_equipo == "SN-HP-840-INC")
            .order_by(RequisicionRepuesto.id.asc())
            .all()
        )
        assert len(reqs) == 2
        assert all(r.estado == "PENDIENTE" for r in reqs)
        assert all(r.prioridad == "ALTA" for r in reqs)
        assert {r.repuesto_solicitado for r in reqs} == {"Batería", "Teclado"}
        req_bateria_id = next(r.id for r in reqs if r.repuesto_solicitado == "Batería")
    finally:
        bd.close()

    # 4. Verificar Balance General cuadrado en $0.00
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=hdr_admin)
    assert r_bal.status_code == 200, r_bal.text
    bal = r_bal.json()
    assert bal["ecuacion_cuadrada"] is True
    assert float(bal.get("diferencia_ecuacion_usd", bal.get("diferencia_cuadre_usd", 0.0))) == 0.0

    # 5. Listar requisiciones (incluyendo vista agrupada) como técnico (solo lectura)
    r_list = cliente.get("/api/compras/requisiciones-repuestos", headers=hdr_tec)
    assert r_list.status_code == 200, r_list.text
    data_list = r_list.json()
    assert data_list["resumen"]["pendientes"] == 2
    assert data_list["resumen"]["alta_prioridad"] == 2
    assert len(data_list["agrupado_por_repuesto"]) == 2

    # 6. Técnico NO puede cambiar estado (403); Admin sí puede marcar RECIBIDO y dispara alerta
    r_forb = cliente.patch(
        f"/api/compras/requisiciones-repuestos/{req_bateria_id}/estado",
        headers=hdr_tec,
        json={"estado": "RECIBIDO"},
    )
    assert r_forb.status_code == 403

    r_rec = cliente.patch(
        f"/api/compras/requisiciones-repuestos/{req_bateria_id}/estado",
        headers=hdr_admin,
        json={"estado": "RECIBIDO"},
    )
    assert r_rec.status_code == 200, r_rec.text
    assert "SN-HP-840-INC" in r_rec.json().get("alerta_generada", "")

    # 7. Centro de Alertas debe incluir la alerta con el Serial SN-HP-840-INC
    r_alertas = cliente.get("/api/alertas/resumen", headers=hdr_tec)
    assert r_alertas.status_code == 200, r_alertas.text
    alertas = r_alertas.json()
    assert alertas["contadores"]["total_repuestos_recibidos"] >= 1
    assert any(
        a["serial_equipo"] == "SN-HP-840-INC" and a["repuesto_solicitado"] == "Batería"
        for a in alertas["alertas_repuestos_recibidos"]
    )


def test_carga_masiva_precio_especial_preparacion(entorno):
    cliente: TestClient = entorno["cliente"]
    Sesion = entorno["Sesion"]

    hdr_tec = _login(cliente, "tecnico.prep@megalaptop.com", "Tecnico2026!")

    csv_bytes = _construir_csv_punto_y_coma(
        [
            {
                "Fecha": "2026-12-24",
                "Tecnico": "Luis Técnico",
                "Marca": "Dell",
                "Modelo": "Latitude 3190",
                "Serial": "SN-DELL-3190-OK",
                "Windows": "Windows 11 Pro",
                "Procesador": "Intel Pentium N5030",
                "RAM_Detectada_Placa": "8 GB DDR4",
                "Disco_Detectado_Placa": "256 GB NVMe",
                "Observaciones_Tecnico": "Equipo entregado operativo",
                "Precio_Especial_Preparacion_USD": "8.50",
                "Detalle_Reparacion_Adicional": "Reparación de bisagra y cambio de pin de carga",
            }
        ]
    )

    r_prev = cliente.post(
        "/api/preparacion/carga-masiva/preview",
        headers=hdr_tec,
        files={"archivo": ("mesh_especial.csv", csv_bytes, "text/csv")},
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["errores_count"] == 0
    assert prev["total_pago_tecnico_usd"] == 8.5
    fila = prev["filas"][0]
    assert fila["tipo_preparacion"] == "ESPECIAL"
    assert fila["pago_tecnico_usd"] == 8.5
    assert "bisagra" in fila["detalle_reparacion_adicional"]

    r_conf = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_tec,
        files={"archivo": ("mesh_especial.csv", csv_bytes, "text/csv")},
    )
    assert r_conf.status_code == 201, r_conf.text

    with Sesion() as bd:
        from app.modelos_taller import Preparacion

        eq = bd.query(Equipo).filter(Equipo.serial == "SN-DELL-3190-OK").first()
        assert eq is not None
        assert Decimal(eq.comision_preparacion_usd) == Decimal("0.00")
        prep = bd.query(Preparacion).filter(Preparacion.equipo_id == eq.id).order_by(Preparacion.id.desc()).first()
        assert prep is not None
        assert prep.tipo == "ESPECIAL"
        assert prep.aprobada_especial is False
        assert Decimal(prep.pago_tecnico_usd) == Decimal("8.50")
        assert "Reparación de bisagra" in prep.nota
        prep_id = prep.id

    hdr_admin = _login(cliente, "admin", "MegaLaptop2026!")
    r_apr = cliente.patch(
        f"/api/taller/preparaciones/{prep_id}/aprobar-especial",
        headers=hdr_admin,
        json={"aprobada": True},
    )
    assert r_apr.status_code == 200, r_apr.text
    with Sesion() as bd:
        eq = bd.query(Equipo).filter(Equipo.serial == "SN-DELL-3190-OK").first()
        assert eq is not None
        assert Decimal(eq.comision_preparacion_usd) == Decimal("8.50")


def test_buscar_pantalla_y_almacen_sin_tildes():
    from types import SimpleNamespace
    from app.rutas.preparacion_masiva import _buscar_articulo_componente, _buscar_sucursal

    articulos = [
        SimpleNamespace(id=300, sku="PANT-PANTALLA-P-LAPTOP-14", descripcion='Pantalla p/laptop 14" 30pines sin borde'),
        SimpleNamespace(id=302, sku="PANT-PANTALLA-P-LAPTOP-14-02", descripcion='Pantalla p/laptop 14" 40pines sin borde'),
        SimpleNamespace(id=309, sku="PANT-PANTALLA-P-LAPTOP-14-04", descripcion='Pantalla p/laptop 14.1" 30pines con borde'),
        SimpleNamespace(id=303, sku="PANT-PANTALLA-P-LAPTOP-15", descripcion='Pantalla p/laptop 15.6" 30pines sin borde'),
    ]
    sucursales = [
        SimpleNamespace(id=1, nombre="MegaLaptop Free Market"),
        SimpleNamespace(id=2, nombre="MegaLaptop Gran Bazar"),
        SimpleNamespace(id=3, nombre="Almacén Cristal"),
    ]

    assert _buscar_articulo_componente("Pantalla 14 30 pines sin borde", articulos, "Pantalla").id == 300
    assert _buscar_articulo_componente('14" 40 pines sin borde', articulos, "Pantalla").id == 302
    assert _buscar_articulo_componente("15.6 30pines", articulos, "Pantalla").id == 303
    assert _buscar_articulo_componente("PANT-PANTALLA-P-LAPTOP-14", articulos, "Pantalla").id == 300

    assert _buscar_sucursal("Almacen Cristal", sucursales, 1).id == 3
    assert _buscar_sucursal("DEPOSITO", sucursales, 1).id == 3
    assert _buscar_sucursal("bodega", sucursales, 1).id == 3
    assert _buscar_sucursal("Free Market", sucursales, 3).id == 1


def test_bloqueo_antiduplicado_correccion_y_desglose(entorno):
    import json
    cliente: TestClient = entorno["cliente"]
    Sesion = entorno["Sesion"]

    hdr_tec = _login(cliente, "tecnico.prep@megalaptop.com", "Tecnico2026!")

    csv_bytes = _construir_csv_punto_y_coma(
        [
            {
                "Fecha": "2026-12-24",
                "Tecnico": "Luis Técnico",
                "Marca": "Dell",
                "Modelo": "Latitude 3190",
                "Serial": "SN-DELL-3190-OK",
                "Windows": "Windows 11 Pro",
                "Procesador": "Intel Pentium N5030",
                "RAM_Detectada_Placa": "8 GB DDR4",
                "Disco_Detectado_Placa": "256 GB NVMe",
                "Observaciones_Tecnico": "Primera preparación",
            }
        ]
    )

    # 1. Primera carga -> NUEVA (OK, paga $1.00)
    r1 = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_tec,
        files={"archivo": ("primera.csv", csv_bytes, "text/csv")},
    )
    assert r1.status_code == 201, r1.text

    # 2. Segunda carga del mismo serial sin corrección -> BLOQUEADO_DUPLICADO
    r2_prev = cliente.post(
        "/api/preparacion/carga-masiva/preview",
        headers=hdr_tec,
        files={"archivo": ("duplicada.csv", csv_bytes, "text/csv")},
    )
    assert r2_prev.status_code == 200
    d2 = r2_prev.json()
    assert d2["errores_count"] == 1
    assert d2["bloqueados_duplicado_count"] == 1
    assert d2["filas"][0]["tipo_carga"] == "BLOQUEADO_DUPLICADO"

    r2_conf = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_tec,
        files={"archivo": ("duplicada.csv", csv_bytes, "text/csv")},
    )
    assert r2_conf.status_code == 400

    # 3. Técnico marca como CORRECCION con motivo -> permitido con pago $0.00 (anti-doble pago)
    corr_payload = json.dumps({"SN-DELL-3190-OK": "Faltó actualizar observación de teclado"})
    r3_prev = cliente.post(
        "/api/preparacion/carga-masiva/preview",
        headers=hdr_tec,
        files={"archivo": ("corr.csv", csv_bytes, "text/csv")},
        data={"correcciones_json": corr_payload},
    )
    assert r3_prev.status_code == 200
    d3 = r3_prev.json()
    assert d3["errores_count"] == 0
    assert d3["filas"][0]["tipo_carga"] == "CORRECCION"
    assert d3["filas"][0]["pago_tecnico_usd"] == 0.0

    r3_conf = cliente.post(
        "/api/preparacion/carga-masiva/confirmar",
        headers=hdr_tec,
        files={"archivo": ("corr.csv", csv_bytes, "text/csv")},
        data={"correcciones_json": corr_payload},
    )
    assert r3_conf.status_code == 201, r3_conf.text

    # 4. Registrar DESGLOSE del equipo -> se habilita automáticamente como REPREP_DESGLOSE
    with Sesion() as bd:
        eq = bd.query(Equipo).filter(Equipo.serial == "SN-DELL-3190-OK").first()
        eq_id = eq.id

    r_desg = cliente.post(
        f"/api/taller/equipos/{eq_id}/desglosar",
        headers=hdr_tec,
        json={"componentes_retirados": "RAM 8GB y SSD 256GB para otra laptop", "nota": "Autorizado taller"},
    )
    assert r_desg.status_code == 200, r_desg.text

    r4_prev = cliente.post(
        "/api/preparacion/carga-masiva/preview",
        headers=hdr_tec,
        files={"archivo": ("reprep.csv", csv_bytes, "text/csv")},
    )
    assert r4_prev.status_code == 200
    d4 = r4_prev.json()
    assert d4["errores_count"] == 0
    assert d4["filas"][0]["tipo_carga"] == "REPREP_DESGLOSE"
    assert d4["filas"][0]["pago_tecnico_usd"] == 1.0



