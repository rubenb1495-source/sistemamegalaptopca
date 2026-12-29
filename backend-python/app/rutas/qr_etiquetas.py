from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import CatalogoArticulo, EstadoSucursal, Sucursal, Usuario
from app.modelos_alertas_operativas import AlertaOperativa, EstadoAlertaOperativa
from app.modelos_logistica import Equipo, EstadoTraslado, Traslado, TrasladoDetalle
from app.modelos_prestamos_inventario import (
    EstadoPrestamoInventario,
    PrestamoInventario,
    PrestamoItem,
)
from app.modelos_taller import CasoPostventa, EstadoCasoPostventa
from app.rutas.alertas_operativas import evaluar_alertas_operativas_db
from app.rutas.logistica import calcular_stock_componente
from app.seguridad import obtener_usuario_actual
from app.servicios.etiquetas_pdf import _resolver_frontend_url, _truncar


enrutador = APIRouter(prefix="/api/qr", tags=["Etiquetas QR y Escaneo Rápido"])

AZUL_OSCURO = colors.HexColor("#152652")
AZUL_MARCA = colors.HexColor("#1F3673")
CELESTE = colors.HexColor("#0FA8E0")
GRIS_TEXTO = colors.HexColor("#475569")
GRIS_BORDE = colors.HexColor("#CBD5E1")


class ComponenteMasivoItem(BaseModel):
    sku: str
    copias: int = Field(default=1, ge=1, le=200)


class EtiquetasMasivasEntrada(BaseModel):
    seriales: list[str] = Field(default_factory=list)
    skus: list[str] = Field(default_factory=list)
    componentes: list[ComponenteMasivoItem] = Field(default_factory=list)
    formato: Literal["TERMICA_50X25", "CARTA_GRID"] = "TERMICA_50X25"


class SeguimientoRapidoEntrada(BaseModel):
    nota: str = Field(min_length=2, max_length=500)
    nuevo_estado: str | None = None


def _dibujar_qr(c: canvas.Canvas, valor: str, x: float, y: float, lado: float) -> None:
    widget = qr.QrCodeWidget(valor, barLevel="M")
    bounds = widget.getBounds()
    bw = max(1.0, bounds[2] - bounds[0])
    bh = max(1.0, bounds[3] - bounds[1])
    d = Drawing(lado, lado, transform=[lado / bw, 0, 0, lado / bh, 0, 0])
    d.add(widget)
    renderPDF.draw(d, c, x, y)


def _dibujar_etiqueta_en_caja(
    c: canvas.Canvas,
    item: dict[str, str],
    x: float,
    y: float,
    w: float,
    h: float,
    dibujar_borde: bool = False,
) -> None:
    if dibujar_borde:
        c.setStrokeColor(GRIS_BORDE)
        c.setLineWidth(0.5)
        c.roundRect(x, y, w, h, 3, fill=0, stroke=1)

    pad = 2.0 * mm
    qr_lado = min(h - 2 * pad, w * 0.42)
    _dibujar_qr(c, item["url"], x + pad, y + (h - qr_lado) / 2, qr_lado)

    tx = x + pad + qr_lado + 2.0 * mm
    max_w = w - (qr_lado + 3 * pad + 2.0 * mm)
    max_chars = max(14, int(max_w / 3.6))

    # Franja superior / marca
    c.setFillColor(AZUL_MARCA)
    c.setFont("Helvetica-Bold", 6.2)
    c.drawString(tx, y + h - pad - 5.5, "MEGALAPTOP C.A.")

    # Código principal (SN o SKU)
    c.setFillColor(AZUL_OSCURO)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(tx, y + h - pad - 13.5, _truncar(item["codigo_linea"], max_chars))

    # Título / modelo / descripción
    c.setFillColor(colors.black)
    c.setFont("Helvetica", 6.3)
    c.drawString(tx, y + h - pad - 21.0, _truncar(item["titulo"], max_chars + 2))

    # Specs o sub-almacén
    if item.get("subtitulo"):
        c.setFillColor(GRIS_TEXTO)
        c.setFont("Helvetica", 5.6)
        c.drawString(tx, y + h - pad - 28.0, _truncar(item["subtitulo"], max_chars + 5))

    # Sede / Pie
    c.setFillColor(CELESTE)
    c.setFont("Helvetica-Bold", 5.6)
    c.drawString(tx, y + pad + 1.5, _truncar(item.get("pie", ""), max_chars + 4))


def _renderizar_etiquetas_pdf(
    items: list[dict[str, str]],
    formato: Literal["TERMICA_50X25", "CARTA_GRID"],
) -> bytes:
    buf = BytesIO()
    if formato == "TERMICA_50X25":
        pw, ph = 50 * mm, 25 * mm
        c = canvas.Canvas(buf, pagesize=(pw, ph))
        for idx, it in enumerate(items):
            if idx > 0:
                c.showPage()
            _dibujar_etiqueta_en_caja(c, it, 0, 0, pw, ph, dibujar_borde=False)
        c.save()
        return buf.getvalue()

    # CARTA_GRID: 3 columnas x 8 filas (24 etiquetas por página)
    pw, ph = letter
    c = canvas.Canvas(buf, pagesize=letter)
    cols = 3
    filas = 8
    margen_x = 10 * mm
    margen_y = 10 * mm
    gap_x = 4 * mm
    gap_y = 3 * mm
    celda_w = (pw - 2 * margen_x - (cols - 1) * gap_x) / cols
    celda_h = (ph - 2 * margen_y - (filas - 1) * gap_y) / filas
    por_pagina = cols * filas

    for idx, it in enumerate(items):
        pos_pag = idx % por_pagina
        if idx > 0 and pos_pag == 0:
            c.showPage()
        col = pos_pag % cols
        fila = pos_pag // cols
        cx = margen_x + col * (celda_w + gap_x)
        cy = ph - margen_y - (fila + 1) * celda_h - fila * gap_y
        _dibujar_etiqueta_en_caja(c, it, cx, cy, celda_w, celda_h, dibujar_borde=True)

    c.save()
    return buf.getvalue()


def _item_qr_equipo(eq: Equipo) -> dict[str, str]:
    base = _resolver_frontend_url()
    specs = []
    if eq.marca_cpu or eq.familia_cpu:
        specs.append(f"{eq.marca_cpu or ''} {eq.familia_cpu or ''}".strip())
    if eq.ram_gb:
        specs.append(f"{eq.ram_gb}GB RAM")
    if eq.ssd_gb:
        specs.append(f"{eq.ssd_gb}GB SSD")
    sub = " | ".join(specs) if specs else (eq.configuracion or "")
    sede = eq.ubicacion.nombre if eq.ubicacion else "Inventario"
    return {
        "url": f"{base}/q/eq/{quote(eq.serial)}",
        "codigo_linea": f"SN: {eq.serial}",
        "titulo": f"{eq.marca or ''} {eq.modelo or ''}".strip() or eq.serial,
        "subtitulo": sub,
        "pie": f"{sede} · {eq.estado}",
    }


def _item_qr_componente(art: CatalogoArticulo) -> dict[str, str]:
    base = _resolver_frontend_url()
    return {
        "url": f"{base}/q/comp/{quote(art.sku)}",
        "codigo_linea": f"SKU: {art.sku}",
        "titulo": art.descripcion,
        "subtitulo": f"{art.tipo} · {art.categoria or 'General'}",
        "pie": "Sub-almacén: COMPONENTES",
    }


@enrutador.get("/equipo/{serial}/etiqueta-pdf")
def descargar_etiqueta_qr_equipo(
    serial: str,
    formato: Literal["TERMICA_50X25", "CARTA_GRID"] = Query(default="TERMICA_50X25"),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    sn = serial.strip().upper()
    eq = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.serial == sn)
        .first()
    )
    if eq is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Equipo con serial '{sn}' no encontrado.",
        )

    eq.qr_impreso_en = datetime.now(timezone.utc)
    bd.commit()

    pdf = _renderizar_etiquetas_pdf([_item_qr_equipo(eq)], formato)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="QR_Equipo_{eq.serial}.pdf"'},
    )


@enrutador.get("/componente/{sku}/etiqueta-pdf")
def descargar_etiqueta_qr_componente(
    sku: str,
    copias: int = Query(default=1, ge=1, le=200),
    formato: Literal["TERMICA_50X25", "CARTA_GRID"] = Query(default="TERMICA_50X25"),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    sku_norm = sku.strip().upper()
    art = (
        bd.query(CatalogoArticulo)
        .filter(CatalogoArticulo.sku == sku_norm)
        .first()
    )
    if art is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Componente con SKU '{sku_norm}' no encontrado.",
        )

    item = _item_qr_componente(art)
    pdf = _renderizar_etiquetas_pdf([item] * copias, formato)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="QR_Componente_{art.sku}.pdf"'},
    )


@enrutador.post("/etiquetas-masivas-pdf")
def generar_etiquetas_masivas_pdf(
    datos: EtiquetasMasivasEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    items_pdf: list[dict[str, str]] = []
    ahora = datetime.now(timezone.utc)

    for sn_raw in datos.seriales:
        sn = sn_raw.strip().upper()
        if not sn:
            continue
        eq = (
            bd.query(Equipo)
            .options(joinedload(Equipo.ubicacion))
            .filter(Equipo.serial == sn)
            .first()
        )
        if eq is not None:
            eq.qr_impreso_en = ahora
            items_pdf.append(_item_qr_equipo(eq))

    for sku_raw in datos.skus:
        sku = sku_raw.strip().upper()
        if not sku:
            continue
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku).first()
        if art is not None:
            items_pdf.append(_item_qr_componente(art))

    for comp_in in datos.componentes:
        sku = comp_in.sku.strip().upper()
        if not sku:
            continue
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.sku == sku).first()
        if art is not None:
            it = _item_qr_componente(art)
            items_pdf.extend([it] * comp_in.copias)

    if not items_pdf:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se encontraron equipos o componentes válidos para generar etiquetas QR.",
        )

    bd.commit()
    pdf = _renderizar_etiquetas_pdf(items_pdf, datos.formato)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="Etiquetas_QR_{datos.formato}.pdf"'
        },
    )


@enrutador.get("/lookup/{tipo}/{codigo}")
def lookup_qr(
    tipo: Literal["eq", "comp"],
    codigo: str,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cod = codigo.strip().upper()

    if tipo == "eq":
        eq = (
            bd.query(Equipo)
            .options(joinedload(Equipo.ubicacion))
            .filter(Equipo.serial == cod)
            .first()
        )
        if eq is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Equipo con serial '{cod}' no encontrado.",
            )

        # Préstamo activo vinculado
        prestamo_activo = None
        p_item = (
            bd.query(PrestamoItem)
            .join(PrestamoInventario, PrestamoItem.prestamo_id == PrestamoInventario.id)
            .options(joinedload(PrestamoItem.prestamo))
            .filter(
                PrestamoItem.equipo_id == eq.id,
                PrestamoInventario.estado.in_(
                    [
                        EstadoPrestamoInventario.ACTIVO.value,
                        EstadoPrestamoInventario.DEVUELTO_PARCIAL.value,
                        EstadoPrestamoInventario.VENCIDO.value,
                    ]
                ),
            )
            .order_by(PrestamoItem.id.desc())
            .first()
        )
        if p_item and (p_item.cantidad_prestada - p_item.cantidad_devuelta - p_item.cantidad_convertida) > 0:
            pr = p_item.prestamo
            prestamo_activo = {
                "prestamo_id": pr.id,
                "item_id": p_item.id,
                "codigo": pr.codigo,
                "destinatario_nombre": pr.destinatario_nombre,
                "fecha_estimada_devolucion": pr.fecha_estimada_devolucion.isoformat(),
                "estado": pr.estado,
            }

        # Caso garantía / servicio técnico abierto
        caso_abierto = (
            bd.query(CasoPostventa)
            .filter(
                CasoPostventa.estado.notin_(
                    [EstadoCasoPostventa.ENTREGADO.value, EstadoCasoPostventa.RECHAZADO.value]
                ),
                (CasoPostventa.equipo_id == eq.id) | (CasoPostventa.serial_o_codigo == eq.serial),
            )
            .order_by(CasoPostventa.id.desc())
            .first()
        )
        caso_info = (
            {
                "caso_id": caso_abierto.id,
                "numero_caso": caso_abierto.numero_caso,
                "tipo": caso_abierto.tipo,
                "estado": caso_abierto.estado,
                "falla_reportada": caso_abierto.falla_reportada,
                "diagnostico": caso_abierto.diagnostico,
            }
            if caso_abierto
            else None
        )

        # Traslado en tránsito
        tras_det = (
            bd.query(TrasladoDetalle)
            .join(Traslado, TrasladoDetalle.traslado_id == Traslado.id)
            .options(
                joinedload(TrasladoDetalle.traslado).joinedload(Traslado.origen),
                joinedload(TrasladoDetalle.traslado).joinedload(Traslado.destino),
            )
            .filter(
                TrasladoDetalle.equipo_id == eq.id,
                Traslado.estado == EstadoTraslado.EN_TRANSITO.value,
            )
            .order_by(TrasladoDetalle.id.desc())
            .first()
        )
        traslado_info = None
        if tras_det and tras_det.traslado:
            tr = tras_det.traslado
            traslado_info = {
                "traslado_id": tr.id,
                "numero_traslado": tr.numero_traslado,
                "origen": tr.origen.nombre if tr.origen else "",
                "destino": tr.destino.nombre if tr.destino else "",
                "estado": tr.estado,
            }

        # Alertas activas vinculadas
        refs_cod = {eq.serial}
        if prestamo_activo:
            refs_cod.add(prestamo_activo["codigo"])
        if caso_info:
            refs_cod.add(caso_info["numero_caso"])
        if traslado_info:
            refs_cod.add(traslado_info["numero_traslado"])

        alertas = (
            bd.query(AlertaOperativa)
            .filter(
                AlertaOperativa.estado == EstadoAlertaOperativa.ACTIVA.value,
                AlertaOperativa.referencia_codigo.in_(list(refs_cod)),
            )
            .all()
        )

        return {
            "tipo": "eq",
            "equipo": {
                "id": eq.id,
                "serial": eq.serial,
                "marca": eq.marca or "",
                "modelo": eq.modelo or "",
                "configuracion": eq.configuracion or "",
                "estado": eq.estado,
                "ubicacion_id": eq.ubicacion_id,
                "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "",
                "precio_promo_usd": float(eq.precio_promo_usd or 0),
                "qr_impreso_en": eq.qr_impreso_en.isoformat() if eq.qr_impreso_en else None,
            },
            "prestamo_activo": prestamo_activo,
            "caso_activo": caso_info,
            "traslado_en_transito": traslado_info,
            "alertas_activas": [
                {
                    "id": a.id,
                    "modulo": a.modulo,
                    "severidad": a.severidad,
                    "titulo": a.titulo,
                    "descripcion": a.descripcion,
                }
                for a in alertas
            ],
        }

    # tipo == "comp"
    art = (
        bd.query(CatalogoArticulo)
        .options(joinedload(CatalogoArticulo.precios))
        .filter((CatalogoArticulo.sku == cod) | (CatalogoArticulo.codigo_qr == cod))
        .first()
    )
    if art is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Componente con SKU '{cod}' no encontrado.",
        )

    sucursales = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    stock_por_sede = []
    stock_total = 0
    for s in sucursales:
        st = calcular_stock_componente(bd, art.id, s.id)
        stock_total += st
        stock_por_sede.append({"sucursal_id": s.id, "sucursal": s.nombre, "stock": st})

    # Préstamos activos que incluyen este componente
    p_items = (
        bd.query(PrestamoItem)
        .join(PrestamoInventario, PrestamoItem.prestamo_id == PrestamoInventario.id)
        .options(joinedload(PrestamoItem.prestamo))
        .filter(
            PrestamoItem.componente_id == art.id,
            PrestamoInventario.estado.in_(
                [
                    EstadoPrestamoInventario.ACTIVO.value,
                    EstadoPrestamoInventario.DEVUELTO_PARCIAL.value,
                    EstadoPrestamoInventario.VENCIDO.value,
                ]
            ),
        )
        .all()
    )
    prestamos_activos = []
    refs_cod = {art.sku}
    for pi in p_items:
        pend = pi.cantidad_prestada - pi.cantidad_devuelta - pi.cantidad_convertida
        if pend > 0:
            refs_cod.add(pi.prestamo.codigo)
            prestamos_activos.append(
                {
                    "prestamo_id": pi.prestamo.id,
                    "item_id": pi.id,
                    "codigo": pi.prestamo.codigo,
                    "destinatario_nombre": pi.prestamo.destinatario_nombre,
                    "cantidad_pendiente": pend,
                    "fecha_estimada_devolucion": pi.prestamo.fecha_estimada_devolucion.isoformat(),
                }
            )

    alertas = (
        bd.query(AlertaOperativa)
        .filter(
            AlertaOperativa.estado == EstadoAlertaOperativa.ACTIVA.value,
            AlertaOperativa.referencia_codigo.in_(list(refs_cod)),
        )
        .all()
    )

    precio_promo = float(art.precios[0].precio_promo_usd or 0) if art.precios else 0.0
    return {
        "tipo": "comp",
        "componente": {
            "id": art.id,
            "sku": art.sku,
            "descripcion": art.descripcion,
            "tipo": art.tipo,
            "categoria": art.categoria or "General",
            "sub_almacen": "COMPONENTES",
            "precio_promo_usd": precio_promo,
            "stock_total": stock_total,
            "stock_por_sede": stock_por_sede,
        },
        "prestamos_activos": prestamos_activos,
        "alertas_activas": [
            {
                "id": a.id,
                "modulo": a.modulo,
                "severidad": a.severidad,
                "titulo": a.titulo,
                "descripcion": a.descripcion,
            }
            for a in alertas
        ],
    }


@enrutador.post("/caso/{caso_id}/seguimiento")
def registrar_seguimiento_rapido_qr(
    caso_id: int,
    datos: SeguimientoRapidoEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    caso = bd.query(CasoPostventa).filter(CasoPostventa.id == caso_id).first()
    if caso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Caso no encontrado.")
    stamp = datetime.now(timezone.utc).strftime("%d/%m %H:%M")
    linea = f"[{stamp} · {usuario_actual.nombre}] {datos.nota.strip()}"
    caso.diagnostico = f"{caso.diagnostico}\n{linea}".strip()
    if datos.nuevo_estado and datos.nuevo_estado.strip():
        caso.estado = datos.nuevo_estado.strip().upper()
    bd.commit()
    # Re-evaluar alertas para apagar si se cerró
    evaluar_alertas_operativas_db(bd)
    return {"ok": True, "caso_id": caso.id, "estado": caso.estado, "diagnostico": caso.diagnostico}
