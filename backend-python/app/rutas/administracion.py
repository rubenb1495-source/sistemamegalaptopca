from __future__ import annotations

import calendar
import io
import json
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from pydantic import BaseModel, Field, field_validator
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.core.brand import MARCA_MEGALAPTOP, dibujar_encabezado_y_marca_agua
from app.modelos import Sucursal, TasaDiaria, Usuario
from app.modelos_admin import (
    ActivoFijo,
    AuditLog,
    ConciliacionBancaria,
    ContratoPoliza,
    FacturaGastoFiscal,
    Nomina,
    NominaDetalle,
    NominaNovedadQuincena,
    ObligacionLegal,
    PrestamoPersonal,
    RetencionFiscal,
)
from app.servicios.nomina_calculo import calcular_nomina_quincena
from app.modelos_finanzas import (
    EstadoLiquidacionComision,
    EstadoMovimientoTesoreria,
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    LiquidacionComision,
    MonedaInstrumento,
    MovimientoTesoreria,
    Pago,
    TipoDocumentoPago,
    TipoMovimientoPago,
    Venta,
    VentaDetalle,
)
from app.rutas.logistica import generar_correlativo
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import requerir_admin, requerir_direccion_lectura
from app.utils.permisos import require_permission
from app.servicios.contabilidad import crear_asiento_contable
from app.servicios.limpieza_simulacion import limpiar_datos_simulacion


enrutador = APIRouter(prefix="/api/admin", tags=["Departamento de Administración y Finanzas"])


def _cuenta_gasto_por_categoria(categoria: str, descripcion: str = "") -> str:
    txt = f"{categoria} {descripcion}".upper()
    if any(k in txt for k in ("ENVIO", "ENVÍO", "DELIVERY", "DESPACHO", "FLETE")):
        return "6.1.02"
    if "ALQUILER" in txt and ("ALMACEN" in txt or "ALMACÉN" in txt):
        return "7.2.02"
    if "ALQUILER" in txt:
        return "7.2.01"
    if "CONDOMINIO" in txt:
        return "7.2.03"
    if any(k in txt for k in ("SENIAT", "ISLR", "IGTF", "IVA")):
        return "9.1.01"
    if any(k in txt for k in ("ALCALDIA", "ALCALDÍA", "MUNICIPAL", "PATENTE", "ISAE")):
        return "9.1.02"
    if any(k in txt for k in ("SERVICIO", "INTERNET", "ELECTRICIDAD", "AGUA", "TELEFON")):
        return "7.3.01"
    if "GARANTIA" in txt or "GARANTÍA" in txt:
        return "6.1.03"
    if "COMISION" in txt and "BANC" in txt:
        return "8.1.01"
    return "7.3.02"


def _q2(valor: Decimal | float | int | None) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _r2(valor: Decimal) -> float:
    return float(_q2(valor))


def _tasa_bcv_fecha(bd: Session, fecha_ref: date) -> Decimal:
    t = bd.query(TasaDiaria).filter(TasaDiaria.fecha <= fecha_ref).order_by(TasaDiaria.fecha.desc()).first()
    if t and t.tasa_bcv and t.tasa_bcv > 0:
        return Decimal(t.tasa_bcv)
    return Decimal("1")


def registrar_auditoria(
    bd: Session,
    usuario: Usuario,
    modulo: str,
    accion: str,
    entidad_id: int | str,
    datos_anteriores: dict[str, Any] | None = None,
    datos_nuevos: dict[str, Any] | None = None,
) -> None:
    """Registra una entrada inmutable en audit_logs."""
    bd.add(
        AuditLog(
            usuario_id=usuario.id,
            usuario_nombre=usuario.nombre,
            rol=usuario.rol,
            modulo=modulo.upper(),
            accion=accion.upper(),
            entidad_id=str(entidad_id),
            datos_anteriores_json=json.dumps(datos_anteriores or {}, default=str, ensure_ascii=False),
            datos_nuevos_json=json.dumps(datos_nuevos or {}, default=str, ensure_ascii=False),
        )
    )


def _descontar_en_tesoreria(
    bd: Session,
    usuario: Usuario,
    instrumento_id: int,
    monto_usd: Decimal,
    fecha_op: date,
    categoria: str,
    origen_tipo: str,
    origen_id: int,
    referencia: str,
    nota: str,
    monto_origen_explicito: Decimal | None = None,
) -> Pago:
    from app.servicios.tesoreria_guard import exigir_instrumento_liquido

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == instrumento_id, InstrumentoFinanciero.activo.is_(True))
        .first()
    )
    exigir_instrumento_liquido(inst, f"egreso de tesorería ({categoria})")

    tasa_bcv = _tasa_bcv_fecha(bd, fecha_op)
    if monto_origen_explicito is not None:
        monto_origen = _q2(monto_origen_explicito)
    else:
        monto_origen = _q2(monto_usd * tasa_bcv) if inst.moneda == MonedaInstrumento.BS.value else _q2(monto_usd)

    pago = Pago(
        instrumento_id=inst.id,
        fecha=fecha_op,
        tipo_movimiento=TipoMovimientoPago.EGRESO.value,
        tipo_documento=TipoDocumentoPago.GASTO.value,
        monto_moneda_origen=monto_origen,
        moneda=inst.moneda,
        tasa_bcv_dia=tasa_bcv,
        tasa_usdt_dia=tasa_bcv,
        usd_nominal=_q2(monto_usd),
        usd_real=_q2(monto_usd),
        cubre_promo_usd=_q2(monto_usd),
        referencia=referencia.strip(),
        estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
        verificado_por_id=usuario.id,
        anulado=False,
        categoria=categoria,
        origen_tipo=origen_tipo,
        origen_id=origen_id,
        nota=nota,
    )
    bd.add(pago)
    bd.flush()
    return pago


# ---------------- 1. Gastos Operativos, Servicios y CxP ----------------


class FacturaGastoCrearEntrada(BaseModel):
    rif_proveedor: str = Field(default="", max_length=40)
    razon_social: str = Field(min_length=2, max_length=180)
    numero_factura: str = Field(default="", max_length=60)
    numero_control: str = Field(default="", max_length=60)
    fecha_emision: date | None = None
    fecha_vencimiento: date | None = None
    categoria: str = Field(default="Varios", max_length=80)
    subcategoria_servicio: str | None = Field(default=None, max_length=120)
    referencia_pago: str | None = Field(default=None, max_length=120)
    es_deducible: bool = True
    es_recurrente: bool = False
    base_imponible_bs: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    monto_exento_bs: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    alicuota_iva: Decimal = Field(default=Decimal("16.00"), ge=Decimal("0"))
    igtf_bs: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    tasa_bcv_fecha: Decimal | None = Field(default=None, gt=Decimal("0"))
    observaciones: str = Field(default="", max_length=500)

    @field_validator("fecha_emision", "fecha_vencimiento", "tasa_bcv_fecha", mode="before")
    @classmethod
    def _opt_vacio_a_none(cls, v: Any) -> Any:
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("base_imponible_bs", "monto_exento_bs", "alicuota_iva", "igtf_bs", mode="before")
    @classmethod
    def _num_vacio_a_cero(cls, v: Any) -> Any:
        if v is None or (isinstance(v, str) and not v.strip()):
            return Decimal("0")
        if isinstance(v, str):
            return v.strip().replace(",", ".")
        return v


class PagarGastoEntrada(BaseModel):
    instrumento_pago_id: int
    monto_usd: Decimal = Field(gt=Decimal("0"))
    referencia: str = Field(default="", max_length=120)
    nota: str = Field(default="", max_length=255)


class GastoOperativoCrearEntrada(BaseModel):
    fecha: date | None = None
    categoria: str = Field(default="OTROS", min_length=2, max_length=80)
    subcategoria_servicio: str | None = Field(default=None, max_length=120)
    sucursal_id: int | None = None
    proveedor: str = Field(default="", max_length=180)
    rif_proveedor: str = Field(default="", max_length=40)
    factura_comprobante: str = Field(default="", max_length=60)
    referencia_pago: str | None = Field(default=None, max_length=120)
    descripcion: str = Field(default="", max_length=500)
    moneda: Literal["USD", "USDT", "BS"] = "USD"
    monto_origen: Decimal = Field(gt=Decimal("0"))
    instrumento_id: int | None = None
    pagar_inmediato: bool = True


@enrutador.get("/gastos")
def listar_gastos(
    estado: str | None = Query(default=None),
    categoria: str | None = Query(default=None),
    subcategoria_servicio: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gastos", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(FacturaGastoFiscal).order_by(FacturaGastoFiscal.fecha_emision.desc(), FacturaGastoFiscal.id.desc())
    if estado:
        q = q.filter(FacturaGastoFiscal.estado == estado.upper())
    if categoria:
        q = q.filter(FacturaGastoFiscal.categoria == categoria)
    if subcategoria_servicio:
        q = q.filter(FacturaGastoFiscal.subcategoria_servicio == subcategoria_servicio.strip())
    filas = q.limit(300).all()

    gasto_ids = [f.id for f in filas]
    pagos_por_gasto: dict[int, Pago] = {}
    if gasto_ids:
        pagos_q = (
            bd.query(Pago)
            .options(joinedload(Pago.instrumento))
            .filter(
                Pago.origen_tipo.in_(("FACTURA_GASTO", "GASTO", "PAGO_GASTO")),
                Pago.origen_id.in_(gasto_ids),
                Pago.anulado.is_(False),
            )
            .order_by(Pago.id.desc())
            .all()
        )
        for p in pagos_q:
            if p.origen_id is not None and p.origen_id not in pagos_por_gasto:
                pagos_por_gasto[p.origen_id] = p

    return [
        {
            "id": f.id,
            "codigo": f"GAS-{f.id:05d}",
            "rif_proveedor": f.rif_proveedor,
            "razon_social": f.razon_social,
            "numero_factura": f.numero_factura,
            "numero_control": f.numero_control,
            "fecha_emision": f.fecha_emision.isoformat(),
            "fecha_vencimiento": f.fecha_vencimiento.isoformat() if f.fecha_vencimiento else None,
            "categoria": f.categoria,
            "subcategoria_servicio": getattr(f, "subcategoria_servicio", None) or "",
            "referencia_pago": getattr(f, "referencia_pago", None) or "",
            "es_deducible": f.es_deducible,
            "es_recurrente": f.es_recurrente,
            "base_imponible_bs": _r2(f.base_imponible_bs),
            "monto_exento_bs": _r2(f.monto_exento_bs),
            "alicuota_iva": float(f.alicuota_iva),
            "monto_iva_bs": _r2(f.monto_iva_bs),
            "igtf_bs": _r2(f.igtf_bs),
            "monto_total_bs": _r2(f.monto_total_bs),
            "tasa_bcv_fecha": float(f.tasa_bcv_fecha),
            "monto_total_usd": _r2(f.monto_total_usd),
            "monto_pagado_usd": _r2(f.monto_pagado_usd),
            "saldo_pendiente_usd": _r2(max(Decimal("0"), f.monto_total_usd - f.monto_pagado_usd)),
            "estado": f.estado,
            "observaciones": f.observaciones,
            "instrumento_id": pagos_por_gasto[f.id].instrumento_id if f.id in pagos_por_gasto else None,
            "instrumento": (
                pagos_por_gasto[f.id].instrumento.nombre
                if f.id in pagos_por_gasto and pagos_por_gasto[f.id].instrumento
                else ""
            ),
            "moneda_pago": pagos_por_gasto[f.id].moneda if f.id in pagos_por_gasto else "USD",
            "monto_origen_pago": (
                _r2(pagos_por_gasto[f.id].monto_moneda_origen)
                if f.id in pagos_por_gasto
                else _r2(f.monto_total_usd)
            ),
        }
        for f in filas
    ]


@enrutador.post("/gastos/operativo", status_code=status.HTTP_201_CREATED)
def crear_gasto_operativo_directo(
    datos: GastoOperativoCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gastos", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra un gasto operativo estilo Tekio en 1 paso (USD/USDT/BS), descontando de tesorería y contabilizando."""
    if datos.pagar_inmediato and not datos.instrumento_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debes seleccionar la cuenta / banco / caja desde donde sale el pago.",
        )

    fecha_op = datos.fecha or obtener_fecha_hoy()
    tasa_bcv = _tasa_bcv_fecha(bd, fecha_op)

    if datos.moneda == "BS":
        if tasa_bcv <= Decimal("0"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No hay tasa BCV registrada para convertir el gasto en Bs.",
            )
        monto_total_bs = _q2(datos.monto_origen)
        monto_total_usd = _q2(datos.monto_origen / tasa_bcv)
    else:
        monto_total_usd = _q2(datos.monto_origen)
        monto_total_bs = _q2(monto_total_usd * tasa_bcv) if tasa_bcv > Decimal("0") else Decimal("0.00")

    cat_norm = datos.categoria.strip().upper()
    subcat_serv = (datos.subcategoria_servicio or "").strip() or None
    ref_pago = (datos.referencia_pago or "").strip() or None
    proveedor_txt = datos.proveedor.strip() or f"Gasto {cat_norm.replace('_', ' ').title()}"
    desc_txt = datos.descripcion.strip()

    sede_txt = ""
    if datos.sucursal_id is not None:
        from app.modelos import Sucursal

        suc = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
        if suc is not None:
            sede_txt = f"[Sede: {suc.nombre}]"

    obs_final = " · ".join(p for p in [sede_txt, desc_txt] if p)

    gasto = FacturaGastoFiscal(
        rif_proveedor=datos.rif_proveedor.strip().upper(),
        razon_social=proveedor_txt,
        numero_factura=datos.factura_comprobante.strip(),
        numero_control="",
        fecha_emision=fecha_op,
        fecha_vencimiento=fecha_op,
        categoria=cat_norm,
        subcategoria_servicio=subcat_serv,
        referencia_pago=ref_pago,
        es_deducible=True,
        es_recurrente=False,
        base_imponible_bs=Decimal("0"),
        monto_exento_bs=monto_total_bs,
        alicuota_iva=Decimal("0"),
        monto_iva_bs=Decimal("0"),
        igtf_bs=Decimal("0"),
        monto_total_bs=monto_total_bs,
        tasa_bcv_fecha=tasa_bcv,
        monto_total_usd=monto_total_usd,
        monto_pagado_usd=monto_total_usd if datos.pagar_inmediato else Decimal("0"),
        estado="PAGADA" if datos.pagar_inmediato else "PENDIENTE",
        observaciones=obs_final,
        registrado_por_id=usuario_actual.id,
    )
    bd.add(gasto)
    bd.flush()

    codigo = f"GAS-{gasto.id:05d}"
    if not gasto.numero_factura:
        gasto.numero_factura = codigo

    pago_id: int | None = None
    if datos.pagar_inmediato and datos.instrumento_id is not None:
        etiqueta_cat = f"{cat_norm} ({subcat_serv})" if subcat_serv else cat_norm
        pago = _descontar_en_tesoreria(
            bd=bd,
            usuario=usuario_actual,
            instrumento_id=datos.instrumento_id,
            monto_usd=monto_total_usd,
            fecha_op=fecha_op,
            categoria=f"Gasto · {etiqueta_cat}",
            origen_tipo="FACTURA_GASTO",
            origen_id=gasto.id,
            referencia=ref_pago or gasto.numero_factura or codigo,
            nota=f"{codigo} · {etiqueta_cat} · {proveedor_txt} · {obs_final}".strip(" ·"),
            monto_origen_explicito=datos.monto_origen if datos.moneda == "BS" else None,
        )
        pago_id = pago.id

        cta_gasto = _cuenta_gasto_por_categoria(gasto.categoria, gasto.observaciones)
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"Gasto ({etiqueta_cat}): {proveedor_txt} - {obs_final[:80]}".strip(" -"),
            origen_tipo="FACTURA_GASTO",
            origen_id=gasto.id,
            lineas=[
                {
                    "cuenta_codigo": cta_gasto,
                    "debe_usd": monto_total_usd,
                    "haber_usd": 0,
                    "nota": (obs_final or proveedor_txt)[:120],
                },
                {
                    "cuenta_codigo": "1.1.01",
                    "debe_usd": 0,
                    "haber_usd": monto_total_usd,
                    "nota": f"Egreso {codigo} ({ref_pago or gasto.numero_factura})",
                },
            ],
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "REGISTRAR_GASTO_OPERATIVO",
        codigo,
        datos_nuevos={
            "id": gasto.id,
            "categoria": gasto.categoria,
            "subcategoria_servicio": gasto.subcategoria_servicio or "",
            "razon_social": gasto.razon_social,
            "monto_total_usd": float(monto_total_usd),
            "pagado": datos.pagar_inmediato,
            "pago_id": pago_id,
        },
    )
    bd.commit()
    return {
        "id": gasto.id,
        "codigo": codigo,
        "categoria": gasto.categoria,
        "subcategoria_servicio": gasto.subcategoria_servicio or "",
        "razon_social": gasto.razon_social,
        "monto_total_bs": _r2(monto_total_bs),
        "monto_total_usd": _r2(monto_total_usd),
        "estado": gasto.estado,
        "pago_id": pago_id,
    }


@enrutador.post("/gastos", status_code=status.HTTP_201_CREATED)
def crear_factura_gasto(
    datos: FacturaGastoCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gastos", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_em = datos.fecha_emision or obtener_fecha_hoy()
    tasa = datos.tasa_bcv_fecha or _tasa_bcv_fecha(bd, fecha_em)
    iva_bs = _q2(datos.base_imponible_bs * (datos.alicuota_iva / Decimal("100")))
    total_bs = _q2(datos.base_imponible_bs + datos.monto_exento_bs + iva_bs + datos.igtf_bs)
    total_usd = _q2(total_bs / tasa) if tasa > 0 else Decimal("0")

    gasto = FacturaGastoFiscal(
        rif_proveedor=datos.rif_proveedor.strip().upper(),
        razon_social=datos.razon_social.strip(),
        numero_factura=datos.numero_factura.strip(),
        numero_control=datos.numero_control.strip(),
        fecha_emision=fecha_em,
        fecha_vencimiento=datos.fecha_vencimiento,
        categoria=datos.categoria.strip(),
        subcategoria_servicio=(datos.subcategoria_servicio or "").strip() or None,
        referencia_pago=(datos.referencia_pago or "").strip() or None,
        es_deducible=datos.es_deducible,
        es_recurrente=datos.es_recurrente,
        base_imponible_bs=_q2(datos.base_imponible_bs),
        monto_exento_bs=_q2(datos.monto_exento_bs),
        alicuota_iva=datos.alicuota_iva,
        monto_iva_bs=iva_bs,
        igtf_bs=_q2(datos.igtf_bs),
        monto_total_bs=total_bs,
        tasa_bcv_fecha=tasa,
        monto_total_usd=total_usd,
        monto_pagado_usd=Decimal("0"),
        estado="PENDIENTE",
        observaciones=datos.observaciones.strip(),
        registrado_por_id=usuario_actual.id,
    )
    bd.add(gasto)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "CREAR",
        gasto.id,
        datos_nuevos={"razon_social": gasto.razon_social, "monto_total_usd": float(total_usd)},
    )
    bd.commit()
    return {
        "id": gasto.id,
        "razon_social": gasto.razon_social,
        "categoria": gasto.categoria,
        "subcategoria_servicio": gasto.subcategoria_servicio or "",
        "referencia_pago": gasto.referencia_pago or "",
        "monto_iva_bs": _r2(iva_bs),
        "monto_total_bs": _r2(total_bs),
        "monto_total_usd": _r2(total_usd),
        "estado": gasto.estado,
    }


@enrutador.post("/gastos/{gasto_id}/pagar")
def pagar_factura_gasto(
    gasto_id: int,
    datos: PagarGastoEntrada,
    usuario_actual: Usuario = Depends(require_permission("gastos", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    gasto = bd.query(FacturaGastoFiscal).filter(FacturaGastoFiscal.id == gasto_id).first()
    if gasto is None:
        raise HTTPException(status_code=404, detail="Factura de gasto no encontrada.")
    if gasto.estado == "PAGADA":
        raise HTTPException(status_code=400, detail="Esta factura ya está pagada en su totalidad.")

    pendiente = gasto.monto_total_usd - gasto.monto_pagado_usd
    if datos.monto_usd > pendiente + Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=f"El monto excede el saldo pendiente (${_r2(pendiente):.2f}).",
        )

    estado_ant = gasto.estado
    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=datos.monto_usd,
        fecha_op=obtener_fecha_hoy(),
        categoria=f"Gasto · {gasto.categoria}",
        origen_tipo="FACTURA_GASTO",
        origen_id=gasto.id,
        referencia=datos.referencia or gasto.numero_factura,
        nota=datos.nota or f"Pago a {gasto.razon_social} ({gasto.numero_factura})",
    )
    gasto.monto_pagado_usd = _q2(gasto.monto_pagado_usd + datos.monto_usd)
    gasto.estado = "PAGADA" if gasto.monto_pagado_usd >= gasto.monto_total_usd - Decimal("0.01") else "PARCIAL"

    cta_gasto = _cuenta_gasto_por_categoria(gasto.categoria, gasto.observaciones)
    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=obtener_fecha_hoy(),
        descripcion=f"Pago Gasto ({gasto.categoria}): {gasto.razon_social} - {gasto.observaciones[:80]}",
        origen_tipo="FACTURA_GASTO",
        origen_id=gasto.id,
        lineas=[
            {"cuenta_codigo": cta_gasto, "debe_usd": datos.monto_usd, "haber_usd": 0, "nota": gasto.observaciones[:120]},
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": datos.monto_usd, "nota": f"Egreso pago {gasto.numero_factura}"},
        ],
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "PAGAR",
        gasto.id,
        datos_anteriores={"estado": estado_ant},
        datos_nuevos={"estado": gasto.estado, "monto_pagado_usd": float(gasto.monto_pagado_usd), "pago_id": pago.id},
    )
    bd.commit()
    return {
        "id": gasto.id,
        "estado": gasto.estado,
        "monto_pagado_usd": _r2(gasto.monto_pagado_usd),
        "pago_id": pago.id,
    }


@enrutador.post("/cxp/{cxp_id}/pagar")
def pagar_cuenta_por_pagar_proveedor(
    cxp_id: int,
    datos: PagarGastoEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra un abono parcial o total a una Cuenta por Pagar de proveedor (crédito/consignación) en partida doble."""
    from app.modelos_finanzas import CuentaPorPagar

    cxp = bd.query(CuentaPorPagar).filter(CuentaPorPagar.id == cxp_id).first()
    if cxp is None:
        raise HTTPException(status_code=404, detail="Cuenta por pagar no encontrada.")
    if cxp.estado == "PAGADA" or Decimal(cxp.monto_pendiente_usd or 0) <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Esta cuenta por pagar ya está liquidada.")

    pendiente = _q2(Decimal(cxp.monto_pendiente_usd or 0))
    if datos.monto_usd > pendiente + Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=f"El monto (${_r2(datos.monto_usd):.2f}) excede el saldo pendiente (${_r2(pendiente):.2f}).",
        )

    estado_ant = cxp.estado
    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=datos.monto_usd,
        fecha_op=obtener_fecha_hoy(),
        categoria=f"Pago Proveedor · {cxp.proveedor_nombre}",
        origen_tipo="CXP_PROVEEDOR",
        origen_id=cxp.id,
        referencia=datos.referencia or cxp.referencia or f"CXP-{cxp.id}",
        nota=datos.nota or f"Abono a proveedor {cxp.proveedor_nombre} ({cxp.concepto})",
    )
    pago.tipo_documento = TipoDocumentoPago.COMPRA.value

    nuevo_pendiente = max(Decimal("0"), _q2(pendiente - datos.monto_usd))
    cxp.monto_pendiente_usd = nuevo_pendiente
    cxp.estado = "PAGADA" if nuevo_pendiente <= Decimal("0.01") else "PARCIAL"

    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=obtener_fecha_hoy(),
        descripcion=f"Abono CxP Proveedor {cxp.proveedor_nombre}: {cxp.concepto[:80]}",
        origen_tipo="CXP_PROVEEDOR",
        origen_id=cxp.id,
        lineas=[
            {"cuenta_codigo": "2.1.01", "debe_usd": datos.monto_usd, "haber_usd": 0, "nota": f"Rebaja CxP {cxp.proveedor_nombre}"},
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": datos.monto_usd, "nota": f"Pago proveedor {cxp.referencia or cxp.id}"},
        ],
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "PAGAR_CXP",
        cxp.id,
        datos_anteriores={"estado": estado_ant, "monto_pendiente_usd": float(pendiente)},
        datos_nuevos={"estado": cxp.estado, "monto_pendiente_usd": float(nuevo_pendiente), "pago_id": pago.id},
    )
    bd.commit()
    return {
        "id": cxp.id,
        "proveedor_nombre": cxp.proveedor_nombre,
        "estado": cxp.estado,
        "monto_abonado_usd": _r2(datos.monto_usd),
        "monto_pendiente_usd": _r2(nuevo_pendiente),
        "pago_id": pago.id,
    }


class AbonoConsignacionEntrada(BaseModel):
    consignante_nombre: str = Field(min_length=1, max_length=180)
    monto_usd: Decimal = Field(gt=0)
    instrumento_pago_id: int
    referencia: str = Field(default="", max_length=120)
    nota: str = Field(default="", max_length=500)


def _norm_consignante(nombre: str | None) -> str:
    limpio = (nombre or "").strip()
    return limpio if limpio else "Consignante sin especificar"


@enrutador.get("/cxp")
def listar_cuentas_por_pagar_unificado(
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Lista todas las Cuentas por Pagar: Consignaciones (agrupadas por consignante) y Proveedores a crédito."""
    from app.modelos_finanzas import CuentaPorPagar
    from app.modelos_logistica import Equipo, EstadoEquipo

    equipos_cons = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.es_consignacion.is_(True))
        .order_by(Equipo.id.desc())
        .all()
    )
    pagos_cons = (
        bd.query(Pago)
        .options(joinedload(Pago.instrumento))
        .filter(
            Pago.origen_tipo == "PAGO_CONSIGNACION",
            Pago.anulado.is_(False),
        )
        .order_by(Pago.fecha.desc(), Pago.id.desc())
        .all()
    )

    grupos: dict[str, dict[str, Any]] = {}
    for eq in equipos_cons:
        nom = _norm_consignante(eq.consignante_nombre)
        clave = nom.upper()
        if clave not in grupos:
            grupos[clave] = {
                "consignante_nombre": nom,
                "equipos_vendidos_count": 0,
                "equipos_en_stock_count": 0,
                "equipos_devueltos_count": 0,
                "total_acordado_usd": Decimal("0"),
                "total_abonado_usd": Decimal("0"),
                "equipos_vendidos": [],
                "equipos_en_stock": [],
                "equipos_devueltos": [],
                "abonos": [],
            }
        g = grupos[clave]
        costo = _q2(Decimal(eq.costo_acordado_usd or eq.costo_compra_usd or 0))
        if eq.estado == EstadoEquipo.VENDIDO.value:
            g["equipos_vendidos_count"] += 1
            g["total_acordado_usd"] += costo
            g["equipos_vendidos"].append(
                {
                    "id": eq.id,
                    "serial": eq.serial,
                    "modelo": eq.modelo or "",
                    "costo_acordado_usd": _r2(costo),
                }
            )
        elif eq.estado == EstadoEquipo.DEVUELTO_CONSIGNANTE.value:
            g["equipos_devueltos_count"] += 1
            g["equipos_devueltos"].append(
                {
                    "id": eq.id,
                    "serial": eq.serial,
                    "modelo": eq.modelo or "",
                    "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "",
                    "costo_acordado_usd": _r2(costo),
                    "nota": eq.nota or "",
                }
            )
        elif eq.estado != EstadoEquipo.CEMENTERIO.value:
            g["equipos_en_stock_count"] += 1
            g["equipos_en_stock"].append(
                {
                    "id": eq.id,
                    "serial": eq.serial,
                    "modelo": eq.modelo or "",
                    "configuracion": eq.configuracion or "",
                    "estado": eq.estado,
                    "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "",
                    "costo_acordado_usd": _r2(costo),
                }
            )

    prefijo_cat = "Abono Consignación · "
    for p in pagos_cons:
        cat = (p.categoria or "").strip()
        nom_p = cat[len(prefijo_cat):].strip() if cat.startswith(prefijo_cat) else cat
        clave = _norm_consignante(nom_p).upper()
        if clave not in grupos:
            grupos[clave] = {
                "consignante_nombre": _norm_consignante(nom_p),
                "equipos_vendidos_count": 0,
                "equipos_en_stock_count": 0,
                "equipos_devueltos_count": 0,
                "total_acordado_usd": Decimal("0"),
                "total_abonado_usd": Decimal("0"),
                "equipos_vendidos": [],
                "equipos_en_stock": [],
                "equipos_devueltos": [],
                "abonos": [],
            }
        monto_p = _q2(Decimal(p.usd_real or p.usd_nominal or 0))
        grupos[clave]["total_abonado_usd"] += monto_p
        grupos[clave]["abonos"].append(
            {
                "pago_id": p.id,
                "fecha": p.fecha.isoformat() if p.fecha else None,
                "monto_usd": _r2(monto_p),
                "instrumento": p.instrumento.nombre if p.instrumento else "",
                "referencia": p.referencia or "",
                "nota": p.nota or "",
            }
        )

    consignaciones_out: list[dict[str, Any]] = []
    total_cons_pend = Decimal("0")
    for g in sorted(grupos.values(), key=lambda x: x["consignante_nombre"].lower()):
        total_ac = _q2(g["total_acordado_usd"])
        total_ab = _q2(g["total_abonado_usd"])
        saldo = max(Decimal("0"), _q2(total_ac - total_ab))
        if total_ac <= Decimal("0"):
            estado = "EN_STOCK" if g["equipos_en_stock_count"] > 0 else "DEVUELTO"
        elif saldo <= Decimal("0.01"):
            estado = "PAGADA"
        elif total_ab > Decimal("0"):
            estado = "PARCIAL"
        else:
            estado = "PENDIENTE"
        total_cons_pend += saldo
        consignaciones_out.append(
            {
                "consignante_nombre": g["consignante_nombre"],
                "equipos_vendidos_count": g["equipos_vendidos_count"],
                "equipos_en_stock_count": g["equipos_en_stock_count"],
                "equipos_devueltos_count": g["equipos_devueltos_count"],
                "total_acordado_usd": _r2(total_ac),
                "total_abonado_usd": _r2(total_ab),
                "saldo_pendiente_usd": _r2(saldo),
                "estado": estado,
                "equipos_vendidos": g["equipos_vendidos"],
                "equipos_en_stock": g["equipos_en_stock"],
                "equipos_devueltos": g["equipos_devueltos"],
                "abonos": g["abonos"],
            }
        )

    cxps = bd.query(CuentaPorPagar).order_by(CuentaPorPagar.id.desc()).all()
    proveedores_out: list[dict[str, Any]] = []
    total_prov_pend = Decimal("0")
    for c in cxps:
        orig = _q2(Decimal(c.monto_original_usd or 0))
        pend = _q2(Decimal(c.monto_pendiente_usd or 0))
        pagado = max(Decimal("0"), _q2(orig - pend))
        if c.estado in ("PENDIENTE", "PARCIAL"):
            total_prov_pend += pend
        proveedores_out.append(
            {
                "id": c.id,
                "proveedor_nombre": c.proveedor_nombre,
                "concepto": c.concepto,
                "referencia": c.referencia or "",
                "monto_original_usd": _r2(orig),
                "monto_pagado_usd": _r2(pagado),
                "monto_pendiente_usd": _r2(pend),
                "estado": c.estado,
                "fecha_emision": c.creado_en.date().isoformat() if c.creado_en else None,
                "fecha_vencimiento": c.fecha_vencimiento.isoformat() if c.fecha_vencimiento else None,
            }
        )

    return {
        "resumen": {
            "total_consignaciones_pendiente_usd": _r2(total_cons_pend),
            "total_proveedores_pendiente_usd": _r2(total_prov_pend),
            "total_cxp_pendiente_usd": _r2(total_cons_pend + total_prov_pend),
        },
        "consignaciones": consignaciones_out,
        "proveedores": proveedores_out,
    }


@enrutador.post("/cxp/consignaciones/abonar", status_code=status.HTTP_201_CREATED)
def abonar_consignacion(
    datos: AbonoConsignacionEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra un abono parcial o total a la cuenta por pagar de un consignante (equipos en consignación vendidos)."""
    from app.modelos_logistica import Equipo, EstadoEquipo

    cons_nom = _norm_consignante(datos.consignante_nombre)
    clave_obj = cons_nom.upper()

    equipos_vend = (
        bd.query(Equipo)
        .filter(Equipo.es_consignacion.is_(True), Equipo.estado == EstadoEquipo.VENDIDO.value)
        .all()
    )
    total_acordado = _q2(
        sum(
            (
                Decimal(e.costo_acordado_usd or e.costo_compra_usd or 0)
                for e in equipos_vend
                if _norm_consignante(e.consignante_nombre).upper() == clave_obj
            ),
            Decimal("0"),
        )
    )
    if total_acordado <= Decimal("0"):
        raise HTTPException(
            status_code=400,
            detail=f"No hay equipos vendidos en consignación pendientes para '{cons_nom}'.",
        )

    prefijo_cat = "Abono Consignación · "
    pagos_prev = (
        bd.query(Pago)
        .filter(Pago.origen_tipo == "PAGO_CONSIGNACION", Pago.anulado.is_(False))
        .all()
    )
    total_abonado_prev = _q2(
        sum(
            (
                Decimal(p.usd_real or p.usd_nominal or 0)
                for p in pagos_prev
                if _norm_consignante(
                    (p.categoria or "")[len(prefijo_cat):]
                    if (p.categoria or "").startswith(prefijo_cat)
                    else (p.categoria or "")
                ).upper()
                == clave_obj
            ),
            Decimal("0"),
        )
    )

    saldo_prev = max(Decimal("0"), _q2(total_acordado - total_abonado_prev))
    if saldo_prev <= Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=f"La cuenta de consignación de '{cons_nom}' ya está totalmente pagada.",
        )

    monto_abono = _q2(datos.monto_usd)
    if monto_abono > saldo_prev + Decimal("0.01"):
        raise HTTPException(
            status_code=400,
            detail=f"El abono (${_r2(monto_abono):.2f}) excede el saldo pendiente (${_r2(saldo_prev):.2f}) de '{cons_nom}'.",
        )

    hoy = obtener_fecha_hoy()
    categoria_pago = f"{prefijo_cat}{cons_nom}"
    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=monto_abono,
        fecha_op=hoy,
        categoria=categoria_pago,
        origen_tipo="PAGO_CONSIGNACION",
        origen_id=0,
        referencia=datos.referencia.strip() or f"CONSIG-{hoy.strftime('%Y%m%d')}",
        nota=datos.nota.strip() or f"Abono a consignación · {cons_nom}",
    )
    pago.tipo_documento = TipoDocumentoPago.COMPRA.value

    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=hoy,
        descripcion=f"Abono CxP Consignación · {cons_nom}",
        origen_tipo="PAGO_CONSIGNACION",
        origen_id=pago.id,
        lineas=[
            {
                "cuenta_codigo": "2.1.01",
                "debe_usd": monto_abono,
                "haber_usd": Decimal("0"),
                "nota": f"Rebaja CxP Consignación {cons_nom}",
            },
            {
                "cuenta_codigo": "1.1.01",
                "debe_usd": Decimal("0"),
                "haber_usd": monto_abono,
                "nota": f"Salida tesorería abono consignación {cons_nom}",
            },
        ],
    )

    nuevo_abonado = _q2(total_abonado_prev + monto_abono)
    nuevo_saldo = max(Decimal("0"), _q2(total_acordado - nuevo_abonado))
    nuevo_estado = "PAGADA" if nuevo_saldo <= Decimal("0.01") else "PARCIAL"

    registrar_auditoria(
        bd,
        usuario_actual,
        "GASTOS_CXP",
        "ABONAR_CONSIGNACION",
        cons_nom,
        datos_anteriores={"saldo_pendiente_usd": float(saldo_prev)},
        datos_nuevos={
            "monto_abono_usd": float(monto_abono),
            "saldo_pendiente_usd": float(nuevo_saldo),
            "estado": nuevo_estado,
            "pago_id": pago.id,
        },
    )
    bd.commit()
    return {
        "consignante_nombre": cons_nom,
        "monto_abonado_usd": _r2(monto_abono),
        "total_abonado_usd": _r2(nuevo_abonado),
        "saldo_pendiente_usd": _r2(nuevo_saldo),
        "estado": nuevo_estado,
        "pago_id": pago.id,
    }


class DevolverConsignacionEntrada(BaseModel):
    equipo_ids: list[int] = Field(..., min_length=1)
    motivo: str = Field(default="Devolución de equipos en consignación", max_length=300)
    recibido_por: str = Field(default="", max_length=160)


@enrutador.post("/cxp/consignaciones/devolver", status_code=status.HTTP_201_CREATED)
def devolver_equipos_consignacion(
    datos: DevolverConsignacionEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Devuelve uno o varios equipos en consignación (NO vendidos) al consignante.
    - Cambia el estado a DEVUELTO_CONSIGNANTE (sale del stock/POS).
    - Registra trazabilidad (MovimientoInventario + HistorialProcesoEquipo) y AuditoriaSistema.
    - Sin impacto en caja, P&L ni CxP (los equipos no vendidos no generan deuda).
    """
    from app.modelos_logistica import (
        Equipo,
        EstadoEquipo,
        HistorialProcesoEquipo,
        MovimientoInventario,
        TipoMovimientoInventario,
    )

    ids_unicos = list(dict.fromkeys(datos.equipo_ids))
    equipos = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.id.in_(ids_unicos))
        .all()
    )
    if len(equipos) != len(ids_unicos):
        encontrados = {e.id for e in equipos}
        faltantes = [i for i in ids_unicos if i not in encontrados]
        raise HTTPException(
            status_code=404,
            detail=f"Equipo(s) no encontrado(s): {faltantes}.",
        )

    for eq in equipos:
        if not bool(eq.es_consignacion):
            raise HTTPException(
                status_code=400,
                detail=f"El equipo {eq.serial} no está registrado en consignación.",
            )
        if eq.estado == EstadoEquipo.VENDIDO.value:
            raise HTTPException(
                status_code=400,
                detail=f"El equipo {eq.serial} ya fue VENDIDO y no puede devolverse al consignante.",
            )
        if eq.estado == EstadoEquipo.DEVUELTO_CONSIGNANTE.value:
            raise HTTPException(
                status_code=400,
                detail=f"El equipo {eq.serial} ya fue devuelto al consignante anteriormente.",
            )

    hoy = obtener_fecha_hoy()
    prefijo = f"DEV-CONS-{hoy.strftime('%Y%m%d')}-"
    existentes = (
        bd.query(AuditLog)
        .filter(
            AuditLog.accion == "DEVOLVER_CONSIGNACION",
            AuditLog.entidad_id.like(f"{prefijo}%"),
        )
        .count()
    )
    codigo_acta = f"{prefijo}{existentes + 1:04d}"
    motivo_limpio = (datos.motivo or "").strip() or "Devolución de equipos en consignación"
    recibido_por_limpio = (datos.recibido_por or "").strip()

    consignantes = sorted({_norm_consignante(eq.consignante_nombre) for eq in equipos})
    consignante_principal = ", ".join(consignantes)

    resumen_equipos: list[dict[str, Any]] = []
    for eq in equipos:
        estado_prev = eq.estado
        eq.estado = EstadoEquipo.DEVUELTO_CONSIGNANTE.value
        nota_dev = f"Devuelto al consignante ({codigo_acta}): {motivo_limpio}"
        eq.nota = f"{eq.nota} | {nota_dev}".strip(" |") if eq.nota else nota_dev

        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_NEGATIVO.value,
                articulo_id=None,
                equipo_id=eq.id,
                sucursal_id=eq.ubicacion_id,
                cantidad=-1,
                costo_unitario_usd=Decimal("0.00"),
                documento_ref=codigo_acta,
                motivo=nota_dev,
                usuario_id=usuario_actual.id,
            )
        )
        bd.add(
            HistorialProcesoEquipo(
                equipo_id=eq.id,
                estado_anterior=estado_prev,
                estado_nuevo=EstadoEquipo.DEVUELTO_CONSIGNANTE.value,
                usuario_id=usuario_actual.id,
                nota=nota_dev,
            )
        )
        resumen_equipos.append(
            {
                "id": eq.id,
                "serial": eq.serial,
                "modelo": eq.modelo or "",
                "configuracion": eq.configuracion or "",
                "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "",
                "consignante_nombre": _norm_consignante(eq.consignante_nombre),
                "estado_anterior": estado_prev,
                "costo_acordado_usd": _r2(Decimal(eq.costo_acordado_usd or eq.costo_compra_usd or 0)),
            }
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "CONSIGNACIONES",
        "DEVOLVER_CONSIGNACION",
        codigo_acta,
        datos_anteriores={
            "equipos": [{"id": r["id"], "serial": r["serial"], "estado": r["estado_anterior"]} for r in resumen_equipos]
        },
        datos_nuevos={
            "codigo_acta": codigo_acta,
            "fecha": hoy.isoformat(),
            "consignante_nombre": consignante_principal,
            "motivo": motivo_limpio,
            "recibido_por": recibido_por_limpio or consignante_principal,
            "entregado_por": usuario_actual.nombre,
            "cantidad_equipos": len(resumen_equipos),
            "equipos": resumen_equipos,
        },
    )
    bd.commit()

    return {
        "ok": True,
        "codigo_acta": codigo_acta,
        "fecha": hoy.isoformat(),
        "consignante_nombre": consignante_principal,
        "cantidad_devuelta": len(resumen_equipos),
        "equipos": resumen_equipos,
        "acta_pdf_url": f"/api/admin/cxp/consignaciones/acta-devolucion/{codigo_acta}/pdf",
        "mensaje": f"Se devolvieron {len(resumen_equipos)} equipo(s) en consignación ({codigo_acta}).",
    }


@enrutador.get("/cxp/consignaciones/acta-devolucion/{codigo_acta}/pdf")
def descargar_acta_devolucion_consignacion_pdf(
    codigo_acta: str,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    """Genera el Acta de Devolución de Equipos en Consignación (PDF) con firmas."""
    import io
    import json
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from app.core.brand import MARCA_MEGALAPTOP as EMPRESA

    aud = (
        bd.query(AuditLog)
        .filter(
            AuditLog.accion == "DEVOLVER_CONSIGNACION",
            AuditLog.entidad_id == codigo_acta,
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    if aud is None or not aud.datos_nuevos_json:
        raise HTTPException(status_code=404, detail=f"Acta de devolución '{codigo_acta}' no encontrada.")

    payload = json.loads(aud.datos_nuevos_json) if isinstance(aud.datos_nuevos_json, str) else aud.datos_nuevos_json
    equipos = payload.get("equipos") or []

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.65 * inch,
        title=f"Acta Devolucion Consignacion {codigo_acta}",
    )
    base = getSampleStyleSheet()
    azul_osc = colors.HexColor("#152652")
    azul_pri = colors.HexColor("#1F3673")
    cyan = colors.HexColor("#0FA8E0")

    st_title = ParagraphStyle("T", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=colors.white, leading=17)
    st_sub = ParagraphStyle("S", parent=base["Normal"], fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#CBE8F6"))
    st_body = ParagraphStyle("B", parent=base["Normal"], fontName="Helvetica", fontSize=8.8, leading=12, textColor=colors.HexColor("#1E293B"))
    st_hdr = ParagraphStyle("H", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.2, textColor=colors.white)
    st_cell = ParagraphStyle("C", parent=base["Normal"], fontName="Helvetica", fontSize=8.2, leading=11, textColor=colors.HexColor("#1E293B"))

    elems = []
    hdr_tbl = Table(
        [
            [
                Paragraph(f"{EMPRESA['razon_social']}  ·  ACTA DE DEVOLUCIÓN DE CONSIGNACIÓN", st_title),
            ],
            [
                Paragraph(
                    f"RIF: {EMPRESA['rif']}  ·  Acta N°: {codigo_acta}  ·  Fecha: {payload.get('fecha', '')}",
                    st_sub,
                )
            ],
        ],
        colWidths=[7.3 * inch],
    )
    hdr_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), azul_osc),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (-1, 0), 10),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
                ("LINEBELOW", (0, -1), (-1, -1), 3, cyan),
            ]
        )
    )
    elems.append(hdr_tbl)
    elems.append(Spacer(1, 10))

    meta_tbl = Table(
        [
            [
                Paragraph(f"<b>Consignante:</b> {payload.get('consignante_nombre', '')}", st_body),
                Paragraph(f"<b>Cantidad de equipos:</b> {len(equipos)}", st_body),
            ],
            [
                Paragraph(f"<b>Entregado por:</b> {payload.get('entregado_por', '')}", st_body),
                Paragraph(f"<b>Recibido por:</b> {payload.get('recibido_por', '')}", st_body),
            ],
            [
                Paragraph(f"<b>Motivo:</b> {payload.get('motivo', '')}", st_body),
                Paragraph("<b>Impacto CxP / Contable:</b> Sin deuda (equipos no vendidos)", st_body),
            ],
        ],
        colWidths=[3.65 * inch, 3.65 * inch],
    )
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    elems.append(meta_tbl)
    elems.append(Spacer(1, 10))

    filas = [
        [
            Paragraph("#", st_hdr),
            Paragraph("Serial", st_hdr),
            Paragraph("Modelo / Especificaciones", st_hdr),
            Paragraph("Sede Origen", st_hdr),
            Paragraph("Ref. Acordado", st_hdr),
        ]
    ]
    for idx, eq in enumerate(equipos, 1):
        modelo_txt = f"<b>{eq.get('modelo', '')}</b>"
        if eq.get("configuracion"):
            modelo_txt += f"<br/><font size='7.5' color='#475569'>{eq.get('configuracion', '')}</font>"
        filas.append(
            [
                Paragraph(str(idx), st_cell),
                Paragraph(f"<b>{eq.get('serial', '')}</b>", st_cell),
                Paragraph(modelo_txt, st_cell),
                Paragraph(eq.get("ubicacion", ""), st_cell),
                Paragraph(f"${float(eq.get('costo_acordado_usd') or 0):,.2f}", st_cell),
            ]
        )

    t_eq = Table(filas, colWidths=[0.4 * inch, 1.45 * inch, 3.15 * inch, 1.35 * inch, 0.95 * inch], repeatRows=1)
    t_eq.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), azul_pri),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
            ]
        )
    )
    elems.append(t_eq)
    elems.append(Spacer(1, 24))

    elems.append(
        Paragraph(
            "Se hace constar la entrega física conforme de los equipos listados anteriormente, "
            "quedando liberados del inventario de consignación de MegaLaptop C.A. sin saldo pendiente por ellos.",
            st_body,
        )
    )
    elems.append(Spacer(1, 28))

    firmas = Table(
        [
            [
                Paragraph("________________________________________<br/><b>Entregado por (MegaLaptop C.A.)</b><br/>" + str(payload.get("entregado_por", "")), st_cell),
                Paragraph("________________________________________<br/><b>Recibido Conforme (Consignante)</b><br/>" + str(payload.get("recibido_por", "")), st_cell),
            ]
        ],
        colWidths=[3.65 * inch, 3.65 * inch],
    )
    firmas.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6)]))
    elems.append(firmas)

    doc.build(elems)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="Acta_Devolucion_{codigo_acta}.pdf"'},
    )


# ---------------- 2. Fiscal y Tributario (Libros IVA, Retenciones, Obligaciones) ----------------


@enrutador.get("/fiscal/libros")
def obtener_libros_iva(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gestion_fiscal", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    compras = (
        bd.query(FacturaGastoFiscal)
        .filter(
            FacturaGastoFiscal.es_deducible.is_(True),
            FacturaGastoFiscal.fecha_emision >= f_ini,
            FacturaGastoFiscal.fecha_emision <= f_fin,
            FacturaGastoFiscal.estado != "ANULADA",
        )
        .order_by(FacturaGastoFiscal.fecha_emision.asc())
        .all()
    )
    ventas = (
        bd.query(Venta)
        .options(joinedload(Venta.cliente))
        .filter(
            Venta.es_factura.is_(True),
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
        .order_by(Venta.fecha.asc())
        .all()
    )

    libro_compras = [
        {
            "fecha": c.fecha_emision.isoformat(),
            "rif": c.rif_proveedor,
            "razon_social": c.razon_social,
            "numero_factura": c.numero_factura,
            "numero_control": c.numero_control,
            "base_imponible_bs": _r2(c.base_imponible_bs),
            "exento_bs": _r2(c.monto_exento_bs),
            "alicuota": float(c.alicuota_iva),
            "iva_bs": _r2(c.monto_iva_bs),
            "igtf_bs": _r2(c.igtf_bs),
            "total_bs": _r2(c.monto_total_bs),
            "tasa_bcv": float(c.tasa_bcv_fecha),
            "total_usd": _r2(c.monto_total_usd),
        }
        for c in compras
    ]

    libro_ventas: list[dict[str, Any]] = []
    for v in ventas:
        tasa_v = Decimal(v.tasa_bcv_snapshot or 1)
        total_bs_v = _q2(Decimal(v.total_promo_usd or 0) * tasa_v)
        base_bs_v = _q2(total_bs_v / Decimal("1.16"))
        iva_bs_v = _q2(total_bs_v - base_bs_v)
        libro_ventas.append(
            {
                "fecha": v.fecha.isoformat(),
                "rif": v.cliente.rif_cedula if v.cliente else "V-00000000",
                "razon_social": v.cliente.nombre if v.cliente else "Consumidor Final",
                "numero_factura": v.numero_venta,
                "numero_control": v.numero_venta,
                "base_imponible_bs": _r2(base_bs_v),
                "exento_bs": 0.0,
                "alicuota": 16.0,
                "iva_bs": _r2(iva_bs_v),
                "total_bs": _r2(total_bs_v),
                "tasa_bcv": float(tasa_v),
                "total_usd": _r2(Decimal(v.total_promo_usd or 0)),
            }
        )

    credito_fiscal_bs = sum((Decimal(str(x["iva_bs"])) for x in libro_compras), Decimal("0"))
    debito_fiscal_bs = sum((Decimal(str(x["iva_bs"])) for x in libro_ventas), Decimal("0"))
    cuota_tributaria_bs = _q2(debito_fiscal_bs - credito_fiscal_bs)

    return {
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "resumen": {
            "debito_fiscal_bs": _r2(debito_fiscal_bs),
            "credito_fiscal_bs": _r2(credito_fiscal_bs),
            "cuota_tributaria_bs": _r2(cuota_tributaria_bs),
            "facturas_compras": len(libro_compras),
            "facturas_ventas": len(libro_ventas),
        },
        "libro_compras": libro_compras,
        "libro_ventas": libro_ventas,
    }


@enrutador.get("/fiscal/libros/excel")
def exportar_libro_iva_excel(
    tipo: str = Query(pattern="^(COMPRAS|VENTAS)$"),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    datos = obtener_libros_iva(fecha_inicio, fecha_fin, usuario, bd)
    filas = datos["libro_compras"] if tipo == "COMPRAS" else datos["libro_ventas"]

    wb = Workbook()
    ws = wb.active
    ws.title = f"Libro_{tipo}"
    ws.append([f"{MARCA_MEGALAPTOP['razon_social']} — RIF {MARCA_MEGALAPTOP['rif']} — LIBRO DE {tipo} (IVA)"])
    ws.append([f"Periodo: {datos['periodo']['fecha_inicio']} al {datos['periodo']['fecha_fin']}"])
    ws.append([])
    headers = [
        "Fecha",
        "RIF",
        "Razón Social",
        "Nro. Factura",
        "Nro. Control",
        "Base Imponible (Bs)",
        "Exento (Bs)",
        "Alícuota (%)",
        "IVA (Bs)",
        "Total (Bs)",
        "Tasa BCV",
        "Equivalente USD",
    ]
    ws.append(headers)
    fill = PatternFill(start_color="003566", end_color="003566", fill_type="solid")
    for idx in range(1, len(headers) + 1):
        c = ws.cell(row=4, column=idx)
        c.fill = fill
        c.font = Font(color="FFFFFF", bold=True)
        c.alignment = Alignment(horizontal="center")

    for r in filas:
        ws.append([
            r["fecha"],
            r["rif"],
            r["razon_social"],
            r["numero_factura"],
            r["numero_control"],
            r["base_imponible_bs"],
            r["exento_bs"],
            r["alicuota"],
            r["iva_bs"],
            r["total_bs"],
            r["tasa_bcv"],
            r["total_usd"],
        ])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="libro_{tipo.lower()}_iva.xlsx"'},
    )


class RetencionCrearEntrada(BaseModel):
    tipo: str = Field(pattern="^(IVA|ISLR)$")
    factura_gasto_id: int | None = None
    rif_sujeto: str = Field(min_length=4, max_length=40)
    razon_social: str = Field(min_length=2, max_length=180)
    numero_factura_ref: str = Field(default="", max_length=60)
    numero_control_ref: str = Field(default="", max_length=60)
    fecha_emision: date | None = None
    base_imponible_bs: Decimal = Field(gt=Decimal("0"))
    porcentaje_retencion: Decimal = Field(gt=Decimal("0"), le=Decimal("100"))
    concepto: str = Field(default="", max_length=200)


@enrutador.get("/fiscal/retenciones")
def listar_retenciones(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    filas = bd.query(RetencionFiscal).order_by(RetencionFiscal.id.desc()).limit(150).all()
    return [
        {
            "id": r.id,
            "numero_comprobante": r.numero_comprobante,
            "tipo": r.tipo,
            "rif_sujeto": r.rif_sujeto,
            "razon_social": r.razon_social,
            "numero_factura_ref": r.numero_factura_ref,
            "fecha_emision": r.fecha_emision.isoformat(),
            "periodo_fiscal": r.periodo_fiscal,
            "base_imponible_bs": _r2(r.base_imponible_bs),
            "porcentaje_retencion": float(r.porcentaje_retencion),
            "monto_retenido_bs": _r2(r.monto_retenido_bs),
            "monto_retenido_usd": _r2(r.monto_retenido_usd),
            "concepto": r.concepto,
            "estado": r.estado,
        }
        for r in filas
    ]


@enrutador.post("/fiscal/retenciones", status_code=status.HTTP_201_CREATED)
def crear_retencion(
    datos: RetencionCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    fecha_em = datos.fecha_emision or obtener_fecha_hoy()
    periodo = fecha_em.strftime("%Y%m")
    count = bd.query(func.count(RetencionFiscal.id)).filter(RetencionFiscal.periodo_fiscal == periodo).scalar() or 0
    num_comp = f"{periodo}{int(count) + 1:08d}"

    tasa = _tasa_bcv_fecha(bd, fecha_em)
    retenido_bs = _q2(datos.base_imponible_bs * (datos.porcentaje_retencion / Decimal("100")))
    retenido_usd = _q2(retenido_bs / tasa) if tasa > 0 else Decimal("0")

    ret = RetencionFiscal(
        numero_comprobante=num_comp,
        tipo=datos.tipo,
        factura_gasto_id=datos.factura_gasto_id,
        rif_sujeto=datos.rif_sujeto.strip().upper(),
        razon_social=datos.razon_social.strip(),
        numero_factura_ref=datos.numero_factura_ref.strip(),
        numero_control_ref=datos.numero_control_ref.strip(),
        fecha_emision=fecha_em,
        periodo_fiscal=periodo,
        base_imponible_bs=_q2(datos.base_imponible_bs),
        porcentaje_retencion=datos.porcentaje_retencion,
        monto_retenido_bs=retenido_bs,
        monto_retenido_usd=retenido_usd,
        concepto=datos.concepto.strip() or f"Retención {datos.tipo}",
        registrado_por_id=usuario_actual.id,
    )
    bd.add(ret)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "FISCAL",
        "CREAR",
        ret.id,
        datos_nuevos={"comprobante": num_comp, "tipo": ret.tipo, "monto_retenido_bs": float(retenido_bs)},
    )
    bd.commit()
    return {
        "id": ret.id,
        "numero_comprobante": ret.numero_comprobante,
        "tipo": ret.tipo,
        "monto_retenido_bs": _r2(retenido_bs),
        "monto_retenido_usd": _r2(retenido_usd),
    }


@enrutador.get("/fiscal/retenciones/{retencion_id}/pdf")
def descargar_comprobante_retencion_pdf(
    retencion_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    ret = bd.query(RetencionFiscal).filter(RetencionFiscal.id == retencion_id).first()
    if ret is None:
        raise HTTPException(status_code=404, detail="Comprobante de retención no encontrado.")

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua(
        c,
        f"COMPROBANTE DE RETENCIÓN DE {ret.tipo}",
        f"Nro. Comprobante: {ret.numero_comprobante}  |  Fecha: {ret.fecha_emision.isoformat()}  |  Periodo: {ret.periodo_fiscal}",
    )
    c.setFont("Helvetica", 10)
    c.drawString(45, y, f"Sujeto Retenido: {ret.razon_social}")
    c.drawString(45, y - 16, f"RIF Sujeto Retenido: {ret.rif_sujeto}")
    c.drawString(45, y - 32, f"Factura Ref.: {ret.numero_factura_ref or '—'}   Control: {ret.numero_control_ref or '—'}")
    c.drawString(45, y - 48, f"Concepto: {ret.concepto}")

    c.line(45, y - 62, 565, y - 62)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(45, y - 82, f"Base Imponible / Impuesto: Bs. {float(ret.base_imponible_bs):,.2f}")
    c.drawString(45, y - 99, f"Porcentaje de Retención: {float(ret.porcentaje_retencion):.2f}%")
    c.drawString(45, y - 117, f"MONTO RETENIDO: Bs. {float(ret.monto_retenido_bs):,.2f}  (Ref. USD ${float(ret.monto_retenido_usd):,.2f})")

    c.setFont("Helvetica", 9)
    c.drawString(45, y - 180, "_______________________________                    _______________________________")
    c.drawString(45, y - 194, "Firma y Sello Agente de Retención                   Firma y Sello Sujeto Retenido")
    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="retencion_{ret.numero_comprobante}.pdf"'},
    )


class ObligacionCrearEntrada(BaseModel):
    organismo: str = Field(pattern="^(SENIAT|ALCALDIA|PARAFISCAL|PERMISOLOGIA)$")
    tipo_obligacion: str = Field(min_length=2, max_length=120)
    descripcion: str = Field(default="", max_length=255)
    periodo: str = Field(default="", max_length=40)
    fecha_vencimiento: date
    monto_estimado_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))


class PagarObligacionEntrada(BaseModel):
    instrumento_pago_id: int
    monto_pagado_usd: Decimal = Field(gt=Decimal("0"))
    referencia_pago: str = Field(default="", max_length=120)


@enrutador.get("/fiscal/obligaciones")
def listar_obligaciones(
    organismo: str | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("gestion_fiscal", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(ObligacionLegal).order_by(ObligacionLegal.fecha_vencimiento.asc())
    if organismo:
        q = q.filter(ObligacionLegal.organismo == organismo.upper())
    return [
        {
            "id": o.id,
            "organismo": o.organismo,
            "tipo_obligacion": o.tipo_obligacion,
            "descripcion": o.descripcion,
            "periodo": o.periodo,
            "fecha_vencimiento": o.fecha_vencimiento.isoformat(),
            "monto_estimado_usd": _r2(o.monto_estimado_usd),
            "monto_pagado_usd": _r2(o.monto_pagado_usd),
            "estado": o.estado,
            "referencia_pago": o.referencia_pago,
            "fecha_pago": o.fecha_pago.isoformat() if o.fecha_pago else None,
        }
        for o in q.all()
    ]


@enrutador.post("/fiscal/obligaciones", status_code=status.HTTP_201_CREATED)
def crear_obligacion(
    datos: ObligacionCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_fiscal", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ob = ObligacionLegal(
        organismo=datos.organismo,
        tipo_obligacion=datos.tipo_obligacion.strip(),
        descripcion=datos.descripcion.strip(),
        periodo=datos.periodo.strip(),
        fecha_vencimiento=datos.fecha_vencimiento,
        monto_estimado_usd=_q2(datos.monto_estimado_usd),
        estado="PENDIENTE",
    )
    bd.add(ob)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "OBLIGACIONES_LEGALES",
        "CREAR",
        ob.id,
        datos_nuevos={"organismo": ob.organismo, "tipo": ob.tipo_obligacion, "vencimiento": ob.fecha_vencimiento.isoformat()},
    )
    bd.commit()
    return {"id": ob.id, "organismo": ob.organismo, "tipo_obligacion": ob.tipo_obligacion, "estado": ob.estado}


@enrutador.post("/fiscal/obligaciones/{obligacion_id}/pagar")
def pagar_obligacion(
    obligacion_id: int,
    datos: PagarObligacionEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ob = bd.query(ObligacionLegal).filter(ObligacionLegal.id == obligacion_id).first()
    if ob is None:
        raise HTTPException(status_code=404, detail="Obligación legal no encontrada.")
    if ob.estado == "PAGADA":
        raise HTTPException(status_code=400, detail="Esta obligación ya fue pagada.")

    hoy = obtener_fecha_hoy()
    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=datos.monto_pagado_usd,
        fecha_op=hoy,
        categoria=f"Impuesto/Parafiscal · {ob.organismo}",
        origen_tipo="OBLIGACION_LEGAL",
        origen_id=ob.id,
        referencia=datos.referencia_pago or ob.tipo_obligacion,
        nota=f"Pago {ob.organismo} - {ob.tipo_obligacion} ({ob.periodo})",
    )
    ob.estado = "PAGADA"
    ob.monto_pagado_usd = _q2(datos.monto_pagado_usd)
    ob.instrumento_pago_id = datos.instrumento_pago_id
    ob.pago_id = pago.id
    ob.referencia_pago = datos.referencia_pago.strip()
    ob.fecha_pago = hoy

    org_up = (ob.organismo or "").upper()
    cta_ob = "9.1.01" if "SENIAT" in org_up else ("9.1.02" if "ALCALD" in org_up else "7.1.05")
    crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=hoy,
        descripcion=f"Pago Obligación {ob.organismo} - {ob.tipo_obligacion} ({ob.periodo})",
        origen_tipo="OBLIGACION_LEGAL",
        origen_id=ob.id,
        lineas=[
            {"cuenta_codigo": cta_ob, "debe_usd": datos.monto_pagado_usd, "haber_usd": 0, "nota": f"{ob.organismo} {ob.tipo_obligacion}"},
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": datos.monto_pagado_usd, "nota": f"Egreso {ob.organismo}"},
        ],
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "OBLIGACIONES_LEGALES",
        "PAGAR",
        ob.id,
        datos_anteriores={"estado": "PENDIENTE"},
        datos_nuevos={"estado": "PAGADA", "monto_pagado_usd": float(ob.monto_pagado_usd), "pago_id": pago.id},
    )
    bd.commit()
    return {"id": ob.id, "estado": ob.estado, "pago_id": pago.id, "monto_pagado_usd": _r2(ob.monto_pagado_usd)}


# ---------------- 3. Nómina, RRHH y Parafiscales (LOTTT) ----------------


class NominaItemEntrada(BaseModel):
    personal_id: int
    bonos_extras_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    otras_deducciones_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    observacion: str = Field(default="", max_length=255)


class NominaCrearEntrada(BaseModel):
    tipo_periodo: str = Field(default="QUINCENAL", pattern="^(QUINCENAL|MENSUAL)$")
    fecha_inicio: date
    fecha_fin: date
    observaciones: str = Field(default="", max_length=400)
    items: list[NominaItemEntrada] = Field(min_length=1)


class PagarNominaEntrada(BaseModel):
    instrumento_pago_id: int
    referencia_pago: str = Field(default="", max_length=120)


class DiasPendientesEntrada(BaseModel):
    usuario_id: int
    dias: Decimal = Field(..., gt=0, le=60)
    fecha_inicio: date
    fecha_fin: date
    monto_personalizado_usd: Decimal | None = Field(default=None, ge=0)
    observacion: str = Field(default="", max_length=240)


@enrutador.post("/nominas/dias-pendientes", status_code=status.HTTP_201_CREATED)
def crear_dias_pendientes_nomina(
    datos: DiasPendientesEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Crea un registro individual de días pendientes por pagar (estado BORRADOR) para un colaborador."""
    emp = bd.query(Usuario).filter(Usuario.id == datos.usuario_id).first()
    if emp is None:
        raise HTTPException(status_code=404, detail="Colaborador no encontrado.")

    sueldo_base = Decimal(
        getattr(emp, "sueldo_base_usd", None) or getattr(emp, "salario_base_usd", None) or 0
    )
    if datos.monto_personalizado_usd is not None and datos.monto_personalizado_usd > 0:
        monto_usd = _q2(datos.monto_personalizado_usd)
    else:
        if sueldo_base <= 0:
            raise HTTPException(
                status_code=400,
                detail="El colaborador no tiene sueldo base configurado. Indica el monto manual o configura su sueldo en Ficha.",
            )
        monto_usd = _q2((sueldo_base / Decimal("30")) * datos.dias)

    tasa_bcv = _tasa_bcv_fecha(bd, datos.fecha_fin) or Decimal("1.00")
    prefijo = f"NOM-PEND-{datos.fecha_fin.strftime('%Y%m%d')}-{emp.id}"
    codigo = prefijo
    suf = 2
    while bd.query(Nomina).filter(Nomina.codigo == codigo).first() is not None:
        codigo = f"{prefijo}-{suf}"
        suf += 1

    nom = Nomina(
        codigo=codigo,
        tipo_periodo="DIAS_PENDIENTES",
        fecha_inicio=datos.fecha_inicio,
        fecha_fin=datos.fecha_fin,
        tasa_bcv_aplicada=tasa_bcv,
        total_asignaciones_usd=monto_usd,
        total_deducciones_usd=Decimal("0.00"),
        total_neto_usd=monto_usd,
        estado="BORRADOR",
        referencia_pago="",
        creado_por_id=usuario_actual.id,
    )
    bd.add(nom)
    bd.flush()

    obs_final = datos.observacion.strip() or f"{datos.dias} día(s) pendiente(s) ({datos.fecha_inicio} al {datos.fecha_fin})"
    bd.add(
        NominaDetalle(
            nomina_id=nom.id,
            personal_id=emp.id,
            nombre_trabajador=emp.nombre,
            cargo=emp.cargo or emp.rol,
            salario_periodo_usd=monto_usd,
            cestaticket_usd=Decimal("0.00"),
            bonos_extras_usd=Decimal("0.00"),
            ivss_usd=Decimal("0.00"),
            rpe_usd=Decimal("0.00"),
            faov_usd=Decimal("0.00"),
            otras_deducciones_usd=Decimal("0.00"),
            neto_pagar_usd=monto_usd,
            neto_pagar_bs=_q2(monto_usd * tasa_bcv),
            observacion=obs_final,
        )
    )
    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        "CREAR_DIAS_PENDIENTES",
        codigo,
        None,
        {"usuario": emp.nombre, "dias": float(datos.dias), "monto_usd": float(monto_usd)},
    )
    bd.commit()
    return {
        "ok": True,
        "id": nom.id,
        "codigo": nom.codigo,
        "trabajador": emp.nombre,
        "dias": float(datos.dias),
        "total_neto_usd": float(monto_usd),
        "estado": nom.estado,
    }


@enrutador.get("/nominas")
def listar_nominas(
    _usuario: Usuario = Depends(require_permission("gestion_laboral", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    nominas = (
        bd.query(Nomina)
        .options(joinedload(Nomina.detalles))
        .order_by(Nomina.id.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "id": n.id,
            "codigo": n.codigo,
            "tipo_periodo": n.tipo_periodo,
            "fecha_inicio": n.fecha_inicio.isoformat(),
            "fecha_fin": n.fecha_fin.isoformat(),
            "tasa_bcv_aplicada": float(n.tasa_bcv_aplicada),
            "total_asignaciones_usd": _r2(n.total_asignaciones_usd),
            "total_deducciones_usd": _r2(n.total_deducciones_usd),
            "total_neto_usd": _r2(n.total_neto_usd),
            "estado": n.estado,
            "referencia_pago": n.referencia_pago,
            "detalles": [
                {
                    "id": d.id,
                    "personal_id": d.personal_id,
                    "nombre_trabajador": d.nombre_trabajador,
                    "cargo": d.cargo,
                    "salario_periodo_usd": _r2(d.salario_periodo_usd),
                    "cestaticket_usd": _r2(d.cestaticket_usd),
                    "bonos_extras_usd": _r2(d.bonos_extras_usd),
                    "ivss_usd": _r2(d.ivss_usd),
                    "rpe_usd": _r2(d.rpe_usd),
                    "faov_usd": _r2(d.faov_usd),
                    "otras_deducciones_usd": _r2(d.otras_deducciones_usd),
                    "neto_pagar_usd": _r2(d.neto_pagar_usd),
                    "neto_pagar_bs": _r2(d.neto_pagar_bs),
                }
                for d in n.detalles
            ],
        }
        for n in nominas
    ]


@enrutador.post("/nominas", status_code=status.HTTP_201_CREATED)
def crear_nomina(
    datos: NominaCrearEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_laboral", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    factor = Decimal("0.5") if datos.tipo_periodo == "QUINCENAL" else Decimal("1")
    tasa_bcv = _tasa_bcv_fecha(bd, datos.fecha_fin)
    codigo = generar_correlativo(bd, Nomina, Nomina.codigo, "NOM")

    nom = Nomina(
        codigo=codigo,
        tipo_periodo=datos.tipo_periodo,
        fecha_inicio=datos.fecha_inicio,
        fecha_fin=datos.fecha_fin,
        tasa_bcv_aplicada=tasa_bcv,
        estado="BORRADOR",
        observaciones=datos.observaciones.strip(),
        creado_por_id=usuario_actual.id,
    )
    bd.add(nom)
    bd.flush()

    tot_asig = Decimal("0")
    tot_ded = Decimal("0")
    tot_neto = Decimal("0")

    for it in datos.items:
        persona = bd.query(Usuario).filter(Usuario.id == it.personal_id).first()
        if persona is None:
            raise HTTPException(status_code=404, detail=f"Personal ID {it.personal_id} no encontrado.")
        sal_per = _q2(Decimal(persona.salario_base_usd or 0) * factor)
        cesta = _q2(Decimal(persona.bono_alimentacion_usd or 0) * factor)
        bonos = _q2(Decimal(persona.bonos_fijos_usd or 0) * factor + it.bonos_extras_usd)
        asig = sal_per + cesta + bonos

        # Deducciones legales Venezuela (LOTTT) sobre salario base del periodo
        ivss = _q2(sal_per * Decimal("0.04"))
        rpe = _q2(sal_per * Decimal("0.005"))
        faov = _q2(sal_per * Decimal("0.01"))
        ded = ivss + rpe + faov + _q2(it.otras_deducciones_usd)
        neto_usd = max(Decimal("0"), _q2(asig - ded))
        neto_bs = _q2(neto_usd * tasa_bcv)

        bd.add(
            NominaDetalle(
                nomina_id=nom.id,
                personal_id=persona.id,
                nombre_trabajador=persona.nombre,
                cargo=persona.cargo or persona.rol,
                salario_periodo_usd=sal_per,
                cestaticket_usd=cesta,
                bonos_extras_usd=bonos,
                ivss_usd=ivss,
                rpe_usd=rpe,
                faov_usd=faov,
                otras_deducciones_usd=_q2(it.otras_deducciones_usd),
                neto_pagar_usd=neto_usd,
                neto_pagar_bs=neto_bs,
                observacion=it.observacion.strip(),
            )
        )
        tot_asig += asig
        tot_ded += ded
        tot_neto += neto_usd

    nom.total_asignaciones_usd = _q2(tot_asig)
    nom.total_deducciones_usd = _q2(tot_ded)
    nom.total_neto_usd = _q2(tot_neto)

    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        "CREAR",
        nom.id,
        datos_nuevos={"codigo": codigo, "total_neto_usd": float(tot_neto)},
    )
    bd.commit()
    return {
        "id": nom.id,
        "codigo": nom.codigo,
        "total_asignaciones_usd": _r2(tot_asig),
        "total_deducciones_usd": _r2(tot_ded),
        "total_neto_usd": _r2(tot_neto),
        "estado": nom.estado,
    }


@enrutador.post("/nominas/{nomina_id}/pagar")
def pagar_nomina(
    nomina_id: int,
    datos: PagarNominaEntrada,
    usuario_actual: Usuario = Depends(require_permission("gestion_laboral", modo="editar")),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    nom = bd.query(Nomina).filter(Nomina.id == nomina_id).first()
    if nom is None:
        raise HTTPException(status_code=404, detail="Nómina no encontrada.")
    if nom.estado == "PAGADA":
        raise HTTPException(status_code=400, detail="Esta nómina ya fue pagada.")

    pago = _descontar_en_tesoreria(
        bd=bd,
        usuario=usuario_actual,
        instrumento_id=datos.instrumento_pago_id,
        monto_usd=nom.total_neto_usd,
        fecha_op=obtener_fecha_hoy(),
        categoria="Nómina y Personal",
        origen_tipo="NOMINA",
        origen_id=nom.id,
        referencia=datos.referencia_pago or nom.codigo,
        nota=f"Pago Nómina {nom.codigo} ({nom.fecha_inicio} al {nom.fecha_fin})",
    )
    nom.estado = "PAGADA"
    nom.instrumento_pago_id = datos.instrumento_pago_id
    nom.pago_id = pago.id
    nom.referencia_pago = datos.referencia_pago.strip()

    # Contabilizar nómina desglosada por cuenta 7.1.01–7.1.04
    detalles_nom = (
        bd.query(NominaDetalle)
        .options(joinedload(NominaDetalle.personal))
        .filter(NominaDetalle.nomina_id == nom.id)
        .all()
    )
    grupos_nom: dict[str, Decimal] = {}
    for det in detalles_nom:
        rol = (det.personal.rol if det.personal else "").upper()
        cargo = (det.cargo or (det.personal.nombre if det.personal else "")).upper()
        if rol in ("ENCARGADO_TIENDA", "LIDER") or "ENCARGADO" in cargo:
            cta_n = "7.1.01"
        elif rol == "ADMINISTRACION" or "ADMINISTRAD" in cargo:
            cta_n = "7.1.02"
        elif rol in ("DIRECCION", "DIRECTOR") or any(k in cargo for k in ("DIRECTOR", "SOCIO", "ACCIONISTA")):
            cta_n = "7.1.03"
        else:
            cta_n = "7.1.04"
        grupos_nom[cta_n] = grupos_nom.get(cta_n, Decimal("0")) + Decimal(det.neto_pagar_usd or 0)

    if grupos_nom and nom.total_neto_usd > 0:
        lineas_nom = [
            {"cuenta_codigo": cta_c, "debe_usd": m_c, "haber_usd": 0, "nota": f"Nómina {nom.codigo} ({cta_c})"}
            for cta_c, m_c in sorted(grupos_nom.items())
            if m_c > 0
        ]
        lineas_nom.append(
            {"cuenta_codigo": "1.1.01", "debe_usd": 0, "haber_usd": nom.total_neto_usd, "nota": f"Pago Nómina {nom.codigo}"}
        )
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=obtener_fecha_hoy(),
            descripcion=f"Pago Nómina {nom.codigo} ({nom.fecha_inicio} al {nom.fecha_fin}) {nom.observaciones[:60]}",
            origen_tipo="NOMINA",
            origen_id=nom.id,
            lineas=lineas_nom,
        )

    registrar_auditoria(
        bd,
        usuario_actual,
        "NOMINA",
        "PAGAR",
        nom.id,
        datos_anteriores={"estado": "BORRADOR"},
        datos_nuevos={"estado": "PAGADA", "pago_id": pago.id, "total_neto_usd": float(nom.total_neto_usd)},
    )
    bd.commit()
    return {"id": nom.id, "codigo": nom.codigo, "estado": nom.estado, "pago_id": pago.id}


_MESES_ES_NOM: dict[int, str] = {
    1: "Enero",
    2: "Febrero",
    3: "Marzo",
    4: "Abril",
    5: "Mayo",
    6: "Junio",
    7: "Julio",
    8: "Agosto",
    9: "Septiembre",
    10: "Octubre",
    11: "Noviembre",
    12: "Diciembre",
}


def _parsear_quincena(quincena: str | None, fecha_ref: date) -> tuple[str, date, date, str]:
    """Devuelve (codigo_quincena, fecha_inicio, fecha_fin, etiqueta_legible).
    Acepta YYYY-MM-Q1 / YYYY-MM-Q2 o la deduce desde fecha_ref.
    """
    q_raw = (quincena or "").strip().upper()
    if q_raw:
        partes = q_raw.split("-")
        if len(partes) == 3 and partes[2] in ("Q1", "Q2"):
            try:
                anio = int(partes[0])
                mes = int(partes[1])
                q_num = partes[2]
                ultimo_dia = calendar.monthrange(anio, mes)[1]
                if q_num == "Q1":
                    f_ini, f_fin = date(anio, mes, 1), date(anio, mes, 15)
                    pref = "1ra Quincena"
                else:
                    f_ini, f_fin = date(anio, mes, 16), date(anio, mes, ultimo_dia)
                    pref = "2da Quincena"
                cod = f"{anio:04d}-{mes:02d}-{q_num}"
                return cod, f_ini, f_fin, f"{pref} de {_MESES_ES_NOM.get(mes, str(mes))} {anio}"
            except Exception:
                pass
        raise HTTPException(
            status_code=400,
            detail="Formato de quincena inválido. Usa YYYY-MM-Q1 o YYYY-MM-Q2 (ej. 2026-12-Q1).",
        )

    ultimo_dia = calendar.monthrange(fecha_ref.year, fecha_ref.month)[1]
    if fecha_ref.day <= 15:
        f_ini, f_fin = fecha_ref.replace(day=1), fecha_ref.replace(day=15)
        q_num, pref = "Q1", "1ra Quincena"
    else:
        f_ini, f_fin = fecha_ref.replace(day=16), fecha_ref.replace(day=ultimo_dia)
        q_num, pref = "Q2", "2da Quincena"
    cod = f"{fecha_ref.year:04d}-{fecha_ref.month:02d}-{q_num}"
    return cod, f_ini, f_fin, f"{pref} de {_MESES_ES_NOM.get(fecha_ref.month, str(fecha_ref.month))} {fecha_ref.year}"


def _calcular_estado_quincena_usuario(
    bd: Session,
    emp: Usuario,
    quincena: str | None = None,
    fecha_ref: date | None = None,
    *,
    dias_laborados_prorrateo: Decimal | None = None,
    dias_extras: Decimal = Decimal("0"),
    factor_dia_extra: Decimal = Decimal("1.00"),
    horas_extras: Decimal = Decimal("0"),
    factor_hora_extra: Decimal = Decimal("1.50"),
    dias_no_trabajados: Decimal = Decimal("0"),
    descuento_adelantos_usd: Decimal = Decimal("0"),
) -> dict[str, Any]:
    hoy = fecha_ref or obtener_fecha_hoy()
    q_cod, f_ini, f_fin, q_label = _parsear_quincena(quincena, hoy)
    sal = _q2(emp.salario_base_usd or 0)
    bono = _q2(Decimal(emp.bono_alimentacion_usd or 0) + Decimal(emp.bonos_fijos_usd or 0))
    horas_jornada = _q2(getattr(emp, "horas_jornada_diaria", None) or Decimal("8.00"))

    detalles_q = (
        bd.query(NominaDetalle)
        .join(Nomina, NominaDetalle.nomina_id == Nomina.id)
        .options(joinedload(NominaDetalle.nomina), joinedload(NominaDetalle.novedad))
        .filter(
            NominaDetalle.personal_id == emp.id,
            Nomina.estado == "PAGADA",
            Nomina.fecha_inicio == f_ini,
            Nomina.fecha_fin == f_fin,
        )
        .order_by(NominaDetalle.id.asc())
        .all()
    )

    total_pagado = Decimal("0.00")
    pagos_previos: list[dict[str, Any]] = []
    ultima_novedad: NominaNovedadQuincena | None = None
    for d in detalles_q:
        bruto_d = _q2(
            Decimal(d.salario_periodo_usd or 0)
            + Decimal(d.cestaticket_usd or 0)
            + Decimal(d.bonos_extras_usd or 0)
        )
        total_pagado += bruto_d
        if d.novedad is not None:
            ultima_novedad = d.novedad
        pagos_previos.append(
            {
                "nomina_id": d.nomina_id,
                "detalle_id": d.id,
                "codigo": d.nomina.codigo if d.nomina else f"NOM-{d.nomina_id:04d}",
                "monto_bruto_usd": _r2(bruto_d),
                "descuento_deuda_usd": _r2(d.otras_deducciones_usd),
                "neto_pagar_usd": _r2(d.neto_pagar_usd),
                "referencia_pago": d.nomina.referencia_pago if d.nomina else "",
                "comprobante_pdf_url": f"/api/admin/nominas/{d.nomina_id}/recibo/{d.id}/pdf",
            }
        )

    total_pagado = _q2(total_pagado)

    # Si no se pasan parámetros de novedad en vivo y ya existe una novedad guardada para la quincena, respetarla para el bloqueo
    hay_override = (
        dias_laborados_prorrateo is not None
        or dias_extras > Decimal("0")
        or horas_extras > Decimal("0")
        or dias_no_trabajados > Decimal("0")
    )
    if not hay_override and ultima_novedad is not None:
        dias_lab_eff: Decimal | None = Decimal(ultima_novedad.dias_laborados_prorrateo)
        d_ext_eff = Decimal(ultima_novedad.dias_extras)
        f_de_eff = Decimal(ultima_novedad.factor_dia_extra)
        h_ext_eff = Decimal(ultima_novedad.horas_extras)
        f_he_eff = Decimal(ultima_novedad.factor_hora_extra)
        d_nt_eff = Decimal(ultima_novedad.dias_no_trabajados)
    else:
        dias_lab_eff = dias_laborados_prorrateo
        d_ext_eff = dias_extras
        f_de_eff = factor_dia_extra
        h_ext_eff = horas_extras
        f_he_eff = factor_hora_extra
        d_nt_eff = dias_no_trabajados

    calc = calcular_nomina_quincena(
        sueldo_base_mensual=sal,
        bonos_mensuales=bono,
        fecha_inicio_q=f_ini,
        fecha_fin_q=f_fin,
        horas_jornada_diaria=horas_jornada,
        fecha_ingreso=getattr(emp, "fecha_ingreso", None),
        fecha_egreso=getattr(emp, "fecha_egreso", None),
        dias_laborados_prorrateo=dias_lab_eff,
        dias_extras=d_ext_eff,
        factor_dia_extra=f_de_eff,
        horas_extras=h_ext_eff,
        factor_hora_extra=f_he_eff,
        dias_no_trabajados=d_nt_eff,
        descuento_adelantos_usd=descuento_adelantos_usd,
        total_pagado_quincena_usd=total_pagado,
    )

    deudas_u = (
        bd.query(PrestamoPersonal)
        .filter(
            PrestamoPersonal.usuario_id == emp.id,
            PrestamoPersonal.estado == "PENDIENTE",
            PrestamoPersonal.saldo_pendiente_usd > Decimal("0"),
        )
        .all()
    )
    adelantos_pendientes = _q2(sum((Decimal(x.saldo_pendiente_usd or 0) for x in deudas_u), Decimal("0")))

    # Ingresos adicionales generados en la quincena (Preparaciones $1, Servicios Técnicos 50% y Comisiones de Ventas)
    from app.modelos import TipoArticulo
    from app.modelos_finanzas import EstadoVenta, OrigenVenta, Venta, VentaDetalle
    from app.modelos_taller import (
        CasoPostventa,
        EstadoCasoPostventa,
        Preparacion,
        PreparacionComponente,
        TipoCasoPostventa,
    )
    from app.servicios.nomina_calculo import obtener_porcentaje_comision_empleado

    preps_q = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
        .filter(
            Preparacion.tecnico_id == emp.id,
            Preparacion.fecha >= f_ini,
            Preparacion.fecha <= f_fin,
            Preparacion.anulada.is_(False),
            or_(
                Preparacion.tipo != "ESPECIAL",
                Preparacion.aprobada_especial.is_(None),
                Preparacion.aprobada_especial.is_(True),
            ),
        )
        .order_by(Preparacion.fecha.desc(), Preparacion.id.desc())
        .all()
    )
    pago_preps_q = _q2(sum((Decimal(p.pago_tecnico_usd or 0) for p in preps_q), Decimal("0")))
    detalle_preps_q = [
        {
            "id": p.id,
            "fecha": p.fecha.isoformat(),
            "serial": p.equipo.serial if p.equipo else None,
            "modelo": p.equipo.modelo if p.equipo else "",
            "resultado": p.resultado,
            "pago_tecnico_usd": _r2(Decimal(p.pago_tecnico_usd or 0)),
            "nota": p.nota or "",
            "componentes": [
                {
                    "nombre": pc.articulo.nombre if pc.articulo else f"Artículo #{pc.articulo_id}",
                    "cantidad": pc.cantidad,
                }
                for pc in (p.componentes or [])
            ],
        }
        for p in preps_q
    ]

    estados_st_ok = {
        EstadoCasoPostventa.TERMINADO.value,
        EstadoCasoPostventa.LISTO_PARA_ENTREGAR.value,
        EstadoCasoPostventa.ENTREGADO.value,
    }
    casos_st_q = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.presupuestos))
        .filter(
            CasoPostventa.tecnico_id == emp.id,
            CasoPostventa.tipo == TipoCasoPostventa.SERVICIO.value,
            CasoPostventa.estado.in_(estados_st_ok),
        )
        .all()
    )
    com_st_q = Decimal("0.00")
    cant_st_q = 0
    for c_st in casos_st_q:
        if getattr(c_st, "venta_id", None) is not None:
            continue
        f_ing_st = c_st.fecha_ingreso.date() if hasattr(c_st.fecha_ingreso, "date") else c_st.fecha_ingreso
        if f_ing_st is None or f_ing_st < f_ini or f_ing_st > f_fin:
            continue
        pres_ok = next((pr for pr in c_st.presupuestos if pr.aprobado_cliente is True), None)
        if pres_ok is None:
            continue
        com_st_q += _q2(Decimal(pres_ok.mano_obra_usd or 0) * Decimal("0.50"))
        cant_st_q += 1

    ventas_st_q = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles).joinedload(VentaDetalle.articulo))
        .filter(
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
            Venta.tecnico_id == emp.id,
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
        )
        .all()
    )
    for v_st in ventas_st_q:
        for det in v_st.detalles:
            if det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value:
                sub_p = Decimal(det.precio_promo_usd or 0) * Decimal(det.cantidad or 1)
                com_st_q += _q2(sub_p * Decimal("0.50"))
                cant_st_q += 1
    com_st_q = _q2(com_st_q)

    ventas_asesor_q = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles).joinedload(VentaDetalle.articulo))
        .filter(
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
            Venta.asesor_id == emp.id,
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
        )
        .all()
    )
    com_ventas_q = Decimal("0.00")
    cant_ventas_q = 0
    for v_as in ventas_asesor_q:
        if not v_as.detalles:
            base_p = Decimal(v_as.total_promo_usd or 0)
        else:
            base_p = Decimal("0.00")
            for det in v_as.detalles:
                es_srv = det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value
                if not es_srv:
                    base_p += Decimal(det.precio_promo_usd or 0) * Decimal(det.cantidad or 1)
        if base_p <= 0:
            continue
        orig = (getattr(v_as, "origen_venta", OrigenVenta.PASILLO.value) or OrigenVenta.PASILLO.value).upper()
        pct = obtener_porcentaje_comision_empleado(emp, orig)
        com_ventas_q += _q2(base_p * pct / Decimal("100"))
        cant_ventas_q += 1
    com_ventas_q = _q2(com_ventas_q)

    total_adicional_q = _q2(pago_preps_q + com_st_q + com_ventas_q)
    faltante_sueldo_dec = _q2(Decimal(str(calc["faltante_sueldo"])))
    total_sueldo_mas_generado = _q2(faltante_sueldo_dec + total_adicional_q)

    return {
        "usuario_id": emp.id,
        "nombre": emp.nombre,
        "cedula": emp.cedula or "",
        "cargo": emp.cargo or emp.rol,
        "rol": emp.rol,
        "fecha_ingreso": emp.fecha_ingreso.isoformat() if emp.fecha_ingreso else None,
        "fecha_egreso": emp.fecha_egreso.isoformat() if getattr(emp, "fecha_egreso", None) else None,
        "horas_jornada_diaria": float(horas_jornada),
        "quincena": q_cod,
        "etiqueta_quincena": q_label,
        "fecha_inicio": f_ini.isoformat(),
        "fecha_fin": f_fin.isoformat(),
        "sueldo_base_mensual": calc["sueldo_base_mensual"],
        "bono_mensual": calc["bono_mensual"],
        "salario_diario_usd": calc["salario_diario_usd"],
        "salario_hora_usd": calc["salario_hora_usd"],
        "sueldo_quincenal_asignado": calc["sueldo_bruto_quincena_usd"],
        "total_pagado_quincena": calc["total_pagado_quincena_usd"],
        "faltante_sueldo": calc["faltante_sueldo"],
        "adelantos_pendientes": _r2(adelantos_pendientes),
        "quincena_pagada_completa": calc["quincena_pagada_completa"],
        "calculo": calc,
        "pagos_previos": pagos_previos,
        "ingresos_adicionales": {
            "cantidad_preparaciones": len(preps_q),
            "pago_preparaciones_usd": _r2(pago_preps_q),
            "cantidad_servicios_tecnicos": cant_st_q,
            "comision_servicios_tecnicos_usd": _r2(com_st_q),
            "cantidad_ventas": cant_ventas_q,
            "comision_ventas_usd": _r2(com_ventas_q),
            "total_generado_adicional_usd": _r2(total_adicional_q),
            "total_sueldo_mas_generado_usd": _r2(total_sueldo_mas_generado),
            "detalle_preparaciones": detalle_preps_q,
        },
    }


@enrutador.get("/nominas/estado-quincena")
def obtener_estado_quincena_empleado(
    usuario_id: int = Query(..., gt=0),
    quincena: str | None = Query(default=None),
    dias_laborados_prorrateo: Decimal | None = Query(default=None, ge=Decimal("0")),
    dias_extras: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    factor_dia_extra: Decimal = Query(default=Decimal("1.00"), ge=Decimal("0")),
    horas_extras: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    factor_hora_extra: Decimal = Query(default=Decimal("1.50"), ge=Decimal("0")),
    dias_no_trabajados: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    descuento_adelantos_usd: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    emp = bd.query(Usuario).filter(Usuario.id == usuario_id).first()
    if emp is None:
        raise HTTPException(status_code=404, detail="Colaborador no encontrado.")
    return _calcular_estado_quincena_usuario(
        bd,
        emp,
        quincena=quincena,
        dias_laborados_prorrateo=dias_laborados_prorrateo,
        dias_extras=dias_extras,
        factor_dia_extra=factor_dia_extra,
        horas_extras=horas_extras,
        factor_hora_extra=factor_hora_extra,
        dias_no_trabajados=dias_no_trabajados,
        descuento_adelantos_usd=descuento_adelantos_usd,
    )


@enrutador.get("/nominas/deudas-empleados")
def listar_deudas_y_adelantos_empleados(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Relación completa de adelantos y préstamos otorgados, descontados y saldo pendiente por colaborador."""
    usuarios = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )
    todos_pp = (
        bd.query(PrestamoPersonal)
        .filter(PrestamoPersonal.estado != "ANULADO")
        .order_by(PrestamoPersonal.id.desc())
        .all()
    )
    pp_por_uid: dict[int, list[PrestamoPersonal]] = {}
    for pp in todos_pp:
        pp_por_uid.setdefault(pp.usuario_id, []).append(pp)

    salida: list[dict[str, Any]] = []
    for u in usuarios:
        propias = pp_por_uid.get(u.id, [])
        total_otorgado = _q2(sum((Decimal(p.monto_original_usd or 0) for p in propias), Decimal("0")))
        saldo_pend = _q2(
            sum(
                (Decimal(p.saldo_pendiente_usd or 0) for p in propias if p.estado == "PENDIENTE"),
                Decimal("0"),
            )
        )
        total_descontado = max(Decimal("0.00"), _q2(total_otorgado - saldo_pend))
        salida.append(
            {
                "usuario_id": u.id,
                "nombre": u.nombre,
                "cedula": u.cedula or "",
                "cargo": u.cargo or u.rol,
                "sucursal": u.sucursal.nombre if u.sucursal else "General",
                "total_adelantos_otorgados_usd": _r2(total_otorgado),
                "total_descontado_usd": _r2(total_descontado),
                "saldo_pendiente_usd": _r2(saldo_pend),
                "historial": [
                    {
                        "id": p.id,
                        "fecha": p.fecha.isoformat(),
                        "tipo": p.tipo,
                        "referencia": p.referencia or f"PP-{p.id}",
                        "monto_original_usd": _r2(p.monto_original_usd),
                        "descontado_usd": _r2(
                            max(
                                Decimal("0"),
                                Decimal(p.monto_original_usd or 0)
                                - (Decimal(p.saldo_pendiente_usd or 0) if p.estado == "PENDIENTE" else Decimal("0")),
                            )
                        ),
                        "saldo_pendiente_usd": _r2(p.saldo_pendiente_usd if p.estado == "PENDIENTE" else Decimal("0")),
                        "estado": p.estado,
                        "nota": p.nota or "",
                        "pago_id": p.pago_id,
                        "comprobante_pdf_url": f"/api/admin/nominas/prestamos/{p.id}/comprobante-pdf",
                    }
                    for p in propias
                ],
            }
        )
    salida.sort(key=lambda x: (-x["saldo_pendiente_usd"], -x["total_adelantos_otorgados_usd"], x["nombre"]))
    return salida


class NominaPagoRapidoEntrada(BaseModel):
    usuario_id: int
    tipo_pago: Literal["QUINCENA", "ADELANTO", "ADELANTO_SUELDO", "PRESTAMO"] = "QUINCENA"
    quincena: str | None = Field(default=None, max_length=20)
    monto_usd: Decimal | None = Field(default=None, gt=Decimal("0"))
    descuento_deuda_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    dias_laborados_prorrateo: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("31"))
    dias_extras: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    factor_dia_extra: Decimal = Field(default=Decimal("1.00"), ge=Decimal("0"))
    horas_extras: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    factor_hora_extra: Decimal = Field(default=Decimal("1.50"), ge=Decimal("0"))
    dias_no_trabajados: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    detalle_novedades: str = Field(default="", max_length=600)
    instrumento_id: int
    referencia_pago: str = Field(default="", max_length=120)
    fecha_pago: date | None = None
    notas: str = Field(default="", max_length=500)


@enrutador.get("/nominas/personal-rapido")
def listar_personal_pago_rapido(
    q: str | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    """Lista colaboradores activos (buscable por nombre o cédula) con quincena sugerida y deudas abiertas."""
    usuarios = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.activo.is_(True))
        .order_by(Usuario.nombre.asc())
        .all()
    )
    deudas_abiertas = (
        bd.query(PrestamoPersonal)
        .filter(
            PrestamoPersonal.estado == "PENDIENTE",
            PrestamoPersonal.saldo_pendiente_usd > Decimal("0"),
        )
        .order_by(PrestamoPersonal.id.asc())
        .all()
    )
    deudas_por_uid: dict[int, list[PrestamoPersonal]] = {}
    for d in deudas_abiertas:
        deudas_por_uid.setdefault(d.usuario_id, []).append(d)

    filtro = (q or "").strip().lower()
    salida: list[dict[str, Any]] = []
    for u in usuarios:
        ced = (u.cedula or "").strip()
        if filtro and filtro not in (u.nombre or "").lower() and filtro not in ced.lower():
            continue
        sal = Decimal(u.salario_base_usd or 0)
        alim = Decimal(u.bono_alimentacion_usd or 0)
        fijos = Decimal(u.bonos_fijos_usd or 0)
        quincena_sug = _q2((sal + alim + fijos) / Decimal("2"))
        deudas_u = deudas_por_uid.get(u.id, [])
        saldo_deudas = _q2(sum((Decimal(d.saldo_pendiente_usd or 0) for d in deudas_u), Decimal("0")))
        salida.append(
            {
                "usuario_id": u.id,
                "nombre": u.nombre,
                "cedula": ced,
                "rol": u.rol,
                "cargo": u.cargo or u.rol,
                "sucursal": u.sucursal.nombre if u.sucursal else "General",
                "fecha_ingreso": u.fecha_ingreso.isoformat() if u.fecha_ingreso else None,
                "fecha_egreso": u.fecha_egreso.isoformat() if getattr(u, "fecha_egreso", None) else None,
                "horas_jornada_diaria": float(getattr(u, "horas_jornada_diaria", None) or Decimal("8.00")),
                "salario_base_usd": _r2(sal),
                "sueldo_base_usd": _r2(sal),
                "comision_pasillo_pct": float(getattr(u, "comision_pasillo_pct", 0) or 0),
                "comision_leads_pct": float(getattr(u, "comision_leads_pct", 0) or 0),
                "bonos_mensuales_usd": _r2(alim + fijos),
                "quincena_sugerida_usd": _r2(quincena_sug),
                "saldo_prestamos_adelantos_usd": _r2(saldo_deudas),
                "deudas_pendientes": [
                    {
                        "id": d.id,
                        "tipo": d.tipo,
                        "fecha": d.fecha.isoformat(),
                        "monto_original_usd": _r2(d.monto_original_usd),
                        "saldo_pendiente_usd": _r2(d.saldo_pendiente_usd),
                        "nota": d.nota,
                    }
                    for d in deudas_u
                ],
            }
        )
    return salida


@enrutador.post("/nominas/pago-rapido", status_code=status.HTTP_201_CREATED)
def registrar_pago_rapido_nomina(
    datos: NominaPagoRapidoEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Pago rápido de Nómina Quincenal (con descuento total/parcial FIFO), Adelanto o Préstamo al Personal."""
    emp = (
        bd.query(Usuario)
        .filter(Usuario.id == datos.usuario_id, Usuario.activo.is_(True))
        .first()
    )
    if emp is None:
        raise HTTPException(status_code=404, detail="Colaborador no encontrado o inactivo.")

    from app.servicios.tesoreria_guard import exigir_instrumento_liquido

    inst = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.id == datos.instrumento_id)
        .first()
    )
    exigir_instrumento_liquido(inst, "pago rápido de nómina o préstamo al personal")

    tipo_norm = "ADELANTO" if datos.tipo_pago == "ADELANTO_SUELDO" else datos.tipo_pago
    fecha_op = datos.fecha_pago or obtener_fecha_hoy()
    q_cod, f_ini_q, f_fin_q, q_label = _parsear_quincena(datos.quincena, fecha_op)
    estado_q = _calcular_estado_quincena_usuario(
        bd,
        emp,
        quincena=q_cod,
        fecha_ref=fecha_op,
        dias_laborados_prorrateo=datos.dias_laborados_prorrateo,
        dias_extras=datos.dias_extras,
        factor_dia_extra=datos.factor_dia_extra,
        horas_extras=datos.horas_extras,
        factor_hora_extra=datos.factor_hora_extra,
        dias_no_trabajados=datos.dias_no_trabajados,
        descuento_adelantos_usd=datos.descuento_deuda_usd,
    )
    calc_q = estado_q["calculo"]
    faltante_q = _q2(Decimal(str(estado_q["faltante_sueldo"])))

    if tipo_norm == "QUINCENA" and estado_q["quincena_pagada_completa"]:
        raise HTTPException(
            status_code=400,
            detail=(
                f"La quincena {q_label} ({q_cod}) ya está pagada al 100% para {emp.nombre}. "
                "Registra un ADELANTO_SUELDO o selecciona la siguiente quincena."
            ),
        )

    if datos.monto_usd is not None:
        monto_bruto = _q2(datos.monto_usd)
    elif tipo_norm == "QUINCENA":
        if faltante_q > Decimal("0"):
            monto_bruto = faltante_q
        else:
            raise HTTPException(
                status_code=400,
                detail="El neto calculado de la quincena es $0.00; indica el monto a pagar o revisa las novedades.",
            )
    else:
        et_req = "préstamo al personal" if tipo_norm == "PRESTAMO" else "adelanto de sueldo"
        raise HTTPException(status_code=400, detail=f"Indica el monto en USD del {et_req}.")

    descuento_usd = Decimal("0.00")
    deudas_emp: list[PrestamoPersonal] = []
    if tipo_norm == "QUINCENA" and datos.descuento_deuda_usd > Decimal("0"):
        descuento_usd = _q2(datos.descuento_deuda_usd)
        if descuento_usd > monto_bruto:
            raise HTTPException(
                status_code=400,
                detail=f"El descuento (${descuento_usd:.2f}) no puede superar el monto de la quincena (${monto_bruto:.2f}).",
            )
        deudas_emp = (
            bd.query(PrestamoPersonal)
            .filter(
                PrestamoPersonal.usuario_id == emp.id,
                PrestamoPersonal.estado == "PENDIENTE",
                PrestamoPersonal.saldo_pendiente_usd > Decimal("0"),
            )
            .order_by(PrestamoPersonal.id.asc())
            .all()
        )
        saldo_deuda_total = _q2(sum((Decimal(d.saldo_pendiente_usd or 0) for d in deudas_emp), Decimal("0")))
        if descuento_usd > saldo_deuda_total:
            raise HTTPException(
                status_code=400,
                detail=f"El descuento (${descuento_usd:.2f}) excede la deuda pendiente del colaborador (${saldo_deuda_total:.2f}).",
            )

    neto_desembolsar = _q2(monto_bruto - descuento_usd)
    tasa_row = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_op)
        .order_by(TasaDiaria.fecha.desc())
        .first()
    )
    tasa = Decimal(tasa_row.tasa_bcv) if tasa_row and tasa_row.tasa_bcv else Decimal("1")
    monto_orig = _q2(neto_desembolsar * tasa) if inst.moneda == MonedaInstrumento.BS.value else neto_desembolsar

    prefijo = "PRE" if tipo_norm == "PRESTAMO" else ("ADL" if tipo_norm == "ADELANTO" else "QNC")
    etiqueta = (
        "Préstamo al personal"
        if tipo_norm == "PRESTAMO"
        else ("Adelanto de sueldo" if tipo_norm == "ADELANTO" else "Pago quincenal")
    )
    ref = datos.referencia_pago.strip() or f"{prefijo}-{fecha_op.strftime('%Y%m%d')}-{emp.id}"

    pago_id: int | None = None
    if neto_desembolsar > Decimal("0"):
        pago = Pago(
            instrumento_id=inst.id,
            fecha=fecha_op,
            tipo_movimiento=TipoMovimientoPago.EGRESO.value,
            tipo_documento=TipoDocumentoPago.GASTO.value,
            monto_moneda_origen=monto_orig,
            moneda=inst.moneda,
            tasa_bcv_dia=tasa,
            tasa_usdt_dia=tasa,
            usd_nominal=neto_desembolsar,
            usd_real=neto_desembolsar,
            cubre_promo_usd=neto_desembolsar,
            referencia=ref,
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            anulado=False,
            categoria=etiqueta,
            origen_tipo="NOMINA",
            nota=f"{etiqueta} · {emp.nombre} ({emp.cedula or 'S/C'}) · {datos.notas.strip()}".strip(" ·"),
        )
        bd.add(pago)
        bd.flush()
        pago_id = pago.id

    nomina_id: int | None = None
    detalle_id: int | None = None
    prestamo_personal_id: int | None = None
    nuevo_saldo_deuda = Decimal("0.00")

    if tipo_norm == "QUINCENA":
        if descuento_usd > Decimal("0"):
            restante = descuento_usd
            for d in deudas_emp:
                if restante <= Decimal("0"):
                    break
                saldo_d = Decimal(d.saldo_pendiente_usd or 0)
                aplicar = min(saldo_d, restante)
                nuevo_s = _q2(saldo_d - aplicar)
                d.saldo_pendiente_usd = nuevo_s
                if nuevo_s <= Decimal("0"):
                    d.estado = "PAGADO"
                restante = _q2(restante - aplicar)
            nuevo_saldo_deuda = _q2(sum((Decimal(d.saldo_pendiente_usd or 0) for d in deudas_emp), Decimal("0")))

        codigo_nom = generar_correlativo(bd, Nomina, Nomina.codigo, "NOM")
        nom = Nomina(
            codigo=codigo_nom,
            tipo_periodo="QUINCENAL",
            fecha_inicio=f_ini_q,
            fecha_fin=f_fin_q,
            tasa_bcv_aplicada=tasa,
            estado="PAGADA",
            total_asignaciones_usd=monto_bruto,
            total_deducciones_usd=descuento_usd,
            total_neto_usd=neto_desembolsar,
            instrumento_pago_id=inst.id,
            pago_id=pago_id,
            referencia_pago=ref,
            observaciones=f"Pago rápido quincenal · {emp.nombre}" + (f" · {datos.notas.strip()}" if datos.notas.strip() else ""),
            creado_por_id=usuario_actual.id,
        )
        bd.add(nom)
        bd.flush()
        det = NominaDetalle(
            nomina_id=nom.id,
            personal_id=emp.id,
            nombre_trabajador=emp.nombre,
            cargo=emp.cargo or emp.rol,
            salario_periodo_usd=monto_bruto,
            cestaticket_usd=Decimal("0"),
            bonos_extras_usd=Decimal("0"),
            ivss_usd=Decimal("0"),
            rpe_usd=Decimal("0"),
            faov_usd=Decimal("0"),
            otras_deducciones_usd=descuento_usd,
            neto_pagar_usd=neto_desembolsar,
            neto_pagar_bs=_q2(neto_desembolsar * tasa),
            observacion=datos.notas.strip()[:255],
        )
        bd.add(det)
        bd.flush()
        bd.add(
            NominaNovedadQuincena(
                nomina_detalle_id=det.id,
                usuario_id=emp.id,
                quincena=q_cod,
                dias_base_quincena=int(calc_q["dias_base_quincena"]),
                dias_laborados_prorrateo=_q2(Decimal(str(calc_q["dias_laborados_prorrateo"]))),
                prorrateo_motivo=str(calc_q["prorrateo_motivo"] or ""),
                dias_extras=_q2(Decimal(str(calc_q["dias_extras"]))),
                factor_dia_extra=_q2(Decimal(str(calc_q["factor_dia_extra"]))),
                horas_extras=_q2(Decimal(str(calc_q["horas_extras"]))),
                factor_hora_extra=_q2(Decimal(str(calc_q["factor_hora_extra"]))),
                dias_no_trabajados=_q2(Decimal(str(calc_q["dias_no_trabajados"]))),
                monto_prorrateado_usd=_q2(Decimal(str(calc_q["monto_prorrateado_usd"]))),
                monto_dias_extras_usd=_q2(Decimal(str(calc_q["monto_dias_extras_usd"]))),
                monto_horas_extras_usd=_q2(Decimal(str(calc_q["monto_horas_extras_usd"]))),
                monto_descuento_faltas_usd=_q2(Decimal(str(calc_q["monto_descuento_faltas_usd"]))),
                monto_descuento_adelantos_usd=descuento_usd,
                sueldo_neto_quincena_usd=neto_desembolsar,
                detalle_novedades=(datos.detalle_novedades or datos.notas or "").strip(),
            )
        )
        nomina_id = nom.id
        detalle_id = det.id

        rol_u = (emp.rol or "").upper()
        cta_nom = (
            "7.1.01"
            if rol_u in ("ENCARGADO_TIENDA", "LIDER")
            else ("7.1.02" if rol_u == "ADMINISTRACION" else ("7.1.03" if rol_u in ("DIRECCION", "DIRECTOR") else "7.1.04"))
        )
        lineas_asiento: list[dict[str, Any]] = [
            {"cuenta_codigo": cta_nom, "debe_usd": monto_bruto, "haber_usd": Decimal("0"), "nota": f"Quincena {emp.nombre}"}
        ]
        if neto_desembolsar > Decimal("0"):
            lineas_asiento.append(
                {"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": neto_desembolsar, "nota": f"Pago quincena {emp.nombre}"}
            )
        if descuento_usd > Decimal("0"):
            lineas_asiento.append(
                {"cuenta_codigo": "1.1.02", "debe_usd": Decimal("0"), "haber_usd": descuento_usd, "nota": f"Descuento préstamo/adelanto {emp.nombre}"}
            )
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"Pago rápido quincenal {codigo_nom} ({emp.nombre})",
            origen_tipo="NOMINA",
            origen_id=nom.id,
            lineas=lineas_asiento,
        )
    else:
        pp = PrestamoPersonal(
            usuario_id=emp.id,
            tipo=tipo_norm,
            fecha=fecha_op,
            monto_original_usd=monto_bruto,
            saldo_pendiente_usd=monto_bruto,
            estado="PENDIENTE",
            pago_id=pago_id,
            referencia=ref,
            nota=datos.notas.strip() or etiqueta,
            creado_por_id=usuario_actual.id,
        )
        bd.add(pp)
        bd.flush()
        prestamo_personal_id = pp.id
        nuevo_saldo_deuda = monto_bruto
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"{etiqueta} {emp.nombre}",
            origen_tipo="PRESTAMO_PERSONAL",
            origen_id=pp.id,
            lineas=[
                {"cuenta_codigo": "1.1.02", "debe_usd": monto_bruto, "haber_usd": Decimal("0"), "nota": f"CxC {etiqueta} {emp.nombre}"},
                {"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": monto_bruto, "nota": f"Desembolso {etiqueta} {emp.nombre}"},
            ],
        )

    bd.commit()
    return {
        "mensaje": f"{etiqueta} registrado para {emp.nombre}.",
        "tipo_pago": tipo_norm,
        "quincena": q_cod,
        "etiqueta_quincena": q_label,
        "monto_bruto_usd": _r2(monto_bruto),
        "descuento_deuda_usd": _r2(descuento_usd),
        "neto_desembolsado_usd": _r2(neto_desembolsar),
        "nuevo_saldo_deuda_usd": _r2(nuevo_saldo_deuda),
        "pago_id": pago_id,
        "nomina_id": nomina_id,
        "detalle_id": detalle_id,
        "prestamo_personal_id": prestamo_personal_id,
        "comprobante_pdf_url": (
            f"/api/nomina/pagos/{detalle_id}/comprobante-pdf"
            if nomina_id and detalle_id
            else (
                f"/api/admin/nominas/prestamos/{prestamo_personal_id}/comprobante-pdf"
                if prestamo_personal_id
                else None
            )
        ),
        "calculo": calc_q,
    }


def _generar_comprobante_prestamo_pdf_bytes(
    pp: PrestamoPersonal,
    emp: Usuario | None,
    inst_nombre: str,
    tasa_bcv: Decimal,
    saldo_total_emp: Decimal,
) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    es_prestamo = (pp.tipo or "").upper() == "PRESTAMO"
    titulo = (
        "COMPROBANTE DE PRÉSTAMO PERSONAL"
        if es_prestamo
        else "COMPROBANTE DE ADELANTO DE SUELDO"
    )
    ref = pp.referencia or f"PP-{pp.id}"
    fecha_str = pp.fecha.isoformat() if pp.fecha else ""

    y = dibujar_encabezado_y_marca_agua(
        c,
        titulo,
        f"Comprobante #{pp.id}  |  Fecha: {fecha_str}  |  Ref: {ref}",
    )

    nombre_emp = emp.nombre if emp else f"Colaborador #{pp.usuario_id}"
    ced = emp.cedula if emp and emp.cedula else "N/A"
    cargo = (emp.cargo or emp.rol) if emp else "Personal"
    monto_usd = float(pp.monto_original_usd or 0)
    saldo_pp = float(pp.saldo_pendiente_usd or 0) if pp.estado == "PENDIENTE" else 0.0
    tasa_num = float(tasa_bcv or 1)
    monto_bs = monto_usd * tasa_num

    c.setFont("Helvetica-Bold", 10)
    c.drawString(45, y, f"Colaborador: {nombre_emp}")
    c.setFont("Helvetica", 9.5)
    c.drawString(350, y, f"C.I.: {ced}")
    y -= 16
    c.drawString(45, y, f"Cargo / Rol: {cargo}")
    c.drawString(350, y, f"Estado: {pp.estado}")
    y -= 16
    c.drawString(45, y, f"Caja / Instrumento de Salida: {inst_nombre or 'Tesorería'}")
    c.drawString(350, y, f"Tasa BCV Ref.: Bs. {tasa_num:,.4f}")
    y -= 24

    c.setStrokeColorRGB(0.12, 0.21, 0.45)
    c.line(45, y + 6, 565, y + 6)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(45, y - 6, "CONCEPTO")
    c.drawRightString(560, y - 6, "MONTO (USD)")
    c.line(45, y - 12, 565, y - 12)
    y -= 28

    c.setFont("Helvetica", 9.5)
    concepto_txt = pp.nota or ("Préstamo personal" if es_prestamo else "Adelanto de sueldo")
    c.drawString(45, y, concepto_txt[:85])
    c.drawRightString(560, y, f"${monto_usd:,.2f}")
    y -= 20
    c.drawString(45, y, f"Saldo pendiente de este comprobante")
    c.drawRightString(560, y, f"${saldo_pp:,.2f}")
    y -= 18
    c.drawString(45, y, f"Saldo total acumulado de adelantos/préstamos del colaborador")
    c.drawRightString(560, y, f"${float(saldo_total_emp):,.2f}")
    y -= 22

    c.line(45, y, 565, y)
    y -= 22
    c.setFont("Helvetica-Bold", 11.5)
    c.drawString(45, y, "MONTO ENTREGADO:")
    c.drawRightString(560, y, f"${monto_usd:,.2f} USD  (Bs. {monto_bs:,.2f})")

    y -= 28
    c.setFont("Helvetica-Oblique", 8.5)
    c.drawString(
        45,
        y,
        "El colaborador autoriza expresamente a MegaLaptop C.A. a descontar el monto indicado de su(s) próxima(s) quincena(s) o liquidación.",
    )

    y -= 68
    c.setFont("Helvetica", 9)
    c.drawString(45, y, "________________________________________")
    c.drawString(330, y, "________________________________________")
    y -= 14
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(45, y, "Recibido Conforme (Colaborador)")
    c.drawString(330, y, "Entregado por Administración / Dirección")
    y -= 12
    c.setFont("Helvetica", 8)
    c.drawString(45, y, f"{nombre_emp}  |  C.I.: {ced}")
    c.drawString(330, y, "MegaLaptop C.A.")

    c.showPage()
    c.save()
    return buf.getvalue()


@enrutador.get("/nominas/prestamos/{prestamo_id}/comprobante-pdf")
def descargar_comprobante_prestamo_pdf(
    prestamo_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    pp = bd.query(PrestamoPersonal).filter(PrestamoPersonal.id == prestamo_id).first()
    if pp is None:
        raise HTTPException(status_code=404, detail="Adelanto o préstamo no encontrado.")
    emp = bd.query(Usuario).filter(Usuario.id == pp.usuario_id).first()
    inst_nombre = "Tesorería"
    tasa_bcv = Decimal("1")
    if pp.pago_id:
        pago = (
            bd.query(Pago)
            .options(joinedload(Pago.instrumento))
            .filter(Pago.id == pp.pago_id)
            .first()
        )
        if pago is not None:
            if pago.instrumento:
                inst_nombre = f"{pago.instrumento.nombre} ({pago.instrumento.moneda})"
            if pago.tasa_bcv_dia and Decimal(pago.tasa_bcv_dia) > Decimal("0"):
                tasa_bcv = Decimal(pago.tasa_bcv_dia)
    if tasa_bcv == Decimal("1"):
        tasa_row = (
            bd.query(TasaDiaria)
            .filter(TasaDiaria.fecha <= pp.fecha)
            .order_by(TasaDiaria.fecha.desc())
            .first()
        )
        if tasa_row and tasa_row.tasa_bcv:
            tasa_bcv = Decimal(tasa_row.tasa_bcv)

    saldo_total_emp = _q2(
        sum(
            (
                Decimal(d.saldo_pendiente_usd or 0)
                for d in bd.query(PrestamoPersonal)
                .filter(
                    PrestamoPersonal.usuario_id == pp.usuario_id,
                    PrestamoPersonal.estado == "PENDIENTE",
                )
                .all()
            ),
            Decimal("0"),
        )
    )
    pdf_bytes = _generar_comprobante_prestamo_pdf_bytes(
        pp=pp,
        emp=emp,
        inst_nombre=inst_nombre,
        tasa_bcv=tasa_bcv,
        saldo_total_emp=saldo_total_emp,
    )
    prefijo = "Prestamo" if (pp.tipo or "").upper() == "PRESTAMO" else "Adelanto"
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="Comprobante_{prefijo}_{pp.id}.pdf"'
        },
    )


def _generar_recibo_nomina_pdf_bytes(det: NominaDetalle) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    nom = det.nomina
    nov = det.novedad
    emp = det.personal

    y = dibujar_encabezado_y_marca_agua(
        c,
        "COMPROBANTE DE PAGO DE NÓMINA",
        f"Nómina: {nom.codigo}  |  Periodo: {nom.fecha_inicio} al {nom.fecha_fin}  |  Ref: {nom.referencia_pago or 'N/A'}",
    )

    c.setFont("Helvetica-Bold", 10)
    c.drawString(45, y, f"Empleado: {det.nombre_trabajador}")
    c.setFont("Helvetica", 9.5)
    ced = emp.cedula if emp and emp.cedula else "N/A"
    c.drawString(350, y, f"C.I.: {ced}")
    y -= 16
    c.drawString(45, y, f"Cargo: {det.cargo or 'Personal'}")
    if emp and emp.fecha_ingreso:
        c.drawString(350, y, f"Fecha Ingreso: {emp.fecha_ingreso.isoformat()}")
    y -= 24

    c.setStrokeColorRGB(0.12, 0.21, 0.45)
    c.line(45, y + 6, 565, y + 6)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(45, y - 6, "CONCEPTO / DESGLOSE DE QUINCENA")
    c.drawRightString(560, y - 6, "MONTO (USD)")
    c.line(45, y - 12, 565, y - 12)
    y -= 28

    c.setFont("Helvetica", 9.5)
    if nov is not None:
        sal_mens = float(emp.salario_base_usd or 0) if emp else float(det.salario_periodo_usd or 0) * 2
        et_prorr = f" (Prorrateado: {nov.prorrateo_motivo})" if nov.prorrateo_motivo else ""
        c.drawString(45, y, f"Sueldo Base Mensual: ${sal_mens:,.2f}  |  Días Laborados: {float(nov.dias_laborados_prorrateo):g}/{nov.dias_base_quincena}{et_prorr}")
        c.drawRightString(560, y, f"${float(nov.monto_prorrateado_usd):,.2f}")
        y -= 18
        if float(nov.dias_extras or 0) > 0:
            c.drawString(45, y, f"(+) Días Extras: {float(nov.dias_extras):g} día(s) × {float(nov.factor_dia_extra):g}x")
            c.drawRightString(560, y, f"+${float(nov.monto_dias_extras_usd):,.2f}")
            y -= 18
        if float(nov.horas_extras or 0) > 0:
            c.drawString(45, y, f"(+) Horas Extras: {float(nov.horas_extras):g} hora(s) × {float(nov.factor_hora_extra):g}x")
            c.drawRightString(560, y, f"+${float(nov.monto_horas_extras_usd):,.2f}")
            y -= 18
        if float(nov.dias_no_trabajados or 0) > 0:
            c.drawString(45, y, f"(-) Descuento Días No Trabajados / Faltas: {float(nov.dias_no_trabajados):g} día(s)")
            c.drawRightString(560, y, f"-${float(nov.monto_descuento_faltas_usd):,.2f}")
            y -= 18
        if float(nov.monto_descuento_adelantos_usd or 0) > 0:
            c.drawString(45, y, "(-) Descuento por Adelantos / Préstamos Pendientes")
            c.drawRightString(560, y, f"-${float(nov.monto_descuento_adelantos_usd):,.2f}")
            y -= 18
        if nov.detalle_novedades:
            c.setFont("Helvetica-Oblique", 8.5)
            c.drawString(45, y - 4, f"Novedades: {nov.detalle_novedades[:95]}")
            y -= 18
            c.setFont("Helvetica", 9.5)
    else:
        c.drawString(45, y, f"Salario periodo: ${float(det.salario_periodo_usd):,.2f}  |  Cestaticket: ${float(det.cestaticket_usd):,.2f}  |  Bonos: ${float(det.bonos_extras_usd):,.2f}")
        c.drawRightString(560, y, f"${float(det.salario_periodo_usd + det.cestaticket_usd + det.bonos_extras_usd):,.2f}")
        y -= 18
        tot_ded = float(det.ivss_usd + det.rpe_usd + det.faov_usd + det.otras_deducciones_usd)
        if tot_ded > 0:
            c.drawString(45, y, f"Deducciones (IVSS/RPE/FAOV/Adelantos)")
            c.drawRightString(560, y, f"-${tot_ded:,.2f}")
            y -= 18

    c.line(45, y, 565, y)
    y -= 22
    c.setFont("Helvetica-Bold", 11.5)
    c.drawString(45, y, "NETO A PAGAR / MONTO ENTREGADO:")
    c.drawRightString(560, y, f"${float(det.neto_pagar_usd):,.2f} USD  (Bs. {float(det.neto_pagar_bs):,.2f})")

    y -= 75
    c.setFont("Helvetica", 9)
    c.drawString(45, y, "________________________________________")
    c.drawString(330, y, "________________________________________")
    y -= 14
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(45, y, "Recibido Conforme (Empleado)")
    c.drawString(330, y, "Entregado por Administración / Dirección")
    y -= 12
    c.setFont("Helvetica", 8)
    c.drawString(45, y, f"{det.nombre_trabajador}  |  C.I.: {ced}")
    c.drawString(330, y, "MegaLaptop C.A.")

    c.showPage()
    c.save()
    return buf.getvalue()


@enrutador.get("/nominas/{nomina_id}/recibo/{detalle_id}/pdf")
def descargar_recibo_nomina_pdf(
    nomina_id: int,
    detalle_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    det = (
        bd.query(NominaDetalle)
        .options(
            joinedload(NominaDetalle.nomina),
            joinedload(NominaDetalle.novedad),
            joinedload(NominaDetalle.personal),
        )
        .filter(NominaDetalle.id == detalle_id, NominaDetalle.nomina_id == nomina_id)
        .first()
    )
    if det is None:
        raise HTTPException(status_code=404, detail="Recibo de nómina no encontrado.")
    return Response(
        content=_generar_recibo_nomina_pdf_bytes(det),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="recibo_{det.nomina.codigo}_{det.id}.pdf"'},
    )


enrutador_nomina_alias = APIRouter(prefix="/api/nomina", tags=["Nómina Quincenal (Alias)"])


@enrutador_nomina_alias.get("/estado-quincena")
def alias_estado_quincena(
    usuario_id: int | None = Query(default=None, gt=0),
    empleado_id: int | None = Query(default=None, gt=0),
    quincena: str | None = Query(default=None),
    dias_laborados_prorrateo: Decimal | None = Query(default=None, ge=Decimal("0")),
    dias_extras: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    factor_dia_extra: Decimal = Query(default=Decimal("1.00"), ge=Decimal("0")),
    horas_extras: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    factor_hora_extra: Decimal = Query(default=Decimal("1.50"), ge=Decimal("0")),
    dias_no_trabajados: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    descuento_adelantos_usd: Decimal = Query(default=Decimal("0"), ge=Decimal("0")),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    uid = usuario_id or empleado_id
    if not uid:
        raise HTTPException(status_code=400, detail="Indica usuario_id o empleado_id.")
    return obtener_estado_quincena_empleado(
        usuario_id=uid,
        quincena=quincena,
        dias_laborados_prorrateo=dias_laborados_prorrateo,
        dias_extras=dias_extras,
        factor_dia_extra=factor_dia_extra,
        horas_extras=horas_extras,
        factor_hora_extra=factor_hora_extra,
        dias_no_trabajados=dias_no_trabajados,
        descuento_adelantos_usd=descuento_adelantos_usd,
        _usuario=usuario,
        bd=bd,
    )


@enrutador_nomina_alias.post("/pagos", status_code=status.HTTP_201_CREATED)
def alias_registrar_pago_nomina(
    datos: NominaPagoRapidoEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    return registrar_pago_rapido_nomina(datos=datos, usuario_actual=usuario_actual, bd=bd)


@enrutador_nomina_alias.get("/pagos/{detalle_id}/comprobante-pdf")
def alias_comprobante_nomina_pdf(
    detalle_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    det = (
        bd.query(NominaDetalle)
        .options(
            joinedload(NominaDetalle.nomina),
            joinedload(NominaDetalle.novedad),
            joinedload(NominaDetalle.personal),
        )
        .filter(NominaDetalle.id == detalle_id)
        .first()
    )
    if det is None:
        raise HTTPException(status_code=404, detail="Comprobante de nómina no encontrado.")
    return Response(
        content=_generar_recibo_nomina_pdf_bytes(det),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="comprobante_nomina_{det.id}.pdf"'},
    )


class NuevoIngresoPersonalEntrada(BaseModel):
    usuario_id: int | None = None
    nombre: str = Field(min_length=2, max_length=150)
    cedula: str = Field(default="", max_length=40)
    telefono: str = Field(default="", max_length=40)
    rol: str = Field(default="ASESORA", max_length=30)
    modalidad: Literal["PRESENCIAL", "ONLINE"] = "PRESENCIAL"
    sucursal_id: int | None = None
    tiene_acceso: bool = False
    usuario: str = Field(default="", max_length=120)
    correo: str = Field(default="", max_length=180)
    clave: str = Field(default="", max_length=128)
    cargo: str = Field(default="", max_length=120)
    fecha_ingreso: date | None = None
    fecha_egreso: date | None = None
    horas_jornada_diaria: Decimal = Field(default=Decimal("8.00"), gt=Decimal("0"), le=Decimal("24"))
    salario_base_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    sueldo_base_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
    comision_pasillo_pct: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("100"))
    comision_leads_pct: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("100"))
    bono_alimentacion_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    bonos_fijos_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    tipo_contrato: str = Field(default="", max_length=40)
    cuenta_bancaria_pago: str = Field(default="", max_length=120)


def _esquema_comision_resumen(rol: str) -> str:
    r = (rol or "").upper()
    if r == "ASESORA":
        return "Lead 8% / Pasillo 2%"
    if r in ("ENCARGADO_TIENDA", "LIDER", "LIDER_VENTAS"):
        return "Lead 8% / Pasillo 5%"
    if r == "TECNICO":
        return "Servicio Técnico 50% mano de obra + preparaciones"
    return "Sueldo fijo (sin esquema de comisiones)"


@enrutador.post("/nominas/nuevo-ingreso", status_code=status.HTTP_201_CREATED)
@enrutador_nomina_alias.post("/nuevo-ingreso", status_code=status.HTTP_201_CREATED)
def registrar_nuevo_ingreso_unificado(
    datos: NuevoIngresoPersonalEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registro unificado de Nuevo Ingreso de Personal (datos personales + acceso + ficha salarial)."""
    from app.modelos import RolUsuario
    from app.seguridad import generar_hash_clave

    roles_validos = {r.value for r in RolUsuario}
    rol_norm = datos.rol.strip().upper()
    if rol_norm not in roles_validos:
        raise HTTPException(status_code=400, detail=f"Rol inválido '{rol_norm}'.")

    if datos.sucursal_id is not None:
        if bd.query(Sucursal.id).filter(Sucursal.id == datos.sucursal_id).first() is None:
            raise HTTPException(status_code=404, detail="La sucursal indicada no existe.")

    correo_norm = datos.correo.strip().lower() or None
    usuario_acceso = " ".join((datos.usuario or datos.nombre).split()) if datos.tiene_acceso else None

    if datos.usuario_id is not None:
        emp = bd.query(Usuario).filter(Usuario.id == datos.usuario_id).first()
        if emp is None:
            raise HTTPException(status_code=404, detail="Colaborador no encontrado.")
        if correo_norm:
            dup = bd.query(Usuario.id).filter(func.lower(Usuario.correo) == correo_norm, Usuario.id != emp.id).first()
            if dup:
                raise HTTPException(status_code=409, detail="Ya existe otro usuario con ese correo.")
        if usuario_acceso:
            dup_u = bd.query(Usuario.id).filter(func.lower(Usuario.usuario) == usuario_acceso.lower(), Usuario.id != emp.id).first()
            if dup_u:
                raise HTTPException(status_code=409, detail=f"Ya existe otro usuario con el acceso '{usuario_acceso}'.")
        emp.nombre = datos.nombre.strip()
        emp.cedula = datos.cedula.strip()
        emp.telefono = datos.telefono.strip()
        emp.rol = rol_norm
        emp.modalidad = datos.modalidad
        emp.sucursal_id = datos.sucursal_id
        emp.tiene_acceso = bool(datos.tiene_acceso)
        emp.usuario = usuario_acceso
        emp.correo = correo_norm
        if datos.tiene_acceso and datos.clave.strip():
            if len(datos.clave.strip()) < 6:
                raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 6 caracteres.")
            emp.clave_hash = generar_hash_clave(datos.clave.strip())
        emp.cargo = datos.cargo.strip() or rol_norm
        emp.fecha_ingreso = datos.fecha_ingreso
        emp.fecha_egreso = datos.fecha_egreso
        emp.horas_jornada_diaria = datos.horas_jornada_diaria
        emp.salario_base_usd = _q2(datos.sueldo_base_usd if datos.sueldo_base_usd is not None else datos.salario_base_usd)
        emp.comision_pasillo_pct = _q2(datos.comision_pasillo_pct)
        emp.comision_leads_pct = _q2(datos.comision_leads_pct)
        emp.bono_alimentacion_usd = _q2(datos.bono_alimentacion_usd)
        emp.bonos_fijos_usd = _q2(datos.bonos_fijos_usd)
        emp.tipo_contrato = datos.tipo_contrato.strip()
        emp.cuenta_bancaria_pago = datos.cuenta_bancaria_pago.strip()
        accion_aud = "ACTUALIZAR_INGRESO"
    else:
        if correo_norm and bd.query(Usuario.id).filter(func.lower(Usuario.correo) == correo_norm).first():
            raise HTTPException(status_code=409, detail="Ya existe un usuario con ese correo.")
        if usuario_acceso and bd.query(Usuario.id).filter(func.lower(Usuario.usuario) == usuario_acceso.lower()).first():
            raise HTTPException(status_code=409, detail=f"Ya existe un usuario con el acceso '{usuario_acceso}'.")
        if datos.tiene_acceso and len(datos.clave.strip()) < 6:
            raise HTTPException(
                status_code=400,
                detail="Si habilitas acceso al sistema, indica una contraseña de al menos 6 caracteres.",
            )
        emp = Usuario(
            nombre=datos.nombre.strip(),
            usuario=usuario_acceso,
            correo=correo_norm,
            clave_hash=generar_hash_clave(datos.clave.strip()) if datos.tiene_acceso else None,
            rol=rol_norm,
            modalidad=datos.modalidad,
            telefono=datos.telefono.strip(),
            cedula=datos.cedula.strip(),
            tiene_acceso=bool(datos.tiene_acceso),
            sucursal_id=datos.sucursal_id,
            cargo=datos.cargo.strip() or rol_norm,
            fecha_ingreso=datos.fecha_ingreso or obtener_fecha_hoy(),
            fecha_egreso=datos.fecha_egreso,
            horas_jornada_diaria=datos.horas_jornada_diaria,
            salario_base_usd=_q2(datos.sueldo_base_usd if datos.sueldo_base_usd is not None else datos.salario_base_usd),
            comision_pasillo_pct=_q2(datos.comision_pasillo_pct),
            comision_leads_pct=_q2(datos.comision_leads_pct),
            bono_alimentacion_usd=_q2(datos.bono_alimentacion_usd),
            bonos_fijos_usd=_q2(datos.bonos_fijos_usd),
            tipo_contrato=datos.tipo_contrato.strip(),
            cuenta_bancaria_pago=datos.cuenta_bancaria_pago.strip(),
            activo=True,
        )
        bd.add(emp)
        bd.flush()
        accion_aud = "NUEVO_INGRESO"

    registrar_auditoria(
        bd,
        usuario_actual,
        "PERSONAL_NOMINA",
        accion_aud,
        emp.id,
        datos_nuevos={
            "nombre": emp.nombre,
            "rol": emp.rol,
            "salario_base_usd": float(emp.salario_base_usd or 0),
            "tiene_acceso": emp.tiene_acceso,
        },
    )
    bd.commit()
    bd.refresh(emp)
    return {
        "usuario_id": emp.id,
        "nombre": emp.nombre,
        "cedula": emp.cedula,
        "rol": emp.rol,
        "cargo": emp.cargo,
        "tiene_acceso": emp.tiene_acceso,
        "fecha_ingreso": emp.fecha_ingreso.isoformat() if emp.fecha_ingreso else None,
        "salario_base_usd": _r2(emp.salario_base_usd),
        "sueldo_base_usd": _r2(emp.salario_base_usd),
        "comision_pasillo_pct": float(getattr(emp, "comision_pasillo_pct", 0) or 0),
        "comision_leads_pct": float(getattr(emp, "comision_leads_pct", 0) or 0),
        "mensaje": f"Registro unificado guardado para {emp.nombre}.",
    }


@enrutador.get("/nominas/ficha/{usuario_id}")
@enrutador_nomina_alias.get("/ficha/{usuario_id}")
def obtener_ficha_integral_empleado(
    usuario_id: int,
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve la Ficha Integral 360° del Empleado: perfil, paquete salarial, quincena actual, pagos PDF, deudas y ventas."""
    from app.modelos_finanzas import EstadoVenta, Venta

    emp = (
        bd.query(Usuario)
        .options(joinedload(Usuario.sucursal))
        .filter(Usuario.id == usuario_id)
        .first()
    )
    if emp is None:
        raise HTTPException(status_code=404, detail="Colaborador no encontrado.")

    sal = _q2(emp.salario_base_usd or 0)
    alim = _q2(emp.bono_alimentacion_usd or 0)
    fijos = _q2(emp.bonos_fijos_usd or 0)
    total_mens = _q2(sal + alim + fijos)
    hrs_j = _q2(getattr(emp, "horas_jornada_diaria", None) or Decimal("8.00"))
    sal_diario = _q2(total_mens / Decimal("30"))
    sal_hora = (total_mens / Decimal("30") / (hrs_j if hrs_j > 0 else Decimal("8"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    estado_q = _calcular_estado_quincena_usuario(bd, emp)

    # Historial de pagos de nómina
    detalles = (
        bd.query(NominaDetalle)
        .join(Nomina, NominaDetalle.nomina_id == Nomina.id)
        .options(joinedload(NominaDetalle.nomina), joinedload(NominaDetalle.novedad))
        .filter(NominaDetalle.personal_id == emp.id)
        .order_by(Nomina.fecha_inicio.desc(), NominaDetalle.id.desc())
        .limit(30)
        .all()
    )
    historial_pagos = [
        {
            "detalle_id": d.id,
            "nomina_id": d.nomina_id,
            "codigo": d.nomina.codigo if d.nomina else f"NOM-{d.nomina_id}",
            "periodo": f"{d.nomina.fecha_inicio} al {d.nomina.fecha_fin}" if d.nomina else "",
            "estado": d.nomina.estado if d.nomina else "",
            "referencia": d.nomina.referencia_pago if d.nomina else "",
            "neto_pagar_usd": _r2(d.neto_pagar_usd),
            "descuentos_usd": _r2(d.otras_deducciones_usd),
            "dias_laborados": float(d.novedad.dias_laborados_prorrateo) if d.novedad else 15.0,
            "comprobante_pdf_url": f"/api/nomina/pagos/{d.id}/comprobante-pdf",
        }
        for d in detalles
    ]

    # Deudas y adelantos
    deudas = (
        bd.query(PrestamoPersonal)
        .filter(PrestamoPersonal.usuario_id == emp.id)
        .order_by(PrestamoPersonal.id.desc())
        .all()
    )
    tot_otorg = _q2(sum((Decimal(p.monto_original_usd or 0) for p in deudas), Decimal("0")))
    saldo_pend = _q2(sum((Decimal(p.saldo_pendiente_usd or 0) for p in deudas if p.estado == "PENDIENTE"), Decimal("0")))
    tot_desc = max(Decimal("0.00"), _q2(tot_otorg - saldo_pend))

    # Resumen comercial (ventas recientes como asesor)
    ventas_emp = (
        bd.query(Venta)
        .filter(Venta.asesor_id == emp.id, Venta.estado != EstadoVenta.ANULADA.value)
        .order_by(Venta.fecha.desc(), Venta.id.desc())
        .limit(20)
        .all()
    )
    total_vendido = _q2(sum((Decimal(v.total_promo_usd or 0) for v in ventas_emp), Decimal("0")))

    return {
        "perfil": {
            "usuario_id": emp.id,
            "nombre": emp.nombre,
            "cedula": emp.cedula or "",
            "telefono": emp.telefono or "",
            "correo": emp.correo or "",
            "usuario": emp.usuario or "",
            "rol": emp.rol,
            "modalidad": emp.modalidad,
            "sucursal": emp.sucursal.nombre if emp.sucursal else "General",
            "sucursal_id": emp.sucursal_id,
            "cargo": emp.cargo or emp.rol,
            "fecha_ingreso": emp.fecha_ingreso.isoformat() if emp.fecha_ingreso else None,
            "fecha_egreso": emp.fecha_egreso.isoformat() if getattr(emp, "fecha_egreso", None) else None,
            "horas_jornada_diaria": float(hrs_j),
            "tipo_contrato": emp.tipo_contrato or "",
            "cuenta_bancaria_pago": emp.cuenta_bancaria_pago or "",
            "tiene_acceso": bool(emp.tiene_acceso),
            "activo": bool(emp.activo),
            "ultimo_acceso_en": emp.ultimo_acceso_en.isoformat() if emp.ultimo_acceso_en else None,
        },
        "paquete_salarial": {
            "salario_base_usd": _r2(sal),
            "sueldo_base_usd": _r2(sal),
            "comision_pasillo_pct": float(getattr(emp, "comision_pasillo_pct", 0) or 0),
            "comision_leads_pct": float(getattr(emp, "comision_leads_pct", 0) or 0),
            "bono_alimentacion_usd": _r2(alim),
            "bonos_fijos_usd": _r2(fijos),
            "total_mensual_usd": _r2(total_mens),
            "quincena_base_usd": _r2(total_mens / Decimal("2")),
            "salario_diario_usd": _r2(sal_diario),
            "salario_hora_usd": _r2(sal_hora),
            "esquema_comision": (
                f"Pasillo {float(getattr(emp, 'comision_pasillo_pct', 0) or 0):g}% · "
                f"Leads {float(getattr(emp, 'comision_leads_pct', 0) or 0):g}%"
                if (float(getattr(emp, "comision_pasillo_pct", 0) or 0) > 0 or float(getattr(emp, "comision_leads_pct", 0) or 0) > 0)
                else _esquema_comision_resumen(emp.rol)
            ),
        },
        "estado_quincena_actual": estado_q,
        "resumen_deudas": {
            "total_otorgado_usd": _r2(tot_otorg),
            "total_descontado_usd": _r2(tot_desc),
            "saldo_pendiente_usd": _r2(saldo_pend),
            "items": [
                {
                    "id": p.id,
                    "fecha": p.fecha.isoformat(),
                    "tipo": p.tipo,
                    "monto_original_usd": _r2(p.monto_original_usd),
                    "saldo_pendiente_usd": _r2(p.saldo_pendiente_usd if p.estado == "PENDIENTE" else Decimal("0")),
                    "estado": p.estado,
                    "nota": p.nota or "",
                }
                for p in deudas
            ],
        },
        "historial_pagos_nomina": historial_pagos,
        "resumen_comercial": {
            "cantidad_ventas_recientes": len(ventas_emp),
            "monto_vendido_reciente_usd": _r2(total_vendido),
            "ultimas_ventas": [
                {
                    "id": v.id,
                    "numero_venta": v.numero_venta,
                    "fecha": v.fecha.isoformat(),
                    "origen_venta": v.origen_venta,
                    "total_promo_usd": _r2(v.total_promo_usd),
                    "estado_comision": v.estado_comision,
                }
                for v in ventas_emp[:10]
            ],
        },
    }


@enrutador.get("/nominas/provisiones")
def calcular_provisiones_laborales(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    personal = bd.query(Usuario).filter(Usuario.activo.is_(True), Usuario.salario_base_usd > 0).all()
    filas: list[dict[str, Any]] = []
    tot_pasivo = Decimal("0")
    for p in personal:
        sal_mensual = Decimal(p.salario_base_usd or 0)
        sal_diario = sal_mensual / Decimal("30")
        meses_serv = max(1, int((hoy - p.fecha_ingreso).days / 30)) if p.fecha_ingreso else 1
        trimestres = max(1, meses_serv // 3)
        prestaciones = _q2(sal_diario * Decimal(15 * trimestres))
        vacaciones = _q2(sal_diario * Decimal("15") * (Decimal(min(12, meses_serv)) / Decimal("12")))
        utilidades = _q2(sal_diario * Decimal("30") * (Decimal(min(12, meses_serv)) / Decimal("12")))
        subtotal = prestaciones + vacaciones + utilidades
        tot_pasivo += subtotal
        filas.append(
            {
                "personal_id": p.id,
                "nombre": p.nombre,
                "cargo": p.cargo or p.rol,
                "fecha_ingreso": p.fecha_ingreso.isoformat() if p.fecha_ingreso else None,
                "salario_base_usd": _r2(sal_mensual),
                "prestaciones_usd": _r2(prestaciones),
                "vacaciones_usd": _r2(vacaciones),
                "utilidades_usd": _r2(utilidades),
                "total_pasivo_usd": _r2(subtotal),
            }
        )
    return {"total_pasivo_laboral_usd": _r2(tot_pasivo), "trabajadores": filas}


# ---------------- 4. Conciliación Bancaria ----------------


class ConciliacionCerrarEntrada(BaseModel):
    instrumento_id: int
    fecha_inicio: date
    fecha_fin: date
    saldo_banco: Decimal
    observaciones: str = Field(default="", max_length=400)


@enrutador.get("/conciliacion")
def obtener_conciliacion_bancaria(
    instrumento_id: int = Query(...),
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == instrumento_id).first()
    if inst is None:
        raise HTTPException(status_code=404, detail="Instrumento no encontrado.")

    pagos = (
        bd.query(Pago)
        .filter(
            Pago.instrumento_id == instrumento_id,
            Pago.anulado.is_(False),
            Pago.fecha >= f_ini,
            Pago.fecha <= f_fin,
        )
        .order_by(Pago.fecha.asc(), Pago.id.asc())
        .all()
    )
    extractos = (
        bd.query(ExtractoBancario)
        .filter(
            ExtractoBancario.instrumento_id == instrumento_id,
            ExtractoBancario.fecha >= f_ini,
            ExtractoBancario.fecha <= f_fin,
        )
        .order_by(ExtractoBancario.fecha.asc(), ExtractoBancario.id.asc())
        .all()
    )

    # Saldo en libros acumulado hasta fecha_fin
    pagos_hasta = (
        bd.query(Pago)
        .filter(Pago.instrumento_id == instrumento_id, Pago.anulado.is_(False), Pago.fecha <= f_fin)
        .all()
    )
    neto = sum(
        (
            Decimal(p.monto_moneda_origen) * (Decimal("-1") if p.tipo_movimiento == TipoMovimientoPago.EGRESO.value else Decimal("1"))
            for p in pagos_hasta
        ),
        Decimal("0"),
    )
    saldo_libros = _q2(Decimal(inst.saldo_inicial or 0) + neto)
    conciliados = sum(1 for p in pagos if p.conciliado)

    return {
        "instrumento": {"id": inst.id, "nombre": inst.nombre, "moneda": inst.moneda},
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "saldo_libros": _r2(saldo_libros),
        "movimientos_sistema": len(pagos),
        "movimientos_conciliados": conciliados,
        "partidas_transito": len(pagos) - conciliados,
        "extractos_banco": [
            {
                "id": e.id,
                "fecha": e.fecha.isoformat(),
                "referencia": e.referencia,
                "descripcion": e.descripcion,
                "monto_con_signo": _r2(e.monto_con_signo),
                "conciliado": e.conciliado,
            }
            for e in extractos
        ],
    }


@enrutador.post("/conciliacion/cerrar", status_code=status.HTTP_201_CREATED)
def cerrar_conciliacion(
    datos: ConciliacionCerrarEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    res = obtener_conciliacion_bancaria(
        datos.instrumento_id, datos.fecha_inicio, datos.fecha_fin, usuario_actual, bd
    )
    saldo_lib = Decimal(str(res["saldo_libros"]))
    diferencia = _q2(datos.saldo_banco - saldo_lib)

    cierre = ConciliacionBancaria(
        instrumento_id=datos.instrumento_id,
        fecha_inicio=datos.fecha_inicio,
        fecha_fin=datos.fecha_fin,
        saldo_libros=saldo_lib,
        saldo_banco=_q2(datos.saldo_banco),
        diferencia=diferencia,
        movimientos_conciliados=res["movimientos_conciliados"],
        partidas_transito=res["partidas_transito"],
        observaciones=datos.observaciones.strip(),
        cerrado_por_id=usuario_actual.id,
    )
    bd.add(cierre)
    bd.flush()
    registrar_auditoria(
        bd,
        usuario_actual,
        "CONCILIACION",
        "CONCILIAR",
        cierre.id,
        datos_nuevos={"instrumento_id": datos.instrumento_id, "diferencia": float(diferencia)},
    )
    bd.commit()
    return {
        "id": cierre.id,
        "saldo_libros": _r2(saldo_lib),
        "saldo_banco": _r2(datos.saldo_banco),
        "diferencia": _r2(diferencia),
        "estado": cierre.estado,
    }


# ---------------- 5. Activos Fijos y Contratos ----------------


class ActivoFijoCrearEntrada(BaseModel):
    codigo_activo: str = Field(min_length=2, max_length=40)
    descripcion: str = Field(min_length=2, max_length=255)
    categoria: str = Field(default="Mobiliario", max_length=80)
    sucursal_id: int | None = None
    responsable: str = Field(default="", max_length=150)
    fecha_compra: date
    costo_usd: Decimal = Field(gt=Decimal("0"))
    vida_util_meses: int = Field(default=60, ge=1, le=600)
    estado: str = Field(default="ACTIVO", pattern="^(ACTIVO|EN_REPARACION|DESINCORPORADO)$")


@enrutador.get("/activos")
def listar_activos_fijos(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    activos = bd.query(ActivoFijo).options(joinedload(ActivoFijo.sucursal)).order_by(ActivoFijo.id.desc()).all()
    resultado: list[dict[str, Any]] = []
    for a in activos:
        dep_mensual = _q2(a.costo_usd / Decimal(a.vida_util_meses))
        meses_trans = max(0, int((hoy - a.fecha_compra).days / 30))
        dep_acum = min(a.costo_usd, _q2(dep_mensual * Decimal(meses_trans)))
        valor_libros = max(Decimal("0"), _q2(a.costo_usd - dep_acum))
        resultado.append(
            {
                "id": a.id,
                "codigo_activo": a.codigo_activo,
                "descripcion": a.descripcion,
                "categoria": a.categoria,
                "sucursal": a.sucursal.nombre if a.sucursal else "General",
                "responsable": a.responsable,
                "fecha_compra": a.fecha_compra.isoformat(),
                "costo_usd": _r2(a.costo_usd),
                "vida_util_meses": a.vida_util_meses,
                "depreciacion_mensual_usd": _r2(dep_mensual),
                "depreciacion_acumulada_usd": _r2(dep_acum),
                "valor_libros_usd": _r2(valor_libros),
                "estado": a.estado,
            }
        )
    return resultado


@enrutador.post("/activos", status_code=status.HTTP_201_CREATED)
def crear_activo_fijo(
    datos: ActivoFijoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    cod = datos.codigo_activo.strip().upper()
    if bd.query(ActivoFijo).filter(ActivoFijo.codigo_activo == cod).first():
        raise HTTPException(status_code=409, detail=f"El código de activo '{cod}' ya existe.")
    activo = ActivoFijo(
        codigo_activo=cod,
        descripcion=datos.descripcion.strip(),
        categoria=datos.categoria.strip(),
        sucursal_id=datos.sucursal_id,
        responsable=datos.responsable.strip(),
        fecha_compra=datos.fecha_compra,
        costo_usd=_q2(datos.costo_usd),
        vida_util_meses=datos.vida_util_meses,
        estado=datos.estado,
    )
    bd.add(activo)
    bd.flush()
    registrar_auditoria(bd, usuario_actual, "ACTIVOS_FIJOS", "CREAR", activo.id, datos_nuevos={"codigo": cod})
    bd.commit()
    return {"id": activo.id, "codigo_activo": activo.codigo_activo, "estado": activo.estado}


class ContratoCrearEntrada(BaseModel):
    tipo: str = Field(default="ARRENDAMIENTO", max_length=50)
    proveedor_contraparte: str = Field(min_length=2, max_length=160)
    descripcion: str = Field(min_length=2, max_length=255)
    fecha_inicio: date
    fecha_vencimiento: date
    canon_mensual_usd: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    sucursal_id: int | None = None


@enrutador.get("/contratos")
def listar_contratos(
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    contratos = bd.query(ContratoPoliza).options(joinedload(ContratoPoliza.sucursal)).order_by(ContratoPoliza.fecha_vencimiento.asc()).all()
    return [
        {
            "id": c.id,
            "tipo": c.tipo,
            "proveedor_contraparte": c.proveedor_contraparte,
            "descripcion": c.descripcion,
            "fecha_inicio": c.fecha_inicio.isoformat(),
            "fecha_vencimiento": c.fecha_vencimiento.isoformat(),
            "canon_mensual_usd": _r2(c.canon_mensual_usd),
            "dias_para_vencer": (c.fecha_vencimiento - hoy).days,
            "alerta_vencimiento": (c.fecha_vencimiento - hoy).days <= 30,
            "estado": c.estado,
            "sucursal": c.sucursal.nombre if c.sucursal else "General",
        }
        for c in contratos
    ]


@enrutador.post("/contratos", status_code=status.HTTP_201_CREATED)
def crear_contrato(
    datos: ContratoCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    ct = ContratoPoliza(
        tipo=datos.tipo.strip().upper(),
        proveedor_contraparte=datos.proveedor_contraparte.strip(),
        descripcion=datos.descripcion.strip(),
        fecha_inicio=datos.fecha_inicio,
        fecha_vencimiento=datos.fecha_vencimiento,
        canon_mensual_usd=_q2(datos.canon_mensual_usd),
        sucursal_id=datos.sucursal_id,
    )
    bd.add(ct)
    bd.flush()
    registrar_auditoria(bd, usuario_actual, "CONTRATOS", "CREAR", ct.id, datos_nuevos={"contraparte": ct.proveedor_contraparte})
    bd.commit()
    return {"id": ct.id, "tipo": ct.tipo, "estado": ct.estado}


# ---------------- 6. Auditoría Inmutable y Estado de Resultados (P&L) ----------------


@enrutador.get("/auditoria")
def listar_auditoria(
    modulo: str | None = Query(default=None),
    accion: str | None = Query(default=None),
    usuario_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(require_permission("auditoria", modo="ver")),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    q = bd.query(AuditLog).order_by(AuditLog.id.desc())
    if modulo:
        q = q.filter(AuditLog.modulo == modulo.upper())
    if accion:
        q = q.filter(AuditLog.accion == accion.upper())
    if usuario_id is not None:
        q = q.filter(AuditLog.usuario_id == usuario_id)
    return [
        {
            "id": a.id,
            "usuario_id": a.usuario_id,
            "usuario_nombre": a.usuario_nombre,
            "rol": a.rol,
            "fecha_hora": a.fecha_hora.isoformat() if a.fecha_hora else None,
            "modulo": a.modulo,
            "accion": a.accion,
            "entidad_id": a.entidad_id,
            "datos_anteriores": json.loads(a.datos_anteriores_json or "{}"),
            "datos_nuevos": json.loads(a.datos_nuevos_json or "{}"),
        }
        for a in q.limit(200).all()
    ]


@enrutador.get("/estado-resultados")
def obtener_estado_resultados(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    f_fin = fecha_fin or hoy
    f_ini = fecha_inicio or date(f_fin.year, f_fin.month, 1)

    ventas_q = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles))
        .filter(
            Venta.fecha >= f_ini,
            Venta.fecha <= f_fin,
            Venta.estado.notin_([EstadoVenta.ANULADA.value, EstadoVenta.DEVUELTA.value]),
        )
    )
    if sucursal_id is not None:
        ventas_q = ventas_q.filter(Venta.sucursal_id == sucursal_id)
    ventas = ventas_q.all()

    ingresos_ventas = sum((Decimal(v.total_promo_usd or 0) for v in ventas), Decimal("0"))
    costo_ventas = sum(
        (Decimal(d.costo_total_snapshot_usd or 0) for v in ventas for d in v.detalles),
        Decimal("0"),
    )
    utilidad_bruta = ingresos_ventas - costo_ventas

    gastos_operativos = sum(
        (
            Decimal(g.monto_total_usd or 0)
            for g in bd.query(FacturaGastoFiscal)
            .filter(
                FacturaGastoFiscal.fecha_emision >= f_ini,
                FacturaGastoFiscal.fecha_emision <= f_fin,
                FacturaGastoFiscal.estado != "ANULADA",
            )
            .all()
        ),
        Decimal("0"),
    )
    nomina_pagada = sum(
        (
            Decimal(n.total_neto_usd or 0)
            for n in bd.query(Nomina)
            .filter(
                Nomina.fecha_fin >= f_ini,
                Nomina.fecha_fin <= f_fin,
                Nomina.estado == "PAGADA",
            )
            .all()
        ),
        Decimal("0"),
    )
    comisiones_pagadas = sum(
        (
            Decimal(l.monto_total_usd or 0)
            for l in bd.query(LiquidacionComision)
            .filter(
                LiquidacionComision.fecha_fin >= f_ini,
                LiquidacionComision.fecha_fin <= f_fin,
                LiquidacionComision.estado == EstadoLiquidacionComision.PAGADA.value,
            )
            .all()
        ),
        Decimal("0"),
    )
    impuestos_pagados = sum(
        (
            Decimal(o.monto_pagado_usd or 0)
            for o in bd.query(ObligacionLegal)
            .filter(
                ObligacionLegal.fecha_pago >= f_ini,
                ObligacionLegal.fecha_pago <= f_fin,
                ObligacionLegal.estado == "PAGADA",
            )
            .all()
        ),
        Decimal("0"),
    )
    resultado_cambiario = sum(
        (
            Decimal(m.diferencial_usd or 0)
            for m in bd.query(MovimientoTesoreria)
            .filter(
                MovimientoTesoreria.fecha >= f_ini,
                MovimientoTesoreria.fecha <= f_fin,
                MovimientoTesoreria.estado == EstadoMovimientoTesoreria.CONFIRMADO.value,
            )
            .all()
        ),
        Decimal("0"),
    )

    utilidad_neta = (
        utilidad_bruta
        - gastos_operativos
        - nomina_pagada
        - comisiones_pagadas
        - impuestos_pagados
        + resultado_cambiario
    )

    return {
        "periodo": {"fecha_inicio": f_ini.isoformat(), "fecha_fin": f_fin.isoformat()},
        "ingresos_ventas_usd": _r2(ingresos_ventas),
        "costo_ventas_usd": _r2(costo_ventas),
        "utilidad_bruta_usd": _r2(utilidad_bruta),
        "gastos_operativos_usd": _r2(gastos_operativos),
        "nomina_usd": _r2(nomina_pagada),
        "comisiones_pagadas_usd": _r2(comisiones_pagadas),
        "impuestos_parafiscales_usd": _r2(impuestos_pagados),
        "resultado_cambiario_usd": _r2(resultado_cambiario),
        "utilidad_neta_operativa_usd": _r2(utilidad_neta),
    }


@enrutador.get("/estado-resultados/excel")
def exportar_pnl_excel(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> StreamingResponse:
    pnl = obtener_estado_resultados(fecha_inicio, fecha_fin, None, usuario, bd)
    wb = Workbook()
    ws = wb.active
    ws.title = "Estado_Resultados"
    ws.append([f"{MARCA_MEGALAPTOP['razon_social']} — ESTADO DE RESULTADOS (P&L)"])
    ws.append([f"Periodo: {pnl['periodo']['fecha_inicio']} al {pnl['periodo']['fecha_fin']}"])
    ws.append([])
    ws.append(["Concepto", "Monto USD"])
    for etiqueta, clave in [
        ("Ingresos por Ventas", "ingresos_ventas_usd"),
        ("(-) Costo de Ventas (COGS)", "costo_ventas_usd"),
        ("= Utilidad Bruta", "utilidad_bruta_usd"),
        ("(-) Gastos Operativos", "gastos_operativos_usd"),
        ("(-) Nómina Pagada", "nomina_usd"),
        ("(-) Comisiones Pagadas", "comisiones_pagadas_usd"),
        ("(-) Impuestos y Parafiscales", "impuestos_parafiscales_usd"),
        ("(+/-) Resultado Cambiario (Tesorería)", "resultado_cambiario_usd"),
        ("= UTILIDAD NETA OPERATIVA", "utilidad_neta_operativa_usd"),
    ]:
        ws.append([etiqueta, pnl[clave]])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="estado_resultados_megalaptop.xlsx"'},
    )


@enrutador.get("/estado-resultados/pdf")
def exportar_pnl_pdf(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    pnl = obtener_estado_resultados(fecha_inicio, fecha_fin, None, usuario, bd)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua(
        c,
        "ESTADO DE RESULTADOS GERENCIAL (P&L)",
        f"Periodo: {pnl['periodo']['fecha_inicio']} al {pnl['periodo']['fecha_fin']}",
    )
    for etiqueta, clave, negrita in [
        ("Ingresos por Ventas", "ingresos_ventas_usd", False),
        ("(-) Costo de Ventas (COGS)", "costo_ventas_usd", False),
        ("= Utilidad Bruta", "utilidad_bruta_usd", True),
        ("(-) Gastos Operativos", "gastos_operativos_usd", False),
        ("(-) Nómina Pagada", "nomina_usd", False),
        ("(-) Comisiones Pagadas", "comisiones_pagadas_usd", False),
        ("(-) Impuestos y Parafiscales", "impuestos_parafiscales_usd", False),
        ("(+/-) Resultado Cambiario (Tesorería)", "resultado_cambiario_usd", False),
        ("= UTILIDAD NETA OPERATIVA", "utilidad_neta_operativa_usd", True),
    ]:
        c.setFont("Helvetica-Bold" if negrita else "Helvetica", 11 if negrita else 10)
        c.drawString(45, y, etiqueta)
        c.drawRightString(555, y, f"$ {pnl[clave]:,.2f}")
        y -= 22
    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="estado_resultados_megalaptop.pdf"'},
    )


@enrutador.get("/estado-resultados/resumen-ejecutivo")
def obtener_resumen_ejecutivo_pnl(
    fecha_inicio: date | None = Query(default=None),
    fecha_fin: date | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Genera resumen ejecutivo P&L listo para copiar/compartir por WhatsApp."""
    pnl = obtener_estado_resultados(fecha_inicio, fecha_fin, sucursal_id, usuario, bd)
    ing = float(pnl["ingresos_ventas_usd"])
    bruta = float(pnl["utilidad_bruta_usd"])
    neta = float(pnl["utilidad_neta_operativa_usd"])
    margen_bruto = round((bruta / ing) * 100, 2) if ing > 0 else 0.0
    margen_neto = round((neta / ing) * 100, 2) if ing > 0 else 0.0
    texto_wa = (
        f"📊 *RESUMEN EJECUTIVO P&L — MEGALAPTOP C.A.*\n"
        f"📅 Período: {pnl['periodo']['fecha_inicio']} al {pnl['periodo']['fecha_fin']}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 *Ingresos por Ventas:* ${ing:,.2f}\n"
        f"📦 *(-) Costo de Ventas (COGS):* ${float(pnl['costo_ventas_usd']):,.2f}\n"
        f"✅ *Utilidad Bruta:* ${bruta:,.2f} ({margen_bruto:.1f}%)\n"
        f"🏢 *(-) Gastos Operativos:* ${float(pnl['gastos_operativos_usd']):,.2f}\n"
        f"👥 *(-) Nómina Pagada:* ${float(pnl['nomina_usd']):,.2f}\n"
        f"🤝 *(-) Comisiones Pagadas:* ${float(pnl['comisiones_pagadas_usd']):,.2f}\n"
        f"🏛️ *(-) Impuestos y Parafiscales:* ${float(pnl['impuestos_parafiscales_usd']):,.2f}\n"
        f"💱 *(+/-) Resultado Cambiario:* ${float(pnl['resultado_cambiario_usd']):,.2f}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🏆 *UTILIDAD NETA OPERATIVA:* ${neta:,.2f} ({margen_neto:.1f}%)"
    )
    return {
        **pnl,
        "margen_bruto_pct": margen_bruto,
        "margen_neto_pct": margen_neto,
        "texto_whatsapp": texto_wa,
    }


@enrutador.get("/auditoria/exportar/{formato}")
def exportar_auditoria(
    formato: str,
    modulo: str | None = Query(default=None),
    usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Any:
    import csv
    from openpyxl.styles import Alignment, Font, PatternFill

    fmt = formato.lower().strip()
    if fmt not in ("xlsx", "csv"):
        raise HTTPException(status_code=400, detail="Formato inválido. Usa xlsx o csv.")
    filas = listar_auditoria(modulo=modulo, accion=None, usuario_id=None, _usuario=usuario, bd=bd)
    encabezados = ["ID", "Fecha/Hora", "Usuario", "Rol", "Módulo", "Acción", "Entidad ID"]
    if fmt == "csv":
        sio = io.StringIO()
        w = csv.writer(sio)
        w.writerow(encabezados)
        for r in filas:
            w.writerow([r["id"], r.get("fecha_hora") or "", r["usuario_nombre"], r["rol"], r["modulo"], r["accion"], r["entidad_id"]])
        return Response(
            content=sio.getvalue().encode("utf-8-sig"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="auditoria_megalaptop.csv"'},
        )
    wb = Workbook()
    ws = wb.active
    ws.title = "Auditoria"
    ws.append(encabezados)
    fill_h = PatternFill(start_color="1F3673", end_color="1F3673", fill_type="solid")
    for cell in ws[1]:
        cell.fill = fill_h
        cell.font = Font(bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center")
    for r in filas:
        ws.append([r["id"], r.get("fecha_hora") or "", r["usuario_nombre"], r["rol"], r["modulo"], r["accion"], r["entidad_id"]])
    for col in ws.columns:
        max_len = max(len(str(c.value or "")) for c in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="auditoria_megalaptop.xlsx"'},
    )


@enrutador.get("/conciliacion/pdf")
def exportar_conciliacion_pdf(
    instrumento_id: int | None = Query(default=None),
    _usuario: Usuario = Depends(requerir_direccion_lectura),
    bd: Session = Depends(obtener_bd),
) -> Response:
    q_inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.activo.is_(True))
    if instrumento_id is not None:
        q_inst = q_inst.filter(InstrumentoFinanciero.id == instrumento_id)
    instrumentos = q_inst.order_by(InstrumentoFinanciero.nombre.asc()).all()

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = dibujar_encabezado_y_marca_agua(
        c,
        "REPORTE DE CONCILIACIÓN BANCARIA",
        f"Corte: {obtener_fecha_hoy().isoformat()}",
    )
    c.setFont("Helvetica-Bold", 10)
    c.drawString(45, y, "Instrumento")
    c.drawString(260, y, "Moneda")
    c.drawRightString(420, y, "Saldo Sistema")
    c.drawRightString(555, y, "Pendientes")
    y -= 18
    c.setFont("Helvetica", 9.5)
    for inst in instrumentos:
        if y < 70:
            c.showPage()
            y = 740
            c.setFont("Helvetica", 9.5)
        pagos_inst = bd.query(Pago).filter(Pago.instrumento_id == inst.id, Pago.anulado.is_(False)).all()
        saldo = sum(
            (
                Decimal(p.monto_moneda_origen or 0)
                if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value
                else -Decimal(p.monto_moneda_origen or 0)
                for p in pagos_inst
            ),
            Decimal("0.00"),
        )
        pend = sum(1 for p in pagos_inst if not getattr(p, "conciliado", False))
        c.drawString(45, y, inst.nombre[:36])
        c.drawString(260, y, inst.moneda)
        c.drawRightString(420, y, f"{float(saldo):,.2f}")
        c.drawRightString(555, y, str(pend))
        y -= 16
    c.showPage()
    c.save()
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="conciliacion_bancaria_megalaptop.pdf"'},
    )


class LimpiarSimulacionEntrada(BaseModel):
    confirmacion: str = Field(min_length=5, max_length=60)
    prefijo: str = Field(default="[SIM-MEGALAPTOP]", min_length=4, max_length=40)


@enrutador.post("/limpiar-simulacion")
def ejecutar_limpieza_simulacion(
    datos: LimpiarSimulacionEntrada,
    _usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Elimina únicamente registros etiquetados con `[SIM-MEGALAPTOP]` sin tocar datos de producción."""
    if datos.confirmacion.strip() != "ELIMINAR-SIM-MEGALAPTOP":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirmación inválida. Envía confirmacion='ELIMINAR-SIM-MEGALAPTOP'.",
        )
    return limpiar_datos_simulacion(bd, prefijo=datos.prefijo.strip())
