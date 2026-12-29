from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas_finanzas import ItemVentaEntrada, PagoVentaEntrada, VentaCrearEntrada
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_finanzas import OrigenVenta
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    HistorialProcesoEquipo,
    MovimientoInventario,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
)
from app.modelos_operaciones import (
    Cotizacion,
    CotizacionDetalle,
    EstadoCotizacion,
    ModalidadCotizacion,
)
from app.modelos_prestamos_inventario import (
    EstadoPrestamoInventario,
    PrestamoInventario,
    PrestamoItem,
    TipoDestinatarioPrestamo,
    TipoItemPrestamo,
)
from app.rutas.logistica import calcular_stock_componente
from app.rutas.operaciones import _obtener_tasa_actual
from app.rutas.ventas import (
    _ejecutar_creacion_venta,
    generar_correlativo_corto,
    obtener_fecha_hoy,
    obtener_precio_y_costo_articulo,
)
from app.seguridad import obtener_usuario_actual, requerir_roles
from app.servicios.pdf_prestamo import ETIQUETAS_TIPO_DEST, generar_pdf_nota_prestamo


enrutador = APIRouter(prefix="/api/prestamos", tags=["Préstamos de Equipos y Componentes"])

ROLES_PRESTAMOS = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.DIRECTOR,
    RolUsuario.ENCARGADO_TIENDA,
    RolUsuario.LIDER,
    RolUsuario.LIDER_VENTAS,
    RolUsuario.LOGISTICA,
)

ROLES_ANULAR_PRESTAMO = (
    RolUsuario.DIRECCION,
    RolUsuario.ADMINISTRACION,
    RolUsuario.DIRECTOR,
)

ESTADOS_EQUIPO_BLOQUEADOS = {
    EstadoEquipo.VENDIDO.value,
    EstadoEquipo.EN_PRESTAMO.value,
    EstadoEquipo.EN_TRANSITO.value,
    EstadoEquipo.RESERVADO.value,
    EstadoEquipo.CEMENTERIO.value,
    EstadoEquipo.DEVUELTO_CONSIGNANTE.value,
    EstadoEquipo.ENTREGADO_COMPENSACION.value,
}


# ---------------- Esquemas Pydantic ----------------

class PrestamoItemCrearEntrada(BaseModel):
    tipo_item: TipoItemPrestamo
    equipo_id: int | None = None
    serial: str = ""
    componente_id: int | None = None
    sku: str = ""
    cantidad_prestada: int = Field(default=1, ge=1, le=10000)
    estado_entrega: str = Field(default="OPERATIVO", max_length=40)


class PrestamoCrearEntrada(BaseModel):
    tipo_destinatario: TipoDestinatarioPrestamo = TipoDestinatarioPrestamo.CLIENTE
    destinatario_nombre: str = Field(min_length=2, max_length=180)
    destinatario_documento: str = Field(default="", max_length=60)
    destinatario_telefono: str = Field(default="", max_length=60)
    sede_origen_id: int
    fecha_prestamo: date | None = None
    fecha_estimada_devolucion: date
    mensaje: str = Field(default="", max_length=2000)
    nota: str = Field(default="", max_length=3000)
    items: list[PrestamoItemCrearEntrada] = Field(min_length=1)


class DevolucionItemEntrada(BaseModel):
    item_id: int
    cantidad_devolver: int = Field(ge=1, le=10000)
    con_novedad: bool = False
    estado_devolucion: str = Field(default="OPERATIVO", max_length=40)
    nota_devolucion: str = Field(default="", max_length=500)


class PrestamoDevolverEntrada(BaseModel):
    items: list[DevolucionItemEntrada] = Field(min_length=1)
    nota_general: str = Field(default="", max_length=1000)


class ConversionItemEntrada(BaseModel):
    item_id: int
    cantidad_convertir: int = Field(ge=1, le=10000)
    precio_unitario_usd: Decimal | None = Field(default=None, ge=0)


class PrestamoConvertirEntrada(BaseModel):
    destino: str = Field(pattern="^(PRENOTA|NOTA_VENTA)$")
    items: list[ConversionItemEntrada] = Field(min_length=1)
    cliente_id: int | None = None
    cliente_nombre: str = Field(default="", max_length=180)
    cliente_documento: str = Field(default="", max_length=60)
    cliente_telefono: str = Field(default="", max_length=60)
    asesor_id: int | None = None
    sucursal_id: int | None = None
    vigencia_horas: int = Field(default=48, ge=1, le=720)
    modalidad_precio: ModalidadCotizacion = ModalidadCotizacion.DIVISAS
    pagos: list[PagoVentaEntrada] = Field(default_factory=list)
    queda_con_saldo: bool = False
    sin_cargador: bool = True
    motivo_sin_cargador: str = Field(default="Conversión desde préstamo de inventario", max_length=300)
    numero_orden_cashea: str = Field(default="", max_length=80)
    nota: str = Field(default="", max_length=1000)


class PrestamoAnularEntrada(BaseModel):
    motivo: str = Field(default="Anulación administrativa", min_length=3, max_length=500)


# ---------------- Helpers ----------------

def _pendiente_item(it: PrestamoItem) -> int:
    return max(0, int(it.cantidad_prestada) - int(it.cantidad_devuelta) - int(it.cantidad_convertida))


def _estado_efectivo(prestamo: PrestamoInventario, hoy: date) -> str:
    if prestamo.estado in (
        EstadoPrestamoInventario.DEVUELTO.value,
        EstadoPrestamoInventario.CONVERTIDO_PRENOTA.value,
        EstadoPrestamoInventario.CONVERTIDO_VENTA.value,
        EstadoPrestamoInventario.ANULADO.value,
    ):
        return prestamo.estado
    pendientes = sum(_pendiente_item(i) for i in prestamo.items)
    if pendientes > 0 and prestamo.fecha_estimada_devolucion < hoy:
        return EstadoPrestamoInventario.VENCIDO.value
    return prestamo.estado


def construir_mensaje_whatsapp(prestamo: PrestamoInventario) -> dict[str, str]:
    sede = prestamo.sede_origen.nombre if prestamo.sede_origen else "MegaLaptop"
    tipo_dest = ETIQUETAS_TIPO_DEST.get(prestamo.tipo_destinatario, prestamo.tipo_destinatario)
    lineas_items = []
    for it in prestamo.items:
        if it.tipo_item == TipoItemPrestamo.EQUIPO.value:
            lineas_items.append(
                f"• [Equipo] {it.descripcion} · Serial: {it.serial} ({it.estado_entrega})"
            )
        else:
            lineas_items.append(
                f"• [Componente] {it.descripcion} ({it.sku}) · Cant: {it.cantidad_prestada}"
            )

    partes = [
        f"*NOTA DE PRÉSTAMO {prestamo.codigo} — MEGALAPTOP C.A.*",
        f"Sede: {sede}",
        f"Destinatario: {prestamo.destinatario_nombre} ({tipo_dest})",
        f"Fecha entrega: {prestamo.fecha_prestamo.strftime('%d/%m/%Y')}",
        f"Retorno estimado: {prestamo.fecha_estimada_devolucion.strftime('%d/%m/%Y')}",
        "",
        "*Ítems entregados:*",
        *lineas_items,
    ]
    if (prestamo.mensaje or "").strip():
        partes.extend(["", f"Mensaje: {prestamo.mensaje.strip()}"])
    if (prestamo.nota or "").strip():
        partes.extend(["", f"Nota / Observaciones: {prestamo.nota.strip()}"])

    texto = "\n".join(partes)
    tel_limpio = re.sub(r"\D+", "", prestamo.destinatario_telefono or "")
    if tel_limpio.startswith("0") and len(tel_limpio) == 11:
        tel_limpio = "58" + tel_limpio[1:]
    url_wa = (
        f"https://wa.me/{tel_limpio}?text={quote(texto)}"
        if tel_limpio
        else f"https://wa.me/?text={quote(texto)}"
    )
    return {
        "codigo": prestamo.codigo,
        "telefono": prestamo.destinatario_telefono or "",
        "mensaje_whatsapp": texto,
        "url_whatsapp": url_wa,
    }


def _serializar_prestamo(prestamo: PrestamoInventario, hoy: date) -> dict[str, Any]:
    estado_eff = _estado_efectivo(prestamo, hoy)
    items_out = []
    total_pendiente = 0
    for it in prestamo.items:
        pend = _pendiente_item(it)
        total_pendiente += pend
        precio_sug = 0.0
        if it.tipo_item == TipoItemPrestamo.EQUIPO.value and it.equipo is not None:
            precio_sug = float(it.equipo.precio_promo_usd or 0)
        elif it.componente is not None and it.componente.precios:
            precio_sug = float(it.componente.precios[0].precio_promo_usd or 0)
        items_out.append(
            {
                "id": it.id,
                "tipo_item": it.tipo_item,
                "equipo_id": it.equipo_id,
                "serial": it.serial,
                "componente_id": it.componente_id,
                "sku": it.sku,
                "descripcion": it.descripcion,
                "cantidad_prestada": it.cantidad_prestada,
                "cantidad_devuelta": it.cantidad_devuelta,
                "cantidad_convertida": it.cantidad_convertida,
                "cantidad_pendiente": pend,
                "estado_previo_equipo": it.estado_previo_equipo,
                "estado_entrega": it.estado_entrega,
                "estado_devolucion": it.estado_devolucion,
                "nota_devolucion": it.nota_devolucion,
                "precio_sugerido_usd": round(precio_sug, 2),
            }
        )

    msg_data = construir_mensaje_whatsapp(prestamo)
    return {
        "id": prestamo.id,
        "codigo": prestamo.codigo,
        "tipo_destinatario": prestamo.tipo_destinatario,
        "destinatario_nombre": prestamo.destinatario_nombre,
        "destinatario_documento": prestamo.destinatario_documento,
        "destinatario_telefono": prestamo.destinatario_telefono,
        "sede_origen_id": prestamo.sede_origen_id,
        "sede_origen": prestamo.sede_origen.nombre if prestamo.sede_origen else "",
        "responsable_id": prestamo.responsable_id,
        "responsable": prestamo.responsable.nombre if prestamo.responsable else "",
        "fecha_prestamo": prestamo.fecha_prestamo.isoformat(),
        "fecha_estimada_devolucion": prestamo.fecha_estimada_devolucion.isoformat(),
        "fecha_devolucion_real": (
            prestamo.fecha_devolucion_real.isoformat() if prestamo.fecha_devolucion_real else None
        ),
        "estado": estado_eff,
        "estado_guardado": prestamo.estado,
        "mensaje": prestamo.mensaje,
        "nota": prestamo.nota,
        "prenota_id": prestamo.prenota_id,
        "prenota_numero": prestamo.prenota.numero_cotizacion if prestamo.prenota else None,
        "nota_venta_id": prestamo.nota_venta_id,
        "nota_venta_numero": prestamo.nota_venta.numero_venta if prestamo.nota_venta else None,
        "cantidad_pendiente_total": total_pendiente,
        "mensaje_whatsapp": msg_data["mensaje_whatsapp"],
        "url_whatsapp": msg_data["url_whatsapp"],
        "creado_en": prestamo.creado_en.isoformat() if prestamo.creado_en else None,
        "items": items_out,
    }


def _cargar_prestamo(bd: Session, prestamo_id: int) -> PrestamoInventario:
    prestamo = (
        bd.query(PrestamoInventario)
        .options(
            joinedload(PrestamoInventario.sede_origen),
            joinedload(PrestamoInventario.responsable),
            joinedload(PrestamoInventario.prenota),
            joinedload(PrestamoInventario.nota_venta),
            joinedload(PrestamoInventario.items).joinedload(PrestamoItem.equipo),
            joinedload(PrestamoInventario.items)
            .joinedload(PrestamoItem.componente)
            .joinedload(CatalogoArticulo.precios),
        )
        .filter(PrestamoInventario.id == prestamo_id)
        .first()
    )
    if prestamo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Préstamo no encontrado.")
    return prestamo


def _resolver_o_crear_cliente(
    bd: Session,
    cliente_id: int | None,
    nombre: str,
    documento: str,
    telefono: str,
) -> Tercero:
    if cliente_id is not None:
        cli = bd.query(Tercero).filter(Tercero.id == cliente_id).first()
        if cli is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cliente no encontrado.")
        return cli

    doc_limpio = (documento or "").strip()
    nom_limpio = (nombre or "").strip() or "Cliente Préstamo"
    if doc_limpio:
        existente = (
            bd.query(Tercero)
            .filter(or_(Tercero.rif_cedula == doc_limpio, Tercero.documento == doc_limpio))
            .first()
        )
        if existente is not None:
            return existente

    existente_nom = (
        bd.query(Tercero)
        .filter(Tercero.nombre.ilike(nom_limpio))
        .first()
    )
    if existente_nom is not None:
        return existente_nom

    nuevo = Tercero(
        nombre=nom_limpio,
        tipo=TipoTercero.CLIENTE.value,
        rif_cedula=doc_limpio or f"PR-{int(datetime.now(timezone.utc).timestamp())}",
        telefono=(telefono or "").strip(),
        activo=True,
    )
    bd.add(nuevo)
    bd.flush()
    return nuevo


# ---------------- Endpoints ----------------

@enrutador.get("")
def listar_prestamos(
    estado: str | None = Query(default=None),
    tipo_destinatario: str | None = Query(default=None),
    sede_origen_id: int | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PRESTAMOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    consulta = (
        bd.query(PrestamoInventario)
        .options(
            joinedload(PrestamoInventario.sede_origen),
            joinedload(PrestamoInventario.responsable),
            joinedload(PrestamoInventario.prenota),
            joinedload(PrestamoInventario.nota_venta),
            joinedload(PrestamoInventario.items).joinedload(PrestamoItem.equipo),
            joinedload(PrestamoInventario.items)
            .joinedload(PrestamoItem.componente)
            .joinedload(CatalogoArticulo.precios),
        )
        .order_by(PrestamoInventario.id.desc())
    )
    if tipo_destinatario and tipo_destinatario.strip():
        consulta = consulta.filter(
            PrestamoInventario.tipo_destinatario == tipo_destinatario.strip().upper()
        )
    if sede_origen_id is not None:
        consulta = consulta.filter(PrestamoInventario.sede_origen_id == sede_origen_id)

    todos = consulta.all()
    serializados = [_serializar_prestamo(p, hoy) for p in todos]

    # KPIs sobre el universo (sin recortar por filtro de estado/búsqueda)
    kpi_activos = 0
    kpi_equipos = 0
    kpi_componentes = 0
    kpi_vencidos = 0
    for p in serializados:
        if p["estado"] in (
            EstadoPrestamoInventario.ACTIVO.value,
            EstadoPrestamoInventario.DEVUELTO_PARCIAL.value,
            EstadoPrestamoInventario.VENCIDO.value,
        ):
            kpi_activos += 1
            if p["estado"] == EstadoPrestamoInventario.VENCIDO.value:
                kpi_vencidos += 1
            for it in p["items"]:
                if it["tipo_item"] == TipoItemPrestamo.EQUIPO.value:
                    kpi_equipos += int(it["cantidad_pendiente"])
                else:
                    kpi_componentes += int(it["cantidad_pendiente"])

    filtrados = serializados
    if estado and estado.strip():
        est_up = estado.strip().upper()
        filtrados = [p for p in filtrados if p["estado"] == est_up]
    if busqueda and busqueda.strip():
        q = busqueda.strip().lower()
        filtrados = [
            p
            for p in filtrados
            if q in p["codigo"].lower()
            or q in p["destinatario_nombre"].lower()
            or q in (p["destinatario_documento"] or "").lower()
            or any(
                q in (it["serial"] or "").lower()
                or q in (it["sku"] or "").lower()
                or q in (it["descripcion"] or "").lower()
                for it in p["items"]
            )
        ]

    return {
        "kpis": {
            "prestamos_activos": kpi_activos,
            "equipos_en_prestamo": kpi_equipos,
            "componentes_prestados": kpi_componentes,
            "prestamos_vencidos": kpi_vencidos,
        },
        "prestamos": filtrados,
    }


@enrutador.get("/{prestamo_id}")
def obtener_prestamo(
    prestamo_id: int,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_PRESTAMOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    prestamo = _cargar_prestamo(bd, prestamo_id)
    return _serializar_prestamo(prestamo, obtener_fecha_hoy())


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_prestamo(
    datos: PrestamoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PRESTAMOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sede = bd.query(Sucursal).filter(Sucursal.id == datos.sede_origen_id).first()
    if sede is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sede de origen no encontrada.")

    fecha_p = datos.fecha_prestamo or obtener_fecha_hoy()
    if datos.fecha_estimada_devolucion < fecha_p:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha estimada de devolución no puede ser anterior a la fecha del préstamo.",
        )

    codigo = generar_correlativo_corto(bd, PrestamoInventario, PrestamoInventario.codigo, "PR")

    prestamo = PrestamoInventario(
        codigo=codigo,
        tipo_destinatario=datos.tipo_destinatario.value,
        destinatario_nombre=datos.destinatario_nombre.strip(),
        destinatario_documento=datos.destinatario_documento.strip(),
        destinatario_telefono=datos.destinatario_telefono.strip(),
        sede_origen_id=sede.id,
        responsable_id=usuario_actual.id,
        fecha_prestamo=fecha_p,
        fecha_estimada_devolucion=datos.fecha_estimada_devolucion,
        estado=EstadoPrestamoInventario.ACTIVO.value,
        mensaje=datos.mensaje.strip(),
        nota=datos.nota.strip(),
    )
    bd.add(prestamo)
    bd.flush()

    equipos_vistos: set[int] = set()
    stock_reservado_lote: dict[int, int] = {}

    for it_in in datos.items:
        if it_in.tipo_item == TipoItemPrestamo.EQUIPO:
            eq: Equipo | None = None
            if it_in.equipo_id is not None:
                eq = bd.query(Equipo).filter(Equipo.id == it_in.equipo_id).first()
            elif it_in.serial.strip():
                eq = (
                    bd.query(Equipo)
                    .filter(Equipo.serial == it_in.serial.strip().upper())
                    .first()
                )
            if eq is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Equipo no encontrado ({it_in.serial or it_in.equipo_id}).",
                )
            if eq.id in equipos_vistos:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El serial '{eq.serial}' está duplicado en la solicitud de préstamo.",
                )
            if eq.estado in ESTADOS_EQUIPO_BLOQUEADOS:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El serial '{eq.serial}' no está disponible para préstamo (estado actual: {eq.estado}).",
                )
            if eq.ubicacion_id != sede.id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El serial '{eq.serial}' no se encuentra en la sede de origen '{sede.nombre}'.",
                )

            equipos_vistos.add(eq.id)
            estado_prev = eq.estado
            eq.estado = EstadoEquipo.EN_PRESTAMO.value

            bd.add(
                PrestamoItem(
                    prestamo_id=prestamo.id,
                    tipo_item=TipoItemPrestamo.EQUIPO.value,
                    equipo_id=eq.id,
                    serial=eq.serial,
                    descripcion=eq.modelo or eq.serial,
                    cantidad_prestada=1,
                    cantidad_devuelta=0,
                    cantidad_convertida=0,
                    estado_previo_equipo=estado_prev,
                    estado_entrega=it_in.estado_entrega.strip() or "OPERATIVO",
                )
            )
            bd.add(
                HistorialProcesoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=estado_prev,
                    estado_nuevo=EstadoEquipo.EN_PRESTAMO.value,
                    usuario_id=usuario_actual.id,
                    nota=f"Préstamo {codigo} a {prestamo.destinatario_nombre} (retorno est. {prestamo.fecha_estimada_devolucion.isoformat()})",
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.PRESTAMO_SALIDA.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=sede.id,
                    cantidad=-1,
                    costo_unitario_usd=eq.costo_final_usd or eq.costo_compra_usd or Decimal("0"),
                    documento_ref=codigo,
                    motivo=f"Salida por préstamo {codigo} a {prestamo.destinatario_nombre}",
                    usuario_id=usuario_actual.id,
                )
            )
        else:
            art: CatalogoArticulo | None = None
            if it_in.componente_id is not None:
                art = (
                    bd.query(CatalogoArticulo)
                    .options(joinedload(CatalogoArticulo.precios))
                    .filter(CatalogoArticulo.id == it_in.componente_id)
                    .first()
                )
            elif it_in.sku.strip():
                art = (
                    bd.query(CatalogoArticulo)
                    .options(joinedload(CatalogoArticulo.precios))
                    .filter(CatalogoArticulo.sku == it_in.sku.strip().upper())
                    .first()
                )
            if art is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Componente no encontrado ({it_in.sku or it_in.componente_id}).",
                )
            if art.tipo == TipoArticulo.SERVICIO.value:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El artículo '{art.sku}' es un servicio y no puede prestarse.",
                )

            stock_actual = calcular_stock_componente(bd, art.id, sede.id)
            ya_res = stock_reservado_lote.get(art.id, 0)
            if stock_actual - ya_res < it_in.cantidad_prestada:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Stock insuficiente de '{art.sku}' en {sede.nombre} (disponible: {stock_actual - ya_res}).",
                )
            stock_reservado_lote[art.id] = ya_res + it_in.cantidad_prestada

            costo_ref = (
                art.precios[0].costo_referencia_usd
                if (art.precios and art.precios[0].costo_referencia_usd is not None)
                else Decimal("0")
            )
            bd.add(
                PrestamoItem(
                    prestamo_id=prestamo.id,
                    tipo_item=TipoItemPrestamo.COMPONENTE.value,
                    componente_id=art.id,
                    sku=art.sku,
                    descripcion=art.descripcion,
                    cantidad_prestada=it_in.cantidad_prestada,
                    cantidad_devuelta=0,
                    cantidad_convertida=0,
                    estado_entrega=it_in.estado_entrega.strip() or "OPERATIVO",
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.PRESTAMO_SALIDA.value,
                    articulo_id=art.id,
                    equipo_id=None,
                    sucursal_id=sede.id,
                    cantidad=-int(it_in.cantidad_prestada),
                    costo_unitario_usd=costo_ref,
                    documento_ref=codigo,
                    motivo=f"Salida por préstamo {codigo} a {prestamo.destinatario_nombre}",
                    usuario_id=usuario_actual.id,
                )
            )

    bd.commit()
    return _serializar_prestamo(_cargar_prestamo(bd, prestamo.id), obtener_fecha_hoy())


@enrutador.patch("/{prestamo_id}/devolver")
def registrar_devolucion_prestamo(
    prestamo_id: int,
    datos: PrestamoDevolverEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PRESTAMOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    prestamo = _cargar_prestamo(bd, prestamo_id)
    if prestamo.estado in (
        EstadoPrestamoInventario.DEVUELTO.value,
        EstadoPrestamoInventario.CONVERTIDO_PRENOTA.value,
        EstadoPrestamoInventario.CONVERTIDO_VENTA.value,
        EstadoPrestamoInventario.ANULADO.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El préstamo {prestamo.codigo} ya se encuentra en estado {prestamo.estado}.",
        )

    mapa_items = {it.id: it for it in prestamo.items}
    hoy = obtener_fecha_hoy()

    for dev in datos.items:
        it = mapa_items.get(dev.item_id)
        if it is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ítem #{dev.item_id} no pertenece al préstamo {prestamo.codigo}.",
            )
        pend = _pendiente_item(it)
        if dev.cantidad_devolver > pend:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cantidad a devolver ({dev.cantidad_devolver}) excede el pendiente ({pend}) de '{it.descripcion}'.",
            )

        it.cantidad_devuelta += int(dev.cantidad_devolver)
        it.estado_devolucion = dev.estado_devolucion.strip() or ("CON_NOVEDAD" if dev.con_novedad else "OPERATIVO")
        if dev.nota_devolucion.strip():
            it.nota_devolucion = (
                f"{it.nota_devolucion} | {dev.nota_devolucion.strip()}".strip(" |")
            )

        if it.tipo_item == TipoItemPrestamo.EQUIPO.value and it.equipo is not None:
            eq = it.equipo
            nuevo_estado = (
                EstadoEquipo.POR_INCIDENCIA.value
                if dev.con_novedad
                else (it.estado_previo_equipo or EstadoEquipo.LISTO.value)
            )
            estado_ant = eq.estado
            eq.estado = nuevo_estado
            bd.add(
                HistorialProcesoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=estado_ant,
                    estado_nuevo=nuevo_estado,
                    usuario_id=usuario_actual.id,
                    nota=(
                        f"Devolución préstamo {prestamo.codigo} ({it.estado_devolucion})"
                        + (f" · {dev.nota_devolucion.strip()}" if dev.nota_devolucion.strip() else "")
                    ),
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.PRESTAMO_DEVOLUCION.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=prestamo.sede_origen_id,
                    cantidad=1,
                    costo_unitario_usd=eq.costo_final_usd or eq.costo_compra_usd or Decimal("0"),
                    documento_ref=prestamo.codigo,
                    motivo=f"Devolución préstamo {prestamo.codigo} ({it.estado_devolucion})",
                    usuario_id=usuario_actual.id,
                )
            )
        elif it.tipo_item == TipoItemPrestamo.COMPONENTE.value and it.componente_id is not None:
            costo_ref = (
                it.componente.precios[0].costo_referencia_usd
                if (it.componente and it.componente.precios and it.componente.precios[0].costo_referencia_usd is not None)
                else Decimal("0")
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.PRESTAMO_DEVOLUCION.value,
                    articulo_id=it.componente_id,
                    equipo_id=None,
                    sucursal_id=prestamo.sede_origen_id,
                    cantidad=int(dev.cantidad_devolver),
                    costo_unitario_usd=costo_ref,
                    documento_ref=prestamo.codigo,
                    motivo=f"Reintegro por devolución préstamo {prestamo.codigo}",
                    usuario_id=usuario_actual.id,
                )
            )

    pendientes_restantes = sum(_pendiente_item(i) for i in prestamo.items)
    if pendientes_restantes == 0:
        prestamo.estado = EstadoPrestamoInventario.DEVUELTO.value
        prestamo.fecha_devolucion_real = hoy
    else:
        prestamo.estado = EstadoPrestamoInventario.DEVUELTO_PARCIAL.value

    if datos.nota_general.strip():
        prestamo.nota = f"{prestamo.nota}\n[Devolución {hoy.isoformat()}] {datos.nota_general.strip()}".strip()

    bd.commit()
    return _serializar_prestamo(_cargar_prestamo(bd, prestamo.id), hoy)


@enrutador.post("/{prestamo_id}/convertir")
def convertir_prestamo_a_documento(
    prestamo_id: int,
    datos: PrestamoConvertirEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_PRESTAMOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Convierte total o parcialmente un préstamo activo en Prenota (Cotización 48h) o Nota de Venta en transacción atómica sin doble descuento."""
    prestamo = _cargar_prestamo(bd, prestamo_id)
    if prestamo.estado in (
        EstadoPrestamoInventario.DEVUELTO.value,
        EstadoPrestamoInventario.CONVERTIDO_PRENOTA.value,
        EstadoPrestamoInventario.CONVERTIDO_VENTA.value,
        EstadoPrestamoInventario.ANULADO.value,
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El préstamo {prestamo.codigo} no puede convertirse (estado actual: {prestamo.estado}).",
        )

    mapa_items = {it.id: it for it in prestamo.items}
    hoy = obtener_fecha_hoy()
    sucursal_id = datos.sucursal_id or prestamo.sede_origen_id

    # Validar todos los ítems antes de ejecutar cambios
    seleccionados: list[tuple[PrestamoItem, ConversionItemEntrada]] = []
    for conv in datos.items:
        it = mapa_items.get(conv.item_id)
        if it is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Ítem #{conv.item_id} no pertenece al préstamo {prestamo.codigo}.",
            )
        pend = _pendiente_item(it)
        if conv.cantidad_convertir > pend:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cantidad a convertir ({conv.cantidad_convertir}) excede el pendiente ({pend}) de '{it.descripcion}'.",
            )
        if it.tipo_item == TipoItemPrestamo.EQUIPO.value:
            if conv.cantidad_convertir != 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Un equipo serializado solo puede convertirse con cantidad 1.",
                )
            if it.equipo is None or it.equipo.estado != EstadoEquipo.EN_PRESTAMO.value:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"El equipo '{it.serial}' no se encuentra en estado EN_PRESTAMO.",
                )
        seleccionados.append((it, conv))

    cliente = _resolver_o_crear_cliente(
        bd=bd,
        cliente_id=datos.cliente_id,
        nombre=datos.cliente_nombre or prestamo.destinatario_nombre,
        documento=datos.cliente_documento or prestamo.destinatario_documento,
        telefono=datos.cliente_telefono or prestamo.destinatario_telefono,
    )

    nota_conversion = (
        f"Conversión desde Préstamo {prestamo.codigo}"
        + (f" · {datos.nota.strip()}" if datos.nota.strip() else "")
    )

    documento_generado: dict[str, Any] = {}

    if datos.destino == "PRENOTA":
        tasa_bcv, _, recargo_pct = _obtener_tasa_actual(bd, hoy)
        factor_reg = Decimal("1") + (recargo_pct / Decimal("100"))
        numero_cot = generar_correlativo_corto(bd, Cotizacion, Cotizacion.numero_cotizacion, "COT")

        total_promo = Decimal("0")
        total_regular = Decimal("0")
        detalles_cot: list[CotizacionDetalle] = []

        for it, conv in seleccionados:
            if it.tipo_item == TipoItemPrestamo.EQUIPO.value and it.equipo is not None:
                eq = it.equipo
                p_promo = (
                    conv.precio_unitario_usd
                    if conv.precio_unitario_usd is not None
                    else (eq.precio_promo_usd or Decimal("0"))
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                p_reg = (p_promo * factor_reg).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                detalles_cot.append(
                    CotizacionDetalle(
                        equipo_id=eq.id,
                        articulo_id=eq.articulo_id,
                        descripcion=eq.modelo or eq.serial,
                        descripcion_servicio="",
                        cantidad=1,
                        precio_promo_usd=p_promo,
                        precio_regular_usd=p_reg,
                        precio_pactado_usd=conv.precio_unitario_usd,
                    )
                )
                total_promo += p_promo
                total_regular += p_reg

                # Transición directa EN_PRESTAMO -> RESERVADO
                eq.estado = EstadoEquipo.RESERVADO.value
                bd.add(
                    HistorialProcesoEquipo(
                        equipo_id=eq.id,
                        estado_anterior=EstadoEquipo.EN_PRESTAMO.value,
                        estado_nuevo=EstadoEquipo.RESERVADO.value,
                        usuario_id=usuario_actual.id,
                        nota=f"Conversión de préstamo {prestamo.codigo} a Prenota {numero_cot}",
                    )
                )
            else:
                art = it.componente
                p_promo_base = Decimal("0")
                costo_ref = Decimal("0")
                if art is not None:
                    p_promo_base, _, costo_ref = obtener_precio_y_costo_articulo(bd, art.id, hoy)
                p_promo = (
                    conv.precio_unitario_usd
                    if conv.precio_unitario_usd is not None
                    else p_promo_base
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                p_reg = (p_promo * factor_reg).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                detalles_cot.append(
                    CotizacionDetalle(
                        equipo_id=None,
                        articulo_id=it.componente_id,
                        descripcion=f"{it.sku} - {it.descripcion}" if it.sku else it.descripcion,
                        descripcion_servicio="",
                        cantidad=conv.cantidad_convertir,
                        precio_promo_usd=p_promo,
                        precio_regular_usd=p_reg,
                        precio_pactado_usd=conv.precio_unitario_usd,
                    )
                )
                total_promo += p_promo * Decimal(conv.cantidad_convertir)
                total_regular += p_reg * Decimal(conv.cantidad_convertir)

                # Reclasificación sin doble descuento (cantidad=0)
                if it.componente_id is not None:
                    bd.add(
                        MovimientoInventario(
                            tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                            articulo_id=it.componente_id,
                            equipo_id=None,
                            sucursal_id=prestamo.sede_origen_id,
                            cantidad=0,
                            costo_unitario_usd=costo_ref,
                            documento_ref=numero_cot,
                            motivo=(
                                f"Reclasificación a Prenota {numero_cot} desde préstamo {prestamo.codigo} "
                                f"({conv.cantidad_convertir} ud(s) ya descontadas en préstamo)"
                            ),
                            usuario_id=usuario_actual.id,
                        )
                    )

            it.cantidad_convertida += int(conv.cantidad_convertir)

        cot = Cotizacion(
            numero_cotizacion=numero_cot,
            fecha=hoy,
            vigencia_horas=datos.vigencia_horas,
            estado=EstadoCotizacion.VIGENTE.value,
            modalidad_precio=datos.modalidad_precio.value,
            cliente_id=cliente.id,
            asesor_id=datos.asesor_id or usuario_actual.id,
            sucursal_id=sucursal_id,
            tasa_bcv_snapshot=tasa_bcv,
            recargo_porcentaje_snapshot=recargo_pct,
            total_promo_usd=total_promo.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            total_regular_usd=total_regular.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            nota=nota_conversion,
            creado_por_id=usuario_actual.id,
            detalles=detalles_cot,
        )
        bd.add(cot)
        bd.flush()

        prestamo.prenota_id = cot.id
        pend_rest = sum(_pendiente_item(i) for i in prestamo.items)
        if pend_rest == 0:
            prestamo.estado = EstadoPrestamoInventario.CONVERTIDO_PRENOTA.value
            prestamo.fecha_devolucion_real = hoy
        else:
            prestamo.estado = EstadoPrestamoInventario.DEVUELTO_PARCIAL.value

        documento_generado = {
            "tipo": "PRENOTA",
            "id": cot.id,
            "numero": cot.numero_cotizacion,
            "total_promo_usd": float(cot.total_promo_usd),
            "vigencia_horas": cot.vigencia_horas,
        }

    else:
        # NOTA_VENTA
        items_venta: list[ItemVentaEntrada] = []
        for it, conv in seleccionados:
            if it.tipo_item == TipoItemPrestamo.EQUIPO.value:
                items_venta.append(
                    ItemVentaEntrada(
                        equipo_id=it.equipo_id,
                        cantidad=1,
                        precio_pactado_usd=conv.precio_unitario_usd,
                    )
                )
            else:
                items_venta.append(
                    ItemVentaEntrada(
                        articulo_id=it.componente_id,
                        cantidad=conv.cantidad_convertir,
                        precio_pactado_usd=conv.precio_unitario_usd,
                    )
                )

        venta_entrada = VentaCrearEntrada(
            sucursal_id=sucursal_id,
            fecha=hoy,
            cliente_id=cliente.id,
            asesor_id=datos.asesor_id or usuario_actual.id,
            canal_visita="Tienda",
            origen_venta=OrigenVenta.PASILLO,
            entrega="Tienda",
            items=items_venta,
            pagos=datos.pagos,
            queda_con_saldo=datos.queda_con_saldo or (len(datos.pagos) == 0),
            sin_cargador=datos.sin_cargador,
            motivo_sin_cargador=datos.motivo_sin_cargador,
            numero_orden_cashea=datos.numero_orden_cashea,
            nota=nota_conversion,
        )

        venta_res = _ejecutar_creacion_venta(
            venta_entrada,
            usuario_actual,
            bd,
            origen_prestamo_codigo=prestamo.codigo,
            hacer_commit=False,
        )

        for it, conv in seleccionados:
            it.cantidad_convertida += int(conv.cantidad_convertir)

        prestamo.nota_venta_id = int(venta_res["id"])
        pend_rest = sum(_pendiente_item(i) for i in prestamo.items)
        if pend_rest == 0:
            prestamo.estado = EstadoPrestamoInventario.CONVERTIDO_VENTA.value
            prestamo.fecha_devolucion_real = hoy
        else:
            prestamo.estado = EstadoPrestamoInventario.DEVUELTO_PARCIAL.value

        documento_generado = {
            "tipo": "NOTA_VENTA",
            "id": venta_res["id"],
            "numero": venta_res["numero_venta"],
            "total_promo_usd": venta_res["total_promo_usd"],
            "estado": venta_res["estado"],
        }

    bd.commit()
    return {
        "prestamo": _serializar_prestamo(_cargar_prestamo(bd, prestamo.id), hoy),
        "documento": documento_generado,
    }


@enrutador.patch("/{prestamo_id}/anular")
def anular_prestamo(
    prestamo_id: int,
    datos: PrestamoAnularEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ANULAR_PRESTAMO)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    prestamo = _cargar_prestamo(bd, prestamo_id)
    if prestamo.estado == EstadoPrestamoInventario.ANULADO.value:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El préstamo ya está anulado.")

    for it in prestamo.items:
        if int(it.cantidad_devuelta) > 0 or int(it.cantidad_convertida) > 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No se puede anular un préstamo que ya tiene ítems devueltos o convertidos a Prenota/Venta.",
            )

    for it in prestamo.items:
        if it.tipo_item == TipoItemPrestamo.EQUIPO.value and it.equipo is not None:
            eq = it.equipo
            estado_rest = it.estado_previo_equipo or EstadoEquipo.LISTO.value
            estado_ant = eq.estado
            eq.estado = estado_rest
            bd.add(
                HistorialProcesoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=estado_ant,
                    estado_nuevo=estado_rest,
                    usuario_id=usuario_actual.id,
                    nota=f"Anulación préstamo {prestamo.codigo}: {datos.motivo.strip()}",
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.PRESTAMO_DEVOLUCION.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=prestamo.sede_origen_id,
                    cantidad=1,
                    costo_unitario_usd=eq.costo_final_usd or eq.costo_compra_usd or Decimal("0"),
                    documento_ref=prestamo.codigo,
                    motivo=f"Reverso por anulación de préstamo {prestamo.codigo}: {datos.motivo.strip()}",
                    usuario_id=usuario_actual.id,
                )
            )
        elif it.tipo_item == TipoItemPrestamo.COMPONENTE.value and it.componente_id is not None:
            costo_ref = (
                it.componente.precios[0].costo_referencia_usd
                if (it.componente and it.componente.precios and it.componente.precios[0].costo_referencia_usd is not None)
                else Decimal("0")
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.PRESTAMO_DEVOLUCION.value,
                    articulo_id=it.componente_id,
                    equipo_id=None,
                    sucursal_id=prestamo.sede_origen_id,
                    cantidad=int(it.cantidad_prestada),
                    costo_unitario_usd=costo_ref,
                    documento_ref=prestamo.codigo,
                    motivo=f"Reverso por anulación de préstamo {prestamo.codigo}: {datos.motivo.strip()}",
                    usuario_id=usuario_actual.id,
                )
            )

    prestamo.estado = EstadoPrestamoInventario.ANULADO.value
    prestamo.nota = f"{prestamo.nota}\n[ANULADO] {datos.motivo.strip()}".strip()
    bd.commit()
    return _serializar_prestamo(_cargar_prestamo(bd, prestamo.id), obtener_fecha_hoy())


@enrutador.get("/{prestamo_id}/nota-pdf")
def descargar_nota_prestamo_pdf(
    prestamo_id: int,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_PRESTAMOS)),
    bd: Session = Depends(obtener_bd),
) -> Response:
    prestamo = _cargar_prestamo(bd, prestamo_id)
    pdf_bytes = generar_pdf_nota_prestamo(prestamo)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="Nota_Prestamo_{prestamo.codigo}.pdf"'
        },
    )


@enrutador.get("/{prestamo_id}/mensaje")
def obtener_mensaje_prestamo(
    prestamo_id: int,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_PRESTAMOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, str]:
    prestamo = _cargar_prestamo(bd, prestamo_id)
    return construir_mensaje_whatsapp(prestamo)
