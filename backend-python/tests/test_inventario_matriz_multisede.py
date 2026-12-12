from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401
from app.base_datos import Base
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.inventario_matriz import obtener_matriz_multisede


@pytest.fixture()
def entorno_matriz():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    bd = SessionLocal()
    try:
        tienda = Sucursal(nombre="MegaLaptop Free Market")
        almacen = Sucursal(nombre="Almacén Cristal")
        bd.add_all([tienda, almacen])
        bd.flush()

        director = Usuario(
            nombre="Director MultiSede",
            correo="dir@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.DIRECCION.value,
            sucursal_id=None,
            activo=True,
        )
        asesora_sede = Usuario(
            nombre="Asesora Una Sede",
            correo="ase@megalaptop.com",
            clave_hash="x",
            rol=RolUsuario.ASESORA.value,
            sucursal_id=tienda.id,
            activo=True,
        )
        bd.add_all([director, asesora_sede])
        bd.flush()

        # Equipos:
        # 1) Dell 5420: 0 en tienda, 2 LISTO + 1 POR_PREPARAR en Almacén Cristal -> REPONER
        bd.add_all([
            Equipo(
                serial="SN-5420-1",
                modelo="Dell Latitude 5420",
                configuracion="i5 8GB 256GB",
                ubicacion_id=almacen.id,
                estado=EstadoEquipo.LISTO.value,
                estante_ubicacion="A-1",
                costo_compra_usd=Decimal("180"),
                precio_promo_usd=Decimal("320"),
            ),
            Equipo(
                serial="SN-5420-2",
                modelo="Dell Latitude 5420",
                configuracion="i5 8GB 256GB",
                ubicacion_id=almacen.id,
                estado=EstadoEquipo.LISTO.value,
                estante_ubicacion="A-1",
                costo_compra_usd=Decimal("180"),
                precio_promo_usd=Decimal("320"),
            ),
            Equipo(
                serial="SN-5420-3",
                modelo="Dell Latitude 5420",
                configuracion="i5 8GB 256GB",
                ubicacion_id=almacen.id,
                estado=EstadoEquipo.POR_PREPARAR.value,
                estante_ubicacion="A-2",
                costo_compra_usd=Decimal("180"),
                precio_promo_usd=Decimal("320"),
            ),
            # 2) ThinkPad T495: 1 LISTO en tienda + 1 LISTO en almacén -> OK
            Equipo(
                serial="SN-T495-1",
                modelo="Lenovo ThinkPad T495",
                configuracion="Ryzen 5 16GB 512GB",
                ubicacion_id=tienda.id,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("200"),
                precio_promo_usd=Decimal("360"),
            ),
            Equipo(
                serial="SN-T495-2",
                modelo="Lenovo ThinkPad T495",
                configuracion="Ryzen 5 16GB 512GB",
                ubicacion_id=almacen.id,
                estado=EstadoEquipo.LISTO.value,
                costo_compra_usd=Decimal("200"),
                precio_promo_usd=Decimal("360"),
            ),
            # 3) HP 840: 0 disponibles (solo 1 HOSPITAL en almacén) -> COMPRAR
            Equipo(
                serial="SN-HP840-1",
                modelo="HP EliteBook 840",
                configuracion="i7 16GB 512GB",
                ubicacion_id=almacen.id,
                estado=EstadoEquipo.HOSPITAL.value,
                costo_compra_usd=Decimal("210"),
                precio_promo_usd=Decimal("390"),
            ),
        ])

        # Componentes:
        comp_reponer = CatalogoArticulo(
            sku="SSD-256-NVME",
            descripcion="SSD NVMe 256GB",
            tipo=TipoArticulo.COMPONENTE.value,
        )
        comp_comprar = CatalogoArticulo(
            sku="RAM-16GB-DDR4",
            descripcion="Memoria RAM 16GB DDR4",
            tipo=TipoArticulo.COMPONENTE.value,
        )
        # Accesorios:
        acc_reponer = CatalogoArticulo(
            sku="CARG-DELL-65W",
            descripcion="Cargador Dell 65W",
            tipo=TipoArticulo.ACCESORIO.value,
        )
        acc_ok = CatalogoArticulo(
            sku="FUNDA-14",
            descripcion="Funda Neopreno 14",
            tipo=TipoArticulo.ACCESORIO.value,
        )
        bd.add_all([comp_reponer, comp_comprar, acc_reponer, acc_ok])
        bd.flush()

        bd.add_all([
            # SSD: 0 en tienda, 5 en almacén -> REPONER
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=comp_reponer.id,
                sucursal_id=almacen.id,
                cantidad=5,
                costo_unitario_usd=Decimal("20"),
                usuario_id=director.id,
            ),
            # Cargador: 0 en tienda, 3 en almacén -> REPONER
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=acc_reponer.id,
                sucursal_id=almacen.id,
                cantidad=3,
                costo_unitario_usd=Decimal("10"),
                usuario_id=director.id,
            ),
            # Funda: 4 en tienda, 2 en almacén -> OK
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=acc_ok.id,
                sucursal_id=tienda.id,
                cantidad=4,
                costo_unitario_usd=Decimal("4"),
                usuario_id=director.id,
            ),
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                articulo_id=acc_ok.id,
                sucursal_id=almacen.id,
                cantidad=2,
                costo_unitario_usd=Decimal("4"),
                usuario_id=director.id,
            ),
        ])
        bd.commit()
        yield {
            "bd": bd,
            "tienda": tienda,
            "almacen": almacen,
            "director": director,
            "asesora_sede": asesora_sede,
        }
    finally:
        bd.close()


def test_matriz_equipos_disponibles_en_proceso_y_semaforo(entorno_matriz):
    bd = entorno_matriz["bd"]
    director = entorno_matriz["director"]
    tienda = entorno_matriz["tienda"]
    almacen = entorno_matriz["almacen"]

    resp = obtener_matriz_multisede(
        tipo="equipos",
        solo_reponer=False,
        busqueda=None,
        usuario_actual=director,
        bd=bd,
    )
    assert resp["deposito_principal_id"] == almacen.id
    assert resp["resumen"] == {"total_filas": 3, "reponer": 1, "comprar": 1, "ok": 1}

    por_modelo = {f["producto"]: f for f in resp["filas"]}

    dell = por_modelo["Dell Latitude 5420"]
    assert dell["estado_reposicion"] == "REPONER"
    assert dell["por_sede"][str(tienda.id)] == {"disponibles": 0, "en_proceso": 0}
    assert dell["por_sede"][str(almacen.id)] == {"disponibles": 2, "en_proceso": 1}
    assert dell["deposito_origen_id"] == almacen.id
    assert dell["tienda_destino_sugerida_id"] == tienda.id
    assert len(dell["seriales_por_sede"][str(almacen.id)]) == 3

    assert por_modelo["Lenovo ThinkPad T495"]["estado_reposicion"] == "OK"
    assert por_modelo["HP EliteBook 840"]["estado_reposicion"] == "COMPRAR"

    # Filtro solo_reponer=True
    solo_rep = obtener_matriz_multisede(
        tipo="equipos",
        solo_reponer=True,
        busqueda=None,
        usuario_actual=director,
        bd=bd,
    )
    assert len(solo_rep["filas"]) == 1
    assert solo_rep["filas"][0]["producto"] == "Dell Latitude 5420"


def test_matriz_componentes_y_accesorios_con_solo_reponer(entorno_matriz):
    bd = entorno_matriz["bd"]
    director = entorno_matriz["director"]
    almacen = entorno_matriz["almacen"]
    tienda = entorno_matriz["tienda"]

    comp = obtener_matriz_multisede(
        tipo="componentes",
        solo_reponer=False,
        busqueda=None,
        usuario_actual=director,
        bd=bd,
    )
    assert comp["resumen"]["reponer"] == 1
    assert comp["resumen"]["comprar"] == 1
    comp_rep = obtener_matriz_multisede(
        tipo="componentes",
        solo_reponer=True,
        busqueda=None,
        usuario_actual=director,
        bd=bd,
    )
    assert len(comp_rep["filas"]) == 1
    assert comp_rep["filas"][0]["sku"] == "SSD-256-NVME"
    assert comp_rep["filas"][0]["por_sede"][str(almacen.id)]["disponibles"] == 5

    acc = obtener_matriz_multisede(
        tipo="accesorios",
        solo_reponer=False,
        busqueda=None,
        usuario_actual=director,
        bd=bd,
    )
    por_sku = {f["sku"]: f for f in acc["filas"]}
    assert por_sku["CARG-DELL-65W"]["estado_reposicion"] == "REPONER"
    assert por_sku["FUNDA-14"]["estado_reposicion"] == "OK"
    assert por_sku["FUNDA-14"]["total_global"] == 6
    assert por_sku["FUNDA-14"]["por_sede"][str(tienda.id)]["disponibles"] == 4


def test_usuario_una_sola_sede_bloqueado_en_matriz_multisede(entorno_matriz):
    bd = entorno_matriz["bd"]
    asesora_sede = entorno_matriz["asesora_sede"]

    with pytest.raises(HTTPException) as exc:
        obtener_matriz_multisede(
            tipo="equipos",
            solo_reponer=False,
            busqueda=None,
            usuario_actual=asesora_sede,
            bd=bd,
        )
    assert exc.value.status_code == 403
