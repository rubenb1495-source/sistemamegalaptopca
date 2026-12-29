from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas_logistica import normalizar_serial
from app.modelos import CatalogoArticulo, EstadoSucursal, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_contabilidad import EquipoComponenteInstalado
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    HistorialEstadoEquipo,
    HistorialProcesoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.modelos_taller import RequisicionRepuesto
from app.rutas.logistica import calcular_stock_componente, generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import puede_ver_costos, requerir_roles
from app.servicios.contabilidad import crear_asiento_contable

enrutador = APIRouter(tags=["Carga Masiva Preparación y Requisiciones de Repuestos"])

ROLES_PREPARACION_MASIVA = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
    RolUsuario.ENCARGADO_TIENDA,
    RolUsuario.LIDER,
)

ROLES_LECTURA_REQUISICIONES = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.DIRECTOR,
    RolUsuario.LOGISTICA,
    RolUsuario.TECNICO,
    RolUsuario.ENCARGADO_TIENDA,
    RolUsuario.LIDER,
)

ROLES_GESTION_REQUISICIONES = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.LOGISTICA,
)

COLUMNAS_OFICIALES_28: list[str] = [
    # 1. Diagnóstico Hardware (13)
    "Fecha",
    "Tecnico",
    "Marca",
    "Modelo",
    "Serial",
    "Windows",
    "Licencia_BIOS",
    "Procesador",
    "GPU_Video",
    "RAM_Detectada_Placa",
    "Disco_Detectado_Placa",
    "Bateria_Salud_Real",
    "MAC_Address",
    # 2. Componentes / Repuestos Instalados (12 en pares)
    "RAM_Agregada",
    "RAM_Almacen",
    "Disco_Agregado",
    "Disco_Almacen",
    "Bateria_Agregada",
    "Bateria_Almacen",
    "Pantalla_Agregada",
    "Pantalla_Almacen",
    "Teclado_Agregado",
    "Teclado_Almacen",
    "Otros_Agregado",
    "Otros_Almacen",
    # 3. Incidencia y Requisición de Compras (3)
    "Repuesto_Faltante",
    "Prioridad",
    "Observaciones_Tecnico",
    # 4. Homologación Serial + Precio Especial de Preparación / Reparaciones Adicionales (3 opcionales — MESH MegaLaptop)
    "Serial_Sistema",
    "Precio_Especial_Preparacion_USD",
    "Detalle_Reparacion_Adicional",
]

PARES_COMPONENTES: list[tuple[str, str, str]] = [
    ("ram_agregada", "ram_almacen", "RAM"),
    ("disco_agregado", "disco_almacen", "Disco"),
    ("bateria_agregada", "bateria_almacen", "Batería"),
    ("pantalla_agregada", "pantalla_almacen", "Pantalla"),
    ("teclado_agregado", "teclado_almacen", "Teclado"),
    ("otros_agregado", "otros_almacen", "Otros"),
]

VALORES_VACIOS_COMPONENTE: frozenset[str] = frozenset(
    {"", "NO", "NINGUNO", "NINGUNA", "N/A", "NA", "-", "--", "0", "NONE", "NULL"}
)

PRIORIDADES_VALIDAS: frozenset[str] = frozenset({"ALTA", "MEDIA", "BAJA"})
ESTADOS_REQUISICION_VALIDOS: frozenset[str] = frozenset(
    {"PENDIENTE", "EN_COMPRA", "RECIBIDO", "INSTALADO", "CANCELADO"}
)

_PATRON_USB_DISCO = re.compile(
    r"(generic\s+flash|flash\s+disk|usb\s+device|usb\s+flash|removable|datatraveler|sandisk\s+cruzer)",
    flags=re.IGNORECASE,
)


def _q2(val: Decimal | float | int | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(val: Decimal | float | int | None) -> float:
    return float(_q2(val))


def limpiar_mojibake(texto: Any) -> str:
    """Corrige secuencias UTF-8 mal decodificadas como Latin-1/Windows-1252 (ej. MÃ³dulo(s) -> Módulo(s))."""
    if texto is None:
        return ""
    s = str(texto).strip()
    if not s:
        return ""
    if "Ã" in s or "Â" in s:
        try:
            reparado = s.encode("latin-1").decode("utf-8")
            if reparado:
                s = reparado
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return re.sub(r"\s+", " ", s).strip()


def filtrar_discos_usb(disco_detectado: str) -> str:
    """Filtra memorias USB de diagnóstico (ej. Generic Flash Disk USB Device) de Disco_Detectado_Placa."""
    limpio = limpiar_mojibake(disco_detectado)
    if not limpio:
        return ""
    segmentos = [seg.strip() for seg in limpio.split("|") if seg.strip()]
    reales = [seg for seg in segmentos if not _PATRON_USB_DISCO.search(seg)]
    return " | ".join(reales)


def _normalizar_clave_col(col: Any) -> str:
    txt = limpiar_mojibake(col).lower()
    reemplazos = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n", " ": "_", "-": "_"}
    for orig, dest in reemplazos.items():
        txt = txt.replace(orig, dest)
    return re.sub(r"_+", "_", txt).strip("_")


def _leer_archivo_preparacion(contenido: bytes, nombre_archivo: str) -> list[tuple[int, dict[str, str]]]:
    nombre = (nombre_archivo or "").lower()
    if nombre.endswith(".xlsx") or nombre.endswith(".xlsm"):
        wb = load_workbook(io.BytesIO(contenido), data_only=True)
        ws = wb["Datos"] if "Datos" in wb.sheetnames else wb.active
        filas = list(ws.iter_rows(values_only=True))
        if not filas:
            return []
        headers = [_normalizar_clave_col(c) for c in filas[0]]
        salida: list[tuple[int, dict[str, str]]] = []
        for idx, row in enumerate(filas[1:], start=2):
            if all(v is None or str(v).strip() == "" for v in row):
                continue
            dic = {
                headers[i]: limpiar_mojibake(row[i])
                for i in range(min(len(headers), len(row)))
                if headers[i]
            }
            salida.append((idx, dic))
        return salida

    if nombre.endswith(".csv") or nombre.endswith(".txt"):
        texto: str | None = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                texto = contenido.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if texto is None:
            raise HTTPException(status_code=400, detail="No se pudo decodificar el archivo CSV.")
        primera_linea = next((ln for ln in texto.splitlines() if ln.strip()), "")
        delimitador = ";" if primera_linea.count(";") >= primera_linea.count(",") and ";" in primera_linea else ","
        lector = csv.reader(io.StringIO(texto), delimiter=delimitador)
        filas_csv = list(lector)
        if not filas_csv:
            return []
        headers = [_normalizar_clave_col(c) for c in filas_csv[0]]
        salida_csv: list[tuple[int, dict[str, str]]] = []
        for idx, row in enumerate(filas_csv[1:], start=2):
            if all(not (c or "").strip() for c in row):
                continue
            dic = {
                headers[i]: limpiar_mojibake(row[i])
                for i in range(min(len(headers), len(row)))
                if headers[i]
            }
            salida_csv.append((idx, dic))
        return salida_csv

    raise HTTPException(status_code=400, detail="Formato no soportado. Sube un archivo .csv o .xlsx.")


def _quitar_tildes(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", limpiar_mojibake(texto))
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()


def _normalizar_texto_componente(texto: str) -> str:
    s = _quitar_tildes(texto)
    # Normalizar "30 pines" -> "30pines", "40 pines" -> "40pines", "14 pulgadas" -> "14"
    s = re.sub(r"(\d+)\s+pines\b", r"\1pines", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:pulgadas|pulg|in)\b", r"\1", s)
    s = s.replace('"', " ").replace("''", " ").replace("'", " ")
    s = re.sub(r"[/\-_,()]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _tokens_componente(texto: str) -> list[str]:
    norm = _normalizar_texto_componente(texto)
    # Ignorar conectores cortos irrelevantes
    stop = {"p", "para", "de", "la", "el", "en", "y", "laptop"}
    return [t for t in norm.split(" ") if t and t not in stop]


def _buscar_articulo_componente(
    texto: str,
    articulos: list[CatalogoArticulo],
    etiqueta: str = "",
) -> CatalogoArticulo | None:
    clave_raw = _quitar_tildes(texto)
    if not clave_raw:
        return None
    clave_norm = _normalizar_texto_componente(texto)

    # 1. Coincidencia exacta por SKU
    for a in articulos:
        if _quitar_tildes(a.sku or "") == clave_raw:
            return a
    # 2. Coincidencia exacta por descripción (normalizada)
    for a in articulos:
        if _normalizar_texto_componente(a.descripcion or "") == clave_norm:
            return a
    # 3. Subcadena directa en SKU o descripción normalizada
    for a in articulos:
        sku_n = _quitar_tildes(a.sku or "")
        desc_n = _normalizar_texto_componente(a.descripcion or "")
        if clave_raw in sku_n or (clave_norm and clave_norm in desc_n):
            return a

    # 4. Búsqueda inteligente por tokens (ej. "Pantalla 14 30 pines sin borde" -> 'Pantalla p/laptop 14" 30pines sin borde')
    tokens = _tokens_componente(texto)
    if not tokens:
        return None

    etiqueta_norm = _quitar_tildes(etiqueta)
    candidatos: list[tuple[int, int, CatalogoArticulo]] = []
    for a in articulos:
        sku_n = _normalizar_texto_componente(a.sku or "")
        desc_n = _normalizar_texto_componente(a.descripcion or "")
        combinado = f"{sku_n} {desc_n}"
        palabras_art = set(combinado.split(" "))

        ok = True
        for tok in tokens:
            # Para tokens numéricos (ej. "14" vs "14.1" o "15.6"), exigir coincidencia exacta de palabra
            if re.fullmatch(r"\d+(?:\.\d+)?", tok):
                if tok not in palabras_art:
                    ok = False
                    break
            else:
                if tok not in palabras_art and tok not in combinado:
                    ok = False
                    break
        if ok:
            # Preferir artículos que coincidan con el tipo de slot (ej. Pantalla / Batería / Teclado)
            bonus_slot = 0
            if etiqueta_norm and etiqueta_norm not in ("otros", ""):
                if etiqueta_norm in combinado or (etiqueta_norm == "pantalla" and "pant" in sku_n):
                    bonus_slot = 1
            candidatos.append((bonus_slot, -len(desc_n), a))

    if candidatos:
        candidatos.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return candidatos[0][2]
    return None


def _buscar_sucursal(nombre: str, sucursales: list[Sucursal], fallback_id: int | None) -> Sucursal | None:
    limpio = _quitar_tildes(nombre)
    if limpio:
        # 1. Exacta sin tildes
        for s in sucursales:
            if _quitar_tildes(s.nombre) == limpio:
                return s
        # 2. Subcadena sin tildes
        for s in sucursales:
            sn = _quitar_tildes(s.nombre)
            if limpio in sn or sn in limpio:
                return s
        # 3. Sinónimos habituales (DEPOSITO / BODEGA / CRISTAL -> Almacén Cristal; FREE -> Free Market; GRAN -> Gran Bazar)
        if any(k in limpio for k in ("cristal", "deposito", "bodega", "taller", "central")):
            for s in sucursales:
                sn = _quitar_tildes(s.nombre)
                if any(k in sn for k in ("cristal", "deposito", "bodega")):
                    return s
        if "free" in limpio or "market" in limpio:
            for s in sucursales:
                if "free" in _quitar_tildes(s.nombre):
                    return s
        if "gran" in limpio or "bazar" in limpio:
            for s in sucursales:
                if "gran" in _quitar_tildes(s.nombre) or "bazar" in _quitar_tildes(s.nombre):
                    return s
    if fallback_id is not None:
        for s in sucursales:
            if s.id == fallback_id:
                return s
    return sucursales[0] if sucursales else None


def _costo_unitario_articulo(bd: Session, articulo: CatalogoArticulo) -> Decimal:
    if getattr(articulo, "precios", None):
        for p in articulo.precios:
            if p.costo_referencia_usd is not None and Decimal(p.costo_referencia_usd) > 0:
                return _q2(p.costo_referencia_usd)
    ult_mov = (
        bd.query(MovimientoInventario)
        .filter(
            MovimientoInventario.articulo_id == articulo.id,
            MovimientoInventario.costo_unitario_usd > 0,
        )
        .order_by(MovimientoInventario.id.desc())
        .first()
    )
    if ult_mov is not None:
        return _q2(ult_mov.costo_unitario_usd)
    return Decimal("0.00")


def _parsear_correcciones_json(raw_json: str) -> dict[str, str]:
    if not raw_json or not raw_json.strip():
        return {}
    try:
        data = json.loads(raw_json)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    salida: dict[str, str] = {}
    for k, v in data.items():
        sn = normalizar_serial(str(k or ""))
        if sn:
            salida[sn] = str(v or "").strip()
    return salida


def evaluar_estado_preparacion_previa(bd: Session, equipo: Equipo) -> dict[str, Any]:
    """
    Evalúa si el equipo ya tiene una preparación previa y si está habilitado
    automáticamente para re-preparación (por devolución de cliente, desglose / retiro
    de componentes o incidencia/hospital) o si debe bloquearse salvo Corrección explícita.
    """
    from app.modelos_taller import Preparacion
    from app.modelos_operaciones import DevolucionGarantia
    from app.modelos_logistica import ComponenteDanado

    ult_prep = (
        bd.query(Preparacion)
        .options(joinedload(Preparacion.tecnico))
        .filter(
            Preparacion.equipo_id == equipo.id,
            Preparacion.anulada.is_(False),
        )
        .order_by(Preparacion.id.desc())
        .first()
    )
    if ult_prep is None:
        return {
            "tiene_previa": False,
            "tipo_carga": "NUEVA",
            "bloqueado": False,
            "motivo_habilitacion": "",
            "ultima_preparacion": None,
        }

    ref_ts = ult_prep.creado_en
    tec_prev = ult_prep.tecnico.nombre if ult_prep.tecnico else "Técnico"
    fecha_prev = ult_prep.fecha.isoformat() if ult_prep.fecha else ""
    info_prev = {
        "id": ult_prep.id,
        "fecha": fecha_prev,
        "tecnico": tec_prev,
        "resultado": ult_prep.resultado,
        "tipo": ult_prep.tipo,
    }

    # 1. Devolución / cambio de cliente posterior a la última preparación
    q_dev = bd.query(DevolucionGarantia).filter(DevolucionGarantia.equipo_origen_id == equipo.id)
    if ref_ts is not None:
        q_dev = q_dev.filter(DevolucionGarantia.creado_en >= ref_ts)
    dev_post = q_dev.order_by(DevolucionGarantia.id.desc()).first()
    if dev_post is not None and equipo.estado != EstadoEquipo.LISTO.value:
        return {
            "tiene_previa": True,
            "tipo_carga": "REPREP_DEVOLUCION",
            "bloqueado": False,
            "motivo_habilitacion": f"Devolución {dev_post.numero_operacion} posterior a la preparación del {fecha_prev}",
            "ultima_preparacion": info_prev,
        }

    ult_hist = (
        bd.query(HistorialEstadoEquipo)
        .filter(HistorialEstadoEquipo.equipo_id == equipo.id)
        .order_by(HistorialEstadoEquipo.id.desc())
        .first()
    )
    if (
        ult_hist is not None
        and ult_hist.estado_anterior == EstadoEquipo.VENDIDO.value
        and equipo.estado != EstadoEquipo.LISTO.value
    ):
        return {
            "tiene_previa": True,
            "tipo_carga": "REPREP_DEVOLUCION",
            "bloqueado": False,
            "motivo_habilitacion": f"Equipo reingresado desde VENDIDO tras preparación del {fecha_prev}",
            "ultima_preparacion": info_prev,
        }

    # 2. Desglose (retiro de componentes) o estado HOSPITAL / POR_INCIDENCIA posterior a la última preparación
    if (
        ult_hist is not None
        and "DESGLOSE" in (ult_hist.nota_tecnica or "").upper()
        and equipo.estado == EstadoEquipo.POR_PREPARAR.value
    ):
        return {
            "tiene_previa": True,
            "tipo_carga": "REPREP_DESGLOSE",
            "bloqueado": False,
            "motivo_habilitacion": f"Equipo desglosado tras preparación del {fecha_prev}",
            "ultima_preparacion": info_prev,
        }

    q_dan = bd.query(ComponenteDanado).filter(ComponenteDanado.equipo_id == equipo.id)
    if ref_ts is not None:
        q_dan = q_dan.filter(ComponenteDanado.creado_en > ref_ts)
    if q_dan.first() is not None and equipo.estado != EstadoEquipo.LISTO.value:
        return {
            "tiene_previa": True,
            "tipo_carga": "REPREP_DESGLOSE",
            "bloqueado": False,
            "motivo_habilitacion": f"Retiro/daño de componente registrado tras preparación del {fecha_prev}",
            "ultima_preparacion": info_prev,
        }

    if equipo.estado in (EstadoEquipo.HOSPITAL.value, EstadoEquipo.POR_INCIDENCIA.value):
        return {
            "tiene_previa": True,
            "tipo_carga": "REPREP_DESGLOSE",
            "bloqueado": False,
            "motivo_habilitacion": f"Equipo en estado {equipo.estado} pendiente de completar reparación",
            "ultima_preparacion": info_prev,
        }

    # 3. Ya preparado y sin devolución ni desglose -> BLOQUEADO salvo Corrección explícita
    return {
        "tiene_previa": True,
        "tipo_carga": "BLOQUEADO_DUPLICADO",
        "bloqueado": True,
        "motivo_habilitacion": "",
        "ultima_preparacion": info_prev,
    }


def _parsear_tecnicos_json(tecnicos_json: str) -> dict[str, int]:
    if not (tecnicos_json or "").strip():
        return {}
    try:
        raw = json.loads(tecnicos_json)
        if not isinstance(raw, dict):
            return {}
        out: dict[str, int] = {}
        for k, v in raw.items():
            sn = normalizar_serial(str(k))
            if sn and str(v).strip().isdigit():
                out[sn] = int(str(v).strip())
        return out
    except Exception:
        return {}


def _analizar_lote_preparacion(
    bd: Session,
    filas_crudas: list[tuple[int, dict[str, str]]],
    incluir_costos: bool,
    correcciones_map: dict[str, str] | None = None,
    tecnicos_map: dict[str, int] | None = None,
) -> dict[str, Any]:
    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    tecnicos_activos_objs = (
        bd.query(Usuario)
        .filter(Usuario.rol == RolUsuario.TECNICO.value, Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )
    tecnicos_por_id = {u.id: u for u in tecnicos_activos_objs}
    tecnicos_activos_lista = [{"id": u.id, "nombre": u.nombre} for u in tecnicos_activos_objs]
    mapa_tec = tecnicos_map or {}
    articulos = (
        bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .filter(
            CatalogoArticulo.activo.is_(True),
            CatalogoArticulo.tipo != TipoArticulo.EQUIPO.value,
        )
        .all()
    )

    seriales_vistos: set[str] = set()
    consumo_acumulado: dict[tuple[int, int], int] = {}
    stock_cache: dict[tuple[int, int], int] = {}

    filas_out: list[dict[str, Any]] = []
    validas_count = 0
    errores_count = 0
    resumen_listo = 0
    resumen_incidencia = 0
    total_requisiciones_nuevas = 0

    for num_fila, raw in filas_crudas:
        errores: list[str] = []
        advertencias: list[str] = []

        serial_raw = raw.get("serial", "").strip()
        serial_sistema_raw = raw.get("serial_sistema", "").strip()
        if not serial_raw:
            errores.append("La columna Serial es obligatoria.")
            serial_norm = ""
        else:
            serial_norm = normalizar_serial(serial_raw)
            if serial_norm in seriales_vistos:
                errores.append(f"Serial '{serial_norm}' duplicado dentro del archivo.")
            else:
                seriales_vistos.add(serial_norm)

        serial_sistema_norm = normalizar_serial(serial_sistema_raw) if serial_sistema_raw else ""
        equipo = None
        if serial_sistema_norm:
            equipo = (
                bd.query(Equipo)
                .options(joinedload(Equipo.ubicacion))
                .filter(Equipo.serial == serial_sistema_norm)
                .first()
            )
            if equipo is not None and serial_norm and serial_norm != serial_sistema_norm:
                conflicto = (
                    bd.query(Equipo)
                    .filter(Equipo.serial == serial_norm, Equipo.id != equipo.id)
                    .first()
                )
                if conflicto is not None:
                    errores.append(
                        f"No se puede renombrar '{serial_sistema_norm}' a '{serial_norm}' porque ya existe en inventario."
                    )
        if equipo is None and serial_norm:
            equipo = (
                bd.query(Equipo)
                .options(joinedload(Equipo.ubicacion))
                .filter(Equipo.serial == serial_norm)
                .first()
            )
        if serial_norm and equipo is None:
            ref_buscado = serial_sistema_norm or serial_norm
            errores.append(f"El Serial '{ref_buscado}' no existe en el inventario.")
        elif equipo is not None and equipo.estado == EstadoEquipo.VENDIDO.value:
            errores.append(f"El Serial '{equipo.serial}' ya figura como VENDIDO.")

        # Precio especial de preparación (para reparaciones adicionales)
        precio_esp_raw = (
            raw.get("precio_especial_preparacion_usd", "")
            or raw.get("precio_especial_usd", "")
            or raw.get("pago_tecnico_usd", "")
            or raw.get("precio_preparacion_usd", "")
        ).strip()
        detalle_rep_adic = (
            raw.get("detalle_reparacion_adicional", "")
            or raw.get("reparacion_adicional", "")
            or raw.get("motivo_precio_especial", "")
        ).strip()
        precio_especial_dec: Decimal | None = None
        if precio_esp_raw:
            limpio_num = precio_esp_raw.replace("$", "").replace("USD", "").replace("usd", "").strip().replace(",", ".")
            try:
                val_dec = _q2(Decimal(limpio_num))
                if val_dec < Decimal("0.00"):
                    errores.append(f"Precio_Especial_Preparacion_USD ('{precio_esp_raw}') no puede ser negativo.")
                elif val_dec > Decimal("0.00"):
                    precio_especial_dec = val_dec
            except Exception:
                errores.append(f"Precio_Especial_Preparacion_USD ('{precio_esp_raw}') no es un monto válido.")

        pago_tecnico_dec = precio_especial_dec if precio_especial_dec is not None else Decimal("1.00")
        tipo_preparacion = "ESPECIAL" if (precio_especial_dec is not None or bool(detalle_rep_adic)) else "ESTANDAR"
        if bool(detalle_rep_adic) and precio_especial_dec is None:
            errores.append(
                f"Fila tiene Detalle_Reparacion_Adicional ('{detalle_rep_adic}') pero Precio_Especial_Preparacion_USD está vacío. "
                "Indica el monto especial en USD para evitar guardarla con $1.00."
            )

        # Control anti-duplicado de preparaciones (NUEVA / REPREP_DEVOLUCION / REPREP_DESGLOSE / CORRECCION / BLOQUEADO_DUPLICADO)
        mapa_corr = correcciones_map or {}
        es_corr_csv = _quitar_tildes(raw.get("es_correccion", "")).upper() in ("SI", "YES", "TRUE", "1", "X", "CORRECCION")
        motivo_corr_csv = (raw.get("motivo_correccion", "") or raw.get("razon_correccion", "")).strip()
        motivo_corr_ui = mapa_corr.get(serial_norm, "") or (
            mapa_corr.get(serial_sistema_norm, "") if serial_sistema_norm else ""
        )
        marcado_correccion = es_corr_csv or (serial_norm in mapa_corr) or (bool(serial_sistema_norm) and serial_sistema_norm in mapa_corr)
        motivo_correccion = (motivo_corr_ui or motivo_corr_csv).strip()

        tipo_carga = "NUEVA"
        bloqueado_duplicado = False
        motivo_habilitacion = ""
        ultima_preparacion = None

        if equipo is not None and equipo.estado != EstadoEquipo.VENDIDO.value:
            ev_prev = evaluar_estado_preparacion_previa(bd, equipo)
            ultima_preparacion = ev_prev["ultima_preparacion"]
            motivo_habilitacion = ev_prev["motivo_habilitacion"]
            if ev_prev["bloqueado"]:
                if marcado_correccion:
                    tipo_carga = "CORRECCION"
                    bloqueado_duplicado = False
                    if len(motivo_correccion) < 5:
                        errores.append(
                            "Al marcar como Corrección debes escribir el motivo del porqué (mínimo 5 caracteres)."
                        )
                    # Candado anti-doble pago: en una Corrección el pago es $0.00 salvo precio especial explícito
                    if precio_especial_dec is None:
                        pago_tecnico_dec = Decimal("0.00")
                else:
                    tipo_carga = "BLOQUEADO_DUPLICADO"
                    bloqueado_duplicado = True
                    p_info = ultima_preparacion or {}
                    errores.append(
                        f"BLOQUEADO: El serial '{equipo.serial}' ya fue preparado el {p_info.get('fecha') or 'N/A'} "
                        f"por {p_info.get('tecnico') or 'Técnico'}. Solo puede recargarse si es Corrección (con motivo) "
                        f"o si fue devuelto/desglosado."
                    )
            else:
                tipo_carga = ev_prev["tipo_carga"]
                if marcado_correccion and tipo_carga != "NUEVA":
                    tipo_carga = "CORRECCION"
                    if len(motivo_correccion) < 5:
                        errores.append(
                            "Al marcar como Corrección debes escribir el motivo del porqué (mínimo 5 caracteres)."
                        )
                    if precio_especial_dec is None:
                        pago_tecnico_dec = Decimal("0.00")

        marca = raw.get("marca", "")
        modelo = raw.get("modelo", "")
        marca_modelo = f"{marca} {modelo}".strip() or (equipo.modelo if equipo else "")
        tecnico_nombre = raw.get("tecnico", "").strip()

        # Validación estricta de técnico (SIN fallback silencioso al primer técnico activo)
        tec_resuelto_obj: Usuario | None = None
        tec_id_mapeado = mapa_tec.get(serial_norm) or (
            mapa_tec.get(serial_sistema_norm) if serial_sistema_norm else None
        )
        if tec_id_mapeado and tec_id_mapeado in tecnicos_por_id:
            tec_resuelto_obj = tecnicos_por_id[tec_id_mapeado]
        elif tecnico_nombre:
            tn_clean = _quitar_tildes(tecnico_nombre).lower()
            for u_tec in tecnicos_activos_objs:
                un_clean = _quitar_tildes(u_tec.nombre or "").lower()
                if tn_clean == un_clean or tn_clean in un_clean or un_clean in tn_clean:
                    tec_resuelto_obj = u_tec
                    break
        tecnico_requiere_mapeo = tec_resuelto_obj is None
        if tecnico_requiere_mapeo:
            errores.append(
                f"Técnico '{tecnico_nombre or '(vacío)'}' no coincide con ningún técnico activo. "
                "Selecciona el técnico correcto antes de confirmar."
            )
        windows_os = raw.get("windows", "")
        licencia_bios = raw.get("licencia_bios", "")
        procesador = raw.get("procesador", "")
        gpu_video = raw.get("gpu_video", "")
        ram_detectada = raw.get("ram_detectada_placa", "")
        disco_detectado = filtrar_discos_usb(raw.get("disco_detectado_placa", ""))
        bateria_salud = raw.get("bateria_salud_real", "")
        mac_address = raw.get("mac_address", "")
        observaciones_tecnico = raw.get("observaciones_tecnico", "")

        # Evaluar componentes instalados (6 pares)
        componentes_descuento: list[dict[str, Any]] = []
        for col_comp, col_alm, etiqueta in PARES_COMPONENTES:
            comp_txt = raw.get(col_comp, "").strip()
            if comp_txt.upper() in VALORES_VACIOS_COMPONENTE:
                continue
            alm_txt = raw.get(col_alm, "").strip()
            art = _buscar_articulo_componente(comp_txt, articulos, etiqueta=etiqueta)
            suc = _buscar_sucursal(alm_txt, sucursales, equipo.ubicacion_id if equipo else None)
            if art is None:
                errores.append(f"{etiqueta} '{comp_txt}' no encontrado en el catálogo de componentes/accesorios.")
                continue
            if suc is None:
                errores.append(f"Almacén '{alm_txt}' para {etiqueta} '{comp_txt}' no encontrado.")
                continue
            llave = (art.id, suc.id)
            if llave not in stock_cache:
                stock_cache[llave] = calcular_stock_componente(bd, art.id, suc.id)
            usado_previo = consumo_acumulado.get(llave, 0)
            disponible_restante = stock_cache[llave] - usado_previo
            if disponible_restante < 1:
                errores.append(
                    f"Stock insuficiente de '{art.sku} ({art.descripcion})' en '{suc.nombre}' (disponible: {max(0, disponible_restante)})."
                )
                continue
            consumo_acumulado[llave] = usado_previo + 1
            costo_u = _costo_unitario_articulo(bd, art)
            item_comp: dict[str, Any] = {
                "tipo_slot": etiqueta,
                "articulo_id": art.id,
                "sku": art.sku,
                "descripcion": art.descripcion,
                "sucursal_id": suc.id,
                "sucursal": suc.nombre,
                "cantidad": 1,
                "stock_disponible": disponible_restante,
            }
            if incluir_costos:
                item_comp["costo_unitario_usd"] = _r2(costo_u)
            item_comp["_costo_dec"] = costo_u
            componentes_descuento.append(item_comp)

        # Evaluar Repuesto_Faltante + Prioridad
        repuesto_raw = raw.get("repuesto_faltante", "").strip()
        repuestos_lista = [
            p.strip()
            for p in repuesto_raw.split(",")
            if p.strip() and p.strip().upper() not in VALORES_VACIOS_COMPONENTE
        ]
        prioridad_raw = raw.get("prioridad", "").strip().upper()
        if repuestos_lista:
            if not prioridad_raw:
                prioridad_final = "MEDIA"
            elif prioridad_raw in PRIORIDADES_VALIDAS:
                prioridad_final = prioridad_raw
            else:
                prioridad_final = "MEDIA"
                advertencias.append(f"Prioridad '{prioridad_raw}' no reconocida; se aplicará MEDIA.")
            estado_destino = EstadoEquipo.POR_INCIDENCIA.value
        else:
            prioridad_final = ""
            estado_destino = EstadoEquipo.LISTO.value

        es_valida = len(errores) == 0
        if es_valida:
            validas_count += 1
            if estado_destino == EstadoEquipo.LISTO.value:
                resumen_listo += 1
            else:
                resumen_incidencia += 1
                total_requisiciones_nuevas += len(repuestos_lista)
        else:
            errores_count += 1

        filas_out.append(
            {
                "fila": num_fila,
                "valida": es_valida,
                "errores": errores,
                "advertencias": advertencias,
                "serial": serial_norm,
                "serial_sistema": serial_sistema_norm,
                "equipo_id": equipo.id if equipo else None,
                "existe_equipo": equipo is not None,
                "marca_modelo": marca_modelo,
                "fecha": raw.get("fecha", ""),
                "tecnico": tecnico_nombre,
                "tecnico_id": tec_resuelto_obj.id if tec_resuelto_obj else None,
                "tecnico_resuelto": tec_resuelto_obj.nombre if tec_resuelto_obj else None,
                "tecnico_requiere_mapeo": tecnico_requiere_mapeo,
                "windows_os": windows_os,
                "licencia_bios": licencia_bios,
                "procesador": procesador,
                "gpu_video": gpu_video,
                "ram_detectada": ram_detectada,
                "disco_detectado": disco_detectado,
                "bateria_salud_real": bateria_salud,
                "mac_address": mac_address,
                "observaciones_tecnico": observaciones_tecnico,
                "pago_tecnico_usd": _r2(pago_tecnico_dec),
                "precio_especial_usd": _r2(precio_especial_dec) if precio_especial_dec is not None else None,
                "tipo_preparacion": tipo_preparacion,
                "detalle_reparacion_adicional": detalle_rep_adic,
                "tipo_carga": tipo_carga,
                "bloqueado_duplicado": bloqueado_duplicado,
                "es_correccion": tipo_carga == "CORRECCION",
                "motivo_correccion": motivo_correccion,
                "motivo_habilitacion": motivo_habilitacion,
                "ultima_preparacion": ultima_preparacion,
                "estado_actual": equipo.estado if equipo else "",
                "estado_destino": estado_destino,
                "componentes_a_descontar": componentes_descuento,
                "requisiciones_a_crear": [
                    {
                        "repuesto_solicitado": rep,
                        "prioridad": prioridad_final,
                        "observaciones_tecnico": observaciones_tecnico,
                    }
                    for rep in repuestos_lista
                ],
            }
        )

    total_pago_tecnico = sum(
        (Decimal(str(f.get("pago_tecnico_usd") or 0)) for f in filas_out if f.get("valida")),
        Decimal("0.00"),
    )

    bloqueados_duplicado_count = sum(1 for f in filas_out if f.get("bloqueado_duplicado"))
    correcciones_count = sum(1 for f in filas_out if f.get("es_correccion"))

    return {
        "total_filas": len(filas_out),
        "validas_count": validas_count,
        "errores_count": errores_count,
        "bloqueados_duplicado_count": bloqueados_duplicado_count,
        "correcciones_count": correcciones_count,
        "resumen_listo": resumen_listo,
        "resumen_incidencia": resumen_incidencia,
        "total_requisiciones_nuevas": total_requisiciones_nuevas,
        "total_pago_tecnico_usd": _r2(total_pago_tecnico),
        "tecnicos_activos": tecnicos_activos_lista,
        "filas": filas_out,
    }


def _limpiar_campos_internos(analisis: dict[str, Any]) -> dict[str, Any]:
    for f in analisis["filas"]:
        for c in f["componentes_a_descontar"]:
            c.pop("_costo_dec", None)
    return analisis


@enrutador.get("/api/preparacion/carga-masiva/plantilla")
def descargar_plantilla_preparacion_28(
    formato: Literal["xlsx", "csv"] = Query(default="xlsx"),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
) -> StreamingResponse:
    """Descarga la plantilla oficial de 28 columnas para Carga Masiva de Revisión y Preparación."""
    ejemplo_listo = [
        obtener_fecha_hoy().isoformat(),
        "Luis Técnico",
        "Lenovo",
        "ThinkPad T14 Gen 2",
        "SN-PREP-001",
        "Windows 11 Pro 24H2",
        "OEM Digital Activa",
        "Intel Core i5-1145G7",
        "Intel Iris Xe",
        "16GB (2 Módulo(s) DDR4)",
        "512GB NVMe SSD",
        "88% (42Wh / 48Wh)",
        "AA:BB:CC:DD:EE:01",
        "",
        "",
        "CO-DISCO-256",
        "Almacén Cristal",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "Equipo verificado y listo para venta",
        "",
        "",
        "",
    ]
    ejemplo_incidencia = [
        obtener_fecha_hoy().isoformat(),
        "Luis Técnico",
        "Dell",
        "Latitude 3190",
        "SN-PREP-002",
        "Windows 11 Pro",
        "OEM Digital",
        "Intel Pentium N5030",
        "Intel UHD 605",
        "8GB DDR4",
        "256GB SSD",
        "12% (Dañada)",
        "AA:BB:CC:DD:EE:02",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "Batería Dell 3190, Teclado Español",
        "ALTA",
        "Batería hinchada y teclas A/S no responden",
        "",
        "8.00",
        "Reparación de bisagra y mantenimiento profundo de placa",
    ]

    if formato == "csv":
        buf_txt = io.StringIO()
        writer = csv.writer(buf_txt, delimiter=";")
        writer.writerow(COLUMNAS_OFICIALES_28)
        writer.writerow(ejemplo_listo)
        writer.writerow(ejemplo_incidencia)
        bytes_csv = buf_txt.getvalue().encode("utf-8-sig")
        return StreamingResponse(
            io.BytesIO(bytes_csv),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="Plantilla_Preparacion_28_Columnas_MegaLaptop.csv"'},
        )

    wb = Workbook()
    ws = wb.active
    ws.title = "Datos"
    ws.append(COLUMNAS_OFICIALES_28)
    fill = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    font = Font(bold=True, color="FFFFFF")
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[cell.column_letter].width = 22
    ws.append(ejemplo_listo)
    ws.append(ejemplo_incidencia)

    ws_i = wb.create_sheet("Instrucciones")
    ws_i.append(["Plantilla Oficial de Revisión y Preparación (28 Columnas) — MegaLaptop C.A."])
    ws_i["A1"].font = Font(bold=True, size=12, color="1F3673")
    for nota in [
        "Serial: debe existir en inventario.",
        "Componentes *_Agregado + *_Almacen: si se completan, se descuenta 1 unidad del almacén y se suma al costo de preparación.",
        "Repuesto_Faltante: si viene con datos (separados por coma si hay varios), crea requisiciones en PENDIENTE y pasa el equipo a POR_INCIDENCIA.",
        "Repuesto_Faltante vacío: el equipo pasa automáticamente a LISTO (disponible para venta).",
        "Prioridad: ALTA, MEDIA o BAJA (por defecto MEDIA si hay repuesto faltante).",
    ]:
        ws_i.append([f"• {nota}"])
    ws_i.column_dimensions["A"].width = 95

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Plantilla_Preparacion_28_Columnas_MegaLaptop.xlsx"'},
    )


@enrutador.post("/api/preparacion/carga-masiva/preview")
async def preview_carga_masiva_preparacion(
    archivo: UploadFile = File(...),
    correcciones_json: str = Form(default=""),
    tecnicos_json: str = Form(default=""),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Valida el archivo .csv / .xlsx de preparación y devuelve vista previa sin modificar la BD."""
    contenido = await archivo.read()
    filas = _leer_archivo_preparacion(contenido, archivo.filename or "preparacion.csv")
    if not filas:
        raise HTTPException(status_code=400, detail="El archivo no contiene filas de datos.")
    corr_map = _parsear_correcciones_json(correcciones_json)
    tec_map = _parsear_tecnicos_json(tecnicos_json)
    analisis = _analizar_lote_preparacion(
        bd,
        filas,
        puede_ver_costos(usuario_actual.rol),
        correcciones_map=corr_map,
        tecnicos_map=tec_map,
    )
    analisis["nombre_archivo"] = archivo.filename or "preparacion.csv"
    return _limpiar_campos_internos(analisis)


@enrutador.post("/api/preparacion/carga-masiva/confirmar", status_code=status.HTTP_201_CREATED)
async def confirmar_carga_masiva_preparacion(
    archivo: UploadFile = File(...),
    correcciones_json: str = Form(default=""),
    tecnicos_json: str = Form(default=""),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Ejecuta en una sola transacción atómica:
    1. Actualiza la ficha técnica de cada equipo por Serial.
    2. Descuenta componentes instalados del almacén, suma costo de preparación y genera asiento contable cuadrado.
    3. Crea requisiciones de repuestos casadas por Serial si hay Repuesto_Faltante (estado POR_INCIDENCIA) o pasa a LISTO.
    """
    contenido = await archivo.read()
    filas = _leer_archivo_preparacion(contenido, archivo.filename or "preparacion.csv")
    if not filas:
        raise HTTPException(status_code=400, detail="El archivo no contiene filas de datos.")

    corr_map = _parsear_correcciones_json(correcciones_json)
    tec_map = _parsear_tecnicos_json(tecnicos_json)
    analisis = _analizar_lote_preparacion(
        bd,
        filas,
        incluir_costos=True,
        correcciones_map=corr_map,
        tecnicos_map=tec_map,
    )
    if analisis["errores_count"] > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "mensaje": f"El archivo tiene {analisis['errores_count']} fila(s) con errores. Corrige antes de confirmar.",
                "filas_con_error": [f for f in _limpiar_campos_internos(analisis)["filas"] if not f["valida"]],
            },
        )

    hoy = obtener_fecha_hoy()
    equipos_listos = 0
    equipos_incidencia = 0
    componentes_descontados = 0
    requisiciones_creadas: list[dict[str, Any]] = []

    try:
        for f in analisis["filas"]:
            eq = bd.query(Equipo).filter(Equipo.id == f["equipo_id"]).first()
            if eq is None:
                raise HTTPException(status_code=404, detail=f"Equipo '{f['serial']}' no encontrado.")

            estado_anterior = eq.estado
            if f.get("serial_sistema") and f["serial"] and eq.serial != f["serial"]:
                eq.serial = f["serial"]
            eq.windows_os = f["windows_os"]
            eq.licencia_bios = f["licencia_bios"]
            eq.gpu_video = f["gpu_video"]
            eq.ram_detectada = f["ram_detectada"]
            eq.disco_detectado = f["disco_detectado"]
            eq.bateria_salud_real = f["bateria_salud_real"]
            eq.mac_address = f["mac_address"]
            eq.observaciones_tecnico = f["observaciones_tecnico"]
            if f["procesador"] and not eq.configuracion:
                eq.configuracion = f"{f['procesador']} / {f['ram_detectada']} / {f['disco_detectado']}".strip(" /")

            # Inferir specs estructuradas del Tabulador 2026 y asignar precio automático si no es manual
            from app.servicios.tabulador_precios import (
                aplicar_tabulador_a_equipo,
                inferir_y_poblar_specs_tabulador,
            )

            inferir_y_poblar_specs_tabulador(
                eq,
                procesador=f["procesador"],
                ram_texto=f["ram_detectada"],
                disco_texto=f["disco_detectado"],
                sobrescribir=False,
            )
            aplicar_tabulador_a_equipo(bd, eq)

            # Descontar componentes instalados y sumar costo + asiento contable cuadrado
            costo_comps_fila = Decimal("0.00")
            for c in f["componentes_a_descontar"]:
                costo_u = _q2(c["_costo_dec"])
                costo_comps_fila += costo_u
                componentes_descontados += 1

                bd.add(
                    EquipoComponenteInstalado(
                        equipo_id=eq.id,
                        articulo_id=c["articulo_id"],
                        sku=c["sku"],
                        descripcion=c["descripcion"],
                        cantidad=1,
                        costo_unitario_usd=costo_u,
                        costo_total_usd=costo_u,
                        instalado_por_id=usuario_actual.id,
                    )
                )
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.TALLER.value,
                        articulo_id=c["articulo_id"],
                        equipo_id=None,
                        sucursal_id=c["sucursal_id"],
                        cantidad=-1,
                        costo_unitario_usd=costo_u,
                        documento_ref=f"PREP-CSV-{eq.serial}",
                        motivo=f"Instalado en preparación masiva de {eq.serial} ({c['tipo_slot']})",
                        usuario_id=usuario_actual.id,
                    )
                )

            # Sumar comisión de preparación:
            # - En ESPECIAL: queda pendiente de aprobación de Dirección/Admin (no suma al costo ni a comisiones hasta aprobar)
            # - En CORRECCION sin precio especial: $0.00 (evita doble pago al técnico)
            # - En REPREP_DEVOLUCION / REPREP_DESGLOSE: suma pago_prep_fila
            # - En NUEVA estándar: $1.00
            raw_pago = f.get("pago_tecnico_usd")
            pago_prep_fila = _q2(Decimal(str(raw_pago if raw_pago is not None else "1.00")))
            es_especial = f.get("tipo_preparacion") == "ESPECIAL"
            tipo_carga_fila = f.get("tipo_carga") or "NUEVA"
            if es_especial:
                comision_nueva = Decimal("0.00")
            elif tipo_carga_fila == "CORRECCION":
                comision_nueva = Decimal("0.00")
            elif tipo_carga_fila in ("REPREP_DEVOLUCION", "REPREP_DESGLOSE"):
                comision_nueva = pago_prep_fila
            else:
                comision_nueva = (
                    pago_prep_fila
                    if Decimal(eq.comision_preparacion_usd or 0) <= Decimal("0.00")
                    else Decimal("0.00")
                )
            if comision_nueva > Decimal("0.00"):
                eq.comision_preparacion_usd = _q2(
                    Decimal(eq.comision_preparacion_usd or 0) + comision_nueva
                )
            if costo_comps_fila > Decimal("0"):
                eq.costo_componentes_usd = _q2(Decimal(eq.costo_componentes_usd or 0) + costo_comps_fila)
            incremento_taller = _q2(costo_comps_fila + comision_nueva)
            if incremento_taller > Decimal("0"):
                eq.costo_taller_usd = _q2(Decimal(eq.costo_taller_usd or 0) + incremento_taller)
            base_primer = Decimal(eq.primer_costo_usd or 0) or (
                Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0)
            )
            if Decimal(eq.primer_costo_usd or 0) <= Decimal("0") and base_primer > Decimal("0"):
                eq.primer_costo_usd = _q2(base_primer)
            eq.costo_final_usd = _q2(
                base_primer + Decimal(eq.costo_componentes_usd or 0) + Decimal(eq.comision_preparacion_usd or 0)
            )
            if costo_comps_fila > Decimal("0"):
                cuenta_destino = "1.1.03" if f["estado_destino"] == EstadoEquipo.LISTO.value else "1.1.04"
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=hoy,
                    descripcion=f"Costeo preparación masiva {eq.serial}",
                    origen_tipo="PREPARACION_MASIVA",
                    origen_id=eq.id,
                    lineas=[
                        {
                            "cuenta_codigo": cuenta_destino,
                            "debe_usd": costo_comps_fila,
                            "haber_usd": Decimal("0"),
                            "nota": f"Componentes instalados en {eq.serial}",
                        },
                        {
                            "cuenta_codigo": "1.1.05",
                            "debe_usd": Decimal("0"),
                            "haber_usd": costo_comps_fila,
                            "nota": f"Salida almacén componentes para {eq.serial}",
                        },
                    ],
                )

            # Estado destino + Requisiciones casadas por Serial
            eq.estado = f["estado_destino"]
            if f["estado_destino"] == EstadoEquipo.POR_INCIDENCIA.value:
                equipos_incidencia += 1
                for req_item in f["requisiciones_a_crear"]:
                    codigo_req = generar_correlativo(bd, RequisicionRepuesto, RequisicionRepuesto.codigo, "REQ")
                    req_obj = RequisicionRepuesto(
                        codigo=codigo_req,
                        equipo_id=eq.id,
                        serial_equipo=eq.serial,
                        marca_modelo=f["marca_modelo"] or eq.modelo,
                        repuesto_solicitado=req_item["repuesto_solicitado"],
                        prioridad=req_item["prioridad"],
                        observaciones_tecnico=req_item["observaciones_tecnico"],
                        tecnico_nombre=f["tecnico"] or usuario_actual.nombre,
                        sucursal_id=eq.ubicacion_id,
                        estado="PENDIENTE",
                    )
                    bd.add(req_obj)
                    bd.flush()
                    requisiciones_creadas.append(
                        {
                            "id": req_obj.id,
                            "codigo": req_obj.codigo,
                            "serial_equipo": req_obj.serial_equipo,
                            "repuesto_solicitado": req_obj.repuesto_solicitado,
                            "prioridad": req_obj.prioridad,
                            "estado": req_obj.estado,
                        }
                    )
            else:
                equipos_listos += 1

            detalle_rep_adic = (f.get("detalle_reparacion_adicional") or "").strip()
            partes_nota = [f"Carga masiva ({f['tecnico'] or usuario_actual.nombre})"]
            if tipo_carga_fila == "CORRECCION":
                partes_nota.append(f"[CORRECCIÓN: {f.get('motivo_correccion') or ''}]")
                from app.rutas.administracion import registrar_auditoria

                registrar_auditoria(
                    bd,
                    usuario=usuario_actual,
                    modulo="TALLER",
                    accion="PREPARACION_CORRECCION",
                    entidad_id=eq.id,
                    datos_nuevos={
                        "serial": eq.serial,
                        "motivo_correccion": f.get("motivo_correccion") or "",
                        "pago_tecnico_usd": _r2(pago_prep_fila),
                    },
                )
            elif tipo_carga_fila == "REPREP_DEVOLUCION":
                partes_nota.append("[RE-PREP DEVOLUCIÓN]")
            elif tipo_carga_fila == "REPREP_DESGLOSE":
                partes_nota.append("[RE-PREP DESGLOSE/INCIDENCIA]")
            if es_especial:
                partes_nota.append(f"Prep. Especial ${_r2(pago_prep_fila):.2f}")
            if detalle_rep_adic:
                partes_nota.append(f"Reparación adicional: {detalle_rep_adic}")
            if f["observaciones_tecnico"]:
                partes_nota.append(f["observaciones_tecnico"])
            nota_hist = " | ".join(partes_nota)
            bd.add(
                HistorialEstadoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=estado_anterior,
                    estado_nuevo=eq.estado,
                    usuario_id=usuario_actual.id,
                    nota_tecnica=nota_hist,
                )
            )

            # Registrar Preparacion y MovimientoInventario del equipo para trazabilidad completa
            from app.modelos_taller import Preparacion, ResultadoPreparacion, TipoPreparacion

            tec_nom = (f.get("tecnico_resuelto") or f.get("tecnico") or "").strip()
            tec_id_final = int(f["tecnico_id"])
            res_prep = (
                ResultadoPreparacion.HOSPITAL.value
                if f["estado_destino"] == EstadoEquipo.POR_INCIDENCIA.value
                else ResultadoPreparacion.LISTO.value
            )
            bd.add(
                Preparacion(
                    equipo_id=eq.id,
                    tecnico_id=tec_id_final,
                    fecha=hoy,
                    tipo=(
                        TipoPreparacion.ESPECIAL.value
                        if es_especial
                        else TipoPreparacion.ESTANDAR.value
                    ),
                    pago_tecnico_usd=pago_prep_fila,
                    resultado=res_prep,
                    nota=nota_hist[:500],
                    estado_comision="PENDIENTE",
                    anulada=False,
                    aprobada_especial=False if es_especial else None,
                    aprobada_por_id=None,
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TALLER.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=eq.ubicacion_id,
                    cantidad=0,
                    costo_unitario_usd=_q2(costo_comps_fila + comision_nueva),
                    documento_ref="CARGA-MASIVA-PREP",
                    motivo=f"Preparación técnica (Carga Masiva) por {tec_nom or usuario_actual.nombre} -> {eq.estado}",
                    usuario_id=tec_id_final,
                )
            )
            bd.add(
                HistorialProcesoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=estado_anterior,
                    estado_nuevo=eq.estado,
                    usuario_id=usuario_actual.id,
                    nota=nota_hist,
                )
            )

        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(status_code=500, detail=f"Error en transacción de carga masiva: {exc}") from exc

    return {
        "mensaje": (
            f"Carga masiva confirmada: {equipos_listos} equipo(s) LISTO, "
            f"{equipos_incidencia} POR_INCIDENCIA, {len(requisiciones_creadas)} requisición(es) creada(s)."
        ),
        "total_procesados": len(analisis["filas"]),
        "equipos_listos": equipos_listos,
        "equipos_por_incidencia": equipos_incidencia,
        "componentes_descontados": componentes_descontados,
        "requisiciones_creadas": requisiciones_creadas,
    }


# ==============================================================================
# REQUISICIONES DE COMPRAS DE REPUESTOS CASADAS POR SERIAL
# ==============================================================================

def _serializar_requisicion(r: RequisicionRepuesto) -> dict[str, Any]:
    return {
        "id": r.id,
        "codigo": r.codigo,
        "equipo_id": r.equipo_id,
        "serial_equipo": r.serial_equipo,
        "marca_modelo": r.marca_modelo,
        "articulo_id": r.articulo_id,
        "cantidad": int(r.cantidad or 1),
        "costo_unitario_usd": _r2(r.costo_unitario_usd or 0),
        "stock_descontado": bool(r.stock_descontado),
        "aprobado_por_id": r.aprobado_por_id,
        "aprobado_por": r.aprobado_por.nombre if getattr(r, "aprobado_por", None) else None,
        "repuesto_solicitado": r.repuesto_solicitado,
        "prioridad": r.prioridad,
        "observaciones_tecnico": r.observaciones_tecnico or "",
        "tecnico_nombre": r.tecnico_nombre or "",
        "sucursal_id": r.sucursal_id,
        "sucursal": r.sucursal.nombre if r.sucursal else "",
        "estado": r.estado,
        "compra_id": r.compra_id,
        "fecha_solicitud": r.fecha_solicitud.isoformat() if r.fecha_solicitud else None,
        "fecha_actualizacion": r.fecha_actualizacion.isoformat() if r.fecha_actualizacion else None,
    }


class CrearRequisicionInternaEntrada(BaseModel):
    serial_equipo: str = Field(..., min_length=2, max_length=100)
    articulo_id: int | None = None
    repuesto_solicitado: str = Field(default="", max_length=255)
    cantidad: int = Field(default=1, ge=1, le=50)
    prioridad: Literal["ALTA", "MEDIA", "BAJA"] = "MEDIA"
    observaciones_tecnico: str = Field(default="", max_length=1000)


@enrutador.post("/api/compras/requisiciones-repuestos", status_code=status.HTTP_201_CREATED)
def crear_requisicion_repuesto(
    datos: CrearRequisicionInternaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PREPARACION_MASIVA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Crea una requisición ligada al serial del equipo en estado PENDIENTE (sin descontar stock hasta aprobación)."""
    serial_norm = normalizar_serial(datos.serial_equipo)
    eq = bd.query(Equipo).filter(Equipo.serial == serial_norm).first()
    if eq is None:
        raise HTTPException(status_code=404, detail=f"El serial '{serial_norm}' no existe en el inventario.")

    art = None
    rep_desc = datos.repuesto_solicitado.strip()
    if datos.articulo_id is not None:
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.articulo_id).first()
        if art is None:
            raise HTTPException(status_code=404, detail="El componente indicado no existe en el catálogo.")
        if not rep_desc:
            rep_desc = f"{art.sku} · {art.descripcion}"
    if not rep_desc:
        raise HTTPException(status_code=400, detail="Debes indicar articulo_id o repuesto_solicitado.")

    codigo_req = generar_correlativo(bd, RequisicionRepuesto, RequisicionRepuesto.codigo, "REQ")
    req_obj = RequisicionRepuesto(
        codigo=codigo_req,
        equipo_id=eq.id,
        serial_equipo=eq.serial,
        marca_modelo=eq.modelo or "",
        articulo_id=art.id if art else None,
        cantidad=datos.cantidad,
        costo_unitario_usd=Decimal("0.00"),
        stock_descontado=False,
        repuesto_solicitado=rep_desc,
        prioridad=datos.prioridad,
        observaciones_tecnico=datos.observaciones_tecnico.strip(),
        tecnico_nombre=usuario_actual.nombre,
        sucursal_id=eq.ubicacion_id,
        estado="PENDIENTE",
    )
    bd.add(req_obj)
    bd.commit()
    bd.refresh(req_obj)
    return _serializar_requisicion(req_obj)


@enrutador.post("/api/compras/requisiciones-repuestos/{requisicion_id}/aprobar")
def aprobar_requisicion_repuesto(
    requisicion_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_GESTION_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Aprobación obligatoria (Dirección/Administración/Logística): descuenta stock de componentes y suma costo al equipo."""
    from app.rutas.logistica import obtener_bodega

    req = (
        bd.query(RequisicionRepuesto)
        .options(joinedload(RequisicionRepuesto.sucursal), joinedload(RequisicionRepuesto.aprobado_por))
        .filter(RequisicionRepuesto.id == requisicion_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=404, detail="Requisición de repuesto no encontrada.")
    if req.stock_descontado or req.estado == "APROBADO":
        raise HTTPException(status_code=400, detail="Esta requisición ya fue aprobada y descontada de inventario.")
    if req.estado in ("CANCELADO", "DEVUELTO"):
        raise HTTPException(status_code=400, detail=f"No se puede aprobar una requisición en estado {req.estado}.")

    cant = int(req.cantidad or 1)
    hoy = obtener_fecha_hoy()
    if req.articulo_id is not None:
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == req.articulo_id).first()
        if art is None:
            raise HTTPException(status_code=404, detail="El componente vinculado no existe en el catálogo.")
        bodega = obtener_bodega(bd)
        disponible = calcular_stock_componente(bd, art.id, bodega.id)
        if disponible < cant:
            raise HTTPException(
                status_code=400,
                detail=f"Stock insuficiente en almacén de componentes para '{art.sku}' (disponible: {disponible}, solicitado: {cant}).",
            )
        costo_u = _q2(_costo_unitario_articulo(bd, art))
        costo_total = _q2(costo_u * Decimal(cant))

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=art.id,
                equipo_id=None,
                sucursal_id=bodega.id,
                cantidad=-cant,
                costo_unitario_usd=costo_u,
                documento_ref=req.codigo,
                motivo=f"Requisición aprobada {req.codigo} para {req.serial_equipo}",
                usuario_id=usuario_actual.id,
            )
        )
        req.costo_unitario_usd = costo_u
        req.stock_descontado = True

        if req.equipo_id is not None:
            eq = bd.query(Equipo).filter(Equipo.id == req.equipo_id).first()
            if eq is not None:
                bd.add(
                    EquipoComponenteInstalado(
                        equipo_id=eq.id,
                        articulo_id=art.id,
                        sku=art.sku,
                        descripcion=art.descripcion,
                        cantidad=cant,
                        costo_unitario_usd=costo_u,
                        costo_total_usd=costo_total,
                        instalado_por_id=usuario_actual.id,
                    )
                )
                base_primer = Decimal(eq.primer_costo_usd or 0) or (
                    Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0)
                )
                eq.primer_costo_usd = _q2(base_primer)
                eq.costo_componentes_usd = _q2(Decimal(eq.costo_componentes_usd or 0) + costo_total)
                eq.costo_taller_usd = _q2(
                    Decimal(eq.costo_componentes_usd or 0) + Decimal(eq.comision_preparacion_usd or 0)
                )
                eq.costo_final_usd = _q2(
                    base_primer + Decimal(eq.costo_componentes_usd or 0) + Decimal(eq.comision_preparacion_usd or 0)
                )
                if costo_total > Decimal("0"):
                    cta_dest = "1.1.03" if eq.estado == EstadoEquipo.LISTO.value else "1.1.04"
                    crear_asiento_contable(
                        bd=bd,
                        usuario=usuario_actual,
                        fecha_op=hoy,
                        descripcion=f"Requisición aprobada {req.codigo} ({eq.serial})",
                        origen_tipo="REQUISICION_APROBADA",
                        origen_id=req.id,
                        lineas=[
                            {"cuenta_codigo": cta_dest, "debe_usd": costo_total, "haber_usd": Decimal("0"), "nota": f"Componente {art.sku} para {eq.serial}"},
                            {"cuenta_codigo": "1.1.05", "debe_usd": Decimal("0"), "haber_usd": costo_total, "nota": f"Salida almacén componentes {req.codigo}"},
                        ],
                    )

    req.estado = "APROBADO"
    req.aprobado_por_id = usuario_actual.id
    req.fecha_actualizacion = datetime.now(timezone.utc)
    bd.commit()
    bd.refresh(req)
    return _serializar_requisicion(req)


@enrutador.post("/api/compras/requisiciones-repuestos/{requisicion_id}/devolver")
def devolver_requisicion_repuesto(
    requisicion_id: int,
    motivo: str = Query(default="Componente no utilizado en preparación", max_length=300),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_GESTION_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve al stock de componentes una requisición aprobada no utilizada y revierte su costo al equipo."""
    from app.rutas.logistica import obtener_bodega

    req = (
        bd.query(RequisicionRepuesto)
        .options(joinedload(RequisicionRepuesto.sucursal), joinedload(RequisicionRepuesto.aprobado_por))
        .filter(RequisicionRepuesto.id == requisicion_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=404, detail="Requisición de repuesto no encontrada.")
    if not req.stock_descontado:
        raise HTTPException(
            status_code=400,
            detail="Esta requisición no tiene stock descontado que devolver.",
        )

    cant = int(req.cantidad or 1)
    costo_u = _q2(req.costo_unitario_usd or 0)
    costo_total = _q2(costo_u * Decimal(cant))
    hoy = obtener_fecha_hoy()
    bodega = obtener_bodega(bd)

    if req.articulo_id is not None:
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=req.articulo_id,
                equipo_id=None,
                sucursal_id=bodega.id,
                cantidad=cant,
                costo_unitario_usd=costo_u,
                documento_ref=f"DEV-{req.codigo}",
                motivo=f"Devolución requisición {req.codigo} ({req.serial_equipo}): {motivo}",
                usuario_id=usuario_actual.id,
            )
        )

    if req.equipo_id is not None and costo_total > Decimal("0"):
        eq = bd.query(Equipo).filter(Equipo.id == req.equipo_id).first()
        if eq is not None:
            base_primer = Decimal(eq.primer_costo_usd or 0) or (
                Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0)
            )
            nuevo_comp = max(Decimal("0.00"), _q2(Decimal(eq.costo_componentes_usd or 0) - costo_total))
            eq.costo_componentes_usd = nuevo_comp
            eq.costo_taller_usd = _q2(nuevo_comp + Decimal(eq.comision_preparacion_usd or 0))
            eq.costo_final_usd = _q2(base_primer + nuevo_comp + Decimal(eq.comision_preparacion_usd or 0))
            cta_orig = "1.1.03" if eq.estado == EstadoEquipo.LISTO.value else "1.1.04"
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=hoy,
                descripcion=f"Devolución requisición {req.codigo} ({eq.serial})",
                origen_tipo="REQUISICION_DEVUELTA",
                origen_id=req.id,
                lineas=[
                    {"cuenta_codigo": "1.1.05", "debe_usd": costo_total, "haber_usd": Decimal("0"), "nota": f"Reingreso componentes {req.codigo}"},
                    {"cuenta_codigo": cta_orig, "debe_usd": Decimal("0"), "haber_usd": costo_total, "nota": f"Reverso costo preparación {eq.serial}"},
                ],
            )

    req.stock_descontado = False
    req.estado = "DEVUELTO"
    req.observaciones_tecnico = f"{req.observaciones_tecnico} | [DEVUELTO: {motivo}]".strip(" |")
    req.fecha_actualizacion = datetime.now(timezone.utc)
    bd.commit()
    bd.refresh(req)
    return _serializar_requisicion(req)


@enrutador.get("/api/compras/requisiciones-repuestos")
def listar_requisiciones_repuestos(
    estado: str | None = Query(default=None),
    prioridad: str | None = Query(default=None),
    serial_equipo: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LECTURA_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista requisiciones casadas por serial + resumen agrupado por repuesto para compras."""
    consulta = bd.query(RequisicionRepuesto).options(joinedload(RequisicionRepuesto.sucursal))
    if estado and estado.strip():
        consulta = consulta.filter(RequisicionRepuesto.estado == estado.strip().upper())
    if prioridad and prioridad.strip():
        consulta = consulta.filter(RequisicionRepuesto.prioridad == prioridad.strip().upper())
    if serial_equipo and serial_equipo.strip():
        consulta = consulta.filter(RequisicionRepuesto.serial_equipo.ilike(f"%{serial_equipo.strip()}%"))
    if q and q.strip():
        pat = f"%{q.strip()}%"
        consulta = consulta.filter(
            or_(
                RequisicionRepuesto.codigo.ilike(pat),
                RequisicionRepuesto.serial_equipo.ilike(pat),
                RequisicionRepuesto.marca_modelo.ilike(pat),
                RequisicionRepuesto.repuesto_solicitado.ilike(pat),
                RequisicionRepuesto.observaciones_tecnico.ilike(pat),
            )
        )

    filas = consulta.order_by(RequisicionRepuesto.id.desc()).all()

    # Agrupado por repuesto para facilitar compra al proveedor
    orden_prio = {"ALTA": 0, "MEDIA": 1, "BAJA": 2}
    grupos: dict[str, dict[str, Any]] = {}
    for r in filas:
        clave = r.repuesto_solicitado.strip().lower()
        if clave not in grupos:
            grupos[clave] = {
                "repuesto": r.repuesto_solicitado.strip(),
                "cantidad": 0,
                "prioridad_maxima": r.prioridad,
                "seriales": [],
                "codigos": [],
                "estados": [],
            }
        g = grupos[clave]
        g["cantidad"] += 1
        if orden_prio.get(r.prioridad, 9) < orden_prio.get(g["prioridad_maxima"], 9):
            g["prioridad_maxima"] = r.prioridad
        if r.serial_equipo not in g["seriales"]:
            g["seriales"].append(r.serial_equipo)
        g["codigos"].append(r.codigo)
        if r.estado not in g["estados"]:
            g["estados"].append(r.estado)

    agrupado = sorted(
        grupos.values(),
        key=lambda x: (orden_prio.get(x["prioridad_maxima"], 9), -x["cantidad"], x["repuesto"].lower()),
    )

    return {
        "resumen": {
            "total": len(filas),
            "pendientes": sum(1 for f in filas if f.estado == "PENDIENTE"),
            "en_compra": sum(1 for f in filas if f.estado == "EN_COMPRA"),
            "recibidos": sum(1 for f in filas if f.estado == "RECIBIDO"),
            "instalados": sum(1 for f in filas if f.estado == "INSTALADO"),
            "alta_prioridad": sum(1 for f in filas if f.prioridad == "ALTA" and f.estado in ("PENDIENTE", "EN_COMPRA")),
        },
        "items": [_serializar_requisicion(r) for r in filas],
        "agrupado_por_repuesto": agrupado,
    }


class ActualizarEstadoRequisicionEntrada(BaseModel):
    estado: Literal["PENDIENTE", "APROBADO", "EN_COMPRA", "RECIBIDO", "INSTALADO", "DEVUELTO", "CANCELADO"]
    compra_id: int | None = None
    observaciones_tecnico: str | None = Field(default=None, max_length=1000)


@enrutador.patch("/api/compras/requisiciones-repuestos/{requisicion_id}/estado")
def actualizar_estado_requisicion_repuesto(
    requisicion_id: int,
    datos: ActualizarEstadoRequisicionEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_GESTION_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Avanza el estado de una requisición (EN_COMPRA -> RECIBIDO -> INSTALADO). Al pasar a RECIBIDO alerta al área técnica."""
    req = (
        bd.query(RequisicionRepuesto)
        .options(joinedload(RequisicionRepuesto.sucursal))
        .filter(RequisicionRepuesto.id == requisicion_id)
        .first()
    )
    if req is None:
        raise HTTPException(status_code=404, detail="Requisición de repuesto no encontrada.")

    req.estado = datos.estado
    if datos.compra_id is not None:
        req.compra_id = datos.compra_id
    if datos.observaciones_tecnico is not None:
        req.observaciones_tecnico = datos.observaciones_tecnico.strip()
    req.fecha_actualizacion = datetime.now(timezone.utc)
    bd.commit()
    bd.refresh(req)

    salida = _serializar_requisicion(req)
    if req.estado == "RECIBIDO":
        salida["alerta_generada"] = (
            f"Repuesto '{req.repuesto_solicitado}' RECIBIDO en almacén para el Serial {req.serial_equipo}."
        )
    return salida


@enrutador.get("/api/compras/requisiciones-repuestos/exportar-excel")
def exportar_requisiciones_excel(
    estado: str | None = Query(default="PENDIENTE"),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LECTURA_REQUISICIONES)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    """Exporta lista de compras de repuestos en .xlsx (hoja Agrupada para Comprar + hoja Por Serial)."""
    datos = listar_requisiciones_repuestos(
        estado=estado if estado else None,
        prioridad=None,
        serial_equipo=None,
        q=None,
        _usuario=_usuario,
        bd=bd,
    )
    wb = Workbook()
    ws_agr = wb.active
    ws_agr.title = "Agrupado para Comprar"
    ws_agr.append(["Repuesto Solicitado", "Cantidad", "Prioridad Máxima", "Seriales Asociados", "Códigos"])
    fill = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    font = Font(bold=True, color="FFFFFF")
    for cell in ws_agr[1]:
        cell.fill = fill
        cell.font = font
    for g in datos["agrupado_por_repuesto"]:
        ws_agr.append([g["repuesto"], g["cantidad"], g["prioridad_maxima"], ", ".join(g["seriales"]), ", ".join(g["codigos"])])

    ws_det = wb.create_sheet("Detalle por Serial")
    ws_det.append(["Código", "Serial", "Marca / Modelo", "Repuesto", "Prioridad", "Estado", "Técnico", "Observaciones"])
    for cell in ws_det[1]:
        cell.fill = fill
        cell.font = font
    for it in datos["items"]:
        ws_det.append([
            it["codigo"],
            it["serial_equipo"],
            it["marca_modelo"],
            it["repuesto_solicitado"],
            it["prioridad"],
            it["estado"],
            it["tecnico_nombre"],
            it["observaciones_tecnico"],
        ])

    for ws in (ws_agr, ws_det):
        for col in ws.columns:
            max_len = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 48)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="MegaLaptop_Requisiciones_Repuestos.xlsx"'},
    )
