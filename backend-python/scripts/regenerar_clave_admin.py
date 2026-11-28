#!/usr/bin/env python3
"""
Script de emergencia CLI para regenerar la clave del Administrador / Director en Neon PostgreSQL o SQLite.

Uso:
    python scripts/regenerar_clave_admin.py --usuario admin
    python scripts/regenerar_clave_admin.py --usuario megalaptop.ve@gmail.com --database-url "postgresql://..."
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

from sqlalchemy import create_engine, func, or_
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.modelos import RolUsuario, Usuario  # noqa: E402
from app.seguridad import generar_hash_clave  # noqa: E402


def _generar_clave_temporal() -> str:
    alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"
    return f"Mega-{''.join(secrets.choice(alfabeto) for _ in range(6))}!"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Regenera la clave temporal del Administrador principal directamente en PostgreSQL/SQLite."
    )
    parser.add_argument(
        "--usuario",
        default="admin",
        help='Usuario, nombre o correo (por defecto "admin", que ubica al Administrador principal).',
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("POSTGRES_URL") or os.getenv("DATABASE_URL") or os.getenv("URL_BASE_DATOS") or "",
        help="URL de conexión Neon PostgreSQL o SQLite.",
    )
    parser.add_argument(
        "--clave",
        default="",
        help="Clave temporal manual (mín. 6 caracteres). Si se omite, se genera una aleatoria de 12 caracteres.",
    )
    parser.add_argument(
        "--sin-cambio-obligatorio",
        action="store_true",
        help="No activar debe_cambiar_clave=True (por defecto sí se exige cambio al ingresar).",
    )
    args = parser.parse_args()

    db_url = args.database_url.strip() or f"sqlite:///{(ROOT_DIR / 'megalaptop_local.db').as_posix()}"
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)

    motor = create_engine(db_url, pool_pre_ping=True)
    Sesion = sessionmaker(autocommit=False, autoflush=False, bind=motor)

    ident = args.usuario.strip().lower()
    with Sesion() as bd:
        usuario = (
            bd.query(Usuario)
            .filter(
                or_(
                    func.lower(Usuario.usuario) == ident,
                    func.lower(Usuario.nombre) == ident,
                    func.lower(Usuario.correo) == ident,
                )
            )
            .first()
        )
        if usuario is None and ident in ("admin", "administrador", "direccion"):
            usuario = (
                bd.query(Usuario)
                .filter(
                    Usuario.rol.in_([RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value]),
                    Usuario.activo.is_(True),
                )
                .order_by(Usuario.id.asc())
                .first()
            )
        if usuario is None:
            print(f"[ERROR] No se encontró ningún usuario que coincida con '{args.usuario}'.", file=sys.stderr)
            return 1

        clave_nueva = args.clave.strip() if len(args.clave.strip()) >= 6 else _generar_clave_temporal()
        usuario.clave_hash = generar_hash_clave(clave_nueva)
        usuario.tiene_acceso = True
        usuario.activo = True
        usuario.cuenta_bloqueada = False
        usuario.intentos_fallidos = 0
        usuario.fecha_bloqueo = None
        usuario.debe_cambiar_clave = not args.sin_cambio_obligatorio
        bd.commit()

        print("=" * 60)
        print("CLAVE REGENERADA CON ÉXITO — MEGALAPTOP C.A.")
        print("=" * 60)
        print(f"ID:               {usuario.id}")
        print(f"Nombre:           {usuario.nombre}")
        print(f"Usuario acceso:   {usuario.usuario or usuario.nombre}")
        print(f"Correo:           {usuario.correo or '(sin correo)'}")
        print(f"Rol:              {usuario.rol}")
        print(f"Clave temporal:   {clave_nueva}")
        print(f"Cambio obligado:  {usuario.debe_cambiar_clave}")
        print("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
