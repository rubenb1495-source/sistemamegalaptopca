"""Exportación unificada de Inventario (Equipos, Componentes y Accesorios) en Excel (.xlsx) y PDF (.pdf)
con selector estricto Con Costo / Sin Costo por rol.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.core.brand import MARCA_MEGALAPTOP
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo, MovimientoInventario
from app.rutas.catalogo import obtener_contexto_tasa, obtener_precio_vigente
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual
from app.utils.pdf_branding import construir_encabezado_corporativo, dibujar_marca_de_agua

enrutador = APIRouter(prefix="/api/inventario", tags=["Exportación de Inventario"])

ROLES_CON_COSTO = {RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value}


def _q2(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _f2(v: Decimal | float | int | None) -> float:
    return float(_q2(v))


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def _obtener_costos_promedio_articulos(bd: Session) -> dict[int, Decimal]:
    """Calcula el costo promedio ponderado positivo por articulo_id desde MovimientoInventario."""
    filas = (
        bd.query(
            MovimientoInventario.articulo_id,
            func.sum(MovimientoInventario.cantidad).label("cant"),
            func.sum(MovimientoInventario.cantidad * MovimientoInventario.costo_unitario_usd).label("val"),
        )
        .filter(
            MovimientoInventario.articulo_id.isnot(None),
            MovimientoInventario.equipo_id.is_(None),
            MovimientoInventario.cantidad > 0,
            MovimientoInventario.costo_unitario_usd > 0,
        )
        .group_by(MovimientoInventario.articulo_id)
        .all()
    )
    res: dict[int, Decimal] = {}
    for art_id, cant, val in filas:
        c = Decimal(cant or 0)
        v = Decimal(val or 0)
        if c > 0 and v > 0:
            res[int(art_id)] = _q2(v / c)
    return res


def _consultar_datos_exportacion(
    bd: Session,
    *,
    tipo: Literal["equipos", "componentes", "accesorios", "todos"],
    con_costo: bool,
    ubicacion_id: int | None,
    estado: str | None,
    proceso: str | None,
    estante: str | None,
    busqueda: str | None,
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    recargo_pct, _ = obtener_contexto_tasa(bd, hoy)
    factor_reg = Decimal("1") + (recargo_pct / Decimal("100"))
    q_txt = (busqueda or "").strip().lower()
    estante_norm = (estante or "").strip().upper()
    estado_norm = (estado or proceso or "").strip().upper()

    equipos_rows: list[dict[str, Any]] = []
    componentes_rows: list[dict[str, Any]] = []
    accesorios_rows: list[dict[str, Any]] = []

    # 1. Equipos serializados
    if tipo in ("equipos", "todos"):
        q_eq = bd.query(Equipo).options(joinedload(Equipo.ubicacion), joinedload(Equipo.articulo))
        if ubicacion_id is not None:
            q_eq = q_eq.filter(Equipo.ubicacion_id == ubicacion_id)
        if estado_norm:
            q_eq = q_eq.filter(func.upper(Equipo.estado) == estado_norm)
        else:
            q_eq = q_eq.filter(Equipo.estado != EstadoEquipo.VENDIDO.value)

        equipos = q_eq.order_by(Equipo.ubicacion_id.asc(), Equipo.modelo.asc(), Equipo.serial.asc()).all()
        for eq in equipos:
            est_eq = (getattr(eq, "estante_ubicacion", None) or "").strip().upper()
            if estante_norm:
                if estante_norm == "__SIN_ASIGNAR__":
                    if est_eq:
                        continue
                elif est_eq != estante_norm:
                    continue

            sku_eq = eq.articulo.sku if eq.articulo else (eq.categoria or "EQUIPO")
            modelo_specs = " · ".join(
                p for p in [eq.modelo or "", eq.configuracion or "", eq.ram_detectada or "", eq.disco_detectado or ""]
                if p.strip()
            ) or "Sin especificar"
            sede_nom = eq.ubicacion.nombre if eq.ubicacion else "Sin ubicación"

            if q_txt:
                blob = f"{sku_eq} {eq.serial} {modelo_specs} {sede_nom} {est_eq} {eq.estado}".lower()
                if q_txt not in blob:
                    continue

            promo = _q2(eq.precio_promo_usd)
            regular = _q2(promo * factor_reg)
            fila: dict[str, Any] = {
                "sku": sku_eq,
                "serial": eq.serial,
                "modelo_specs": modelo_specs,
                "ubicacion": sede_nom,
                "estante": est_eq or "Sin asignar",
                "estado": eq.estado or "",
                "precio_promo_usd": _f2(promo),
                "precio_regular_usd": _f2(regular),
            }
            if con_costo:
                primer_c = _q2(
                    eq.primer_costo_usd
                    if (eq.primer_costo_usd and Decimal(eq.primer_costo_usd) > 0)
                    else (Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0))
                )
                costo_fin = _q2(
                    eq.costo_final_usd
                    if (eq.costo_final_usd and Decimal(eq.costo_final_usd) > 0)
                    else (primer_c + Decimal(eq.costo_taller_usd or 0))
                )
                fila["primer_costo_usd"] = _f2(primer_c)
                fila["costo_final_usd"] = _f2(costo_fin)
            equipos_rows.append(fila)

    # 2. Componentes y Accesorios (agrupados por artículo y sede)
    if tipo in ("componentes", "accesorios", "todos"):
        tipos_buscar: list[str] = []
        if tipo in ("componentes", "todos"):
            tipos_buscar.append(TipoArticulo.COMPONENTE.value)
        if tipo in ("accesorios", "todos"):
            tipos_buscar.append(TipoArticulo.ACCESORIO.value)

        sucursales_map = {s.id: s.nombre for s in bd.query(Sucursal).all()}
        costos_prom = _obtener_costos_promedio_articulos(bd) if con_costo else {}

        q_mov = (
            bd.query(
                MovimientoInventario.articulo_id,
                MovimientoInventario.sucursal_id,
                func.coalesce(func.sum(MovimientoInventario.cantidad), 0).label("stock"),
            )
            .filter(
                MovimientoInventario.articulo_id.isnot(None),
                MovimientoInventario.equipo_id.is_(None),
            )
            .group_by(MovimientoInventario.articulo_id, MovimientoInventario.sucursal_id)
        )
        if ubicacion_id is not None:
            q_mov = q_mov.filter(MovimientoInventario.sucursal_id == ubicacion_id)

        saldos_raw = q_mov.all()
        art_ids = list({int(a_id) for a_id, _, st in saldos_raw if a_id is not None and int(st or 0) > 0})
        arts_map: dict[int, CatalogoArticulo] = {}
        if art_ids:
            arts = (
                bd.query(CatalogoArticulo)
                .options(joinedload(CatalogoArticulo.precios))
                .filter(CatalogoArticulo.id.in_(art_ids), CatalogoArticulo.tipo.in_(tipos_buscar))
                .all()
            )
            arts_map = {a.id: a for a in arts}

        for art_id, suc_id, stock_raw in saldos_raw:
            stock = int(stock_raw or 0)
            if stock <= 0 or art_id not in arts_map:
                continue
            art = arts_map[int(art_id)]
            sede_nom = sucursales_map.get(int(suc_id), f"Sede #{suc_id}")
            est_art = (getattr(art, "estante_ubicacion", None) or "").strip().upper()
            if estante_norm:
                if estante_norm == "__SIN_ASIGNAR__":
                    if est_art:
                        continue
                elif est_art != estante_norm:
                    continue

            if q_txt:
                blob = f"{art.sku} {art.descripcion} {art.categoria} {sede_nom} {est_art}".lower()
                if q_txt not in blob:
                    continue

            pv = obtener_precio_vigente(art, hoy)
            promo = _q2(pv.precio_promo_usd if pv else Decimal("0"))
            regular = _q2(
                pv.precio_regular_fijo_usd
                if (pv and pv.precio_regular_fijo_usd is not None)
                else promo * factor_reg
            )

            fila_art: dict[str, Any] = {
                "sku": art.sku,
                "descripcion": art.descripcion,
                "ubicacion": sede_nom,
                "estante": est_art or "Sin asignar",
                "stock": stock,
                "stock_minimo": int(art.stock_minimo or 0),
                "precio_promo_usd": _f2(promo),
                "precio_regular_usd": _f2(regular),
            }
            if con_costo:
                costo_u = _q2(
                    costos_prom.get(art.id)
                    or (pv.costo_referencia_usd if pv and pv.costo_referencia_usd else Decimal("0"))
                )
                fila_art["costo_unitario_usd"] = _f2(costo_u)
                fila_art["valor_total_costo_usd"] = _f2(costo_u * Decimal(stock))

            if art.tipo == TipoArticulo.COMPONENTE.value:
                componentes_rows.append(fila_art)
            else:
                accesorios_rows.append(fila_art)

        componentes_rows.sort(key=lambda r: (r["ubicacion"], r["sku"]))
        accesorios_rows.sort(key=lambda r: (r["ubicacion"], r["sku"]))

    return {
        "equipos": equipos_rows,
        "componentes": componentes_rows,
        "accesorios": accesorios_rows,
    }


def _generar_excel_inventario(
    datos: dict[str, Any],
    *,
    tipo: Literal["equipos", "componentes", "accesorios", "todos"],
    con_costo: bool,
    filtros_txt: str,
) -> bytes:
    wb = Workbook()
    # Limpiar hoja por defecto
    wb.remove(wb.active)

    ahora = _ahora_caracas()
    fecha_str = ahora.strftime("%d/%m/%Y %I:%M %p")
    modo_lbl = "MODO: CON COSTO" if con_costo else "MODO: SIN COSTO"

    fill_navy = PatternFill("solid", fgColor="1F3673")
    fill_sub = PatternFill("solid", fgColor="EDF3FA")
    fill_tot = PatternFill("solid", fgColor="E2E8F0")
    fill_badge = PatternFill("solid", fgColor="FEF3C7" if con_costo else "DCFCE7")
    font_title = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_bold = Font(name="Calibri", size=10, bold=True, color="0F172A")
    font_meta = Font(name="Calibri", size=9, italic=True, color="334155")
    borde_fino = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )
    fmt_usd = "$#,##0.00"
    fmt_int = "#,##0"

    def _pintar_encabezado_hoja(ws: Any, titulo: str, num_cols: int) -> int:
        last_col = get_column_letter(num_cols)
        ws.merge_cells(f"A1:{last_col}1")
        ws["A1"] = f"{MARCA_MEGALAPTOP['razon_social']} ({MARCA_MEGALAPTOP['rif']}) — {titulo}"
        ws["A1"].font = font_title
        ws["A1"].fill = fill_navy
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws.row_dimensions[1].height = 24

        ws.merge_cells(f"A2:{get_column_letter(max(1, num_cols - 1))}2")
        ws["A2"] = f"Generado: {fecha_str} (America/Caracas) · Filtros: {filtros_txt}"
        ws["A2"].font = font_meta
        ws["A2"].fill = fill_sub

        ws[f"{last_col}2"] = modo_lbl
        ws[f"{last_col}2"].font = font_bold
        ws[f"{last_col}2"].fill = fill_badge
        ws[f"{last_col}2"].alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 18
        return 4

    def _poblar_tabla(
        ws: Any,
        titulo: str,
        headers: list[str],
        rows_vals: list[list[Any]],
        usd_cols: set[int],
        int_cols: set[int],
        sum_cols: set[int],
        col_widths: list[int],
    ) -> None:
        hdr_row = _pintar_encabezado_hoja(ws, titulo, len(headers))
        for ci, h_txt in enumerate(headers, start=1):
            cell = ws.cell(row=hdr_row, column=ci, value=h_txt)
            cell.font = font_hdr
            cell.fill = fill_navy
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = borde_fino
        ws.row_dimensions[hdr_row].height = 22

        cur_row = hdr_row + 1
        for vals in rows_vals:
            for ci, v in enumerate(vals, start=1):
                cell = ws.cell(row=cur_row, column=ci, value=v)
                cell.border = borde_fino
                if ci in usd_cols:
                    cell.number_format = fmt_usd
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif ci in int_cols:
                    cell.number_format = fmt_int
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="center")
            cur_row += 1

        # Fila de totales con fórmulas SUM()
        tot_row = cur_row
        ws.cell(row=tot_row, column=1, value=f"TOTALES ({len(rows_vals)} filas)").font = font_bold
        for ci in range(1, len(headers) + 1):
            c = ws.cell(row=tot_row, column=ci)
            c.fill = fill_tot
            c.border = borde_fino
            if ci in sum_cols:
                col_let = get_column_letter(ci)
                if rows_vals:
                    c.value = f"=SUM({col_let}{hdr_row + 1}:{col_let}{tot_row - 1})"
                else:
                    c.value = 0
                c.font = font_bold
                c.number_format = fmt_usd if ci in usd_cols else fmt_int
                c.alignment = Alignment(horizontal="right", vertical="center")

        ws.freeze_panes = f"A{hdr_row + 1}"
        ws.auto_filter.ref = f"A{hdr_row}:{get_column_letter(len(headers))}{max(hdr_row, tot_row - 1)}"
        for idx, w in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = w

    # Pestaña Resumen (solo cuando tipo == "todos")
    if tipo == "todos":
        ws_res = wb.create_sheet("Resumen")
        res_headers = ["Categoría", "Registros", "Unidades"] + (["Valoración Total al Costo (USD)"] if con_costo else [])
        eq_u = len(datos["equipos"])
        comp_u = sum(r["stock"] for r in datos["componentes"])
        acc_u = sum(r["stock"] for r in datos["accesorios"])
        res_rows: list[list[Any]] = [
            ["Equipos (Serializados)", eq_u, eq_u]
            + ([round(sum(r.get("costo_final_usd", 0) for r in datos["equipos"]), 2)] if con_costo else []),
            ["Componentes (Repuestos)", len(datos["componentes"]), comp_u]
            + ([round(sum(r.get("valor_total_costo_usd", 0) for r in datos["componentes"]), 2)] if con_costo else []),
            ["Accesorios", len(datos["accesorios"]), acc_u]
            + ([round(sum(r.get("valor_total_costo_usd", 0) for r in datos["accesorios"]), 2)] if con_costo else []),
        ]
        _poblar_tabla(
            ws_res,
            "Resumen Consolidado de Inventario",
            res_headers,
            res_rows,
            usd_cols={4} if con_costo else set(),
            int_cols={2, 3},
            sum_cols={2, 3, 4} if con_costo else {2, 3},
            col_widths=[28, 14, 14, 28] if con_costo else [28, 16, 16],
        )

    if tipo in ("equipos", "todos"):
        ws_eq = wb.create_sheet("Equipos")
        h_eq = [
            "SKU",
            "Serial",
            "Modelo / Especificaciones",
            "Ubicación / Sede",
            "Estante",
            "Estado / Proceso",
            "Precio Promo (USD)",
            "Precio Regular (USD)",
        ] + (["Primer Costo (USD)", "Costo Final (USD)"] if con_costo else [])
        r_eq = [
            [
                r["sku"],
                r["serial"],
                r["modelo_specs"],
                r["ubicacion"],
                r["estante"],
                r["estado"],
                r["precio_promo_usd"],
                r["precio_regular_usd"],
            ]
            + ([r["primer_costo_usd"], r["costo_final_usd"]] if con_costo else [])
            for r in datos["equipos"]
        ]
        _poblar_tabla(
            ws_eq,
            "Inventario de Equipos Serializados",
            h_eq,
            r_eq,
            usd_cols={7, 8, 9, 10} if con_costo else {7, 8},
            int_cols=set(),
            sum_cols={7, 8, 9, 10} if con_costo else {7, 8},
            col_widths=[18, 18, 40, 22, 13, 16, 16, 16, 16, 16] if con_costo else [18, 18, 42, 22, 13, 16, 16, 16],
        )

    if tipo in ("componentes", "todos"):
        ws_c = wb.create_sheet("Componentes")
        h_c = [
            "SKU",
            "Descripción / Componente",
            "Ubicación / Sede",
            "Estante",
            "Stock Disponible",
            "Stock Mínimo",
            "Precio Promo (USD)",
            "Precio Regular (USD)",
        ] + (["Costo Unitario (USD)", "Valor Total en Costo (USD)"] if con_costo else [])
        r_c = [
            [
                r["sku"],
                r["descripcion"],
                r["ubicacion"],
                r["estante"],
                r["stock"],
                r["stock_minimo"],
                r["precio_promo_usd"],
                r["precio_regular_usd"],
            ]
            + ([r["costo_unitario_usd"], r["valor_total_costo_usd"]] if con_costo else [])
            for r in datos["componentes"]
        ]
        _poblar_tabla(
            ws_c,
            "Inventario de Componentes / Repuestos",
            h_c,
            r_c,
            usd_cols={7, 8, 9, 10} if con_costo else {7, 8},
            int_cols={5, 6},
            sum_cols={5, 10} if con_costo else {5},
            col_widths=[22, 38, 22, 13, 14, 13, 16, 16, 16, 20] if con_costo else [22, 40, 22, 13, 15, 13, 16, 16],
        )

    if tipo in ("accesorios", "todos"):
        ws_a = wb.create_sheet("Accesorios")
        h_a = [
            "SKU",
            "Descripción / Accesorio",
            "Ubicación / Sede",
            "Estante",
            "Stock Disponible",
            "Precio Promo (USD)",
            "Precio Regular (USD)",
        ] + (["Costo Unitario (USD)", "Valor Total en Costo (USD)"] if con_costo else [])
        r_a = [
            [
                r["sku"],
                r["descripcion"],
                r["ubicacion"],
                r["estante"],
                r["stock"],
                r["precio_promo_usd"],
                r["precio_regular_usd"],
            ]
            + ([r["costo_unitario_usd"], r["valor_total_costo_usd"]] if con_costo else [])
            for r in datos["accesorios"]
        ]
        _poblar_tabla(
            ws_a,
            "Inventario de Accesorios",
            h_a,
            r_a,
            usd_cols={6, 7, 8, 9} if con_costo else {6, 7},
            int_cols={5},
            sum_cols={5, 9} if con_costo else {5},
            col_widths=[22, 40, 22, 13, 15, 16, 16, 16, 20] if con_costo else [22, 42, 22, 13, 15, 16, 16],
        )

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _generar_pdf_inventario(
    datos: dict[str, Any],
    *,
    tipo: Literal["equipos", "componentes", "accesorios", "todos"],
    con_costo: bool,
    filtros_txt: str,
) -> bytes:
    buf = BytesIO()
    page_size = landscape(letter)
    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=0.45 * inch,
        rightMargin=0.45 * inch,
        topMargin=0.45 * inch,
        bottomMargin=0.45 * inch,
    )
    ancho_util = page_size[0] - 0.9 * inch  # 10.1 inches

    ahora = _ahora_caracas()
    fecha_str = ahora.strftime("%d/%m/%Y %I:%M %p")
    badge_txt = "CON COSTO" if con_costo else "SIN COSTO"
    hex_navy = colors.HexColor("#1F3673")
    hex_sub = colors.HexColor("#EDF3FA")
    hex_tot = colors.HexColor("#E2E8F0")

    estilo_sec = ParagraphStyle(
        "SecInv", fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=hex_navy, spaceBefore=8, spaceAfter=4
    )
    estilo_celda = ParagraphStyle("CelInv", fontName="Helvetica", fontSize=7.2, leading=9, textColor=colors.HexColor("#0F172A"))
    estilo_hdr = ParagraphStyle("HdrInv", fontName="Helvetica-Bold", fontSize=7.3, leading=9, textColor=colors.white)
    estilo_tot = ParagraphStyle("TotInv", fontName="Helvetica-Bold", fontSize=7.8, leading=10, textColor=colors.HexColor("#0F172A"))

    titulo_map = {
        "equipos": "REPORTE DE INVENTARIO — EQUIPOS",
        "componentes": "REPORTE DE INVENTARIO — COMPONENTES",
        "accesorios": "REPORTE DE INVENTARIO — ACCESORIOS",
        "todos": "REPORTE DE INVENTARIO CONSOLIDADO",
    }

    story: list[Any] = construir_encabezado_corporativo(
        f"{titulo_map[tipo]}  [{badge_txt}]",
        subtitulo=f"Emitido: {fecha_str} (America/Caracas) · Filtros: {filtros_txt}",
        tipo_documento="INVENTARIO",
        ancho_util=ancho_util,
    )

    def _tabla_pdf(headers: list[str], rows: list[list[str]], col_pcts: list[float], subtotal_txt: str) -> None:
        col_widths = [ancho_util * p for p in col_pcts]
        data: list[list[Any]] = [[Paragraph(h, estilo_hdr) for h in headers]]
        if not rows:
            data.append([Paragraph("Sin registros para los filtros seleccionados.", estilo_celda)] + [""] * (len(headers) - 1))
        else:
            for r in rows:
                data.append([Paragraph(str(val), estilo_celda) for val in r])
        data.append([Paragraph(subtotal_txt, estilo_tot)] + [""] * (len(headers) - 1))

        t = Table(data, colWidths=col_widths, repeatRows=1)
        last_idx = len(data) - 1
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), hex_navy),
                    ("ROWBACKGROUNDS", (0, 1), (-1, last_idx - 1), [colors.white, hex_sub]),
                    ("BACKGROUND", (0, last_idx), (-1, last_idx), hex_tot),
                    ("SPAN", (0, last_idx), (-1, last_idx)),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ("TOPPADDING", (0, 0), (-1, -1), 3),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ]
            )
        )
        story.append(t)
        story.append(Spacer(1, 8))

    gran_total_uds = 0
    gran_total_costo = Decimal("0.00")

    if tipo in ("equipos", "todos"):
        story.append(Paragraph("1. Equipos Serializados" if tipo == "todos" else "Equipos Serializados", estilo_sec))
        eqs = datos["equipos"]
        gran_total_uds += len(eqs)
        tot_c_eq = _q2(sum((Decimal(str(r.get("costo_final_usd", 0))) for r in eqs), Decimal("0")))
        gran_total_costo += tot_c_eq

        if con_costo:
            hdrs = ["SKU", "Serial", "Modelo / Specs", "Sede", "Est.", "Estado", "Promo", "Regular", "1er Costo", "Costo Final"]
            pcts = [0.09, 0.11, 0.24, 0.12, 0.06, 0.08, 0.075, 0.075, 0.075, 0.075]
            rows = [
                [
                    r["sku"], r["serial"], r["modelo_specs"][:75], r["ubicacion"], r["estante"], r["estado"],
                    f"${r['precio_promo_usd']:,.2f}", f"${r['precio_regular_usd']:,.2f}",
                    f"${r['primer_costo_usd']:,.2f}", f"${r['costo_final_usd']:,.2f}",
                ]
                for r in eqs
            ]
            sub = f"Subtotal Equipos: {len(eqs)} unidades · Valoración Costo Final: ${float(tot_c_eq):,.2f}"
        else:
            hdrs = ["SKU", "Serial", "Modelo / Specs", "Sede", "Estante", "Estado", "Promo (USD)", "Regular (USD)"]
            pcts = [0.10, 0.12, 0.28, 0.14, 0.08, 0.10, 0.09, 0.09]
            rows = [
                [
                    r["sku"], r["serial"], r["modelo_specs"][:85], r["ubicacion"], r["estante"], r["estado"],
                    f"${r['precio_promo_usd']:,.2f}", f"${r['precio_regular_usd']:,.2f}",
                ]
                for r in eqs
            ]
            sub = f"Subtotal Equipos: {len(eqs)} unidades"
        _tabla_pdf(hdrs, rows, pcts, sub)

    if tipo in ("componentes", "todos"):
        story.append(Paragraph("2. Componentes / Repuestos" if tipo == "todos" else "Componentes / Repuestos", estilo_sec))
        comps = datos["componentes"]
        uds_c = sum(r["stock"] for r in comps)
        gran_total_uds += uds_c
        tot_c_comp = _q2(sum((Decimal(str(r.get("valor_total_costo_usd", 0))) for r in comps), Decimal("0")))
        gran_total_costo += tot_c_comp

        if con_costo:
            hdrs = ["SKU", "Descripción / Componente", "Sede", "Est.", "Stock", "Mín.", "Promo", "Regular", "Costo U.", "Total Costo"]
            pcts = [0.13, 0.24, 0.13, 0.06, 0.06, 0.05, 0.08, 0.08, 0.08, 0.09]
            rows = [
                [
                    r["sku"], r["descripcion"][:70], r["ubicacion"], r["estante"], str(r["stock"]), str(r["stock_minimo"]),
                    f"${r['precio_promo_usd']:,.2f}", f"${r['precio_regular_usd']:,.2f}",
                    f"${r['costo_unitario_usd']:,.2f}", f"${r['valor_total_costo_usd']:,.2f}",
                ]
                for r in comps
            ]
            sub = f"Subtotal Componentes: {len(comps)} ítems · {uds_c} unidades · Valoración Costo: ${float(tot_c_comp):,.2f}"
        else:
            hdrs = ["SKU", "Descripción / Componente", "Sede", "Estante", "Stock", "Mín.", "Promo (USD)", "Regular (USD)"]
            pcts = [0.16, 0.28, 0.16, 0.08, 0.07, 0.07, 0.09, 0.09]
            rows = [
                [
                    r["sku"], r["descripcion"][:80], r["ubicacion"], r["estante"], str(r["stock"]), str(r["stock_minimo"]),
                    f"${r['precio_promo_usd']:,.2f}", f"${r['precio_regular_usd']:,.2f}",
                ]
                for r in comps
            ]
            sub = f"Subtotal Componentes: {len(comps)} ítems · {uds_c} unidades"
        _tabla_pdf(hdrs, rows, pcts, sub)

    if tipo in ("accesorios", "todos"):
        story.append(Paragraph("3. Accesorios" if tipo == "todos" else "Accesorios", estilo_sec))
        accs = datos["accesorios"]
        uds_a = sum(r["stock"] for r in accs)
        gran_total_uds += uds_a
        tot_c_acc = _q2(sum((Decimal(str(r.get("valor_total_costo_usd", 0))) for r in accs), Decimal("0")))
        gran_total_costo += tot_c_acc

        if con_costo:
            hdrs = ["SKU", "Descripción / Accesorio", "Sede", "Estante", "Stock", "Promo", "Regular", "Costo U.", "Total Costo"]
            pcts = [0.14, 0.26, 0.14, 0.07, 0.06, 0.08, 0.08, 0.08, 0.09]
            rows = [
                [
                    r["sku"], r["descripcion"][:75], r["ubicacion"], r["estante"], str(r["stock"]),
                    f"${r['precio_promo_usd']:,.2f}", f"${r['precio_regular_usd']:,.2f}",
                    f"${r['costo_unitario_usd']:,.2f}", f"${r['valor_total_costo_usd']:,.2f}",
                ]
                for r in accs
            ]
            sub = f"Subtotal Accesorios: {len(accs)} ítems · {uds_a} unidades · Valoración Costo: ${float(tot_c_acc):,.2f}"
        else:
            hdrs = ["SKU", "Descripción / Accesorio", "Sede", "Estante", "Stock", "Promo (USD)", "Regular (USD)"]
            pcts = [0.17, 0.31, 0.16, 0.09, 0.09, 0.09, 0.09]
            rows = [
                [
                    r["sku"], r["descripcion"][:85], r["ubicacion"], r["estante"], str(r["stock"]),
                    f"${r['precio_promo_usd']:,.2f}", f"${r['precio_regular_usd']:,.2f}",
                ]
                for r in accs
            ]
            sub = f"Subtotal Accesorios: {len(accs)} ítems · {uds_a} unidades"
        _tabla_pdf(hdrs, rows, pcts, sub)

    if tipo == "todos":
        gran_txt = (
            f"GRAN TOTAL CONSOLIDADO: {gran_total_uds} unidades · Valoración Total al Costo: ${float(gran_total_costo):,.2f}"
            if con_costo
            else f"GRAN TOTAL CONSOLIDADO: {gran_total_uds} unidades"
        )
        t_gran = Table([[Paragraph(gran_txt, estilo_tot)]], colWidths=[ancho_util])
        t_gran.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), hex_sub),
                    ("BOX", (0, 0), (-1, -1), 1.0, hex_navy),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(t_gran)

    doc.build(story, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)
    return buf.getvalue()


@enrutador.get("/exportar")
def exportar_inventario_unificado(
    formato: Literal["xlsx", "pdf"] = Query(...),
    con_costo: bool = Query(default=False),
    tipo: Literal["equipos", "componentes", "accesorios", "todos"] = Query(default="todos"),
    ubicacion_id: int | None = Query(default=None),
    estado: str | None = Query(default=None),
    proceso: str | None = Query(default=None),
    estante: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Exporta inventario de Equipos, Componentes, Accesorios o Consolidado en Excel (.xlsx) o PDF (.pdf).
    Seguridad estricta: con_costo=true solo permitido para DIRECCION y ADMINISTRACION (403 para otros roles).
    """
    if con_costo and usuario_actual.rol not in ROLES_CON_COSTO:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo Dirección y Administración pueden exportar el inventario con costos.",
        )

    datos = _consultar_datos_exportacion(
        bd,
        tipo=tipo,
        con_costo=con_costo,
        ubicacion_id=ubicacion_id,
        estado=estado,
        proceso=proceso,
        estante=estante,
        busqueda=busqueda,
    )

    filtros_partes: list[str] = []
    if ubicacion_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == ubicacion_id).first()
        filtros_partes.append(f"Sede: {suc.nombre if suc else ubicacion_id}")
    if estado or proceso:
        filtros_partes.append(f"Estado: {(estado or proceso or '').upper()}")
    if estante:
        filtros_partes.append(f"Estante: {'Sin asignar' if estante == '__SIN_ASIGNAR__' else estante.upper()}")
    if busqueda and busqueda.strip():
        filtros_partes.append(f"Búsqueda: {busqueda.strip()}")
    filtros_txt = " · ".join(filtros_partes) if filtros_partes else "Todos"

    fecha_archivo = _ahora_caracas().strftime("%Y-%m-%d")
    tipo_nombre = {
        "equipos": "Equipos",
        "componentes": "Componentes",
        "accesorios": "Accesorios",
        "todos": "Completo",
    }[tipo]
    modo_nombre = "ConCosto" if con_costo else "SinCosto"
    nombre_archivo = f"Inventario_MegaLaptop_{tipo_nombre}_{modo_nombre}_{fecha_archivo}.{formato}"

    if formato == "xlsx":
        contenido = _generar_excel_inventario(datos, tipo=tipo, con_costo=con_costo, filtros_txt=filtros_txt)
        return Response(
            content=contenido,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
        )

    contenido_pdf = _generar_pdf_inventario(datos, tipo=tipo, con_costo=con_costo, filtros_txt=filtros_txt)
    return Response(
        content=contenido_pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nombre_archivo}"'},
    )
