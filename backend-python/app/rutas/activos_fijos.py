from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.modelos import EstadoSucursal, Sucursal, TasaDiaria, Usuario
from app.modelos_admin import ActivoFijo, ActivoFijoMovimiento
from app.modelos_finanzas import (
    EstadoVerificacionPago,
    InstrumentoFinanciero,
    MonedaInstrumento,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
)
from app.rutas.administracion import registrar_auditoria
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_admin
from app.servicios.contabilidad import crear_asiento_contable
from app.servicios.tesoreria_guard import exigir_instrumento_liquido


enrutador = APIRouter(prefix="/api/activos-fijos", tags=["Inventario de Activos Fijos"])

TZ_CARACAS = ZoneInfo("America/Caracas")

CATEGORIAS_ACTIVO: tuple[str, ...] = (
    "MOBILIARIO_EQUIPO",
    "COMPUTACION_OFICINA",
    "HERRAMIENTAS_TALLER",
    "AIRE_REFRIGERACION",
    "SEGURIDAD_CAMARAS",
    "TV_SENALIZACION",
    "VEHICULOS",
    "OTROS",
)

ESTADOS_ACTIVO: tuple[str, ...] = (
    "OPERATIVO",
    "EN_MANTENIMIENTO",
    "DANADO",
    "DESINCORPORADO",
)


def _q2(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(v: Decimal | float | int | None) -> float:
    return float(_q2(v))


def _norm(txt: Any) -> str:
    s = str(txt or "").strip().lower()
    s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


def _norm_header(txt: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _norm(txt)).strip("_")


def _siguiente_codigo_activo(bd: Session, reservados: set[str] | None = None) -> str:
    existentes = {r[0].upper() for r in bd.query(ActivoFijo.codigo_activo).all() if r[0]}
    if reservados:
        existentes |= {c.upper() for c in reservados}
    mayor = 0
    for cod in existentes:
        m = re.match(r"^AF-(\d+)$", cod)
        if m:
            mayor = max(mayor, int(m.group(1)))
    nro = mayor + 1
    while f"AF-{nro:04d}" in existentes:
        nro += 1
    return f"AF-{nro:04d}"


def _resolver_sucursal(bd: Session, sucursal_id: int | None, sucursal_nombre: str | None) -> Sucursal | None:
    if sucursal_id is not None:
        return bd.query(Sucursal).filter(Sucursal.id == sucursal_id).first()
    if sucursal_nombre and sucursal_nombre.strip():
        objetivo = _norm(sucursal_nombre)
        sucs = bd.query(Sucursal).all()
        for s in sucs:
            if _norm(s.nombre) == objetivo:
                return s
        for s in sucs:
            if objetivo in _norm(s.nombre) or _norm(s.nombre) in objetivo:
                return s
    return None


def _valor_total_activo(a: ActivoFijo) -> Decimal:
    vt = Decimal(getattr(a, "valor_total_usd", 0) or 0)
    if vt > 0:
        return _q2(vt)
    cu = Decimal(getattr(a, "costo_unitario_usd", 0) or 0)
    cant = int(getattr(a, "cantidad", 1) or 1)
    if cu > 0:
        return _q2(cu * cant)
    return _q2(a.costo_usd or 0)


def _serializar_activo(a: ActivoFijo, incluir_movimientos: bool = False) -> dict[str, Any]:
    cant = int(getattr(a, "cantidad", 1) or 1)
    vt = _valor_total_activo(a)
    cu = _q2(getattr(a, "costo_unitario_usd", 0) or (vt / Decimal(max(cant, 1))))
    out: dict[str, Any] = {
        "id": a.id,
        "codigo_activo": a.codigo_activo,
        "sucursal_id": a.sucursal_id,
        "sucursal": a.sucursal.nombre if a.sucursal else "Sin asignar",
        "ubicacion_interna": getattr(a, "ubicacion_interna", "") or "",
        "categoria": a.categoria,
        "descripcion": a.descripcion,
        "marca": getattr(a, "marca", "") or "",
        "modelo": getattr(a, "modelo", "") or "",
        "serial": getattr(a, "serial", "") or "",
        "cantidad": cant,
        "costo_unitario_usd": _r2(cu),
        "valor_total_usd": _r2(vt),
        "estado": a.estado,
        "fecha_adquisicion": a.fecha_compra.isoformat() if a.fecha_compra else None,
        "responsable": a.responsable or "",
        "es_apertura_inicial": bool(getattr(a, "es_apertura_inicial", True)),
        "observaciones": getattr(a, "observaciones", "") or "",
        "creado_en": a.creado_en.isoformat() if a.creado_en else None,
    }
    if incluir_movimientos:
        out["movimientos"] = [
            {
                "id": m.id,
                "tipo_movimiento": m.tipo_movimiento,
                "sucursal_origen": m.sucursal_origen,
                "sucursal_destino": m.sucursal_destino,
                "usuario_id": m.usuario_id,
                "usuario": m.usuario.nombre if m.usuario else "Sistema",
                "motivo": m.motivo,
                "fecha": m.fecha.isoformat() if m.fecha else None,
            }
            for m in (a.movimientos or [])
        ]
    return out


# ---------------- 1. Listado y Resumen por Tienda / Almacén ----------------

@enrutador.get("")
def listar_activos_fijos(
    sucursal: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    categoria: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sucs_activas = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    consulta = bd.query(ActivoFijo).options(
        joinedload(ActivoFijo.sucursal),
        joinedload(ActivoFijo.movimientos).joinedload(ActivoFijoMovimiento.usuario),
    )
    suc_filtro = _resolver_sucursal(bd, sucursal_id, sucursal)
    if sucursal_id is not None or (sucursal and sucursal.strip()):
        if suc_filtro is not None:
            consulta = consulta.filter(ActivoFijo.sucursal_id == suc_filtro.id)
        else:
            consulta = consulta.filter(ActivoFijo.id == -1)
    if categoria and categoria.strip():
        consulta = consulta.filter(ActivoFijo.categoria == categoria.strip().upper())
    if estado and estado.strip():
        consulta = consulta.filter(ActivoFijo.estado == estado.strip().upper())
    if q and q.strip():
        pat = f"%{q.strip()}%"
        consulta = consulta.filter(
            or_(
                ActivoFijo.codigo_activo.ilike(pat),
                ActivoFijo.descripcion.ilike(pat),
                ActivoFijo.serial.ilike(pat),
                ActivoFijo.marca.ilike(pat),
                ActivoFijo.modelo.ilike(pat),
                ActivoFijo.ubicacion_interna.ilike(pat),
                ActivoFijo.responsable.ilike(pat),
            )
        )

    filas = consulta.order_by(ActivoFijo.id.desc()).all()

    # Resumen por sucursal/almacén (sobre activos NO desincorporados)
    todos_vigentes = (
        bd.query(ActivoFijo)
        .options(joinedload(ActivoFijo.sucursal))
        .filter(ActivoFijo.estado != "DESINCORPORADO")
        .all()
    )
    resumen_sedes_map: dict[int, dict[str, Any]] = {
        s.id: {
            "sucursal_id": s.id,
            "sucursal": s.nombre,
            "cantidad_registros": 0,
            "cantidad_unidades": 0,
            "valor_total_usd": Decimal("0.00"),
        }
        for s in sucs_activas
    }
    total_unidades_global = 0
    valor_total_global = Decimal("0.00")
    for a in todos_vigentes:
        cant = int(getattr(a, "cantidad", 1) or 1)
        vt = _valor_total_activo(a)
        total_unidades_global += cant
        valor_total_global += vt
        if a.sucursal_id and a.sucursal_id in resumen_sedes_map:
            resumen_sedes_map[a.sucursal_id]["cantidad_registros"] += 1
            resumen_sedes_map[a.sucursal_id]["cantidad_unidades"] += cant
            resumen_sedes_map[a.sucursal_id]["valor_total_usd"] += vt

    por_sucursal = [
        {
            "sucursal_id": r["sucursal_id"],
            "sucursal": r["sucursal"],
            "cantidad_registros": r["cantidad_registros"],
            "cantidad_unidades": r["cantidad_unidades"],
            "valor_total_usd": _r2(r["valor_total_usd"]),
        }
        for r in resumen_sedes_map.values()
    ]

    return {
        "resumen": {
            "total_registros": len(todos_vigentes),
            "total_unidades": total_unidades_global,
            "valor_total_usd": _r2(valor_total_global),
            "por_sucursal": por_sucursal,
        },
        "sucursales": [{"id": s.id, "nombre": s.nombre} for s in sucs_activas],
        "categorias": list(CATEGORIAS_ACTIVO),
        "estados": list(ESTADOS_ACTIVO),
        "items": [_serializar_activo(a, incluir_movimientos=True) for a in filas],
    }


# ---------------- 2. Alta Individual y Edición / Desincorporación ----------------

class ActivoFijoCrearEntrada(BaseModel):
    codigo_activo: str = Field(default="", max_length=40)
    sucursal_id: int | None = None
    sucursal: str = Field(default="", max_length=120)
    ubicacion_interna: str = Field(default="", max_length=120)
    categoria: str = Field(default="MOBILIARIO_EQUIPO", max_length=80)
    descripcion: str = Field(min_length=2, max_length=255)
    marca: str = Field(default="", max_length=100)
    modelo: str = Field(default="", max_length=120)
    serial: str = Field(default="", max_length=120)
    cantidad: int = Field(default=1, ge=1)
    costo_unitario_usd: Decimal = Field(ge=Decimal("0"))
    estado: Literal["OPERATIVO", "EN_MANTENIMIENTO", "DANADO", "DESINCORPORADO"] = "OPERATIVO"
    fecha_adquisicion: date | None = None
    responsable: str = Field(default="", max_length=150)
    es_apertura_inicial: bool = True
    instrumento_pago_id: int | None = None
    cxp_proveedores: bool = False
    referencia_pago: str = Field(default="", max_length=120)
    observaciones: str = Field(default="", max_length=500)


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_activo_fijo(
    datos: ActivoFijoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    suc = _resolver_sucursal(bd, datos.sucursal_id, datos.sucursal)
    if suc is None:
        raise HTTPException(status_code=400, detail="Debes indicar una sucursal o almacén válido.")

    cat = datos.categoria.strip().upper()
    if cat not in CATEGORIAS_ACTIVO:
        raise HTTPException(status_code=400, detail=f"Categoría inválida '{cat}'.")

    cod = datos.codigo_activo.strip().upper() or _siguiente_codigo_activo(bd)
    if bd.query(ActivoFijo).filter(ActivoFijo.codigo_activo == cod).first() is not None:
        raise HTTPException(status_code=409, detail=f"Ya existe un activo fijo con el código '{cod}'.")

    fecha_op = datos.fecha_adquisicion or obtener_fecha_hoy()
    cu = _q2(datos.costo_unitario_usd)
    vt = _q2(cu * Decimal(datos.cantidad))

    # Si es compra nueva (es_apertura_inicial=False), validar medio de pago líquido o CxP Proveedores
    inst_pago: InstrumentoFinanciero | None = None
    if not datos.es_apertura_inicial and vt > Decimal("0") and not datos.cxp_proveedores:
        if datos.instrumento_pago_id is None:
            raise HTTPException(
                status_code=400,
                detail="Para una compra nueva de activo fijo debes seleccionar una caja/banco líquido o marcar CxP Proveedores.",
            )
        inst_raw = (
            bd.query(InstrumentoFinanciero)
            .filter(InstrumentoFinanciero.id == datos.instrumento_pago_id, InstrumentoFinanciero.activo.is_(True))
            .first()
        )
        inst_pago = exigir_instrumento_liquido(inst_raw, "compra de activo fijo")

    activo = ActivoFijo(
        codigo_activo=cod,
        sucursal_id=suc.id,
        ubicacion_interna=datos.ubicacion_interna.strip(),
        categoria=cat,
        descripcion=datos.descripcion.strip(),
        marca=datos.marca.strip(),
        modelo=datos.modelo.strip(),
        serial=datos.serial.strip(),
        cantidad=datos.cantidad,
        costo_unitario_usd=cu,
        valor_total_usd=vt,
        costo_usd=vt,
        fecha_compra=fecha_op,
        responsable=datos.responsable.strip(),
        estado=datos.estado,
        es_apertura_inicial=datos.es_apertura_inicial,
        observaciones=datos.observaciones.strip(),
    )
    bd.add(activo)
    bd.flush()

    bd.add(
        ActivoFijoMovimiento(
            activo_id=activo.id,
            tipo_movimiento="ALTA",
            sucursal_origen="",
            sucursal_destino=suc.nombre,
            usuario_id=usuario_actual.id,
            motivo="Carga de inventario inicial / apertura" if datos.es_apertura_inicial else "Compra nueva de activo fijo",
        )
    )

    if vt > Decimal("0"):
        if datos.es_apertura_inicial:
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=fecha_op,
                descripcion=f"Apertura Activo Fijo {cod} ({suc.nombre})",
                origen_tipo="ACTIVO_FIJO_APERTURA",
                origen_id=activo.id,
                lineas=[
                    {"cuenta_codigo": "1.2.01", "debe_usd": vt, "haber_usd": Decimal("0"), "nota": f"Alta apertura {cod} - {activo.descripcion}"},
                    {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": vt, "nota": f"Capital Inicial / Saldos de Apertura {cod}"},
                ],
            )
        elif inst_pago is not None:
            tasa_row = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
            tasa_bcv = Decimal(tasa_row.tasa_bcv) if (tasa_row and tasa_row.tasa_bcv) else Decimal("1")
            monto_orig = _q2(vt * tasa_bcv) if inst_pago.moneda == MonedaInstrumento.BS.value else vt
            bd.add(
                Pago(
                    instrumento_id=inst_pago.id,
                    fecha=fecha_op,
                    tipo_movimiento=TipoMovimientoPago.EGRESO.value,
                    tipo_documento=TipoDocumentoPago.COMPRA.value,
                    monto_moneda_origen=monto_orig,
                    moneda=inst_pago.moneda,
                    tasa_bcv_dia=tasa_bcv,
                    tasa_usdt_dia=tasa_bcv,
                    usd_nominal=vt,
                    usd_real=vt,
                    cubre_promo_usd=Decimal("0"),
                    referencia=datos.referencia_pago.strip() or f"COMPRA-{cod}",
                    estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                    verificado_por_id=usuario_actual.id,
                    anulado=False,
                    categoria="Compra Activo Fijo",
                    origen_tipo="ACTIVO_FIJO_COMPRA",
                    origen_id=activo.id,
                    nota=f"Compra activo fijo {cod} ({activo.descripcion})",
                )
            )
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=fecha_op,
                descripcion=f"Compra Activo Fijo {cod} ({inst_pago.nombre})",
                origen_tipo="ACTIVO_FIJO_COMPRA",
                origen_id=activo.id,
                lineas=[
                    {"cuenta_codigo": "1.2.01", "debe_usd": vt, "haber_usd": Decimal("0"), "nota": f"Compra activo fijo {cod}"},
                    {"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": vt, "nota": f"Egreso {inst_pago.nombre}"},
                ],
            )
        else:
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=fecha_op,
                descripcion=f"Compra Activo Fijo a Crédito {cod}",
                origen_tipo="ACTIVO_FIJO_COMPRA",
                origen_id=activo.id,
                lineas=[
                    {"cuenta_codigo": "1.2.01", "debe_usd": vt, "haber_usd": Decimal("0"), "nota": f"Compra a crédito {cod}"},
                    {"cuenta_codigo": "2.1.01", "debe_usd": Decimal("0"), "haber_usd": vt, "nota": f"CxP Proveedores activo fijo {cod}"},
                ],
            )

    registrar_auditoria(bd, usuario_actual, "ACTIVOS_FIJOS", "CREAR", activo.id, datos_nuevos={"codigo": cod, "sucursal": suc.nombre, "valor_usd": _r2(vt)})
    bd.commit()
    bd.refresh(activo)
    return _serializar_activo(activo, incluir_movimientos=True)


class ActivoFijoEditarEntrada(BaseModel):
    ubicacion_interna: str | None = Field(default=None, max_length=120)
    categoria: str | None = Field(default=None, max_length=80)
    descripcion: str | None = Field(default=None, min_length=2, max_length=255)
    marca: str | None = Field(default=None, max_length=100)
    modelo: str | None = Field(default=None, max_length=120)
    serial: str | None = Field(default=None, max_length=120)
    cantidad: int | None = Field(default=None, ge=1)
    costo_unitario_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    estado: Literal["OPERATIVO", "EN_MANTENIMIENTO", "DANADO", "DESINCORPORADO"] | None = None
    responsable: str | None = Field(default=None, max_length=150)
    observaciones: str | None = Field(default=None, max_length=500)
    motivo: str = Field(default="", max_length=300)


@enrutador.patch("/{activo_id}")
def editar_activo_fijo(
    activo_id: int,
    datos: ActivoFijoEditarEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    activo = bd.query(ActivoFijo).options(joinedload(ActivoFijo.sucursal)).filter(ActivoFijo.id == activo_id).first()
    if activo is None:
        raise HTTPException(status_code=404, detail="Activo fijo no encontrado.")

    estado_anterior = activo.estado
    if datos.estado == "DESINCORPORADO" and estado_anterior != "DESINCORPORADO":
        if len(datos.motivo.strip()) < 3:
            raise HTTPException(status_code=400, detail="Debes indicar un motivo obligatorio para desincorporar el activo fijo.")

    if datos.ubicacion_interna is not None:
        activo.ubicacion_interna = datos.ubicacion_interna.strip()
    if datos.categoria is not None:
        cat_n = datos.categoria.strip().upper()
        if cat_n not in CATEGORIAS_ACTIVO:
            raise HTTPException(status_code=400, detail=f"Categoría inválida '{cat_n}'.")
        activo.categoria = cat_n
    if datos.descripcion is not None:
        activo.descripcion = datos.descripcion.strip()
    if datos.marca is not None:
        activo.marca = datos.marca.strip()
    if datos.modelo is not None:
        activo.modelo = datos.modelo.strip()
    if datos.serial is not None:
        activo.serial = datos.serial.strip()
    if datos.cantidad is not None:
        activo.cantidad = datos.cantidad
    if datos.costo_unitario_usd is not None:
        activo.costo_unitario_usd = _q2(datos.costo_unitario_usd)
    if datos.cantidad is not None or datos.costo_unitario_usd is not None:
        nuevo_vt = _q2(Decimal(activo.costo_unitario_usd or 0) * Decimal(activo.cantidad or 1))
        activo.valor_total_usd = nuevo_vt
        activo.costo_usd = nuevo_vt
    if datos.responsable is not None:
        activo.responsable = datos.responsable.strip()
    if datos.observaciones is not None:
        activo.observaciones = datos.observaciones.strip()

    sede_nom = activo.sucursal.nombre if activo.sucursal else ""
    if datos.estado is not None and datos.estado != estado_anterior:
        activo.estado = datos.estado
        tipo_mov = "DESINCORPORACION" if datos.estado == "DESINCORPORADO" else "CAMBIO_ESTADO"
        bd.add(
            ActivoFijoMovimiento(
                activo_id=activo.id,
                tipo_movimiento=tipo_mov,
                sucursal_origen=sede_nom,
                sucursal_destino=sede_nom,
                usuario_id=usuario_actual.id,
                motivo=datos.motivo.strip() or f"Cambio de estado {estado_anterior} → {datos.estado}",
            )
        )
        if datos.estado == "DESINCORPORADO":
            vt_baja = _valor_total_activo(activo)
            if vt_baja > Decimal("0"):
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=obtener_fecha_hoy(),
                    descripcion=f"Baja / Desincorporación Activo Fijo {activo.codigo_activo}",
                    origen_tipo="ACTIVO_FIJO_BAJA",
                    origen_id=activo.id,
                    lineas=[
                        {"cuenta_codigo": "7.3.02", "debe_usd": vt_baja, "haber_usd": Decimal("0"), "nota": f"Baja activo fijo {activo.codigo_activo}: {datos.motivo.strip()}"},
                        {"cuenta_codigo": "1.2.01", "debe_usd": Decimal("0"), "haber_usd": vt_baja, "nota": f"Retiro Propiedad, Planta y Equipo {activo.codigo_activo}"},
                    ],
                )
    else:
        bd.add(
            ActivoFijoMovimiento(
                activo_id=activo.id,
                tipo_movimiento="EDICION",
                sucursal_origen=sede_nom,
                sucursal_destino=sede_nom,
                usuario_id=usuario_actual.id,
                motivo=datos.motivo.strip() or "Actualización de ficha de activo fijo",
            )
        )

    bd.commit()
    bd.refresh(activo)
    return _serializar_activo(activo, incluir_movimientos=True)


# ---------------- 3. Traslado entre Tiendas / Almacenes + PDF ----------------

class ActivoTrasladarEntrada(BaseModel):
    sucursal_destino_id: int | None = None
    sucursal_destino: str = Field(default="", max_length=120)
    ubicacion_interna: str | None = Field(default=None, max_length=120)
    responsable: str | None = Field(default=None, max_length=150)
    motivo: str = Field(min_length=3, max_length=300)


@enrutador.post("/{activo_id}/trasladar")
def trasladar_activo_fijo(
    activo_id: int,
    datos: ActivoTrasladarEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    activo = bd.query(ActivoFijo).options(joinedload(ActivoFijo.sucursal)).filter(ActivoFijo.id == activo_id).first()
    if activo is None:
        raise HTTPException(status_code=404, detail="Activo fijo no encontrado.")
    if activo.estado == "DESINCORPORADO":
        raise HTTPException(status_code=400, detail="No se puede trasladar un activo fijo desincorporado.")

    dest = _resolver_sucursal(bd, datos.sucursal_destino_id, datos.sucursal_destino)
    if dest is None:
        raise HTTPException(status_code=404, detail="Sucursal/Almacén destino no encontrado.")
    if activo.sucursal_id == dest.id:
        raise HTTPException(status_code=400, detail="La sucursal destino debe ser distinta a la actual.")

    origen_nom = activo.sucursal.nombre if activo.sucursal else "Sin sede"
    activo.sucursal_id = dest.id
    if datos.ubicacion_interna is not None:
        activo.ubicacion_interna = datos.ubicacion_interna.strip()
    if datos.responsable is not None:
        activo.responsable = datos.responsable.strip()

    mov = ActivoFijoMovimiento(
        activo_id=activo.id,
        tipo_movimiento="TRASLADO",
        sucursal_origen=origen_nom,
        sucursal_destino=dest.nombre,
        usuario_id=usuario_actual.id,
        motivo=datos.motivo.strip(),
    )
    bd.add(mov)
    bd.flush()
    registrar_auditoria(bd, usuario_actual, "ACTIVOS_FIJOS", "TRASLADAR", activo.id, datos_nuevos={"origen": origen_nom, "destino": dest.nombre, "motivo": datos.motivo.strip()})
    bd.commit()
    bd.refresh(activo)
    res = _serializar_activo(activo, incluir_movimientos=True)
    res["ultimo_movimiento_id"] = mov.id
    return res


@enrutador.get("/{activo_id}/traslado-pdf")
def descargar_comprobante_traslado_pdf(
    activo_id: int,
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> Response:
    activo = (
        bd.query(ActivoFijo)
        .options(joinedload(ActivoFijo.sucursal), joinedload(ActivoFijo.movimientos))
        .filter(ActivoFijo.id == activo_id)
        .first()
    )
    if activo is None:
        raise HTTPException(status_code=404, detail="Activo fijo no encontrado.")
    ult_tr = next((m for m in (activo.movimientos or []) if m.tipo_movimiento == "TRASLADO"), None)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.8 * cm, bottomMargin=1.8 * cm)
    base = getSampleStyleSheet()
    st_sub = ParagraphStyle("AFSub", parent=base["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=4)
    st_tit = ParagraphStyle("AFTit", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=colors.HexColor("#152652"), spaceAfter=8)

    fecha_txt = datetime.now(TZ_CARACAS).strftime("%d/%m/%Y %H:%M")
    elementos: list[Any] = [
        Paragraph("MEGALAPTOP C.A. · Comprobante Oficial de Traslado de Activo Fijo", st_sub),
        Paragraph(f"Traslado de Activo {activo.codigo_activo}", st_tit),
        Paragraph(f"Emitido: {fecha_txt} (America/Caracas)", st_sub),
        Spacer(1, 0.3 * cm),
    ]
    filas = [
        ["Campo", "Detalle"],
        ["Código Activo", activo.codigo_activo],
        ["Descripción", activo.descripcion],
        ["Categoría / Marca / Modelo", f"{activo.categoria} · {activo.marca or '—'} · {activo.modelo or '—'}"],
        ["Serial / Cantidad", f"{activo.serial or 'N/A'} · Cant: {activo.cantidad}"],
        ["Sede / Almacén Origen", ult_tr.sucursal_origen if ult_tr else "—"],
        ["Sede / Almacén Destino", ult_tr.sucursal_destino if ult_tr else (activo.sucursal.nombre if activo.sucursal else "—")],
        ["Ubicación Interna / Responsable", f"{activo.ubicacion_interna or '—'} · {activo.responsable or '—'}"],
        ["Motivo", ult_tr.motivo if ult_tr else "Traslado interno"],
    ]
    tabla = Table(filas, colWidths=[5.8 * cm, 12.0 * cm])
    tabla.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F3673")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("FONTSIZE", (0, 0), (-1, -1), 9),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ])
    )
    elementos.append(tabla)
    elementos.append(Spacer(1, 1.8 * cm))
    firmas = Table(
        [
            ["_______________________________", "_______________________________"],
            ["ENTREGADO POR (Origen)", "RECIBIDO CONFORME (Destino)"],
            ["Nombre y C.I.:", "Nombre y C.I.:"],
        ],
        colWidths=[8.9 * cm, 8.9 * cm],
    )
    firmas.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    elementos.append(firmas)
    doc.build(elementos)
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="traslado_activo_{activo.codigo_activo}.pdf"'},
    )


# ---------------- 4. Plantilla Excel Oficial y Carga Masiva en 2 Pasos ----------------

COLUMNAS_PLANTILLA_AF = [
    "sucursal_o_almacen",
    "ubicacion_interna",
    "codigo_activo (opcional)",
    "categoria",
    "descripcion",
    "marca",
    "modelo",
    "serial",
    "cantidad",
    "costo_unitario_usd",
    "estado",
    "fecha_adquisicion",
    "responsable",
    "observaciones",
]


@enrutador.get("/plantilla-excel")
def descargar_plantilla_activos_fijos_xlsx(
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    sucs = (
        bd.query(Sucursal)
        .filter(Sucursal.estado == EstadoSucursal.ACTIVA.value)
        .order_by(Sucursal.id.asc())
        .all()
    )
    nombres_suc = [s.nombre for s in sucs] or ["Sede Principal"]

    wb = Workbook()
    ws = wb.active
    ws.title = "Activos Fijos"

    ws_cat = wb.create_sheet("Catalogos")
    ws_cat["A1"] = "Sedes_Almacenes"
    ws_cat["B1"] = "Categorias"
    ws_cat["C1"] = "Estados"
    for idx, s in enumerate(nombres_suc, start=2):
        ws_cat.cell(row=idx, column=1, value=s)
    for idx, c in enumerate(CATEGORIAS_ACTIVO, start=2):
        ws_cat.cell(row=idx, column=2, value=c)
    for idx, e in enumerate(ESTADOS_ACTIVO, start=2):
        ws_cat.cell(row=idx, column=3, value=e)

    fill_banner = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    fill_hdr = PatternFill(start_color="EDF3FA", end_color="EDF3FA", fill_type="solid")
    ws.merge_cells("A1:N1")
    ws["A1"] = "MEGALAPTOP C.A. — Plantilla Oficial de Carga Masiva de Activos Fijos por Tienda y Almacén"
    ws["A1"].fill = fill_banner
    ws["A1"].font = Font(bold=True, color="FFFFFF", size=11)
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 24

    ws.append(COLUMNAS_PLANTILLA_AF)
    for col_idx in range(1, len(COLUMNAS_PLANTILLA_AF) + 1):
        c = ws.cell(row=2, column=col_idx)
        c.fill = fill_hdr
        c.font = Font(bold=True, color="152652", size=10)
        c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    hoy_str = obtener_fecha_hoy().isoformat()
    ws.append([nombres_suc[0], "Vitrina Principal", "", "MOBILIARIO_EQUIPO", "Vitrina Exhibidora de Vidrio 2m", "Genérica", "EX-200", "", 2, 350.00, "OPERATIVO", hoy_str, "Encargado de Tienda", "En perfecto estado"])
    ws.append([nombres_suc[-1], "Mesón de Servicio Técnico", "", "HERRAMIENTAS_TALLER", "Estación de Soldadura Aire Caliente", "Baku", "BK-878L", "BK878-001", 1, 95.00, "OPERATIVO", hoy_str, "Técnico Jefe", "Incluye boquillas"])

    dv_suc = DataValidation(type="list", formula1=f"=Catalogos!$A$2:$A${len(nombres_suc) + 1}", allow_blank=False)
    dv_cat = DataValidation(type="list", formula1=f"=Catalogos!$B$2:$B${len(CATEGORIAS_ACTIVO) + 1}", allow_blank=False)
    dv_est = DataValidation(type="list", formula1=f"=Catalogos!$C$2:$C${len(ESTADOS_ACTIVO) + 1}", allow_blank=False)
    ws.add_data_validation(dv_suc)
    ws.add_data_validation(dv_cat)
    ws.add_data_validation(dv_est)
    dv_suc.add("A3:A500")
    dv_cat.add("D3:D500")
    dv_est.add("K3:K500")

    for idx_col, col in enumerate(ws.iter_cols(min_row=2, max_row=4, min_col=1, max_col=len(COLUMNAS_PLANTILLA_AF)), start=1):
        max_len = max((len(str(cell.value or "")) for cell in col), default=14)
        ws.column_dimensions[get_column_letter(idx_col)].width = min(max(max_len + 4, 16), 36)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="Plantilla_Activos_Fijos.xlsx"'},
    )


def _leer_filas_excel_o_csv(contenido: bytes, nombre: str) -> list[dict[str, Any]]:
    if (nombre or "").lower().endswith(".csv"):
        texto = contenido.decode("utf-8-sig", errors="replace")
        delim = ";" if texto[:2048].count(";") > texto[:2048].count(",") else ","
        raw = list(csv.reader(io.StringIO(texto), delimiter=delim))
        if not raw:
            return []
        headers = [_norm_header(h) for h in raw[0]]
        return [
            {headers[i]: (r[i] if i < len(r) else "") for i in range(len(headers))}
            for r in raw[1:]
            if any(str(c or "").strip() for c in r)
        ]

    wb = load_workbook(io.BytesIO(contenido), data_only=True)
    ws = wb.active
    todas = list(ws.iter_rows(values_only=True))
    if not todas:
        return []
    idx_h = 0
    for i, r in enumerate(todas[:8]):
        norm_r = [_norm_header(c) for c in r]
        if "sucursal_o_almacen" in norm_r or "descripcion" in norm_r:
            idx_h = i
            break
    headers = [_norm_header(h) for h in todas[idx_h]]
    salida: list[dict[str, Any]] = []
    for r in todas[idx_h + 1 :]:
        if not any(c is not None and str(c).strip() for c in r):
            continue
        salida.append({headers[i]: (r[i] if i < len(r) else None) for i in range(len(headers))})
    return salida


@enrutador.post("/importar/preview")
async def preview_importacion_activos_fijos(
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    if not contenido:
        raise HTTPException(status_code=400, detail="El archivo está vacío.")
    filas_raw = _leer_filas_excel_o_csv(contenido, archivo.filename or "activos.xlsx")
    if not filas_raw:
        raise HTTPException(status_code=400, detail="El archivo no contiene filas de datos.")

    codigos_bd = {r[0].upper() for r in bd.query(ActivoFijo.codigo_activo).all() if r[0]}
    codigos_archivo: set[str] = set()
    filas_out: list[dict[str, Any]] = []
    validas = 0
    con_errores = 0
    valor_total_preview = Decimal("0.00")

    for idx, row in enumerate(filas_raw, start=1):
        errores: list[str] = []
        suc_txt = str(row.get("sucursal_o_almacen") or row.get("sucursal") or "").strip()
        suc = _resolver_sucursal(bd, None, suc_txt)
        if suc is None:
            errores.append(f"Sucursal/Almacén '{suc_txt}' no encontrada.")

        ubic = str(row.get("ubicacion_interna") or "").strip()
        cod_raw = str(row.get("codigo_activo_opcional") or row.get("codigo_activo") or "").strip().upper()
        if cod_raw:
            if cod_raw in codigos_bd:
                errores.append(f"Código '{cod_raw}' ya existe.")
            if cod_raw in codigos_archivo:
                errores.append(f"Código '{cod_raw}' repetido en el archivo.")
            codigos_archivo.add(cod_raw)

        cat = str(row.get("categoria") or "MOBILIARIO_EQUIPO").strip().upper()
        if cat not in CATEGORIAS_ACTIVO:
            errores.append(f"Categoría inválida '{cat}'.")

        desc = str(row.get("descripcion") or "").strip()
        if len(desc) < 2:
            errores.append("Falta descripción del activo.")

        try:
            cant = int(float(row.get("cantidad") or 1))
            if cant < 1:
                errores.append("Cantidad debe ser >= 1.")
        except (TypeError, ValueError):
            cant = 1
            errores.append("Cantidad inválida.")

        try:
            cu = _q2(str(row.get("costo_unitario_usd") or 0).replace(",", "."))
            if cu < 0:
                errores.append("Costo unitario no puede ser negativo.")
        except Exception:
            cu = Decimal("0.00")
            errores.append("Costo unitario inválido.")

        est = str(row.get("estado") or "OPERATIVO").strip().upper()
        if est not in ESTADOS_ACTIVO:
            errores.append(f"Estado inválido '{est}'.")

        fecha_val = row.get("fecha_adquisicion")
        fecha_iso = obtener_fecha_hoy().isoformat()
        if isinstance(fecha_val, datetime):
            fecha_iso = fecha_val.date().isoformat()
        elif isinstance(fecha_val, date):
            fecha_iso = fecha_val.isoformat()
        elif fecha_val and str(fecha_val).strip():
            try:
                fecha_iso = date.fromisoformat(str(fecha_val).strip()[:10]).isoformat()
            except ValueError:
                errores.append(f"Fecha inválida '{fecha_val}' (usa YYYY-MM-DD).")

        vt = _q2(cu * Decimal(max(cant, 1)))
        es_valida = len(errores) == 0
        validas += 1 if es_valida else 0
        con_errores += 0 if es_valida else 1
        if es_valida:
            valor_total_preview += vt

        filas_out.append(
            {
                "fila": idx,
                "valida": es_valida,
                "errores": errores,
                "sucursal_id": suc.id if suc else None,
                "sucursal": suc.nombre if suc else suc_txt,
                "ubicacion_interna": ubic,
                "codigo_activo": cod_raw,
                "categoria": cat,
                "descripcion": desc,
                "marca": str(row.get("marca") or "").strip(),
                "modelo": str(row.get("modelo") or "").strip(),
                "serial": str(row.get("serial") or "").strip(),
                "cantidad": cant,
                "costo_unitario_usd": _r2(cu),
                "valor_total_usd": _r2(vt),
                "estado": est,
                "fecha_adquisicion": fecha_iso,
                "responsable": str(row.get("responsable") or "").strip(),
                "observaciones": str(row.get("observaciones") or "").strip(),
            }
        )

    return {
        "total_filas": len(filas_out),
        "validas": validas,
        "con_errores": con_errores,
        "valor_total_usd": _r2(valor_total_preview),
        "filas": filas_out,
    }


class ActivoMasivoItem(BaseModel):
    sucursal_id: int | None = None
    sucursal: str = ""
    ubicacion_interna: str = ""
    codigo_activo: str = ""
    categoria: str = "MOBILIARIO_EQUIPO"
    descripcion: str = Field(min_length=2, max_length=255)
    marca: str = ""
    modelo: str = ""
    serial: str = ""
    cantidad: int = Field(default=1, ge=1)
    costo_unitario_usd: Decimal = Field(ge=Decimal("0"))
    estado: Literal["OPERATIVO", "EN_MANTENIMIENTO", "DANADO", "DESINCORPORADO"] = "OPERATIVO"
    fecha_adquisicion: date | None = None
    responsable: str = ""
    observaciones: str = ""


class ConfirmarImportacionActivosEntrada(BaseModel):
    filas: list[ActivoMasivoItem] = Field(min_length=1)


@enrutador.post("/importar/confirmar", status_code=status.HTTP_201_CREATED)
def confirmar_importacion_activos_fijos(
    datos: ConfirmarImportacionActivosEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    reservados: set[str] = set()
    creados: list[ActivoFijo] = []
    valor_total_lote = Decimal("0.00")

    try:
        for idx, item in enumerate(datos.filas, start=1):
            suc = _resolver_sucursal(bd, item.sucursal_id, item.sucursal)
            if suc is None:
                raise HTTPException(status_code=400, detail=f"Fila {idx}: sucursal/almacén inválido.")
            cat = item.categoria.strip().upper()
            if cat not in CATEGORIAS_ACTIVO:
                raise HTTPException(status_code=400, detail=f"Fila {idx}: categoría inválida '{cat}'.")

            cod = item.codigo_activo.strip().upper()
            if cod:
                if cod in reservados or bd.query(ActivoFijo).filter(ActivoFijo.codigo_activo == cod).first() is not None:
                    raise HTTPException(status_code=409, detail=f"Fila {idx}: código duplicado '{cod}'.")
            else:
                cod = _siguiente_codigo_activo(bd, reservados)
            reservados.add(cod)

            cu = _q2(item.costo_unitario_usd)
            vt = _q2(cu * Decimal(item.cantidad))
            activo = ActivoFijo(
                codigo_activo=cod,
                sucursal_id=suc.id,
                ubicacion_interna=item.ubicacion_interna.strip(),
                categoria=cat,
                descripcion=item.descripcion.strip(),
                marca=item.marca.strip(),
                modelo=item.modelo.strip(),
                serial=item.serial.strip(),
                cantidad=item.cantidad,
                costo_unitario_usd=cu,
                valor_total_usd=vt,
                costo_usd=vt,
                fecha_compra=item.fecha_adquisicion or hoy,
                responsable=item.responsable.strip(),
                estado=item.estado,
                es_apertura_inicial=True,
                observaciones=item.observaciones.strip(),
            )
            bd.add(activo)
            bd.flush()
            bd.add(
                ActivoFijoMovimiento(
                    activo_id=activo.id,
                    tipo_movimiento="ALTA",
                    sucursal_origen="",
                    sucursal_destino=suc.nombre,
                    usuario_id=usuario_actual.id,
                    motivo="Carga masiva inicial de activos fijos (Excel)",
                )
            )
            creados.append(activo)
            if activo.estado != "DESINCORPORADO":
                valor_total_lote += vt

        asiento_id: int | None = None
        if valor_total_lote > Decimal("0"):
            asiento = crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=hoy,
                descripcion=f"Carga Masiva Apertura Activos Fijos ({len(creados)} registros)",
                origen_tipo="ACTIVO_FIJO_APERTURA_MASIVA",
                origen_id=f"AF-MAS-{hoy.isoformat()}",
                lineas=[
                    {"cuenta_codigo": "1.2.01", "debe_usd": valor_total_lote, "haber_usd": Decimal("0"), "nota": f"Alta masiva {len(creados)} activos fijos"},
                    {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": valor_total_lote, "nota": "Capital Inicial / Saldos de Apertura Activos Fijos"},
                ],
            )
            asiento_id = asiento.id

        registrar_auditoria(bd, usuario_actual, "ACTIVOS_FIJOS", "IMPORTAR_MASIVO", len(creados), datos_nuevos={"cantidad": len(creados), "valor_total_usd": _r2(valor_total_lote)})
        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(status_code=400, detail=f"Error al confirmar carga masiva: {exc}") from exc

    return {
        "insertados": len(creados),
        "valor_total_usd": _r2(valor_total_lote),
        "asiento_id": asiento_id,
        "codigos": [a.codigo_activo for a in creados],
    }


# ---------------- 5. Reportes: Excel y Acta de Inventario por Sede (PDF) ----------------

@enrutador.get("/reporte-excel")
def exportar_reporte_activos_excel(
    sucursal: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    categoria: str | None = Query(default=None),
    estado: str | None = Query(default=None),
    q: str | None = Query(default=None),
    usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    data = listar_activos_fijos(sucursal=sucursal, sucursal_id=sucursal_id, categoria=categoria, estado=estado, q=q, _usuario=usuario, bd=bd)
    wb = Workbook()
    ws = wb.active
    ws.title = "Inventario Activos Fijos"

    encabezados = [
        "Código", "Sede / Almacén", "Ubicación Interna", "Categoría", "Descripción",
        "Marca", "Modelo", "Serial", "Cantidad", "Costo Unit. (USD)", "Valor Total (USD)",
        "Estado", "Fecha Adq.", "Responsable", "Observaciones",
    ]
    ws.append(encabezados)
    fill_h = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    for cell in ws[1]:
        cell.fill = fill_h
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center")

    for it in data["items"]:
        ws.append([
            it["codigo_activo"], it["sucursal"], it["ubicacion_interna"], it["categoria"],
            it["descripcion"], it["marca"], it["modelo"], it["serial"], it["cantidad"],
            it["costo_unitario_usd"], it["valor_total_usd"], it["estado"],
            it["fecha_adquisicion"] or "", it["responsable"], it["observaciones"],
        ])

    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 38)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="MegaLaptop_Activos_Fijos_{obtener_fecha_hoy().isoformat()}.xlsx"'},
    )


@enrutador.get("/acta-pdf")
def generar_acta_inventario_activos_pdf(
    sucursal: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> Response:
    data = listar_activos_fijos(sucursal=sucursal, sucursal_id=sucursal_id, categoria=None, estado=None, q=None, _usuario=usuario, bd=bd)
    suc_obj = _resolver_sucursal(bd, sucursal_id, sucursal)
    titulo_sede = suc_obj.nombre if suc_obj else (sucursal.strip() if sucursal and sucursal.strip() else "CONSOLIDADO TODAS LAS SEDES Y ALMACENES")
    items = [it for it in data["items"] if it["estado"] != "DESINCORPORADO"]

    total_unidades = sum(it["cantidad"] for it in items)
    total_valor = sum(Decimal(str(it["valor_total_usd"])) for it in items)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=1.5 * cm, rightMargin=1.5 * cm, topMargin=1.6 * cm, bottomMargin=1.6 * cm)
    base = getSampleStyleSheet()
    st_sub = ParagraphStyle("ActaSub", parent=base["Normal"], fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=4)
    st_tit = ParagraphStyle("ActaTit", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=13, textColor=colors.HexColor("#152652"), spaceAfter=6)

    fecha_txt = datetime.now(TZ_CARACAS).strftime("%d/%m/%Y %H:%M")
    elementos: list[Any] = [
        Paragraph("MEGALAPTOP C.A. · Inventario Oficial de Propiedad, Planta y Equipo", st_sub),
        Paragraph(f"ACTA DE INVENTARIO DE ACTIVOS FIJOS — {titulo_sede.upper()}", st_tit),
        Paragraph(f"Fecha de emisión: {fecha_txt} (America/Caracas) · Total ítems: {len(items)} · Total unidades: {total_unidades} · Valorización: ${float(total_valor):,.2f} USD", st_sub),
        Spacer(1, 0.3 * cm),
    ]

    filas = [["Código", "Ubicación", "Categoría", "Descripción / Marca / Serial", "Cant.", "Estado", "Valor USD"]]
    for it in items:
        desc_full = it["descripcion"]
        extras = [p for p in [it["marca"], it["modelo"], f"SN:{it['serial']}" if it["serial"] else ""] if p]
        if extras:
            desc_full += f" ({' · '.join(extras)})"
        filas.append([
            it["codigo_activo"],
            (it["ubicacion_interna"] or it["sucursal"])[:18],
            it["categoria"][:16],
            desc_full[:44],
            str(it["cantidad"]),
            it["estado"],
            f"${it['valor_total_usd']:,.2f}",
        ])
    filas.append(["TOTAL", "", "", f"{len(items)} activos vigentes", str(total_unidades), "", f"${float(total_valor):,.2f}"])

    tabla = Table(filas, colWidths=[2.0 * cm, 2.7 * cm, 2.7 * cm, 5.7 * cm, 1.2 * cm, 2.2 * cm, 2.1 * cm])
    tabla.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#152652")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#1F3673")),
            ("TEXTCOLOR", (0, -1), (-1, -1), colors.white),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("ALIGN", (4, 0), (4, -1), "CENTER"),
            ("ALIGN", (6, 0), (6, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
            ("FONTSIZE", (0, 0), (-1, -1), 7.8),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ])
    )
    elementos.append(tabla)
    elementos.append(Spacer(1, 1.8 * cm))

    firmas = Table(
        [
            ["__________________________________", "__________________________________"],
            ["ENCARGADO DE SEDE / ALMACÉN", "ADMINISTRACIÓN / DIRECCIÓN"],
            ["Nombre, C.I. y Firma:", "Nombre, C.I. y Firma:"],
        ],
        colWidths=[9.3 * cm, 9.3 * cm],
    )
    firmas.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
    elementos.append(firmas)
    doc.build(elementos)

    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="Acta_Activos_Fijos_{obtener_fecha_hoy().isoformat()}.pdf"'},
    )
