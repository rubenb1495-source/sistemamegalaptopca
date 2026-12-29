from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text

from app.base_datos import Base, SesionLocal, motor
from app.configuracion import configuracion
from app import modelos_admin as _modelos_admin  # noqa: F401
from app import modelos_alertas_operativas as _modelos_alertas_operativas  # noqa: F401
from app import modelos_contabilidad as _modelos_contabilidad  # noqa: F401
from app import modelos_finanzas as _modelos_finanzas  # noqa: F401
from app import modelos_logistica as _modelos_logistica  # noqa: F401
from app import modelos_operaciones as _modelos_operaciones  # noqa: F401
from app import modelos_prestamos_inventario as _modelos_prestamos_inventario  # noqa: F401
from app import modelos_tabulador as _modelos_tabulador  # noqa: F401
from app import modelos_taller as _modelos_taller  # noqa: F401
from app.rutas import activos_fijos, admin_importacion, administracion, alertas, alertas_operativas, apertura, auditoria_inventario, autenticacion, auth_creator, cashea_finanzas, catalogo, cierre_diario, compensaciones_finanzas, componentes_danados, contabilidad, direccion, escaner_etiquetas, estantes_cristal, finanzas, flujo_importacion, garantias_historicas, inventario_exportar, inventario_matriz, lider_comercial, logistica, logistica_avanzada, operaciones, operaciones_rapidas, preparacion_masiva, prestamos_inventario, qr_etiquetas, recepcion_compras, recepcion_tecnica, recuperacion_clave, respaldo, tabulador_precios, taller, tasas, tesoreria, transito, usuarios, ventas, vueltos_y_metas
from app.semilla import ejecutar_semilla
from app.semilla_contabilidad import ejecutar_semilla_contabilidad
from app.semilla_finanzas import ejecutar_semilla_finanzas


def asegurar_columnas_compatibles() -> None:
    """Agrega columnas nuevas de forma idempotente en PostgreSQL y SQLite sin perder datos."""
    inspector = inspect(motor)
    if inspector.has_table("equipos"):
        cols_eq_qr = {col["name"] for col in inspector.get_columns("equipos")}
        if "qr_impreso_en" not in cols_eq_qr:
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE equipos ADD COLUMN qr_impreso_en TIMESTAMP WITH TIME ZONE NULL")
                )
    if inspector.has_table("catalogo_articulos"):
        cols_art_qr = {col["name"] for col in inspector.get_columns("catalogo_articulos")}
        if "codigo_qr" not in cols_art_qr:
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE catalogo_articulos ADD COLUMN codigo_qr VARCHAR(100) NULL")
                )
    if inspector.has_table("instrumentos_financieros"):
        cols_inst = {col["name"] for col in inspector.get_columns("instrumentos_financieros")}
        for col_n, ddl_n in [
            ("es_liquido", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("activo_tesoreria", "BOOLEAN NOT NULL DEFAULT TRUE"),
        ]:
            if col_n not in cols_inst:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE instrumentos_financieros ADD COLUMN {col_n} {ddl_n}"))
        with motor.begin() as conexion:
            conexion.execute(
                text(
                    "UPDATE instrumentos_financieros "
                    "SET es_liquido = FALSE, activo_tesoreria = FALSE "
                    "WHERE LOWER(nombre) LIKE '%cashea%' "
                    "OR LOWER(nombre) LIKE '%cuenta por cobrar%' "
                    "OR LOWER(nombre) LIKE '%parte de pago%' "
                    "OR LOWER(COALESCE(tipo_instrumento, '')) IN ('cashea', 'cxc', 'credito')"
                )
            )
    if inspector.has_table("activos_fijos"):
        cols_af = {col["name"] for col in inspector.get_columns("activos_fijos")}
        for col_n, ddl_n in [
            ("ubicacion_interna", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("marca", "VARCHAR(100) NOT NULL DEFAULT ''"),
            ("modelo", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("serial", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("cantidad", "INTEGER NOT NULL DEFAULT 1"),
            ("costo_unitario_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("valor_total_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("es_apertura_inicial", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("observaciones", "TEXT NOT NULL DEFAULT ''"),
            ("actualizado_en", "TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP"),
        ]:
            if col_n not in cols_af:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE activos_fijos ADD COLUMN {col_n} {ddl_n}"))
    if inspector.has_table("requisiciones_repuestos"):
        cols_req = {col["name"] for col in inspector.get_columns("requisiciones_repuestos")}
        for col_n, ddl_n in [
            ("articulo_id", "INTEGER NULL"),
            ("cantidad", "INTEGER NOT NULL DEFAULT 1"),
            ("aprobado_por_id", "INTEGER NULL"),
            ("costo_unitario_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("stock_descontado", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ]:
            if col_n not in cols_req:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE requisiciones_repuestos ADD COLUMN {col_n} {ddl_n}"))
    if inspector.has_table("preparaciones"):
        cols_prep = {col["name"] for col in inspector.get_columns("preparaciones")}
        for col_n, ddl_n in [
            ("estado_comision", "VARCHAR(20) NOT NULL DEFAULT 'PENDIENTE'"),
            ("anulada", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("aprobada_especial", "BOOLEAN NULL"),
            ("aprobada_por_id", "INTEGER NULL"),
            ("motivo_anulacion", "TEXT NOT NULL DEFAULT ''"),
        ]:
            if col_n not in cols_prep:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE preparaciones ADD COLUMN {col_n} {ddl_n}"))
    if inspector.has_table("ventas_detalle"):
        columnas = {col["name"] for col in inspector.get_columns("ventas_detalle")}
        if "descripcion_servicio" not in columnas:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas_detalle "
                        "ADD COLUMN descripcion_servicio TEXT NOT NULL DEFAULT ''"
                    )
                )
    if inspector.has_table("terceros"):
        columnas_ter = {col["name"] for col in inspector.get_columns("terceros")}
        nuevas_terceros = [
            ("tipo_persona", "VARCHAR(20) NOT NULL DEFAULT 'NATURAL'"),
            ("tipo_documento", "VARCHAR(5) NOT NULL DEFAULT ''"),
            ("documento", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("direccion", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("saldo_favor_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
        ]
        for nombre_col, ddl_col in nuevas_terceros:
            if nombre_col not in columnas_ter:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE terceros ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("ventas"):
        columnas_vta = {col["name"] for col in inspector.get_columns("ventas")}
        if "datos_entrega_json" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN datos_entrega_json TEXT NOT NULL DEFAULT ''"
                    )
                )
        if "origen_venta" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN origen_venta VARCHAR(20) NOT NULL DEFAULT 'PASILLO'"
                    )
                )
        if "estado_comision" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN estado_comision VARCHAR(20) NOT NULL DEFAULT 'PENDIENTE'"
                    )
                )
        if "liquidacion_id" not in columnas_vta:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas "
                        "ADD COLUMN liquidacion_id INTEGER NULL"
                    )
                )
        nuevas_cashea_vta = [
            ("es_cashea", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("cashea_inicial_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_financiado_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_comision_venta_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_comision_financiado_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_iva_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_islr_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_total_cargos_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("cashea_neto_por_cobrar_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("tasa_bcv_aplicada", "NUMERIC(14, 4) NOT NULL DEFAULT 0"),
            ("tasa_usdt_aplicada", "NUMERIC(14, 4) NOT NULL DEFAULT 0"),
            ("sin_cargador", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("motivo_sin_cargador", "TEXT NOT NULL DEFAULT ''"),
        ]
        for nombre_col, ddl_col in nuevas_cashea_vta:
            if nombre_col not in columnas_vta:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE ventas ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("tasas_diarias"):
        columnas_tasas = {col["name"] for col in inspector.get_columns("tasas_diarias")}
        if "recargo_confirmado" not in columnas_tasas:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE tasas_diarias "
                        "ADD COLUMN recargo_confirmado BOOLEAN NOT NULL DEFAULT FALSE"
                    )
                )
        if "fuente_tasa" not in columnas_tasas:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE tasas_diarias "
                        "ADD COLUMN fuente_tasa VARCHAR(30) NOT NULL DEFAULT 'MANUAL'"
                    )
                )
        if "fecha_valor_bcv" not in columnas_tasas:
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE tasas_diarias ADD COLUMN fecha_valor_bcv DATE NULL")
                )
    if inspector.has_table("usuarios"):
        columnas_usr = {col["name"] for col in inspector.get_columns("usuarios")}
        nuevas_usuarios = [
            ("modalidad", "VARCHAR(20) NOT NULL DEFAULT 'PRESENCIAL'"),
            ("telefono", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("cedula", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("tiene_acceso", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("debe_cambiar_clave", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("usuario", "VARCHAR(120) NULL"),
            ("intentos_fallidos", "INTEGER NOT NULL DEFAULT 0"),
            ("cuenta_bloqueada", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("fecha_bloqueo", "TIMESTAMP NULL"),
            ("google_sub", "VARCHAR(255) NULL"),
            ("ultimo_acceso_en", "TIMESTAMP NULL"),
            ("fecha_ingreso", "DATE NULL"),
            ("fecha_egreso", "DATE NULL"),
            ("horas_jornada_diaria", "NUMERIC(4, 2) NOT NULL DEFAULT 8.00"),
            ("cargo", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("salario_base_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("comision_pasillo_pct", "NUMERIC(5, 2) NOT NULL DEFAULT 0"),
            ("comision_leads_pct", "NUMERIC(5, 2) NOT NULL DEFAULT 0"),
            ("bono_alimentacion_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("bonos_fijos_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("tipo_contrato", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("cuenta_bancaria_pago", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("equipo_ventas_id", "INTEGER NULL"),
            (
                "permisos_personalizados",
                "JSONB NULL" if motor.dialect.name == "postgresql" else "TEXT NULL",
            ),
        ]
        for nombre_col, ddl_col in nuevas_usuarios:
            if nombre_col not in columnas_usr:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE usuarios ADD COLUMN {nombre_col} {ddl_col}")
                    )
        if motor.dialect.name == "postgresql":
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE usuarios ALTER COLUMN correo DROP NOT NULL")
                )
                conexion.execute(
                    text("ALTER TABLE usuarios ALTER COLUMN clave_hash DROP NOT NULL")
                )
    if inspector.has_table("pagos"):
        columnas_pagos = {col["name"] for col in inspector.get_columns("pagos")}
        nuevas_pagos = [
            ("categoria", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("origen_tipo", "VARCHAR(40) NOT NULL DEFAULT ''"),
            ("origen_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_pagos:
            if nombre_col not in columnas_pagos:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE pagos ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("liquidaciones_comisiones"):
        columnas_liq = {col["name"] for col in inspector.get_columns("liquidaciones_comisiones")}
        nuevas_liq = [
            ("instrumento_pago_id", "INTEGER NULL"),
            ("movimiento_financiero_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_liq:
            if nombre_col not in columnas_liq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE liquidaciones_comisiones ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("equipos"):
        columnas_eq = {col["name"] for col in inspector.get_columns("equipos")}
        nuevas_eq = [
            ("es_consignacion", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("consignante_nombre", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("costo_acordado_usd", "NUMERIC(12, 2) NULL"),
        ]
        for nombre_col, ddl_col in nuevas_eq:
            if nombre_col not in columnas_eq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE equipos ADD COLUMN {nombre_col} {ddl_col}")
                    )
        # Normalización segura de estados en equipos existentes
        with motor.begin() as conexion:
            conexion.execute(
                text(
                    "UPDATE equipos SET estado = 'PENDIENTE_REVISION' "
                    "WHERE estado IS NULL OR TRIM(estado) = ''"
                )
            )
            conexion.execute(
                text(
                    "UPDATE equipos SET estado = 'LISTO' "
                    "WHERE UPPER(TRIM(estado)) = 'DISPONIBLE'"
                )
            )
    if inspector.has_table("compras"):
        columnas_cmp = {col["name"] for col in inspector.get_columns("compras")}
        nuevas_cmp = [
            ("proveedor_nombre", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("tracking_guia", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("fecha_vencimiento", "DATE NULL"),
            ("fecha_recepcion", "TIMESTAMP NULL"),
            ("recibido_por_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_cmp:
            if nombre_col not in columnas_cmp:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE compras ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("catalogo_articulos"):
        columnas_cat = {col["name"] for col in inspector.get_columns("catalogo_articulos")}
        if "stock_minimo" not in columnas_cat:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE catalogo_articulos "
                        "ADD COLUMN stock_minimo INTEGER NOT NULL DEFAULT 2"
                    )
                )
    if inspector.has_table("traslados_detalle"):
        columnas_td = {col["name"] for col in inspector.get_columns("traslados_detalle")}
        nuevas_td = [
            ("verificado", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("cantidad_recibida", "INTEGER NULL"),
            ("observacion_recepcion", "VARCHAR(255) NOT NULL DEFAULT ''"),
        ]
        for nombre_col, ddl_col in nuevas_td:
            if nombre_col not in columnas_td:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE traslados_detalle ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("equipos"):
        cols_eq_qr = {col["name"] for col in inspector.get_columns("equipos")}
        if "qr_impreso_en" not in cols_eq_qr:
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE equipos ADD COLUMN qr_impreso_en TIMESTAMP WITH TIME ZONE NULL")
                )
    if inspector.has_table("catalogo_articulos"):
        cols_art_qr = {col["name"] for col in inspector.get_columns("catalogo_articulos")}
        if "codigo_qr" not in cols_art_qr:
            with motor.begin() as conexion:
                conexion.execute(
                    text("ALTER TABLE catalogo_articulos ADD COLUMN codigo_qr VARCHAR(100) NULL")
                )
    if inspector.has_table("instrumentos_financieros"):
        columnas_inst = {col["name"] for col in inspector.get_columns("instrumentos_financieros")}
        nuevas_inst = [
            ("tipo_instrumento", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("cuenta_contable", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("sucursal_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_inst:
            if nombre_col not in columnas_inst:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE instrumentos_financieros ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("compras"):
        columnas_cmp = {col["name"] for col in inspector.get_columns("compras")}
        nuevas_cmp = [
            ("taxes_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("envio_miami_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("envio_venezuela_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("subtotal_miami_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("costo_total_aterrizado_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("descripcion_lote", "TEXT NOT NULL DEFAULT ''"),
            ("cantidad_equipos_esperados", "INTEGER NOT NULL DEFAULT 0"),
        ]
        for nombre_col, ddl_col in nuevas_cmp:
            if nombre_col not in columnas_cmp:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE compras ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("equipos"):
        columnas_eq = {col["name"] for col in inspector.get_columns("equipos")}
        nuevas_eq = [
            ("primer_costo_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("costo_componentes_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("comision_preparacion_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("costo_final_usd", "NUMERIC(12, 2) NOT NULL DEFAULT 0"),
            ("grado_estetico", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("proceso_inicial", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("windows_os", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("licencia_bios", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("gpu_video", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("ram_detectada", "VARCHAR(200) NOT NULL DEFAULT ''"),
            ("disco_detectado", "VARCHAR(255) NOT NULL DEFAULT ''"),
            ("bateria_salud_real", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("mac_address", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("observaciones_tecnico", "TEXT NOT NULL DEFAULT ''"),
        ]
        for nombre_col, ddl_col in nuevas_eq:
            if nombre_col not in columnas_eq:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE equipos ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("ventas_cashea_finanzas"):
        columnas_vcf = {col["name"] for col in inspector.get_columns("ventas_cashea_finanzas")}
        if "numero_orden_cashea" not in columnas_vcf:
            with motor.begin() as conexion:
                conexion.execute(
                    text(
                        "ALTER TABLE ventas_cashea_finanzas "
                        "ADD COLUMN numero_orden_cashea VARCHAR(80) NOT NULL DEFAULT ''"
                    )
                )
    if inspector.has_table("facturas_gastos_fiscales"):
        cols_fgf = {col["name"] for col in inspector.get_columns("facturas_gastos_fiscales")}
        for col_n, ddl_n in (
            ("referencia_pago", "VARCHAR(120) NULL"),
            ("subcategoria_servicio", "VARCHAR(120) NULL"),
        ):
            if col_n not in cols_fgf:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE facturas_gastos_fiscales ADD COLUMN {col_n} {ddl_n}")
                    )

    if inspector.has_table("cuentas_por_cobrar"):
        cols_cxc = {col["name"] for col in inspector.get_columns("cuentas_por_cobrar")}
        for col_n, ddl_n in (
            ("sucursal_id", "INTEGER NULL"),
            ("nro_nota_anterior", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("fecha_venta_original", "DATE NULL"),
            ("fecha_vencimiento", "DATE NULL"),
            ("observaciones", "TEXT NOT NULL DEFAULT ''"),
        ):
            if col_n not in cols_cxc:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE cuentas_por_cobrar ADD COLUMN {col_n} {ddl_n}")
                    )
        if motor.dialect.name == "postgresql":
            try:
                with motor.begin() as conexion:
                    conexion.execute(
                        text("ALTER TABLE cuentas_por_cobrar ALTER COLUMN venta_id DROP NOT NULL")
                    )
            except Exception:
                pass

    if inspector.has_table("cierres_diarios"):
        # 1. Deduplicar cierres diarios repetidos por (fecha, COALESCE(sucursal_id, -1)),
        #    conservando prioritariamente el ya recibido en Administración o el más reciente.
        tiene_pagos = inspector.has_table("pagos")
        with motor.begin() as conexion:
            filas = conexion.execute(
                text(
                    """
                    SELECT id, fecha, sucursal_id, resumen_json
                    FROM cierres_diarios
                    ORDER BY fecha ASC, COALESCE(sucursal_id, -1) ASC, id DESC
                    """
                )
            ).fetchall()
            por_clave: dict[tuple[str, int], list[tuple[int, bool]]] = {}
            for row in filas:
                cid = int(row[0])
                clave = (str(row[1]), int(row[2]) if row[2] is not None else -1)
                resumen_txt = str(row[3] or "")
                recibido = '"recibido": true' in resumen_txt or '"recibido":true' in resumen_txt
                por_clave.setdefault(clave, []).append((cid, recibido))

            for _clave, grupo in por_clave.items():
                if len(grupo) <= 1:
                    continue
                grupo_ordenado = sorted(grupo, key=lambda x: (0 if x[1] else 1, -x[0]))
                for dup_id, _rec in grupo_ordenado[1:]:
                    tiene_traslado = None
                    if tiene_pagos:
                        tiene_traslado = conexion.execute(
                            text(
                                "SELECT 1 FROM pagos WHERE referencia = :ref "
                                "OR (origen_tipo = 'CIERRE_DIARIO' AND origen_id = :cid) LIMIT 1"
                            ),
                            {"ref": f"REC-CIERRE-{dup_id}", "cid": dup_id},
                        ).fetchone()
                    if not tiene_traslado:
                        conexion.execute(
                            text("DELETE FROM cierres_diarios WHERE id = :cid"),
                            {"cid": dup_id},
                        )

            # 2. Índice único para impedir cierres duplicados por fecha y sucursal (incluyendo NULL / General)
            conexion.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_cierres_diarios_fecha_sucursal "
                    "ON cierres_diarios (fecha, COALESCE(sucursal_id, -1))"
                )
            )

    # Tablas de Acceso Seguro de Creador (Passkeys WebAuthn + Magic Link)
    es_pg = motor.dialect.name == "postgresql"
    tipo_pk = "SERIAL PRIMARY KEY" if es_pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    tipo_ts = "TIMESTAMPTZ" if es_pg else "DATETIME"
    with motor.begin() as conexion:
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS usuario_passkeys (
                    id {tipo_pk},
                    usuario_id INTEGER NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
                    credential_id VARCHAR(512) NOT NULL UNIQUE,
                    public_key TEXT NOT NULL,
                    sign_count INTEGER NOT NULL DEFAULT 0,
                    nombre_dispositivo VARCHAR(160) NOT NULL DEFAULT 'Dispositivo Passkey',
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    ultimo_uso_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auth_magic_links (
                    id {tipo_pk},
                    email VARCHAR(180) NOT NULL,
                    token_hash VARCHAR(128) NOT NULL UNIQUE,
                    expira_en {tipo_ts} NOT NULL,
                    usado BOOLEAN NOT NULL DEFAULT FALSE,
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS demanda_sin_stock (
                    id {tipo_pk},
                    fecha {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    sucursal VARCHAR(120) NOT NULL DEFAULT 'General',
                    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                    categoria VARCHAR(30) NOT NULL DEFAULT 'LAPTOP',
                    producto_solicitado VARCHAR(200) NOT NULL,
                    producto_normalizado VARCHAR(200) NOT NULL,
                    especificaciones_o_nota TEXT NOT NULL DEFAULT '',
                    cantidad_solicitada INTEGER NOT NULL DEFAULT 1,
                    medio_contacto VARCHAR(30) NOT NULL DEFAULT 'WHATSAPP',
                    telefono_cliente VARCHAR(60) NOT NULL DEFAULT ''
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS nomina_novedades_quincena (
                    id {tipo_pk},
                    nomina_detalle_id INTEGER NULL REFERENCES nomina_detalle(id) ON DELETE CASCADE,
                    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                    quincena VARCHAR(20) NOT NULL,
                    dias_base_quincena INTEGER NOT NULL DEFAULT 15,
                    dias_laborados_prorrateo NUMERIC(5, 2) NOT NULL DEFAULT 15.00,
                    prorrateo_motivo VARCHAR(80) NOT NULL DEFAULT '',
                    dias_extras NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
                    factor_dia_extra NUMERIC(4, 2) NOT NULL DEFAULT 1.00,
                    horas_extras NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
                    factor_hora_extra NUMERIC(4, 2) NOT NULL DEFAULT 1.50,
                    dias_no_trabajados NUMERIC(5, 2) NOT NULL DEFAULT 0.00,
                    monto_prorrateado_usd NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                    monto_dias_extras_usd NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                    monto_horas_extras_usd NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                    monto_descuento_faltas_usd NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                    monto_descuento_adelantos_usd NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                    sueldo_neto_quincena_usd NUMERIC(12, 2) NOT NULL DEFAULT 0.00,
                    detalle_novedades TEXT NOT NULL DEFAULT '',
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auditorias_inventario (
                    id {tipo_pk},
                    codigo VARCHAR(40) NOT NULL UNIQUE,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    fecha_inicio_periodo DATE NOT NULL,
                    fecha_corte DATE NOT NULL,
                    conteo_ciego BOOLEAN NOT NULL DEFAULT TRUE,
                    estado VARCHAR(20) NOT NULL DEFAULT 'ABIERTA',
                    observaciones TEXT NOT NULL DEFAULT '',
                    creado_por_id INTEGER NOT NULL REFERENCES usuarios(id),
                    cerrado_por_id INTEGER NULL REFERENCES usuarios(id),
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    cerrado_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS auditorias_inventario_detalle (
                    id {tipo_pk},
                    auditoria_id INTEGER NOT NULL REFERENCES auditorias_inventario(id) ON DELETE CASCADE,
                    tipo_item VARCHAR(20) NOT NULL,
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    equipo_id INTEGER NULL REFERENCES equipos(id),
                    articulo_id INTEGER NULL REFERENCES catalogo_articulos(id),
                    serial VARCHAR(100) NOT NULL DEFAULT '',
                    sku VARCHAR(80) NOT NULL DEFAULT '',
                    descripcion VARCHAR(255) NOT NULL DEFAULT '',
                    categoria VARCHAR(100) NOT NULL DEFAULT '',
                    estado_equipo VARCHAR(30) NOT NULL DEFAULT '',
                    cantidad_teorica INTEGER NOT NULL DEFAULT 0,
                    cantidad_contada INTEGER NULL,
                    diferencia INTEGER NOT NULL DEFAULT 0,
                    estado_verificacion VARCHAR(25) NOT NULL DEFAULT 'PENDIENTE',
                    costo_unitario_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    precio_venta_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    observacion TEXT NOT NULL DEFAULT '',
                    verificado_en {tipo_ts} NULL
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS sistema_sync_estado (
                    id INTEGER PRIMARY KEY,
                    version BIGINT NOT NULL DEFAULT 1,
                    ultimo_modulo VARCHAR(100) NOT NULL DEFAULT '',
                    actualizado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        if motor.dialect.name == "postgresql":
            conexion.execute(
                text(
                    "INSERT INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 1, 'inicio') ON CONFLICT (id) DO NOTHING"
                )
            )
        else:
            conexion.execute(
                text(
                    "INSERT OR IGNORE INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 1, 'inicio')"
                )
            )
    if inspector.has_table("ordenes_recepcion_tecnica"):
        columnas_ort = {col["name"] for col in inspector.get_columns("ordenes_recepcion_tecnica")}
        nuevas_ort = [
            ("monto_pagado_ingreso_usd", "NUMERIC(10, 2) NOT NULL DEFAULT 0"),
            ("tipo_pago_ingreso", "VARCHAR(30) NOT NULL DEFAULT ''"),
            ("instrumento_pago_id", "INTEGER NULL"),
            ("referencia_pago_ingreso", "VARCHAR(120) NOT NULL DEFAULT ''"),
            ("pago_ingreso_id", "INTEGER NULL"),
        ]
        for nombre_col, ddl_col in nuevas_ort:
            if nombre_col not in columnas_ort:
                with motor.begin() as conexion:
                    conexion.execute(
                        text(f"ALTER TABLE ordenes_recepcion_tecnica ADD COLUMN {nombre_col} {ddl_col}")
                    )
    if inspector.has_table("equipos"):
        columnas_eq_et = {col["name"] for col in inspector.get_columns("equipos")}
        for col_et, ddl_et in (
            ("version_etiqueta", "INTEGER NOT NULL DEFAULT 1"),
            ("etiqueta_impresa_en", "TIMESTAMP NULL"),
            ("estante_ubicacion", "VARCHAR(40) NULL"),
            ("marca", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("trae_cargador", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("marca_cpu", "VARCHAR(20) NULL"),
            ("familia_cpu", "VARCHAR(30) NULL"),
            ("generacion_cpu", "VARCHAR(40) NULL"),
            ("es_serie_h", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("ram_gb", "INTEGER NULL"),
            ("tipo_ram", "VARCHAR(12) NOT NULL DEFAULT 'DDR4'"),
            ("ssd_gb", "INTEGER NULL"),
            ("pantalla_pulgadas", "VARCHAR(12) NOT NULL DEFAULT '14\"'"),
            ("es_tactil", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("tiene_grafica_dedicada", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("precio_tabulador_usd", "NUMERIC(12, 2) NULL"),
            ("precio_personalizado", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("motivo_precio_personalizado", "VARCHAR(500) NULL"),
            ("alerta_margen_bajo", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("especificaciones_verificadas", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ("serial_provisional", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ):
            if col_et not in columnas_eq_et:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE equipos ADD COLUMN {col_et} {ddl_et}"))
    if inspector.has_table("ventas"):
        columnas_vta_wa = {col["name"] for col in inspector.get_columns("ventas")}
        for col_v, ddl_v in (
            ("descuento_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
            ("descuento_porcentaje", "NUMERIC(6, 2) NOT NULL DEFAULT 0"),
            ("descuento_autorizado_por", "VARCHAR(160) NOT NULL DEFAULT ''"),
            ("numero_orden_cashea", "VARCHAR(80) NOT NULL DEFAULT ''"),
            ("cashea_inicial_porcentaje", "NUMERIC(6, 2) NOT NULL DEFAULT 0"),
            ("cashea_base_cobrada", "VARCHAR(20) NOT NULL DEFAULT ''"),
        ):
            if col_v not in columnas_vta_wa:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE ventas ADD COLUMN {col_v} {ddl_v}"))
    if inspector.has_table("casos_postventa"):
        columnas_cp = {col["name"] for col in inspector.get_columns("casos_postventa")}
        for col_cp, ddl_cp in (
            ("es_venta_historica", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("venta_id", "INTEGER NULL"),
            ("tipo_item", "VARCHAR(20) NOT NULL DEFAULT 'EQUIPO'"),
            ("fecha_compra_original", "DATE NULL"),
            ("nro_nota_historica", "VARCHAR(80) NULL"),
            ("serial_historico", "VARCHAR(100) NULL"),
            ("marca_modelo_historico", "VARCHAR(200) NULL"),
            ("descripcion_componente_historico", "TEXT NULL"),
            ("sucursal_venta_original", "VARCHAR(120) NULL"),
            ("trae_cargador", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("excepcion_fuera_plazo", "BOOLEAN NOT NULL DEFAULT FALSE"),
            ("resolucion_garantia", "VARCHAR(40) NULL"),
            ("costo_garantia_usd", "NUMERIC(14, 2) NOT NULL DEFAULT 0"),
        ):
            if col_cp not in columnas_cp:
                with motor.begin() as conexion:
                    conexion.execute(text(f"ALTER TABLE casos_postventa ADD COLUMN {col_cp} {ddl_cp}"))
    if inspector.has_table("devoluciones_garantias") and not str(motor.url).startswith("sqlite"):
        try:
            with motor.begin() as conexion:
                conexion.execute(text("ALTER TABLE devoluciones_garantias ALTER COLUMN venta_id DROP NOT NULL"))
        except Exception:
            pass
    with motor.begin() as conexion:
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS escaner_sesiones (
                    id {tipo_pk},
                    codigo VARCHAR(32) NOT NULL UNIQUE,
                    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                    sucursal_id INTEGER NULL REFERENCES sucursales(id),
                    ultimo_serial VARCHAR(120) NOT NULL DEFAULT '',
                    ultimo_evento_id INTEGER NOT NULL DEFAULT 0,
                    actualizado_en TIMESTAMP NULL,
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS compra_recepcion_unidades (
                    id {tipo_pk},
                    compra_id INTEGER NOT NULL REFERENCES compras(id),
                    equipo_id INTEGER NULL REFERENCES equipos(id),
                    serial_esperado VARCHAR(100) NOT NULL DEFAULT '',
                    serial_recibido VARCHAR(100) NOT NULL DEFAULT '',
                    modelo_esperado VARCHAR(160) NOT NULL DEFAULT '',
                    modelo_recibido VARCHAR(160) NOT NULL DEFAULT '',
                    estado_unidad VARCHAR(30) NOT NULL DEFAULT 'RECIBIDO',
                    discrepancia TEXT NOT NULL DEFAULT '',
                    recibido_por_id INTEGER NULL REFERENCES usuarios(id),
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )
        conexion.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS componentes_danados (
                    id {tipo_pk},
                    codigo VARCHAR(40) NOT NULL UNIQUE,
                    articulo_id INTEGER NULL REFERENCES catalogo_articulos(id),
                    descripcion VARCHAR(255) NOT NULL,
                    sku VARCHAR(80) NOT NULL DEFAULT '',
                    sucursal_id INTEGER NOT NULL REFERENCES sucursales(id),
                    cantidad INTEGER NOT NULL DEFAULT 1,
                    origen VARCHAR(30) NOT NULL DEFAULT 'STOCK_DANADO',
                    estado VARCHAR(30) NOT NULL DEFAULT 'PENDIENTE_REVISION',
                    motivo_falla TEXT NOT NULL DEFAULT '',
                    observacion_resolucion TEXT NOT NULL DEFAULT '',
                    equipo_id INTEGER NULL REFERENCES equipos(id),
                    serial_equipo VARCHAR(100) NOT NULL DEFAULT '',
                    devolucion_id INTEGER NULL REFERENCES devoluciones_garantias(id),
                    documento_ref VARCHAR(80) NOT NULL DEFAULT '',
                    descontado_stock BOOLEAN NOT NULL DEFAULT FALSE,
                    costo_unitario_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    costo_total_usd NUMERIC(12, 2) NOT NULL DEFAULT 0,
                    registrado_por_id INTEGER NOT NULL REFERENCES usuarios(id),
                    actualizado_por_id INTEGER NULL REFERENCES usuarios(id),
                    fecha_registro DATE NOT NULL,
                    creado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    actualizado_en {tipo_ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )


@asynccontextmanager
async def ciclo_vida(_app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=motor)
    asegurar_columnas_compatibles()
    bd = SesionLocal()
    try:
        ejecutar_semilla(bd)
        ejecutar_semilla_finanzas(bd)
        ejecutar_semilla_contabilidad(bd)
        from app.servicios.tabulador_precios import asegurar_semilla_tabulador

        asegurar_semilla_tabulador(bd)
        vueltos_y_metas.asegurar_equipos_ventas_base(bd)
        # Migración segura: asignar usuario = nombre a usuarios existentes con acceso sin usuario
        from app.modelos import Usuario

        usrs_sin_usuario = (
            bd.query(Usuario)
            .filter(
                Usuario.tiene_acceso.is_(True),
                (Usuario.usuario.is_(None)) | (Usuario.usuario == ""),
            )
            .all()
        )
        if usrs_sin_usuario:
            existentes_lower = {
                (u.usuario or "").strip().lower()
                for u in bd.query(Usuario.usuario).filter(Usuario.usuario.isnot(None)).all()
                if u.usuario
            }
            for u in usrs_sin_usuario:
                base_u = " ".join((u.nombre or f"usuario_{u.id}").split())
                candidato = base_u
                if candidato.lower() in existentes_lower:
                    candidato = f"{base_u} {u.id}"
                u.usuario = candidato
                existentes_lower.add(candidato.lower())
            bd.commit()

        # Nivelación idempotente de comisiones de asesores MegaLaptop al 1%
        try:
            from decimal import Decimal as _D1pct

            _actualizados_1pct = 0
            for _u in bd.query(Usuario).all():
                if (_u.rol or "").upper() != "ASESORA":
                    continue
                _pas = _D1pct(str(getattr(_u, "comision_pasillo_pct", 0) or 0))
                _lea = _D1pct(str(getattr(_u, "comision_leads_pct", 0) or 0))
                _cambio = False
                if _pas in (_D1pct("0"), _D1pct("2"), _D1pct("2.00")):
                    _u.comision_pasillo_pct = _D1pct("1.00")
                    _cambio = True
                if _lea in (_D1pct("0"), _D1pct("8"), _D1pct("8.00")):
                    _u.comision_leads_pct = _D1pct("1.00")
                    _cambio = True
                if _cambio:
                    _actualizados_1pct += 1
            if _actualizados_1pct:
                bd.commit()
                print(f"[SYNC-COMISIONES-1PCT] Nivelados {_actualizados_1pct} asesores al 1%", flush=True)
        except Exception as _exc_1pct:
            print(f"[SYNC-COMISIONES-1PCT] ERROR {_exc_1pct}", flush=True)
            bd.rollback()

        # Saneamiento idempotente: corregir saldo negativo en "Efectivo Tienda"
        # causado por confirmar cierres históricos cuyo efectivo ya había entrado directo a Efectivo divisas.
        try:
            from decimal import Decimal as _DEf
            from app.modelos_finanzas import (
                InstrumentoFinanciero as _InstEf,
                Pago as _PagoEf,
                TipoMovimientoPago as _TmpEf,
            )

            _insts_tienda = (
                bd.query(_InstEf)
                .filter(_InstEf.nombre.ilike("%efectivo tienda%"))
                .all()
            )
            for _inst_tienda in _insts_tienda:
                _pagos_t = (
                    bd.query(_PagoEf)
                    .filter(
                        _PagoEf.instrumento_id == _inst_tienda.id,
                        _PagoEf.anulado.is_(False),
                        _PagoEf.estado_verificacion != "ANULADO",
                    )
                    .order_by(_PagoEf.id.desc())
                    .all()
                )
                _saldo_t = _DEf(str(getattr(_inst_tienda, "saldo_inicial", 0) or 0))
                for _pt in _pagos_t:
                    _v = _DEf(str(_pt.monto_moneda_origen or 0))
                    _saldo_t = (_saldo_t - _v) if _pt.tipo_movimiento == _TmpEf.EGRESO.value else (_saldo_t + _v)

                _refs_borradas: list[str] = []
                if _saldo_t < _DEf("0.00"):
                    _egresos_trasl = [
                        _p
                        for _p in _pagos_t
                        if _p.tipo_movimiento == _TmpEf.EGRESO.value
                        and _p.tipo_documento == "TRASLADO_CAJA_ADMIN"
                        and (_p.referencia or "").startswith("REC-CIERRE-")
                    ]
                    for _eg in _egresos_trasl:
                        if _saldo_t >= _DEf("0.00"):
                            break
                        _ref_eg = _eg.referencia
                        _monto_eg = _DEf(str(_eg.monto_moneda_origen or 0))
                        _pares = (
                            bd.query(_PagoEf)
                            .filter(
                                _PagoEf.tipo_documento == "TRASLADO_CAJA_ADMIN",
                                _PagoEf.referencia == _ref_eg,
                            )
                            .all()
                        )
                        for _pr in _pares:
                            bd.delete(_pr)
                        _saldo_t += _monto_eg
                        _refs_borradas.append(_ref_eg)
                    if _refs_borradas:
                        bd.commit()
                        print(
                            f"[SYNC-FIX-EFECTIVO-TIENDA-NEG] Revertidos traslados duplicados={_refs_borradas} nuevo_saldo={_saldo_t}",
                            flush=True,
                        )
        except Exception as _exc_ef:
            print(f"[SYNC-FIX-EFECTIVO-TIENDA-NEG] ERROR {_exc_ef}", flush=True)
            bd.rollback()

        # Saneamiento idempotente: anular asientos contables de ventas ya anuladas
        try:
            from app.modelos_contabilidad import AsientoContable as _AsntV
            from app.modelos_finanzas import EstadoVenta as _EstV, Venta as _VtaAn

            _vtas_anuladas = (
                bd.query(_VtaAn.id, _VtaAn.numero_venta)
                .filter(_VtaAn.estado == _EstV.ANULADA.value)
                .all()
            )
            if _vtas_anuladas:
                _claves_an = set()
                for _vid, _vnum in _vtas_anuladas:
                    _claves_an.add(str(_vid))
                    if _vnum:
                        _claves_an.add(str(_vnum))
                _asnts_colgados = (
                    bd.query(_AsntV)
                    .filter(
                        _AsntV.origen_tipo == "VENTA",
                        _AsntV.estado != "ANULADO",
                        _AsntV.origen_id.in_(list(_claves_an)),
                    )
                    .all()
                )
                if _asnts_colgados:
                    for _a in _asnts_colgados:
                        _a.estado = "ANULADO"
                    bd.commit()
                    print(
                        f"[SYNC-FIX-ASIENTOS-VENTAS-ANULADAS] Anulados {len(_asnts_colgados)} asientos de ventas anuladas",
                        flush=True,
                    )
        except Exception as _exc_av:
            print(f"[SYNC-FIX-ASIENTOS-VENTAS-ANULADAS] ERROR {_exc_av}", flush=True)
            bd.rollback()

        # Corrección idempotente Nota N-0063 (DARIANA ZAMBRANO · 2026-12-12):
        # Agregar pago inicial por Punto de Venta Bancamiga Bs 112.343,07 (Ref 000133 · Lote 24)
        # y rebajar el financiado Cashea al saldo real ($179.40) + CxC Cashea + asiento reclasificación
        try:
            from decimal import Decimal as _D63, ROUND_HALF_UP as _R63
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CxC63,
                EstadoVerificacionPago as _EstVer63,
                InstrumentoFinanciero as _Inst63,
                MonedaInstrumento as _Mon63,
                Pago as _Pago63,
                TipoDocumentoPago as _TipDoc63,
                TipoMovimientoPago as _TipMov63,
                Venta as _Venta63,
            )
            from app.modelos_contabilidad import AsientoContable as _As63
            from app.servicios.contabilidad import (
                crear_asiento_contable as _reg_as63,
            )

            _v63 = bd.query(_Venta63).filter(_Venta63.numero_venta == "N-0063").first()
            if _v63 is not None:
                _ya_pos = (
                    bd.query(_Pago63)
                    .filter(
                        _Pago63.venta_id == _v63.id,
                        _Pago63.anulado.is_(False),
                        _Pago63.moneda == _Mon63.BS.value,
                        _Pago63.monto_moneda_origen == _D63("112343.07"),
                    )
                    .first()
                )
                if _ya_pos is None:
                    _inst_pos = (
                        bd.query(_Inst63)
                        .filter(
                            _Inst63.nombre.ilike("%Bancamiga%Punto de Venta%"),
                            _Inst63.activo.is_(True),
                        )
                        .first()
                    ) or (
                        bd.query(_Inst63)
                        .filter(
                            _Inst63.nombre.ilike("%Bancamiga%"),
                            _Inst63.moneda == _Mon63.BS.value,
                            _Inst63.activo.is_(True),
                        )
                        .order_by(_Inst63.id.asc())
                        .first()
                    )
                    _pagos_v63 = (
                        bd.query(_Pago63)
                        .filter(_Pago63.venta_id == _v63.id, _Pago63.anulado.is_(False))
                        .all()
                    )
                    _pago_cashea = next(
                        (
                            p
                            for p in _pagos_v63
                            if p.instrumento and "cashea" in (p.instrumento.nombre or "").lower()
                        ),
                        None,
                    )
                    if _inst_pos is not None and _pago_cashea is not None:
                        _tasa_bcv = _D63(_v63.tasa_bcv_aplicada or _v63.tasa_bcv_snapshot or 0)
                        _tasa_usdt = _D63(_v63.tasa_usdt_aplicada or _v63.tasa_usdt_snapshot or 0)
                        if _tasa_bcv <= 0:
                            _tasa_bcv = _D63("939.3233")
                        _monto_bs = _D63("112343.07")
                        _usd_nom_pos = (_monto_bs / _tasa_bcv).quantize(_D63("0.01"), rounding=_R63)
                        _usd_real_pos = (
                            (_monto_bs / _tasa_usdt).quantize(_D63("0.01"), rounding=_R63)
                            if _tasa_usdt > 0
                            else _usd_nom_pos
                        )
                        _total_reg = _D63(_v63.total_regular_usd or _D63("299.00"))
                        _cashea_nuevo = (_total_reg - _usd_nom_pos).quantize(_D63("0.01"), rounding=_R63)
                        if _cashea_nuevo > _D63("0.00"):
                            _total_promo = _D63(_v63.total_promo_usd or _total_reg)
                            _prop_pos = (_usd_nom_pos / _total_reg) if _total_reg > 0 else _D63("0.40")
                            _cubre_promo_pos = (_total_promo * _prop_pos).quantize(_D63("0.01"), rounding=_R63)
                            _cubre_promo_cashea = (_total_promo - _cubre_promo_pos).quantize(_D63("0.01"), rounding=_R63)

                            # 1. Rebajar pago Cashea financiado al saldo real ($179.40)
                            _pago_cashea.monto_moneda_origen = _cashea_nuevo
                            _pago_cashea.usd_nominal = _cashea_nuevo
                            _pago_cashea.usd_real = _cashea_nuevo
                            _pago_cashea.cubre_promo_usd = _cubre_promo_cashea

                            # 2. Insertar pago inicial Punto de Venta Bancamiga Bs 112.343,07 (Ref 000133 · Lote 24)
                            bd.add(
                                _Pago63(
                                    venta_id=_v63.id,
                                    instrumento_id=_inst_pos.id,
                                    fecha=_v63.fecha,
                                    tipo_movimiento=_TipMov63.INGRESO.value,
                                    tipo_documento=_TipDoc63.VENTA.value,
                                    monto_moneda_origen=_monto_bs,
                                    moneda=_Mon63.BS.value,
                                    tasa_bcv_dia=_tasa_bcv,
                                    tasa_usdt_dia=_tasa_usdt,
                                    usd_nominal=_usd_nom_pos,
                                    usd_real=_usd_real_pos,
                                    cubre_promo_usd=_cubre_promo_pos,
                                    referencia="000133",
                                    estado_verificacion=_EstVer63.CONFIRMADO.value,
                                    nota="Punto de venta Bancamiga · Ref 000133 · Lote 24 (Inicial Cashea N-0063)",
                                )
                            )

                            # 3. Actualizar campos Cashea en Venta
                            _v63.cashea_inicial_usd = _usd_nom_pos
                            _v63.cashea_financiado_usd = _cashea_nuevo

                            # 4. Actualizar CxC Cashea vinculada a N-0063
                            _cxc63 = (
                                bd.query(_CxC63)
                                .filter(_CxC63.venta_id == _v63.id)
                                .first()
                            )
                            if _cxc63 is not None:
                                _cxc63.monto_original_usd = _cashea_nuevo
                                if _cxc63.estado != "PAGADA":
                                    _cxc63.saldo_pendiente_usd = _cashea_nuevo

                            # 5. Asiento de reclasificación cuadrado (Debe 1.1.01 / Haber 1.1.02.02)
                            if bd.query(_As63).filter(_As63.origen_id == "CORR-N-0063-POS").first() is None:
                                _reg_as63(
                                    bd=bd,
                                    usuario=None,
                                    fecha_op=_v63.fecha,
                                    descripcion="Corrección N-0063: Inicial Punto de Venta Bancamiga Bs 112.343,07 (Ref 000133 · Lote 24)",
                                    origen_tipo="VENTA",
                                    origen_id="CORR-N-0063-POS",
                                    lineas=[
                                        {
                                            "cuenta_codigo": "1.1.01",
                                            "debe_usd": _usd_nom_pos,
                                            "haber_usd": _D63("0"),
                                            "nota": "Ingreso Punto de Venta Bancamiga Bs 112.343,07 (Ref 000133 · Lote 24)",
                                        },
                                        {
                                            "cuenta_codigo": "1.1.02.02",
                                            "debe_usd": _D63("0"),
                                            "haber_usd": _usd_nom_pos,
                                            "nota": "Rebaja CxC Cashea N-0063 por inicial cobrada en POS",
                                        },
                                    ],
                                )
                            bd.commit()
                            print(
                                f"[SYNC-FIX-N0063] OK POS={_monto_bs} Bs ({_usd_nom_pos} USD) + Cashea={_cashea_nuevo} USD",
                                flush=True,
                            )
        except Exception as _exc_63:
            print(f"[SYNC-FIX-N0063] ERROR {_exc_63}", flush=True)
            bd.rollback()

        # Corrección idempotente Nota N-0096 (Maria Salazar · 2026-12-19):
        # Inicial $189.25 (Bs 179.295,45) pagado por Punto de Venta Bancamiga Ref 861370
        # y resto ($278.75) financiado por Cashea (#270180152) + CxC Cashea + VentaCasheaFinanzas + asiento reclasificación
        try:
            from decimal import Decimal as _D96, ROUND_HALF_UP as _R96
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CxC96,
                EstadoVerificacionPago as _EstVer96,
                InstrumentoFinanciero as _Inst96,
                MonedaInstrumento as _Mon96,
                Pago as _Pago96,
                TipoDocumentoPago as _TipDoc96,
                TipoMovimientoPago as _TipMov96,
                Venta as _Venta96,
                VentaCasheaFinanzas as _VCF96,
            )
            from app.modelos_contabilidad import AsientoContable as _As96
            from app.servicios.contabilidad import (
                crear_asiento_contable as _reg_as96,
            )

            _v96 = bd.query(_Venta96).filter(_Venta96.numero_venta == "N-0096").first()
            if _v96 is not None:
                _ya_pos96 = (
                    bd.query(_Pago96)
                    .filter(
                        _Pago96.venta_id == _v96.id,
                        _Pago96.anulado.is_(False),
                        _Pago96.moneda == _Mon96.BS.value,
                        _Pago96.referencia == "861370",
                    )
                    .first()
                )
                if _ya_pos96 is None:
                    _inst_pos96 = (
                        bd.query(_Inst96)
                        .filter(
                            _Inst96.nombre.ilike("%Bancamiga%Punto de Venta%"),
                            _Inst96.activo.is_(True),
                        )
                        .first()
                    ) or (
                        bd.query(_Inst96)
                        .filter(
                            _Inst96.nombre.ilike("%Bancamiga%"),
                            _Inst96.moneda == _Mon96.BS.value,
                            _Inst96.activo.is_(True),
                        )
                        .order_by(_Inst96.id.asc())
                        .first()
                    )
                    _pagos_v96 = (
                        bd.query(_Pago96)
                        .filter(_Pago96.venta_id == _v96.id, _Pago96.anulado.is_(False))
                        .all()
                    )
                    _pago_cashea96 = next(
                        (
                            p
                            for p in _pagos_v96
                            if p.instrumento and "cashea" in (p.instrumento.nombre or "").lower()
                        ),
                        None,
                    )
                    if _inst_pos96 is not None and _pago_cashea96 is not None:
                        _tasa_bcv96 = _D96(_v96.tasa_bcv_snapshot or 0)
                        _tasa_usdt96 = _D96(_v96.tasa_usdt_snapshot or 0)
                        if _tasa_bcv96 <= 0:
                            _tasa_bcv96 = _D96("947.4028")
                        _monto_bs96 = _D96("179295.45")
                        _usd_nom_pos96 = _D96("189.25")
                        _usd_real_pos96 = (
                            (_monto_bs96 / _tasa_usdt96).quantize(_D96("0.01"), rounding=_R96)
                            if _tasa_usdt96 > 0
                            else _usd_nom_pos96
                        )
                        _total_reg96 = _D96(_v96.total_regular_usd or _D96("468.00"))
                        _cashea_nuevo96 = (_total_reg96 - _usd_nom_pos96).quantize(_D96("0.01"), rounding=_R96)
                        _total_promo96 = _D96(_v96.total_promo_usd or _D96("360.00"))
                        _prop_pos96 = (_usd_nom_pos96 / _total_reg96) if _total_reg96 > 0 else _D96("0.4044")
                        _cubre_promo_pos96 = (_total_promo96 * _prop_pos96).quantize(_D96("0.01"), rounding=_R96)
                        _cubre_promo_cashea96 = (_total_promo96 - _cubre_promo_pos96).quantize(_D96("0.01"), rounding=_R96)
                        _usd_real_total96 = _D96(_pago_cashea96.usd_real or _D96("403.08"))
                        _usd_real_cashea96 = max(_D96("0.00"), (_usd_real_total96 - _usd_real_pos96).quantize(_D96("0.01"), rounding=_R96))

                        # 1. Rebajar pago Cashea financiado al saldo real ($278.75)
                        _pago_cashea96.monto_moneda_origen = _cashea_nuevo96
                        _pago_cashea96.usd_nominal = _cashea_nuevo96
                        _pago_cashea96.usd_real = _usd_real_cashea96
                        _pago_cashea96.cubre_promo_usd = _cubre_promo_cashea96

                        # 2. Insertar pago inicial Punto de Venta Bancamiga Bs 179.295,45 ($189.25 · Ref 861370)
                        bd.add(
                            _Pago96(
                                venta_id=_v96.id,
                                instrumento_id=_inst_pos96.id,
                                fecha=_v96.fecha,
                                tipo_movimiento=_TipMov96.INGRESO.value,
                                tipo_documento=_TipDoc96.VENTA.value,
                                monto_moneda_origen=_monto_bs96,
                                moneda=_Mon96.BS.value,
                                tasa_bcv_dia=_tasa_bcv96,
                                tasa_usdt_dia=_tasa_usdt96,
                                usd_nominal=_usd_nom_pos96,
                                usd_real=_usd_real_pos96,
                                cubre_promo_usd=_cubre_promo_pos96,
                                referencia="861370",
                                estado_verificacion=_EstVer96.CONFIRMADO.value,
                                nota="Punto de venta Bancamiga · Ref 861370 · Bs 179.295,45 (Inicial Cashea N-0096)",
                            )
                        )

                        # 3. Recalcular cargos Cashea y actualizar Venta + VentaCasheaFinanzas
                        _com_venta = (_total_reg96 * _D96("0.04")).quantize(_D96("0.01"), rounding=_R96)
                        _com_fin = (_cashea_nuevo96 * _D96("0.04")).quantize(_D96("0.01"), rounding=_R96)
                        _iva_c = (_com_venta * _D96("0.16")).quantize(_D96("0.01"), rounding=_R96)
                        _islr_c = (_com_venta * _D96("0.02")).quantize(_D96("0.01"), rounding=_R96)
                        _tot_cargos = (_com_venta + _com_fin + _iva_c + _islr_c).quantize(_D96("0.01"), rounding=_R96)
                        _neto_cashea = (_cashea_nuevo96 - _tot_cargos).quantize(_D96("0.01"), rounding=_R96)
                        _pct_ini = ((_usd_nom_pos96 / _total_reg96) * _D96("100")).quantize(_D96("0.01"), rounding=_R96)

                        _v96.cashea_inicial_usd = _usd_nom_pos96
                        _v96.cashea_financiado_usd = _cashea_nuevo96
                        _v96.cashea_inicial_porcentaje = _pct_ini
                        _v96.cashea_comision_venta_usd = _com_venta
                        _v96.cashea_comision_financiado_usd = _com_fin
                        _v96.cashea_iva_usd = _iva_c
                        _v96.cashea_islr_usd = _islr_c
                        _v96.cashea_total_cargos_usd = _tot_cargos
                        _v96.cashea_neto_por_cobrar_usd = _neto_cashea

                        _vcf96 = bd.query(_VCF96).filter(_VCF96.venta_id == _v96.id).first()
                        if _vcf96 is not None:
                            _vcf96.inicial_cobrada_usd = _usd_nom_pos96
                            _vcf96.monto_financiado_usd = _cashea_nuevo96
                            _vcf96.cashea_comision_venta_usd = _com_venta
                            _vcf96.cashea_comision_financiado_usd = _com_fin
                            _vcf96.cashea_iva_usd = _iva_c
                            _vcf96.cashea_islr_usd = _islr_c
                            _vcf96.cashea_total_cargos_usd = _tot_cargos
                            _vcf96.cashea_neto_por_cobrar_usd = _neto_cashea
                            _vcf96.cashea_neto_bs = (_neto_cashea * _tasa_bcv96).quantize(_D96("0.01"), rounding=_R96)
                            if _tasa_usdt96 > 0:
                                _vcf96.cashea_neto_usdt = (_vcf96.cashea_neto_bs / _tasa_usdt96).quantize(_D96("0.01"), rounding=_R96)

                        # 4. Actualizar CxC Cashea vinculada a N-0096
                        _cxc96 = bd.query(_CxC96).filter(_CxC96.venta_id == _v96.id).first()
                        if _cxc96 is not None:
                            _cxc96.monto_original_usd = _cashea_nuevo96
                            if _cxc96.estado != "PAGADA":
                                _cxc96.saldo_pendiente_usd = _cashea_nuevo96

                        # 5. Asiento de reclasificación cuadrado (Debe 1.1.01 / Haber 1.1.02.02)
                        if bd.query(_As96).filter(_As96.origen_id == "CORR-N-0096-POS").first() is None:
                            _reg_as96(
                                bd=bd,
                                usuario=None,
                                fecha_op=_v96.fecha,
                                descripcion="Corrección N-0096: Inicial Punto de Venta Bancamiga Bs 179.295,45 ($189.25 · Ref 861370)",
                                origen_tipo="VENTA",
                                origen_id="CORR-N-0096-POS",
                                lineas=[
                                    {
                                        "cuenta_codigo": "1.1.01",
                                        "debe_usd": _usd_nom_pos96,
                                        "haber_usd": _D96("0"),
                                        "nota": "Ingreso Punto de Venta Bancamiga Bs 179.295,45 (Ref 861370 · N-0096)",
                                    },
                                    {
                                        "cuenta_codigo": "1.1.02.02",
                                        "debe_usd": _D96("0"),
                                        "haber_usd": _usd_nom_pos96,
                                        "nota": "Rebaja CxC Cashea N-0096 por inicial cobrada en POS",
                                    },
                                ],
                            )
                        bd.commit()
                        print(
                            f"[SYNC-FIX-N0096] OK POS={_monto_bs96} Bs ({_usd_nom_pos96} USD) + Cashea={_cashea_nuevo96} USD",
                            flush=True,
                        )
        except Exception as _exc_96:
            print(f"[SYNC-FIX-N0096] ERROR {_exc_96}", flush=True)
            bd.rollback()

        # Corrección idempotente Nota N-0093 (Andrea Gomez · 2026-12-19):
        # Inicial $5.20 (Bs 4.926,48) pagado por Punto de Venta Bancamiga Ref 147
        # y resto ($20.80) financiado por Cashea (#269474562) + CxC Cashea + VentaCasheaFinanzas + asiento reclasificación
        try:
            from decimal import Decimal as _D93, ROUND_HALF_UP as _R93
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CxC93,
                EstadoVerificacionPago as _EstVer93,
                InstrumentoFinanciero as _Inst93,
                MonedaInstrumento as _Mon93,
                Pago as _Pago93,
                TipoDocumentoPago as _TipDoc93,
                TipoMovimientoPago as _TipMov93,
                Venta as _Venta93,
                VentaCasheaFinanzas as _VCF93,
            )
            from app.modelos_contabilidad import AsientoContable as _As93
            from app.servicios.contabilidad import (
                crear_asiento_contable as _reg_as93,
            )

            _v93 = bd.query(_Venta93).filter(_Venta93.numero_venta == "N-0093").first()
            if _v93 is not None:
                _ya_pos93 = (
                    bd.query(_Pago93)
                    .filter(
                        _Pago93.venta_id == _v93.id,
                        _Pago93.anulado.is_(False),
                        _Pago93.moneda == _Mon93.BS.value,
                        _Pago93.referencia == "147",
                    )
                    .first()
                )
                if _ya_pos93 is None:
                    _inst_pos93 = (
                        bd.query(_Inst93)
                        .filter(
                            _Inst93.nombre.ilike("%Bancamiga%Punto de Venta%"),
                            _Inst93.activo.is_(True),
                        )
                        .first()
                    ) or (
                        bd.query(_Inst93)
                        .filter(
                            _Inst93.nombre.ilike("%Bancamiga%"),
                            _Inst93.moneda == _Mon93.BS.value,
                            _Inst93.activo.is_(True),
                        )
                        .order_by(_Inst93.id.asc())
                        .first()
                    )
                    _pagos_v93 = (
                        bd.query(_Pago93)
                        .filter(_Pago93.venta_id == _v93.id, _Pago93.anulado.is_(False))
                        .all()
                    )
                    _pago_cashea93 = next(
                        (
                            p
                            for p in _pagos_v93
                            if p.instrumento and "cashea" in (p.instrumento.nombre or "").lower()
                        ),
                        None,
                    )
                    if _inst_pos93 is not None and _pago_cashea93 is not None:
                        _tasa_bcv93 = _D93(_v93.tasa_bcv_snapshot or 0)
                        _tasa_usdt93 = _D93(_v93.tasa_usdt_snapshot or 0)
                        if _tasa_bcv93 <= 0:
                            _tasa_bcv93 = _D93("947.4028")
                        _monto_bs93 = _D93("4926.48")
                        _usd_nom_pos93 = _D93("5.20")
                        _usd_real_pos93 = (
                            (_monto_bs93 / _tasa_usdt93).quantize(_D93("0.01"), rounding=_R93)
                            if _tasa_usdt93 > 0
                            else _usd_nom_pos93
                        )
                        _total_reg93 = _D93(_v93.total_regular_usd or _D93("26.00"))
                        _cashea_nuevo93 = (_total_reg93 - _usd_nom_pos93).quantize(_D93("0.01"), rounding=_R93)
                        _total_promo93 = _D93(_v93.total_promo_usd or _D93("20.00"))
                        _prop_pos93 = (_usd_nom_pos93 / _total_reg93) if _total_reg93 > 0 else _D93("0.20")
                        _cubre_promo_pos93 = (_total_promo93 * _prop_pos93).quantize(_D93("0.01"), rounding=_R93)
                        _cubre_promo_cashea93 = (_total_promo93 - _cubre_promo_pos93).quantize(_D93("0.01"), rounding=_R93)
                        _usd_real_total93 = _D93(_pago_cashea93.usd_real or _D93("22.39"))
                        _usd_real_cashea93 = max(_D93("0.00"), (_usd_real_total93 - _usd_real_pos93).quantize(_D93("0.01"), rounding=_R93))

                        # 1. Rebajar pago Cashea financiado al saldo real ($20.80)
                        _pago_cashea93.monto_moneda_origen = _cashea_nuevo93
                        _pago_cashea93.usd_nominal = _cashea_nuevo93
                        _pago_cashea93.usd_real = _usd_real_cashea93
                        _pago_cashea93.cubre_promo_usd = _cubre_promo_cashea93

                        # 2. Insertar pago inicial Punto de Venta Bancamiga Bs 4.926,48 ($5.20 · Ref 147)
                        bd.add(
                            _Pago93(
                                venta_id=_v93.id,
                                instrumento_id=_inst_pos93.id,
                                fecha=_v93.fecha,
                                tipo_movimiento=_TipMov93.INGRESO.value,
                                tipo_documento=_TipDoc93.VENTA.value,
                                monto_moneda_origen=_monto_bs93,
                                moneda=_Mon93.BS.value,
                                tasa_bcv_dia=_tasa_bcv93,
                                tasa_usdt_dia=_tasa_usdt93,
                                usd_nominal=_usd_nom_pos93,
                                usd_real=_usd_real_pos93,
                                cubre_promo_usd=_cubre_promo_pos93,
                                referencia="147",
                                estado_verificacion=_EstVer93.CONFIRMADO.value,
                                nota="Punto de venta Bancamiga · Ref 147 · Bs 4.926,48 (Inicial Cashea N-0093)",
                            )
                        )

                        # 3. Recalcular cargos Cashea y actualizar Venta + VentaCasheaFinanzas
                        _com_venta93 = (_total_reg93 * _D93("0.04")).quantize(_D93("0.01"), rounding=_R93)
                        _com_fin93 = (_cashea_nuevo93 * _D93("0.04")).quantize(_D93("0.01"), rounding=_R93)
                        _iva_c93 = (_com_venta93 * _D93("0.16")).quantize(_D93("0.01"), rounding=_R93)
                        _islr_c93 = (_com_venta93 * _D93("0.02")).quantize(_D93("0.01"), rounding=_R93)
                        _tot_cargos93 = (_com_venta93 + _com_fin93 + _iva_c93 + _islr_c93).quantize(_D93("0.01"), rounding=_R93)
                        _neto_cashea93 = (_cashea_nuevo93 - _tot_cargos93).quantize(_D93("0.01"), rounding=_R93)
                        _pct_ini93 = ((_usd_nom_pos93 / _total_reg93) * _D93("100")).quantize(_D93("0.01"), rounding=_R93)

                        _v93.cashea_inicial_usd = _usd_nom_pos93
                        _v93.cashea_financiado_usd = _cashea_nuevo93
                        _v93.cashea_inicial_porcentaje = _pct_ini93
                        _v93.cashea_comision_venta_usd = _com_venta93
                        _v93.cashea_comision_financiado_usd = _com_fin93
                        _v93.cashea_iva_usd = _iva_c93
                        _v93.cashea_islr_usd = _islr_c93
                        _v93.cashea_total_cargos_usd = _tot_cargos93
                        _v93.cashea_neto_por_cobrar_usd = _neto_cashea93

                        _vcf93 = bd.query(_VCF93).filter(_VCF93.venta_id == _v93.id).first()
                        if _vcf93 is not None:
                            _vcf93.inicial_cobrada_usd = _usd_nom_pos93
                            _vcf93.monto_financiado_usd = _cashea_nuevo93
                            _vcf93.cashea_comision_venta_usd = _com_venta93
                            _vcf93.cashea_comision_financiado_usd = _com_fin93
                            _vcf93.cashea_iva_usd = _iva_c93
                            _vcf93.cashea_islr_usd = _islr_c93
                            _vcf93.cashea_total_cargos_usd = _tot_cargos93
                            _vcf93.cashea_neto_por_cobrar_usd = _neto_cashea93
                            _vcf93.cashea_neto_bs = (_neto_cashea93 * _tasa_bcv93).quantize(_D93("0.01"), rounding=_R93)
                            if _tasa_usdt93 > 0:
                                _vcf93.cashea_neto_usdt = (_vcf93.cashea_neto_bs / _tasa_usdt93).quantize(_D93("0.01"), rounding=_R93)

                        # 4. Actualizar CxC Cashea vinculada a N-0093
                        _cxc93 = bd.query(_CxC93).filter(_CxC93.venta_id == _v93.id).first()
                        if _cxc93 is not None:
                            _cxc93.monto_original_usd = _cashea_nuevo93
                            if _cxc93.estado != "PAGADA":
                                _cxc93.saldo_pendiente_usd = _cashea_nuevo93

                        # 5. Asiento de reclasificación cuadrado (Debe 1.1.01 / Haber 1.1.02.02)
                        if bd.query(_As93).filter(_As93.origen_id == "CORR-N-0093-POS").first() is None:
                            _reg_as93(
                                bd=bd,
                                usuario=None,
                                fecha_op=_v93.fecha,
                                descripcion="Corrección N-0093: Inicial Punto de Venta Bancamiga Bs 4.926,48 ($5.20 · Ref 147)",
                                origen_tipo="VENTA",
                                origen_id="CORR-N-0093-POS",
                                lineas=[
                                    {
                                        "cuenta_codigo": "1.1.01",
                                        "debe_usd": _usd_nom_pos93,
                                        "haber_usd": _D93("0"),
                                        "nota": "Ingreso Punto de Venta Bancamiga Bs 4.926,48 (Ref 147 · N-0093)",
                                    },
                                    {
                                        "cuenta_codigo": "1.1.02.02",
                                        "debe_usd": _D93("0"),
                                        "haber_usd": _usd_nom_pos93,
                                        "nota": "Rebaja CxC Cashea N-0093 por inicial cobrada en POS",
                                    },
                                ],
                            )
                        bd.commit()
                        print(
                            f"[SYNC-FIX-N0093] OK POS={_monto_bs93} Bs ({_usd_nom_pos93} USD) + Cashea={_cashea_nuevo93} USD",
                            flush=True,
                        )
        except Exception as _exc_93:
            print(f"[SYNC-FIX-N0093] ERROR {_exc_93}", flush=True)
            bd.rollback()

        # Corrección idempotente Nota N-0112 (Hildenny Cabello · 2026-12-23):
        # Pago Binance Ref 009792 registrado por $26.00 -> corregir a $20.00 (precio promo) + ajuste contable $6.00
        try:
            from decimal import Decimal as _D112
            from app.modelos_finanzas import Pago as _Pago112, Venta as _Venta112
            from app.modelos_contabilidad import (
                AsientoContable as _As112,
                AsientoDetalle as _AsDet112,
                PlanCuenta as _Plan112,
            )
            from app.servicios.contabilidad import crear_asiento_contable as _reg_as112

            _v112 = bd.query(_Venta112).filter(_Venta112.numero_venta == "N-0112").first()
            if _v112 is not None:
                _p112 = (
                    bd.query(_Pago112)
                    .filter(
                        _Pago112.venta_id == _v112.id,
                        _Pago112.anulado.is_(False),
                        _Pago112.referencia == "009792",
                    )
                    .first()
                )
                if _p112 is not None and _D112(_p112.monto_moneda_origen or 0) == _D112("26.00"):
                    _p112.monto_moneda_origen = _D112("20.00")
                    _p112.usd_nominal = _D112("20.00")
                    _p112.usd_real = _D112("20.00")
                    _p112.cubre_promo_usd = _D112("20.00")

                    # Verificar si el asiento original de N-0112 registró $26 en 1.1.01 y ajustar la diferencia ($6)
                    if bd.query(_As112).filter(_As112.origen_id == "CORR-N-0112-BINANCE").first() is None:
                        _as_orig = (
                            bd.query(_As112)
                            .filter(_As112.origen_tipo == "VENTA", _As112.origen_id == str(_v112.id))
                            .first()
                        )
                        _cta_caja = bd.query(_Plan112).filter(_Plan112.codigo == "1.1.01").first()
                        _debe_caja_orig = _D112("0.00")
                        if _as_orig is not None and _cta_caja is not None:
                            _det_caja = (
                                bd.query(_AsDet112)
                                .filter(
                                    _AsDet112.asiento_id == _as_orig.id,
                                    _AsDet112.cuenta_contable_id == _cta_caja.id,
                                )
                                .first()
                            )
                            if _det_caja is not None:
                                _debe_caja_orig = _D112(_det_caja.debe_usd or 0)
                        _dif_112 = _debe_caja_orig - _D112("20.00")
                        if _dif_112 > _D112("0.00"):
                            _reg_as112(
                                bd=bd,
                                usuario=None,
                                fecha_op=_v112.fecha,
                                descripcion="Corrección N-0112: Ajuste pago Binance Ref 009792 de $26.00 a $20.00 (Precio Promo)",
                                origen_tipo="VENTA",
                                origen_id="CORR-N-0112-BINANCE",
                                lineas=[
                                    {
                                        "cuenta_codigo": "4.1.01",
                                        "debe_usd": _dif_112,
                                        "haber_usd": _D112("0"),
                                        "nota": "Ajuste ingreso N-0112 a precio promo $20.00",
                                    },
                                    {
                                        "cuenta_codigo": "1.1.01",
                                        "debe_usd": _D112("0"),
                                        "haber_usd": _dif_112,
                                        "nota": "Ajuste Binance Ref 009792 N-0112 ($26 -> $20)",
                                    },
                                ],
                            )
                    bd.commit()
                    print("[SYNC-FIX-N0112] OK Binance Ref 009792 corregido $26 -> $20", flush=True)
        except Exception as _exc_112:
            print(f"[SYNC-FIX-N0112] ERROR {_exc_112}", flush=True)
            bd.rollback()

        # Corrección idempotente Nota N-0057 (Bancamiga Ref 533858): 1,221,120.00 BS -> 12,211.20 BS
        try:
            from decimal import Decimal as _D57
            from app.modelos_finanzas import Pago as _Pago57, Venta as _Venta57
            from app.modelos_contabilidad import (
                AsientoContable as _As57,
                AsientoDetalle as _AsDet57,
                PlanCuenta as _Plan57,
            )
            from app.servicios.contabilidad import crear_asiento_contable as _reg_as57

            _v57 = bd.query(_Venta57).filter(_Venta57.numero_venta == "N-0057").first()
            if _v57 is not None:
                _p57 = (
                    bd.query(_Pago57)
                    .filter(
                        _Pago57.venta_id == _v57.id,
                        _Pago57.anulado.is_(False),
                        _Pago57.referencia == "533858",
                    )
                    .first()
                )
                if _p57 is not None and _D57(_p57.monto_moneda_origen or 0) > _D57("100000.00"):
                    _p57.monto_moneda_origen = _D57("12211.20")
                    _p57.usd_nominal = _D57("13.00")
                    _p57.usd_real = _D57("11.18")
                    _p57.cubre_promo_usd = _D57("10.00")

                    if bd.query(_As57).filter(_As57.origen_id == "CORR-N-0057-BANCAMIGA").first() is None:
                        _as_orig57 = (
                            bd.query(_As57)
                            .filter(_As57.origen_tipo == "VENTA", _As57.origen_id == str(_v57.id))
                            .first()
                        )
                        _cta_caja57 = bd.query(_Plan57).filter(_Plan57.codigo == "1.1.01").first()
                        _debe_caja57 = _D57("0.00")
                        if _as_orig57 is not None and _cta_caja57 is not None:
                            _det_caja57 = (
                                bd.query(_AsDet57)
                                .filter(
                                    _AsDet57.asiento_id == _as_orig57.id,
                                    _AsDet57.cuenta_contable_id == _cta_caja57.id,
                                )
                                .first()
                            )
                            if _det_caja57 is not None:
                                _debe_caja57 = _D57(_det_caja57.debe_usd or 0)
                        _dif_57 = _debe_caja57 - _D57("11.18")
                        if _dif_57 > _D57("0.00"):
                            _reg_as57(
                                bd=bd,
                                usuario=None,
                                fecha_op=_v57.fecha,
                                descripcion="Corrección N-0057: Ajuste pago Bancamiga Ref 533858 de Bs 1.221.120,00 a Bs 12.211,20",
                                origen_tipo="VENTA",
                                origen_id="CORR-N-0057-BANCAMIGA",
                                lineas=[
                                    {
                                        "cuenta_codigo": "4.1.01",
                                        "debe_usd": _dif_57,
                                        "haber_usd": _D57("0"),
                                        "nota": "Ajuste ingreso N-0057 por error decimal en Bs",
                                    },
                                    {
                                        "cuenta_codigo": "1.1.01",
                                        "debe_usd": _D57("0"),
                                        "haber_usd": _dif_57,
                                        "nota": "Ajuste Bancamiga Ref 533858 N-0057 (Bs 1.221.120 -> Bs 12.211,20)",
                                    },
                                ],
                            )
                    bd.commit()
                    print("[SYNC-FIX-N0057] OK Bancamiga Ref 533858 corregido Bs 1,221,120.00 -> Bs 12,211.20", flush=True)
        except Exception as _exc_57:
            print(f"[SYNC-FIX-N0057] ERROR {_exc_57}", flush=True)
            bd.rollback()

        # Corrección idempotente Nota N-0069 (Bancamiga Ref 603974): Bs 610.713,00 -> Bs 6.107,13
        try:
            from decimal import Decimal as _D69
            from app.modelos_finanzas import Pago as _Pago69, Venta as _Venta69
            from app.modelos_contabilidad import (
                AsientoContable as _As69,
                AsientoDetalle as _AsDet69,
                PlanCuenta as _Plan69,
            )
            from app.servicios.contabilidad import crear_asiento_contable as _reg_as69

            _v69 = bd.query(_Venta69).filter(_Venta69.numero_venta == "N-0069").first()
            if _v69 is not None:
                _p69 = (
                    bd.query(_Pago69)
                    .filter(
                        _Pago69.venta_id == _v69.id,
                        _Pago69.anulado.is_(False),
                        _Pago69.referencia == "603974",
                    )
                    .first()
                )
                if _p69 is not None and _D69(_p69.monto_moneda_origen or 0) > _D69("100000.00"):
                    _p69.monto_moneda_origen = _D69("6107.13")
                    _p69.usd_nominal = _D69("6.50")
                    _p69.usd_real = _D69("5.62")
                    _p69.cubre_promo_usd = _D69("5.00")

                    if bd.query(_As69).filter(_As69.origen_id == "CORR-N-0069-BANCAMIGA").first() is None:
                        _as_orig69 = (
                            bd.query(_As69)
                            .filter(_As69.origen_tipo == "VENTA", _As69.origen_id == str(_v69.id))
                            .first()
                        )
                        _cta_caja69 = bd.query(_Plan69).filter(_Plan69.codigo == "1.1.01").first()
                        _debe_caja69 = _D69("0.00")
                        if _as_orig69 is not None and _cta_caja69 is not None:
                            _det_cajas69 = (
                                bd.query(_AsDet69)
                                .filter(
                                    _AsDet69.asiento_id == _as_orig69.id,
                                    _AsDet69.cuenta_contable_id == _cta_caja69.id,
                                )
                                .all()
                            )
                            _debe_caja69 = sum((_D69(d.debe_usd or 0) for d in _det_cajas69), _D69("0.00"))
                        _dif_69 = _debe_caja69 - _D69("345.62")
                        if _dif_69 > _D69("0.00"):
                            _reg_as69(
                                bd=bd,
                                usuario=None,
                                fecha_op=_v69.fecha,
                                descripcion="Corrección N-0069: Ajuste pago Bancamiga Ref 603974 de Bs 610.713,00 a Bs 6.107,13",
                                origen_tipo="VENTA",
                                origen_id="CORR-N-0069-BANCAMIGA",
                                lineas=[
                                    {
                                        "cuenta_codigo": "4.1.01",
                                        "debe_usd": _dif_69,
                                        "haber_usd": _D69("0"),
                                        "nota": "Ajuste ingreso N-0069 por error decimal en Bs",
                                    },
                                    {
                                        "cuenta_codigo": "1.1.01",
                                        "debe_usd": _D69("0"),
                                        "haber_usd": _dif_69,
                                        "nota": "Ajuste Bancamiga Ref 603974 N-0069 (Bs 610.713 -> Bs 6.107,13)",
                                    },
                                ],
                            )
                    bd.commit()
                    print("[SYNC-FIX-N0069] OK Bancamiga Ref 603974 corregido Bs 610,713.00 -> Bs 6,107.13", flush=True)
        except Exception as _exc_69:
            print(f"[SYNC-FIX-N0069] ERROR {_exc_69}", flush=True)
            bd.rollback()

        # Conciliación integral idempotente CxC / CxP con TEKIO ELECTRONICS 2024, C.A. (RIF J-506375184)
        # Espejo exacto: CxC Tekio -> $0.00 (PAGADA), CxP Tekio -> $50.00 (tras pago Binance Ref 348736 por $14.69)
        try:
            from datetime import date as _dt_tk
            from decimal import Decimal as _Dtk
            from app.modelos import Sucursal as _SucTk
            from app.modelos_contabilidad import AsientoContable as _Astk
            from app.modelos_finanzas import (
                CuentaPorCobrar as _CxCtk,
                CuentaPorPagar as _CxPtk,
                EstadoVerificacionPago as _EstVerTk,
                EstadoVenta as _EstVtk,
                InstrumentoFinanciero as _InstTk,
                Pago as _PagoTk,
                TipoDocumentoPago as _TipDocTk,
                TipoMovimientoPago as _TipMovTk,
                Venta as _VentaTk,
            )
            from app.modelos_logistica import (
                Equipo as _EqTk,
                EstadoEquipo as _EstEqTk,
                Tercero as _TerTk,
            )
            from app.servicios.contabilidad import crear_asiento_contable as _reg_astk

            if bd.query(_Astk).filter(_Astk.origen_id == "CONC-TEKIO-BINANCE-348736").first() is None:
                _ter_tekio = (
                    bd.query(_TerTk)
                    .filter(_TerTk.nombre.ilike("%TEKIO%"))
                    .order_by(_TerTk.id.asc())
                    .first()
                )
                _suc_cristal = (
                    bd.query(_SucTk).filter(_SucTk.nombre.ilike("%cristal%")).first()
                    or bd.query(_SucTk).order_by(_SucTk.id.asc()).first()
                )
                _suc_fm = (
                    bd.query(_SucTk).filter(_SucTk.nombre.ilike("%free%")).first()
                    or _suc_cristal
                )

                # 1. Compensación 1-a-1 aparte: Nota N-0081 ($175.00) vs Nota Tekio N-0029 ($175.00)
                _cxc_81 = bd.query(_CxCtk).filter(_CxCtk.id == 40).first()
                if _cxc_81 is not None and _Dtk(_cxc_81.saldo_pendiente_usd or 0) > _Dtk("0"):
                    _cxc_81.saldo_pendiente_usd = _Dtk("0.00")
                    _cxc_81.estado = "PAGADA"
                    _cxc_81.observaciones = "Compensada 1-a-1 con Nota Tekio N-0029 ($175.00 · 7 baterías)"
                _v_81 = bd.query(_VentaTk).filter(_VentaTk.numero_venta == "N-0081").first()
                if _v_81 is not None:
                    _v_81.estado = _EstVtk.CUADRADA.value
                if bd.query(_Astk).filter(_Astk.origen_id == "CONC-TEKIO-N0081-N0029").first() is None:
                    _reg_astk(
                        bd=bd,
                        usuario=None,
                        fecha_op=_dt_tk(2026, 12, 18),
                        descripcion="Compensación 1-a-1 Tekio: Nota N-0081 ($175.00) vs Compra N-0029 ($175.00)",
                        origen_tipo="COMPENSACION_CXC_CXP",
                        origen_id="CONC-TEKIO-N0081-N0029",
                        lineas=[
                            {"cuenta_codigo": "2.1.01", "debe_usd": _Dtk("175.00"), "haber_usd": _Dtk("0"), "nota": "Cruce Compra Tekio N-0029"},
                            {"cuenta_codigo": "1.1.02", "debe_usd": _Dtk("0"), "haber_usd": _Dtk("175.00"), "nota": "Cruce Venta N-0081 a Tekio"},
                        ],
                    )

                # 2. Cargo adicional 18/12/2026: Zelle Iader asumido por Tekio (+$1,876.70)
                if bd.query(_Astk).filter(_Astk.origen_id == "CONC-TEKIO-ZELLE-IADER").first() is None:
                    _reg_astk(
                        bd=bd,
                        usuario=None,
                        fecha_op=_dt_tk(2026, 12, 18),
                        descripcion="Cargo CxC Tekio: Zelle recibido por Iader asumido por Tekio ($1,876.70)",
                        origen_tipo="COMPENSACION_CXC_CXP",
                        origen_id="CONC-TEKIO-ZELLE-IADER",
                        lineas=[
                            {"cuenta_codigo": "1.1.02", "debe_usd": _Dtk("1876.70"), "haber_usd": _Dtk("0"), "nota": "Cargo CxC Tekio Zelle Iader 18/12"},
                            {"cuenta_codigo": "3.1.01", "debe_usd": _Dtk("0"), "haber_usd": _Dtk("1876.70"), "nota": "Contrapartida patrimonial Zelle Iader"},
                        ],
                    )

                # 3. Saldar CxC histórica Tekio (#26: $10,978.34 + $1,876.70 Zelle Iader = $12,855.04) y las 3 CxP Tekio (#3, #4, #6)
                _cxc_26 = bd.query(_CxCtk).filter(_CxCtk.id == 26).first()
                if _cxc_26 is not None:
                    _cxc_26.monto_original_usd = _Dtk("12855.04")
                    _cxc_26.saldo_pendiente_usd = _Dtk("0.00")
                    _cxc_26.estado = "PAGADA"
                    _cxc_26.observaciones = (
                        "Saldo inicial Apertura 01/12/2026 ($10,978.34) + Zelle Iader 18/12 ($1,876.70) = $12,855.04 · "
                        "Saldada con 11 notas mercancía ($7,094.00) + Cashea 07/12 ($5,545.73) + iPhone 13 ($280.00)"
                    )

                for _cxp_id in (3, 4, 6):
                    _cxp_tk = bd.query(_CxPtk).filter(_CxPtk.id == _cxp_id).first()
                    if _cxp_tk is not None:
                        _cxp_tk.monto_pendiente_usd = _Dtk("0.00")
                        _cxp_tk.estado = "PAGADA"

                # Separar CxP#5 ($70.00 · 20x Cargadores iPad) de Tekio para no contaminar el saldo espejo de $50.00
                _cxp_5 = bd.query(_CxPtk).filter(_CxPtk.id == 5).first()
                if _cxp_5 is not None and "TEKIO" in (_cxp_5.proveedor_nombre or "").upper():
                    _cxp_5.proveedor_nombre = "PROVEEDOR CARGADORES IPAD (POR CONFIRMAR)"

                # Asiento cruce 11 notas de mercancía Tekio ($7,094.00 = $3,524.00 con 2.1.01 + $3,570.00 sin 2.1.01)
                if bd.query(_Astk).filter(_Astk.origen_id == "CONC-TEKIO-MERCANCIA-DIC").first() is None:
                    _reg_astk(
                        bd=bd,
                        usuario=None,
                        fecha_op=_dt_tk(2026, 12, 22),
                        descripcion="Cruce CxC Tekio contra 11 Notas de Mercancía Dic-2026 ($7,094.00)",
                        origen_tipo="COMPENSACION_CXC_CXP",
                        origen_id="CONC-TEKIO-MERCANCIA-DIC",
                        lineas=[
                            {"cuenta_codigo": "2.1.01", "debe_usd": _Dtk("3524.00"), "haber_usd": _Dtk("0"), "nota": "Cruce 7 notas Tekio con CxP/2.1.01 (N-0030/34/35/41/47/52/55)"},
                            {"cuenta_codigo": "3.1.01", "debe_usd": _Dtk("3570.00"), "haber_usd": _Dtk("0"), "nota": "Cruce 4 notas Tekio sin 2.1.01 (N-0009/10/15/28)"},
                            {"cuenta_codigo": "1.1.02", "debe_usd": _Dtk("0"), "haber_usd": _Dtk("7094.00"), "nota": "Rebaja CxC Tekio por 11 notas de mercancía"},
                        ],
                    )

                # 4. Cruce Cashea 07/12/2026 ($5,545.73 neto, no líquido)
                if bd.query(_Astk).filter(_Astk.origen_id == "CONC-TEKIO-CASHEA-0712").first() is None:
                    _reg_astk(
                        bd=bd,
                        usuario=None,
                        fecha_op=_dt_tk(2026, 12, 7),
                        descripcion="Cruce CxC Tekio: Pagos Cashea recibidos en MegaLaptop hasta 05/12/2026 ($5,545.73 neto)",
                        origen_tipo="COMPENSACION_CXC_CXP",
                        origen_id="CONC-TEKIO-CASHEA-0712",
                        lineas=[
                            {"cuenta_codigo": "3.1.01", "debe_usd": _Dtk("5545.73"), "haber_usd": _Dtk("0"), "nota": "Compensación Cashea Tekio hasta 05/12/2026"},
                            {"cuenta_codigo": "1.1.02", "debe_usd": _Dtk("0"), "haber_usd": _Dtk("5545.73"), "nota": "Rebaja CxC Tekio por Cashea neto"},
                        ],
                    )

                # 5. 23/12/2026: iPhone 13 128GB recibido de Tekio ($280.00) -> salda $215.31 CxC y crea CxP $64.69
                if bd.query(_EqTk).filter(_EqTk.serial == "SIN-SERIAL-IPHONE13-TEKIO").first() is None:
                    bd.add(
                        _EqTk(
                            serial="SIN-SERIAL-IPHONE13-TEKIO",
                            modelo="Apple iPhone 13 128GB",
                            configuracion="128GB",
                            categoria="Celular / Smartphone",
                            ubicacion_id=_suc_cristal.id if _suc_cristal else 3,
                            estado=_EstEqTk.POR_PREPARAR.value,
                            costo_compra_usd=_Dtk("280.00"),
                            primer_costo_usd=_Dtk("280.00"),
                            costo_final_usd=_Dtk("280.00"),
                            precio_promo_usd=_Dtk("0.00"),
                            fecha_recepcion=_dt_tk(2026, 12, 23),
                            nota="Recibido de Tekio Electronics 23/12/2026 por compensación CxC/CxP ($280.00)",
                        )
                    )
                if bd.query(_Astk).filter(_Astk.origen_id == "CONC-TEKIO-IPHONE13-2312").first() is None:
                    _reg_astk(
                        bd=bd,
                        usuario=None,
                        fecha_op=_dt_tk(2026, 12, 23),
                        descripcion="Compensación Tekio: iPhone 13 128GB ($280.00) salda CxC ($215.31) y genera CxP ($64.69)",
                        origen_tipo="COMPENSACION_CXC_CXP",
                        origen_id="CONC-TEKIO-IPHONE13-2312",
                        lineas=[
                            {"cuenta_codigo": "1.1.04", "debe_usd": _Dtk("280.00"), "haber_usd": _Dtk("0"), "nota": "Ingreso iPhone 13 128GB recibido de Tekio"},
                            {"cuenta_codigo": "1.1.02", "debe_usd": _Dtk("0"), "haber_usd": _Dtk("215.31"), "nota": "Cancelación saldo final CxC Tekio"},
                            {"cuenta_codigo": "2.1.01", "debe_usd": _Dtk("0"), "haber_usd": _Dtk("64.69"), "nota": "Saldo a favor / CxP Tekio Electronics"},
                        ],
                    )

                _cxp_saldo = (
                    bd.query(_CxPtk)
                    .filter(_CxPtk.referencia == "CONC-TEKIO-SALDO-20261223")
                    .first()
                )
                if _cxp_saldo is None:
                    _cxp_saldo = _CxPtk(
                        proveedor_nombre="TEKIO ELECTRONICS 2024, C.A.",
                        concepto="Saldo conciliado a favor de Tekio tras cruce iPhone 13 ($280.00) — Abonado $14.69 Binance Ref 348736",
                        referencia="CONC-TEKIO-SALDO-20261223",
                        monto_original_usd=_Dtk("64.69"),
                        monto_pendiente_usd=_Dtk("50.00"),
                        estado="PARCIAL",
                        fecha_vencimiento=_dt_tk(2026, 12, 31),
                        origen_tipo="COMPENSACION_CXC_CXP",
                        origen_id=None,
                    )
                    bd.add(_cxp_saldo)

                # 6. 23/12/2026: Pago real Binance (USDT) Ref 348736 por $14.69 (rebaja CxP $64.69 -> $50.00)
                _inst_bin = bd.query(_InstTk).filter(_InstTk.id == 7).first()
                if (
                    _inst_bin is not None
                    and bd.query(_PagoTk)
                    .filter(_PagoTk.referencia == "348736", _PagoTk.anulado.is_(False))
                    .first()
                    is None
                ):
                    bd.add(
                        _PagoTk(
                            venta_id=None,
                            instrumento_id=_inst_bin.id,
                            fecha=_dt_tk(2026, 12, 23),
                            tipo_movimiento=_TipMovTk.EGRESO.value,
                            tipo_documento=_TipDocTk.GASTO.value,
                            monto_moneda_origen=_Dtk("14.69"),
                            moneda="USDT",
                            tasa_bcv_dia=_Dtk("948.97"),
                            tasa_usdt_dia=_Dtk("1098.22"),
                            usd_nominal=_Dtk("14.69"),
                            usd_real=_Dtk("14.69"),
                            cubre_promo_usd=_Dtk("0.00"),
                            referencia="348736",
                            estado_verificacion=_EstVerTk.CONFIRMADO.value,
                            origen_tipo="PAGO_CXP",
                            origen_id=None,
                            nota="Abono CxP Tekio Electronics (Conciliación 23/12/2026 · $64.69 -> $50.00)",
                        )
                    )
                _reg_astk(
                    bd=bd,
                    usuario=None,
                    fecha_op=_dt_tk(2026, 12, 23),
                    descripcion="Pago parcial CxP Tekio Electronics por Binance USDT Ref 348736 ($14.69)",
                    origen_tipo="PAGO_CXP",
                    origen_id="CONC-TEKIO-BINANCE-348736",
                    lineas=[
                        {"cuenta_codigo": "2.1.01", "debe_usd": _Dtk("14.69"), "haber_usd": _Dtk("0"), "nota": "Abono CxP Tekio ($64.69 -> $50.00)"},
                        {"cuenta_codigo": "1.1.01", "debe_usd": _Dtk("0"), "haber_usd": _Dtk("14.69"), "nota": "Egreso Binance USDT Ref 348736"},
                    ],
                )
                bd.commit()
                print("[SYNC-CONC-TEKIO] OK Conciliacion espejo completada (CxC $0.00 / CxP $50.00)", flush=True)
        except Exception as _exc_tk:
            print(f"[SYNC-CONC-TEKIO] ERROR {_exc_tk}", flush=True)
            bd.rollback()
    finally:
        bd.close()
    yield


app = FastAPI(
    title=configuracion.NOMBRE_APP,
    version="1.0.0",
    lifespan=ciclo_vida,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=configuracion.lista_origenes_cors,
    allow_origin_regex=r"^https://megalaptop[a-z0-9-]*\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "X-Backup-Filename"],
)


@app.get("/api/salud", tags=["Sistema"])
@app.get("/api/health", tags=["Sistema"])
def verificar_salud() -> dict[str, str]:
    entorno = (os.getenv("APP_ENV", "production") or "production").strip().lower()
    return {
        "estado": "activo",
        "servicio": "MegaLaptop C.A. API",
        "entorno": entorno,
    }


def _extraer_modulo_sync(path: str) -> str:
    partes = [p for p in path.strip("/").split("/") if p and p != "api"]
    if not partes:
        return "sistema"
    if len(partes) >= 2 and not partes[1].isdigit():
        return f"{partes[0]}/{partes[1]}"[:100]
    return partes[0][:100]


def _bump_version_sync(modulo: str) -> None:
    try:
        with motor.begin() as conexion:
            res = conexion.execute(
                text(
                    """
                    UPDATE sistema_sync_estado
                    SET version = version + 1,
                        ultimo_modulo = :mod,
                        actualizado_en = CURRENT_TIMESTAMP
                    WHERE id = 1
                    """
                ),
                {"mod": modulo[:100]},
            )
            if (res.rowcount or 0) == 0:
                if motor.dialect.name == "postgresql":
                    conexion.execute(
                        text(
                            "INSERT INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 2, :mod) ON CONFLICT (id) DO UPDATE SET version = sistema_sync_estado.version + 1, ultimo_modulo = EXCLUDED.ultimo_modulo, actualizado_en = CURRENT_TIMESTAMP"
                        ),
                        {"mod": modulo[:100]},
                    )
                else:
                    conexion.execute(
                        text(
                            "INSERT OR IGNORE INTO sistema_sync_estado (id, version, ultimo_modulo) VALUES (1, 2, :mod)"
                        ),
                        {"mod": modulo[:100]},
                    )
    except Exception:
        # Nunca interrumpir una operación de negocio por el marcador de sincronización
        pass


@app.middleware("http")
async def middleware_sync_cambios(request: Request, call_next):
    respuesta = await call_next(request)
    if (
        request.method in ("POST", "PUT", "PATCH", "DELETE")
        and 200 <= respuesta.status_code < 300
        and request.url.path.startswith("/api/")
        and not request.url.path.startswith("/api/auth")
        and not request.url.path.startswith("/api/sistema/sync-version")
    ):
        _bump_version_sync(_extraer_modulo_sync(request.url.path))
    return respuesta


@app.get("/api/sistema/sync-version", tags=["Sistema"])
def obtener_version_sync() -> JSONResponse:
    try:
        with motor.connect() as conexion:
            fila = conexion.execute(
                text(
                    "SELECT version, ultimo_modulo, actualizado_en FROM sistema_sync_estado WHERE id = 1"
                )
            ).first()
    except Exception:
        fila = None

    if not fila:
        datos = {"version": 1, "ultimo_modulo": "", "actualizado_en": None}
    else:
        ts = fila[2]
        datos = {
            "version": int(fila[0] or 1),
            "ultimo_modulo": str(fila[1] or ""),
            "actualizado_en": ts.isoformat() if hasattr(ts, "isoformat") else (str(ts) if ts else None),
        }
    return JSONResponse(
        content=datos,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


app.include_router(autenticacion.enrutador)
app.include_router(auth_creator.enrutador)
app.include_router(recuperacion_clave.enrutador)
app.include_router(usuarios.enrutador)
app.include_router(tasas.enrutador)
app.include_router(catalogo.enrutador)
app.include_router(logistica.enrutador)
app.include_router(logistica_avanzada.enrutador)
app.include_router(transito.enrutador)
app.include_router(taller.enrutador)
app.include_router(recepcion_tecnica.enrutador)
app.include_router(lider_comercial.enrutador)
app.include_router(ventas.enrutador)
app.include_router(finanzas.enrutador)
app.include_router(cashea_finanzas.enrutador)
app.include_router(finanzas.enrutador_comisiones)
app.include_router(tesoreria.enrutador)
app.include_router(direccion.enrutador)
app.include_router(alertas.enrutador)
app.include_router(alertas_operativas.enrutador)
app.include_router(qr_etiquetas.enrutador)
app.include_router(administracion.enrutador)
app.include_router(administracion.enrutador_nomina_alias)
app.include_router(admin_importacion.enrutador)
app.include_router(respaldo.enrutador)
app.include_router(contabilidad.enrutador)
app.include_router(cierre_diario.enrutador)
app.include_router(operaciones.enrutador)
app.include_router(apertura.enrutador)
app.include_router(flujo_importacion.enrutador)
app.include_router(vueltos_y_metas.enrutador)
app.include_router(preparacion_masiva.enrutador)
app.include_router(recepcion_compras.enrutador)
app.include_router(activos_fijos.enrutador)
app.include_router(auditoria_inventario.enrutador)
app.include_router(operaciones_rapidas.enrutador)
app.include_router(escaner_etiquetas.enrutador)
app.include_router(componentes_danados.enrutador)
app.include_router(estantes_cristal.enrutador)
app.include_router(inventario_exportar.enrutador)
app.include_router(inventario_matriz.enrutador)
app.include_router(tabulador_precios.enrutador)
app.include_router(garantias_historicas.enrutador)
app.include_router(compensaciones_finanzas.enrutador)
app.include_router(prestamos_inventario.enrutador)
