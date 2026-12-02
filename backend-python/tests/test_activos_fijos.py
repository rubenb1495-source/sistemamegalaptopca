from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.base_datos import Base, obtener_bd
from app.main import app
from app.modelos import EstadoSucursal, RolUsuario, Sucursal, TasaDiaria, Usuario
from app.modelos_admin import ActivoFijo, ActivoFijoMovimiento
from app.modelos_contabilidad import AsientoContable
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


def _crear_headers_rol(cliente: TestClient, bd, rol: RolUsuario, correo: str) -> dict[str, str]:
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()
    usr = Usuario(
        nombre=f"Usuario {rol.value}",
        correo=correo,
        clave_hash=generar_hash_clave("ClaveTest123!"),
        rol=rol.value,
        sucursal_id=suc.id if suc else None,
        activo=True,
    )
    bd.add(usr)
    bd.commit()
    r = cliente.post("/api/auth/login", json={"correo": correo, "clave": "ClaveTest123!"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_descarga_plantilla_excel_activos_fijos(entorno):
    cliente, headers, bd = entorno
    r = cliente.get("/api/activos-fijos/plantilla-excel", headers=headers)
    assert r.status_code == 200, r.text
    assert "spreadsheetml" in r.headers.get("content-type", "")
    assert "Plantilla_Activos_Fijos.xlsx" in r.headers.get("content-disposition", "")
    assert r.content[:2] == b"PK"

    wb = load_workbook(io.BytesIO(r.content))
    assert "Activos Fijos" in wb.sheetnames
    assert "Catalogos" in wb.sheetnames
    ws_cat = wb["Catalogos"]
    sedes_en_plantilla = [
        ws_cat.cell(row=i, column=1).value
        for i in range(2, ws_cat.max_row + 1)
        if ws_cat.cell(row=i, column=1).value
    ]
    sucs_activas = [
        s.nombre
        for s in bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).all()
    ]
    for nombre in sucs_activas:
        assert nombre in sedes_en_plantilla


def test_carga_masiva_dos_sedes_balance_cuadrado_y_pyl_inalterado(entorno):
    cliente, headers, bd = entorno
    sucs = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    assert len(sucs) >= 2, "Se requieren al menos 2 sucursales/almacenes activos"
    sede_a, sede_b = sucs[0], sucs[1]

    # P&L antes de la carga masiva
    hoy_iso = date.today().isoformat()
    r_pyl_antes = cliente.get(
        f"/api/admin/estado-resultados?desde={hoy_iso}&hasta={hoy_iso}",
        headers=headers,
    )
    assert r_pyl_antes.status_code == 200, r_pyl_antes.text
    pyl_antes = r_pyl_antes.json()

    # Construir Excel con activos en 2 sedes/almacenes distintos (sin código para validar autogeneración AF-XXXX)
    wb = Workbook()
    ws = wb.active
    ws.append([
        "sucursal_o_almacen",
        "ubicacion_interna",
        "codigo_activo (opcional)",
        "categoria",
        "descripcion",
        "marca",
        "modelo",
        "serial",
        "cantidad",
        "costo_unitario_usd",
        "estado",
        "fecha_adquisicion",
        "responsable",
        "observaciones",
    ])
    ws.append([
        sede_a.nombre,
        "Vitrina Principal",
        "",
        "MOBILIARIO_EQUIPO",
        "Vitrina Exhibidora de Vidrio",
        "Genérica",
        "V-200",
        "SN-VIT-01",
        2,
        400.00,
        "OPERATIVO",
        hoy_iso,
        "Encargado Tienda",
        "Apertura inicial",
    ])
    ws.append([
        sede_b.nombre,
        "Depósito Central",
        "",
        "AIRE_REFRIGERACION",
        "Aire Acondicionado Split 24000 BTU",
        "LG",
        "S4-24",
        "SN-AC-02",
        1,
        650.00,
        "OPERATIVO",
        hoy_iso,
        "Jefe Almacén",
        "Instalado en almacén",
    ])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    # Paso 1: Preview
    r_prev = cliente.post(
        "/api/activos-fijos/importar/preview",
        headers=headers,
        files={
            "archivo": (
                "carga_activos.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert r_prev.status_code == 200, r_prev.text
    prev = r_prev.json()
    assert prev["total_filas"] == 2
    assert prev["validas"] == 2
    assert prev["con_errores"] == 0
    assert prev["valor_total_usd"] == pytest.approx(1450.00, abs=0.01)

    # Paso 2: Confirmar
    r_conf = cliente.post(
        "/api/activos-fijos/importar/confirmar",
        headers=headers,
        json={"filas": prev["filas"]},
    )
    assert r_conf.status_code == 201, r_conf.text
    conf = r_conf.json()
    assert conf["insertados"] == 2
    assert conf["valor_total_usd"] == pytest.approx(1450.00, abs=0.01)
    assert conf["asiento_id"] is not None

    # Verificar códigos autogenerados AF-XXXX y partida doble
    asiento = bd.query(AsientoContable).filter(AsientoContable.id == conf["asiento_id"]).first()
    assert asiento is not None
    assert round(sum(float(l.debe_usd) for l in asiento.detalles), 2) == 1450.00
    assert round(sum(float(l.haber_usd) for l in asiento.detalles), 2) == 1450.00

    # Verificar resumen agrupado por sede/almacén
    r_list = cliente.get("/api/activos-fijos", headers=headers)
    assert r_list.status_code == 200, r_list.text
    data_list = r_list.json()
    assert data_list["resumen"]["valor_total_usd"] == pytest.approx(1450.00, abs=0.01)
    assert all(a["codigo_activo"].startswith("AF-") for a in data_list["items"])
    por_suc = {s["sucursal_id"]: s for s in data_list["resumen"]["por_sucursal"]}
    assert por_suc[sede_a.id]["valor_total_usd"] == pytest.approx(800.00, abs=0.01)
    assert por_suc[sede_b.id]["valor_total_usd"] == pytest.approx(650.00, abs=0.01)

    # Verificar Balance General cuadrado (ecuacion_cuadrada == True, diferencia == $0.00)
    r_bal = cliente.get("/api/contabilidad/balance-general", headers=headers)
    assert r_bal.status_code == 200, r_bal.text
    bal = r_bal.json()
    assert bal["ecuacion_cuadrada"] is True
    assert abs(float(bal["diferencia_cuadre_usd"])) < 0.01

    # Verificar que el P&L NO se alteró
    r_pyl_despues = cliente.get(
        f"/api/admin/estado-resultados?desde={hoy_iso}&hasta={hoy_iso}",
        headers=headers,
    )
    assert r_pyl_despues.status_code == 200, r_pyl_despues.text
    pyl_despues = r_pyl_despues.json()
    assert pyl_despues == pyl_antes


def test_traslado_entre_tienda_y_almacen_registra_historial_y_acta_pdf(entorno):
    cliente, headers, bd = entorno
    sucs = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    sede_origen, sede_destino = sucs[0], sucs[1]

    # Registrar activo individual (apertura)
    r_alta = cliente.post(
        "/api/activos-fijos",
        headers=headers,
        json={
            "sucursal_id": sede_origen.id,
            "ubicacion_interna": "Mesón Técnico",
            "categoria": "HERRAMIENTAS_TALLER",
            "descripcion": "Microscopio Binocular Estéreo",
            "marca": "Relife",
            "modelo": "RL-M3T",
            "serial": "RL-9981",
            "cantidad": 1,
            "costo_unitario_usd": 320.00,
            "estado": "OPERATIVO",
            "responsable": "Técnico Principal",
            "es_apertura_inicial": True,
        },
    )
    assert r_alta.status_code == 201, r_alta.text
    activo = r_alta.json()
    activo_id = activo["id"]
    assert activo["codigo_activo"].startswith("AF-")

    # Trasladar entre tienda y almacén
    r_tras = cliente.post(
        f"/api/activos-fijos/{activo_id}/trasladar",
        headers=headers,
        json={
            "sucursal_destino_id": sede_destino.id,
            "ubicacion_interna": "Estantería B-2",
            "responsable": "Encargado Almacén",
            "motivo": "Reubicación temporal por inventario",
        },
    )
    assert r_tras.status_code == 200, r_tras.text
    assert r_tras.json()["sucursal_id"] == sede_destino.id

    # Verificar historial en activos_fijos_movimientos
    movs = (
        bd.query(ActivoFijoMovimiento)
        .filter(ActivoFijoMovimiento.activo_id == activo_id)
        .order_by(ActivoFijoMovimiento.id.asc())
        .all()
    )
    tipos = [m.tipo_movimiento for m in movs]
    assert "ALTA" in tipos
    assert "TRASLADO" in tipos
    mov_tras = [m for m in movs if m.tipo_movimiento == "TRASLADO"][-1]
    assert mov_tras.sucursal_origen == sede_origen.nombre
    assert mov_tras.sucursal_destino == sede_destino.nombre

    # Comprobante PDF del traslado
    r_tpdf = cliente.get(f"/api/activos-fijos/{activo_id}/traslado-pdf", headers=headers)
    assert r_tpdf.status_code == 200, r_tpdf.text
    assert "application/pdf" in r_tpdf.headers.get("content-type", "")
    assert r_tpdf.content[:4] == b"%PDF"

    # Acta PDF de Inventario por Sede/Almacén
    r_acta = cliente.get(
        f"/api/activos-fijos/acta-pdf?sucursal_id={sede_destino.id}",
        headers=headers,
    )
    assert r_acta.status_code == 200, r_acta.text
    assert "application/pdf" in r_acta.headers.get("content-type", "")
    assert r_acta.content[:4] == b"%PDF"

    # Reporte Excel filtrado
    r_xls = cliente.get("/api/activos-fijos/reporte-excel", headers=headers)
    assert r_xls.status_code == 200, r_xls.text
    assert r_xls.content[:2] == b"PK"


def test_rbac_bloquea_403_a_roles_operativos(entorno):
    cliente, _admin_headers, bd = entorno
    suc = bd.query(Sucursal).filter(Sucursal.estado == EstadoSucursal.ACTIVA.value).first()

    for rol, correo in (
        (RolUsuario.ASESORA, "asesora_af@megalaptop.ve"),
        (RolUsuario.TECNICO, "tecnico_af@megalaptop.ve"),
    ):
        h_op = _crear_headers_rol(cliente, bd, rol, correo)
        assert cliente.get("/api/activos-fijos", headers=h_op).status_code == 403
        assert cliente.get("/api/activos-fijos/plantilla-excel", headers=h_op).status_code == 403
        assert cliente.get("/api/activos-fijos/acta-pdf", headers=h_op).status_code == 403
        r_post = cliente.post(
            "/api/activos-fijos",
            headers=h_op,
            json={
                "sucursal_id": suc.id,
                "categoria": "OTROS",
                "descripcion": "Intento no autorizado",
                "cantidad": 1,
                "costo_unitario_usd": 50.00,
                "es_apertura_inicial": True,
            },
        )
        assert r_post.status_code == 403
        r_conf = cliente.post(
            "/api/activos-fijos/importar/confirmar",
            headers=h_op,
            json={
                "filas": [
                    {
                        "sucursal_id": suc.id,
                        "categoria": "OTROS",
                        "descripcion": "Bloqueado",
                        "cantidad": 1,
                        "costo_unitario_usd": 10.0,
                    }
                ]
            },
        )
        assert r_conf.status_code == 403
