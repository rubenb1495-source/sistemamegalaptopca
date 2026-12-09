from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

_RAIZ_BACKEND = Path(__file__).resolve().parent.parent
if str(_RAIZ_BACKEND) not in sys.path:
    sys.path.insert(0, str(_RAIZ_BACKEND))

from sqlalchemy.orm import Session

from app.modelos import Sucursal
from app.modelos_finanzas import (
    InstrumentoFinanciero,
    MonedaInstrumento,
    TipoPrecioInstrumento,
)


# Renombres seguros desde nombres anteriores -> nombres oficiales MegaLaptop C.A. (sin borrar historial)
RENOMBRES_INSTRUMENTOS: dict[str, str] = {
    "Binance (USDT)": "Binance",
}

# Mapeo oficial de alias de la hoja `MegaLaptop Sistema Administrativo` -> nombres de compatibilidad
# utilizados por POS, Cashea y Cierres Diarios.
ALIAS_HOJA_INSTRUMENTOS: dict[str, str] = {
    "Cashea por liquidar": "Cashea · financiado",
    "Equipo en parte de pago": "Equipo como parte de pago",
    "Cuentas Por Cobrar": "Cuenta por cobrar",
}

_ALIAS_HOJA_NORMALIZADO: dict[str, str] = {
    " ".join(k.strip().lower().split()): v for k, v in ALIAS_HOJA_INSTRUMENTOS.items()
}


def resolver_nombre_instrumento_hoja(nombre_hoja: str) -> str:
    """
    Resuelve un nombre proveniente de la hoja `MegaLaptop Sistema Administrativo`
    hacia el nombre canónico en `instrumentos_financieros` (mapeando automáticamente
    los 3 alias de compatibilidad con POS, Cashea y Cierres Diarios).
    """
    limpio = " ".join((nombre_hoja or "").strip().split())
    if not limpio:
        return limpio
    return _ALIAS_HOJA_NORMALIZADO.get(limpio.lower(), limpio)


# ==============================================================================
# CATÁLOGO OFICIAL DE 20 INSTRUMENTOS FINANCIEROS — MEGALAPTOP C.A.
# Todos con saldo_inicial = 0.00.
# Estructura:
#   (nombre, moneda, tipo_precio, req_verif, liq_bs, tipo_instrumento, cuenta_contable, sede_nombre)
# ==============================================================================
INSTRUMENTOS_INICIALES: list[
    tuple[str, str, str, bool, bool, str, str, str | None]
] = [
    # 1. Efectivo (Caja principal — por sede y administración)
    (
        "Efectivo divisas Free Market",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        False,
        False,
        "Efectivo",
        "Caja principal",
        "MegaLaptop Free Market",
    ),
    (
        "Efectivo bolívares Free Market",
        MonedaInstrumento.BS.value,
        TipoPrecioInstrumento.REGULAR.value,
        False,
        True,
        "Efectivo",
        "Caja principal",
        "MegaLaptop Free Market",
    ),
    (
        "Efectivo divisas Gran Bazar",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        False,
        False,
        "Efectivo",
        "Caja principal",
        "MegaLaptop Gran Bazar",
    ),
    (
        "Efectivo bolívares Gran Bazar",
        MonedaInstrumento.BS.value,
        TipoPrecioInstrumento.REGULAR.value,
        False,
        True,
        "Efectivo",
        "Caja principal",
        "MegaLaptop Gran Bazar",
    ),
    (
        "Efectivo divisas Administración",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        False,
        False,
        "Efectivo",
        "Caja principal",
        None,
    ),
    (
        "Efectivo bolívares Administración",
        MonedaInstrumento.BS.value,
        TipoPrecioInstrumento.REGULAR.value,
        False,
        True,
        "Efectivo",
        "Caja principal",
        None,
    ),
    (
        "Caja Chica MegaLaptop Free Market",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        False,
        False,
        "Efectivo",
        "Caja chica",
        "MegaLaptop Free Market",
    ),
    (
        "Caja Chica MegaLaptop Gran Bazar",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        False,
        False,
        "Efectivo",
        "Caja chica",
        "MegaLaptop Gran Bazar",
    ),
    # 2. Billeteras y plataformas digitales (General)
    (
        "Binance",
        MonedaInstrumento.USDT.value,
        TipoPrecioInstrumento.PROMO.value,
        True,
        False,
        "Digital",
        "Billeteras digitales",
        None,
    ),
    (
        "Zelle",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        True,
        False,
        "Digital",
        "Billeteras digitales",
        None,
    ),
    (
        "Zinli",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        True,
        False,
        "Digital",
        "Billeteras digitales",
        None,
    ),
    (
        "PayPal",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        True,
        False,
        "Digital",
        "Billeteras digitales",
        None,
    ),
    # 3. Bancos y Puntos de Venta (General)
    (
        "Banesco Panamá",
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        True,
        False,
        "Banco",
        "Bancos en moneda extranjera",
        None,
    ),
    (
        "Bancamiga (Pago Móvil / Punto de Venta)",
        MonedaInstrumento.BS.value,
        TipoPrecioInstrumento.REGULAR.value,
        True,
        True,
        "Banco",
        "Bancos nacionales en bolívares",
        None,
    ),
    (
        "Bancamiga Jurídica MegaLaptop",
        MonedaInstrumento.BS.value,
        TipoPrecioInstrumento.REGULAR.value,
        True,
        True,
        "Banco",
        "Bancos nacionales en bolívares",
        None,
    ),
    (
        "Banco Provincial Jurídico",
        MonedaInstrumento.BS.value,
        TipoPrecioInstrumento.REGULAR.value,
        True,
        True,
        "Banco",
        "Bancos nacionales en bolívares",
        None,
    ),
    # 4. Financiadoras y Transitorias (compatibilidad exacta POS / Cashea / Cierres)
    (
        "Cashea · financiado",  # Alias hoja: "Cashea por liquidar"
        MonedaInstrumento.BS.value,
        TipoPrecioInstrumento.REGULAR.value,
        True,
        True,
        "Financiadora",
        "Financiadoras por liquidar",
        None,
    ),
    (
        "Equipo como parte de pago",  # Alias hoja: "Equipo en parte de pago"
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        False,
        False,
        "Transitoria",
        "Cuentas transitorias",
        None,
    ),
    (
        "Cuenta por cobrar",  # Alias hoja: "Cuentas Por Cobrar"
        MonedaInstrumento.USD.value,
        TipoPrecioInstrumento.PROMO.value,
        False,
        False,
        "Financiadora",
        "Cuentas por cobrar",
        None,
    ),
]


def _unificar_bancamiga_pm_pos(bd: Session) -> None:
    """Unifica idempotentemente 'Punto de venta Bancamiga' y 'Pago móvil Bancamiga' en un solo instrumento."""
    nombre_unificado = "Bancamiga (Pago Móvil / Punto de Venta)"
    unif = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre == nombre_unificado)
        .first()
    )
    pm = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre == "Pago móvil Bancamiga")
        .first()
    )
    pos = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.nombre == "Punto de venta Bancamiga")
        .first()
    )

    if unif is None and pm is not None:
        pm.nombre = nombre_unificado
        unif = pm
        bd.flush()
    elif unif is None and pos is not None:
        pos.nombre = nombre_unificado
        unif = pos
        bd.flush()

    if unif is None:
        return

    from app.modelos_admin import ConciliacionBancaria
    from app.modelos_finanzas import (
        ExtractoBancario,
        Pago,
        VentaCasheaFinanzas,
        VueltoPagoMovil,
    )

    for origen in (pm, pos):
        if origen is None or origen.id == unif.id:
            continue
        bd.query(Pago).filter(Pago.instrumento_id == origen.id).update(
            {Pago.instrumento_id: unif.id}, synchronize_session=False
        )
        bd.query(ExtractoBancario).filter(ExtractoBancario.instrumento_id == origen.id).update(
            {ExtractoBancario.instrumento_id: unif.id}, synchronize_session=False
        )
        bd.query(VentaCasheaFinanzas).filter(
            VentaCasheaFinanzas.instrumento_cobro_id == origen.id
        ).update({VentaCasheaFinanzas.instrumento_cobro_id: unif.id}, synchronize_session=False)
        bd.query(ConciliacionBancaria).filter(
            ConciliacionBancaria.instrumento_id == origen.id
        ).update({ConciliacionBancaria.instrumento_id: unif.id}, synchronize_session=False)
        if hasattr(VueltoPagoMovil, "instrumento_origen_id"):
            bd.query(VueltoPagoMovil).filter(
                VueltoPagoMovil.instrumento_origen_id == origen.id
            ).update({VueltoPagoMovil.instrumento_origen_id: unif.id}, synchronize_session=False)
        if hasattr(VueltoPagoMovil, "instrumento_bs_id"):
            bd.query(VueltoPagoMovil).filter(
                VueltoPagoMovil.instrumento_bs_id == origen.id
            ).update({VueltoPagoMovil.instrumento_bs_id: unif.id}, synchronize_session=False)

        saldo_origen = Decimal(origen.saldo_inicial or 0)
        if saldo_origen != Decimal("0"):
            unif.saldo_inicial = Decimal(unif.saldo_inicial or 0) + saldo_origen
            origen.saldo_inicial = Decimal("0")
        origen.activo = False
    bd.flush()


def ejecutar_semilla_finanzas(bd: Session) -> None:
    """Sincroniza de forma idempotente los instrumentos oficiales de MegaLaptop C.A. (saldo inicial 0)."""
    _unificar_bancamiga_pm_pos(bd)
    for nombre_viejo, nombre_nuevo in RENOMBRES_INSTRUMENTOS.items():
        viejo = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == nombre_viejo).first()
        nuevo = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.nombre == nombre_nuevo).first()
        if viejo is not None and nuevo is None:
            viejo.nombre = nombre_nuevo
    bd.flush()

    sucursales_por_nombre = {
        s.nombre: s.id for s in bd.query(Sucursal).all()
    }
    nombres_oficiales = {item[0] for item in INSTRUMENTOS_INICIALES}

    for (
        nombre,
        moneda,
        tipo_precio,
        req_verif,
        liq_bs,
        tipo_inst,
        cuenta_contable,
        sede_nombre,
    ) in INSTRUMENTOS_INICIALES:
        sucursal_id = sucursales_por_nombre.get(sede_nombre) if sede_nombre else None
        existente = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.nombre == nombre)
            .first()
        )
        es_no_liquido = any(
            k in f"{nombre} {tipo_inst} {cuenta_contable}".lower()
            for k in ("cashea", "cuenta por cobrar", "cxc", "parte de pago")
        )
        es_liq_val = not es_no_liquido
        if existente is None:
            bd.add(
                InstrumentoFinanciero(
                    nombre=nombre,
                    moneda=moneda,
                    tipo_precio=tipo_precio,
                    tipo_instrumento=tipo_inst,
                    cuenta_contable=cuenta_contable,
                    sucursal_id=sucursal_id,
                    requiere_verificacion=req_verif,
                    liquida_en_bs=liq_bs,
                    es_liquido=es_liq_val,
                    activo_tesoreria=es_liq_val,
                    saldo_inicial=Decimal("0"),
                    activo=True,
                )
            )
        else:
            existente.moneda = moneda
            existente.tipo_precio = tipo_precio
            existente.tipo_instrumento = tipo_inst
            existente.cuenta_contable = cuenta_contable
            existente.sucursal_id = sucursal_id
            existente.requiere_verificacion = req_verif
            existente.liquida_en_bs = liq_bs
            existente.es_liquido = es_liq_val
            existente.activo_tesoreria = es_liq_val
            existente.activo = True

    # Desactivar lógicamente cualquier instrumento fuera de los 17 oficiales (nunca DELETE)
    for inst in bd.query(InstrumentoFinanciero).all():
        if inst.nombre not in nombres_oficiales and inst.activo:
            inst.activo = False

    bd.commit()


if __name__ == "__main__":
    import app.main  # noqa: F401 - registra todos los modelos ORM
    from app.base_datos import Base, SesionLocal, motor
    from app.main import asegurar_columnas_compatibles
    from app.semilla import ejecutar_semilla

    Base.metadata.create_all(bind=motor)
    asegurar_columnas_compatibles()
    bd = SesionLocal()
    try:
        ejecutar_semilla(bd)
        ejecutar_semilla_finanzas(bd)
        activos = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.activo.is_(True))
            .order_by(InstrumentoFinanciero.id.asc())
            .all()
        )
        print(f"Semilla de instrumentos MegaLaptop completada ({len(activos)} activos):")
        for idx, inst in enumerate(activos, 1):
            sede_txt = inst.sucursal.nombre if inst.sucursal else "General"
            print(
                f"  {idx:2d}. {inst.nombre} | {inst.tipo_instrumento} | {inst.moneda} | "
                f"Sede: {sede_txt} | Saldo ini: {inst.saldo_inicial}"
            )
    finally:
        bd.close()
