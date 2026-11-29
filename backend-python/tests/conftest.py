from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app import semilla as modulo_semilla
from app.modelos import Usuario

_ORIGINAL_EJECUTAR_SEMILLA = modulo_semilla.ejecutar_semilla


def _ejecutar_semilla_tests(bd: Session) -> None:
    _ORIGINAL_EJECUTAR_SEMILLA(bd)
    admin = bd.query(Usuario).filter(Usuario.usuario == "admin").first()
    if admin is not None and getattr(admin, "debe_cambiar_clave", False):
        admin.debe_cambiar_clave = False
        bd.commit()


# Monkeypatch en tiempo de importación para los tests que hacen `from app.semilla import ejecutar_semilla`
modulo_semilla.ejecutar_semilla = _ejecutar_semilla_tests
