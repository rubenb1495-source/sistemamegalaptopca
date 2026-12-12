"""Vista Matriz Multi-Sede de Inventario con Semáforo de Reposición.
Cubre Equipos (serializados), Componentes y Accesorios.
Solo accesible para usuarios con permiso multi-sede.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import (
    CatalogoArticulo,
    EstadoSucursal,
    RolUsuario,
    Sucursal,
    TipoArticulo,
    Usuario,
)
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario
from app.seguridad import obtener_usuario_actual

enrutador = APIRouter(prefix="/api/inventario", tags=["Inventario Matriz Multi-Sede"])

ROLES_MULTISEDE: set[str] = {
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.DIRECTOR.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
}

ESTADOS_DISPONIBLES: set[str] = {EstadoEquipo.LISTO.value, "DISPONIBLE"}
ESTADOS_EN_PROCESO: set[str] = {
    EstadoEquipo.PENDIENTE_REVISION.value,
    EstadoEquipo.POR_PREPARAR.value,
    EstadoEquipo.EN_PREPARACION.value,
    EstadoEquipo.HOSPITAL.value,
    EstadoEquipo.DEFECTUOSO.value,
    EstadoEquipo.EN_GARANTIA.value,
    EstadoEquipo.POR_INCIDENCIA.value,
    EstadoEquipo.RESERVADO.value,
    EstadoEquipo.EN_TRANSITO.value,
}
ESTADOS_EXCLUIDOS: set[str] = {
    EstadoEquipo.VENDIDO.value,
    EstadoEquipo.CEMENTERIO.value,
    "ENTREGADO_GARANTIA",
}

KEYWORDS_DEPOSITO = (
    "almacen",
    "almacén",
    "deposito",
    "depósito",
    "cristal",
    "taller",
    "bodega",
    "guaparo",
)


def es_usuario_multisede(usuario: Usuario) -> bool:
    """Retorna True si el usuario tiene acceso global multi-sede."""
    if usuario.rol in ROLES_MULTISEDE:
        return True
    if usuario.sucursal_id is None:
        return True
    return False


def _es_deposito(nombre: str) -> bool:
    txt = (nombre or "").strip().lower()
    return any(k in txt for k in KEYWORDS_DEPOSITO)


def _norm_espacios(txt: str | None) -> str:
    return re.sub(r"\s+", " ", (txt or "").strip())


def _calcular_semaforo(
    por_sede: dict[int, dict[str, int]],
    ubicaciones_meta: list[dict[str, Any]],
    stock_minimo: int = 1,
) -> tuple[str, list[dict[str, Any]], int, int | None]:
    """
    Calcula el semáforo de reposición:
    - REPONER: al menos una tienda tiene stock 0 (o < stock_minimo) Y el depósito tiene disponibles > 0.
    - COMPRAR: 0 disponibles en tiendas Y 0 disponibles en depósitos.
    - OK: todas las tiendas tienen stock suficiente (o no hay tiendas registradas y hay stock).
    """
    umbral = max(1, int(stock_minimo or 1))
    deposito_disp = 0
    deposito_principal_id: int | None = None
    tiendas_disp_total = 0
    tiendas_faltantes: list[dict[str, Any]] = []

    for ub in ubicaciones_meta:
        sid = ub["id"]
        disp = int(por_sede.get(sid, {}).get("disponibles", 0))
        if ub["es_deposito"]:
            deposito_disp += disp
            if ub["es_deposito_principal"] or (deposito_principal_id is None and disp > 0):
                deposito_principal_id = sid
        else:
            tiendas_disp_total += disp
            if disp < umbral:
                tiendas_faltantes.append(
                    {
                        "sucursal_id": sid,
                        "nombre": ub["nombre"],
                        "disponibles": disp,
                    }
                )

    if deposito_principal_id is None:
        dep_prim = next((u["id"] for u in ubicaciones_meta if u["es_deposito"]), None)
        deposito_principal_id = dep_prim

    if tiendas_faltantes and deposito_disp > 0:
        return "REPONER", tiendas_faltantes, deposito_disp, deposito_principal_id
    if tiendas_disp_total == 0 and deposito_disp == 0:
        return "COMPRAR", tiendas_faltantes, deposito_disp, deposito_principal_id
    return "OK", tiendas_faltantes, deposito_disp, deposito_principal_id


@enrutador.get("/matriz-multisede")
def obtener_matriz_multisede(
    tipo: Literal["equipos", "componentes", "accesorios"] = Query(default="equipos"),
    solo_reponer: bool = Query(default=False),
    busqueda: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve la Matriz Multi-Sede con semáforo de reposición (solo usuarios multi-sede)."""
    if not es_usuario_multisede(usuario_actual):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Acceso restringido: la vista matriz multi-sede es exclusiva para usuarios con acceso multi-sede.",
        )

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )

    ubicaciones_raw: list[dict[str, Any]] = []
    for s in sucursales:
        es_dep = _es_deposito(s.nombre)
        ubicaciones_raw.append(
            {
                "id": s.id,
                "nombre": s.nombre,
                "es_deposito": es_dep,
                "es_deposito_principal": False,
            }
        )

    # Identificar depósito principal (priorizando Cristal / Depósito / Almacén)
    depositos = [u for u in ubicaciones_raw if u["es_deposito"]]
    if depositos:
        dep_ppal = next(
            (u for u in depositos if "cristal" in u["nombre"].lower()),
            depositos[0],
        )
        dep_ppal["es_deposito_principal"] = True

    # Orden: Tiendas primero, luego Depósitos (para lectura visual rápida Tiendas -> Almacén)
    ubicaciones = [u for u in ubicaciones_raw if not u["es_deposito"]] + depositos
    ubicacion_ids = {u["id"] for u in ubicaciones}
    ubicacion_nombres = {u["id"]: u["nombre"] for u in ubicaciones}
    deposito_principal_id = next(
        (u["id"] for u in ubicaciones if u["es_deposito_principal"]),
        (depositos[0]["id"] if depositos else None),
    )

    q_txt = (busqueda or "").strip().lower()
    filas: list[dict[str, Any]] = []

    if tipo == "equipos":
        equipos = (
            bd.query(Equipo)
            .filter(
                Equipo.estado.notin_(list(ESTADOS_EXCLUIDOS)),
                Equipo.ubicacion_id.in_(list(ubicacion_ids)) if ubicacion_ids else True,
            )
            .order_by(Equipo.modelo.asc(), Equipo.serial.asc())
            .all()
        )

        grupos: dict[tuple[str, str], dict[str, Any]] = {}
        for eq in equipos:
            modelo = _norm_espacios(eq.modelo) or "Sin modelo"
            config = _norm_espacios(eq.configuracion)
            clave = (modelo.upper(), config.upper())

            if q_txt:
                haystack = f"{modelo} {config} {eq.serial or ''} {eq.estante_ubicacion or ''}".lower()
                if q_txt not in haystack:
                    continue

            if clave not in grupos:
                grupos[clave] = {
                    "clave": f"{modelo}||{config}",
                    "modelo": modelo,
                    "caracteristicas": config,
                    "etiqueta": f"{modelo} · {config}" if config else modelo,
                    "por_sede": {
                        u["id"]: {"disponibles": 0, "en_proceso": 0}
                        for u in ubicaciones
                    },
                    "seriales_por_sede": {u["id"]: [] for u in ubicaciones},
                }

            g = grupos[clave]
            sid = eq.ubicacion_id
            if sid not in g["por_sede"]:
                continue

            es_disp = eq.estado in ESTADOS_DISPONIBLES
            if es_disp:
                g["por_sede"][sid]["disponibles"] += 1
            elif eq.estado in ESTADOS_EN_PROCESO:
                g["por_sede"][sid]["en_proceso"] += 1

            g["seriales_por_sede"][sid].append(
                {
                    "id": eq.id,
                    "serial": eq.serial,
                    "estado": eq.estado,
                    "estante_ubicacion": eq.estante_ubicacion or "",
                    "ubicacion_id": sid,
                    "ubicacion_nombre": ubicacion_nombres.get(sid, ""),
                    "disponible": es_disp,
                }
            )

        for g in grupos.values():
            estado_rep, tiendas_falt, dep_disp, dep_orig_id = _calcular_semaforo(
                g["por_sede"], ubicaciones, stock_minimo=1
            )
            tot_disp = sum(v["disponibles"] for v in g["por_sede"].values())
            tot_proc = sum(v["en_proceso"] for v in g["por_sede"].values())
            seriales_dep_disp = [
                s
                for sid, lst in g["seriales_por_sede"].items()
                if any(u["id"] == sid and u["es_deposito"] for u in ubicaciones)
                for s in lst
                if s["disponible"]
            ]
            filas.append(
                {
                    "id": g["clave"],
                    "tipo": "equipos",
                    "sku": "",
                    "producto": g["modelo"],
                    "caracteristicas": g["caracteristicas"],
                    "stock_minimo": 1,
                    "por_sede": {str(k): v for k, v in g["por_sede"].items()},
                    "seriales_por_sede": {str(k): v for k, v in g["seriales_por_sede"].items()},
                    "seriales_deposito_disponibles": seriales_dep_disp,
                    "total_disponibles": tot_disp,
                    "total_en_proceso": tot_proc,
                    "total_global": tot_disp + tot_proc,
                    "deposito_disponibles": dep_disp,
                    "tiendas_faltantes": tiendas_falt,
                    "estado_reposicion": estado_rep,
                    "deposito_origen_id": dep_orig_id,
                    "tienda_destino_sugerida_id": (
                        tiendas_falt[0]["sucursal_id"] if tiendas_falt else None
                    ),
                }
            )
    else:
        tipo_art = (
            TipoArticulo.COMPONENTE.value
            if tipo == "componentes"
            else TipoArticulo.ACCESORIO.value
        )
        articulos = (
            bd.query(CatalogoArticulo)
            .filter(
                CatalogoArticulo.tipo == tipo_art,
                CatalogoArticulo.activo.is_(True),
            )
            .order_by(CatalogoArticulo.descripcion.asc(), CatalogoArticulo.sku.asc())
            .all()
        )
        art_ids = [a.id for a in articulos]

        stock_map: dict[tuple[int, int], int] = {}
        if art_ids:
            saldos = (
                bd.query(
                    MovimientoInventario.articulo_id,
                    MovimientoInventario.sucursal_id,
                    func.coalesce(func.sum(MovimientoInventario.cantidad), 0).label("qty"),
                )
                .filter(
                    MovimientoInventario.articulo_id.in_(art_ids),
                    MovimientoInventario.equipo_id.is_(None),
                )
                .group_by(MovimientoInventario.articulo_id, MovimientoInventario.sucursal_id)
                .all()
            )
            for art_id, suc_id, qty in saldos:
                if art_id is not None and suc_id is not None:
                    stock_map[(int(art_id), int(suc_id))] = max(0, int(qty or 0))

        for art in articulos:
            if q_txt:
                haystack = f"{art.sku or ''} {art.descripcion or ''} {art.categoria or ''}".lower()
                if q_txt not in haystack:
                    continue

            por_sede: dict[int, dict[str, int]] = {}
            for u in ubicaciones:
                qty = stock_map.get((art.id, u["id"]), 0)
                por_sede[u["id"]] = {"disponibles": qty, "en_proceso": 0}

            stock_min = max(1, int(getattr(art, "stock_minimo", 0) or 1))
            estado_rep, tiendas_falt, dep_disp, dep_orig_id = _calcular_semaforo(
                por_sede, ubicaciones, stock_minimo=stock_min
            )
            tot_disp = sum(v["disponibles"] for v in por_sede.values())

            filas.append(
                {
                    "id": str(art.id),
                    "articulo_id": art.id,
                    "tipo": tipo,
                    "sku": art.sku,
                    "producto": art.descripcion,
                    "caracteristicas": getattr(art, "categoria", "") or "",
                    "stock_minimo": stock_min,
                    "por_sede": {str(k): v for k, v in por_sede.items()},
                    "total_disponibles": tot_disp,
                    "total_en_proceso": 0,
                    "total_global": tot_disp,
                    "deposito_disponibles": dep_disp,
                    "tiendas_faltantes": tiendas_falt,
                    "estado_reposicion": estado_rep,
                    "deposito_origen_id": dep_orig_id,
                    "tienda_destino_sugerida_id": (
                        tiendas_falt[0]["sucursal_id"] if tiendas_falt else None
                    ),
                }
            )

    resumen = {
        "total_filas": len(filas),
        "reponer": sum(1 for f in filas if f["estado_reposicion"] == "REPONER"),
        "comprar": sum(1 for f in filas if f["estado_reposicion"] == "COMPRAR"),
        "ok": sum(1 for f in filas if f["estado_reposicion"] == "OK"),
    }

    if solo_reponer:
        filas = [f for f in filas if f["estado_reposicion"] == "REPONER"]

    orden_prio = {"REPONER": 0, "COMPRAR": 1, "OK": 2}
    filas.sort(key=lambda f: (orden_prio.get(f["estado_reposicion"], 9), (f["producto"] or "").lower()))

    return {
        "tipo": tipo,
        "solo_reponer": solo_reponer,
        "deposito_principal_id": deposito_principal_id,
        "ubicaciones": ubicaciones,
        "resumen": resumen,
        "filas": filas,
    }
