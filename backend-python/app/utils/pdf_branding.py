from __future__ import annotations

from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle

from app.core.brand import (
    MARCA_MEGALAPTOP,
    RUTA_ISOTIPO_MEGALAPTOP,
    RUTA_LOGO_MEGALAPTOP,
    RUTA_MARCA_AGUA_MEGALAPTOP,
    obtener_telefono_sucursal,
)


def construir_encabezado_corporativo(
    titulo_documento: str,
    *,
    subtitulo: str = "",
    sede: str | None = None,
    tipo_documento: str = "GENERAL",
    ancho_util: float = 7.3 * inch,
) -> list[Any]:
    """
    Encabezado estilo hoja membretada oficial de MegaLaptop, C.A.:
    - Izquierda: logotipo horizontal oficial
    - Derecha: Razón Social, RIF, Domicilio Fiscal y teléfonos oficiales
    - Separador fino en Azul Marino MegaLaptop (#1F3673)
    """
    color_primario = MARCA_MEGALAPTOP["colores"]["primario"]
    color_secundario = MARCA_MEGALAPTOP["colores"]["secundario"]
    color_tinta = MARCA_MEGALAPTOP["colores"]["tinta"]
    hex_primario = colors.HexColor(color_primario)
    hex_gris = colors.HexColor("#475569")

    tel_sede = obtener_telefono_sucursal(sede)
    tel_admin = MARCA_MEGALAPTOP["telefono_administracion"]
    extras_tel: list[str] = []
    if sede:
        extras_tel.append(f"{sede}: {tel_sede}")
    if tipo_documento.upper() == "FINANZAS" or not sede:
        if f"Administración: {tel_admin}" not in extras_tel and tel_sede != tel_admin:
            extras_tel.append(f"Administración: {tel_admin}")
        elif not extras_tel:
            extras_tel.append(f"Administración: {tel_admin}")

    estilo_der = ParagraphStyle(
        "MegaLaptopHeaderDer",
        fontName="Helvetica",
        fontSize=7.5,
        leading=10,
        alignment=2,
        textColor=hex_gris,
    )
    estilo_titulo = ParagraphStyle(
        "MegaLaptopDocTitulo",
        fontName="Helvetica-Bold",
        fontSize=12.5,
        leading=15,
        textColor=hex_primario,
    )
    estilo_sub = ParagraphStyle(
        "MegaLaptopDocSub",
        fontName="Helvetica",
        fontSize=8.5,
        leading=11,
        textColor=hex_gris,
    )

    if RUTA_LOGO_MEGALAPTOP.exists():
        celda_logo: Any = Image(str(RUTA_LOGO_MEGALAPTOP), width=1.85 * inch, height=0.52 * inch)
        celda_logo.hAlign = "LEFT"
    else:
        celda_logo = Paragraph(
            f"<b><font color='{color_primario}'>MEGA</font><font color='{color_secundario}'>LAPTOP</font></b>",
            estilo_titulo,
        )

    bloque_fiscal = Paragraph(
        f"<b><font color='{color_tinta}'>{MARCA_MEGALAPTOP['razon_social']}</font></b><br/>"
        f"RIF: <b>{MARCA_MEGALAPTOP['rif']}</b> · {MARCA_MEGALAPTOP['correo']}<br/>"
        f"{MARCA_MEGALAPTOP['domicilio_fiscal']}<br/>"
        f"<font color='{color_primario}'><b>{' · '.join(extras_tel)}</b></font>",
        estilo_der,
    )

    tabla_cab = Table(
        [[celda_logo, bloque_fiscal]],
        colWidths=[2.2 * inch, max(ancho_util - 2.2 * inch, 3.5 * inch)],
    )
    tabla_cab.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LINEBELOW", (0, 0), (-1, 0), 1.5, hex_primario),
            ]
        )
    )

    elementos: list[Any] = [tabla_cab, Spacer(1, 8), Paragraph(titulo_documento, estilo_titulo)]
    if subtitulo:
        elementos.append(Paragraph(subtitulo, estilo_sub))
    elementos.append(Spacer(1, 8))
    return elementos


def dibujar_marca_de_agua(pdf_canvas: Canvas, doc: Any = None) -> None:
    """
    Dibuja la marca de agua oficial de MegaLaptop C.A. centrada detrás del contenido
    de cada página con opacidad sutil (~7%). Compatible con SimpleDocTemplate
    (onFirstPage / onLaterPages) y con uso directo sobre Canvas.
    """
    ancho, alto = getattr(doc, "pagesize", None) or getattr(pdf_canvas, "_pagesize", letter)
    lado = 3.8 * inch
    x = (ancho - lado) / 2
    y = (alto - lado) / 2

    pdf_canvas.saveState()
    if RUTA_MARCA_AGUA_MEGALAPTOP.exists():
        # Imagen preprocesada con 7% de canal alfa para compatibilidad universal en visores PDF
        pdf_canvas.drawImage(
            str(RUTA_MARCA_AGUA_MEGALAPTOP),
            x,
            y,
            width=lado,
            height=lado,
            preserveAspectRatio=True,
            mask="auto",
        )
    elif RUTA_ISOTIPO_MEGALAPTOP.exists():
        if hasattr(pdf_canvas, "setFillAlpha"):
            pdf_canvas.setFillAlpha(0.07)
        pdf_canvas.drawImage(
            str(RUTA_ISOTIPO_MEGALAPTOP),
            x,
            y,
            width=lado,
            height=lado,
            preserveAspectRatio=True,
            mask="auto",
        )
    pdf_canvas.restoreState()
