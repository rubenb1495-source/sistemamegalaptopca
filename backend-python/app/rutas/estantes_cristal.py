from __future__ import annotations

import io
import re
import unicodedata
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Sucursal, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo, HistorialProcesoEquipo
from app.rutas.administracion import registrar_auditoria
from app.seguridad import requerir_roles

enrutador = APIRouter(
    prefix="/api/inventario/almacen-cristal",
    tags=["Reestructuración Estantes — Almacén Cristal"],
)

ROLES_ESTANTES: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.LIDER.value,
    RolUsuario.LIDER_VENTAS.value,
    RolUsuario.ENCARGADO_TIENDA.value,
    RolUsuario.TECNICO.value,
)

ETIQUETA_ESTADO_ESTANTE: dict[str, str] = {
    EstadoEquipo.EN_TRANSITO.value: "En Tránsito",
    EstadoEquipo.PENDIENTE_REVISION.value: "Revisión",
    EstadoEquipo.POR_PREPARAR.value: "Preparación",
    EstadoEquipo.EN_PREPARACION.value: "Preparación",
    EstadoEquipo.LISTO.value: "Disponible",
    EstadoEquipo.DEFECTUOSO.value: "Hospital",
    EstadoEquipo.POR_INCIDENCIA.value: "Por Incidencia",
    EstadoEquipo.HOSPITAL.value: "Hospital",
    EstadoEquipo.CEMENTERIO.value: "Cementerio",
    EstadoEquipo.RESERVADO.value: "Reservado",
    EstadoEquipo.EN_GARANTIA.value: "En Garantía",
    EstadoEquipo.VENDIDO.value: "Vendido",
}

REGEX_ESTANTE_VALIDO = re.compile(r"^[A-Z0-9][A-Z0-9\-_/.]{0,39}$")


def _norm_header(texto: Any) -> str:
    s = str(texto or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _normalizar_serial(raw: Any) -> str:
    return re.sub(r"\s+", "", str(raw or "").strip()).upper()


def _normalizar_estante(raw: Any) -> str:
    return re.sub(r"\s+", "", str(raw or "").strip()).upper()


def _obtener_almacen_cristal(bd: Session, sucursal_id: int | None = None) -> Sucursal:
    if sucursal_id is not None:
        suc = bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
        if suc is None:
            raise HTTPException(status_code=404, detail="Sucursal/Almacén no encontrado.")
        return suc
    suc = (
        bd.query(Sucursal)
        .filter(func.lower(Sucursal.nombre).like("%cristal%"))
        .order_by(Sucursal.id.asc())
        .first()
    )
    if suc is None:
        raise HTTPException(
            status_code=404,
            detail="No se encontró la sede 'Almacén Cristal' en el sistema.",
        )
    return suc


@enrutador.get("/plantilla-estantes")
def descargar_plantilla_estantes_cristal(
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ESTANTES)),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    """Genera planilla Excel (.xlsx) prellenada con el stock actual de Almacén Cristal (2 hojas)."""
    almacen = _obtener_almacen_cristal(bd, sucursal_id=sucursal_id)
    equipos = (
        bd.query(Equipo)
        .options(joinedload(Equipo.articulo))
        .filter(
            Equipo.ubicacion_id == almacen.id,
            Equipo.estado != EstadoEquipo.VENDIDO.value,
        )
        .order_by(
            Equipo.estante_ubicacion.asc().nulls_last(),
            Equipo.modelo.asc(),
            Equipo.serial.asc(),
        )
        .all()
    )

    wb = Workbook()

    # ---------- Hoja 1: Inventario_Cristal ----------
    ws = wb.active
    ws.title = "Inventario_Cristal"

    fill_banner = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    fill_hdr_ref = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    fill_hdr_key = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    fill_hdr_edit = PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid")
    fill_cell_key = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    fill_cell_edit = PatternFill(start_color="ECFDF5", end_color="ECFDF5", fill_type="solid")

    font_banner = Font(bold=True, color="FFFFFF", size=11)
    font_hdr_ref = Font(bold=True, color="1E293B", size=10)
    font_hdr_key = Font(bold=True, color="1F3673", size=10)
    font_hdr_edit = Font(bold=True, color="065F46", size=10)
    font_serial = Font(bold=True, color="0F172A", size=10)
    borde_fino = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1"),
    )

    ws.merge_cells("A1:G1")
    ws["A1"] = f"MEGALAPTOP C.A. — Planilla de Reubicación por Estantes ({almacen.nombre}) · {len(equipos)} equipos"
    ws["A1"].fill = fill_banner
    ws["A1"].font = font_banner
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    headers = [
        "SERIAL",
        "SKU",
        "MODELO_DESCRIPCION",
        "ESTADO_PROCESO",
        "ESTANTE_ACTUAL",
        "NUEVO_ESTANTE",
        "OBSERVACION",
    ]
    ws.append(headers)
    for idx_col in range(1, len(headers) + 1):
        c = ws.cell(row=2, column=idx_col)
        if idx_col == 1:
            c.fill = fill_hdr_key
            c.font = font_hdr_key
        elif idx_col in (6, 7):
            c.fill = fill_hdr_edit
            c.font = font_hdr_edit
        else:
            c.fill = fill_hdr_ref
            c.font = font_hdr_ref
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = borde_fino
    ws.row_dimensions[2].height = 22

    for eq in equipos:
        modelo_desc = " · ".join([p for p in [(eq.modelo or "").strip(), (eq.configuracion or "").strip()] if p])
        sku_txt = eq.articulo.sku if eq.articulo else ""
        est_proc = ETIQUETA_ESTADO_ESTANTE.get(eq.estado, eq.estado)
        est_actual = (getattr(eq, "estante_ubicacion", None) or "").strip()
        ws.append([eq.serial, sku_txt, modelo_desc, est_proc, est_actual, "", ""])
        fila_idx = ws.max_row
        c_sn = ws.cell(row=fila_idx, column=1)
        c_sn.fill = fill_cell_key
        c_sn.font = font_serial
        c_new = ws.cell(row=fila_idx, column=6)
        c_new.fill = fill_cell_edit
        for ci in range(1, 8):
            ws.cell(row=fila_idx, column=ci).border = borde_fino

    anchos = [20, 22, 44, 18, 18, 20, 32]
    for i, ancho in enumerate(anchos, start=1):
        ws.column_dimensions[get_column_letter(i)].width = ancho
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:G{max(ws.max_row, 2)}"

    # ---------- Hoja 2: Instrucciones ----------
    ws_inst = wb.create_sheet(title="Instrucciones")
    ws_inst.merge_cells("A1:B1")
    ws_inst["A1"] = f"INSTRUCCIONES — REESTRUCTURACIÓN DE ESTANTES ({almacen.nombre.upper()})"
    ws_inst["A1"].fill = fill_banner
    ws_inst["A1"].font = font_banner
    ws_inst["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws_inst.row_dimensions[1].height = 24

    reglas = [
        ("1. NO modificar SERIAL", "La columna SERIAL (A) es la clave única del equipo. Si se altera, la fila será rechazada en la validación."),
        ("2. Columna editable", "Escribe la nueva ubicación física únicamente en la columna verde NUEVO_ESTANTE (F). Si dejas una fila vacía o igual al estante actual, se omitirá sin cambios."),
        ("3. Nomenclatura sugerida", "Usa códigos cortos en mayúsculas, ej.: A-01 (Estante A, Nivel 1), B-03, E1-N2, RACK-A2. El sistema normaliza espacios y mayúsculas automáticamente."),
        ("4. Seguridad de datos", "La carga masiva SOLO actualiza la ubicación física del estante y registra el movimiento en Trazabilidad por Serial. Nunca modifica costos, precios, SKU ni estados."),
        ("5. Validación previa (2 pasos)", "Primero se ejecuta una simulación (sin modificar la BD) que reporta filas listas, sin cambios y cualquier error con su número de fila exacto antes de confirmar."),
    ]
    for titulo, desc in reglas:
        ws_inst.append([titulo, desc])
        r = ws_inst.max_row
        ws_inst.cell(row=r, column=1).font = Font(bold=True, color="1F3673", size=10)
        ws_inst.cell(row=r, column=2).alignment = Alignment(wrap_text=True)
        ws_inst.row_dimensions[r].height = 28
    ws_inst.column_dimensions["A"].width = 30
    ws_inst.column_dimensions["B"].width = 92

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="MegaLaptop_Plantilla_Estantes_Almacen_Cristal.xlsx"',
            "X-Equipos-Total": str(len(equipos)),
        },
    )


def _analizar_planilla_estantes(
    contenido: bytes,
    almacen: Sucursal,
    bd: Session,
) -> dict[str, Any]:
    """Analiza el .xlsx en modo solo lectura (dry-run) sin modificar la base de datos."""
    try:
        wb = load_workbook(io.BytesIO(contenido), data_only=True)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"No se pudo leer el archivo Excel (.xlsx): {exc}",
        )

    ws = wb["Inventario_Cristal"] if "Inventario_Cristal" in wb.sheetnames else wb.active
    todas = list(ws.iter_rows(values_only=True))
    if not todas:
        raise HTTPException(status_code=400, detail="El archivo Excel está vacío.")

    idx_header = None
    for i, row in enumerate(todas[:10]):
        norm_row = [_norm_header(c) for c in row]
        if "serial" in norm_row and "nuevo_estante" in norm_row:
            idx_header = i
            break
    if idx_header is None:
        raise HTTPException(
            status_code=400,
            detail="Formato inválido: no se encontraron las columnas obligatorias 'SERIAL' y 'NUEVO_ESTANTE'.",
        )

    headers = [_norm_header(h) for h in todas[idx_header]]
    idx_serial = headers.index("serial")
    idx_nuevo = headers.index("nuevo_estante")
    idx_obs = headers.index("observacion") if "observacion" in headers else None

    todos_equipos = bd.query(Equipo).all()
    mapa_por_serial: dict[str, Equipo] = {
        _normalizar_serial(e.serial): e for e in todos_equipos
    }

    listos: list[dict[str, Any]] = []
    sin_cambios: list[dict[str, Any]] = []
    errores: list[dict[str, Any]] = []
    seriales_vistos: dict[str, int] = {}

    for offset, row in enumerate(todas[idx_header + 1 :], start=idx_header + 2):
        if not any(c is not None and str(c).strip() for c in row):
            continue

        raw_sn = row[idx_serial] if idx_serial < len(row) else ""
        raw_nuevo = row[idx_nuevo] if idx_nuevo < len(row) else ""
        raw_obs = row[idx_obs] if (idx_obs is not None and idx_obs < len(row)) else ""

        sn = _normalizar_serial(raw_sn)
        nuevo_est = _normalizar_estante(raw_nuevo)
        obs = str(raw_obs or "").strip()[:300]

        if not sn:
            errores.append(
                {
                    "fila": offset,
                    "serial": "",
                    "detalle": "La columna SERIAL está vacía.",
                }
            )
            continue

        if sn in seriales_vistos:
            errores.append(
                {
                    "fila": offset,
                    "serial": sn,
                    "detalle": f"Serial duplicado en el archivo (ya apareció en la fila {seriales_vistos[sn]}).",
                }
            )
            continue
        seriales_vistos[sn] = offset

        eq = mapa_por_serial.get(sn)
        if eq is None:
            errores.append(
                {
                    "fila": offset,
                    "serial": sn,
                    "detalle": f"El serial '{sn}' no existe en el inventario.",
                }
            )
            continue

        if eq.ubicacion_id != almacen.id:
            errores.append(
                {
                    "fila": offset,
                    "serial": sn,
                    "detalle": f"El serial '{sn}' no pertenece a {almacen.nombre} (ubicacion_id={eq.ubicacion_id}).",
                }
            )
            continue

        if eq.estado == EstadoEquipo.VENDIDO.value:
            errores.append(
                {
                    "fila": offset,
                    "serial": sn,
                    "detalle": f"El serial '{sn}' ya figura como VENDIDO y no puede reubicarse.",
                }
            )
            continue

        estante_actual = _normalizar_estante(getattr(eq, "estante_ubicacion", None) or "")

        if not nuevo_est:
            sin_cambios.append(
                {
                    "fila": offset,
                    "serial": eq.serial,
                    "estante_actual": estante_actual or "Sin asignar",
                    "motivo": "NUEVO_ESTANTE vacío (omitido)",
                }
            )
            continue

        if not REGEX_ESTANTE_VALIDO.match(nuevo_est):
            errores.append(
                {
                    "fila": offset,
                    "serial": sn,
                    "detalle": f"Formato de estante inválido '{nuevo_est}'. Usa letras, números y guiones (ej. A-01, B-3, E1-N2).",
                }
            )
            continue

        if nuevo_est == estante_actual:
            sin_cambios.append(
                {
                    "fila": offset,
                    "serial": eq.serial,
                    "estante_actual": estante_actual or "Sin asignar",
                    "motivo": "Igual al estante actual (omitido)",
                }
            )
            continue

        listos.append(
            {
                "fila": offset,
                "equipo_id": eq.id,
                "serial": eq.serial,
                "modelo": eq.modelo or "",
                "estante_actual": estante_actual or "Sin asignar",
                "estante_actual_raw": estante_actual or None,
                "nuevo_estante": nuevo_est,
                "observacion": obs,
            }
        )

    return {
        "almacen_id": almacen.id,
        "almacen_nombre": almacen.nombre,
        "total_filas": len(listos) + len(sin_cambios) + len(errores),
        "listos_count": len(listos),
        "sin_cambios_count": len(sin_cambios),
        "errores_count": len(errores),
        "puede_aplicar": len(errores) == 0 and len(listos) > 0,
        "listos_para_actualizar": listos,
        "sin_cambios": sin_cambios,
        "errores": errores,
    }


@enrutador.post("/estantes/validar")
async def validar_planilla_estantes_cristal(
    archivo: UploadFile = File(...),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ESTANTES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Paso A (Dry-Run): valida la planilla .xlsx sin modificar la base de datos."""
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    almacen = _obtener_almacen_cristal(bd, sucursal_id=sucursal_id)
    return _analizar_planilla_estantes(contenido, almacen, bd)


@enrutador.post("/estantes/aplicar")
async def aplicar_planilla_estantes_cristal(
    archivo: UploadFile = File(...),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_ESTANTES)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Paso B (Aplicación Atómica): actualiza ÚNICAMENTE estante_ubicacion + trazabilidad + respaldo JSON."""
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    almacen = _obtener_almacen_cristal(bd, sucursal_id=sucursal_id)
    analisis = _analizar_planilla_estantes(contenido, almacen, bd)

    if analisis["errores_count"] > 0:
        raise HTTPException(
            status_code=400,
            detail=f"No se puede aplicar: hay {analisis['errores_count']} error(es) bloqueante(s) en la planilla.",
        )
    if analisis["listos_count"] == 0:
        raise HTTPException(
            status_code=400,
            detail="No hay cambios de estante pendientes por aplicar en la planilla.",
        )

    respaldo_anterior: dict[str, str | None] = {}
    mapa_nuevo: dict[str, str] = {}
    actualizados: list[dict[str, Any]] = []

    try:
        ids_actualizar = [item["equipo_id"] for item in analisis["listos_para_actualizar"]]
        equipos_map = {
            e.id: e
            for e in bd.query(Equipo).filter(Equipo.id.in_(ids_actualizar)).all()
        }

        for item in analisis["listos_para_actualizar"]:
            eq = equipos_map.get(item["equipo_id"])
            if eq is None:
                raise ValueError(f"Equipo id={item['equipo_id']} no encontrado durante transacción.")

            estante_ant = eq.estante_ubicacion
            nuevo_est = item["nuevo_estante"]
            respaldo_anterior[eq.serial] = estante_ant
            mapa_nuevo[eq.serial] = nuevo_est

            # REGLA ESTRICTA: solo se toca estante_ubicacion (nunca costos, estado, SKU ni ubicacion_id)
            eq.estante_ubicacion = nuevo_est

            nota_traz = (
                f"Reestructuración Almacén Cristal · Estante: "
                f"{estante_ant or 'Sin asignar'} → {nuevo_est}"
                + (f" · {item['observacion']}" if item["observacion"] else "")
            )
            bd.add(
                HistorialProcesoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=eq.estado,
                    estado_nuevo=eq.estado,
                    usuario_id=usuario_actual.id,
                    nota=nota_traz,
                )
            )
            actualizados.append(
                {
                    "serial": eq.serial,
                    "estante_anterior": estante_ant or "Sin asignar",
                    "estante_nuevo": nuevo_est,
                }
            )

        registrar_auditoria(
            bd,
            usuario_actual,
            "INVENTARIO_ESTANTES",
            "REESTRUCTURACION_ESTANTES_CRISTAL",
            almacen.id,
            datos_anteriores={
                "almacen": almacen.nombre,
                "mapeo_anterior": respaldo_anterior,
            },
            datos_nuevos={
                "almacen": almacen.nombre,
                "total_actualizados": len(actualizados),
                "mapeo_nuevo": mapa_nuevo,
            },
        )
        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(
            status_code=500,
            detail=f"Error en transacción atómica (cambios revertidos): {exc}",
        )

    return {
        "ok": True,
        "almacen_id": almacen.id,
        "almacen_nombre": almacen.nombre,
        "actualizados_count": len(actualizados),
        "sin_cambios_count": analisis["sin_cambios_count"],
        "actualizados": actualizados,
        "respaldo_anterior": respaldo_anterior,
    }
