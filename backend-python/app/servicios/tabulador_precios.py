from __future__ import annotations

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from sqlalchemy.orm import Session

from app.modelos_logistica import Equipo
from app.modelos_tabulador import TabuladorPrecioAdicional, TabuladorPrecioCpu

FAMILIAS_PANTALLA_BASE = {"CELERON_PENTIUM", "ATHLON_A_SERIES"}
GENERACIONES_DDR3_INTEL = {"3ra", "4ta", "5ta"}

# Semilla definitiva del Tabulador 2026 (Intel + AMD Ryzen/Athlon · base 8GB RAM · 128GB SSD · 14")
SEMILLA_TABULADOR_CPU_2026: list[tuple[str, str, str, str, str | None, str | None, str]] = [
    # Intel Celeron / Pentium
    ("INTEL", "CELERON_PENTIUM", '13"', '13"', None, 'Yoga 11e / Celeron 13"', "140.00"),
    ("INTEL", "CELERON_PENTIUM", '14"', '14"', None, 'Celeron / Pentium 14"', "150.00"),
    ("INTEL", "CELERON_PENTIUM", '15.6"', '15.6"', None, 'Celeron / Pentium 15.6"', "160.00"),
    # Intel Core i3 (14")
    ("INTEL", "CORE_I3", "3ra", '14"', None, "i3-3xxx", "140.00"),
    ("INTEL", "CORE_I3", "4ta", '14"', None, "i3-4xxx", "140.00"),
    ("INTEL", "CORE_I3", "5ta", '14"', None, "i3-5xxx", "150.00"),
    ("INTEL", "CORE_I3", "6ta", '14"', None, "i3-6xxx", "160.00"),
    ("INTEL", "CORE_I3", "7ma", '14"', None, "i3-7xxx", "170.00"),
    ("INTEL", "CORE_I3", "8va", '14"', None, "i3-8xxx", "190.00"),
    ("INTEL", "CORE_I3", "9na", '14"', None, "i3-9xxx", "250.00"),
    ("INTEL", "CORE_I3", "10ma", '14"', None, "i3-10xxx", "260.00"),
    ("INTEL", "CORE_I3", "11va", '14"', None, "i3-11xxx", "270.00"),
    ("INTEL", "CORE_I3", "12va", '14"', None, "i3-12xxx", "280.00"),
    ("INTEL", "CORE_I3", "13va", '14"', None, "i3-13xxx", "330.00"),
    # Intel Core i5 (14")
    ("INTEL", "CORE_I5", "3ra", '14"', None, "i5-3xxx", "130.00"),
    ("INTEL", "CORE_I5", "4ta", '14"', None, "i5-4xxx", "140.00"),
    ("INTEL", "CORE_I5", "5ta", '14"', None, "i5-5xxx", "170.00"),
    ("INTEL", "CORE_I5", "6ta", '14"', None, "i5-6xxx", "190.00"),
    ("INTEL", "CORE_I5", "7ma", '14"', None, "i5-7xxx", "210.00"),
    ("INTEL", "CORE_I5", "8va", '14"', None, "i5-8xxx", "220.00"),
    ("INTEL", "CORE_I5", "9na", '14"', None, "i5-9xxx", "260.00"),
    ("INTEL", "CORE_I5", "10ma", '14"', None, "i5-10xxx", "280.00"),
    ("INTEL", "CORE_I5", "11va", '14"', None, "i5-11xxx", "320.00"),
    ("INTEL", "CORE_I5", "12va", '14"', None, "i5-12xxx", "340.00"),
    ("INTEL", "CORE_I5", "13va", '14"', None, "i5-13xxx", "350.00"),
    # Intel Core i7 (14")
    ("INTEL", "CORE_I7", "3ra", '14"', None, "i7-3xxx", "170.00"),
    ("INTEL", "CORE_I7", "4ta", '14"', None, "i7-4xxx", "180.00"),
    ("INTEL", "CORE_I7", "5ta", '14"', None, "i7-5xxx", "210.00"),
    ("INTEL", "CORE_I7", "6ta", '14"', None, "i7-6xxx", "220.00"),
    ("INTEL", "CORE_I7", "7ma", '14"', None, "i7-7xxx", "260.00"),
    ("INTEL", "CORE_I7", "8va", '14"', None, "i7-8xxx", "280.00"),
    ("INTEL", "CORE_I7", "9na", '14"', None, "i7-9xxx", "310.00"),
    ("INTEL", "CORE_I7", "10ma", '14"', None, "i7-10xxx", "340.00"),
    ("INTEL", "CORE_I7", "11va", '14"', None, "i7-11xxx", "350.00"),
    ("INTEL", "CORE_I7", "12va", '14"', None, "i7-12xxx", "370.00"),
    ("INTEL", "CORE_I7", "13va", '14"', None, "i7-13xxx", "380.00"),
    # AMD Athlon / A-Series
    ("AMD", "ATHLON_A_SERIES", '13"', '13"', 'Celeron / Pentium 13"', 'Athlon / A-Series 13"', "140.00"),
    ("AMD", "ATHLON_A_SERIES", '14"', '14"', 'Celeron / Pentium 14"', 'Athlon / A-Series 14"', "150.00"),
    ("AMD", "ATHLON_A_SERIES", '15.6"', '15.6"', 'Celeron / Pentium 15.6"', 'Athlon / A-Series 15.6"', "160.00"),
    # AMD Ryzen 3 (14")
    ("AMD", "RYZEN_3", "2000", '14"', "Core i3 8va", "Ryzen 3 2200U / 2300U", "190.00"),
    ("AMD", "RYZEN_3", "3000", '14"', "Core i3 9na", "Ryzen 3 3200U / 3250U", "250.00"),
    ("AMD", "RYZEN_3", "4000", '14"', "Core i3 10ma", "Ryzen 3 4300U", "260.00"),
    ("AMD", "RYZEN_3", "5000", '14"', "Core i3 11va", "Ryzen 3 5300U / 5425U", "270.00"),
    ("AMD", "RYZEN_3", "6000/7020", '14"', "Core i3 12va", "Ryzen 3 7320U / Serie 6000", "280.00"),
    ("AMD", "RYZEN_3", "7000", '14"', "Core i3 13va", "Ryzen 3 7330U / 7335U", "330.00"),
    # AMD Ryzen 5 (14")
    ("AMD", "RYZEN_5", "2000", '14"', "Core i5 8va", "Ryzen 5 2500U", "220.00"),
    ("AMD", "RYZEN_5", "3000", '14"', "Core i5 9na", "Ryzen 5 3500U / PRO 3500U (T495)", "260.00"),
    ("AMD", "RYZEN_5", "4000", '14"', "Core i5 10ma", "Ryzen 5 4500U / 4600H", "280.00"),
    ("AMD", "RYZEN_5", "5000", '14"', "Core i5 11va", "Ryzen 5 5500U / 5600H", "320.00"),
    ("AMD", "RYZEN_5", "6000", '14"', "Core i5 12va", "Ryzen 5 6600U / 6600H", "340.00"),
    ("AMD", "RYZEN_5", "7000", '14"', "Core i5 13va", "Ryzen 5 7530U / 7535HS", "350.00"),
    # AMD Ryzen 7 (14")
    ("AMD", "RYZEN_7", "2000", '14"', "Core i7 8va", "Ryzen 7 2700U", "280.00"),
    ("AMD", "RYZEN_7", "3000", '14"', "Core i7 9na", "Ryzen 7 3700U", "310.00"),
    ("AMD", "RYZEN_7", "4000", '14"', "Core i7 10ma", "Ryzen 7 4700U / 4800H", "340.00"),
    ("AMD", "RYZEN_7", "5000", '14"', "Core i7 11va", "Ryzen 7 5700U / 5800H", "350.00"),
    ("AMD", "RYZEN_7", "6000", '14"', "Core i7 12va", "Ryzen 7 6800U / 6800H", "370.00"),
    ("AMD", "RYZEN_7", "7000", '14"', "Core i7 13va", "Ryzen 7 7730U / 7840HS", "380.00"),
]


def _q2(valor: Decimal | float | int | str) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def asegurar_semilla_tabulador(bd: Session) -> None:
    """Siembra de forma 100% idempotente el Tabulador 2026 (CPU + Adicionales) sin sobrescribir ediciones."""
    existentes = {
        (r.marca_cpu, r.familia, r.generacion_serie, r.pantalla_base)
        for r in bd.query(TabuladorPrecioCpu).all()
    }
    cambios = False
    for marca, fam, gen, pant, eq_intel, ej, precio in SEMILLA_TABULADOR_CPU_2026:
        clave = (marca, fam, gen, pant)
        if clave not in existentes:
            bd.add(
                TabuladorPrecioCpu(
                    marca_cpu=marca,
                    familia=fam,
                    generacion_serie=gen,
                    pantalla_base=pant,
                    equivalente_intel=eq_intel,
                    ejemplos=ej,
                    precio_base_usd=Decimal(precio),
                    activo=True,
                )
            )
            cambios = True

    adic = bd.query(TabuladorPrecioAdicional).first()
    if adic is None:
        bd.add(TabuladorPrecioAdicional())
        cambios = True

    if cambios:
        bd.commit()


def obtener_adicionales(bd: Session) -> TabuladorPrecioAdicional:
    adic = bd.query(TabuladorPrecioAdicional).first()
    if adic is None:
        asegurar_semilla_tabulador(bd)
        adic = bd.query(TabuladorPrecioAdicional).first()
    assert adic is not None
    return adic


def detectar_serie_h(procesador_texto: str | None) -> bool:
    """Detecta automáticamente procesadores de alto rendimiento terminados en H, HQ o HK (ej. i7-10750H, Ryzen 5 5600H)."""
    if not procesador_texto:
        return False
    return bool(re.search(r"\d{3,5}\s*(?:HQ|HK|H)\b", procesador_texto.strip(), flags=re.IGNORECASE))


def normalizar_pantalla(pantalla: str | None) -> str:
    txt = (pantalla or '14"').strip().replace("''", '"').replace("”", '"').replace(" ", "")
    if not txt:
        return '14"'
    if txt in ("12.5", '12.5"', "12,5", '12,5"'):
        return '12.5"'
    if txt in ("13", '13"', "13.3", '13.3"'):
        return '13"'
    if txt in ("14", '14"'):
        return '14"'
    if txt in ("15", "15.5", '15.5"', "15.6", '15.6"', "15,5", '15,5"', "15,6", '15,6"'):
        return '15.6"'
    if txt in ("17", "17.3", '17.3"', "17,3", '17,3"'):
        return '17.3"'
    return txt if txt.endswith('"') else f'{txt}"'


def calcular_precio_tabulador(
    bd: Session,
    *,
    marca_cpu: str,
    familia_cpu: str,
    generacion_cpu: str,
    ram_gb: int = 8,
    tipo_ram: str | None = None,
    ssd_gb: int = 128,
    pantalla_pulgadas: str = '14"',
    es_serie_h: bool = False,
    es_tactil: bool = False,
    tiene_grafica_dedicada: bool = False,
    procesador_texto: str | None = None,
) -> dict[str, Any]:
    """
    Calcula el precio oficial del Tabulador 2026 con desglose completo.
    Fórmula:
      precio_base_cpu
      + adicional_ssd
      + max(0, (ram_gb - 8) / 8) * tarifa_bloque_8gb
      + adicional_pantalla (0 si la familia ya cotiza por pantalla base 13"/14"/15.6")
      + (procesador_serie_h if es_serie_h else 0)
      + (pantalla_tactil if es_tactil else 0)
      + (grafica_dedicada if tiene_grafica_dedicada else 0)
    """
    asegurar_semilla_tabulador(bd)
    adic = obtener_adicionales(bd)

    marca_norm = (marca_cpu or "").strip().upper()
    fam_norm = (familia_cpu or "").strip().upper()
    gen_norm = (generacion_cpu or "").strip()
    pant_norm = normalizar_pantalla(pantalla_pulgadas)

    # Detección automática de Serie H si viene texto del procesador
    serie_h_efectiva = bool(es_serie_h) or detectar_serie_h(procesador_texto)

    # Buscar fila en tabulador_precios_cpu
    q = bd.query(TabuladorPrecioCpu).filter(
        TabuladorPrecioCpu.marca_cpu == marca_norm,
        TabuladorPrecioCpu.familia == fam_norm,
        TabuladorPrecioCpu.activo.is_(True),
    )
    if fam_norm in FAMILIAS_PANTALLA_BASE:
        pant_lookup = pant_norm if pant_norm in ('13"', '14"', '15.6"') else '14"'
        fila_cpu = q.filter(TabuladorPrecioCpu.pantalla_base == pant_lookup).first()
        if fila_cpu is None and gen_norm:
            fila_cpu = q.filter(TabuladorPrecioCpu.generacion_serie == gen_norm).first()
    else:
        fila_cpu = q.filter(TabuladorPrecioCpu.generacion_serie == gen_norm).first()

    if fila_cpu is None:
        return {
            "encontrado": False,
            "precio_tabulador_usd": None,
            "es_serie_h": serie_h_efectiva,
            "desglose": {},
            "mensaje": f"No se encontró tarifa base para {marca_norm} {fam_norm} {gen_norm or pant_norm}.",
        }

    precio_base = _q2(fila_cpu.precio_base_usd)

    # 1. Adicional SSD
    ssd_val = int(ssd_gb or 128)
    if ssd_val <= 128:
        adicional_ssd = _q2(adic.ssd_128)
    elif ssd_val <= 256:
        adicional_ssd = _q2(adic.ssd_256)
    elif ssd_val <= 512:
        adicional_ssd = _q2(adic.ssd_480_512)
    else:
        adicional_ssd = _q2(adic.ssd_1tb)

    # 2. Adicional RAM por bloques de 8GB sobre base 8GB
    tipo_ram_efectivo = (tipo_ram or "").strip().upper()
    if tipo_ram_efectivo not in ("DDR3", "DDR4"):
        tipo_ram_efectivo = (
            "DDR3"
            if (marca_norm == "INTEL" and gen_norm in GENERACIONES_DDR3_INTEL)
            else "DDR4"
        )
    tarifa_ram = _q2(adic.ram_bloque_8gb_ddr3 if tipo_ram_efectivo == "DDR3" else adic.ram_bloque_8gb_ddr4)
    ram_val = max(0, int(ram_gb or 8))
    bloques_extra = max(Decimal("0"), Decimal(ram_val - 8) / Decimal("8"))
    adicional_ram = _q2(bloques_extra * tarifa_ram)

    # 3. Adicional Pantalla (evitar doble cobro si familia ya incluye 13"/14"/15.6")
    if fam_norm in FAMILIAS_PANTALLA_BASE and pant_norm in ('13"', '14"', '15.6"'):
        adicional_pantalla = Decimal("0.00")
    elif pant_norm == '12.5"':
        adicional_pantalla = _q2(adic.pantalla_12_5)
    elif pant_norm == '13"':
        adicional_pantalla = _q2(adic.pantalla_13)
    elif pant_norm == '14"':
        adicional_pantalla = _q2(adic.pantalla_14)
    elif pant_norm == '15.6"':
        adicional_pantalla = _q2(adic.pantalla_15_6)
    elif pant_norm == '17.3"':
        adicional_pantalla = _q2(adic.pantalla_17_3)
    else:
        adicional_pantalla = Decimal("0.00")

    # 4. Acumulables: Serie H, Táctil, Gráfica Dedicada
    adicional_serie_h = _q2(adic.procesador_serie_h) if serie_h_efectiva else Decimal("0.00")
    adicional_tactil = _q2(adic.pantalla_tactil) if es_tactil else Decimal("0.00")
    adicional_grafica = _q2(adic.grafica_dedicada) if tiene_grafica_dedicada else Decimal("0.00")

    total = _q2(
        precio_base
        + adicional_ssd
        + adicional_ram
        + adicional_pantalla
        + adicional_serie_h
        + adicional_tactil
        + adicional_grafica
    )

    return {
        "encontrado": True,
        "cpu_id": fila_cpu.id,
        "marca_cpu": marca_norm,
        "familia_cpu": fam_norm,
        "generacion_cpu": fila_cpu.generacion_serie,
        "tipo_ram": tipo_ram_efectivo,
        "pantalla_pulgadas": pant_norm,
        "es_serie_h": serie_h_efectiva,
        "precio_tabulador_usd": float(total),
        "desglose": {
            "precio_base_cpu": float(precio_base),
            "adicional_ssd": float(adicional_ssd),
            "adicional_ram": float(adicional_ram),
            "adicional_pantalla": float(adicional_pantalla),
            "adicional_serie_h": float(adicional_serie_h),
            "adicional_tactil": float(adicional_tactil),
            "adicional_grafica": float(adicional_grafica),
        },
    }


def evaluar_alerta_margen(
    precio_venta_usd: Decimal | float | None,
    costo_total_usd: Decimal | float | None,
    umbral_alerta_margen_pct: Decimal | float = Decimal("15.00"),
) -> tuple[str | None, bool, float | None]:
    """
    Evalúa la alerta pasiva de costo/margen (NUNCA bloquea).
    Devuelve (tipo_alerta: 'BAJO_COSTO'|'MARGEN_BAJO'|None, alerta_activa: bool, margen_pct: float|None).
    """
    pv = _q2(precio_venta_usd or 0)
    ct = _q2(costo_total_usd or 0)
    umbral = _q2(umbral_alerta_margen_pct or 15)
    if pv <= 0 or ct <= 0:
        return None, False, None
    margen_pct = float(((pv - ct) / pv * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    if pv <= ct:
        return "BAJO_COSTO", True, margen_pct
    if Decimal(str(margen_pct)) < umbral:
        return "MARGEN_BAJO", True, margen_pct
    return None, False, margen_pct


def calcular_costo_total_equipo(equipo: Equipo) -> Decimal:
    """Calcula el costo total real del equipo (compra + flete + taller; costo_taller_usd ya incluye preparación)."""
    suma = _q2(
        Decimal(equipo.costo_compra_usd or 0)
        + Decimal(equipo.costo_flete_usd or 0)
        + Decimal(equipo.costo_taller_usd or 0)
    )
    if suma > 0:
        return suma
    return _q2(equipo.costo_final_usd or 0)


def inferir_y_poblar_specs_tabulador(
    equipo: Equipo,
    procesador: str | None = None,
    ram_texto: str | None = None,
    disco_texto: str | None = None,
    sobrescribir: bool = False,
) -> bool:
    """Infiere marca_cpu, familia_cpu, generacion_cpu, es_serie_h, ram_gb, ssd_gb y pantalla desde texto real de hardware."""
    import re as _re

    modelo = (equipo.modelo or "").strip()
    cfg = (equipo.configuracion or "").strip()
    proc_src = " ".join(x for x in [procesador or "", cfg, modelo] if x).strip()
    ram_src = " ".join(x for x in [ram_texto or "", getattr(equipo, "ram_detectada", "") or "", cfg] if x).strip()
    disco_src = " ".join(x for x in [disco_texto or "", getattr(equipo, "disco_detectado", "") or "", cfg] if x).strip()
    gpu_src = (getattr(equipo, "gpu_video", "") or "").strip()

    if not proc_src:
        return False

    marca: str | None = None
    familia: str | None = None
    generacion: str | None = None
    es_h = False

    gen_map_intel = {
        3: "3ra", 4: "4ta", 5: "5ta", 6: "6ta", 7: "7ma", 8: "8va",
        9: "9na", 10: "10ma", 11: "11va", 12: "12va", 13: "13va",
    }

    # 1. Intel Core i3/i5/i7 (ej: i5-7300U, i5-10400H, i7-1165G7, i7 6th)
    m_intel = _re.search(r"\bi([357])\s*[- ]\s*(\d{4,5})([a-z]{0,2})\b", proc_src, _re.IGNORECASE)
    if m_intel:
        marca = "INTEL"
        familia = f"CORE_I{m_intel.group(1)}"
        num_str = m_intel.group(2)
        suf = (m_intel.group(3) or "").upper()
        gen_num = int(num_str[:2]) if len(num_str) == 5 else int(num_str[0])
        generacion = gen_map_intel.get(gen_num)
        es_h = suf in ("H", "HQ", "HK", "HX")
    else:
        m_intel_gen = _re.search(r"\bi([357])\s+(\d{1,2})(?:th|ra|ta|ma|va|na)?\b", proc_src, _re.IGNORECASE)
        if m_intel_gen:
            marca = "INTEL"
            familia = f"CORE_I{m_intel_gen.group(1)}"
            generacion = gen_map_intel.get(int(m_intel_gen.group(2)))

    # 2. AMD Ryzen 3/5/7 (ej: Ryzen 3 3200U, Ryzen 5 5600H)
    if not marca:
        m_ryzen = _re.search(r"ryzen\s*([357])\s*(?:pro\s*)?(\d{4})([a-z]{0,2})\b", proc_src, _re.IGNORECASE)
        if m_ryzen:
            marca = "AMD"
            familia = f"RYZEN_{m_ryzen.group(1)}"
            serie_num = int(m_ryzen.group(2))
            suf = (m_ryzen.group(3) or "").upper()
            miles = (serie_num // 1000) * 1000
            if familia == "RYZEN_3" and serie_num in (7020, 7320, 7520):
                generacion = "Serie 6000/7020"
            elif 2000 <= miles <= 7000:
                generacion = f"Serie {miles}"
            es_h = suf in ("H", "HS", "HX")

    # 3. Intel Celeron / Pentium o AMD Athlon
    if not marca:
        if _re.search(r"\b(celeron|pentium|n4\d{3}|n3\d{3}|n5\d{3})\b", proc_src, _re.IGNORECASE):
            marca = "INTEL"
            familia = "CELERON_PENTIUM"
        elif _re.search(r"\b(athlon|a4-|a6-|a8-|a9-|a10-|a12-)\b", proc_src, _re.IGNORECASE):
            marca = "AMD"
            familia = "ATHLON_A"

    if not marca or not familia:
        return False

    # Pantalla
    pant = '14"'
    mod_low = f"{modelo} {cfg}".lower()
    if any(k in mod_low for k in ('17.3"', "17.3", "7710", "7720", "7730", "7740", "7750")):
        pant = '17.3"'
    elif any(k in mod_low for k in ('15.6"', "15.6", '15.5"', "precision 35", "latitude 55", "3551", "3510", "5580", "5590", "5500", "5510", "5520")):
        pant = '15.6"'
    elif any(k in mod_low for k in ('13"', '13.3"', "11e", "yoga 11e", "x390", "x395", "l380", "l390")):
        pant = '13"'
    elif any(k in mod_low for k in ('12.5"', "x260", "x270", "x280")):
        pant = '12.5"'

    if familia in FAMILIAS_PANTALLA_BASE and not generacion:
        generacion = pant if pant in ('13"', '14"', '15.6"') else '14"'

    if not generacion:
        return False

    # RAM GB (priorizar "(X GB Total)" si viene de script de carga masiva)
    ram_gb: int | None = None
    m_ram_tot = _re.search(r"\((\d+)\s*GB\s*Total\)", ram_src, _re.IGNORECASE)
    if m_ram_tot:
        ram_gb = int(m_ram_tot.group(1))
    else:
        m_ram = _re.search(r"\b(4|8|12|16|24|32|64)\s*GB(?:\s*(?:RAM|DDR\d))?\b", ram_src, _re.IGNORECASE)
        if m_ram:
            ram_gb = int(m_ram.group(1))

    # SSD GB (ignorar USB pendrive de diagnóstico "VendorCo ProductCode USB Device")
    disco_limpio = _re.sub(r"[^|/,]*USB[^|/,]*", "", disco_src, flags=_re.IGNORECASE)
    ssd_gb: int | None = None
    if _re.search(r"\b(1\s*TB|1000\s*GB|1024\s*GB|953\s*GB|931\s*GB)\b", disco_limpio, _re.IGNORECASE):
        ssd_gb = 1000
    elif _re.search(r"\b(512\s*GB|500\s*GB|480\s*GB|476\s*GB|477\s*GB)\b", disco_limpio, _re.IGNORECASE):
        ssd_gb = 512
    elif _re.search(r"\b(256\s*GB|240\s*GB|238\s*GB|239\s*GB)\b", disco_limpio, _re.IGNORECASE):
        ssd_gb = 256
    elif _re.search(r"\b(128\s*GB|120\s*GB|119\s*GB|118\s*GB)\b", disco_limpio, _re.IGNORECASE):
        ssd_gb = 128

    tiene_gpu = bool(_re.search(r"\b(nvidia|geforce|quadro|gtx|rtx|mx\d{3}|radeon\s+pro|rx\s*\d{3,4})\b", gpu_src, _re.IGNORECASE))

    if sobrescribir or not equipo.marca_cpu:
        equipo.marca_cpu = marca
    if sobrescribir or not equipo.familia_cpu:
        equipo.familia_cpu = familia
    if sobrescribir or not equipo.generacion_cpu:
        equipo.generacion_cpu = generacion
    if es_h:
        equipo.es_serie_h = True
    if ram_gb is not None and (sobrescribir or not equipo.ram_gb):
        equipo.ram_gb = ram_gb
    if ssd_gb is not None and (sobrescribir or not equipo.ssd_gb):
        equipo.ssd_gb = ssd_gb
    if sobrescribir or not equipo.pantalla_pulgadas:
        equipo.pantalla_pulgadas = pant
    if tiene_gpu:
        equipo.tiene_grafica_dedicada = True
    return True


def aplicar_tabulador_a_equipo(bd: Session, equipo: Equipo) -> dict[str, Any]:
    """
    Recalcula `precio_tabulador_usd` para el equipo usando sus specs estructuradas:
    - Si faltan specs estructuradas, intenta inferirlas automáticamente desde `configuracion`/`ram_detectada`/`disco_detectado`.
    - Si `precio_personalizado == False`, asigna automáticamente `precio_promo_usd = precio_tabulador_usd`.
    - Si `precio_personalizado == True`, conserva el precio manual y solo actualiza `precio_tabulador_usd`.
    - Evalúa siempre la alerta pasiva `alerta_margen_bajo` sin bloquear.
    """
    adic = obtener_adicionales(bd)
    res_calc: dict[str, Any] = {"encontrado": False, "precio_tabulador_usd": None, "desglose": {}}

    if not (equipo.marca_cpu and equipo.familia_cpu):
        inferir_y_poblar_specs_tabulador(equipo)

    if equipo.marca_cpu and equipo.familia_cpu and (
        equipo.generacion_cpu or equipo.familia_cpu in FAMILIAS_PANTALLA_BASE
    ):
        proc_txt = getattr(equipo, "procesador", None) or getattr(equipo, "configuracion", None)
        res_calc = calcular_precio_tabulador(
            bd,
            marca_cpu=equipo.marca_cpu,
            familia_cpu=equipo.familia_cpu,
            generacion_cpu=equipo.generacion_cpu or equipo.pantalla_pulgadas or '14"',
            ram_gb=int(equipo.ram_gb or 8),
            tipo_ram=equipo.tipo_ram or None,
            ssd_gb=int(equipo.ssd_gb or 128),
            pantalla_pulgadas=equipo.pantalla_pulgadas or '14"',
            es_serie_h=bool(equipo.es_serie_h),
            es_tactil=bool(equipo.es_tactil),
            tiene_grafica_dedicada=bool(equipo.tiene_grafica_dedicada),
            procesador_texto=proc_txt,
        )
        if res_calc["encontrado"] and res_calc["precio_tabulador_usd"] is not None:
            equipo.es_serie_h = bool(res_calc["es_serie_h"])
            equipo.tipo_ram = str(res_calc["tipo_ram"])
            equipo.pantalla_pulgadas = str(res_calc["pantalla_pulgadas"])
            equipo.precio_tabulador_usd = _q2(res_calc["precio_tabulador_usd"])
            if not bool(equipo.precio_personalizado):
                equipo.precio_promo_usd = equipo.precio_tabulador_usd

    costo_total = calcular_costo_total_equipo(equipo)
    tipo_alerta, alerta_activa, margen_pct = evaluar_alerta_margen(
        equipo.precio_promo_usd,
        costo_total,
        adic.umbral_alerta_margen_pct,
    )
    equipo.alerta_margen_bajo = alerta_activa
    res_calc["tipo_alerta_margen"] = tipo_alerta
    res_calc["alerta_margen_bajo"] = alerta_activa
    res_calc["margen_bruto_pct"] = margen_pct
    res_calc["costo_total_usd"] = float(costo_total)
    return res_calc
