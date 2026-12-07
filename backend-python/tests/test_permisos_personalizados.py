from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

_DIR_TESTS = str(Path(__file__).resolve().parent)
if _DIR_TESTS not in sys.path:
    sys.path.insert(0, _DIR_TESTS)

from app.base_datos import obtener_bd  # noqa: E402
from app.main import app  # noqa: E402
from app.modelos import RolUsuario, Sucursal, Usuario  # noqa: E402
from app.seguridad import crear_token_acceso, generar_hash_clave  # noqa: E402
from test_fase5 import cliente  # noqa: E402, F401


def _sesion():
    return next(app.dependency_overrides[obtener_bd]())


def test_control_accesos_permisos_personalizados_restauracion_y_rbac(
    cliente: TestClient,  # noqa: F811
) -> None:
    bd = _sesion()
    try:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        u_dir = (
            bd.query(Usuario)
            .filter(Usuario.rol == RolUsuario.DIRECCION.value, Usuario.activo.is_(True))
            .first()
        )
        assert u_dir is not None
        h_dir = {"Authorization": f"Bearer {crear_token_acceso(u_dir)}"}

        u_enc = Usuario(
            nombre="Encargado Permisos Test",
            usuario="encargado_perm_test",
            correo="encargado.perm@megalaptop.test",
            clave_hash=generar_hash_clave("Clave1234!"),
            rol=RolUsuario.ENCARGADO_TIENDA.value,
            sucursal_id=suc.id if suc else None,
            activo=True,
            tiene_acceso=True,
        )
        bd.add(u_enc)
        bd.commit()
        bd.refresh(u_enc)
        enc_id = u_enc.id
        h_enc = {"Authorization": f"Bearer {crear_token_acceso(u_enc)}"}
    finally:
        bd.close()

    # Catálogo y listado de usuarios con acceso
    r_cat = cliente.get("/api/usuarios/permisos/catalogo", headers=h_dir)
    assert r_cat.status_code == 200, r_cat.text
    grupos_cat = r_cat.json()["grupos"]
    assert len(grupos_cat) == 6
    assert sum(len(g["permisos"]) for g in grupos_cat) >= 40

    r_list = cliente.get("/api/usuarios/permisos", headers=h_dir)
    assert r_list.status_code == 200, r_list.text
    assert any(u["id"] == enc_id and u["es_personalizado"] is False for u in r_list.json())

    # Por defecto ENCARGADO_TIENDA recibe 403 en gastos y 403 en balance-general
    assert cliente.get("/api/admin/gastos", headers=h_enc).status_code == 403
    assert cliente.get("/api/contabilidad/balance-general", headers=h_enc).status_code == 403

    # 1. DIRECCION habilita 'gastos' (Solo Ver) y 'ventas_pos:editar' (Ver y Editar)
    r_put = cliente.put(
        f"/api/usuarios/{enc_id}/permisos",
        headers=h_dir,
        json={"permisos": ["ventas_pos:editar", "gastos"], "restaurar_defecto": False},
    )
    assert r_put.status_code == 200, r_put.text
    assert r_put.json()["es_personalizado"] is True
    efectivos = r_put.json()["permisos_efectivos"]
    assert "ventas_pos" in efectivos and "ventas_pos:editar" in efectivos
    assert "gastos" in efectivos and "gastos:editar" not in efectivos
    assert "gestion_contable" not in efectivos

    # 2. Verificar 200 OK en módulo marcado (/api/admin/gastos GET), 403 en edición (POST) y 403 en desmarcado (/api/contabilidad/balance-general)
    assert cliente.get("/api/admin/gastos", headers=h_enc).status_code == 200
    r_post_gasto = cliente.post(
        "/api/admin/gastos",
        headers=h_enc,
        json={
            "numero_factura": "FAC-TEST-01",
            "proveedor_nombre": "Proveedor Test",
            "categoria": "Servicios",
            "descripcion": "Prueba solo lectura",
            "fecha_emision": "2026-12-03",
            "base_imponible_usd": 100,
        },
    )
    assert r_post_gasto.status_code == 403
    assert cliente.get("/api/contabilidad/balance-general", headers=h_enc).status_code == 403

    # Verificar que GET /api/auth/me incluye permisos_efectivos y es_permisos_personalizados
    r_me = cliente.get("/api/auth/me", headers=h_enc)
    assert r_me.status_code == 200
    assert "gastos" in r_me.json()["permisos_efectivos"]
    assert r_me.json()["es_permisos_personalizados"] is True

    # 3. Restaurar permisos por defecto del rol -> vuelve a 403 en gastos
    r_reset = cliente.put(
        f"/api/usuarios/{enc_id}/permisos",
        headers=h_dir,
        json={"permisos": None, "restaurar_defecto": True},
    )
    assert r_reset.status_code == 200
    assert r_reset.json()["es_personalizado"] is False
    assert cliente.get("/api/admin/gastos", headers=h_enc).status_code == 403

    # 4. Usuario no-DIRECCION recibe 403 al intentar modificar permisos
    r_forb = cliente.put(
        f"/api/usuarios/{enc_id}/permisos",
        headers=h_enc,
        json={"permisos": ["gastos"], "restaurar_defecto": False},
    )
    assert r_forb.status_code == 403


def test_cobertura_total_rutas_api_y_asesora_con_permisos() -> None:
    from types import SimpleNamespace
    from app.main import app as fastapi_app
    from app.utils.permisos import (
        RUTAS_API_LECTURA_COMPARTIDA,
        resolver_clave_modulo_api,
        usuario_autorizado_por_permisos,
    )

    # 1. Ninguna ruta de negocio puede quedar sin mapeo en RUTAS_API_A_PERMISO
    sin_mapa = []
    for p in fastapi_app.openapi()["paths"]:
        if p.startswith("/api/auth") or p in ("/api/health", "/api/salud", "/api/sistema/sync-version"):
            continue
        if any(p == pref or p.startswith(pref + "/") for pref in RUTAS_API_LECTURA_COMPARTIDA):
            continue
        if resolver_clave_modulo_api(p) is None:
            sin_mapa.append(p)
    assert sin_mapa == [], f"Rutas API sin mapeo de permiso: {sin_mapa}"

    # 2. Una ASESORA con permisos personalizados accede a los módulos otorgados y a consultas compartidas
    asesora = SimpleNamespace(
        rol="ASESORA",
        correo="asesora@megalaptop.local",
        permisos_personalizados=[
            "historial_ventas",
            "ventas_en_vivo",
            "cierre_diario_comercial",
            "activos_fijos",
            "vueltos_pago_movil",
            "clientes",
            "inventario_equipos:editar",
            "taller_recepcion:editar",
            "taller_repuestos",
            "taller_resumen",
        ],
    )
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas/dashboard-vivo", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas/lider/cierre-diario", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/activos-fijos", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/administracion/vueltos", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/finanzas/cuentas-por-cobrar", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/inventario/equipos/1/estado", "PATCH") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/taller/recepciones", "POST") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/taller/repuestos-solicitados", "GET") is True
    assert usuario_autorizado_por_permisos(asesora, "/api/taller/resumen-tecnico", "GET") is True
    # Consultas compartidas (dropdowns) no se bloquean por usuarios_permisos
    assert usuario_autorizado_por_permisos(asesora, "/api/usuarios/operativos", "GET") is None
    assert usuario_autorizado_por_permisos(asesora, "/api/sucursales", "GET") is None
    # Módulos NO otorgados siguen bloqueados
    assert usuario_autorizado_por_permisos(asesora, "/api/finanzas/tesoreria", "GET") is False
    assert usuario_autorizado_por_permisos(asesora, "/api/ventas/1/anular", "POST") is False
