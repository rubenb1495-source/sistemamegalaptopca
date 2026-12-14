from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any


URL_BCV_OFICIAL = "https://www.bcv.org.ve/"
URL_DOLARAPI_VE = "https://ve.dolarapi.com/v1/dolares"

_MESES_ES: dict[str, int] = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

# Feriados nacionales fijos de Venezuela (mes, día) + feriados bancarios configurables
FERIADOS_FIJOS_VE: frozenset[tuple[int, int]] = frozenset(
    {
        (1, 1),    # Año Nuevo
        (4, 19),   # Declaración de la Independencia
        (5, 1),    # Día del Trabajador
        (6, 24),   # Batalla de Carabobo
        (7, 5),    # Día de la Independencia
        (7, 24),   # Natalicio del Libertador
        (10, 12),  # Día de la Resistencia Indígena
        (12, 24),  # Víspera de Navidad
        (12, 25),  # Navidad
        (12, 31),  # Fin de Año
    }
)

# Feriados bancarios adicionales por fecha exacta (lunes bancarios, Carnaval, Semana Santa, etc.)
FERIADOS_BANCARIOS_ADICIONALES: set[date] = set()

_DIAS_ES = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")


def es_feriado_bancario(fecha: date, feriados_extra: set[date] | None = None) -> bool:
    if (fecha.month, fecha.day) in FERIADOS_FIJOS_VE:
        return True
    if fecha in FERIADOS_BANCARIOS_ADICIONALES:
        return True
    if feriados_extra and fecha in feriados_extra:
        return True
    return False


def es_fin_de_semana(fecha: date) -> bool:
    return fecha.weekday() >= 5  # 5 = Sábado, 6 = Domingo


def calcular_fecha_valor_bcv(
    fecha_operacion: date,
    feriados_extra: set[date] | None = None,
) -> date:
    """
    Resuelve la fecha valor oficial BCV que debe regir para `fecha_operacion` (hora Venezuela):
    - Lunes a Viernes hábil: usa la tasa vigente de ese mismo día (`fecha_operacion`).
    - Sábado (00:00) y Domingo, o día feriado bancario: avanza al próximo día hábil bancario
      (normalmente lunes, o martes si el lunes es feriado).
    """
    if not es_fin_de_semana(fecha_operacion) and not es_feriado_bancario(fecha_operacion, feriados_extra):
        return fecha_operacion

    candidato = fecha_operacion + timedelta(days=1)
    while es_fin_de_semana(candidato) or es_feriado_bancario(candidato, feriados_extra):
        candidato += timedelta(days=1)
    return candidato


def formatear_etiqueta_vigencia_bcv(fecha_operacion: date, fecha_valor: date | None) -> str:
    if fecha_valor is None or fecha_valor <= fecha_operacion:
        return ""
    dia_txt = _DIAS_ES[fecha_valor.weekday()]
    return f"Próximo día hábil: {dia_txt} {fecha_valor.strftime('%d/%m')}"


def _a_decimal_positivo(valor: Any) -> Decimal | None:
    if valor is None:
        return None
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.0001"))
        return dec if dec > 0 else None
    except (InvalidOperation, ValueError):
        return None


def _parsear_fecha_iso(valor: Any) -> date | None:
    if not valor or not isinstance(valor, str):
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(valor[:10])
        except ValueError:
            return None


def parsear_html_bcv(html: str) -> tuple[Decimal | None, date | None]:
    """
    Extrae la tasa oficial USD y la Fecha Valor publicada en https://www.bcv.org.ve/.
    Soporta tanto el atributo `content="YYYY-MM-DD..."` de Drupal como texto en español
    (ej. `Lunes, 30 Noviembre 2026`).
    """
    if not html:
        return None, None

    tasa_bcv: Decimal | None = None
    m_dolar = re.search(
        r"USD\s*</span>.*?<strong[^>]*>\s*([0-9.,]+)\s*</strong>",
        html,
        flags=re.S | re.I,
    )
    if not m_dolar:
        m_dolar = re.search(
            r'id=["\']dolar["\'].*?<strong[^>]*>\s*([0-9.,]+)\s*</strong>',
            html,
            flags=re.S | re.I,
        )
    if m_dolar:
        crudo_num = m_dolar.group(1).strip()
        if "," in crudo_num and "." in crudo_num:
            normalizado = crudo_num.replace(".", "").replace(",", ".")
        elif "," in crudo_num:
            normalizado = crudo_num.replace(",", ".")
        else:
            normalizado = crudo_num
        tasa_bcv = _a_decimal_positivo(normalizado)

    fecha_valor: date | None = None
    # 1. Atributo content ISO cerca de Fecha Valor o dentro de span.date-display-single
    m_iso = re.search(
        r'Fecha\s+Valor:.*?content=["\'](\d{4}-\d{2}-\d{2})',
        html,
        flags=re.S | re.I,
    ) or re.search(
        r'date-display-single[^>]*content=["\'](\d{4}-\d{2}-\d{2})',
        html,
        flags=re.IGNORECASE,
    )
    if m_iso:
        fecha_valor = _parsear_fecha_iso(m_iso.group(1))
    else:
        # 2. Texto en español cerca de "Fecha Valor"
        m_es = re.search(
            r"Fecha\s+Valor[\s\S]{0,200}?(\d{1,2})\s+(?:de\s+)?([A-Za-zÁÉÍÓÚáéíóúñÑ]+)\s+(?:de\s+)?(\d{4})",
            html,
            flags=re.IGNORECASE,
        )
        if m_es:
            try:
                dia = int(m_es.group(1))
                mes = _MESES_ES.get(m_es.group(2).strip().lower())
                anio = int(m_es.group(3))
                if mes:
                    fecha_valor = date(anio, mes, dia)
            except ValueError:
                fecha_valor = None

    return tasa_bcv, fecha_valor


def consultar_tasa_bcv_oficial(timeout_segundos: float = 10.0) -> dict[str, Any] | None:
    """
    Consulta directamente la tasa oficial USD y fecha valor desde https://www.bcv.org.ve/.
    Incluye fallback de contexto SSL para el certificado raíz heredado del BCV.
    """
    req = urllib.request.Request(
        URL_BCV_OFICIAL,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        },
        method="GET",
    )
    html = ""
    for usar_ssl_relajado in (False, True):
        try:
            ctx = ssl._create_unverified_context() if usar_ssl_relajado else None
            with urllib.request.urlopen(req, timeout=timeout_segundos, context=ctx) as resp:
                if getattr(resp, "status", 200) != 200:
                    return None
                html = resp.read().decode("utf-8", errors="replace")
                break
        except ssl.SSLError:
            if usar_ssl_relajado:
                return None
            continue
        except urllib.error.URLError as exc:
            if not usar_ssl_relajado and isinstance(exc.reason, ssl.SSLError):
                continue
            return None
        except (TimeoutError, OSError, ValueError):
            return None

    tasa_bcv, fecha_valor = parsear_html_bcv(html)
    if tasa_bcv is None:
        return None
    return {
        "tasa_bcv": tasa_bcv,
        "fecha_valor_bcv": fecha_valor,
        "fuente_tasa": "BCV_OFICIAL",
    }


def _consultar_dolarapi(timeout_segundos: float = 5.0) -> dict[str, Any] | None:
    req = urllib.request.Request(
        URL_DOLARAPI_VE,
        headers={
            "Accept": "application/json",
            "User-Agent": "MegaLaptopAdmin/1.0",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_segundos) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            crudo = resp.read().decode("utf-8", errors="replace")
            datos = json.loads(crudo)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return None

    if not isinstance(datos, list):
        return None

    tasa_bcv: Decimal | None = None
    tasa_usdt: Decimal | None = None
    fecha_valor_bcv: date | None = None

    for item in datos:
        if not isinstance(item, dict):
            continue
        fuente = str(item.get("fuente") or "").strip().lower()
        nombre = str(item.get("nombre") or "").strip().lower()
        valor = _a_decimal_positivo(item.get("promedio")) or _a_decimal_positivo(item.get("venta"))
        if valor is None:
            continue
        if fuente == "oficial" or "bcv" in nombre or "oficial" in nombre:
            tasa_bcv = valor
            fecha_valor_bcv = (
                _parsear_fecha_iso(item.get("fechaValor"))
                or _parsear_fecha_iso(item.get("fecha_valor"))
                or _parsear_fecha_iso(item.get("fechaActualizacion"))
            )
        elif fuente == "paralelo" or "paralelo" in nombre or "usdt" in nombre:
            tasa_usdt = valor

    if tasa_bcv is None and tasa_usdt is None:
        return None

    return {
        "tasa_bcv": tasa_bcv,
        "tasa_usdt": tasa_usdt,
        "fecha_valor_bcv": fecha_valor_bcv,
    }


def consultar_tasas_automaticas(timeout_segundos: float = 5.0) -> dict[str, Any] | None:
    """
    Consulta la tasa oficial BCV directamente desde https://www.bcv.org.ve/ (con fecha valor
    oficial del próximo día hábil en fines de semana/feriados) y la tasa USDT desde ve.dolarapi.com
    (que además sirve de respaldo si bcv.org.ve no responde).
    Nunca lanza excepción.
    """
    bcv_oficial = consultar_tasa_bcv_oficial(timeout_segundos=max(timeout_segundos, 10.0))
    dolarapi = _consultar_dolarapi(timeout_segundos=timeout_segundos)

    tasa_bcv: Decimal | None = None
    fecha_valor_bcv: date | None = None
    fuente_tasa = "API_VIVO"

    if bcv_oficial is not None:
        tasa_bcv = bcv_oficial["tasa_bcv"]
        fecha_valor_bcv = bcv_oficial.get("fecha_valor_bcv")
        fuente_tasa = "BCV_OFICIAL"
    elif dolarapi is not None and dolarapi.get("tasa_bcv") is not None:
        tasa_bcv = dolarapi["tasa_bcv"]
        fecha_valor_bcv = dolarapi.get("fecha_valor_bcv")
        fuente_tasa = "API_VIVO"

    if tasa_bcv is None:
        return None

    tasa_usdt = (dolarapi or {}).get("tasa_usdt") or tasa_bcv

    return {
        "tasa_bcv": tasa_bcv,
        "tasa_usdt": tasa_usdt,
        "fuente_tasa": fuente_tasa,
        "fecha_valor_bcv": fecha_valor_bcv,
    }
