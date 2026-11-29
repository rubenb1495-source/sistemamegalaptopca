from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any


URL_DOLARAPI_VE = "https://ve.dolarapi.com/v1/dolares"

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


def consultar_tasas_automaticas(timeout_segundos: float = 5.0) -> dict[str, Any] | None:
    """
    Consulta las tasas oficiales (BCV) y paralela/USDT en tiempo real desde ve.dolarapi.com.
    Devuelve {"tasa_bcv": Decimal, "tasa_usdt": Decimal, "fuente_tasa": "API_VIVO", "fecha_valor_bcv": date | None}
    o None si ocurre cualquier error de red, timeout o formato (nunca lanza excepción).
    """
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

    if tasa_bcv is None:
        return None
    if tasa_usdt is None:
        tasa_usdt = tasa_bcv

    return {
        "tasa_bcv": tasa_bcv,
        "tasa_usdt": tasa_usdt,
        "fuente_tasa": "API_VIVO",
        "fecha_valor_bcv": fecha_valor_bcv,
    }
