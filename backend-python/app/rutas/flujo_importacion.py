from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas_logistica import normalizar_serial
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import NotaCredito, Venta, VentaDetalle
from app.modelos_logistica import (
    Compra,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    HistorialProcesoEquipo,
    MovimientoInventario,
    OrigenCompra,
    Tercero,
    TipoMovimientoInventario,
    Traslado,
    TrasladoDetalle,
)
from app.modelos_operaciones import DevolucionGarantia
from app.modelos_taller import (
    CasoPostventa,
    OrdenRecepcionTecnica,
    Preparacion,
    PreparacionComponente,
    RepuestoSolicitado,
)
from app.rutas.logistica import generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual, puede_ver_costos, requerir_roles

enrutador = APIRouter(tags=["Importación, Recepción, Procesos y Trazabilidad"])

ROLES_LOGISTICA = (RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.LOGISTICA)
ROLES_TALLER = (RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION, RolUsuario.TECNICO, RolUsuario.LOGISTICA)

MAPA_PROCESO_INICIAL: dict[str, str] = {
    "REVISION": EstadoEquipo.PENDIENTE_REVISION.value,
    "PENDIENTE_REVISION": EstadoEquipo.PENDIENTE_REVISION.value,
    "PREPARACION": EstadoEquipo.POR_PREPARAR.value,
    "POR_PREPARAR": EstadoEquipo.POR_PREPARAR.value,
    "EN_PREPARACION": EstadoEquipo.EN_PREPARACION.value,
    "HOSPITAL": EstadoEquipo.HOSPITAL.value,
    "CEMENTERIO": EstadoEquipo.CEMENTERIO.value,
    "LISTO": EstadoEquipo.LISTO.value,
    "DISPONIBLE": EstadoEquipo.LISTO.value,
}

ETIQUETA_PROCESO: dict[str, str] = {
    EstadoEquipo.EN_TRANSITO.value: "En Tránsito",
    EstadoEquipo.PENDIENTE_REVISION.value: "Revisión",
    EstadoEquipo.POR_PREPARAR.value: "Preparación",
    EstadoEquipo.EN_PREPARACION.value: "En Preparación",
    EstadoEquipo.HOSPITAL.value: "Hospital",
    EstadoEquipo.CEMENTERIO.value: "Cementerio",
    EstadoEquipo.LISTO.value: "Disponible",
    EstadoEquipo.VENDIDO.value: "Vendido",
    EstadoEquipo.EN_GARANTIA.value: "En Garantía",
}


def _q2(val: Decimal | float | int | None) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(val: Decimal | float | int | None) -> float:
    return float(_q2(val))


def _normalizar_proceso(valor: str) -> str:
    clave = (valor or "").strip().upper().replace("Ó", "O").replace("Í", "I")
    if clave not in MAPA_PROCESO_INICIAL:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Proceso '{valor}' inválido. Usa: REVISION, PREPARACION, HOSPITAL o CEMENTERIO.",
        )
    return MAPA_PROCESO_INICIAL[clave]


def _serializar_compra_internacional(c: Compra, incluir_costos: bool) -> dict[str, Any]:
    recibidos = len(c.equipos or [])
    esperados = int(getattr(c, "cantidad_equipos_esperados", 0) or 0) or recibidos
    pendientes = max(0, esperados - recibidos)
    subtotal_miami = _q2(
        getattr(c, "subtotal_miami_usd", None)
        or (Decimal(c.monto_mercancia_usd or 0) + Decimal(getattr(c, "taxes_usd", 0) or 0) + Decimal(getattr(c, "envio_miami_usd", 0) or 0))
    )
    envio_vzla = _q2(getattr(c, "envio_venezuela_usd", 0))
    total_aterrizado = _q2(
        getattr(c, "costo_total_aterrizado_usd", None)
        or (subtotal_miami + envio_vzla)
    )
    out: dict[str, Any] = {
        "id": c.id,
        "numero_compra": c.numero_compra,
        "origen": c.origen,
        "fecha": c.fecha.isoformat(),
        "proveedor_id": c.proveedor_id,
        "proveedor": c.proveedor.nombre if c.proveedor else (c.proveedor_nombre or "Sin proveedor"),
        "factura_orden": c.factura_orden,
        "tracking_guia": c.tracking_guia,
        "descripcion_lote": getattr(c, "descripcion_lote", "") or c.nota or "",
        "cantidad_equipos_esperados": esperados,
        "equipos_recibidos": recibidos,
        "equipos_pendientes": pendientes,
        "estado": c.estado,
        "estado_etiqueta": (
            "Recibida"
            if c.estado == EstadoCompra.RECIBIDA.value
            else ("Recibida Parcial" if c.estado == EstadoCompra.RECIBIDA_PARCIAL.value else "En Tránsito / Por Recibir")
        ),
        "nota": c.nota,
    }
    if incluir_costos:
        out.update(
            {
                "monto_mercancia_usd": _r2(c.monto_mercancia_usd),
                "taxes_usd": _r2(getattr(c, "taxes_usd", 0)),
                "envio_miami_usd": _r2(getattr(c, "envio_miami_usd", 0)),
                "subtotal_miami_usd": _r2(subtotal_miami),
                "envio_venezuela_usd": _r2(envio_vzla),
                "costo_total_aterrizado_usd": _r2(total_aterrizado),
                "primer_costo_estimado_usd": _r2(total_aterrizado / Decimal(esperados)) if esperados > 0 else 0.0,
            }
        )
    return out


# ==============================================================================
# 1. COMPRAS INTERNACIONALES (CARGA INICIAL DE LOTE SIN SERIALES)
# ==============================================================================

class CompraInternacionalLoteEntrada(BaseModel):
    proveedor_id: int | None = None
    proveedor_nombre: str = Field(default="", max_length=160)
    factura_orden: str = Field(default="", max_length=100)
    fecha: date | None = None
    descripcion_lote: str = Field(min_length=2, max_length=1000)
    cantidad_equipos_esperados: int = Field(gt=0, le=5000)
    monto_mercancia_usd: Decimal = Field(gt=Decimal("0"))
    taxes_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    envio_miami_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    tracking_guia: str = Field(default="", max_length=120)
    nota: str = Field(default="", max_length=1000)


@enrutador.get("/api/logistica/compras/internacionales")
@enrutador.get("/api/importaciones/lotes")
def listar_compras_internacionales(
    estado: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    incluir_costos = puede_ver_costos(usuario_actual.rol)
    q = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor), joinedload(Compra.equipos))
        .filter(Compra.origen == OrigenCompra.IMPORTACION.value)
    )
    if estado:
        q = q.filter(Compra.estado == estado.upper())
    filas = q.order_by(Compra.id.desc()).limit(100).all()
    return [_serializar_compra_internacional(c, incluir_costos) for c in filas]


@enrutador.post("/api/logistica/compras/internacional", status_code=status.HTTP_201_CREATED)
@enrutador.post("/api/importaciones/lotes", status_code=status.HTTP_201_CREATED)
def crear_compra_internacional_lote(
    datos: CompraInternacionalLoteEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra una compra internacional a nivel de lote (sin exigir seriales todavía)."""
    prov_nombre = datos.proveedor_nombre.strip()
    if datos.proveedor_id is not None:
        prov = bd.query(Tercero).filter(Tercero.id == datos.proveedor_id).first()
        if prov is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Proveedor no encontrado.")
        if not prov_nombre:
            prov_nombre = prov.nombre

    fecha_op = datos.fecha or obtener_fecha_hoy()
    monto = _q2(datos.monto_mercancia_usd)
    taxes = _q2(datos.taxes_usd)
    envio_miami = _q2(datos.envio_miami_usd)
    subtotal_miami = _q2(monto + taxes + envio_miami)

    numero = generar_correlativo(bd, Compra, Compra.numero_compra, "CMP")
    compra = Compra(
        numero_compra=numero,
        origen=OrigenCompra.IMPORTACION.value,
        proveedor_id=datos.proveedor_id,
        proveedor_nombre=prov_nombre,
        fecha=fecha_op,
        factura_orden=datos.factura_orden.strip(),
        tracking_guia=datos.tracking_guia.strip(),
        descripcion_lote=datos.descripcion_lote.strip(),
        cantidad_equipos_esperados=datos.cantidad_equipos_esperados,
        monto_mercancia_usd=monto,
        taxes_usd=taxes,
        envio_miami_usd=envio_miami,
        envio_venezuela_usd=Decimal("0.00"),
        subtotal_miami_usd=subtotal_miami,
        costo_total_aterrizado_usd=subtotal_miami,
        envio_usd=envio_miami,
        otros_gastos_usd=taxes,
        estado=EstadoCompra.PENDIENTE.value,
        nota=datos.nota.strip() or datos.descripcion_lote.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(compra)
    bd.commit()
    bd.refresh(compra)
    return _serializar_compra_internacional(compra, puede_ver_costos(usuario_actual.rol))


# ==============================================================================
# 2. RECEPCIÓN EN VENEZUELA (DESGLOSE POR SERIAL + PRIMER COSTO ATERRIZADO)
# ==============================================================================

class EquipoRecepcionEntrada(BaseModel):
    serial: str = Field(min_length=2, max_length=100)
    articulo_id: int | None = None
    modelo: str = Field(min_length=1, max_length=160)
    configuracion: str = Field(default="", max_length=255)
    categoria: str = Field(default="Laptop", max_length=100)
    grado_estetico: str = Field(default="", max_length=30)
    ubicacion_id: int
    proceso_inicial: Literal["REVISION", "PREPARACION", "HOSPITAL", "CEMENTERIO", "PENDIENTE_REVISION", "POR_PREPARAR"]
    primer_costo_usd: Decimal | None = Field(default=None, gt=Decimal("0"))
    precio_promo_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    nota: str = Field(default="", max_length=500)

    @field_validator("serial")
    @classmethod
    def validar_serial(cls, v: str) -> str:
        return normalizar_serial(v)


class RecepcionVenezuelaEntrada(BaseModel):
    envio_venezuela_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    fecha_recepcion: date | None = None
    equipos: list[EquipoRecepcionEntrada] = Field(min_length=1)


@enrutador.post("/api/logistica/compras/{compra_id}/recibir-venezuela", status_code=status.HTTP_201_CREATED)
@enrutador.post("/api/importaciones/lotes/{compra_id}/recibir", status_code=status.HTTP_201_CREATED)
def recibir_compra_internacional_venezuela(
    compra_id: int,
    datos: RecepcionVenezuelaEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Recibe parcial o totalmente una compra internacional, desglosa por serial y calcula Primer Costo."""
    compra = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor), joinedload(Compra.equipos))
        .filter(Compra.id == compra_id)
        .first()
    )
    if compra is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compra internacional no encontrada.")
    if compra.origen != OrigenCompra.IMPORTACION.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este flujo de recepción en Venezuela aplica solo a compras de origen IMPORTACION.",
        )

    existentes_en_lote = len(compra.equipos or [])
    esperados = int(getattr(compra, "cantidad_equipos_esperados", 0) or 0) or (existentes_en_lote + len(datos.equipos))
    if existentes_en_lote + len(datos.equipos) > esperados:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Se intentan recibir {len(datos.equipos)} equipos pero solo faltan "
                f"{max(0, esperados - existentes_en_lote)} por recibir en este lote (esperados: {esperados})."
            ),
        )

    # Validar seriales únicos en el payload y en toda la BD
    vistos: set[str] = set()
    ubicaciones_ids: set[int] = set()
    for eq in datos.equipos:
        if eq.serial in vistos:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El serial '{eq.serial}' está duplicado en esta recepción.",
            )
        vistos.add(eq.serial)
        if bd.query(Equipo.id).filter(Equipo.serial == eq.serial).first() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"El serial '{eq.serial}' ya existe en el inventario. No se permiten duplicados.",
            )
        ubicaciones_ids.add(eq.ubicacion_id)

    sucs = {s.id: s for s in bd.query(Sucursal).filter(Sucursal.id.in_(ubicaciones_ids)).all()}
    for uid in ubicaciones_ids:
        if uid not in sucs:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Ubicación ID {uid} no encontrada.")

    # Calcular costo total aterrizado del lote
    subtotal_miami = _q2(
        getattr(compra, "subtotal_miami_usd", None)
        or (Decimal(compra.monto_mercancia_usd or 0) + Decimal(getattr(compra, "taxes_usd", 0) or 0) + Decimal(getattr(compra, "envio_miami_usd", 0) or 0))
    )
    envio_vzla_total = _q2(Decimal(getattr(compra, "envio_venezuela_usd", 0) or 0) + Decimal(datos.envio_venezuela_usd or 0))
    costo_total_aterrizado = _q2(subtotal_miami + envio_vzla_total)

    compra.envio_venezuela_usd = envio_vzla_total
    compra.subtotal_miami_usd = subtotal_miami
    compra.costo_total_aterrizado_usd = costo_total_aterrizado
    compra.envio_usd = _q2(Decimal(getattr(compra, "envio_miami_usd", 0) or 0) + envio_vzla_total)

    # Prorrateo base y validación de ajuste manual si aplica
    prorrateo_base = _q2(costo_total_aterrizado / Decimal(esperados)) if esperados > 0 else Decimal("0.00")
    flete_unit = _q2((Decimal(getattr(compra, "envio_miami_usd", 0) or 0) + envio_vzla_total) / Decimal(esperados)) if esperados > 0 else Decimal("0.00")

    costos_existentes = sum((_q2(e.primer_costo_usd or e.costo_compra_usd) for e in (compra.equipos or [])), Decimal("0.00"))
    es_cierre_lote = (existentes_en_lote + len(datos.equipos)) == esperados
    hay_manuales = any(eq.primer_costo_usd is not None for eq in datos.equipos)

    primeros_costos: list[Decimal] = []
    if hay_manuales:
        for eq in datos.equipos:
            primeros_costos.append(_q2(eq.primer_costo_usd) if eq.primer_costo_usd is not None else prorrateo_base)
        if es_cierre_lote:
            suma_total = _q2(costos_existentes + sum(primeros_costos, Decimal("0.00")))
            if abs(suma_total - costo_total_aterrizado) > Decimal("0.05"):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"La suma de Primer Costo por serial (${suma_total:,.2f}) no cuadra con el "
                        f"Costo Total Aterrizado del lote (${costo_total_aterrizado:,.2f}). "
                        f"Ajusta los costos manuales para que la diferencia sea <= $0.05."
                    ),
                )
    else:
        # Prorrateo exacto con ajuste de redondeo en el último equipo si se cierra el lote
        acum = costos_existentes
        for idx, _eq in enumerate(datos.equipos):
            if es_cierre_lote and idx == len(datos.equipos) - 1:
                primeros_costos.append(_q2(costo_total_aterrizado - acum))
            else:
                primeros_costos.append(prorrateo_base)
                acum += prorrateo_base

    fecha_rec = datos.fecha_recepcion or obtener_fecha_hoy()
    creados: list[dict[str, Any]] = []

    for eq_in, primer_costo in zip(datos.equipos, primeros_costos):
        estado_destino = _normalizar_proceso(eq_in.proceso_inicial)
        costo_merc_unit = max(Decimal("0.00"), _q2(primer_costo - flete_unit))
        equipo = Equipo(
            serial=eq_in.serial,
            articulo_id=eq_in.articulo_id,
            compra_id=compra.id,
            modelo=eq_in.modelo.strip(),
            configuracion=eq_in.configuracion.strip(),
            categoria=eq_in.categoria.strip() or "Laptop",
            grado_estetico=eq_in.grado_estetico.strip(),
            proceso_inicial=estado_destino,
            ubicacion_id=eq_in.ubicacion_id,
            estado=estado_destino,
            costo_compra_usd=costo_merc_unit,
            costo_flete_usd=flete_unit,
            costo_taller_usd=Decimal("0.00"),
            primer_costo_usd=primer_costo,
            costo_componentes_usd=Decimal("0.00"),
            comision_preparacion_usd=Decimal("0.00"),
            costo_final_usd=primer_costo,
            precio_promo_usd=_q2(eq_in.precio_promo_usd),
            recibido_por_id=usuario_actual.id,
            fecha_recepcion=fecha_rec,
            nota=eq_in.nota.strip(),
        )
        bd.add(equipo)
        bd.flush()

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                articulo_id=equipo.articulo_id,
                equipo_id=equipo.id,
                sucursal_id=equipo.ubicacion_id,
                cantidad=1,
                costo_unitario_usd=primer_costo,
                documento_ref=compra.numero_compra,
                motivo=f"Recepción en Venezuela ({compra.numero_compra}) → {ETIQUETA_PROCESO.get(estado_destino, estado_destino)}",
                usuario_id=usuario_actual.id,
            )
        )
        bd.add(
            HistorialProcesoEquipo(
                equipo_id=equipo.id,
                estado_anterior=EstadoEquipo.EN_TRANSITO.value,
                estado_nuevo=estado_destino,
                usuario_id=usuario_actual.id,
                nota=eq_in.nota.strip() or f"Recibido en {sucs[eq_in.ubicacion_id].nombre} · Primer Costo ${primer_costo:,.2f}",
            )
        )
        creados.append(
            {
                "id": equipo.id,
                "serial": equipo.serial,
                "modelo": equipo.modelo,
                "estado": equipo.estado,
                "proceso_inicial": ETIQUETA_PROCESO.get(estado_destino, estado_destino),
                "ubicacion": sucs[eq_in.ubicacion_id].nombre,
                "primer_costo_usd": _r2(primer_costo),
                "costo_final_usd": _r2(primer_costo),
            }
        )

    compra.estado = EstadoCompra.RECIBIDA.value if es_cierre_lote else EstadoCompra.RECIBIDA_PARCIAL.value
    bd.commit()

    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "estado_compra": compra.estado,
        "subtotal_miami_usd": _r2(subtotal_miami),
        "envio_venezuela_usd": _r2(envio_vzla_total),
        "costo_total_aterrizado_usd": _r2(costo_total_aterrizado),
        "equipos_creados": creados,
    }


# ==============================================================================
# 3. CAMBIO DE PROCESO DE EQUIPO (REVISIÓN / PREPARACIÓN / HOSPITAL / CEMENTERIO / LISTO)
# ==============================================================================

class CambioProcesoEquipoEntrada(BaseModel):
    estado_nuevo: Literal[
        "REVISION",
        "PENDIENTE_REVISION",
        "PREPARACION",
        "POR_PREPARAR",
        "EN_PREPARACION",
        "HOSPITAL",
        "CEMENTERIO",
        "LISTO",
        "DISPONIBLE",
    ]
    nota: str = Field(default="", max_length=500)


@enrutador.patch("/api/taller/equipos/{equipo_id}/proceso")
def cambiar_proceso_equipo(
    equipo_id: int,
    datos: CambioProcesoEquipoEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_TALLER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Cambia el proceso de un equipo (Revisión, Preparación, Hospital, Cementerio o Disponible) y registra historial."""
    equipo = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if equipo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Equipo no encontrado.")
    if equipo.estado == EstadoEquipo.VENDIDO.value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No se puede cambiar el proceso de un equipo VENDIDO.")

    estado_ant = equipo.estado
    estado_nuevo = _normalizar_proceso(datos.estado_nuevo)

    # Recalcular costo_final_usd de forma consistente
    primer_costo = _q2(equipo.primer_costo_usd) if (equipo.primer_costo_usd and equipo.primer_costo_usd > 0) else _q2(Decimal(equipo.costo_compra_usd or 0) + Decimal(equipo.costo_flete_usd or 0))
    costo_comp = _q2(equipo.costo_componentes_usd or 0)
    comision_prep = _q2(equipo.comision_preparacion_usd or 0)
    if costo_comp == 0 and comision_prep == 0 and equipo.costo_taller_usd and equipo.costo_taller_usd > 0:
        costo_final = _q2(primer_costo + Decimal(equipo.costo_taller_usd))
    else:
        costo_final = _q2(primer_costo + costo_comp + comision_prep)

    equipo.estado = estado_nuevo
    equipo.costo_final_usd = costo_final
    if datos.nota.strip():
        equipo.nota = datos.nota.strip()

    bd.add(
        HistorialProcesoEquipo(
            equipo_id=equipo.id,
            estado_anterior=estado_ant,
            estado_nuevo=estado_nuevo,
            usuario_id=usuario_actual.id,
            nota=datos.nota.strip() or f"Cambio de proceso: {ETIQUETA_PROCESO.get(estado_ant, estado_ant)} → {ETIQUETA_PROCESO.get(estado_nuevo, estado_nuevo)}",
        )
    )
    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.TALLER.value,
            articulo_id=equipo.articulo_id,
            equipo_id=equipo.id,
            sucursal_id=equipo.ubicacion_id,
            cantidad=0,
            costo_unitario_usd=Decimal("0.00"),
            documento_ref=f"PROC-{equipo.id}",
            motivo=f"Proceso {ETIQUETA_PROCESO.get(estado_ant, estado_ant)} → {ETIQUETA_PROCESO.get(estado_nuevo, estado_nuevo)}",
            usuario_id=usuario_actual.id,
        )
    )
    bd.commit()

    return {
        "equipo_id": equipo.id,
        "serial": equipo.serial,
        "estado_anterior": estado_ant,
        "estado_nuevo": estado_nuevo,
        "estado_etiqueta": ETIQUETA_PROCESO.get(estado_nuevo, estado_nuevo),
        "primer_costo_usd": _r2(primer_costo),
        "costo_componentes_usd": _r2(costo_comp),
        "comision_preparacion_usd": _r2(comision_prep),
        "costo_final_usd": _r2(costo_final),
    }


# ==============================================================================
# 4. TRAZABILIDAD TOTAL POR SERIAL (HOJA DE VIDA DEL EQUIPO)
# ==============================================================================

@enrutador.get("/api/inventario/trazabilidad/{serial}")
def trazabilidad_total_serial(
    serial: str,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Hoja de vida completa en orden cronológico + desglose financiero por serial."""
    serial_norm = normalizar_serial(serial)
    incluir_costos = puede_ver_costos(usuario_actual.rol)

    equipo = (
        bd.query(Equipo)
        .options(
            joinedload(Equipo.articulo),
            joinedload(Equipo.compra).joinedload(Compra.proveedor),
            joinedload(Equipo.ubicacion),
            joinedload(Equipo.recibido_por),
        )
        .filter(Equipo.serial == serial_norm)
        .first()
    )
    if equipo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No existe ningún equipo registrado con el serial '{serial_norm}'.",
        )

    primer_costo = (
        _q2(equipo.primer_costo_usd)
        if (equipo.primer_costo_usd and equipo.primer_costo_usd > 0)
        else _q2(Decimal(equipo.costo_compra_usd or 0) + Decimal(equipo.costo_flete_usd or 0))
    )

    # 1. Compra Internacional
    compra_info: dict[str, Any] | None = None
    if equipo.compra is not None:
        c = equipo.compra
        sub_miami = _q2(
            getattr(c, "subtotal_miami_usd", None)
            or (Decimal(c.monto_mercancia_usd or 0) + Decimal(getattr(c, "taxes_usd", 0) or 0) + Decimal(getattr(c, "envio_miami_usd", 0) or 0))
        )
        env_vzla = _q2(getattr(c, "envio_venezuela_usd", 0))
        total_at = _q2(getattr(c, "costo_total_aterrizado_usd", None) or (sub_miami + env_vzla))
        compra_info = {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "origen": c.origen,
            "fecha": c.fecha.isoformat(),
            "proveedor": c.proveedor.nombre if c.proveedor else (c.proveedor_nombre or "Sin proveedor"),
            "factura_orden": c.factura_orden,
            "tracking_guia": c.tracking_guia,
            "descripcion_lote": getattr(c, "descripcion_lote", "") or c.nota or "",
            "cantidad_equipos_esperados": int(getattr(c, "cantidad_equipos_esperados", 0) or 0),
        }
        if incluir_costos:
            compra_info.update(
                {
                    "monto_mercancia_usd": _r2(c.monto_mercancia_usd),
                    "taxes_usd": _r2(getattr(c, "taxes_usd", 0)),
                    "envio_miami_usd": _r2(getattr(c, "envio_miami_usd", 0)),
                    "subtotal_miami_usd": _r2(sub_miami),
                    "envio_venezuela_usd": _r2(env_vzla),
                    "costo_total_aterrizado_usd": _r2(total_at),
                }
            )

    # 2. Recepción
    recepcion_info: dict[str, Any] = {
        "fecha_recepcion": equipo.fecha_recepcion.isoformat() if equipo.fecha_recepcion else equipo.creado_en.date().isoformat(),
        "ubicacion_actual": equipo.ubicacion.nombre if equipo.ubicacion else None,
        "recibido_por": equipo.recibido_por.nombre if equipo.recibido_por else None,
        "grado_estetico": getattr(equipo, "grado_estetico", "") or "",
        "proceso_inicial": ETIQUETA_PROCESO.get(getattr(equipo, "proceso_inicial", "") or "", getattr(equipo, "proceso_inicial", "") or ""),
        "nota": equipo.nota,
    }
    if incluir_costos:
        recepcion_info["primer_costo_usd"] = _r2(primer_costo)

    # 3. Historial de Procesos
    hist_rows = (
        bd.query(HistorialProcesoEquipo)
        .options(joinedload(HistorialProcesoEquipo.usuario))
        .filter(HistorialProcesoEquipo.equipo_id == equipo.id)
        .order_by(HistorialProcesoEquipo.creado_en.asc(), HistorialProcesoEquipo.id.asc())
        .all()
    )
    historial_procesos = [
        {
            "id": h.id,
            "fecha": h.creado_en.isoformat(),
            "estado_anterior": ETIQUETA_PROCESO.get(h.estado_anterior, h.estado_anterior),
            "estado_nuevo": ETIQUETA_PROCESO.get(h.estado_nuevo, h.estado_nuevo),
            "estado_nuevo_codigo": h.estado_nuevo,
            "usuario": h.usuario.nombre if h.usuario else None,
            "nota": h.nota,
        }
        for h in hist_rows
    ]

    # 4. Preparaciones y Componentes Agregados
    preps = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.tecnico),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
        .filter(Preparacion.equipo_id == equipo.id)
        .order_by(Preparacion.fecha.asc(), Preparacion.id.asc())
        .all()
    )
    preparaciones_lista: list[dict[str, Any]] = []
    componentes_lista: list[dict[str, Any]] = []
    total_componentes_calc = Decimal("0.00")
    total_comision_calc = Decimal("0.00")

    for pr in preps:
        com_pr = _q2(pr.pago_tecnico_usd)
        total_comision_calc += com_pr
        comps_pr = []
        for pc in pr.componentes:
            sub_pc = _q2(Decimal(pc.costo_unitario_snapshot_usd or 0) * Decimal(pc.cantidad or 1))
            total_componentes_calc += sub_pc
            item_comp = {
                "preparacion_id": pr.id,
                "fecha": pr.fecha.isoformat(),
                "sku": pc.articulo.sku if pc.articulo else "",
                "descripcion": pc.articulo.descripcion if pc.articulo else "Componente",
                "cantidad": pc.cantidad,
                **({"costo_unitario_usd": _r2(pc.costo_unitario_snapshot_usd), "subtotal_usd": _r2(sub_pc)} if incluir_costos else {}),
            }
            comps_pr.append(item_comp)
            componentes_lista.append(item_comp)
        preparaciones_lista.append(
            {
                "id": pr.id,
                "fecha": pr.fecha.isoformat(),
                "tecnico": pr.tecnico.nombre if pr.tecnico else None,
                "tipo": pr.tipo,
                "resultado": ETIQUETA_PROCESO.get(pr.resultado, pr.resultado),
                "nota": pr.nota,
                **({"comision_preparacion_usd": _r2(com_pr)} if incluir_costos else {}),
                "componentes": comps_pr,
            }
        )

    costo_comp_final = _q2(equipo.costo_componentes_usd) if (equipo.costo_componentes_usd and equipo.costo_componentes_usd > 0) else total_componentes_calc
    comision_final = _q2(equipo.comision_preparacion_usd) if (equipo.comision_preparacion_usd and equipo.comision_preparacion_usd > 0) else total_comision_calc
    costo_final = (
        _q2(equipo.costo_final_usd)
        if (equipo.costo_final_usd and equipo.costo_final_usd > 0)
        else _q2(primer_costo + costo_comp_final + comision_final)
    )

    preparacion_y_costos: dict[str, Any] = {
        "preparaciones": preparaciones_lista,
        "componentes_agregados": componentes_lista,
    }
    if incluir_costos:
        preparacion_y_costos["resumen_costos"] = {
            "primer_costo_usd": _r2(primer_costo),
            "total_componentes_usd": _r2(costo_comp_final),
            "total_comision_preparacion_usd": _r2(comision_final),
            "costo_final_usd": _r2(costo_final),
        }

    # 5. Traslados
    traslados_rows = (
        bd.query(TrasladoDetalle)
        .options(
            joinedload(TrasladoDetalle.traslado).joinedload(Traslado.origen),
            joinedload(TrasladoDetalle.traslado).joinedload(Traslado.destino),
        )
        .filter(TrasladoDetalle.equipo_id == equipo.id)
        .order_by(TrasladoDetalle.id.asc())
        .all()
    )
    traslados_lista = [
        {
            "id": td.traslado.id,
            "numero_traslado": td.traslado.numero_traslado,
            "fecha_envio": td.traslado.fecha_envio.isoformat() if td.traslado.fecha_envio else None,
            "fecha_recepcion": td.traslado.fecha_recepcion.isoformat() if td.traslado.fecha_recepcion else None,
            "origen": td.traslado.origen.nombre if td.traslado.origen else None,
            "destino": td.traslado.destino.nombre if td.traslado.destino else None,
            "estado": td.traslado.estado,
        }
        for td in traslados_rows
        if td.traslado is not None
    ]

    # 6. Venta
    venta_det = (
        bd.query(VentaDetalle)
        .options(
            joinedload(VentaDetalle.venta).joinedload(Venta.sucursal),
            joinedload(VentaDetalle.venta).joinedload(Venta.asesor),
            joinedload(VentaDetalle.venta).joinedload(Venta.cliente),
        )
        .filter(VentaDetalle.equipo_id == equipo.id)
        .order_by(VentaDetalle.id.desc())
        .first()
    )
    venta_info: dict[str, Any] | None = None
    if venta_det is not None and venta_det.venta is not None:
        v = venta_det.venta
        precio_vta = _q2(venta_det.precio_promo_usd)
        costo_snap = _q2(venta_det.costo_total_snapshot_usd) if (venta_det.costo_total_snapshot_usd and venta_det.costo_total_snapshot_usd > 0) else costo_final
        ganancia = _q2(precio_vta - costo_snap)
        margen_pct = float((ganancia / precio_vta * Decimal("100")).quantize(Decimal("0.01"))) if precio_vta > 0 else 0.0
        venta_info = {
            "venta_id": v.id,
            "numero_venta": v.numero_venta,
            "fecha": v.fecha.isoformat(),
            "sucursal": v.sucursal.nombre if v.sucursal else None,
            "asesor": v.asesor.nombre if v.asesor else "Tienda",
            "cliente": v.cliente.nombre if v.cliente else "Cliente de Contado",
            "estado": v.estado,
            "sin_cargador": bool(getattr(v, "sin_cargador", False)),
            "motivo_sin_cargador": getattr(v, "motivo_sin_cargador", "") or "",
            "precio_venta_promo_usd": _r2(precio_vta),
            "precio_venta_regular_usd": _r2(venta_det.precio_regular_usd),
        }
        if incluir_costos:
            venta_info.update(
                {
                    "costo_final_usd": _r2(costo_snap),
                    "ganancia_real_usd": _r2(ganancia),
                    "margen_porcentaje": margen_pct,
                }
            )

    # 7. Incidentes Futuros (Post-venta: CasosPostventa, OrdenesRecepcionTecnica, Devoluciones/Garantias)
    incidentes: list[dict[str, Any]] = []

    casos = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.tecnico), joinedload(CasoPostventa.sucursal))
        .filter((CasoPostventa.equipo_id == equipo.id) | (CasoPostventa.serial_o_codigo == serial_norm))
        .order_by(CasoPostventa.fecha_ingreso.asc())
        .all()
    )
    for cs in casos:
        reps = bd.query(RepuestoSolicitado).filter(RepuestoSolicitado.caso_id == cs.id).all()
        incidentes.append(
            {
                "origen": "CASO_POSTVENTA",
                "tipo": cs.tipo,
                "documento": cs.numero_caso,
                "fecha": cs.fecha_ingreso.isoformat(),
                "sucursal": cs.sucursal.nombre if cs.sucursal else None,
                "falla_reportada": cs.falla_reportada,
                "tecnico": cs.tecnico.nombre if cs.tecnico else None,
                "repuestos_adicionales": [f"{r.descripcion_repuesto} (x{r.cantidad}, {r.estado})" for r in reps],
                "estado": cs.estado,
                "resolucion": cs.trabajo_realizado or cs.diagnostico or "",
            }
        )

    ordenes = (
        bd.query(OrdenRecepcionTecnica)
        .options(joinedload(OrdenRecepcionTecnica.tecnico_asignado), joinedload(OrdenRecepcionTecnica.sucursal))
        .filter((OrdenRecepcionTecnica.equipo_id == equipo.id) | (OrdenRecepcionTecnica.serial == serial_norm))
        .order_by(OrdenRecepcionTecnica.fecha_recepcion.asc())
        .all()
    )
    for o in ordenes:
        incidentes.append(
            {
                "origen": "ORDEN_RECEPCION",
                "tipo": o.tipo_orden,
                "documento": o.codigo,
                "fecha": o.fecha_recepcion.isoformat(),
                "sucursal": o.sucursal.nombre if o.sucursal else None,
                "falla_reportada": o.falla_declarada_cliente,
                "tecnico": o.tecnico_asignado.nombre if o.tecnico_asignado else None,
                "repuestos_adicionales": [],
                "estado": o.estado,
                "resolucion": o.solucion_aplicada or o.diagnostico_tecnico or "",
            }
        )

    devs = (
        bd.query(DevolucionGarantia)
        .filter(
            (DevolucionGarantia.equipo_origen_id == equipo.id)
            | (DevolucionGarantia.equipo_destino_id == equipo.id)
        )
        .order_by(DevolucionGarantia.fecha.asc())
        .all()
    )
    for dv in devs:
        incidentes.append(
            {
                "origen": "DEVOLUCION_GARANTIA",
                "tipo": dv.tipo_resolucion,
                "documento": dv.numero_operacion,
                "fecha": dv.fecha.isoformat(),
                "sucursal": None,
                "falla_reportada": dv.motivo,
                "tecnico": None,
                "repuestos_adicionales": [],
                "estado": dv.estado_reingreso_origen,
                "resolucion": dv.tipo_resolucion,
            }
        )

    ncs = bd.query(NotaCredito).filter(NotaCredito.equipo_id == equipo.id).order_by(NotaCredito.fecha.asc()).all()
    for nc in ncs:
        incidentes.append(
            {
                "origen": "NOTA_CREDITO",
                "tipo": "DEVOLUCION",
                "documento": nc.numero_nc,
                "fecha": nc.fecha.isoformat(),
                "sucursal": None,
                "falla_reportada": nc.motivo,
                "tecnico": None,
                "repuestos_adicionales": [],
                "estado": nc.estado_reingreso,
                "resolucion": f"Nota de Crédito por ${_r2(nc.monto_reconocido_promo_usd):,.2f}",
            }
        )

    # 8. Línea de tiempo unificada
    linea_tiempo: list[dict[str, Any]] = []
    if compra_info:
        linea_tiempo.append(
            {
                "fecha": compra_info["fecha"],
                "categoria": "COMPRA",
                "titulo": f"Compra Internacional {compra_info['numero_compra']}",
                "detalle": f"Proveedor: {compra_info['proveedor']} · {compra_info['descripcion_lote']}",
            }
        )
    linea_tiempo.append(
        {
            "fecha": recepcion_info["fecha_recepcion"],
            "categoria": "RECEPCION",
            "titulo": f"Recepción en Venezuela → {recepcion_info['proceso_inicial'] or ETIQUETA_PROCESO.get(equipo.estado, equipo.estado)}",
            "detalle": f"Ubicación: {recepcion_info['ubicacion_actual'] or '—'}" + (f" · Primer Costo: ${_r2(primer_costo):,.2f}" if incluir_costos else ""),
        }
    )
    for h in historial_procesos:
        es_estante = (h.get("nota") or "").startswith("Reestructuración Almacén Cristal")
        linea_tiempo.append(
            {
                "fecha": h["fecha"],
                "categoria": "ESTANTE" if es_estante else "PROCESO",
                "titulo": "Reubicación de Estante (Almacén Cristal)" if es_estante else f"Proceso: {h['estado_anterior']} → {h['estado_nuevo']}",
                "detalle": f"{h['nota']}" + (f" ({h['usuario']})" if h["usuario"] else ""),
            }
        )
    for pr in preparaciones_lista:
        linea_tiempo.append(
            {
                "fecha": pr["fecha"],
                "categoria": "PREPARACION",
                "titulo": f"Preparación #{pr['id']} → {pr['resultado']}",
                "detalle": f"Técnico: {pr['tecnico'] or '—'} · {len(pr['componentes'])} componente(s)" + (f" · Comisión: ${pr['comision_preparacion_usd']:,.2f}" if incluir_costos else ""),
            }
        )
    for tr in traslados_lista:
        linea_tiempo.append(
            {
                "fecha": tr["fecha_envio"] or "",
                "categoria": "TRASLADO",
                "titulo": f"Traslado {tr['numero_traslado']} ({tr['estado']})",
                "detalle": f"{tr['origen']} → {tr['destino']}",
            }
        )
    if venta_info:
        linea_tiempo.append(
            {
                "fecha": venta_info["fecha"],
                "categoria": "VENTA",
                "titulo": f"Venta {venta_info['numero_venta']} ({venta_info['sucursal']})",
                "detalle": f"Cliente: {venta_info['cliente']} · Precio: ${venta_info['precio_venta_promo_usd']:,.2f}" + (f" · Ganancia Real: ${venta_info['ganancia_real_usd']:,.2f}" if incluir_costos else ""),
            }
        )
    for inc in incidentes:
        linea_tiempo.append(
            {
                "fecha": inc["fecha"],
                "categoria": "POSTVENTA",
                "titulo": f"{inc['tipo']} {inc['documento']} ({inc['estado']})",
                "detalle": f"Falla: {inc['falla_reportada']}" + (f" · Resolución: {inc['resolucion']}" if inc["resolucion"] else ""),
            }
        )
    linea_tiempo.sort(key=lambda x: str(x.get("fecha") or ""))

    equipo_resumen: dict[str, Any] = {
        "id": equipo.id,
        "serial": equipo.serial,
        "modelo": equipo.modelo,
        "configuracion": equipo.configuracion,
        "categoria": equipo.categoria,
        "grado_estetico": getattr(equipo, "grado_estetico", "") or "",
        "estado": equipo.estado,
        "estado_etiqueta": ETIQUETA_PROCESO.get(equipo.estado, equipo.estado),
        "ubicacion": equipo.ubicacion.nombre if equipo.ubicacion else None,
        "estante_ubicacion": getattr(equipo, "estante_ubicacion", None) or None,
        "precio_promo_usd": _r2(equipo.precio_promo_usd),
    }
    if incluir_costos:
        equipo_resumen.update(
            {
                "primer_costo_usd": _r2(primer_costo),
                "costo_componentes_usd": _r2(costo_comp_final),
                "comision_preparacion_usd": _r2(comision_final),
                "costo_final_usd": _r2(costo_final),
            }
        )

    return {
        "equipo": equipo_resumen,
        "compra_internacional": compra_info,
        "recepcion": recepcion_info,
        "historial_procesos": historial_procesos,
        "preparacion_y_costos": preparacion_y_costos,
        "traslados": traslados_lista,
        "venta": venta_info,
        "incidentes_postventa": incidentes,
        "linea_tiempo": linea_tiempo,
    }


@enrutador.get("/api/inventario/trazabilidad-componente/{identificador}")
def obtener_trazabilidad_componente(
    identificador: str,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Kardex y trazabilidad total de un componente o accesorio (por ID o SKU):
    - Stock actual por sede/almacén y saldo global
    - Compras registradas
    - Instalaciones en equipos (con serial y modelo)
    - Componentes dañados / cambios por garantía
    - Movimientos cronológicos completos con saldo acumulado
    """
    from app.modelos import CatalogoPrecio, EstadoSucursal
    from app.modelos_contabilidad import EquipoComponenteInstalado
    from app.modelos_logistica import ComponenteDanado, CompraComponente

    raw = (identificador or "").strip()
    art: CatalogoArticulo | None = None
    if raw.isdigit():
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == int(raw)).first()
    if art is None:
        art = (
            bd.query(CatalogoArticulo)
            .filter(CatalogoArticulo.sku == raw.upper())
            .first()
        )
    if art is None:
        art = (
            bd.query(CatalogoArticulo)
            .filter(CatalogoArticulo.sku.ilike(f"%{raw}%"))
            .first()
        )
    if art is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No existe ningún componente/accesorio con SKU o ID '{raw}'.",
        )

    incluir_costos = puede_ver_costos(usuario_actual.rol)

    ult_precio = (
        bd.query(CatalogoPrecio)
        .filter(CatalogoPrecio.articulo_id == art.id)
        .order_by(CatalogoPrecio.fecha_vigencia.desc(), CatalogoPrecio.id.desc())
        .first()
    )

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    mapa_suc = {s.id: s.nombre for s in sucursales}

    movs = (
        bd.query(MovimientoInventario)
        .options(
            joinedload(MovimientoInventario.sucursal),
            joinedload(MovimientoInventario.usuario),
            joinedload(MovimientoInventario.equipo),
        )
        .filter(MovimientoInventario.articulo_id == art.id)
        .order_by(MovimientoInventario.fecha.asc(), MovimientoInventario.id.asc())
        .all()
    )

    stock_por_suc_map: dict[int, int] = {s.id: 0 for s in sucursales}
    saldo_acum = 0
    total_entradas = 0
    total_salidas = 0
    movimientos_out: list[dict[str, Any]] = []
    for m in movs:
        cant = int(m.cantidad or 0)
        saldo_acum += cant
        if cant > 0:
            total_entradas += cant
        elif cant < 0:
            total_salidas += abs(cant)
        if m.sucursal_id is not None:
            stock_por_suc_map[m.sucursal_id] = stock_por_suc_map.get(m.sucursal_id, 0) + cant
        item_m: dict[str, Any] = {
            "id": m.id,
            "fecha": m.fecha.isoformat() if m.fecha else None,
            "tipo": m.tipo,
            "sucursal_id": m.sucursal_id,
            "sucursal": m.sucursal.nombre if m.sucursal else (mapa_suc.get(m.sucursal_id or 0, "—")),
            "cantidad": cant,
            "saldo_despues": saldo_acum,
            "documento_ref": m.documento_ref or "",
            "motivo": m.motivo or "",
            "serial_equipo": m.equipo.serial if m.equipo else None,
            "usuario": m.usuario.nombre if m.usuario else "Sistema",
        }
        if incluir_costos:
            item_m["costo_unitario_usd"] = _r2(m.costo_unitario_usd or Decimal("0"))
        movimientos_out.append(item_m)

    movimientos_out.reverse()

    stock_por_sucursal = [
        {
            "sucursal_id": s.id,
            "sucursal": s.nombre,
            "stock": stock_por_suc_map.get(s.id, 0),
        }
        for s in sucursales
    ]

    # Compras registradas de este componente
    compras_comp = (
        bd.query(CompraComponente)
        .options(joinedload(CompraComponente.compra).joinedload(Compra.proveedor))
        .filter(CompraComponente.articulo_id == art.id)
        .order_by(CompraComponente.id.desc())
        .all()
    )
    compras_out: list[dict[str, Any]] = []
    for cc in compras_comp:
        cmp = cc.compra
        prov = ""
        if cmp:
            prov = (cmp.proveedor_nombre or "").strip() or (cmp.proveedor.nombre if cmp.proveedor else "")
        item_c: dict[str, Any] = {
            "compra_id": cc.compra_id,
            "numero_compra": cmp.numero_compra if cmp else f"Compra #{cc.compra_id}",
            "fecha": cmp.fecha.isoformat() if (cmp and cmp.fecha) else None,
            "proveedor": prov,
            "estado": cmp.estado if cmp else "",
            "cantidad": int(cc.cantidad or 0),
            "cantidad_recibida": int(cc.cantidad_recibida or 0),
        }
        if incluir_costos:
            cu = (cc.costo_unitario_usd or Decimal("0")) + (cc.costo_flete_unitario_usd or Decimal("0"))
            item_c["costo_unitario_usd"] = _r2(cu)
            item_c["subtotal_usd"] = _r2(cu * Decimal(cc.cantidad or 0))
        compras_out.append(item_c)

    # Instalaciones en equipos (EquipoComponenteInstalado)
    insts = (
        bd.query(EquipoComponenteInstalado)
        .options(
            joinedload(EquipoComponenteInstalado.equipo),
            joinedload(EquipoComponenteInstalado.instalado_por),
        )
        .filter(EquipoComponenteInstalado.articulo_id == art.id)
        .order_by(EquipoComponenteInstalado.id.desc())
        .limit(100)
        .all()
    )
    instalaciones_out: list[dict[str, Any]] = []
    for ins in insts:
        item_i: dict[str, Any] = {
            "id": ins.id,
            "fecha": ins.fecha.isoformat() if ins.fecha else None,
            "equipo_id": ins.equipo_id,
            "serial": ins.equipo.serial if ins.equipo else None,
            "modelo": ins.equipo.modelo if ins.equipo else "",
            "cantidad": int(ins.cantidad or 1),
            "instalado_por": ins.instalado_por.nombre if ins.instalado_por else "Taller",
        }
        if incluir_costos:
            item_i["costo_total_usd"] = _r2(ins.costo_total_usd or Decimal("0"))
        instalaciones_out.append(item_i)

    # Componentes dañados / cambios por garantía
    danados = (
        bd.query(ComponenteDanado)
        .options(
            joinedload(ComponenteDanado.equipo),
            joinedload(ComponenteDanado.sucursal_origen),
            joinedload(ComponenteDanado.sucursal_actual),
        )
        .filter(ComponenteDanado.articulo_id == art.id)
        .order_by(ComponenteDanado.id.desc())
        .limit(50)
        .all()
    )
    danados_out = [
        {
            "id": d.id,
            "codigo": d.codigo,
            "fecha": d.creado_en.isoformat() if d.creado_en else None,
            "serial_equipo": d.equipo.serial if d.equipo else None,
            "cantidad": int(d.cantidad or 1),
            "origen": d.sucursal_origen.nombre if d.sucursal_origen else "",
            "ubicacion_actual": d.sucursal_actual.nombre if d.sucursal_actual else "",
            "estado": d.estado,
            "motivo": d.motivo or "",
        }
        for d in danados
    ]

    art_info: dict[str, Any] = {
        "id": art.id,
        "sku": art.sku,
        "descripcion": art.descripcion,
        "tipo": art.tipo,
        "categoria": art.categoria or "General",
        "precio_promo_usd": _r2(ult_precio.precio_promo_usd) if ult_precio else 0.0,
    }
    if incluir_costos:
        art_info["costo_referencia_usd"] = (
            _r2(ult_precio.costo_referencia_usd) if (ult_precio and ult_precio.costo_referencia_usd) else 0.0
        )

    return {
        "articulo": art_info,
        "resumen": {
            "stock_total": saldo_acum,
            "total_entradas": total_entradas,
            "total_salidas": total_salidas,
            "total_movimientos": len(movimientos_out),
            "total_danados": sum(int(d["cantidad"]) for d in danados_out),
        },
        "stock_por_sucursal": stock_por_sucursal,
        "compras": compras_out,
        "instalaciones": instalaciones_out,
        "danados": danados_out,
        "movimientos": movimientos_out,
    }
