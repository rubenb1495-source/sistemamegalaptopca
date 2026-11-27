from __future__ import annotations

import os
from sqlalchemy.orm import Session

from app.modelos import EstadoSucursal, RolUsuario, Sucursal, Usuario
from app.seguridad import generar_hash_clave


# Exactamente 3 ubicaciones operativas de MegaLaptop C.A.:
# 2 tiendas comerciales + 1 Almacén y Taller (Almacén Cristal)
SUCURSALES_INICIALES = [
    {
        "nombre": "MegaLaptop Free Market",
        "direccion": "Av. C.C. Free Market, Nivel Mezzanina, Local W-28, Urb. La Granja, Naguanagua, Carabobo · Telf: 0414-5522210",
        "estado": EstadoSucursal.ACTIVA.value,
        "fecha_cierre": None,
    },
    {
        "nombre": "MegaLaptop Gran Bazar",
        "direccion": "C.C. Gran Bazar, Valencia, Edo. Carabobo · Telf: 0424-4525072",
        "estado": EstadoSucursal.ACTIVA.value,
        "fecha_cierre": None,
    },
    {
        "nombre": "Almacén Cristal",
        "direccion": "Almacén y Taller Central MegaLaptop, Valencia, Edo. Carabobo · Telf: 0424-6251263",
        "estado": EstadoSucursal.ACTIVA.value,
        "fecha_cierre": None,
    },
]


def ejecutar_semilla(bd: Session) -> None:
    """Crea de forma idempotente las 3 ubicaciones de MegaLaptop C.A. y el usuario DIRECCION inicial."""
    for datos in SUCURSALES_INICIALES:
        existente = bd.query(Sucursal).filter(Sucursal.nombre == datos["nombre"]).first()
        if existente is None:
            bd.add(Sucursal(**datos))
        else:
            existente.direccion = datos["direccion"]
            existente.estado = datos["estado"]
    bd.flush()

    sucursal_principal = (
        bd.query(Sucursal).filter(Sucursal.nombre == "MegaLaptop Free Market").first()
    )

    correo_admin = os.getenv("MEGALAPTOP_ADMIN_EMAIL", "megalaptop.ve@gmail.com")
    usuario_admin = os.getenv("MEGALAPTOP_ADMIN_USER", "admin")
    clave_admin = os.getenv("MEGALAPTOP_ADMIN_PASSWORD", "MegaLaptop2026!")

    admin_existente = (
        bd.query(Usuario)
        .filter((Usuario.usuario == usuario_admin) | (Usuario.correo == correo_admin))
        .first()
    )
    if admin_existente is None:
        bd.add(
            Usuario(
                nombre="Dirección General MegaLaptop",
                usuario=usuario_admin,
                correo=correo_admin,
                clave_hash=generar_hash_clave(clave_admin),
                rol=RolUsuario.DIRECCION.value,
                sucursal_id=sucursal_principal.id if sucursal_principal else None,
                activo=True,
                tiene_acceso=True,
                debe_cambiar_clave=True,
            )
        )
    elif not getattr(admin_existente, "usuario", None):
        admin_existente.usuario = usuario_admin

    bd.commit()
