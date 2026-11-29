from __future__ import annotations

import re
import unicodedata
from typing import Iterable

from sqlalchemy.orm import Session

from app.modelos import CatalogoArticulo

PALABRAS_CONECTORAS: frozenset[str] = frozenset(
    {
        "DE",
        "DEL",
        "LA",
        "EL",
        "LOS",
        "LAS",
        "PARA",
        "CON",
        "EN",
        "Y",
        "UN",
        "UNA",
        "POR",
    }
)

# Mapa de palabras/categorías completas a prefijos cortos estandarizados
MAPA_PREFIJOS_CATEGORIA: dict[str, str] = {
    "RAM": "RAM",
    "MEMORIA": "RAM",
    "MEMORIAS": "RAM",
    "SSD": "SSD",
    "HDD": "HDD",
    "DISCO": "SSD",
    "DISCOS": "SSD",
    "ALMACENAMIENTO": "SSD",
    "CARG": "CARG",
    "CARGADOR": "CARG",
    "CARGADORES": "CARG",
    "BAT": "BAT",
    "BATERIA": "BAT",
    "BATERIAS": "BAT",
    "ACC": "ACC",
    "ACCESORIO": "ACC",
    "ACCESORIOS": "ACC",
    "REP": "REP",
    "REPUESTO": "REP",
    "REPUESTOS": "REP",
    "PANT": "PANT",
    "PANTALLA": "PANT",
    "PANTALLAS": "PANT",
    "TEC": "TEC",
    "TECLADO": "TEC",
    "TECLADOS": "TEC",
    "CABLE": "CABLE",
    "CABLES": "CABLE",
    "MOUSE": "MOUSE",
    "FUNDA": "FUNDA",
    "FUNDAS": "FUNDA",
}

# Sinónimos iniciales que se pueden omitir si el prefijo ya los representa
SINONIMOS_POR_PREFIJO: dict[str, frozenset[str]] = {
    "RAM": frozenset({"RAM", "MEMORIA", "MEMORIAS"}),
    "SSD": frozenset({"SSD", "DISCO", "DISCOS"}),
    "HDD": frozenset({"HDD", "DISCO", "DISCOS"}),
    "CARG": frozenset({"CARG", "CARGADOR", "CARGADORES"}),
    "BAT": frozenset({"BAT", "BATERIA", "BATERIAS"}),
    "ACC": frozenset({"ACC", "ACCESORIO", "ACCESORIOS"}),
    "REP": frozenset({"REP", "REPUESTO", "REPUESTOS"}),
    "PANT": frozenset({"PANT", "PANTALLA", "PANTALLAS"}),
    "TEC": frozenset({"TEC", "TECLADO", "TECLADOS"}),
}

CATEGORIAS_GENERICAS: frozenset[str] = frozenset(
    {"GENERAL", "COMPONENTE", "COMPONENTES", "OTRO", "OTROS", "SIN"}
)


def _limpiar_ascii_tokens(texto: str) -> list[str]:
    sin_tildes = "".join(
        ch for ch in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(ch)
    )
    mayus = sin_tildes.upper()
    solo_alfanum = re.sub(r"[^A-Z0-9]+", " ", mayus).strip()
    if not solo_alfanum:
        return []
    return [tok for tok in solo_alfanum.split() if tok and tok not in PALABRAS_CONECTORAS]


def _normalizar_prefijo_categoria(categoria: str | None) -> str | None:
    if not categoria or not categoria.strip():
        return None
    tokens = _limpiar_ascii_tokens(categoria)
    if not tokens:
        return None
    for tok in tokens:
        if tok in MAPA_PREFIJOS_CATEGORIA:
            return MAPA_PREFIJOS_CATEGORIA[tok]
    primero = tokens[0]
    if primero in CATEGORIAS_GENERICAS:
        return None
    return primero[:6]


def construir_sku_base(
    descripcion: str,
    categoria: str | None = None,
    max_longitud: int = 28,
) -> str:
    """
    Construye el SKU base limpio (MAYÚSCULAS, sin tildes, sin símbolos ni conectores)
    a partir de la descripción y una categoría opcional.
    """
    tokens = _limpiar_ascii_tokens(descripcion)
    prefijo = _normalizar_prefijo_categoria(categoria)

    # Si no se pasó categoría explícita, inferir prefijo corto si la descripción inicia con una palabra clave
    if prefijo is None and tokens:
        primero = tokens[0]
        if primero in MAPA_PREFIJOS_CATEGORIA:
            prefijo = MAPA_PREFIJOS_CATEGORIA[primero]

    if prefijo:
        sinonimos = SINONIMOS_POR_PREFIJO.get(prefijo, frozenset({prefijo}))
        while tokens and tokens[0] in sinonimos:
            tokens.pop(0)
        tokens_finales = [prefijo, *tokens]
    else:
        tokens_finales = tokens

    if not tokens_finales:
        return "ITEM"

    base = "-".join(tokens_finales)
    base = re.sub(r"-{2,}", "-", base).strip("-")

    if len(base) > max_longitud:
        # Cortar limpiamente sin dejar guion al final
        recortado = base[:max_longitud].rstrip("-")
        base = recortado or base[:max_longitud]

    return base or "ITEM"


def generar_sku_desde_descripcion(
    db: Session | None,
    descripcion: str,
    categoria: str | None = None,
    reservados: Iterable[str] | None = None,
    max_longitud_base: int = 28,
) -> str:
    """
    Genera un SKU limpio y único garantizado consultando `catalogo_articulos` (y cualquier
    conjunto `reservados` en curso durante cargas masivas).
    Si el SKU base ya existe, agrega sufijos correlativos `-02`, `-03`, etc.
    """
    base = construir_sku_base(descripcion, categoria=categoria, max_longitud=max_longitud_base)

    existentes: set[str] = {str(r).strip().upper() for r in (reservados or []) if r}
    if db is not None:
        filas = (
            db.query(CatalogoArticulo.sku)
            .filter(
                (CatalogoArticulo.sku == base) | (CatalogoArticulo.sku.like(f"{base}-%"))
            )
            .all()
        )
        for (sku_existente,) in filas:
            if sku_existente:
                existentes.add(sku_existente.strip().upper())

    if base not in existentes:
        return base

    correlativo = 2
    while True:
        candidato = f"{base}-{correlativo:02d}"
        if candidato not in existentes:
            return candidato
        correlativo += 1
