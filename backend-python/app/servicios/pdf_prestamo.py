from __future__ import annotations

import io
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

from app.core.brand import MARCA_MEGALAPTOP, RUTA_LOGO_MEGALAPTOP
from app.modelos_prestamos_inventario import PrestamoInventario
from app.utils.pdf_branding import dibujar_marca_de_agua


ETIQUETAS_TIPO_DEST = {
    "EMPLEADO_TECNICO": "Empleado / Técnico",
    "CLIENTE": "Cliente",
    "ALIADO_CONSIGNACION": "Aliado / Consignación",
    "SEDE_INTERNA": "Sede Interna",
}


def _envolver_texto(texto: str, max_chars: int) -> list[str]:
    lineas: list[str] = []
    for parrafo in (texto or "").splitlines():
        palabras = parrafo.split()
        if not palabras:
            lineas.append("")
            continue
        actual = ""
        for p in palabras:
            cand = f"{actual} {p}".strip()
            if len(cand) <= max_chars:
                actual = cand
            else:
                if actual:
                    lineas.append(actual)
                actual = p
        if actual:
            lineas.append(actual)
    return lineas


def generar_pdf_nota_prestamo(prestamo: PrestamoInventario) -> bytes:
    """Genera Nota de Préstamo de Equipos y Componentes en PDF (carta) con cláusula y firmas."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    margen = 0.55 * inch

    azul_oscuro = colors.HexColor("#152652")
    azul_marca = colors.HexColor("#1F3673")
    celeste = colors.HexColor("#0FA8E0")
    gris_suave = colors.HexColor("#F1F5F9")
    gris_borde = colors.HexColor("#CBD5E1")
    texto_oscuro = colors.HexColor("#0F172A")
    texto_muted = colors.HexColor("#475569")

    def dibujar_encabezado() -> float:
        dibujar_marca_de_agua(c, letter)
        # Logo izquierdo
        if RUTA_LOGO_MEGALAPTOP.exists():
            try:
                c.drawImage(
                    str(RUTA_LOGO_MEGALAPTOP),
                    margen,
                    h - 1.05 * inch,
                    width=1.55 * inch,
                    height=0.58 * inch,
                    preserveAspectRatio=True,
                    mask="auto",
                )
            except Exception:
                pass

        # Título derecha
        c.setFillColor(azul_oscuro)
        c.setFont("Helvetica-Bold", 14)
        c.drawRightString(w - margen, h - 0.62 * inch, "NOTA DE PRÉSTAMO")
        c.setFillColor(celeste)
        c.setFont("Helvetica-Bold", 11)
        c.drawRightString(w - margen, h - 0.80 * inch, f"Nro: {prestamo.codigo}")
        c.setFillColor(texto_muted)
        c.setFont("Helvetica", 8.5)
        c.drawRightString(
            w - margen,
            h - 0.96 * inch,
            f"Estado: {prestamo.estado}",
        )

        # Datos empresa
        razon = MARCA_MEGALAPTOP.get("razon_social") or MARCA_MEGALAPTOP.get("nombre") or "MEGALAPTOP, C.A."
        rif = MARCA_MEGALAPTOP.get("rif") or "J-50662367-6"
        c.setFillColor(texto_oscuro)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(
            margen,
            h - 1.18 * inch,
            f"{razon} · RIF: {rif}",
        )
        c.setFillColor(texto_muted)
        c.setFont("Helvetica", 7.8)
        sede_nombre = prestamo.sede_origen.nombre if prestamo.sede_origen else "MegaLaptop"
        resp_nombre = prestamo.responsable.nombre if prestamo.responsable else "Sistema"
        c.drawString(
            margen,
            h - 1.32 * inch,
            f"Sede Origen: {sede_nombre} · Entregado por: {resp_nombre}",
        )

        c.setStrokeColor(azul_marca)
        c.setLineWidth(1.2)
        c.line(margen, h - 1.42 * inch, w - margen, h - 1.42 * inch)
        return h - 1.62 * inch

    y = dibujar_encabezado()

    # Caja de datos del destinatario y fechas
    box_h = 0.86 * inch
    c.setFillColor(gris_suave)
    c.setStrokeColor(gris_borde)
    c.setLineWidth(0.7)
    c.roundRect(margen, y - box_h + 0.12 * inch, w - 2 * margen, box_h, 6, fill=1, stroke=1)

    tipo_dest_label = ETIQUETAS_TIPO_DEST.get(prestamo.tipo_destinatario, prestamo.tipo_destinatario)
    c.setFillColor(azul_oscuro)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(margen + 10, y - 0.06 * inch, "DATOS DEL DESTINATARIO")
    c.drawRightString(w - margen - 10, y - 0.06 * inch, "CONTROL DE FECHAS")

    c.setFillColor(texto_oscuro)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(margen + 10, y - 0.26 * inch, f"{prestamo.destinatario_nombre}")
    c.setFont("Helvetica", 8.2)
    doc_txt = prestamo.destinatario_documento or "N/A"
    tel_txt = prestamo.destinatario_telefono or "N/A"
    c.drawString(margen + 10, y - 0.43 * inch, f"Tipo: {tipo_dest_label} · Doc/RIF: {doc_txt}")
    c.drawString(margen + 10, y - 0.59 * inch, f"Teléfono: {tel_txt}")

    c.setFont("Helvetica", 8.2)
    c.drawRightString(
        w - margen - 10,
        y - 0.26 * inch,
        f"Fecha de entrega: {prestamo.fecha_prestamo.strftime('%d/%m/%Y')}",
    )
    c.setFont("Helvetica-Bold", 8.5)
    c.drawRightString(
        w - margen - 10,
        y - 0.43 * inch,
        f"Retorno estimado: {prestamo.fecha_estimada_devolucion.strftime('%d/%m/%Y')}",
    )
    if prestamo.fecha_devolucion_real:
        c.setFont("Helvetica", 8.2)
        c.drawRightString(
            w - margen - 10,
            y - 0.59 * inch,
            f"Devolución real: {prestamo.fecha_devolucion_real.strftime('%d/%m/%Y')}",
        )

    y = y - box_h - 0.14 * inch

    # Tabla de ítems prestados
    c.setFillColor(azul_oscuro)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(margen, y, "EQUIPOS Y COMPONENTES ENTREGADOS EN PRÉSTAMO")
    y -= 0.18 * inch

    # Encabezado tabla
    c.setFillColor(azul_marca)
    c.rect(margen, y - 0.06 * inch, w - 2 * margen, 0.24 * inch, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 8)
    col_tipo = margen + 6
    col_ref = margen + 72
    col_desc = margen + 185
    col_cond = w - margen - 115
    col_cant = w - margen - 8

    c.drawString(col_tipo, y + 0.02 * inch, "TIPO")
    c.drawString(col_ref, y + 0.02 * inch, "SERIAL / SKU")
    c.drawString(col_desc, y + 0.02 * inch, "DESCRIPCIÓN")
    c.drawString(col_cond, y + 0.02 * inch, "CONDICIÓN")
    c.drawRightString(col_cant, y + 0.02 * inch, "CANT.")
    y -= 0.24 * inch

    c.setFont("Helvetica", 8.2)
    for idx, it in enumerate(prestamo.items):
        if y < 2.4 * inch:
            c.showPage()
            y = dibujar_encabezado()
        if idx % 2 == 1:
            c.setFillColor(gris_suave)
            c.rect(margen, y - 0.06 * inch, w - 2 * margen, 0.24 * inch, fill=1, stroke=0)

        c.setFillColor(texto_oscuro)
        ref = it.serial if it.tipo_item == "EQUIPO" else it.sku
        desc_corta = (it.descripcion or "")[:44]
        cond_txt = (it.estado_entrega or "OPERATIVO")[:16]
        c.drawString(col_tipo, y + 0.02 * inch, it.tipo_item)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(col_ref, y + 0.02 * inch, (ref or "—")[:20])
        c.setFont("Helvetica", 8)
        c.drawString(col_desc, y + 0.02 * inch, desc_corta)
        c.drawString(col_cond, y + 0.02 * inch, cond_txt)
        c.setFont("Helvetica-Bold", 8.2)
        c.drawRightString(col_cant, y + 0.02 * inch, str(it.cantidad_prestada))
        c.setFont("Helvetica", 8.2)

        c.setStrokeColor(gris_borde)
        c.setLineWidth(0.4)
        c.line(margen, y - 0.06 * inch, w - margen, y - 0.06 * inch)
        y -= 0.24 * inch

    y -= 0.16 * inch

    # Sección Nota / Observaciones
    nota_texto = (prestamo.nota or "").strip()
    if nota_texto:
        lineas_nota = _envolver_texto(nota_texto, 95)
        alto_nota = max(0.55 * inch, (len(lineas_nota) * 11 + 26))
        if y - alto_nota < 1.9 * inch:
            c.showPage()
            y = dibujar_encabezado()
        c.setFillColor(colors.HexColor("#F8FAFC"))
        c.setStrokeColor(celeste)
        c.setLineWidth(0.8)
        c.roundRect(margen, y - alto_nota, w - 2 * margen, alto_nota, 5, fill=1, stroke=1)
        c.setFillColor(azul_oscuro)
        c.setFont("Helvetica-Bold", 8.2)
        c.drawString(margen + 10, y - 14, "NOTA / OBSERVACIONES Y CONDICIONES:")
        c.setFillColor(texto_oscuro)
        c.setFont("Helvetica", 8.2)
        ny = y - 27
        for ln in lineas_nota:
            c.drawString(margen + 10, ny, ln)
            ny -= 11
        y = y - alto_nota - 0.18 * inch

    # Cláusula de custodia y responsabilidad
    razon_emp = MARCA_MEGALAPTOP.get("razon_social") or MARCA_MEGALAPTOP.get("nombre") or "MEGALAPTOP, C.A."
    clausula = (
        f"CLÁUSULA DE CUSTODIA Y RESPONSABILIDAD: Quien suscribe declara recibir de {razon_emp} "
        "los equipos y/o componentes detallados en la presente nota en calidad de préstamo temporal, comprometiéndose "
        "a custodiarlos con diligencia, no cederlos a terceros y devolverlos en las mismas condiciones recibidas en o "
        "antes de la fecha estimada de retorno. En caso de extravío, daño por mal uso o decisión de compra, el receptor "
        "asume el valor comercial acordado mediante la correspondiente Nota de Venta o Prenota."
    )
    lineas_clausula = _envolver_texto(clausula, 106)
    if y < 1.95 * inch:
        c.showPage()
        y = dibujar_encabezado()

    c.setFillColor(texto_muted)
    c.setFont("Helvetica", 7.3)
    cy = min(y, 2.05 * inch)
    for ln in lineas_clausula:
        c.drawString(margen, cy, ln)
        cy -= 9.5

    # Bloque de firmas
    y_firma = 0.95 * inch
    ancho_firma = 2.65 * inch
    c.setStrokeColor(azul_oscuro)
    c.setLineWidth(0.9)
    c.line(margen + 0.25 * inch, y_firma, margen + 0.25 * inch + ancho_firma, y_firma)
    c.line(w - margen - 0.25 * inch - ancho_firma, y_firma, w - margen - 0.25 * inch, y_firma)

    c.setFillColor(azul_oscuro)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawCentredString(margen + 0.25 * inch + ancho_firma / 2, y_firma - 13, "Entregado por")
    c.drawCentredString(
        w - margen - 0.25 * inch - ancho_firma / 2, y_firma - 13, "Recibido conforme por"
    )
    c.setFillColor(texto_muted)
    c.setFont("Helvetica", 7.8)
    resp_nombre = prestamo.responsable.nombre if prestamo.responsable else razon_emp
    c.drawCentredString(margen + 0.25 * inch + ancho_firma / 2, y_firma - 24, resp_nombre)
    c.drawCentredString(
        w - margen - 0.25 * inch - ancho_firma / 2,
        y_firma - 24,
        f"{prestamo.destinatario_nombre}"
        + (f" ({prestamo.destinatario_documento})" if prestamo.destinatario_documento else ""),
    )

    c.save()
    return buf.getvalue()
