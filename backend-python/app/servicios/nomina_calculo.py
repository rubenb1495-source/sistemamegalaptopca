from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any


def _q2(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q4(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


ORIGENES_VENTA_LEADS: frozenset[str] = frozenset({"LEAD", "WHATSAPP", "INSTAGRAM", "ONLINE", "WEB"})


def resolver_porcentaje_comision_venta(
    emp: Any | None,
    origen_venta_norm: str,
    default_pct: Decimal = Decimal("2.00"),
) -> Decimal:
    """
    Resuelve dinámicamente el % de comisión desde la ficha del empleado:
    - Si tiene configurada la doble escala (`comision_pasillo_pct > 0` o `comision_leads_pct > 0`):
      - Usa `comision_leads_pct` cuando `origen_venta_norm` corresponde a Leads / canales digitales.
      - Usa `comision_pasillo_pct` cuando `origen_venta_norm` es Pasillo / Tienda u otro.
    - Si no tiene doble escala aún, usa `porcentaje_comision` si es > 0, o `default_pct` (2%).
    """
    if emp is None:
        return _q2(default_pct)
    pasillo = _q2(getattr(emp, "comision_pasillo_pct", None))
    leads = _q2(getattr(emp, "comision_leads_pct", None))
    if pasillo > Decimal("0") or leads > Decimal("0"):
        es_lead = (origen_venta_norm or "").strip().upper() in ORIGENES_VENTA_LEADS
        elegido = leads if es_lead else pasillo
        if elegido > Decimal("0"):
            return elegido
    pct_gen = _q2(getattr(emp, "porcentaje_comision", None))
    if pct_gen > Decimal("0"):
        return pct_gen
    return _q2(default_pct)


def calcular_dias_prorrateo_quincena(
    fecha_inicio_q: date,
    fecha_fin_q: date,
    fecha_ingreso: date | None = None,
    fecha_egreso: date | None = None,
    dias_base_quincena: int = 15,
) -> tuple[Decimal, bool, str]:
    """Calcula los días efectivos laborados dentro de una quincena comercial de 15 días.
    Devuelve (dias_laborados, fue_prorrateado, motivo).
    """
    # Si ingresó después del cierre o egresó antes del inicio de la quincena -> 0 días
    if fecha_ingreso is not None and fecha_ingreso > fecha_fin_q:
        return Decimal("0.00"), True, "INGRESO_POSTERIOR"
    if fecha_egreso is not None and fecha_egreso < fecha_inicio_q:
        return Decimal("0.00"), True, "EGRESO_PREVIO"

    aplica_ingreso = fecha_ingreso is not None and fecha_inicio_q < fecha_ingreso <= fecha_fin_q
    aplica_egreso = fecha_egreso is not None and fecha_inicio_q <= fecha_egreso < fecha_fin_q

    if not aplica_ingreso and not aplica_egreso:
        return _q2(dias_base_quincena), False, ""

    ini_ef = fecha_ingreso if aplica_ingreso and fecha_ingreso is not None else fecha_inicio_q
    fin_ef = fecha_egreso if aplica_egreso and fecha_egreso is not None else fecha_fin_q
    if fin_ef < ini_ef:
        return Decimal("0.00"), True, "RANGO_INVALIDO"

    dias_ef = min(dias_base_quincena, (fin_ef - ini_ef).days + 1)
    if aplica_ingreso and aplica_egreso:
        motivo = "INGRESO_Y_EGRESO"
    elif aplica_ingreso:
        motivo = "INGRESO"
    else:
        motivo = "EGRESO"
    return _q2(dias_ef), True, motivo


def calcular_nomina_quincena(
    *,
    sueldo_base_mensual: Decimal | float | int,
    fecha_inicio_q: date,
    fecha_fin_q: date,
    bonos_mensuales: Decimal | float | int = Decimal("0"),
    horas_jornada_diaria: Decimal | float | int = Decimal("8.00"),
    fecha_ingreso: date | None = None,
    fecha_egreso: date | None = None,
    dias_laborados_prorrateo: Decimal | float | int | None = None,
    dias_extras: Decimal | float | int = Decimal("0"),
    factor_dia_extra: Decimal | float | int = Decimal("1.00"),
    horas_extras: Decimal | float | int = Decimal("0"),
    factor_hora_extra: Decimal | float | int = Decimal("1.50"),
    dias_no_trabajados: Decimal | float | int = Decimal("0"),
    descuento_adelantos_usd: Decimal | float | int = Decimal("0"),
    total_pagado_quincena_usd: Decimal | float | int = Decimal("0"),
    dias_base_quincena: int = 15,
) -> dict[str, Any]:
    """Función pura centralizada para el cálculo de nómina quincenal con prorrateos y novedades."""
    sueldo_mensual = _q2(sueldo_base_mensual)
    bono_mens = _q2(bonos_mensuales)
    base_total_mensual = _q2(sueldo_mensual + bono_mens)
    horas_jornada = _q2(horas_jornada_diaria)
    if horas_jornada <= Decimal("0"):
        horas_jornada = Decimal("8.00")

    salario_diario_exacto = base_total_mensual / Decimal("30")
    salario_hora_exacto = salario_diario_exacto / horas_jornada

    dias_auto, fue_prorr_auto, motivo_auto = calcular_dias_prorrateo_quincena(
        fecha_inicio_q=fecha_inicio_q,
        fecha_fin_q=fecha_fin_q,
        fecha_ingreso=fecha_ingreso,
        fecha_egreso=fecha_egreso,
        dias_base_quincena=dias_base_quincena,
    )

    if dias_laborados_prorrateo is not None:
        dias_lab = max(Decimal("0.00"), _q2(dias_laborados_prorrateo))
        fue_prorrateado = dias_lab != _q2(dias_base_quincena)
        motivo_prorrateo = motivo_auto if dias_lab == dias_auto else ("MANUAL" if fue_prorrateado else "")
    else:
        dias_lab = dias_auto
        fue_prorrateado = fue_prorr_auto
        motivo_prorrateo = motivo_auto

    d_ext = max(Decimal("0.00"), _q2(dias_extras))
    f_d_ext = max(Decimal("0.00"), _q2(factor_dia_extra))
    h_ext = max(Decimal("0.00"), _q2(horas_extras))
    f_h_ext = max(Decimal("0.00"), _q2(factor_hora_extra))
    d_faltas = max(Decimal("0.00"), _q2(dias_no_trabajados))
    desc_adelantos = max(Decimal("0.00"), _q2(descuento_adelantos_usd))
    pagado_previo = max(Decimal("0.00"), _q2(total_pagado_quincena_usd))

    monto_prorrateado = _q2(salario_diario_exacto * dias_lab)
    monto_dias_extras = _q2(d_ext * salario_diario_exacto * f_d_ext)
    monto_horas_extras = _q2(h_ext * salario_hora_exacto * f_h_ext)
    monto_descuento_faltas = _q2(d_faltas * salario_diario_exacto)

    sueldo_bruto_quincena = max(
        Decimal("0.00"),
        _q2(monto_prorrateado + monto_dias_extras + monto_horas_extras - monto_descuento_faltas),
    )
    sueldo_neto_quincena = max(
        Decimal("0.00"),
        _q2(sueldo_bruto_quincena - desc_adelantos),
    )
    faltante_sueldo = max(Decimal("0.00"), _q2(sueldo_bruto_quincena - pagado_previo))
    quincena_pagada_completa = sueldo_bruto_quincena > Decimal("0.00") and faltante_sueldo <= Decimal("0.01")

    return {
        "sueldo_base_mensual": float(sueldo_mensual),
        "bono_mensual": float(bono_mens),
        "base_total_mensual": float(base_total_mensual),
        "horas_jornada_diaria": float(horas_jornada),
        "salario_diario_usd": float(_q2(salario_diario_exacto)),
        "salario_hora_usd": float(_q4(salario_hora_exacto)),
        "dias_base_quincena": dias_base_quincena,
        "dias_laborados_auto": float(dias_auto),
        "dias_laborados_prorrateo": float(dias_lab),
        "prorrateo_automatico": fue_prorrateado,
        "prorrateo_motivo": motivo_prorrateo,
        "dias_extras": float(d_ext),
        "factor_dia_extra": float(f_d_ext),
        "horas_extras": float(h_ext),
        "factor_hora_extra": float(f_h_ext),
        "dias_no_trabajados": float(d_faltas),
        "monto_prorrateado_usd": float(monto_prorrateado),
        "monto_dias_extras_usd": float(monto_dias_extras),
        "monto_horas_extras_usd": float(monto_horas_extras),
        "monto_descuento_faltas_usd": float(monto_descuento_faltas),
        "monto_descuento_adelantos_usd": float(desc_adelantos),
        "sueldo_bruto_quincena_usd": float(sueldo_bruto_quincena),
        "sueldo_neto_quincena_usd": float(sueldo_neto_quincena),
        "total_pagado_quincena_usd": float(pagado_previo),
        "faltante_sueldo": float(faltante_sueldo),
        "quincena_pagada_completa": quincena_pagada_completa,
    }


ORIGENES_LEAD_DIGITALES: frozenset[str] = frozenset({
    "LEAD",
    "WHATSAPP",
    "INSTAGRAM",
    "TIKTOK",
    "FACEBOOK",
    "ADS",
    "ONLINE",
})


def obtener_porcentaje_comision_empleado(asesor: Any, origen_venta: str | None) -> Decimal:
    """Devuelve el porcentaje (0..100) leyendo la doble escala de la ficha del empleado.
    Si el empleado tiene configurado `comision_pasillo_pct` o `comision_leads_pct` (> 0),
    usa estrictamente la ficha; en caso contrario aplica el fallback heredado por rol.
    """
    if asesor is None:
        return Decimal("0.00")
    orig = (origen_venta or "PASILLO").strip().upper()
    es_lead = orig in ORIGENES_LEAD_DIGITALES

    pct_pasillo = _q2(getattr(asesor, "comision_pasillo_pct", 0) or 0)
    pct_leads = _q2(getattr(asesor, "comision_leads_pct", 0) or 0)
    if pct_pasillo > Decimal("0") or pct_leads > Decimal("0"):
        return pct_leads if es_lead else pct_pasillo

    rol = (getattr(asesor, "rol", "") or "").upper()
    if es_lead:
        return Decimal("8.00")
    if rol in ("ENCARGADO_TIENDA", "ENCARGADO", "LIDER", "LIDER_VENTAS", "LIDER_COMERCIAL"):
        return Decimal("5.00")
    if rol == "ASESORA":
        return Decimal("1.00")
    return Decimal("0.00")
