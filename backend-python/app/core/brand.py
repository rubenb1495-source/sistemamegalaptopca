from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader


# ==============================================================================
# IDENTIDAD VISUAL, DATOS FISCALES Y TELÉFONOS OFICIALES — MEGALAPTOP, C.A.
# ==============================================================================
MARCA_MEGALAPTOP: dict[str, Any] = {
    "nombre_comercial": "MegaLaptop",
    "nombre_corto": "MegaLaptop",
    "razon_social": "MEGALAPTOP, C.A.",
    "rif": os.getenv("MEGALAPTOP_RIF", "J-50662367-6"),
    "correo": "megalaptop.ve@gmail.com",
    "correo_operativo": "megalaptop.ve@gmail.com",
    "domicilio_fiscal": (
        "Av. C.C. Free Market, Nivel Mezzanina, Local W-28, Urb. La Granja, Naguanagua, Carabobo"
    ),
    "direccion_principal": (
        "Av. C.C. Free Market, Nivel Mezzanina, Local W-28, Urb. La Granja, Naguanagua, Carabobo"
    ),
    "telefono_free_market": "0414-5522210",
    "telefono_gran_bazar": "0424-4525072",
    "telefono_administracion": "0424-2576444",
    "telefono_almacen_taller": "0424-6251263",
    "telefono_principal": "0424-2576444",
    "url_app": os.getenv("APP_WEB_URL", "https://megalaptop-admin-web.vercel.app"),
    "sucursales": [
        "MegaLaptop Free Market",
        "MegaLaptop Gran Bazar",
        "Almacén Cristal",
    ],
    "tiendas_cierre_diario": [
        "MegaLaptop Free Market",
        "MegaLaptop Gran Bazar",
    ],
    "color_primario": "#1F3673",
    "color_secundario": "#0FA8E0",
    "colores": {
        "primario": os.getenv("MEGALAPTOP_COLOR_PRIMARIO", "#1F3673"),
        "hover": os.getenv("MEGALAPTOP_COLOR_HOVER", "#152652"),
        "secundario": os.getenv("MEGALAPTOP_COLOR_SECUNDARIO", "#0FA8E0"),
        "tinta": os.getenv("MEGALAPTOP_COLOR_TINTA", "#0F172A"),
        "superficie": os.getenv("MEGALAPTOP_COLOR_SUPERFICIE", "#EEF4FB"),
        "fondo": os.getenv("MEGALAPTOP_COLOR_FONDO", "#F7FAFD"),
    },
    "politica_garantia": (
        "POLÍTICAS DE GARANTÍA: Todos los equipos cuentan con garantía por defectos de fábrica "
        "según el periodo indicado en esta nota. La garantía no cubre daños físicos, humedad, "
        "sobrecargas eléctricas, manipulación por terceros ni sellos de seguridad removidos. "
        "Es indispensable presentar esta nota de entrega para cualquier revisión técnica."
    ),
}


def obtener_telefono_sucursal(nombre_sucursal: str | None) -> str:
    """Devuelve el teléfono oficial de la sede indicada (o Administración por defecto)."""
    nom = (nombre_sucursal or "").strip().lower()
    if "free market" in nom:
        return MARCA_MEGALAPTOP["telefono_free_market"]
    if "gran bazar" in nom:
        return MARCA_MEGALAPTOP["telefono_gran_bazar"]
    if "cristal" in nom or "almac" in nom or "taller" in nom:
        return MARCA_MEGALAPTOP["telefono_almacen_taller"]
    return MARCA_MEGALAPTOP["telefono_administracion"]


def linea_telefonos_venta(nombre_sucursal: str | None) -> str:
    """Formato estándar para notas de venta y cotizaciones: sede emisora + Administración."""
    tel_sede = obtener_telefono_sucursal(nombre_sucursal)
    tel_admin = MARCA_MEGALAPTOP["telefono_administracion"]
    etiqueta_sede = (nombre_sucursal or "Sede").strip()
    if tel_sede == tel_admin:
        return f"Administración: {tel_admin}"
    return f"{etiqueta_sede}: {tel_sede} · Administración: {tel_admin}"


DIRECTORIO_ASSETS = Path(__file__).resolve().parents[2] / "assets"
RUTA_LOGO_MEGALAPTOP = DIRECTORIO_ASSETS / "megalaptop-logo-horizontal.png"
RUTA_ISOTIPO_MEGALAPTOP = DIRECTORIO_ASSETS / "megalaptop-isotipo.png"
RUTA_MARCA_AGUA_MEGALAPTOP = DIRECTORIO_ASSETS / "megalaptop-watermark.png"


def dibujar_encabezado_y_marca_agua(
    c: Any,
    titulo_documento: str,
    subtitulo: str = "",
    ancho: float = 612.0,
    alto: float = 792.0,
    telefono_contacto: str | None = None,
) -> float:
    """Dibuja marca de agua centrada (~7% opacidad) y encabezado oficial MegaLaptop; retorna Y inicial."""
    ruta_wm = (
        RUTA_MARCA_AGUA_MEGALAPTOP
        if RUTA_MARCA_AGUA_MEGALAPTOP.exists()
        else RUTA_ISOTIPO_MEGALAPTOP
    )
    if ruta_wm.exists():
        c.saveState()
        if ruta_wm == RUTA_ISOTIPO_MEGALAPTOP:
            try:
                c.setFillAlpha(0.07)
                c.setStrokeAlpha(0.07)
            except Exception:
                pass
        tam_wm = 260
        c.drawImage(
            ImageReader(str(ruta_wm)),
            (ancho - tam_wm) / 2,
            (alto - tam_wm) / 2,
            width=tam_wm,
            height=tam_wm,
            mask="auto",
            preserveAspectRatio=True,
        )
        c.restoreState()

    # Franja superior bicolor (Azul Marino #1F3673 + acento Cian #0FA8E0)
    c.setFillColor(HexColor(MARCA_MEGALAPTOP["colores"]["primario"]))
    c.rect(0, alto - 8, ancho, 8, fill=1, stroke=0)
    c.setFillColor(HexColor(MARCA_MEGALAPTOP["colores"]["secundario"]))
    c.rect(0, alto - 10.5, ancho, 2.5, fill=1, stroke=0)

    # Logo oficial izquierdo (o cabecera tipográfica limpia si aún no existe el PNG)
    if RUTA_LOGO_MEGALAPTOP.exists():
        c.drawImage(
            ImageReader(str(RUTA_LOGO_MEGALAPTOP)),
            42,
            alto - 64,
            width=145,
            height=42,
            mask="auto",
            preserveAspectRatio=True,
        )
    else:
        c.setFillColor(HexColor(MARCA_MEGALAPTOP["colores"]["primario"]))
        c.setFont("Helvetica-Bold", 16)
        c.drawString(42, alto - 42, MARCA_MEGALAPTOP["nombre_comercial"].upper())
        c.setFillColor(HexColor("#475569"))
        c.setFont("Helvetica", 8.5)
        c.drawString(42, alto - 56, MARCA_MEGALAPTOP["correo_operativo"])

    # Datos fiscales y teléfono alineados a la derecha (sin solapar con el logo izquierdo)
    tel_linea = telefono_contacto or f"Administración: {MARCA_MEGALAPTOP['telefono_administracion']}"
    c.setFillColor(HexColor(MARCA_MEGALAPTOP["colores"]["tinta"]))
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(ancho - 42, alto - 28, MARCA_MEGALAPTOP["razon_social"])
    c.setFont("Helvetica", 7.8)
    c.drawRightString(
        ancho - 42,
        alto - 39,
        f"RIF: {MARCA_MEGALAPTOP['rif']} · {MARCA_MEGALAPTOP['correo']}",
    )
    c.setFillColor(HexColor("#475569"))
    c.setFont("Helvetica", 7.2)
    c.drawRightString(ancho - 42, alto - 49, "Av. C.C. Free Market, Nivel Mezzanina, Local W-28,")
    c.drawRightString(ancho - 42, alto - 58, "Urb. La Granja, Naguanagua, Carabobo")
    c.setFillColor(HexColor(MARCA_MEGALAPTOP["colores"]["primario"]))
    c.setFont("Helvetica-Bold", 7.6)
    c.drawRightString(ancho - 42, alto - 68, f"Telf: {tel_linea}")

    # Separador y título del documento
    c.setStrokeColor(HexColor(MARCA_MEGALAPTOP["colores"]["primario"]))
    c.setLineWidth(1.2)
    c.line(42, alto - 76, ancho - 42, alto - 76)

    c.setFillColor(HexColor(MARCA_MEGALAPTOP["colores"]["primario"]))
    c.setFont("Helvetica-Bold", 13)
    c.drawString(42, alto - 96, titulo_documento)
    if subtitulo:
        c.setFillColor(HexColor("#475569"))
        c.setFont("Helvetica", 9.5)
        c.drawString(42, alto - 111, subtitulo)
        return alto - 130
    return alto - 116
