"""Generador de Etiquetas PDF por Serial y SKU (Code128 + QR) para MEGALAPTOP C.A.
Formatos soportados:
- termica: etiqueta adhesiva térmica 50x30mm horizontal (NIIMBOT B1, 1 etiqueta por página)
- carta: hoja tamaño carta (Letter) con cuadrícula recortable/autoadhesiva de 2x4 (8 etiquetas por página)
Modos de etiqueta de equipo:
- recepcion: ingreso / por preparar (specs pendientes, lote, fecha)
- final: listo para venta (franja obligatoria CPU | RAM | Disco, garantía 6 meses)
- auto: selecciona 'final' si el equipo está LISTO o verificado, si no 'recepcion'
"""
from __future__ import annotations

from io import BytesIO
import os
import re
from typing import Any, Literal
from urllib.parse import quote

from reportlab.graphics import renderPDF, renderSVG
from reportlab.graphics.barcode import code128, qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas


COLOR_MEGALAPTOP_AZUL = colors.HexColor("#1F3673")
COLOR_MEGALAPTOP_OSCURO = colors.HexColor("#152652")
COLOR_MEGALAPTOP_CLARO = colors.HexColor("#EFF4FF")
COLOR_GRIS_TEXTO = colors.HexColor("#4B5563")
COLOR_BORDE = colors.HexColor("#D1D5DB")
COLOR_VERDE = colors.HexColor("#047857")
COLOR_AMBAR = colors.HexColor("#B45309")
COLOR_ROJO = colors.HexColor("#B91C1C")


def _resolver_frontend_url() -> str:
    frontend_url = (
        os.getenv("APP_WEB_URL")
        or os.getenv("FRONTEND_URL")
        or "https://megalaptop-web.vercel.app"
    ).rstrip("/")
    if (
        "localhost" in frontend_url
        or "127.0.0.1" in frontend_url
        or "-two.vercel.app" in frontend_url
        or "megalaptop-admin-web" in frontend_url
        or "tekio" in frontend_url.lower()
    ):
        frontend_url = "https://megalaptop-web.vercel.app"
    return frontend_url


def _truncar(texto: str, max_chars: int) -> str:
    limpio = " ".join(str(texto or "").split()).strip()
    if len(limpio) <= max_chars:
        return limpio
    return limpio[: max(1, max_chars - 1)].rstrip() + "…"


def _limpiar_cpu_corto(cpu_raw: str) -> str:
    txt = " ".join(str(cpu_raw or "").split()).strip()
    if not txt:
        return ""
    txt = re.sub(r"\(R\)|\(TM\)|CPU\s*@.*$|@\s*\d+(?:\.\d+)?\s*GHz", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bIntel\s+Core\b", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bAMD\b", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\bProcessor\b", "", txt, flags=re.IGNORECASE)
    return " ".join(txt.split()).strip()


def _formatear_ram_etiqueta(ram_raw: str, config_raw: str = "") -> str:
    """Extrae y formatea la capacidad de RAM (ej. '16GB RAM') o devuelve 'Sin RAM' si está vacía/0."""
    txt = " ".join(str(ram_raw or "").split()).strip()
    if not txt and config_raw:
        m_cfg = re.search(
            r"(\d+)\s*GB\s*(?:DDR\d[A-Z]?|LPDDR\d[A-Z]?|RAM|TOTAL)",
            config_raw,
            flags=re.IGNORECASE,
        )
        if not m_cfg:
            m_cfg = re.search(r"\b(4|8|12|16|20|24|32|48|64)\s*GB\b", config_raw, flags=re.IGNORECASE)
        if m_cfg:
            txt = f"{m_cfg.group(1)}GB"

    low = txt.lower().strip()
    if not low or low in ("0", "0gb", "0 gb", "sin ram", "no", "none", "n/a", "-", "pendiente"):
        return "Sin RAM"

    m_tot = re.search(r"(\d+)\s*GB\s*total", txt, flags=re.IGNORECASE)
    if m_tot:
        gb = int(m_tot.group(1))
        return "Sin RAM" if gb <= 0 else f"{gb}GB RAM"

    m_gb = re.search(r"(\d+)\s*GB", txt, flags=re.IGNORECASE)
    if m_gb:
        gb = int(m_gb.group(1))
        return "Sin RAM" if gb <= 0 else f"{gb}GB RAM"

    if txt.isdigit():
        gb = int(txt)
        return "Sin RAM" if gb <= 0 else f"{gb}GB RAM"

    return txt if "ram" in low else f"{txt} RAM"


def _formatear_disco_etiqueta(disco_raw: str, config_raw: str = "") -> str:
    """Extrae y formatea la capacidad de disco (ej. '512GB SSD') o devuelve 'Sin Disco' si está vacía/0."""
    txt = " ".join(str(disco_raw or "").split()).strip()
    if not txt and config_raw:
        matches = list(
            re.finditer(
                r"(\d+(?:\.\d+)?)\s*(TB|GB)(?:\s*(NVME|SSD|M\.2|HDD|SATA))?",
                config_raw,
                flags=re.IGNORECASE,
            )
        )
        for m in matches:
            val_num = float(m.group(1))
            unidad = m.group(2).upper()
            tipo_d = (m.group(3) or "").upper()
            if unidad == "TB" or val_num >= 100 or tipo_d in ("NVME", "SSD", "M.2", "HDD", "SATA"):
                txt = f"{m.group(1)}{unidad} {tipo_d}".strip()
                break

    low = txt.lower().strip()
    if not low or low in ("0", "0gb", "0 gb", "sin disco", "s/d", "no", "none", "n/a", "-", "pendiente"):
        return "Sin Disco"

    tipo_suf = "NVMe" if "nvme" in low else ("HDD" if "hdd" in low else "SSD")
    m_tb = re.search(r"(\d+(?:\.\d+)?)\s*TB", txt, flags=re.IGNORECASE)
    if m_tb:
        val_f = float(m_tb.group(1))
        if val_f <= 0:
            return "Sin Disco"
        val_s = str(int(val_f)) if val_f.is_integer() else m_tb.group(1)
        return f"{val_s}TB {tipo_suf}"

    m_gb = re.search(r"(\d+)\s*GB", txt, flags=re.IGNORECASE)
    if m_gb:
        gb = int(m_gb.group(1))
        if gb <= 0:
            return "Sin Disco"
        if 110 <= gb <= 130:
            gb = 128
        elif 220 <= gb <= 260:
            gb = 256
        elif 460 <= gb <= 520:
            gb = 512
        elif 900 <= gb <= 1024:
            return f"1TB {tipo_suf}"
        return f"{gb}GB {tipo_suf}"

    if txt.isdigit():
        gb = int(txt)
        return "Sin Disco" if gb <= 0 else f"{gb}GB {tipo_suf}"

    return txt


def _extraer_specs_etiqueta(datos: dict[str, Any]) -> tuple[str, str, str, str]:
    """Retorna (cpu_corto, ram_fmt, disco_fmt, franja_hardware)."""
    config = str(datos.get("configuracion") or "").strip()
    cpu_raw = str(datos.get("procesador") or "").strip()
    if not cpu_raw and config:
        primero = config.split("/")[0].strip()
        if re.search(r"(i[3579]|ryzen|celeron|pentium|xeon|athlon|m[1234]|core)", primero, flags=re.IGNORECASE):
            cpu_raw = primero

    ram_raw = (
        datos.get("ram")
        or datos.get("memoria_ram")
        or datos.get("ram_detectada")
        or ""
    )
    disco_raw = (
        datos.get("almacenamiento")
        or datos.get("disco")
        or datos.get("capacidad_disco")
        or datos.get("disco_detectado")
        or ""
    )

    cpu_corto = _limpiar_cpu_corto(cpu_raw)
    ram_fmt = _formatear_ram_etiqueta(str(ram_raw or ""), config)
    disco_fmt = _formatear_disco_etiqueta(str(disco_raw or ""), config)

    partes_hw = [p for p in [cpu_corto, ram_fmt, disco_fmt] if p]
    franja_hw = " | ".join(partes_hw)
    return cpu_corto, ram_fmt, disco_fmt, franja_hw


def _resolver_tipo_etiqueta(
    datos: dict[str, Any],
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> Literal["recepcion", "final"]:
    t = (tipo or "auto").strip().lower()
    if t == "recepcion":
        return "recepcion"
    if t == "final":
        return "final"
    verificado = bool(datos.get("especificaciones_verificadas"))
    estado = str(datos.get("estado") or "").upper()
    return "final" if (verificado or estado == "LISTO") else "recepcion"


def _dibujar_etiqueta(
    c: canvas.Canvas,
    x: float,
    y: float,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "MEGALAPTOP C.A.",
    dibujar_borde: bool = True,
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> None:
    """Dibuja una etiqueta completa (Carta 2x4) en modo 'recepcion' o 'final'."""
    pad = 2.6 * mm
    serial = str(datos.get("serial") or "").strip().upper()
    provisional = bool(datos.get("serial_provisional"))
    estado = str(datos.get("estado") or "").upper()
    version = int(datos.get("version_etiqueta") or 1)
    marca = str(datos.get("marca") or "").strip()
    modelo = str(datos.get("modelo") or "").strip()
    lote = str(datos.get("numero_compra") or "").strip()
    fecha_ing = str(datos.get("fecha_recepcion") or "").strip()
    cargador = bool(datos.get("incluye_cargador", True))
    tipo_efectivo = _resolver_tipo_etiqueta(datos, tipo)
    _, ram_fmt, disco_fmt, franja_hw = _extraer_specs_etiqueta(datos)

    c.saveState()

    if dibujar_borde:
        c.setStrokeColor(COLOR_BORDE)
        c.setLineWidth(0.6)
        c.roundRect(x, y, w, h, 2.2 * mm, stroke=1, fill=0)

    # Franja superior oscura de marca
    header_h = 6.0 * mm
    c.setFillColor(COLOR_MEGALAPTOP_OSCURO)
    c.roundRect(x, y + h - header_h, w, header_h, 2.0 * mm, stroke=0, fill=1)
    c.rect(x, y + h - header_h, w, 2.0 * mm, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + pad, y + h - header_h + 1.9 * mm, _truncar(f"{nombre_tienda} v{version}", 24))

    # Badge de estado en cabecera derecha
    if provisional:
        badge_txt = "PROVISIONAL"
        badge_bg = COLOR_ROJO
    elif estado == "HOSPITAL":
        badge_txt = "HOSPITAL"
        badge_bg = COLOR_ROJO
    elif tipo_efectivo == "final":
        badge_txt = "LISTO" if estado == "LISTO" else "VERIFICADO"
        badge_bg = COLOR_VERDE
    else:
        badge_txt = "RECEPCIÓN"
        badge_bg = COLOR_AMBAR

    badge_w = 22.5 * mm if len(badge_txt) > 8 else 18.5 * mm
    badge_h = 4.0 * mm
    bx = x + w - pad - badge_w
    by = y + h - header_h + 1.0 * mm
    c.setFillColor(badge_bg)
    c.roundRect(bx, by, badge_w, badge_h, 1.1 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 5.6)
    c.drawCentredString(bx + badge_w / 2, by + 1.2 * mm, badge_txt)

    # Área de contenido
    top_y = y + h - header_h - 1.5 * mm
    qr_size = 15.0 * mm
    qr_x = x + w - pad - qr_size
    qr_y = y + pad + 3.2 * mm

    # QR inteligente del serial
    try:
        frontend_url = _resolver_frontend_url()
        qr_payload = (
            f"{frontend_url}/escaner?serial={quote(serial)}"
            if serial
            else "SIN-SERIAL"
        )
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    # Marca y Modelo exacto
    info_x = x + pad
    titulo_eq = (
        modelo
        if (marca and modelo.lower().startswith(marca.lower()))
        else f"{marca} {modelo}".strip()
    ) or "Equipo sin modelo"
    c.setFillColor(COLOR_MEGALAPTOP_OSCURO)
    c.setFont("Helvetica-Bold", 8.2)
    c.drawString(info_x, top_y - 2.6 * mm, _truncar(titulo_eq, 42))

    # Franja destacada de Hardware o nota de Recepción
    hw_y = top_y - 7.8 * mm
    hw_w = w - 2 * pad
    if tipo_efectivo == "final":
        c.setFillColor(COLOR_MEGALAPTOP_CLARO)
        c.setStrokeColor(COLOR_MEGALAPTOP_AZUL)
        c.setLineWidth(0.5)
        c.roundRect(info_x, hw_y - 1.0 * mm, hw_w, 4.6 * mm, 1.0 * mm, stroke=1, fill=1)
        c.setFillColor(COLOR_MEGALAPTOP_OSCURO)
        c.setFont("Helvetica-Bold", 6.6)
        c.drawString(info_x + 1.5 * mm, hw_y + 0.5 * mm, _truncar(franja_hw, 50))
    else:
        c.setFillColor(colors.HexColor("#FEF3C7"))
        c.setStrokeColor(COLOR_AMBAR)
        c.setLineWidth(0.4)
        c.roundRect(info_x, hw_y - 1.0 * mm, hw_w, 4.6 * mm, 1.0 * mm, stroke=1, fill=1)
        c.setFillColor(COLOR_MEGALAPTOP_OSCURO)
        c.setFont("Helvetica-Bold", 6.2)
        if ram_fmt == "Sin RAM" and disco_fmt == "Sin Disco":
            txt_rec = f"Specs pendientes | {ram_fmt} | {disco_fmt}"
        else:
            txt_rec = franja_hw
        c.drawString(info_x + 1.5 * mm, hw_y + 0.5 * mm, _truncar(txt_rec, 50))

    # S/N en negrita + Código de barras Code128
    sn_y = hw_y - 4.6 * mm
    c.setFillColor(COLOR_MEGALAPTOP_OSCURO)
    serial_font = 9.2 if len(serial) <= 16 else 7.6
    c.setFont("Helvetica-Bold", serial_font)
    c.drawString(info_x, sn_y, _truncar(f"S/N: {serial or 'SIN SERIAL'}", 30))

    bc_y = sn_y - 8.0 * mm
    bc_max_w = w - 2 * pad - qr_size - 2.0 * mm
    try:
        bar_w = 0.26 * mm if len(serial) <= 14 else (0.20 * mm if len(serial) <= 20 else 0.16 * mm)
        bc = code128.Code128(
            serial or "SIN-SERIAL",
            barHeight=6.8 * mm,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(info_x, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            bc.drawOn(c, info_x, bc_y)
    except Exception:
        pass

    # Pie compacto
    pie_y = y + 1.8 * mm
    c.setFillColor(COLOR_GRIS_TEXTO)
    c.setFont("Helvetica-Bold" if tipo_efectivo == "final" else "Helvetica", 5.6)
    if tipo_efectivo == "final":
        c.drawString(info_x, pie_y, "Garantía 6 meses | Batería mín. 2h")
    else:
        lote_txt = f"Lote: {lote}" if lote else "Recepción"
        c.drawString(
            info_x,
            pie_y,
            _truncar(f"{lote_txt} | Ingreso: {fecha_ing or '—'} | Cargador: {'Sí' if cargador else 'No'}", 54),
        )

    c.restoreState()


def _dibujar_etiqueta_50x30(
    c: canvas.Canvas,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "MEGALAPTOP",
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> None:
    """Layout horizontal de alta nitidez para rollo térmico adhesivo 50x30mm (NIIMBOT B1).
    Soporta tipo='recepcion' (ingreso sin specs) y tipo='final' (listo para venta con RAM/Disco).
    """
    pad = 1.3 * mm
    serial = str(datos.get("serial") or "").strip().upper()
    provisional = bool(datos.get("serial_provisional"))
    estado = str(datos.get("estado") or "").upper()
    version = int(datos.get("version_etiqueta") or 1)
    marca = str(datos.get("marca") or "").strip()
    modelo = str(datos.get("modelo") or "").strip()
    lote = str(datos.get("numero_compra") or "").strip()
    fecha_ing = str(datos.get("fecha_recepcion") or "").strip()
    tipo_efectivo = _resolver_tipo_etiqueta(datos, tipo)
    cpu_corto, ram_fmt, disco_fmt, franja_hw = _extraer_specs_etiqueta(datos)

    c.saveState()

    # 1. Barra superior compacta (3.4mm)
    header_h = 3.4 * mm
    c.setFillColor(colors.black)
    c.rect(0.8 * mm, h - header_h - 0.5 * mm, w - 1.6 * mm, header_h, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 6.0)
    c.drawString(pad + 0.3 * mm, h - header_h + 0.5 * mm, f"{_truncar(nombre_tienda, 12)} v{version}")

    if provisional:
        badge_txt = "PROVISIONAL"
    elif estado == "HOSPITAL":
        badge_txt = "HOSPITAL"
    elif tipo_efectivo == "final":
        badge_txt = "LISTO" if estado == "LISTO" else "VERIFICADO"
    else:
        badge_txt = "RECEPCION"

    c.setFont("Helvetica-Bold", 5.5)
    c.drawRightString(w - pad - 0.3 * mm, h - header_h + 0.5 * mm, badge_txt)

    # 2. QR en la derecha (11.8x11.8mm)
    qr_size = 11.8 * mm
    qr_x = w - pad - qr_size
    qr_y = 9.0 * mm
    try:
        frontend_url = _resolver_frontend_url()
        qr_payload = (
            f"{frontend_url}/escaner?serial={quote(serial)}"
            if serial
            else "SIN-SERIAL"
        )
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    # 3. Bloque superior izquierdo (Marca/Modelo + S/N)
    top_y = h - header_h - 1.1 * mm
    titulo_eq = (
        modelo
        if (marca and modelo.lower().startswith(marca.lower()))
        else f"{marca} {modelo}".strip()
    ) or "Equipo"

    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 6.5)
    c.drawString(pad, top_y - 2.2 * mm, _truncar(titulo_eq, 28))

    # 4. Línea de Hardware / Recepción destacada
    if tipo_efectivo == "final":
        cpu_compacto = _truncar(cpu_corto, 14) if cpu_corto else ""
        franja_50 = " | ".join(p for p in [cpu_compacto, ram_fmt, disco_fmt] if p)
        box_y = top_y - 7.0 * mm
        box_w = w - 2 * pad - qr_size - 1.0 * mm
        c.setStrokeColor(colors.black)
        c.setLineWidth(0.45)
        c.rect(pad, box_y, box_w, 3.8 * mm, stroke=1, fill=0)
        hw_font = 5.0 if len(franja_50) <= 28 else (4.4 if len(franja_50) <= 36 else 4.0)
        c.setFont("Helvetica-Bold", hw_font)
        c.drawString(pad + 0.7 * mm, box_y + 1.1 * mm, franja_50)
    else:
        c.setFont("Helvetica-Bold", 5.1)
        if ram_fmt == "Sin RAM" and disco_fmt == "Sin Disco":
            linea_rec = "Pendiente | Sin RAM | Sin Disco"
        else:
            linea_rec = franja_hw
        c.drawString(pad, top_y - 4.9 * mm, _truncar(linea_rec, 38))
        c.setFont("Helvetica", 4.7)
        meta_rec = " · ".join(p for p in [lote, fecha_ing] if p) or "Ingreso / Por preparar"
        c.drawString(pad, top_y - 7.2 * mm, _truncar(meta_rec, 34))

    # 5. S/N en negrita grande
    sn_txt = f"S/N: {serial or 'SIN SERIAL'}"
    sn_font = 7.2 if len(sn_txt) <= 18 else (6.2 if len(sn_txt) <= 23 else 5.4)
    c.setFont("Helvetica-Bold", sn_font)
    c.drawString(pad, top_y - 10.6 * mm, _truncar(sn_txt, 28))

    # 6. Código de barras Code128 en la franja inferior
    bc_y = 3.0 * mm if tipo_efectivo == "final" else 1.4 * mm
    bc_h = 4.8 * mm if tipo_efectivo == "final" else 5.8 * mm
    bc_max_w = w - 2 * pad
    try:
        bar_w = 0.25 * mm if len(serial) <= 14 else 0.19 * mm
        bc = code128.Code128(
            serial or "SIN-SERIAL",
            barHeight=bc_h,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(pad, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            offset_x = pad + max(0.0, (bc_max_w - bc.width) / 2.0)
            bc.drawOn(c, offset_x, bc_y)
    except Exception:
        pass

    # 7. Pie compacto en Etiqueta Final
    if tipo_efectivo == "final":
        c.setFillColor(colors.black)
        c.setFont("Helvetica-Bold", 4.6)
        c.drawCentredString(w / 2.0, 1.0 * mm, "Garantia 6 meses | Bateria min. 2h")

    c.restoreState()


def generar_etiquetas_pdf(
    equipos_datos: list[dict[str, Any]],
    formato: Literal["termica", "carta"] = "termica",
    nombre_tienda: str = "MEGALAPTOP C.A.",
    tipo: Literal["auto", "recepcion", "final"] = "auto",
) -> bytes:
    """Genera el PDF con una o varias etiquetas de equipos (tipo: auto | recepcion | final)."""
    buf = BytesIO()
    fmt = (formato or "termica").strip().lower()

    if fmt == "carta":
        page_w, page_h = letter
        c = canvas.Canvas(buf, pagesize=letter)
        margin_x = 12 * mm
        margin_y = 14 * mm
        cols = 2
        rows = 4
        gap_x = 6 * mm
        gap_y = 5 * mm
        cell_w = (page_w - 2 * margin_x - (cols - 1) * gap_x) / cols
        cell_h = (page_h - 2 * margin_y - (rows - 1) * gap_y) / rows

        for idx, eq_d in enumerate(equipos_datos):
            pos = idx % (cols * rows)
            if idx > 0 and pos == 0:
                c.showPage()
            col_i = pos % cols
            row_i = pos // cols
            x = margin_x + col_i * (cell_w + gap_x)
            y = page_h - margin_y - (row_i + 1) * cell_h - row_i * gap_y
            _dibujar_etiqueta(
                c,
                x,
                y,
                cell_w,
                cell_h,
                eq_d,
                nombre_tienda=nombre_tienda,
                dibujar_borde=True,
                tipo=tipo,
            )
        c.save()
        return buf.getvalue()

    et_w, et_h = 50 * mm, 30 * mm
    c = canvas.Canvas(buf, pagesize=(et_w, et_h))
    for idx, eq_d in enumerate(equipos_datos):
        if idx > 0:
            c.showPage()
        _dibujar_etiqueta_50x30(
            c,
            et_w,
            et_h,
            eq_d,
            nombre_tienda="MEGALAPTOP",
            tipo=tipo,
        )
    c.save()
    return buf.getvalue()


def generar_qr_svg(contenido: str, size_px: int = 220) -> str:
    """Genera un SVG limpio de código QR (usado para vincular escáner móvil con Windows)."""
    qr_widget = qr.QrCodeWidget(contenido or "MEGALAPTOP")
    bounds = qr_widget.getBounds()
    bw = max(1.0, bounds[2] - bounds[0])
    bh = max(1.0, bounds[3] - bounds[1])
    drawing = Drawing(
        size_px,
        size_px,
        transform=[size_px / bw, 0, 0, size_px / bh, 0, 0],
    )
    drawing.add(qr_widget)
    return renderSVG.drawToString(drawing)


def _dibujar_etiqueta_articulo_50x30(
    c: canvas.Canvas,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "MEGALAPTOP",
) -> None:
    """Dibuja una etiqueta térmica horizontal 50x30mm para Componentes y Accesorios (por SKU)."""
    pad = 1.4 * mm
    sku = str(datos.get("sku") or "").strip().upper()
    descripcion = str(datos.get("descripcion") or "").strip() or "Componente / Accesorio"
    tipo = str(datos.get("tipo") or "COMPONENTE").strip().upper()
    categoria = str(datos.get("categoria") or "").strip()

    c.saveState()

    # Franja superior (3.4mm)
    header_h = 3.4 * mm
    c.setFillColor(colors.black)
    c.rect(pad, h - header_h, w - 2 * pad, header_h, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 6.2)
    c.drawString(pad + 0.4 * mm, h - header_h + 0.6 * mm, _truncar(nombre_tienda, 14))
    c.setFont("Helvetica-Bold", 5.6)
    c.drawRightString(w - pad - 0.4 * mm, h - header_h + 0.7 * mm, _truncar(tipo, 12))

    # QR en la derecha (14.6x14.6mm) apuntando a /escaner?sku=<SKU>
    qr_size = 14.6 * mm
    qr_x = w - pad - qr_size
    qr_y = 8.4 * mm
    try:
        frontend_url = _resolver_frontend_url()
        qr_payload = f"{frontend_url}/escaner?sku={quote(sku)}" if sku else "SIN-SKU"
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    # Texto a la izquierda del QR
    top_y = h - header_h - 1.4 * mm
    c.setFillColor(colors.black)
    sku_font = 8.3 if len(sku) <= 13 else (7.0 if len(sku) <= 18 else 5.8)
    c.setFont("Helvetica-Bold", sku_font)
    c.drawString(pad, top_y - 2.6 * mm, _truncar(sku or "SIN SKU", 24))

    c.setFont("Helvetica-Bold", 5.8)
    desc_limpia = " ".join(descripcion.split())
    linea1 = desc_limpia[:26]
    resto = desc_limpia[26:].strip()
    if resto and len(desc_limpia) > 26:
        corte = desc_limpia.rfind(" ", 0, 27)
        if corte > 10:
            linea1 = desc_limpia[:corte]
            resto = desc_limpia[corte + 1 :].strip()
    c.drawString(pad, top_y - 5.8 * mm, _truncar(linea1, 27))
    if resto:
        c.setFont("Helvetica", 5.4)
        c.drawString(pad, top_y - 8.4 * mm, _truncar(resto, 29))

    if categoria:
        c.setFont("Helvetica", 4.9)
        c.drawString(pad, top_y - 11.1 * mm, _truncar(f"Cat: {categoria}", 29))

    # Código de barras Code128 del SKU en la franja inferior
    bc_y = 1.4 * mm
    bc_max_w = w - 2 * pad
    try:
        bar_w = 0.25 * mm if len(sku) <= 14 else 0.19 * mm
        bc = code128.Code128(
            sku or "SIN-SKU",
            barHeight=5.8 * mm,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(pad, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            offset_x = pad + max(0.0, (bc_max_w - bc.width) / 2.0)
            bc.drawOn(c, offset_x, bc_y)
    except Exception:
        pass

    c.restoreState()


def _dibujar_etiqueta_articulo_carta(
    c: canvas.Canvas,
    x: float,
    y: float,
    w: float,
    h: float,
    datos: dict[str, Any],
    nombre_tienda: str = "MEGALAPTOP C.A.",
) -> None:
    """Dibuja una etiqueta de componente/accesorio (SKU + QR + Code128) en hoja carta 2x4."""
    pad = 2.6 * mm
    sku = str(datos.get("sku") or "").strip().upper()
    descripcion = str(datos.get("descripcion") or "").strip() or "Componente / Accesorio"
    tipo = str(datos.get("tipo") or "COMPONENTE").strip().upper()
    categoria = str(datos.get("categoria") or "").strip()

    c.saveState()
    c.setStrokeColor(COLOR_BORDE)
    c.setLineWidth(0.6)
    c.roundRect(x, y, w, h, 2.2 * mm, stroke=1, fill=0)

    header_h = 6.2 * mm
    c.setFillColor(COLOR_MEGALAPTOP_OSCURO)
    c.roundRect(x, y + h - header_h, w, header_h, 2.0 * mm, stroke=0, fill=1)
    c.rect(x, y + h - header_h, w, 2.0 * mm, stroke=0, fill=1)

    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 7.2)
    c.drawString(x + pad, y + h - header_h + 2.0 * mm, _truncar(nombre_tienda, 22))

    badge_w = 22.0 * mm
    badge_h = 4.2 * mm
    bx = x + w - pad - badge_w
    by = y + h - header_h + 1.0 * mm
    c.setFillColor(COLOR_MEGALAPTOP_AZUL)
    c.roundRect(bx, by, badge_w, badge_h, 1.1 * mm, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 5.6)
    c.drawCentredString(bx + badge_w / 2, by + 1.3 * mm, _truncar(tipo, 12))

    qr_size = 16.5 * mm
    qr_x = x + w - pad - qr_size
    qr_y = y + pad + 1.2 * mm
    try:
        frontend_url = _resolver_frontend_url()
        qr_payload = f"{frontend_url}/escaner?sku={quote(sku)}" if sku else "SIN-SKU"
        qr_widget = qr.QrCodeWidget(qr_payload)
        bounds = qr_widget.getBounds()
        bw = max(1.0, bounds[2] - bounds[0])
        bh = max(1.0, bounds[3] - bounds[1])
        d_qr = Drawing(qr_size, qr_size, transform=[qr_size / bw, 0, 0, qr_size / bh, 0, 0])
        d_qr.add(qr_widget)
        renderPDF.draw(d_qr, c, qr_x, qr_y)
    except Exception:
        pass

    top_y = y + h - header_h - 2.2 * mm
    c.setFillColor(COLOR_MEGALAPTOP_OSCURO)
    c.setFont("Helvetica-Bold", 11.5 if len(sku) <= 16 else 9.5)
    c.drawString(x + pad, top_y - 3.6 * mm, _truncar(sku or "SIN SKU", 26))

    c.setFont("Helvetica-Bold", 8.2)
    c.drawString(x + pad, top_y - 8.5 * mm, _truncar(descripcion, 34))

    c.setFillColor(COLOR_GRIS_TEXTO)
    c.setFont("Helvetica", 7.2)
    c.drawString(x + pad, top_y - 13.0 * mm, _truncar(f"Categoría: {categoria or 'General'}", 34))

    # Código de barras Code128 en la esquina inferior izquierda
    bc_y = y + pad + 2.0 * mm
    bc_max_w = max(25 * mm, w - qr_size - 3.5 * pad)
    try:
        bar_w = 0.28 * mm if len(sku) <= 14 else 0.21 * mm
        bc = code128.Code128(
            sku or "SIN-SKU",
            barHeight=8.5 * mm,
            barWidth=bar_w,
            quiet=False,
        )
        if bc.width > bc_max_w and bc.width > 0:
            scale = bc_max_w / bc.width
            c.saveState()
            c.translate(x + pad, bc_y)
            c.scale(scale, 1.0)
            bc.drawOn(c, 0, 0)
            c.restoreState()
        else:
            bc.drawOn(c, x + pad, bc_y)
    except Exception:
        pass

    c.restoreState()


def generar_etiquetas_articulos_pdf(
    articulos_datos: list[dict[str, Any]],
    formato: Literal["termica", "carta"] = "termica",
    nombre_tienda: str = "MEGALAPTOP C.A.",
) -> bytes:
    """Genera PDF con una o varias etiquetas QR + Code128 por SKU para componentes y accesorios."""
    buf = BytesIO()
    fmt = (formato or "termica").strip().lower()

    if fmt == "carta":
        page_w, page_h = letter
        c = canvas.Canvas(buf, pagesize=letter)
        margin_x = 12 * mm
        margin_y = 14 * mm
        cols = 2
        rows = 4
        gap_x = 6 * mm
        gap_y = 5 * mm
        cell_w = (page_w - 2 * margin_x - (cols - 1) * gap_x) / cols
        cell_h = (page_h - 2 * margin_y - (rows - 1) * gap_y) / rows

        for idx, art_d in enumerate(articulos_datos):
            pos = idx % (cols * rows)
            if idx > 0 and pos == 0:
                c.showPage()
            col_i = pos % cols
            row_i = pos // cols
            x = margin_x + col_i * (cell_w + gap_x)
            y = page_h - margin_y - (row_i + 1) * cell_h - row_i * gap_y
            _dibujar_etiqueta_articulo_carta(c, x, y, cell_w, cell_h, art_d, nombre_tienda=nombre_tienda)
        c.save()
        return buf.getvalue()

    et_w, et_h = 50 * mm, 30 * mm
    c = canvas.Canvas(buf, pagesize=(et_w, et_h))
    for idx, art_d in enumerate(articulos_datos):
        if idx > 0:
            c.showPage()
        _dibujar_etiqueta_articulo_50x30(c, et_w, et_h, art_d, nombre_tienda="MEGALAPTOP")
    c.save()
    return buf.getvalue()
