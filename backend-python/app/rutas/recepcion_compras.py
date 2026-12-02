from __future__ import annotations

import csv
import io
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas import normalizar_sku
from app.esquemas_logistica import normalizar_serial
from app.modelos import CatalogoArticulo, CatalogoPrecio, Sucursal, TipoArticulo, Usuario
from app.modelos_logistica import (
    Compra,
    CompraComponente,
    Equipo,
    EstadoCompra,
    EstadoEquipo,
    MovimientoInventario,
    TipoMovimientoInventario,
)
from app.rutas.logistica import ROLES_LOGISTICA
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import puede_ver_costos, requerir_roles
from app.rutas.administracion import registrar_auditoria
from app.servicios.contabilidad import crear_asiento_contable
from app.utils.sku import generar_sku_desde_descripcion


enrutador = APIRouter(prefix="/api/logistica", tags=["Recepción Masiva de Compras"])

CONDICIONES_VALIDAS = frozenset({"EXCELENTE", "BUENO", "CON_DETALLES", "CON_FALLA"})
ESTADOS_INICIALES_VALIDOS = frozenset(
    {
        EstadoEquipo.POR_PREPARAR.value,
        EstadoEquipo.EN_PREPARACION.value,
        EstadoEquipo.HOSPITAL.value,
        EstadoEquipo.CEMENTERIO.value,
        EstadoEquipo.LISTO.value,
    }
)


def _d2(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(val: Decimal | float | int) -> float:
    return float(_d2(val))


def _norm_header(texto: Any) -> str:
    s = str(texto or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


def _parse_bool(valor: Any, default: bool = True) -> bool:
    if isinstance(valor, bool):
        return valor
    s = str(valor or "").strip().lower()
    if not s:
        return default
    return s not in ("no", "n", "false", "0", "falso")


class EquipoRecepcionEntrada(BaseModel):
    serial: str = Field(min_length=2, max_length=100)
    modelo: str = Field(default="", max_length=160)
    articulo_id: int | None = None
    ram: str = Field(default="", max_length=60)
    almacenamiento: str = Field(default="", max_length=60)
    categoria: str = Field(default="Laptop", max_length=100)
    condicion_llegada: str = Field(default="BUENO", max_length=40)
    incluye_cargador: bool = True
    observaciones_llegada: str = Field(default="", max_length=500)
    estado_inicial: str = Field(default="POR_PREPARAR", max_length=40)
    costo_compra_usd: Decimal | None = Field(default=None, ge=0)
    precio_promo_usd: Decimal | None = Field(default=None, ge=0)


class ComponenteRecepcionEntrada(BaseModel):
    articulo_id: int | None = None
    sku: str | None = Field(default=None, max_length=80)
    descripcion: str | None = Field(default=None, max_length=255)
    categoria: str = Field(default="REPUESTO", max_length=100)
    tipo: Literal["COMPONENTE", "ACCESORIO"] = "COMPONENTE"
    cantidad: int = Field(gt=0)
    costo_unitario_usd: Decimal = Field(default=Decimal("0"), ge=0)
    precio_promo_usd: Decimal | None = Field(default=None, ge=0)


class RecepcionCompraEntrada(BaseModel):
    sucursal_destino_id: int
    cerrar_compra: bool = False
    equipos: list[EquipoRecepcionEntrada] = Field(default_factory=list)
    componentes: list[ComponenteRecepcionEntrada] = Field(default_factory=list)


@enrutador.get("/compras/pendientes-recepcion")
def listar_compras_pendientes_recepcion(
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    estados_abiertos = [
        EstadoCompra.PENDIENTE.value,
        "PENDIENTE_RECEPCION",
        "EN_TRANSITO",
        EstadoCompra.RECIBIDA_PARCIAL.value,
    ]
    compras = (
        bd.query(Compra)
        .options(joinedload(Compra.proveedor), joinedload(Compra.equipos))
        .filter(Compra.estado.in_(estados_abiertos))
        .order_by(Compra.id.desc())
        .all()
    )
    ver_costos = puede_ver_costos(usuario_actual.rol)
    salida: list[dict[str, Any]] = []
    for c in compras:
        fila: dict[str, Any] = {
            "id": c.id,
            "numero_compra": c.numero_compra,
            "origen": c.origen,
            "proveedor": c.proveedor.nombre if c.proveedor else "Sin proveedor",
            "fecha": c.fecha.isoformat(),
            "factura_orden": c.factura_orden,
            "estado": c.estado,
            "equipos_recibidos": len(c.equipos or []),
            "nota": c.nota or "",
        }
        if ver_costos:
            fila["monto_mercancia_usd"] = _r2(c.monto_mercancia_usd or 0)
            fila["envio_usd"] = _r2(c.envio_usd or 0)
            fila["otros_gastos_usd"] = _r2(c.otros_gastos_usd or 0)
        salida.append(fila)
    return salida


@enrutador.get("/compras/plantilla-recepcion.xlsx")
def descargar_plantilla_recepcion_xlsx(
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
) -> StreamingResponse:
    wb = Workbook()
    ws = wb.active
    ws.title = "Recepción Compras"

    fill_banner = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    fill_hdr = PatternFill(start_color="EDF3FA", end_color="EDF3FA", fill_type="solid")
    font_banner = Font(bold=True, color="FFFFFF", size=11)
    font_hdr = Font(bold=True, color="152652", size=10)

    ws.merge_cells("A1:K1")
    ws["A1"] = "MEGALAPTOP C.A. — Plantilla Oficial de Recepción Masiva de Compras"
    ws["A1"].fill = fill_banner
    ws["A1"].font = font_banner
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    headers = [
        "serial",
        "sku",
        "sku_o_modelo",
        "categoria",
        "ram",
        "almacenamiento",
        "condicion_llegada",
        "incluye_cargador",
        "observaciones_llegada",
        "estado_inicial",
        "cantidad",
    ]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=2, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    ws.append(["SN-ML-001", "", "Lenovo ThinkPad T14", "Laptop", "16GB", "512GB SSD", "EXCELENTE", "SI", "Sin detalles", "POR_PREPARAR", 1])
    ws.append(["SN-ML-002", "", "Dell Latitude 5420", "Laptop", "8GB", "256GB SSD", "BUENO", "SI", "Llegó ok", "POR_PREPARAR", 1])
    ws.append(["", "", "Memoria RAM DDR4 8GB", "RAM", "", "", "EXCELENTE", "NO", "Componente con SKU automático", "LISTO", 5])

    for idx_col, col in enumerate(ws.iter_cols(min_row=2, max_row=5, min_col=1, max_col=len(headers)), start=1):
        max_len = max((len(str(cell.value or "")) for cell in col), default=12)
        ws.column_dimensions[get_column_letter(idx_col)].width = min(max(max_len + 3, 16), 38)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="megalaptop_plantilla_recepcion_compras.xlsx"'},
    )


def _leer_archivo_recepcion(contenido: bytes, nombre: str) -> list[dict[str, Any]]:
    ext = (nombre or "").lower()
    if ext.endswith(".csv"):
        texto = contenido.decode("utf-8-sig", errors="replace")
        delim = ";" if texto[:2048].count(";") > texto[:2048].count(",") else ","
        filas_raw = list(csv.reader(io.StringIO(texto), delimiter=delim))
        if not filas_raw:
            return []
        headers = [_norm_header(h) for h in filas_raw[0]]
        return [
            {headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))}
            for row in filas_raw[1:]
            if any(str(c or "").strip() for c in row)
        ]

    wb = load_workbook(io.BytesIO(contenido), data_only=True)
    ws = wb.active
    todas = list(ws.iter_rows(values_only=True))
    if not todas:
        return []
    idx_h = 0
    for i, row in enumerate(todas[:8]):
        norm_row = [_norm_header(c) for c in row]
        if "serial" in norm_row or "sku_o_modelo" in norm_row or "modelo" in norm_row:
            idx_h = i
            break
    headers = [_norm_header(h) for h in todas[idx_h]]
    salida: list[dict[str, Any]] = []
    for row in todas[idx_h + 1 :]:
        if not any(c is not None and str(c).strip() for c in row):
            continue
        salida.append({headers[i]: (row[i] if i < len(row) else None) for i in range(len(headers))})
    return salida


@enrutador.post("/compras/{compra_id}/recibir/preview")
async def preview_recepcion_masiva_compra(
    compra_id: int,
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    compra = bd.query(Compra).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(status_code=404, detail="Compra no encontrada.")
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    filas_raw = _leer_archivo_recepcion(contenido, archivo.filename or "recepcion.xlsx")
    if not filas_raw:
        raise HTTPException(status_code=400, detail="El archivo no contiene filas de datos.")

    articulos = bd.query(CatalogoArticulo).all()
    mapa_sku = {a.sku.strip().upper(): a for a in articulos}
    seriales_bd = {r[0].upper() for r in bd.query(Equipo.serial).all()}
    seriales_archivo: set[str] = set()
    skus_reservados: set[str] = set()

    filas_out: list[dict[str, Any]] = []
    validas = 0
    con_errores = 0

    for idx, row in enumerate(filas_raw, start=1):
        errores: list[str] = []
        serial_crudo = str(row.get("serial") or "").strip()
        sku_col = str(row.get("sku") or row.get("codigo") or "").strip()
        desc_col = str(row.get("descripcion") or row.get("nombre") or "").strip()
        sku_o_modelo = str(row.get("sku_o_modelo") or row.get("modelo") or desc_col or sku_col or "").strip()
        cat_col = str(row.get("categoria") or "").strip()
        ram = str(row.get("ram") or "").strip()
        alm = str(row.get("almacenamiento") or row.get("ssd") or "").strip()
        cond = str(row.get("condicion_llegada") or "BUENO").strip().upper() or "BUENO"
        incluye_cargador = _parse_bool(row.get("incluye_cargador"), True)
        obs = str(row.get("observaciones_llegada") or row.get("observaciones") or "").strip()
        est_ini = str(row.get("estado_inicial") or "POR_PREPARAR").strip().upper() or "POR_PREPARAR"
        if est_ini == "DISPONIBLE":
            est_ini = EstadoEquipo.LISTO.value
        try:
            cantidad = int(float(row.get("cantidad") or 1))
        except (TypeError, ValueError):
            cantidad = 1

        if cond not in CONDICIONES_VALIDAS:
            cond = "BUENO"
        if est_ini not in ESTADOS_INICIALES_VALIDOS:
            errores.append(f"Estado inicial inválido '{est_ini}'.")
            est_ini = EstadoEquipo.POR_PREPARAR.value

        clave_lookup = (sku_col or sku_o_modelo).upper()
        art_match = mapa_sku.get(clave_lookup) if clave_lookup else None
        sku_sugerido = art_match.sku if art_match else ""
        sku_auto = False

        if serial_crudo:
            sn = normalizar_serial(serial_crudo)
            if sn in seriales_bd:
                errores.append(f"Serial '{sn}' ya existe en inventario.")
            if sn in seriales_archivo:
                errores.append(f"Serial '{sn}' repetido en el archivo.")
            seriales_archivo.add(sn)
            if not sku_o_modelo:
                errores.append("Falta sku_o_modelo.")
            tipo_fila = "EQUIPO"
        else:
            sn = ""
            tipo_fila = "COMPONENTE"
            if art_match is None:
                desc_ef = desc_col or sku_o_modelo
                if sku_col:
                    sku_sugerido = normalizar_sku(sku_col)
                elif desc_ef:
                    sku_sugerido = generar_sku_desde_descripcion(
                        bd, desc_ef, categoria=cat_col or "REPUESTO", skus_reservados=skus_reservados
                    )
                    sku_auto = True
                    skus_reservados.add(sku_sugerido.upper())
                else:
                    errores.append("Falta SKU o descripción.")
            if cantidad <= 0:
                errores.append("Cantidad debe ser mayor a 0.")

        es_valida = len(errores) == 0
        validas += 1 if es_valida else 0
        con_errores += 0 if es_valida else 1
        filas_out.append(
            {
                "fila": idx,
                "tipo": tipo_fila,
                "valida": es_valida,
                "errores": errores,
                "serial": sn,
                "sku": sku_sugerido,
                "sku_generado_auto": sku_auto,
                "sku_o_modelo": sku_o_modelo,
                "descripcion": desc_col or sku_o_modelo,
                "categoria": cat_col or ("Laptop" if tipo_fila == "EQUIPO" else "REPUESTO"),
                "articulo_id": art_match.id if art_match else None,
                "ram": ram,
                "almacenamiento": alm,
                "condicion_llegada": cond,
                "incluye_cargador": incluye_cargador,
                "observaciones_llegada": obs,
                "estado_inicial": est_ini,
                "cantidad": cantidad,
            }
        )

    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "total_filas": len(filas_out),
        "validas": validas,
        "con_errores": con_errores,
        "filas": filas_out,
    }


@enrutador.post("/compras/{compra_id}/recibir/confirmar", status_code=status.HTTP_201_CREATED)
def confirmar_recepcion_masiva_compra(
    compra_id: int,
    datos: RecepcionCompraEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_LOGISTICA)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    if not datos.equipos and not datos.componentes:
        raise HTTPException(status_code=400, detail="Debes incluir al menos un equipo o componente.")
    compra = bd.query(Compra).options(joinedload(Compra.equipos)).filter(Compra.id == compra_id).first()
    if compra is None:
        raise HTTPException(status_code=404, detail="Compra no encontrada.")
    sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_destino_id).first()
    if sucursal is None:
        raise HTTPException(status_code=404, detail="Sucursal destino no encontrada.")

    hoy = obtener_fecha_hoy()
    seriales_norm: list[str] = []
    vistos: set[str] = set()
    for eq_in in datos.equipos:
        sn = normalizar_serial(eq_in.serial)
        if sn in vistos:
            raise HTTPException(status_code=409, detail=f"Serial duplicado en lote: '{sn}'.")
        vistos.add(sn)
        seriales_norm.append(sn)
    if seriales_norm:
        ex = bd.query(Equipo.serial).filter(func.upper(Equipo.serial).in_(seriales_norm)).all()
        if ex:
            raise HTTPException(status_code=409, detail=f"Seriales ya existentes: {', '.join(r[0] for r in ex[:5])}.")

    gastos_log = _d2(Decimal(compra.envio_usd or 0) + Decimal(compra.otros_gastos_usd or 0))
    total_unidades = max(len(compra.equipos or []) + len(datos.equipos), 1)
    flete_u = _d2(gastos_log / Decimal(total_unidades)) if gastos_log > 0 else Decimal("0.00")
    costo_base_u = _d2(Decimal(compra.monto_mercancia_usd or 0) / Decimal(total_unidades))

    equipos_creados: list[Equipo] = []
    valor_eq = Decimal("0.00")
    valor_comp = Decimal("0.00")

    for eq_in, sn in zip(datos.equipos, seriales_norm):
        costo_c = _d2(eq_in.costo_compra_usd) if eq_in.costo_compra_usd is not None else costo_base_u
        specs = " / ".join([p for p in [eq_in.ram.strip(), eq_in.almacenamiento.strip()] if p])
        est = eq_in.estado_inicial.strip().upper()
        if est not in ESTADOS_INICIALES_VALIDOS:
            est = EstadoEquipo.POR_PREPARAR.value
        nuevo_eq = Equipo(
            serial=sn,
            articulo_id=eq_in.articulo_id,
            compra_id=compra.id,
            modelo=eq_in.modelo.strip() or sn,
            configuracion=specs,
            categoria=eq_in.categoria.strip() or "Laptop",
            ubicacion_id=sucursal.id,
            estado=est,
            costo_compra_usd=costo_c,
            costo_flete_usd=flete_u,
            costo_taller_usd=Decimal("0.00"),
            precio_promo_usd=_d2(eq_in.precio_promo_usd or 0),
            nota=eq_in.observaciones_llegada.strip(),
        )
        bd.add(nuevo_eq)
        bd.flush()
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                equipo_id=nuevo_eq.id,
                articulo_id=nuevo_eq.articulo_id,
                cantidad=1,
                costo_unitario_usd=_d2(costo_c + flete_u),
                sucursal_id=sucursal.id,
                documento_ref=compra.numero_compra,
                usuario_id=usuario_actual.id,
                motivo=f"Recepción masiva Excel compra {compra.numero_compra}",
            )
        )
        equipos_creados.append(nuevo_eq)
        valor_eq += _d2(costo_c + flete_u)

    comp_recibidos = 0
    for c_in in datos.componentes:
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == c_in.articulo_id).first() if c_in.articulo_id else None
        if art is None:
            desc_c = (c_in.descripcion or c_in.sku or "Componente").strip()
            sku_c = normalizar_sku(c_in.sku) if c_in.sku else generar_sku_desde_descripcion(bd, desc_c, categoria=c_in.categoria)
            art = bd.query(CatalogoArticulo).filter(func.upper(CatalogoArticulo.sku) == sku_c.upper()).first()
            if art is None:
                art = CatalogoArticulo(
                    sku=sku_c,
                    descripcion=desc_c,
                    tipo=TipoArticulo.ACCESORIO.value if c_in.tipo == "ACCESORIO" else TipoArticulo.COMPONENTE.value,
                    categoria=c_in.categoria.strip() or "REPUESTO",
                    activo=True,
                )
                bd.add(art)
                bd.flush()
                bd.add(
                    CatalogoPrecio(
                        articulo_id=art.id,
                        fecha_vigencia=hoy,
                        costo_referencia_usd=_d2(c_in.costo_unitario_usd),
                        precio_promo_usd=_d2(c_in.precio_promo_usd or c_in.costo_unitario_usd),
                        creado_por_id=usuario_actual.id,
                    )
                )
        bd.add(
            CompraComponente(
                compra_id=compra.id,
                articulo_id=art.id,
                cantidad=c_in.cantidad,
                cantidad_recibida=c_in.cantidad,
                costo_unitario_usd=_d2(c_in.costo_unitario_usd),
                costo_flete_unitario_usd=Decimal("0.00"),
            )
        )
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.COMPRA.value,
                equipo_id=None,
                articulo_id=art.id,
                cantidad=c_in.cantidad,
                costo_unitario_usd=_d2(c_in.costo_unitario_usd),
                sucursal_id=sucursal.id,
                documento_ref=compra.numero_compra,
                usuario_id=usuario_actual.id,
                motivo=f"Recepción masiva componente compra {compra.numero_compra}",
            )
        )
        comp_recibidos += c_in.cantidad
        valor_comp += _d2(c_in.costo_unitario_usd) * Decimal(c_in.cantidad)

    compra.estado = EstadoCompra.RECIBIDA.value if datos.cerrar_compra else EstadoCompra.RECIBIDA_PARCIAL.value

    total_asiento = _d2(valor_eq + valor_comp)
    if total_asiento > Decimal("0.00"):
        lineas: list[dict[str, Any]] = []
        if valor_eq > Decimal("0.00"):
            lineas.append({"cuenta_codigo": "1.1.04", "debe_usd": valor_eq, "haber_usd": Decimal("0"), "nota": f"Ingreso equipos {compra.numero_compra}"})
        if valor_comp > Decimal("0.00"):
            lineas.append({"cuenta_codigo": "1.1.05", "debe_usd": valor_comp, "haber_usd": Decimal("0"), "nota": f"Ingreso componentes {compra.numero_compra}"})
        lineas.append({"cuenta_codigo": "1.1.04", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": f"Reclasificación recepción {compra.numero_compra}"})
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Recepción masiva compra {compra.numero_compra}",
            origen_tipo="RECEPCION_COMPRA",
            origen_id=compra.id,
            lineas=lineas,
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "LOGISTICA",
        "RECEPCION_MASIVA_COMPRA",
        compra.numero_compra,
        datos_nuevos={"equipos": len(equipos_creados), "componentes": comp_recibidos, "estado": compra.estado},
    )
    bd.commit()
    return {
        "compra_id": compra.id,
        "numero_compra": compra.numero_compra,
        "estado_compra": compra.estado,
        "equipos_recibidos": len(equipos_creados),
        "componentes_recibidos": comp_recibidos,
        "seriales": [e.serial for e in equipos_creados],
    }
