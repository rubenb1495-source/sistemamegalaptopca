from __future__ import annotations

from fastapi import HTTPException, status

from app.modelos_finanzas import InstrumentoFinanciero


_PALABRAS_NO_LIQUIDAS = (
    "cashea",
    "cuenta por cobrar",
    "cuentas por cobrar",
    "cxc",
    "parte de pago",
)


def es_instrumento_liquido(inst: InstrumentoFinanciero | None) -> bool:
    """Devuelve True solo si el instrumento representa dinero líquido operativo en Tesorería (Cajas/Bancos/Billeteras)."""
    if inst is None:
        return False
    if getattr(inst, "es_liquido", True) is False:
        return False
    if getattr(inst, "activo_tesoreria", True) is False:
        return False
    nombre_low = (inst.nombre or "").strip().lower()
    tipo_low = (getattr(inst, "tipo_instrumento", "") or "").strip().lower()
    cuenta_low = (getattr(inst, "cuenta_contable", "") or "").strip().lower()
    combinado = f"{nombre_low} {tipo_low} {cuenta_low}"
    return not any(p in combinado for p in _PALABRAS_NO_LIQUIDAS)


def exigir_instrumento_liquido(
    inst: InstrumentoFinanciero | None,
    contexto: str = "esta operación de tesorería",
) -> InstrumentoFinanciero:
    """Valida que el instrumento sea líquido; rechaza CASHEA / CXC / Parte de Pago con HTTP 400 Bad Request."""
    if inst is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Instrumento financiero no encontrado.",
        )
    if not es_instrumento_liquido(inst):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"El instrumento '{inst.nombre}' no es un instrumento de dinero líquido "
                f"(Cashea / CxC no opera como caja ni banco) y no puede usarse en {contexto}."
            ),
        )
    return inst
