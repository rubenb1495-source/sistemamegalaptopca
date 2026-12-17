from __future__ import annotations

import io
import json
import secrets
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from openpyxl import load_workbook
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import (
    CatalogoArticulo,
    CatalogoPrecio,
    Sucursal,
    TasaDiaria,
    TipoArticulo,
    Usuario,
)
from app.modelos_admin import (
    ActivoFijo,
    AuditLog,
    ConciliacionBancaria,
    ContratoPoliza,
    FacturaGastoFiscal,
    Nomina,
    NominaDetalle,
    ObligacionLegal,
    RetencionFiscal,
)
from app.modelos_contabilidad import (
    AsientoContable,
    AsientoDetalle,
    EquipoComponenteInstalado,
    PrestamoFinanciamiento,
    PrestamoPago,
)
from app.modelos_finanzas import (
    CierreDiario,
    CierreMensual,
    CuentaPorCobrar,
    EstadoCuentaPorCobrar,
    EstadoVenta,
    EstadoVerificacionPago,
    ExtractoBancario,
    InstrumentoFinanciero,
    LiquidacionComision,
    MonedaInstrumento,
    MovimientoTesoreria,
    NotaCredito,
    Pago,
    TipoCuentaPorCobrar,
    TipoMovimientoPago,
    Venta,
    VentaCasheaFinanzas,
    VentaDetalle,
)
from app.modelos_logistica import (
    AjusteInventario,
    Compra,
    CompraComponente,
    Equipo,
    EstadoCompra,
    GuiaImportacion,
    LoteTransito,
    LoteTransitoItem,
    MovimientoInventario,
    OrigenCompra,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
    Traslado,
    TrasladoDetalle,
    guias_compras,
)
from app.modelos_operaciones import (
    Cotizacion,
    CotizacionDetalle,
    DevolucionGarantia,
)
from app.modelos_taller import (
    CasoPostventa,
    OrdenRecepcionTecnica,
    Preparacion,
    PreparacionComponente,
    RepuestoSolicitado,
)
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import generar_hash_clave, requerir_admin, verificar_clave
from app.servicios.apertura_plantillas import (
    PLANTILLAS_APERTURA_META,
    generar_plantilla_oficial_apertura,
    generar_zip_plantillas_apertura,
)
from app.servicios.contabilidad import crear_asiento_contable

enrutador = APIRouter(prefix="/api/apertura", tags=["Apertura e Inicio en Cero"])

FRASE_CONFIRMACION_RESET = "REINICIAR MEGALAPTOP DESDE CERO"
FECHA_CORTE_APERTURA = date(2026, 12, 1)
FECHA_APERTURA_OFICIAL = "2026-12-01"


def _q2(val: Decimal | float | int) -> Decimal:
    return Decimal(str(val or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _normalizar_texto(val: Any) -> str:
    txt = str(val or "").strip()
    sin_tildes = "".join(
        ch for ch in unicodedata.normalize("NFKD", txt) if not unicodedata.combining(ch)
    )
    return " ".join(sin_tildes.lower().split())


def _parse_dec(val: Any, default: Decimal | None = None) -> Decimal | None:
    if val is None:
        return default
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    txt = str(val).strip().replace("$", "").replace(",", "")
    if not txt:
        return default
    try:
        return Decimal(txt)
    except InvalidOperation:
        return None


def _parse_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    txt = _normalizar_texto(val)
    if txt in ("si", "s", "yes", "y", "true", "1"):
        return True
    if txt in ("no", "n", "false", "0"):
        return False
    return default


def _parse_date(val: Any, default: date | None = None) -> date | None:
    if val is None:
        return default
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    txt = str(val).strip()
    if not txt:
        return default
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(txt[:10], fmt).date()
        except ValueError:
            continue
    return default


def _es_fila_instrucciones(valores: list[Any]) -> bool:
    texto_fila = " ".join(_normalizar_texto(v) for v in valores[:6])
    raw_fila = " ".join(str(v or "") for v in valores[:6])
    if " | " in raw_fila:
        return True
    pistas = (
        "obligatorio",
        "opcional",
        "exacto",
        "aaaa-mm-dd",
        "si / no",
        "ej.",
        "nombre completo",
        "numero positivo",
        "porcentaje",
    )
    return any(p in texto_fila for p in pistas)


def _leer_hoja_dict(ws: Any) -> list[tuple[int, dict[str, Any]]]:
    filas = list(ws.iter_rows(values_only=True))
    if not filas:
        return []
    encabezados = [str(c or "").strip().lower() for c in filas[0]]
    salida: list[tuple[int, dict[str, Any]]] = []
    for idx, fila in enumerate(filas[1:], start=2):
        vals = list(fila)
        if all(v is None or str(v).strip() == "" for v in vals):
            continue
        if idx == 2 and _es_fila_instrucciones(vals):
            continue
        registro: dict[str, Any] = {}
        for pos, col in enumerate(encabezados):
            if col:
                registro[col] = vals[pos] if pos < len(vals) else None
        salida.append((idx, registro))
    return salida


def _resolver_sucursal(bd: Session, texto: str) -> Sucursal | None:
    norm = _normalizar_texto(texto)
    if not norm:
        return None
    sucursales = bd.query(Sucursal).all()
    for s in sucursales:
        if _normalizar_texto(s.nombre) == norm:
            return s
    for s in sucursales:
        sn = _normalizar_texto(s.nombre)
        if norm in sn or sn in norm:
            return s
    if "free" in norm or "market" in norm:
        return next((s for s in sucursales if "free" in _normalizar_texto(s.nombre)), None)
    if "bazar" in norm:
        return next((s for s in sucursales if "bazar" in _normalizar_texto(s.nombre)), None)
    if "cristal" in norm or "almacen" in norm:
        return next(
            (s for s in sucursales if "cristal" in _normalizar_texto(s.nombre) or "almacen" in _normalizar_texto(s.nombre)),
            None,
        )
    return None


@enrutador.get("/estado")
def estado_apertura(
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Devuelve contadores operativos actuales y estado de las 6 planillas oficiales de apertura."""
    insts = (
        bd.query(InstrumentoFinanciero)
        .filter(InstrumentoFinanciero.activo.is_(True))
        .order_by(InstrumentoFinanciero.id.asc())
        .all()
    )
    tasa = bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    tasa_bcv = Decimal(tasa.tasa_bcv) if tasa and tasa.tasa_bcv else Decimal("1")

    saldos_lista = []
    total_usd = Decimal("0")
    for i in insts:
        s = Decimal(i.saldo_inicial or 0)
        s_usd = (
            _q2(s / tasa_bcv)
            if (i.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0)
            else _q2(s)
        )
        total_usd += s_usd
        saldos_lista.append(
            {
                "id": i.id,
                "nombre": i.nombre,
                "moneda": i.moneda,
                "saldo_inicial": float(_q2(s)),
                "saldo_inicial_usd": float(s_usd),
            }
        )

    conteos = {
        "ventas": bd.query(Venta).count(),
        "pagos": bd.query(Pago).count(),
        "equipos": bd.query(Equipo).count(),
        "compras": bd.query(Compra).count(),
        "traslados": bd.query(Traslado).count(),
        "asientos_contables": bd.query(AsientoContable).count(),
        "cierres_diarios": bd.query(CierreDiario).count(),
        "cashea_registros": bd.query(VentaCasheaFinanzas).count(),
        "ordenes_recepcion": bd.query(OrdenRecepcionTecnica).count(),
    }

    origenes_asiento = {
        a[0]
        for a in bd.query(AsientoContable.origen_tipo).distinct().all()
        if a[0]
    }
    acciones_auditoria = {
        a[0]
        for a in bd.query(AuditLog.accion)
        .filter(AuditLog.modulo == "APERTURA")
        .distinct()
        .all()
        if a[0]
    }

    pasos = [
        {
            "tipo": "saldos_cajas_bancos",
            "paso": 1,
            "titulo": PLANTILLAS_APERTURA_META["saldos_cajas_bancos"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["saldos_cajas_bancos"]["archivo"],
            "cargado": "APERTURA_CAJAS_BANCOS" in origenes_asiento
            or "APERTURA_SALDOS" in origenes_asiento
            or total_usd > Decimal("0"),
        },
        {
            "tipo": "inventario_equipos",
            "paso": 2,
            "titulo": PLANTILLAS_APERTURA_META["inventario_equipos"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["inventario_equipos"]["archivo"],
            "cargado": "APERTURA_INV_EQUIPOS" in origenes_asiento or conteos["equipos"] > 0,
        },
        {
            "tipo": "inventario_componentes",
            "paso": 3,
            "titulo": PLANTILLAS_APERTURA_META["inventario_componentes"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["inventario_componentes"]["archivo"],
            "cargado": "APERTURA_INV_COMPONENTES" in origenes_asiento
            or bd.query(MovimientoInventario).filter(MovimientoInventario.articulo_id.isnot(None)).count() > 0,
        },
        {
            "tipo": "cxc_cashea",
            "paso": 4,
            "titulo": PLANTILLAS_APERTURA_META["cxc_cashea"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["cxc_cashea"]["archivo"],
            "cargado": "APERTURA_CXC_CASHEA" in origenes_asiento or bd.query(CuentaPorCobrar).count() > 0,
        },
        {
            "tipo": "cxp_prestamos",
            "paso": 5,
            "titulo": PLANTILLAS_APERTURA_META["cxp_prestamos"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["cxp_prestamos"]["archivo"],
            "cargado": "APERTURA_CXP_PRESTAMOS" in origenes_asiento
            or bd.query(PrestamoFinanciamiento).count() > 0,
        },
        {
            "tipo": "personal_nomina_socios",
            "paso": 6,
            "titulo": PLANTILLAS_APERTURA_META["personal_nomina_socios"]["titulo"],
            "archivo": PLANTILLAS_APERTURA_META["personal_nomina_socios"]["archivo"],
            "cargado": "IMP_PERSONAL_NOMINA_SOCIOS" in acciones_auditoria
            or "COMPOSICION_SOCIOS_APERTURA" in acciones_auditoria,
        },
    ]

    return {
        "en_cero": all(v == 0 for v in conteos.values()),
        "fecha_apertura": FECHA_APERTURA_OFICIAL,
        "tasa_bcv_apertura": float(tasa_bcv) if tasa else None,
        "conteos": conteos,
        "frase_confirmacion_requerida": FRASE_CONFIRMACION_RESET,
        "total_saldos_iniciales_usd": float(_q2(total_usd)),
        "instrumentos": saldos_lista,
        "pasos": pasos,
    }


@enrutador.get("/plantillas-zip")
def descargar_plantillas_apertura_zip(
    _usuario: Usuario = Depends(requerir_admin),
) -> StreamingResponse:
    """Genera un .zip en memoria con las 6 planillas oficiales de carga inicial para MegaLaptop C.A."""
    contenido = generar_zip_plantillas_apertura()
    buf = io.BytesIO(contenido)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="megalaptop_apertura_01_12_2026_planillas.zip"'},
    )


@enrutador.get("/plantillas/{tipo}")
def descargar_plantilla_individual(
    tipo: str,
    _usuario: Usuario = Depends(requerir_admin),
) -> Response:
    """Descarga una de las 6 planillas oficiales de apertura en formato .xlsx."""
    if tipo not in PLANTILLAS_APERTURA_META:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tipo de plantilla inválido: {tipo}.",
        )
    contenido = generar_plantilla_oficial_apertura(tipo)
    nombre = PLANTILLAS_APERTURA_META[tipo]["archivo"]
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


def _validar_planilla(tipo: str, contenido: bytes, bd: Session) -> dict[str, Any]:
    if tipo not in PLANTILLAS_APERTURA_META:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Tipo de importación inválido: {tipo}.",
        )
    try:
        wb = load_workbook(io.BytesIO(contenido), data_only=True)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No se pudo leer el archivo .xlsx: {exc}",
        ) from exc

    filas_out: list[dict[str, Any]] = []
    errores_globales: list[str] = []

    if tipo == "saldos_cajas_bancos":
        ws = wb.active
        for nro, d in _leer_hoja_dict(ws):
            errs: list[str] = []
            suc_txt = str(d.get("sucursal") or "").strip()
            inst_txt = str(d.get("instrumento_o_cuenta") or d.get("instrumento") or "").strip()
            moneda = str(d.get("moneda") or "USD").strip().upper()
            saldo = _parse_dec(d.get("saldo_inicial"))
            tasa = _parse_dec(d.get("tasa_bcv_apertura"))
            if not inst_txt:
                errs.append("Falta instrumento_o_cuenta")
            if moneda not in ("USD", "BS"):
                errs.append("moneda debe ser USD o BS")
            if saldo is None or saldo < 0:
                errs.append("saldo_inicial debe ser un número >= 0")
            if moneda == "BS" and (tasa is None or tasa <= 0):
                errs.append("tasa_bcv_apertura obligatoria (> 0) para cuentas en BS")
            equiv_usd = Decimal("0.00")
            if saldo is not None and saldo >= 0:
                if moneda == "BS" and tasa and tasa > 0:
                    equiv_usd = _q2(saldo / tasa)
                else:
                    equiv_usd = _q2(saldo)
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{inst_txt} ({moneda}) · {suc_txt or 'Administración'}",
                    "monto_usd": float(equiv_usd),
                    "datos": {
                        "sucursal": suc_txt,
                        "instrumento_o_cuenta": inst_txt,
                        "tipo": str(d.get("tipo") or "OTRO").strip().upper(),
                        "moneda": moneda,
                        "saldo_inicial": float(saldo or 0),
                        "tasa_bcv_apertura": float(tasa or 0),
                        "equiv_usd": float(equiv_usd),
                        "observaciones": str(d.get("observaciones") or d.get("nota") or "").strip(),
                    },
                }
            )

    elif tipo == "inventario_equipos":
        ws = wb.active
        seriales_archivo: set[str] = set()
        seriales_bd = {r[0].upper() for r in bd.query(Equipo.serial).all() if r[0]}
        for nro, d in _leer_hoja_dict(ws):
            errs = []
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt)
            sn = str(d.get("serial") or "").strip().upper()
            modelo = " ".join(
                p for p in (str(d.get("marca") or "").strip(), str(d.get("modelo") or "").strip()) if p
            )
            estado = str(d.get("estado_actual") or d.get("estado") or "LISTO").strip().upper()
            costo = _parse_dec(
                d.get("costo_acumulado_usd") if d.get("costo_acumulado_usd") is not None else d.get("costo_compra_usd"),
                Decimal("0"),
            )
            promo = _parse_dec(d.get("precio_promo_usd"), Decimal("0"))
            es_consig = _parse_bool(d.get("es_consignacion"), False)
            if suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            if len(sn) < 2:
                errs.append("Serial obligatorio")
            elif sn in seriales_archivo:
                errs.append(f"Serial duplicado en el archivo: {sn}")
            elif sn in seriales_bd:
                errs.append(f"Serial ya existe en inventario: {sn}")
            seriales_archivo.add(sn)
            if estado not in ("LISTO", "POR_PREPARAR", "HOSPITAL", "CEMENTERIO"):
                errs.append("estado_actual debe ser LISTO, POR_PREPARAR, HOSPITAL o CEMENTERIO")
            if costo is None or costo < 0:
                errs.append("costo_acumulado_usd inválido")
            config = str(d.get("configuracion") or "").strip() or " / ".join(
                p
                for p in (
                    str(d.get("procesador") or "").strip(),
                    str(d.get("ram") or "").strip(),
                    str(d.get("almacenamiento") or "").strip(),
                    str(d.get("pantalla") or "").strip(),
                )
                if p
            )
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{sn} · {modelo or 'Equipo'} ({estado}){' [CONSIGNACIÓN]' if es_consig else ''}",
                    "monto_usd": 0.0 if es_consig else float(_q2(costo or 0)),
                    "datos": {
                        "sucursal_id": suc.id if suc else None,
                        "serial": sn,
                        "modelo": modelo or "Equipo",
                        "configuracion": config,
                        "estado_actual": estado,
                        "condicion_fisica": str(d.get("condicion_fisica") or "BUENO").strip().upper(),
                        "incluye_cargador": _parse_bool(d.get("incluye_cargador"), True),
                        "costo_acumulado_usd": float(_q2(costo or 0)),
                        "precio_promo_usd": float(_q2(promo or 0)),
                        "es_consignacion": es_consig,
                        "proveedor_consignacion": str(d.get("proveedor_consignacion") or "").strip(),
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )

    elif tipo == "inventario_componentes":
        from app.utils.sku import generar_sku_desde_descripcion

        ws = wb.active
        skus_generados_preview: set[str] = set()
        for nro, d in _leer_hoja_dict(ws):
            errs = []
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt)
            sku_raw = str(d.get("sku") or "").strip().upper()
            nombre = str(d.get("nombre") or d.get("descripcion") or "").strip()
            categoria = str(d.get("categoria") or "REPUESTO").strip().upper()
            cant_dec = _parse_dec(d.get("cantidad_inicial") if d.get("cantidad_inicial") is not None else d.get("cantidad"))
            costo = _parse_dec(d.get("costo_unitario_usd"), Decimal("0"))
            precio = _parse_dec(
                d.get("precio_venta_usd") if d.get("precio_venta_usd") is not None else d.get("precio_promo_usd"),
                Decimal("0"),
            )
            if suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            if not nombre:
                errs.append("Nombre obligatorio")
            sku_auto = False
            if sku_raw:
                sku = sku_raw
            elif nombre:
                sku = generar_sku_desde_descripcion(
                    bd,
                    nombre,
                    categoria=categoria,
                    reservados=skus_generados_preview,
                )
                sku_auto = True
            else:
                sku = ""
            if sku:
                skus_generados_preview.add(sku.upper())
            if cant_dec is None or int(cant_dec) <= 0:
                errs.append("cantidad_inicial debe ser entero > 0")
            if costo is None or costo < 0:
                errs.append("costo_unitario_usd inválido")
            cant = int(cant_dec) if cant_dec and cant_dec > 0 else 0
            total_linea = _q2((costo or Decimal("0")) * cant)
            etiqueta_auto = " [SKU auto]" if sku_auto else ""
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{sku}{etiqueta_auto} — {nombre} (x{cant})",
                    "monto_usd": float(total_linea),
                    "datos": {
                        "sucursal_id": suc.id if suc else None,
                        "sku": sku,
                        "sku_generado_auto": sku_auto,
                        "nombre": nombre,
                        "categoria": categoria,
                        "cantidad_inicial": cant,
                        "costo_unitario_usd": float(_q2(costo or 0)),
                        "precio_venta_usd": float(_q2(precio or 0)),
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )

    elif tipo == "cxc_cashea":
        ws = wb.active
        for nro, d in _leer_hoja_dict(ws):
            errs = []
            tipo_cxc = str(d.get("tipo") or "").strip().upper()
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt)
            cli_nom = str(d.get("cliente_nombre") or d.get("cliente") or "").strip()
            orden_cashea = str(d.get("cashea_numero_orden") or "").strip().upper()
            monto = _parse_dec(
                d.get("monto_financiado_usd") if d.get("monto_financiado_usd") is not None else d.get("monto_pendiente_usd")
            )
            neto = _parse_dec(d.get("neto_esperado_usd"), monto)
            if tipo_cxc not in ("CASHEA_PENDIENTE", "CLIENTE_CXC"):
                errs.append("tipo debe ser CASHEA_PENDIENTE o CLIENTE_CXC")
            if suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            if not cli_nom:
                errs.append("cliente_nombre obligatorio")
            if tipo_cxc == "CASHEA_PENDIENTE" and not orden_cashea:
                errs.append("cashea_numero_orden obligatorio para CASHEA_PENDIENTE")
            if monto is None or monto <= 0:
                errs.append("monto_financiado_usd debe ser > 0")
            fecha_vta = _parse_date(d.get("fecha_venta_original"), FECHA_CORTE_APERTURA) or FECHA_CORTE_APERTURA
            fecha_vto = _parse_date(d.get("fecha_vencimiento"))
            filas_out.append(
                {
                    "fila": nro,
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"{tipo_cxc} · {cli_nom} ({orden_cashea or d.get('nro_nota_anterior') or 'Saldo'})",
                    "monto_usd": float(_q2(monto or 0)),
                    "datos": {
                        "tipo": tipo_cxc,
                        "sucursal_id": suc.id if suc else None,
                        "cliente_nombre": cli_nom,
                        "cliente_documento": str(d.get("cliente_documento") or "").strip(),
                        "nro_nota_anterior": str(d.get("nro_nota_anterior") or "").strip(),
                        "cashea_numero_orden": orden_cashea,
                        "fecha_venta_original": fecha_vta.isoformat(),
                        "monto_financiado_usd": float(_q2(monto or 0)),
                        "neto_esperado_usd": float(_q2(neto or monto or 0)),
                        "fecha_vencimiento": fecha_vto.isoformat() if fecha_vto else None,
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )

    elif tipo == "cxp_prestamos":
        ws_cxp = wb["CxP_Proveedores"] if "CxP_Proveedores" in wb.sheetnames else wb.worksheets[0]
        for nro, d in _leer_hoja_dict(ws_cxp):
            errs = []
            prov = str(d.get("proveedor") or "").strip()
            monto = _parse_dec(d.get("monto_pendiente_usd"))
            fecha_vto = _parse_date(d.get("fecha_vencimiento"), date(2026, 12, 31)) or date(2026, 12, 31)
            if not prov:
                errs.append("proveedor obligatorio")
            if monto is None or monto <= 0:
                errs.append("monto_pendiente_usd debe ser > 0")
            filas_out.append(
                {
                    "fila": nro,
                    "hoja": "CxP_Proveedores",
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"CxP · {prov} ({d.get('documento_o_factura') or 'S/N'})",
                    "monto_usd": float(_q2(monto or 0)),
                    "datos": {
                        "subtipo": "CXP",
                        "proveedor": prov,
                        "documento_o_factura": str(d.get("documento_o_factura") or "").strip(),
                        "concepto": str(d.get("concepto") or "Saldo inicial apertura").strip(),
                        "fecha_vencimiento": fecha_vto.isoformat(),
                        "monto_pendiente_usd": float(_q2(monto or 0)),
                        "observaciones": str(d.get("observaciones") or "").strip(),
                    },
                }
            )
        if "Prestamos_Activos" in wb.sheetnames:
            ws_pr = wb["Prestamos_Activos"]
            for nro, d in _leer_hoja_dict(ws_pr):
                errs = []
                acreedor = str(d.get("acreedor") or "").strip()
                cap = _parse_dec(d.get("capital_pendiente_usd"))
                tasa = _parse_dec(d.get("tasa_interes_anual_pct"), Decimal("0"))
                cuotas = _parse_dec(d.get("cuotas_restantes"))
                if not acreedor:
                    errs.append("acreedor obligatorio")
                if cap is None or cap <= 0:
                    errs.append("capital_pendiente_usd debe ser > 0")
                if cuotas is None or int(cuotas) < 1:
                    errs.append("cuotas_restantes debe ser >= 1")
                prox_venc = _parse_date(d.get("proximo_vencimiento"), date(2027, 1, 1)) or date(2027, 1, 1)
                filas_out.append(
                    {
                        "fila": nro,
                        "hoja": "Prestamos_Activos",
                        "valida": len(errs) == 0,
                        "errores": errs,
                        "resumen": f"Préstamo · {acreedor} ({int(cuotas or 0)} cuotas)",
                        "monto_usd": float(_q2(cap or 0)),
                        "datos": {
                            "subtipo": "PRESTAMO",
                            "acreedor": acreedor,
                            "capital_pendiente_usd": float(_q2(cap or 0)),
                            "tasa_interes_anual_pct": float(tasa or 0),
                            "cuotas_restantes": int(cuotas or 1),
                            "proximo_vencimiento": prox_venc.isoformat(),
                            "observaciones": str(d.get("observaciones") or "").strip(),
                        },
                    }
                )

    elif tipo == "personal_nomina_socios":
        ws_per = wb["Personal"] if "Personal" in wb.sheetnames else wb.worksheets[0]
        roles_validos = {
            "ASESORA",
            "LIDER_COMERCIAL",
            "LIDER",
            "LIDER_VENTAS",
            "ENCARGADO_TIENDA",
            "TECNICO",
            "ADMINISTRACION",
            "DIRECCION",
            "DIRECTOR",
            "LOGISTICA",
            "OTRO",
        }
        for nro, d in _leer_hoja_dict(ws_per):
            errs = []
            nom = str(d.get("nombre") or "").strip()
            rol = str(d.get("rol") or "ASESORA").strip().upper()
            if rol == "LIDER_COMERCIAL":
                rol = "LIDER"
            suc_txt = str(d.get("sucursal") or "").strip()
            suc = _resolver_sucursal(bd, suc_txt) if suc_txt else None
            sueldo = _parse_dec(
                d.get("sueldo_base_usd") if d.get("sueldo_base_usd") is not None else d.get("salario_base_usd"),
                Decimal("0"),
            )
            if not nom:
                errs.append("nombre obligatorio")
            if rol not in roles_validos:
                errs.append(f"rol inválido: {rol}")
            if suc_txt and suc is None:
                errs.append(f"Sucursal no reconocida: '{suc_txt}'")
            filas_out.append(
                {
                    "fila": nro,
                    "hoja": "Personal",
                    "valida": len(errs) == 0,
                    "errores": errs,
                    "resumen": f"Personal · {nom} ({rol})",
                    "monto_usd": float(_q2(sueldo or 0)),
                    "datos": {
                        "subtipo": "PERSONAL",
                        "nombre": nom,
                        "username": str(d.get("username") or d.get("usuario") or "").strip().lower(),
                        "rol": rol,
                        "categoria_nomina": str(d.get("categoria_nomina") or "ASESOR").strip().upper(),
                        "sucursal_id": suc.id if suc else None,
                        "telefono": str(d.get("telefono") or "").strip(),
                        "email_opcional": str(d.get("email_opcional") or "").strip().lower(),
                        "tiene_acceso_sistema": _parse_bool(d.get("tiene_acceso_sistema"), False),
                        "sueldo_base_usd": float(_q2(sueldo or 0)),
                    },
                }
            )
        if "Socios" in wb.sheetnames:
            ws_soc = wb["Socios"]
            suma_pct = Decimal("0.00")
            for nro, d in _leer_hoja_dict(ws_soc):
                errs = []
                nom = str(d.get("nombre_socio") or "").strip()
                pct = _parse_dec(d.get("porcentaje_participacion"))
                activo = _parse_bool(d.get("activo"), True)
                if not nom:
                    errs.append("nombre_socio obligatorio")
                if pct is None or pct <= 0 or pct > 100:
                    errs.append("porcentaje_participacion debe estar entre 0 y 100")
                elif activo:
                    suma_pct += _q2(pct)
                filas_out.append(
                    {
                        "fila": nro,
                        "hoja": "Socios",
                        "valida": len(errs) == 0,
                        "errores": errs,
                        "resumen": f"Socio · {nom} ({float(pct or 0):.2f}%)",
                        "monto_usd": 0.0,
                        "datos": {
                            "subtipo": "SOCIO",
                            "nombre_socio": nom,
                            "porcentaje_participacion": float(_q2(pct or 0)),
                            "activo": activo,
                        },
                    }
                )
            if any(f["datos"]["subtipo"] == "SOCIO" and f["datos"]["activo"] for f in filas_out):
                if abs(suma_pct - Decimal("100.00")) > Decimal("0.02"):
                    errores_globales.append(
                        f"La suma de porcentajes de socios activos debe ser exactamente 100.00% (actual: {suma_pct}%)."
                    )

    validas = sum(1 for f in filas_out if f["valida"])
    con_errores = len(filas_out) - validas + len(errores_globales)
    total_monto = round(sum(float(f["monto_usd"]) for f in filas_out if f["valida"]), 2)
    return {
        "tipo": tipo,
        "total_filas": len(filas_out),
        "validas": validas,
        "con_errores": con_errores,
        "errores_globales": errores_globales,
        "total_monto_usd": total_monto,
        "filas": filas_out,
    }


@enrutador.post("/importar/{tipo}/preview")
async def preview_importar_apertura(
    tipo: str,
    archivo: UploadFile = File(...),
    _usuario: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    return _validar_planilla(tipo, contenido, bd)


@enrutador.post("/importar/{tipo}/confirmar", status_code=status.HTTP_201_CREATED)
async def confirmar_importar_apertura(
    tipo: str,
    archivo: UploadFile = File(...),
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    contenido = await archivo.read()
    prev = _validar_planilla(tipo, contenido, bd)
    if prev["con_errores"] > 0 or prev["validas"] == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "No se puede confirmar la carga: existen errores de validación o el archivo está vacío. "
                + "; ".join(prev["errores_globales"])
            ).strip(),
        )

    filas_validas = [f["datos"] for f in prev["filas"] if f["valida"]]
    total_asiento = Decimal("0.00")

    try:
        if tipo == "saldos_cajas_bancos":
            tasa_encontrada: Decimal | None = None
            for d in filas_validas:
                if d["tasa_bcv_apertura"] > 0:
                    tasa_encontrada = Decimal(str(d["tasa_bcv_apertura"]))
                    break
            if tasa_encontrada is not None and tasa_encontrada > 0:
                tasa_row = bd.query(TasaDiaria).filter(TasaDiaria.fecha == FECHA_CORTE_APERTURA).first()
                if tasa_row is None:
                    bd.add(
                        TasaDiaria(
                            fecha=FECHA_CORTE_APERTURA,
                            tasa_bcv=tasa_encontrada,
                            tasa_usdt=tasa_encontrada,
                            recargo_porcentaje=Decimal("0.00"),
                            publicado_por_id=usuario_actual.id,
                            nota="Tasa BCV fijada desde planilla de apertura",
                        )
                    )
                else:
                    tasa_row.tasa_bcv = tasa_encontrada
                    tasa_row.tasa_usdt = tasa_encontrada
                bd.flush()

            for d in filas_validas:
                nombre_inst = d["instrumento_o_cuenta"]
                inst = (
                    bd.query(InstrumentoFinanciero)
                    .filter(func.lower(InstrumentoFinanciero.nombre) == nombre_inst.lower())
                    .first()
                )
                if inst is None:
                    suc_inst = _resolver_sucursal(bd, d["sucursal"]) if d["sucursal"] else None
                    inst = InstrumentoFinanciero(
                        nombre=nombre_inst,
                        moneda=MonedaInstrumento.BS.value if d["moneda"] == "BS" else MonedaInstrumento.USD.value,
                        tipo_precio="REGULAR" if d["moneda"] == "BS" else "PROMO",
                        tipo_instrumento=d["tipo"] or "OTRO",
                        sucursal_id=suc_inst.id if suc_inst else None,
                        requiere_verificacion=False,
                        liquida_en_bs=(d["moneda"] == "BS"),
                        saldo_inicial=_q2(d["saldo_inicial"]),
                        activo=True,
                    )
                    bd.add(inst)
                    bd.flush()
                else:
                    inst.saldo_inicial = _q2((inst.saldo_inicial or Decimal("0")) + Decimal(str(d["saldo_inicial"])))

                monto_orig = _q2(d["saldo_inicial"])
                equiv_usd = _q2(d["equiv_usd"])
                if monto_orig > 0:
                    tasa_uso = Decimal(str(d["tasa_bcv_apertura"] or tasa_encontrada or 1))
                    bd.add(
                        Pago(
                            venta_id=None,
                            instrumento_id=inst.id,
                            fecha=FECHA_CORTE_APERTURA,
                            tipo_movimiento=TipoMovimientoPago.INGRESO.value,
                            tipo_documento="APERTURA",
                            monto_moneda_origen=monto_orig,
                            moneda=inst.moneda,
                            tasa_bcv_dia=tasa_uso,
                            tasa_usdt_dia=tasa_uso,
                            usd_nominal=equiv_usd,
                            usd_real=equiv_usd,
                            cubre_promo_usd=equiv_usd,
                            referencia=f"APERTURA-{FECHA_APERTURA_OFICIAL}",
                            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
                            verificado_por_id=usuario_actual.id,
                            origen_tipo="APERTURA_CAJAS_BANCOS",
                            nota=d["observaciones"] or f"Saldo inicial apertura {FECHA_APERTURA_OFICIAL}",
                        )
                    )
                    total_asiento += equiv_usd

            if total_asiento > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Saldos iniciales de Cajas y Bancos al 01/12/2026",
                    origen_tipo="APERTURA_CAJAS_BANCOS",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=[
                        {"cuenta_codigo": "1.1.01", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "Saldos iniciales Cajas/Bancos"},
                        {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial de apertura"},
                    ],
                )

        elif tipo == "inventario_equipos":
            total_listos = Decimal("0.00")
            total_prep = Decimal("0.00")
            for d in filas_validas:
                costo = _q2(d["costo_acumulado_usd"])
                eq = Equipo(
                    serial=d["serial"],
                    modelo=d["modelo"],
                    configuracion=d["configuracion"],
                    ubicacion_id=d["sucursal_id"],
                    estado=d["estado_actual"],
                    grado_estetico=d["condicion_fisica"],
                    costo_compra_usd=costo,
                    costo_flete_usd=Decimal("0.00"),
                    costo_taller_usd=Decimal("0.00"),
                    primer_costo_usd=costo,
                    costo_final_usd=costo,
                    precio_promo_usd=_q2(d["precio_promo_usd"]),
                    es_consignacion=bool(d["es_consignacion"]),
                    consignante_nombre=d["proveedor_consignacion"],
                    fecha_recepcion=FECHA_CORTE_APERTURA,
                    nota=d["observaciones"],
                )
                bd.add(eq)
                bd.flush()
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                        articulo_id=None,
                        equipo_id=eq.id,
                        sucursal_id=d["sucursal_id"],
                        cantidad=1,
                        costo_unitario_usd=costo,
                        documento_ref=f"APERTURA-{FECHA_APERTURA_OFICIAL}",
                        motivo="Inventario inicial de apertura 01/12/2026",
                        usuario_id=usuario_actual.id,
                    )
                )
                if not d["es_consignacion"] and costo > 0:
                    if d["estado_actual"] == "LISTO":
                        total_listos += costo
                    else:
                        total_prep += costo

            total_asiento = _q2(total_listos + total_prep)
            if total_asiento > 0:
                lineas = []
                if total_listos > 0:
                    lineas.append({"cuenta_codigo": "1.1.03", "debe_usd": total_listos, "haber_usd": Decimal("0"), "nota": "Equipos LISTOS de apertura"})
                if total_prep > 0:
                    lineas.append({"cuenta_codigo": "1.1.04", "debe_usd": total_prep, "haber_usd": Decimal("0"), "nota": "Equipos en preparación/hospital de apertura"})
                lineas.append({"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial inventario equipos"})
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Inventario inicial de equipos propios al 01/12/2026",
                    origen_tipo="APERTURA_INV_EQUIPOS",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=lineas,
                )

        elif tipo == "inventario_componentes":
            from app.utils.sku import generar_sku_desde_descripcion

            for d in filas_validas:
                sku_final = str(d.get("sku") or "").strip().upper()
                if not sku_final:
                    sku_final = generar_sku_desde_descripcion(
                        bd,
                        d["nombre"],
                        categoria=d.get("categoria"),
                    )
                art = (
                    bd.query(CatalogoArticulo)
                    .filter(func.upper(CatalogoArticulo.sku) == sku_final.upper())
                    .first()
                )
                tipo_art = (
                    TipoArticulo.ACCESORIO.value
                    if d["categoria"] == "ACCESORIO"
                    else TipoArticulo.COMPONENTE.value
                )
                if art is None:
                    art = CatalogoArticulo(
                        sku=sku_final,
                        descripcion=d["nombre"],
                        tipo=tipo_art,
                        categoria=d["categoria"],
                        activo=True,
                    )
                    bd.add(art)
                    bd.flush()
                    bd.add(
                        CatalogoPrecio(
                            articulo_id=art.id,
                            fecha_vigencia=FECHA_CORTE_APERTURA,
                            costo_referencia_usd=_q2(d["costo_unitario_usd"]),
                            precio_promo_usd=_q2(d["precio_venta_usd"]),
                            creado_por_id=usuario_actual.id,
                        )
                    )
                costo_u = _q2(d["costo_unitario_usd"])
                cant = int(d["cantidad_inicial"])
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                        articulo_id=art.id,
                        equipo_id=None,
                        sucursal_id=d["sucursal_id"],
                        cantidad=cant,
                        costo_unitario_usd=costo_u,
                        documento_ref=f"APERTURA-{FECHA_APERTURA_OFICIAL}",
                        motivo=d["observaciones"] or "Stock inicial de componentes 01/12/2026",
                        usuario_id=usuario_actual.id,
                    )
                )
                total_asiento += _q2(costo_u * cant)

            if total_asiento > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Inventario inicial de componentes y accesorios al 01/12/2026",
                    origen_tipo="APERTURA_INV_COMPONENTES",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=[
                        {"cuenta_codigo": "1.1.05", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "Componentes y accesorios de apertura"},
                        {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial inventario componentes"},
                    ],
                )

        elif tipo == "cxc_cashea":
            seq_vta = bd.query(Venta).count()
            for d in filas_validas:
                cli = (
                    bd.query(Tercero)
                    .filter(func.lower(Tercero.nombre) == d["cliente_nombre"].lower())
                    .first()
                )
                if cli is None:
                    cli = Tercero(
                        nombre=d["cliente_nombre"],
                        tipo=TipoTercero.CLIENTE.value,
                        rif_cedula=d["cliente_documento"],
                        activo=True,
                    )
                    bd.add(cli)
                    bd.flush()

                monto = _q2(d["monto_financiado_usd"])
                neto = _q2(d["neto_esperado_usd"])
                es_cashea = d["tipo"] == "CASHEA_PENDIENTE"
                seq_vta += 1
                num_vta = f"AP-CXC-{seq_vta:04d}-{secrets.token_hex(2).upper()}"
                fecha_orig = _parse_date(d["fecha_venta_original"], FECHA_CORTE_APERTURA) or FECHA_CORTE_APERTURA

                vta = Venta(
                    numero_venta=num_vta,
                    sucursal_id=d["sucursal_id"],
                    fecha=fecha_orig,
                    cliente_id=cli.id,
                    total_promo_usd=monto,
                    total_regular_usd=monto,
                    es_cashea=es_cashea,
                    cashea_financiado_usd=monto if es_cashea else Decimal("0.00"),
                    cashea_neto_por_cobrar_usd=neto if es_cashea else Decimal("0.00"),
                    estado=EstadoVenta.CUADRADA.value,
                    nota=f"Saldo inicial apertura ({d['nro_nota_anterior'] or 'S/N'}). {d['observaciones']}".strip(),
                    creado_por_id=usuario_actual.id,
                )
                bd.add(vta)
                bd.flush()

                cxc = CuentaPorCobrar(
                    venta_id=vta.id,
                    tipo=TipoCuentaPorCobrar.CASHEA.value if es_cashea else TipoCuentaPorCobrar.CLIENTE.value,
                    cliente_id=cli.id,
                    monto_original_usd=monto,
                    saldo_pendiente_usd=monto,
                    estado=EstadoCuentaPorCobrar.PENDIENTE.value,
                )
                bd.add(cxc)
                bd.flush()

                if es_cashea:
                    bd.add(
                        VentaCasheaFinanzas(
                            venta_id=vta.id,
                            cxc_id=cxc.id,
                            sucursal_id=d["sucursal_id"],
                            cliente_id=cli.id,
                            fecha_venta=fecha_orig,
                            numero_nota=d["nro_nota_anterior"] or num_vta,
                            numero_orden_cashea=d["cashea_numero_orden"],
                            total_precio_regular_usd=monto,
                            monto_financiado_usd=monto,
                            cashea_neto_por_cobrar_usd=neto,
                            estado="PENDIENTE",
                        )
                    )
                total_asiento += monto

            if total_asiento > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Saldos iniciales CxC y Cashea por cobrar al 01/12/2026",
                    origen_tipo="APERTURA_CXC_CASHEA",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=[
                        {"cuenta_codigo": "1.1.02", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "CxC Clientes y Cashea de apertura"},
                        {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": total_asiento, "nota": "Capital inicial CxC y Cashea"},
                    ],
                )

        elif tipo == "cxp_prestamos":
            total_cxp = Decimal("0.00")
            total_prest = Decimal("0.00")
            seq_cxp = bd.query(Compra).count()
            seq_pr = bd.query(PrestamoFinanciamiento).count()
            for d in filas_validas:
                if d["subtipo"] == "CXP":
                    prov = (
                        bd.query(Tercero)
                        .filter(func.lower(Tercero.nombre) == d["proveedor"].lower())
                        .first()
                    )
                    if prov is None:
                        prov = Tercero(
                            nombre=d["proveedor"],
                            tipo=TipoTercero.PROVEEDOR.value,
                            activo=True,
                        )
                        bd.add(prov)
                        bd.flush()
                    seq_cxp += 1
                    monto = _q2(d["monto_pendiente_usd"])
                    fecha_vto = _parse_date(d["fecha_vencimiento"], date(2026, 12, 31)) or date(2026, 12, 31)
                    bd.add(
                        Compra(
                            numero_compra=f"CXP-AP-{seq_cxp:04d}-{secrets.token_hex(2).upper()}",
                            origen=OrigenCompra.NACIONAL.value,
                            proveedor_id=prov.id,
                            proveedor_nombre=d["proveedor"],
                            fecha=FECHA_CORTE_APERTURA,
                            fecha_vencimiento=fecha_vto,
                            factura_orden=d["documento_o_factura"],
                            monto_mercancia_usd=monto,
                            estado=EstadoCompra.RECIBIDA.value,
                            nota=f"{d['concepto']} {d['observaciones']}".strip(),
                            creado_por_id=usuario_actual.id,
                        )
                    )
                    total_cxp += monto
                else:
                    cap = _q2(d["capital_pendiente_usd"])
                    seq_pr += 1
                    tasa_anual = Decimal(str(d["tasa_interes_anual_pct"] or 0))
                    tasa_mensual = _q2(tasa_anual / Decimal("12")) if tasa_anual > 0 else Decimal("0.00")
                    prox_venc = _parse_date(d["proximo_vencimiento"], date(2027, 1, 1)) or date(2027, 1, 1)
                    bd.add(
                        PrestamoFinanciamiento(
                            codigo=f"PR-AP-{seq_pr:04d}-{secrets.token_hex(2).upper()}",
                            acreedor=d["acreedor"],
                            concepto=d["observaciones"] or f"Préstamo inicial apertura ({d['cuotas_restantes']} cuotas)",
                            fecha_desembolso=FECHA_CORTE_APERTURA,
                            fecha_vencimiento=prox_venc,
                            capital_original_usd=cap,
                            saldo_capital_usd=cap,
                            tasa_interes_mensual_pct=tasa_mensual,
                            estado="ACTIVO",
                            creado_por_id=usuario_actual.id,
                        )
                    )
                    total_prest += cap

            total_asiento = _q2(total_cxp + total_prest)
            if total_asiento > 0:
                lineas = [{"cuenta_codigo": "3.1.01", "debe_usd": total_asiento, "haber_usd": Decimal("0"), "nota": "Contrapartida pasivos iniciales"}]
                if total_cxp > 0:
                    lineas.append({"cuenta_codigo": "2.1.01", "debe_usd": Decimal("0"), "haber_usd": total_cxp, "nota": "CxP Proveedores de apertura"})
                if total_prest > 0:
                    lineas.append({"cuenta_codigo": "2.2.01", "debe_usd": Decimal("0"), "haber_usd": total_prest, "nota": "Préstamos iniciales de apertura"})
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=FECHA_CORTE_APERTURA,
                    descripcion="Asiento de Apertura · Saldos iniciales CxP Proveedores y Préstamos al 01/12/2026",
                    origen_tipo="APERTURA_CXP_PRESTAMOS",
                    origen_id=FECHA_APERTURA_OFICIAL,
                    lineas=lineas,
                )

        elif tipo == "personal_nomina_socios":
            socios_registrados: list[dict[str, Any]] = []
            for d in filas_validas:
                if d["subtipo"] == "PERSONAL":
                    u = (
                        bd.query(Usuario)
                        .filter(func.lower(Usuario.nombre) == d["nombre"].lower())
                        .first()
                    )
                    if u is None:
                        tiene_acc = bool(d["tiene_acceso_sistema"])
                        uname = d["username"] or d["nombre"].lower().replace(" ", ".")
                        if tiene_acc:
                            dup = bd.query(Usuario).filter(func.lower(Usuario.usuario) == uname).first()
                            if dup is not None:
                                uname = f"{uname}.{secrets.token_hex(2)}"
                        u = Usuario(
                            nombre=d["nombre"],
                            usuario=uname if tiene_acc else None,
                            correo=d["email_opcional"] or None,
                            clave_hash=generar_hash_clave("MegaLaptop2026!") if tiene_acc else None,
                            rol=d["rol"],
                            cargo=d["categoria_nomina"],
                            sucursal_id=d["sucursal_id"],
                            telefono=d["telefono"],
                            salario_base_usd=_q2(d["sueldo_base_usd"]),
                            fecha_ingreso=FECHA_CORTE_APERTURA,
                            tiene_acceso=tiene_acc,
                            activo=True,
                        )
                        bd.add(u)
                        bd.flush()
                    else:
                        u.cargo = d["categoria_nomina"]
                        u.salario_base_usd = _q2(d["sueldo_base_usd"])
                        if d["sucursal_id"]:
                            u.sucursal_id = d["sucursal_id"]
                        if d["telefono"]:
                            u.telefono = d["telefono"]
                else:
                    socios_registrados.append(
                        {
                            "nombre_socio": d["nombre_socio"],
                            "porcentaje_participacion": d["porcentaje_participacion"],
                            "activo": d["activo"],
                        }
                    )

            if socios_registrados:
                bd.add(
                    AuditLog(
                        usuario_id=usuario_actual.id,
                        usuario_nombre=usuario_actual.nombre,
                        rol=usuario_actual.rol,
                        modulo="APERTURA",
                        accion="COMPOSICION_SOCIOS_APERTURA",
                        entidad_id=FECHA_APERTURA_OFICIAL,
                        datos_anteriores_json="{}",
                        datos_nuevos_json=json.dumps({"socios": socios_registrados}, ensure_ascii=False),
                    )
                )

        bd.add(
            AuditLog(
                usuario_id=usuario_actual.id,
                usuario_nombre=usuario_actual.nombre,
                rol=usuario_actual.rol,
                modulo="APERTURA",
                accion=f"IMP_{tipo.upper()}"[:30],
                entidad_id=FECHA_APERTURA_OFICIAL,
                datos_anteriores_json="{}",
                datos_nuevos_json=json.dumps(
                    {
                        "tipo": tipo,
                        "filas_importadas": len(filas_validas),
                        "monto_asiento_usd": float(_q2(total_asiento)),
                    },
                    ensure_ascii=False,
                ),
            )
        )
        bd.commit()
    except HTTPException:
        bd.rollback()
        raise
    except Exception as exc:
        bd.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Error atómico al confirmar la carga de apertura '{tipo}': {exc}",
        ) from exc

    return {
        "estado": "CONFIRMADO",
        "tipo": tipo,
        "filas_importadas": len(filas_validas),
        "monto_asiento_usd": float(_q2(total_asiento)),
        "fecha_contable": FECHA_APERTURA_OFICIAL,
    }


class ResetCeroEntrada(BaseModel):
    password: str = Field(min_length=1)
    frase_confirmacion: str = Field(default="")


@enrutador.post("/reset-cero")
def ejecutar_reset_en_cero(
    datos: ResetCeroEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Limpia toda la data transaccional para arranque en cero, preservando catálogo, cuentas, sucursales y usuarios."""
    import os

    es_staging = (os.getenv("APP_ENV", "production") or "production").strip().lower() == "staging"
    if not usuario_actual.clave_hash or not verificar_clave(datos.password, usuario_actual.clave_hash):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Contraseña de administrador incorrecta.")
    if not es_staging and datos.frase_confirmacion.strip().upper() != FRASE_CONFIRMACION_RESET:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Frase de confirmación inválida. Escribe exactamente: {FRASE_CONFIRMACION_RESET}",
        )

    eliminados: dict[str, int] = {}
    from sqlalchemy import inspect as sa_inspect, text as sa_text

    bind = bd.get_bind()
    dialecto = bind.dialect.name if bind is not None else ""
    tablas_conservar = {
        "sucursales",
        "usuarios",
        "plan_cuentas",
        "instrumentos_financieros",
        "tasas_diarias",
        "configuracion_alertas",
        "catalogo_articulos",
        "catalogo_precios",
    }

    if dialecto == "postgresql":
        insp = sa_inspect(bind)
        todas = set(insp.get_table_names())
        a_truncar = sorted(todas - tablas_conservar)
        for tbl in a_truncar:
            cnt = bd.execute(sa_text(f'SELECT COUNT(*) FROM "{tbl}"')).scalar() or 0
            eliminados[tbl] = int(cnt)
        if a_truncar:
            lista_sql = ", ".join(f'"{t}"' for t in a_truncar)
            bd.execute(sa_text(f"TRUNCATE TABLE {lista_sql} RESTART IDENTITY CASCADE"))
        bd.execute(sa_text("UPDATE instrumentos_financieros SET saldo_inicial = 0"))
        bd.execute(
            sa_text(
                "DELETE FROM catalogo_precios WHERE articulo_id IN "
                "(SELECT id FROM catalogo_articulos WHERE sku LIKE 'SIM-%' OR descripcion LIKE '%[SIM-%')"
            )
        )
        bd.execute(
            sa_text("DELETE FROM catalogo_articulos WHERE sku LIKE 'SIM-%' OR descripcion LIKE '%[SIM-%'")
        )
        bd.execute(
            sa_text("DELETE FROM usuarios WHERE nombre LIKE '%[SIM-%' OR usuario LIKE 'sim_%'")
        )
    else:
        modelos_orden = [
            ("venta_cashea_finanzas", VentaCasheaFinanzas),
            ("cuentas_por_cobrar", CuentaPorCobrar),
            ("notas_credito", NotaCredito),
            ("devoluciones_garantia", DevolucionGarantia),
            ("ventas_detalle", VentaDetalle),
            ("pagos", Pago),
            ("liquidaciones_comisiones", LiquidacionComision),
            ("ventas", Venta),
            ("cotizaciones_detalle", CotizacionDetalle),
            ("cotizaciones", Cotizacion),
            ("traslados_detalle", TrasladoDetalle),
            ("traslados", Traslado),
            ("ajustes_inventario", AjusteInventario),
            ("preparaciones_componentes", PreparacionComponente),
            ("preparaciones", Preparacion),
            ("repuestos_solicitados", RepuestoSolicitado),
            ("ordenes_recepcion_tecnica", OrdenRecepcionTecnica),
            ("casos_postventa", CasoPostventa),
            ("equipo_componentes_instalados", EquipoComponenteInstalado),
            ("movimientos_inventario", MovimientoInventario),
            ("equipos", Equipo),
            ("lotes_transito_items", LoteTransitoItem),
            ("lotes_transito", LoteTransito),
            ("compras_componentes", CompraComponente),
            ("compras", Compra),
            ("guias_importacion", GuiaImportacion),
            ("prestamos_pagos", PrestamoPago),
            ("prestamos_financiamientos", PrestamoFinanciamiento),
            ("nomina_detalles", NominaDetalle),
            ("nominas", Nomina),
            ("retenciones_fiscales", RetencionFiscal),
            ("facturas_gastos_fiscales", FacturaGastoFiscal),
            ("obligaciones_legales", ObligacionLegal),
            ("conciliaciones_bancarias", ConciliacionBancaria),
            ("extractos_bancarios", ExtractoBancario),
            ("movimientos_tesoreria", MovimientoTesoreria),
            ("activos_fijos", ActivoFijo),
            ("contratos_polizas", ContratoPoliza),
            ("cierres_diarios", CierreDiario),
            ("cierres_mensuales", CierreMensual),
            ("asientos_detalle", AsientoDetalle),
            ("asientos_contables", AsientoContable),
        ]

        bd.execute(guias_compras.delete())
        for etiqueta, modelo in modelos_orden:
            eliminados[etiqueta] = bd.query(modelo).delete(synchronize_session=False)

        for inst in bd.query(InstrumentoFinanciero).all():
            inst.saldo_inicial = Decimal("0")

    bd.add(
        AuditLog(
            usuario_id=None if dialecto == "postgresql" else usuario_actual.id,
            usuario_nombre=usuario_actual.nombre,
            rol=usuario_actual.rol,
            modulo="APERTURA",
            accion="RESET_APERTURA_CERO",
            entidad_id="SISTEMA",
            datos_anteriores_json="{}",
            datos_nuevos_json=json.dumps({"total_eliminados": sum(eliminados.values())}, ensure_ascii=False),
        )
    )
    bd.commit()

    return {
        "mensaje": "Sistema reiniciado en cero correctamente. Listo para carga inicial de apertura.",
        "total_registros_eliminados": sum(eliminados.values()),
        "detalle": eliminados,
    }


class SaldoInicialItem(BaseModel):
    instrumento_id: int
    saldo_inicial: Decimal = Field(ge=Decimal("0"))


class CargaSaldosInicialesEntrada(BaseModel):
    fecha_apertura: date | None = None
    saldos: list[SaldoInicialItem] = Field(min_length=1)


@enrutador.post("/cargar-saldos-iniciales")
def cargar_saldos_iniciales_apertura(
    datos: CargaSaldosInicialesEntrada,
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Actualiza saldos iniciales de cajas/bancos y genera el asiento de apertura cuadrado (1.1.01 vs 3.1.01)."""
    fecha_op = datos.fecha_apertura or obtener_fecha_hoy()
    tasa = (
        bd.query(TasaDiaria).filter(TasaDiaria.fecha == fecha_op).first()
        or bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    )
    tasa_bcv = Decimal(tasa.tasa_bcv) if tasa and tasa.tasa_bcv else Decimal("1")

    total_usd = Decimal("0")
    actualizados = 0
    for item in datos.saldos:
        inst = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == item.instrumento_id).first()
        if inst is None:
            continue
        inst.saldo_inicial = _q2(item.saldo_inicial)
        actualizados += 1
        s_usd = (
            _q2(inst.saldo_inicial / tasa_bcv)
            if (inst.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0)
            else inst.saldo_inicial
        )
        total_usd += s_usd

    asiento_id = None
    if total_usd > Decimal("0"):
        asiento = crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_op,
            descripcion=f"Asiento de Apertura · Saldos Iniciales de Cajas y Bancos ({actualizados} cuentas)",
            origen_tipo="APERTURA_SALDOS",
            origen_id=fecha_op.isoformat(),
            lineas=[
                {"cuenta_codigo": "1.1.01", "debe_usd": total_usd, "haber_usd": 0, "nota": "Disponibilidad inicial en cajas y bancos"},
                {"cuenta_codigo": "3.1.01", "debe_usd": 0, "haber_usd": total_usd, "nota": "Capital inicial de apertura"},
            ],
        )
        asiento_id = asiento.id

    bd.commit()
    return {
        "mensaje": f"Saldos iniciales guardados para {actualizados} cuentas.",
        "cuentas_actualizadas": actualizados,
        "total_usd": float(_q2(total_usd)),
        "asiento_id": asiento_id,
    }


@enrutador.post("/ajuste-controlado-dic-2026")
def ejecutar_ajuste_controlado_apertura_dic_2026(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Corrección controlada e idempotente de saldos de apertura (01/12/2026), CxC/CxP y 4 días pendientes de Ariadna.
    No modifica ni borra ventas, compras ni movimientos operativos registrados en diciembre.
    """
    from app.modelos_admin import Nomina, NominaDetalle
    from app.modelos_contabilidad import AsientoContable, AsientoDetalle
    from app.modelos_finanzas import (
        CuentaPorCobrar,
        CuentaPorPagar,
        EstadoCuentaPorCobrar,
        InstrumentoFinanciero,
        MonedaInstrumento,
        Pago,
        TipoCuentaPorCobrar,
        TipoMovimientoPago,
    )
    from app.modelos import TasaDiaria
    from app.modelos_logistica import Tercero, TipoTercero
    from app.rutas.contabilidad import obtener_balance_general

    fecha_ap = date(2026, 12, 1)
    tasa_obj = (
        bd.query(TasaDiaria)
        .filter(TasaDiaria.fecha <= fecha_ap)
        .order_by(TasaDiaria.fecha.desc())
        .first()
        or bd.query(TasaDiaria).order_by(TasaDiaria.fecha.desc()).first()
    )
    tasa_bcv = Decimal(str(tasa_obj.tasa_bcv)) if (tasa_obj and tasa_obj.tasa_bcv) else Decimal("1")

    # 1. Instrumentos Financieros (crear faltantes y actualizar solo saldo_inicial)
    objetivos_inst: list[dict[str, Any]] = [
        {"match": ["efectivo divisas administración", "efectivo divisas administracion"], "nombre_crear": "Efectivo divisas Administración", "moneda": MonedaInstrumento.USD.value, "saldo": Decimal("790.00")},
        {"match": ["bancamiga (pago móvil", "bancamiga (pago movil"], "nombre_crear": "Bancamiga (Pago Móvil / Punto de Venta)", "moneda": MonedaInstrumento.BS.value, "saldo": Decimal("28514.76")},
        {"match": ["bancamiga jurídica", "bancamiga juridica"], "nombre_crear": "Bancamiga Jurídica MegaLaptop", "moneda": MonedaInstrumento.BS.value, "saldo": Decimal("9220.12")},
        {"match": ["provincial jurídico", "provincial juridico", "provincial jurídica", "provincial juridica"], "nombre_crear": "Banco Provincial Jurídico", "moneda": MonedaInstrumento.BS.value, "saldo": Decimal("10954.44")},
        {"match": ["paypal"], "nombre_crear": "PayPal", "moneda": MonedaInstrumento.USD.value, "saldo": Decimal("744.52")},
        {"match": ["zinli"], "nombre_crear": "Zinli", "moneda": MonedaInstrumento.USD.value, "saldo": Decimal("0.00")},
        {"match": ["banesco panamá", "banesco panama"], "nombre_crear": "Banesco Panamá", "moneda": MonedaInstrumento.USD.value, "saldo": Decimal("0.00")},
        {"match": ["zelle joel"], "nombre_crear": "Zelle Joel", "moneda": MonedaInstrumento.USD.value, "saldo": Decimal("0.00")},
        {"match": ["zelle rostine"], "nombre_crear": "Zelle Rostine", "moneda": MonedaInstrumento.USD.value, "saldo": Decimal("1915.00")},
        {"match": ["binance"], "nombre_crear": "Binance", "moneda": MonedaInstrumento.USDT.value, "saldo": Decimal("1498.85")},
    ]

    todos_inst = bd.query(InstrumentoFinanciero).all()
    pagos_validos = bd.query(Pago).filter(Pago.anulado.is_(False)).all()
    neto_por_inst: dict[int, Decimal] = {}
    for p in pagos_validos:
        sig = Decimal("-1") if p.tipo_movimiento == TipoMovimientoPago.EGRESO.value else Decimal("1")
        neto_por_inst[p.instrumento_id] = neto_por_inst.get(p.instrumento_id, Decimal("0")) + (Decimal(p.monto_moneda_origen or 0) * sig)

    instrumentos_reporte: list[dict[str, Any]] = []
    total_cajas_ap_usd = Decimal("0.00")

    for obj in objetivos_inst:
        encontrado = None
        for inst in todos_inst:
            nl = (inst.nombre or "").strip().lower()
            if any(m in nl for m in obj["match"]):
                encontrado = inst
                break
        creado = False
        if encontrado is None:
            encontrado = InstrumentoFinanciero(
                nombre=obj["nombre_crear"],
                moneda=obj["moneda"],
                tipo_precio="REGULAR" if obj["moneda"] == MonedaInstrumento.BS.value else "PROMO",
                tipo_instrumento="BANCO" if obj["moneda"] == MonedaInstrumento.BS.value else "DIGITAL",
                es_liquido=True,
                activo_tesoreria=True,
                saldo_inicial=obj["saldo"],
                activo=True,
            )
            bd.add(encontrado)
            bd.flush()
            todos_inst.append(encontrado)
            creado = True
        else:
            encontrado.saldo_inicial = obj["saldo"]
            encontrado.activo = True
            encontrado.es_liquido = True
            encontrado.activo_tesoreria = True

        mov_neto = _q2(neto_por_inst.get(encontrado.id, Decimal("0")))
        saldo_actual = _q2(obj["saldo"] + mov_neto)
        if encontrado.moneda == MonedaInstrumento.BS.value and tasa_bcv > 0:
            ap_usd = _q2(obj["saldo"] / tasa_bcv)
        else:
            ap_usd = _q2(obj["saldo"])
        total_cajas_ap_usd += ap_usd

        instrumentos_reporte.append(
            {
                "id": encontrado.id,
                "nombre": encontrado.nombre,
                "moneda": encontrado.moneda,
                "creado": creado,
                "saldo_inicial": float(_q2(obj["saldo"])),
                "movimientos_dic": float(mov_neto),
                "saldo_actual": float(saldo_actual),
            }
        )

    # 2. CxC de Apertura (Tekio, Alejandra, Alfa)
    def _asegurar_tercero(nombre: str) -> Tercero:
        t = bd.query(Tercero).filter(func.lower(Tercero.nombre) == nombre.lower()).first()
        if t is None:
            t = Tercero(nombre=nombre, tipo=TipoTercero.CLIENTE.value, activo=True)
            bd.add(t)
            bd.flush()
        return t

    cxc_objetivos = [
        {"ref": "APERTURA-CXC-TEKIO-20261201", "cliente": "Tekio", "monto": Decimal("10978.34"), "estado": EstadoCuentaPorCobrar.PENDIENTE.value},
        {"ref": "APERTURA-CXC-ALEJANDRA-20261201", "cliente": "Alejandra", "monto": Decimal("50.00"), "estado": EstadoCuentaPorCobrar.PENDIENTE.value},
        {"ref": "APERTURA-CXC-ALFA-20261201", "cliente": "Alfa", "monto": Decimal("0.00"), "estado": EstadoCuentaPorCobrar.PAGADA.value},
    ]
    cxc_reporte: list[dict[str, Any]] = []
    total_cxc_ap_usd = Decimal("0.00")
    for item in cxc_objetivos:
        terc = _asegurar_tercero(item["cliente"])
        cxc = bd.query(CuentaPorCobrar).filter(CuentaPorCobrar.nro_nota_anterior == item["ref"]).first()
        if cxc is None:
            cxc = CuentaPorCobrar(
                venta_id=None,
                tipo=TipoCuentaPorCobrar.CLIENTE.value,
                cliente_id=terc.id,
                nro_nota_anterior=item["ref"],
                fecha_venta_original=fecha_ap,
                monto_original_usd=item["monto"],
                saldo_pendiente_usd=item["monto"],
                observaciones=f"Saldo inicial CxC Apertura 01/12/2026 · {item['cliente']}",
                estado=item["estado"],
            )
            bd.add(cxc)
            bd.flush()
        else:
            cxc.cliente_id = terc.id
            cxc.monto_original_usd = item["monto"]
            cxc.saldo_pendiente_usd = item["monto"]
            cxc.estado = item["estado"]
        total_cxc_ap_usd += item["monto"]
        cxc_reporte.append(
            {
                "id": cxc.id,
                "cliente": item["cliente"],
                "monto_original_usd": float(cxc.monto_original_usd),
                "saldo_pendiente_usd": float(cxc.saldo_pendiente_usd),
                "estado": cxc.estado,
            }
        )

    # CxP Yeremi — Equipos a consignación ($9,713.19)
    ref_yeremi = "APERTURA-CXP-YEREMI-20261201"
    monto_yeremi = Decimal("9713.19")
    cxp_y = bd.query(CuentaPorPagar).filter(CuentaPorPagar.referencia == ref_yeremi).first()
    if cxp_y is None:
        cxp_y = CuentaPorPagar(
            proveedor_nombre="Yeremi",
            concepto="Equipos a consignación (Apertura 01/12/2026)",
            referencia=ref_yeremi,
            fecha_vencimiento=date(2026, 12, 31),
            monto_original_usd=monto_yeremi,
            monto_pendiente_usd=monto_yeremi,
            estado="PENDIENTE",
            origen_tipo="CONSIGNACION",
        )
        bd.add(cxp_y)
        bd.flush()
    else:
        cxp_y.monto_original_usd = monto_yeremi
        cxp_y.monto_pendiente_usd = monto_yeremi
        cxp_y.estado = "PENDIENTE"

    cxp_reporte = {
        "id": cxp_y.id,
        "proveedor_nombre": cxp_y.proveedor_nombre,
        "concepto": cxp_y.concepto,
        "monto_original_usd": float(cxp_y.monto_original_usd),
        "monto_pendiente_usd": float(cxp_y.monto_pendiente_usd),
        "estado": cxp_y.estado,
    }

    # 3. 4 Días Pendientes de Nómina — Ariadna (27, 28, 29 y 30 de noviembre 2026)
    ariadna = bd.query(Usuario).filter(func.lower(Usuario.nombre).like("%ariadna%")).first()
    nomina_ariadna_reporte: dict[str, Any] = {}
    monto_ariadna = Decimal("0.00")
    if ariadna is not None:
        sal_mensual = _q2(Decimal(ariadna.salario_base_usd or 0))
        tarifa_diaria = _q2(sal_mensual / Decimal("30")) if sal_mensual > 0 else Decimal("0.00")
        monto_ariadna = _q2(tarifa_diaria * Decimal("4"))
        monto_ariadna_bs = _q2(monto_ariadna * tasa_bcv)

        cod_nom = "NOM-PEND-NOV26-ARIADNA"
        nom = bd.query(Nomina).filter(Nomina.codigo == cod_nom).first()
        if nom is None:
            nom = Nomina(
                codigo=cod_nom,
                tipo_periodo="DIAS_PENDIENTES",
                fecha_inicio=date(2026, 11, 27),
                fecha_fin=date(2026, 11, 30),
                tasa_bcv_aplicada=tasa_bcv,
                total_asignaciones_usd=monto_ariadna,
                total_deducciones_usd=Decimal("0.00"),
                total_neto_usd=monto_ariadna,
                estado="BORRADOR",
                observaciones="4 días pendientes de pago (27, 28, 29 y 30 de noviembre 2026) · Ariadna",
                creado_por_id=usuario_actual.id,
            )
            bd.add(nom)
            bd.flush()
            bd.add(
                NominaDetalle(
                    nomina_id=nom.id,
                    personal_id=ariadna.id,
                    nombre_trabajador=ariadna.nombre,
                    cargo=ariadna.cargo or ariadna.rol,
                    salario_periodo_usd=monto_ariadna,
                    cestaticket_usd=Decimal("0.00"),
                    bonos_extras_usd=Decimal("0.00"),
                    ivss_usd=Decimal("0.00"),
                    rpe_usd=Decimal("0.00"),
                    faov_usd=Decimal("0.00"),
                    otras_deducciones_usd=Decimal("0.00"),
                    neto_pagar_usd=monto_ariadna,
                    neto_pagar_bs=monto_ariadna_bs,
                    observacion="4 días pendientes de pago: 27, 28, 29 y 30 de noviembre 2026",
                )
            )
        else:
            nom.total_asignaciones_usd = monto_ariadna
            nom.total_neto_usd = monto_ariadna
            det = bd.query(NominaDetalle).filter(NominaDetalle.nomina_id == nom.id, NominaDetalle.personal_id == ariadna.id).first()
            if det is not None:
                det.salario_periodo_usd = monto_ariadna
                det.neto_pagar_usd = monto_ariadna
                det.neto_pagar_bs = monto_ariadna_bs
        nomina_ariadna_reporte = {
            "nomina_id": nom.id,
            "codigo": nom.codigo,
            "trabajador": ariadna.nombre,
            "dias_pendientes": 4,
            "fechas": "27, 28, 29 y 30 de noviembre 2026",
            "salario_mensual_usd": float(sal_mensual),
            "salario_diario_usd": float(tarifa_diaria),
            "monto_total_usd": float(monto_ariadna),
            "estado": nom.estado,
        }

    # 4. Asiento de Apertura en 3.1.01 (idempotente)
    asientos_prev = bd.query(AsientoContable).filter(AsientoContable.origen_tipo == "APERTURA_AJUSTE_DIC2026").all()
    for ap_old in asientos_prev:
        bd.query(AsientoDetalle).filter(AsientoDetalle.asiento_id == ap_old.id).delete()
        bd.delete(ap_old)
    bd.flush()

    total_activos_ap = _q2(total_cajas_ap_usd + total_cxc_ap_usd)
    total_pasivos_ap = _q2(monto_yeremi + monto_ariadna)
    capital_neto_ap = _q2(total_activos_ap - total_pasivos_ap)

    lineas_ap: list[dict[str, Any]] = []
    if total_cajas_ap_usd > 0:
        lineas_ap.append({"cuenta_codigo": "1.1.01", "debe_usd": total_cajas_ap_usd, "haber_usd": Decimal("0"), "nota": "Saldos iniciales Cajas y Bancos 01/12/2026"})
    if total_cxc_ap_usd > 0:
        lineas_ap.append({"cuenta_codigo": "1.1.02", "debe_usd": total_cxc_ap_usd, "haber_usd": Decimal("0"), "nota": "CxC Apertura 01/12/2026 (Tekio, Alejandra, Alfa)"})
    if monto_yeremi > 0:
        lineas_ap.append({"cuenta_codigo": "2.1.01", "debe_usd": Decimal("0"), "haber_usd": monto_yeremi, "nota": "CxP Yeremi · Equipos a consignación apertura"})
    if monto_ariadna > 0:
        lineas_ap.append({"cuenta_codigo": "2.1.03", "debe_usd": Decimal("0"), "haber_usd": monto_ariadna, "nota": "Nómina pendiente Ariadna (4 días nov 2026)"})
    if capital_neto_ap >= 0:
        lineas_ap.append({"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": capital_neto_ap, "nota": "Contrapartida Capital Inicial Apertura 01/12/2026"})
    else:
        lineas_ap.append({"cuenta_codigo": "3.1.01", "debe_usd": abs(capital_neto_ap), "haber_usd": Decimal("0"), "nota": "Ajuste Capital Inicial Apertura 01/12/2026"})

    asiento_ap = crear_asiento_contable(
        bd=bd,
        usuario=usuario_actual,
        fecha_op=fecha_ap,
        descripcion="Corrección controlada de Apertura 01/12/2026 (Cajas, CxC, CxP Yeremi, Nómina Ariadna)",
        origen_tipo="APERTURA_AJUSTE_DIC2026",
        origen_id="2026-12-01",
        lineas=lineas_ap,
    )
    bd.commit()

    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "asiento_id": asiento_ap.id,
        "tasa_bcv_aplicada": float(tasa_bcv),
        "instrumentos": instrumentos_reporte,
        "cxc": cxc_reporte,
        "cxp_yeremi": cxp_reporte,
        "nomina_ariadna": nomina_ariadna_reporte,
        "balance_general": {
            "activos_usd": bal["activos"]["total_usd"],
            "pasivos_usd": bal["pasivos"]["total_usd"],
            "patrimonio_usd": bal["patrimonio"]["total_usd"],
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/conciliar-discos-cristal-dic-2026")
def conciliar_discos_m2_cristal_dic_2026(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Corrección idempotente de discos SSD-DISCO-M-2-SATA en Almacén Cristal:
    1) Revierte el doble descuento del 2026-12-11 en MP-1CZ2PQ, 72CBPC2 y 3RQBPC2 (+3 discos y corrige costo taller/final).
    2) Descuenta los 5 discos 128GB instalados en equipos vendidos antes de la carga masiva:
       MP1CYXQW, MP-1E3019, FFW7LC1, 8S18LC2, JSP7LC2 (-5 discos).
    Resultado exacto: stock en Almacén Cristal pasa de 15 -> 13 discos (0 diferencia vs físico).
    """
    from app.modelos import CatalogoArticulo, CatalogoPrecio, Sucursal
    from app.modelos_logistica import Equipo, MovimientoInventario, TipoMovimientoInventario
    from app.modelos_taller import Preparacion
    from app.rutas.administracion import registrar_auditoria
    from app.rutas.contabilidad import obtener_balance_general

    almacen = (
        bd.query(Sucursal)
        .filter(func.lower(Sucursal.nombre).like("%cristal%"))
        .order_by(Sucursal.id.asc())
        .first()
    )
    if almacen is None:
        raise HTTPException(status_code=404, detail="Almacén Cristal no encontrado.")

    art_ssd = (
        bd.query(CatalogoArticulo)
        .filter(func.upper(CatalogoArticulo.sku) == "SSD-DISCO-M-2-SATA")
        .first()
    )
    if art_ssd is None:
        raise HTTPException(status_code=404, detail="SKU SSD-DISCO-M-2-SATA no encontrado.")

    precio_ref = (
        bd.query(CatalogoPrecio)
        .filter(CatalogoPrecio.articulo_id == art_ssd.id)
        .order_by(CatalogoPrecio.fecha_vigencia.desc(), CatalogoPrecio.id.desc())
        .first()
    )
    costo_ssd = _q2(Decimal(precio_ref.costo_referencia_usd or 11)) if precio_ref else Decimal("11.00")

    # 1. Revertir duplicados en MP-1CZ2PQ, 72CBPC2 y 3RQBPC2
    duplicados_revertidos: list[dict[str, Any]] = []
    for sn in ("MP-1CZ2PQ", "72CBPC2", "3RQBPC2"):
        movs_sn = (
            bd.query(MovimientoInventario)
            .filter(
                MovimientoInventario.articulo_id == art_ssd.id,
                MovimientoInventario.sucursal_id == almacen.id,
                MovimientoInventario.documento_ref == f"PREP-CSV-{sn}",
                MovimientoInventario.cantidad == -1,
            )
            .order_by(MovimientoInventario.id.asc())
            .all()
        )
        eliminados_mov = 0
        if len(movs_sn) > 1:
            for extra in movs_sn[1:]:
                bd.delete(extra)
                eliminados_mov += 1

        eq = bd.query(Equipo).filter(func.upper(Equipo.serial) == sn).first()
        if eq is not None and eliminados_mov > 0:
            # Eliminar preparaciones duplicadas (dejar solo 1)
            preps = (
                bd.query(Preparacion)
                .filter(Preparacion.equipo_id == eq.id)
                .order_by(Preparacion.id.asc())
                .all()
            )
            if len(preps) > 1:
                for p_extra in preps[1:]:
                    bd.delete(p_extra)

            eq.costo_componentes_usd = max(Decimal("0"), _q2(Decimal(eq.costo_componentes_usd or 0) - (costo_ssd * eliminados_mov)))
            eq.comision_preparacion_usd = Decimal("1.00")
            eq.costo_taller_usd = _q2(Decimal(eq.costo_componentes_usd or 0) + Decimal(eq.comision_preparacion_usd or 0))
            base_eq = _q2(Decimal(eq.primer_costo_usd or 0) if Decimal(eq.primer_costo_usd or 0) > 0 else (Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0)))
            eq.costo_final_usd = _q2(base_eq + Decimal(eq.costo_taller_usd or 0))
            duplicados_revertidos.append(
                {
                    "serial": eq.serial,
                    "movimientos_duplicados_eliminados": eliminados_mov,
                    "nuevo_costo_taller_usd": float(eq.costo_taller_usd),
                    "nuevo_costo_final_usd": float(eq.costo_final_usd),
                }
            )

    # 2. Descontar los 5 discos instalados en equipos vendidos sin descuento previo
    vendidos_descontados: list[dict[str, Any]] = []
    for sn in ("MP1CYXQW", "MP-1E3019", "FFW7LC1", "8S18LC2", "JSP7LC2"):
        doc_ref = f"AJUSTE-DISCO-{sn}"
        ya_existe = (
            bd.query(MovimientoInventario)
            .filter(
                MovimientoInventario.articulo_id == art_ssd.id,
                MovimientoInventario.documento_ref == doc_ref,
            )
            .first()
        )
        if ya_existe is not None:
            continue

        eq = bd.query(Equipo).filter(func.upper(Equipo.serial) == sn).first()
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=art_ssd.id,
                equipo_id=None,
                sucursal_id=almacen.id,
                cantidad=-1,
                costo_unitario_usd=costo_ssd,
                documento_ref=doc_ref,
                motivo=f"Regularización disco 128GB M.2 SATA instalado en {sn} (equipo vendido)",
                usuario_id=usuario_actual.id,
            )
        )
        if eq is not None:
            eq.costo_componentes_usd = _q2(Decimal(eq.costo_componentes_usd or 0) + costo_ssd)
            eq.costo_taller_usd = _q2(Decimal(eq.costo_taller_usd or 0) + costo_ssd)
            base_eq = _q2(Decimal(eq.primer_costo_usd or 0) if Decimal(eq.primer_costo_usd or 0) > 0 else (Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0)))
            eq.costo_final_usd = _q2(base_eq + Decimal(eq.costo_taller_usd or 0))
        vendidos_descontados.append({"serial": sn, "descontado": 1, "costo_ssd_usd": float(costo_ssd)})

    bd.flush()
    stock_final = int(
        bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
        .filter(
            MovimientoInventario.articulo_id == art_ssd.id,
            MovimientoInventario.sucursal_id == almacen.id,
            MovimientoInventario.equipo_id.is_(None),
        )
        .scalar()
        or 0
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "INVENTARIO",
        "CONCILIACION_DISCOS_M2_CRISTAL",
        art_ssd.sku,
        datos_nuevos={
            "duplicados_revertidos": duplicados_revertidos,
            "vendidos_descontados": vendidos_descontados,
            "stock_final_almacen_cristal": stock_final,
        },
    )
    bd.commit()

    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "sku": art_ssd.sku,
        "almacen": almacen.nombre,
        "duplicados_revertidos": duplicados_revertidos,
        "vendidos_descontados": vendidos_descontados,
        "stock_final_almacen_cristal": stock_final,
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/regularizar-comisiones-jorvys-dic-2026")
def regularizar_comisiones_preparacion_jorvys(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Regularización idempotente: asegura que todas las preparaciones de diciembre de Jorvys tengan su registro
    de Preparacion con pago_tecnico_usd = $1.00 asignado a Jorvys (sin duplicar los ya existentes).
    """
    from app.modelos_logistica import Equipo
    from app.modelos_taller import Preparacion, ResultadoPreparacion, TipoPreparacion
    from app.rutas.contabilidad import obtener_balance_general

    jorvys = (
        bd.query(Usuario)
        .filter(func.lower(Usuario.nombre).like("%jorvys%"))
        .first()
    )
    if jorvys is None:
        raise HTTPException(status_code=404, detail="Técnico Jorvys no encontrado.")

    lote_dic: list[tuple[str, date]] = [
        ("MP1CYZCX", date(2026, 12, 1)),
        ("MP1CYXQW", date(2026, 12, 1)),
        ("9FHYL73", date(2026, 12, 4)),
        ("9XXZL73", date(2026, 12, 4)),
        ("MP-1E3019", date(2026, 12, 4)),
        ("MP-1E3027", date(2026, 12, 4)),
        ("49B7C93", date(2026, 12, 4)),
        ("FFW7LC1", date(2026, 12, 4)),
        ("8S18LC2", date(2026, 12, 7)),
        ("JSP7LC2", date(2026, 12, 7)),
        ("8MM9C93", date(2026, 12, 9)),
        ("1XXZL73", date(2026, 12, 9)),
        ("6C60M73", date(2026, 12, 9)),
        ("B4WXB93", date(2026, 12, 9)),
        ("GK60M73", date(2026, 12, 9)),
        ("F6J9C93", date(2026, 12, 9)),
        ("MP-1CW5RW", date(2026, 12, 9)),
        ("MP-1E32NG", date(2026, 12, 9)),
        ("MP-1CV8ME", date(2026, 12, 9)),
        ("MP-19V7DE", date(2026, 12, 9)),
        ("MP-1CV8GC", date(2026, 12, 10)),
        ("MP-1DJVDJ", date(2026, 12, 10)),
        ("8GW7LC2", date(2026, 12, 10)),
        ("MP-1CZ2PQ", date(2026, 12, 10)),
        ("72CBPC2", date(2026, 12, 10)),
        ("3RQBPC2", date(2026, 12, 10)),
    ]

    creadas: list[str] = []
    actualizadas: list[str] = []
    for sn, fecha_prep in lote_dic:
        eq = bd.query(Equipo).filter(func.upper(Equipo.serial) == sn).first()
        if eq is None:
            continue
        prep = (
            bd.query(Preparacion)
            .filter(Preparacion.equipo_id == eq.id)
            .order_by(Preparacion.id.asc())
            .first()
        )
        if prep is None:
            bd.add(
                Preparacion(
                    equipo_id=eq.id,
                    tecnico_id=jorvys.id,
                    fecha=fecha_prep,
                    tipo=TipoPreparacion.ESTANDAR.value,
                    pago_tecnico_usd=Decimal("1.00"),
                    resultado=ResultadoPreparacion.LISTO.value,
                    nota=f"Regularización preparación técnica Jorvys ($1.00)",
                )
            )
            creadas.append(eq.serial)
        else:
            cambio = False
            if prep.tecnico_id != jorvys.id:
                prep.tecnico_id = jorvys.id
                cambio = True
            if Decimal(prep.pago_tecnico_usd or 0) <= Decimal("0"):
                prep.pago_tecnico_usd = Decimal("1.00")
                cambio = True
            if cambio:
                actualizadas.append(eq.serial)

        if Decimal(eq.comision_preparacion_usd or 0) < Decimal("1.00"):
            eq.comision_preparacion_usd = Decimal("1.00")
            eq.costo_taller_usd = _q2(Decimal(eq.costo_componentes_usd or 0) + Decimal("1.00"))
            base_eq = _q2(
                Decimal(eq.primer_costo_usd or 0)
                if Decimal(eq.primer_costo_usd or 0) > 0
                else (Decimal(eq.costo_compra_usd or 0) + Decimal(eq.costo_flete_usd or 0))
            )
            eq.costo_final_usd = _q2(base_eq + Decimal(eq.costo_taller_usd or 0))

    bd.flush()
    preps_jorvys = (
        bd.query(Preparacion)
        .filter(Preparacion.tecnico_id == jorvys.id)
        .all()
    )
    total_preps = len(preps_jorvys)
    total_comision_usd = float(_q2(sum((Decimal(p.pago_tecnico_usd or 0) for p in preps_jorvys), Decimal("0"))))
    bd.commit()

    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "tecnico": jorvys.nombre,
        "preparaciones_creadas": len(creadas),
        "preparaciones_actualizadas": len(actualizadas),
        "total_preparaciones_jorvys": total_preps,
        "total_comision_preparaciones_usd": total_comision_usd,
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/registrar-comisiones-nov-2026")
def registrar_comisiones_pendientes_nov_2026(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Registra de forma idempotente 5 registros individuales (uno por persona) para las
    Comisiones pendientes 2da Quincena Nov 2026 ($85.61 total), reemplazando cualquier
    registro agrupado previo (COM-PEND-NOV26-2Q) sin duplicar el asiento de apertura.
    """
    from app.modelos_admin import Nomina, NominaDetalle
    from app.modelos_contabilidad import AsientoContable
    from app.rutas.contabilidad import crear_asiento_contable, obtener_balance_general

    tasa_ap = Decimal("930.0032")
    items = [
        ("COM-NOV26-ARIADNA", "ARIADNA", "ARIADNA DANIELA RAMIREZ ORTEGA", "Asesora de Ventas", Decimal("1.10"), "Comisiones 2da quincena nov 2026"),
        ("COM-NOV26-DANIELIS", "DANIELIS", "DANIELIS JIMENEZ", "Asesora de Ventas", Decimal("24.61"), "Comisiones 2da quincena nov 2026"),
        ("COM-NOV26-JORVYS", "JORVYS", "JORVYS JOSE ARIAS PALENCIA", "Técnico", Decimal("46.90"), "Comisiones 2Q nov 2026: Ventas $19.90 + ST $20.00 + Prep $7.00"),
        ("COM-NOV26-CRISTIHAN", "CRISTIHAN", "CRISTIHAN SOTO", "Asesor (Nov 2026)", Decimal("5.00"), "Comisiones 2da quincena nov 2026"),
        ("COM-NOV26-DANIELA", "DANIELA VELAZCO", "DANIELA VELAZCO", "Asesora de Ventas", Decimal("8.00"), "Comisiones 2da quincena nov 2026"),
    ]
    total_usd = _q2(sum((m for _, _, _, _, m, _ in items), Decimal("0")))

    # Eliminar registro agrupado anterior si existe en BORRADOR
    nom_agrupada = bd.query(Nomina).filter(Nomina.codigo == "COM-PEND-NOV26-2Q").first()
    agrupada_eliminada = False
    if nom_agrupada is not None and nom_agrupada.estado == "BORRADOR":
        bd.query(NominaDetalle).filter(NominaDetalle.nomina_id == nom_agrupada.id).delete()
        bd.delete(nom_agrupada)
        bd.flush()
        agrupada_eliminada = True

    creadas: list[dict[str, Any]] = []
    for codigo, patron, nombre_full, cargo, monto, obs in items:
        existente = bd.query(Nomina).filter(Nomina.codigo == codigo).first()
        if existente is not None:
            continue
        nom = Nomina(
            codigo=codigo,
            tipo_periodo="COMISIONES_PEND",
            fecha_inicio=date(2026, 11, 16),
            fecha_fin=date(2026, 11, 30),
            tasa_bcv_aplicada=tasa_ap,
            total_asignaciones_usd=monto,
            total_deducciones_usd=Decimal("0.00"),
            total_neto_usd=monto,
            estado="BORRADOR",
            referencia_pago="",
            creado_por_id=usuario_actual.id,
        )
        bd.add(nom)
        bd.flush()

        u = bd.query(Usuario).filter(Usuario.nombre.ilike(f"%{patron}%")).first()
        pid = u.id if u is not None else usuario_actual.id
        nombre_real = u.nombre if u is not None else nombre_full
        bd.add(
            NominaDetalle(
                nomina_id=nom.id,
                personal_id=pid,
                nombre_trabajador=nombre_real,
                cargo=cargo,
                salario_periodo_usd=Decimal("0.00"),
                cestaticket_usd=Decimal("0.00"),
                bonos_extras_usd=monto,
                ivss_usd=Decimal("0.00"),
                rpe_usd=Decimal("0.00"),
                faov_usd=Decimal("0.00"),
                otras_deducciones_usd=Decimal("0.00"),
                neto_pagar_usd=monto,
                neto_pagar_bs=_q2(monto * tasa_ap),
                observacion=obs,
            )
        )
        creadas.append({"codigo": codigo, "beneficiario": nombre_real, "monto_usd": float(monto)})

    # Garantizar asiento de apertura único por $85.61 (sin duplicar si ya existía)
    asiento_exist = (
        bd.query(AsientoContable)
        .filter(AsientoContable.origen_tipo == "APERTURA_COMISIONES_NOV")
        .first()
    )
    if asiento_exist is None:
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=FECHA_CORTE_APERTURA,
            descripcion="Apertura 01/12/2026 · Pasivo Comisiones pendientes 2da quincena nov 2026 ($85.61)",
            origen_tipo="APERTURA_COMISIONES_NOV",
            origen_id="COM-NOV26-INDIVIDUALES",
            lineas=[
                {"cuenta_codigo": "3.1.01", "debe_usd": total_usd, "haber_usd": Decimal("0"), "nota": "Ajuste capital inicial por comisiones 2Q nov 2026"},
                {"cuenta_codigo": "2.1.02", "debe_usd": Decimal("0"), "haber_usd": total_usd, "nota": "Comisiones por pagar 2Q nov 2026 (5 pagos individuales)"},
            ],
        )

    bd.commit()
    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "agrupada_eliminada": agrupada_eliminada,
        "creadas": creadas,
        "total_usd": float(total_usd),
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/conciliar-efectivo-dic-2026")
def conciliar_efectivo_dic_2026(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Conciliación idempotente de Efectivo USD (01/12 al 11/12/2026):
    1. Traslado efectivo ya recibido de Free Market -> Administración ($1,120.00: 01/12 $500 + 02/12 $405 + 03/12 $145 + 10/12 $70).
       Deja $25.00 en Free Market (venta hoy 11/12 N-0059).
    2. Gasto 04/12: Consumo/uso Cristal pagado por Joel ($20.00 Cash Admin).
    3. Liquidación Danielis Jiménez 05/12 ($240.00 = $240 Cash salida + $100 Cash canje USDT ref 843328 + $100 Binance salida).
    4. Canje Cash -> PayPal 05/12 ($370.00 Cash Admin salida -> $357.00 PayPal neto + $13.00 comisión cambio).
    5. Adelanto sueldo ene27 Yeremy 05/12 ($300.00 Cash Admin, PrestamoPersonal).
    6. Gasto 11/12: Compra rollo térmico NIIMBOT ($10.00 Cash Admin).
    Resultado exacto: Efectivo Admin = $1,210.00 | Free Market = $25.00 | PayPal = +$357.00 | Binance = -$100.00.
    """
    from app.modelos_admin import FacturaGastoFiscal, PrestamoPersonal
    from app.modelos_finanzas import (
        EstadoVerificacionPago,
        Pago,
        TipoDocumentoPago,
        TipoMovimientoPago,
    )
    from app.rutas.contabilidad import obtener_balance_general

    inst_fm = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == 1).first()
    inst_admin = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == 5).first()
    inst_binance = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == 7).first()
    inst_paypal = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == 10).first()
    if not all([inst_fm, inst_admin, inst_binance, inst_paypal]):
        raise HTTPException(status_code=404, detail="Falta alguno de los instrumentos financieros base (1, 5, 7, 10).")

    tasa_ref = Decimal("938.4037")
    aplicados: list[str] = []

    def _existe_pago(ref: str, tipo_mov: str, inst_id: int) -> bool:
        return (
            bd.query(Pago)
            .filter(
                Pago.referencia == ref,
                Pago.tipo_movimiento == tipo_mov,
                Pago.instrumento_id == inst_id,
                Pago.anulado.is_(False),
            )
            .first()
            is not None
        )

    def _crear_pago(
        inst: InstrumentoFinanciero,
        fecha_p: date,
        tipo_mov: str,
        tipo_doc: str,
        monto_usd: Decimal,
        origen_tipo: str,
        origen_id: int | None,
        categoria: str,
        ref: str,
        nota: str,
    ) -> Pago:
        p = Pago(
            venta_id=None,
            instrumento_id=inst.id,
            fecha=fecha_p,
            tipo_movimiento=tipo_mov,
            tipo_documento=tipo_doc,
            monto_moneda_origen=_q2(monto_usd),
            moneda=inst.moneda,
            tasa_bcv_dia=tasa_ref,
            tasa_usdt_dia=tasa_ref,
            usd_nominal=_q2(monto_usd),
            usd_real=_q2(monto_usd),
            cubre_promo_usd=_q2(monto_usd),
            referencia=ref,
            origen_tipo=origen_tipo,
            origen_id=origen_id,
            categoria=categoria,
            nota=nota,
            estado_verificacion=EstadoVerificacionPago.CONFIRMADO.value,
            verificado_por_id=usuario_actual.id,
            anulado=False,
        )
        bd.add(p)
        bd.flush()
        return p

    # 1. Traslado Free Market -> Administración ($1,120.00: 01/12 $500 + 02/12 $405 + 03/12 $145 + 10/12 $70)
    ref_tras = "TRAS-FM-ADMIN-DIC26"
    if not _existe_pago(ref_tras, TipoMovimientoPago.EGRESO.value, inst_fm.id):
        _crear_pago(
            inst_fm,
            date(2026, 12, 10),
            TipoMovimientoPago.EGRESO.value,
            TipoDocumentoPago.TESORERIA.value,
            Decimal("1120.00"),
            "TRASLADO_CAJA_ADMIN",
            None,
            "Traslado Caja Tienda -> Administración",
            ref_tras,
            "Recepción en Administración de efectivo Free Market (01/12 $500 + 02/12 $405 + 03/12 $145 + 10/12 $70)",
        )
        _crear_pago(
            inst_admin,
            date(2026, 12, 10),
            TipoMovimientoPago.INGRESO.value,
            TipoDocumentoPago.TESORERIA.value,
            Decimal("1120.00"),
            "TRASLADO_CAJA_ADMIN",
            None,
            "Traslado Caja Tienda -> Administración",
            ref_tras,
            "Recepción en Administración de efectivo Free Market (01/12 $500 + 02/12 $405 + 03/12 $145 + 10/12 $70)",
        )
        aplicados.append("Traslado FM -> Admin $1,120.00")

    # 2. Gasto 04/12: Consumo/uso Cristal pagado por Joel ($20.00 Cash Admin)
    ref_g1 = "CASH-CRISTAL-041226"
    if not _existe_pago(ref_g1, TipoMovimientoPago.EGRESO.value, inst_admin.id):
        g1 = FacturaGastoFiscal(
            razon_social="GASTOS CONSUMO Y USO CRISTAL (REEMBOLSO JOEL)",
            numero_factura=ref_g1,
            fecha_emision=date(2026, 12, 4),
            fecha_vencimiento=date(2026, 12, 4),
            categoria="OTROS",
            referencia_pago=ref_g1,
            es_deducible=True,
            monto_exento_bs=_q2(Decimal("20.00") * tasa_ref),
            alicuota_iva=Decimal("0.00"),
            monto_total_bs=_q2(Decimal("20.00") * tasa_ref),
            tasa_bcv_fecha=tasa_ref,
            monto_total_usd=Decimal("20.00"),
            monto_pagado_usd=Decimal("20.00"),
            estado="PAGADA",
            observaciones="[Sede: Almacén Cristal] · Gastos 01/12 pagados por Joel: embalaje/vasos/bolsas/ligas $8 + cena Arelis/Jorvys/Joel $12",
            registrado_por_id=usuario_actual.id,
        )
        bd.add(g1)
        bd.flush()
        _crear_pago(
            inst_admin,
            date(2026, 12, 4),
            TipoMovimientoPago.EGRESO.value,
            TipoDocumentoPago.GASTO.value,
            Decimal("20.00"),
            "GASTO",
            g1.id,
            "OTROS",
            ref_g1,
            g1.observaciones,
        )
        aplicados.append("Gasto Cristal $20.00")

    # 3. Liquidación Danielis Jiménez 05/12 ($240.00 = $240 Cash salida + $100 Cash canje USDT ref 843328 + $100 Binance salida)
    ref_liq = "CASH-LIQ-DANIELIS-051226"
    if not _existe_pago(ref_liq, TipoMovimientoPago.EGRESO.value, inst_admin.id):
        g_liq = FacturaGastoFiscal(
            razon_social="DANIELIS JIMENEZ",
            numero_factura=ref_liq,
            fecha_emision=date(2026, 12, 5),
            fecha_vencimiento=date(2026, 12, 5),
            categoria="NOMINA",
            referencia_pago=ref_liq,
            es_deducible=True,
            monto_exento_bs=_q2(Decimal("240.00") * tasa_ref),
            alicuota_iva=Decimal("0.00"),
            monto_total_bs=_q2(Decimal("240.00") * tasa_ref),
            tasa_bcv_fecha=tasa_ref,
            monto_total_usd=Decimal("240.00"),
            monto_pagado_usd=Decimal("240.00"),
            estado="PAGADA",
            observaciones="Cierre laboral Danielis Jiménez · Acuerdo 1 mes sueldo $240 ($140 Cash neto + $100 Binance enviado a Tekio ref 843328)",
            registrado_por_id=usuario_actual.id,
        )
        bd.add(g_liq)
        bd.flush()
        _crear_pago(
            inst_admin,
            date(2026, 12, 5),
            TipoMovimientoPago.EGRESO.value,
            TipoDocumentoPago.GASTO.value,
            Decimal("240.00"),
            "GASTO",
            g_liq.id,
            "NOMINA",
            ref_liq,
            "Cierre laboral Danielis Jiménez · Acuerdo 1 mes sueldo $240",
        )
        _crear_pago(
            inst_admin,
            date(2026, 12, 5),
            TipoMovimientoPago.INGRESO.value,
            TipoDocumentoPago.TESORERIA.value,
            Decimal("100.00"),
            "CANJE_DIVISAS",
            g_liq.id,
            "Canje Cash/USDT",
            "843328",
            "Canje Cash/USDT ref 843328 para pago a Tekio CxC Danielis ($100 retenidos finiquito)",
        )
        _crear_pago(
            inst_binance,
            date(2026, 12, 5),
            TipoMovimientoPago.EGRESO.value,
            TipoDocumentoPago.TESORERIA.value,
            Decimal("100.00"),
            "CANJE_DIVISAS",
            g_liq.id,
            "Canje Cash/USDT",
            "843328",
            "Envío $100 USDT a Binance Tekio por saldo retenido finiquito Danielis",
        )
        aplicados.append("Liquidación Danielis $240 ($140 Cash + $100 Binance)")

    # 4. Canje Cash -> PayPal 05/12 ($370.00 Cash Admin salida -> $357.00 PayPal neto + $13.00 comisión)
    ref_pp = "CANJE-PP-051226"
    if not _existe_pago(ref_pp, TipoMovimientoPago.EGRESO.value, inst_admin.id):
        g_com = FacturaGastoFiscal(
            razon_social="COMISION CAMBIO PAYPAL (JOEL CAMPOS / ANDREA / LUIS)",
            numero_factura=ref_pp,
            fecha_emision=date(2026, 12, 5),
            fecha_vencimiento=date(2026, 12, 5),
            categoria="OTROS",
            referencia_pago=ref_pp,
            es_deducible=True,
            monto_exento_bs=_q2(Decimal("13.00") * tasa_ref),
            alicuota_iva=Decimal("0.00"),
            monto_total_bs=_q2(Decimal("13.00") * tasa_ref),
            tasa_bcv_fecha=tasa_ref,
            monto_total_usd=Decimal("13.00"),
            monto_pagado_usd=Decimal("13.00"),
            estado="PAGADA",
            observaciones="Comisión cambio Cash/PayPal ($370.00 Cash -> $357.00 neto PayPal)",
            registrado_por_id=usuario_actual.id,
        )
        bd.add(g_com)
        bd.flush()
        _crear_pago(
            inst_admin,
            date(2026, 12, 5),
            TipoMovimientoPago.EGRESO.value,
            TipoDocumentoPago.TESORERIA.value,
            Decimal("370.00"),
            "CANJE_DIVISAS",
            g_com.id,
            "Canje Cash/PayPal",
            ref_pp,
            "Cambio Cash/PayPal Joel Campos (Andrea/Luis) $370 -> $357 neto PayPal",
        )
        _crear_pago(
            inst_paypal,
            date(2026, 12, 5),
            TipoMovimientoPago.INGRESO.value,
            TipoDocumentoPago.TESORERIA.value,
            Decimal("357.00"),
            "CANJE_DIVISAS",
            g_com.id,
            "Canje Cash/PayPal",
            ref_pp,
            "Ingreso neto $357.00 PayPal por cambio Cash/PayPal $370",
        )
        aplicados.append("Canje Cash -> PayPal ($370 -> $357 neto)")

    # 5. Adelanto sueldo ene27 Yeremy 05/12 ($300.00 Cash Admin)
    ref_yer = "CASH-ADEL-YEREMY-051226"
    if not _existe_pago(ref_yer, TipoMovimientoPago.EGRESO.value, inst_admin.id):
        yeremy = bd.query(Usuario).filter(Usuario.nombre.ilike("%YEREMY%")).first()
        yeremy_id = yeremy.id if yeremy is not None else usuario_actual.id
        p_yer = _crear_pago(
            inst_admin,
            date(2026, 12, 5),
            TipoMovimientoPago.EGRESO.value,
            TipoDocumentoPago.GASTO.value,
            Decimal("300.00"),
            "ADELANTO_SUELDO",
            None,
            "Adelanto de Sueldo",
            ref_yer,
            "Adelanto sueldo ene27 YEREMY (resta por cobrar $700)",
        )
        bd.add(
            PrestamoPersonal(
                usuario_id=yeremy_id,
                tipo="ADELANTO",
                fecha=date(2026, 12, 5),
                monto_original_usd=Decimal("300.00"),
                saldo_pendiente_usd=Decimal("300.00"),
                estado="PENDIENTE",
                pago_id=p_yer.id,
                referencia=ref_yer,
                nota="Adelanto sueldo ene27 Yeremy (resta por cobrar $700)",
                creado_por_id=usuario_actual.id,
            )
        )
        aplicados.append("Adelanto Yeremy $300.00")

    # 6. Gasto 11/12: Compra rollo térmico NIIMBOT ($10.00 Cash Admin)
    ref_niim = "CASH-NIIMBOT-111226"
    if not _existe_pago(ref_niim, TipoMovimientoPago.EGRESO.value, inst_admin.id):
        g_niim = FacturaGastoFiscal(
            razon_social="COMPRA ROLLO TERMICO IMPRESORA NIIMBOT",
            numero_factura=ref_niim,
            fecha_emision=date(2026, 12, 11),
            fecha_vencimiento=date(2026, 12, 11),
            categoria="OTROS",
            referencia_pago=ref_niim,
            es_deducible=True,
            monto_exento_bs=_q2(Decimal("10.00") * tasa_ref),
            alicuota_iva=Decimal("0.00"),
            monto_total_bs=_q2(Decimal("10.00") * tasa_ref),
            tasa_bcv_fecha=tasa_ref,
            monto_total_usd=Decimal("10.00"),
            monto_pagado_usd=Decimal("10.00"),
            estado="PAGADA",
            observaciones="Compra de rollo térmico para uso en impresora NIIMBOT (etiquetado mercancía)",
            registrado_por_id=usuario_actual.id,
        )
        bd.add(g_niim)
        bd.flush()
        _crear_pago(
            inst_admin,
            date(2026, 12, 11),
            TipoMovimientoPago.EGRESO.value,
            TipoDocumentoPago.GASTO.value,
            Decimal("10.00"),
            "GASTO",
            g_niim.id,
            "OTROS",
            ref_niim,
            g_niim.observaciones,
        )
        aplicados.append("Gasto Rollo NIIMBOT $10.00")

    bd.commit()

    # Calcular saldos finales en vivo
    def _saldo_inst(inst: InstrumentoFinanciero) -> float:
        pagos_i = (
            bd.query(Pago)
            .filter(Pago.instrumento_id == inst.id, Pago.anulado.is_(False))
            .all()
        )
        neto = Decimal("0")
        for p in pagos_i:
            m = Decimal(p.monto_moneda_origen or 0)
            neto += m if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value else -m
        return float(_q2(Decimal(inst.saldo_inicial or 0) + neto))

    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "movimientos_aplicados": aplicados,
        "saldos_actualizados": {
            "efectivo_admin_usd": _saldo_inst(inst_admin),
            "efectivo_free_market_usd": _saldo_inst(inst_fm),
            "paypal_usd": _saldo_inst(inst_paypal),
            "binance_usdt": _saldo_inst(inst_binance),
        },
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/conciliar-yeremy-dic-2026")
def conciliar_yeremy_dic_2026(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Conciliación integral e idempotente de Yeremy Bonilla (diciembre 2026):
    1. Normaliza los 5 equipos sin flag de consignación y devuelve los 24 Dell 3551 a DEVUELTO_CONSIGNANTE
       ($7,920.00 = 24 × $330) con Acta PDF DEV-CONS-20261215-0001.
    2. Reclasifica Pago #100 ($300 Cash del 05/12) de Adelanto de Sueldo a Abono CxP Yeremi (sin duplicar caja).
    3. Registra los 4 abonos en Binance USDT ($1,000 + $150 + $150 + $193.19 = $1,493.19).
    4. Deja la CxP Apertura Yeremi ($9,713.19) en $0.00 (PAGADA).
    5. Registra la MacBook Pro ($1,670.00 del 05/12) como CxC a Yeremy Bonilla.
    """
    import json
    from sqlalchemy import or_
    from sqlalchemy.orm import joinedload
    from app.modelos_admin import AuditLog, PrestamoPersonal
    from app.modelos_contabilidad import AsientoContable
    from app.modelos_finanzas import CuentaPorPagar
    from app.modelos_logistica import EstadoEquipo, HistorialProcesoEquipo
    from app.rutas.contabilidad import obtener_balance_general

    seriales_24 = [
        "DGJF7D3", "FWPSM53", "B0N24D3", "GT9Q8D3", "1MTTZ33", "92QL3D3",
        "6JGD7D3", "7R16M53", "G9CC6D3", "7M9RM53", "8JMWM53", "548V8D3",
        "7SWT8D3", "HPBSM53", "4YMTZ33", "460LM53", "1B696D3", "314Y8D3",
        "CK3B6D3", "7DXW8D3", "B5QSM53", "8XN5M53", "HNBSM53", "5VFV8D3",
    ]
    codigo_acta = "DEV-CONS-20261215-0001"
    fecha_dev = date(2026, 12, 15)
    acciones: list[str] = []

    # 1. Devolver los 24 equipos Dell 3551 a DEVUELTO_CONSIGNANTE
    equipos_24 = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(func.upper(Equipo.serial).in_(seriales_24))
        .all()
    )
    resumen_eqs: list[dict[str, Any]] = []
    devueltos_ahora = 0
    for eq in equipos_24:
        if not bool(eq.es_consignacion):
            eq.es_consignacion = True
            eq.consignante_nombre = "Jeremy"
            eq.costo_acordado_usd = Decimal("330.00")
            if not eq.costo_compra_usd or Decimal(eq.costo_compra_usd) <= 0:
                eq.costo_compra_usd = Decimal("330.00")
        estado_prev = eq.estado
        if eq.estado != EstadoEquipo.DEVUELTO_CONSIGNANTE.value:
            eq.estado = EstadoEquipo.DEVUELTO_CONSIGNANTE.value
            nota_dev = f"Devuelto al consignante ({codigo_acta}): Devolución de 24 Laptops Dell 3551 i5 10th 8/256 sin cargador"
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
            devueltos_ahora += 1
        resumen_eqs.append(
            {
                "id": eq.id,
                "serial": eq.serial,
                "modelo": eq.modelo or "",
                "configuracion": eq.configuracion or "",
                "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "",
                "consignante_nombre": "Yeremy Bonilla",
                "estado_anterior": estado_prev,
                "costo_acordado_usd": 330.0,
            }
        )

    if devueltos_ahora > 0:
        acciones.append(f"Devueltos {devueltos_ahora} equipos a DEVUELTO_CONSIGNANTE ({codigo_acta})")

    aud_ex = (
        bd.query(AuditLog)
        .filter(
            AuditLog.accion == "DEVOLVER_CONSIGNACION",
            AuditLog.entidad_id == codigo_acta,
        )
        .first()
    )
    if aud_ex is None:
        bd.add(
            AuditLog(
                usuario_id=usuario_actual.id,
                usuario_nombre=usuario_actual.nombre,
                rol=usuario_actual.rol,
                modulo="CONSIGNACIONES",
                accion="DEVOLVER_CONSIGNACION",
                entidad_id=codigo_acta,
                datos_anteriores_json=json.dumps({"cantidad": len(resumen_eqs)}, ensure_ascii=False),
                datos_nuevos_json=json.dumps(
                    {
                        "codigo_acta": codigo_acta,
                        "fecha": fecha_dev.isoformat(),
                        "consignante_nombre": "Yeremy Bonilla",
                        "motivo": "Devolución de 24 Laptops Dell 3551 i5 10th 8/256 sin cargador ($7,920.00)",
                        "recibido_por": "Yeremy Bonilla",
                        "entregado_por": usuario_actual.nombre,
                        "cantidad_equipos": len(resumen_eqs),
                        "equipos": resumen_eqs,
                    },
                    default=str,
                    ensure_ascii=False,
                ),
            )
        )
        acciones.append(f"Acta PDF generada: {codigo_acta}")

    # 2. Localizar CxP Apertura Yeremi ($9,713.19)
    cxp_y = (
        bd.query(CuentaPorPagar)
        .filter(CuentaPorPagar.referencia == "APERTURA-CXP-YEREMI-20261201")
        .first()
    )
    if cxp_y is None:
        raise HTTPException(status_code=404, detail="CxP APERTURA-CXP-YEREMI-20261201 no encontrada.")

    asiento_dev_ex = (
        bd.query(AsientoContable)
        .filter(AsientoContable.origen_id == codigo_acta)
        .first()
    )
    if asiento_dev_ex is None:
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=fecha_dev,
            descripcion="Devolución de 24 Laptops Dell 3551 en consignación a Yeremy Bonilla ($7,920.00)",
            origen_tipo="DEVOLUCION_CONSIGNACION",
            origen_id=codigo_acta,
            lineas=[
                {"cuenta_codigo": "2.1.01", "debe_usd": Decimal("7920.00"), "haber_usd": Decimal("0"), "nota": "Rebaja CxP Yeremi por 24 Dell 3551 devueltas"},
                {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": Decimal("7920.00"), "nota": "Ajuste apertura consignaciones devueltas"},
            ],
        )
        acciones.append("Asiento devolución 24 equipos ($7,920.00) registrado")

    # 3. Reclasificar Pago #100 ($300 Cash del 05/12) de Adelanto de Sueldo a Abono CxP Yeremi
    prestamo_y = (
        bd.query(PrestamoPersonal)
        .filter(PrestamoPersonal.referencia == "CASH-ADEL-YEREMY-051226")
        .first()
    )
    if prestamo_y is not None and prestamo_y.estado != "ANULADO":
        prestamo_y.estado = "ANULADO"
        prestamo_y.saldo_pendiente_usd = Decimal("0.00")
        prestamo_y.nota = "Reclasificado a Abono Cash CxP Yeremi (05/12/2026 · $300.00)"
        acciones.append(f"PrestamoPersonal #{prestamo_y.id} ($300) anulado por reclasificación a CxP")

    pago_100 = (
        bd.query(Pago)
        .filter(
            or_(
                Pago.id == 100,
                Pago.referencia == "CASH-ADEL-YEREMY-051226",
            )
        )
        .first()
    )
    if pago_100 is not None and pago_100.origen_tipo != "PAGO_CXP":
        pago_100.origen_tipo = "PAGO_CXP"
        pago_100.origen_id = cxp_y.id
        pago_100.categoria = "Abono CxP · Yeremi"
        pago_100.referencia = "CASH-CXP-YEREMY-051226"
        pago_100.nota = "ABONO EN CASH A CXP YEREMY (05/12/2026 · reclasificado desde adelanto)"
        acciones.append("Pago #100 ($300 Cash) reclasificado a Abono CxP Yeremi sin duplicar caja")

    # 4. Registrar los 4 abonos en USDT desde Binance (idempotentes por referencia)
    inst_binance = (
        bd.query(InstrumentoFinanciero)
        .filter(func.lower(InstrumentoFinanciero.nombre).like("%binance%"))
        .first()
    )
    if inst_binance is None:
        raise HTTPException(status_code=404, detail="Instrumento Binance no encontrado.")

    abonos_usdt = [
        {"fecha": date(2026, 12, 2), "monto": Decimal("1000.00"), "ref": "309760", "nota": "ABONO EN USDT CXP YEREMY"},
        {"fecha": date(2026, 12, 9), "monto": Decimal("150.00"), "ref": "169984", "nota": "ABONO EN USDT CXP YEREMY"},
        {"fecha": date(2026, 12, 9), "monto": Decimal("150.00"), "ref": "262080", "nota": "ABONO EN USDT CXP YEREMY"},
        {"fecha": date(2026, 12, 15), "monto": Decimal("193.19"), "ref": "338624", "nota": "PAGO FINAL CXP YEREMY EN USDT"},
    ]
    for ab in abonos_usdt:
        ex_p = (
            bd.query(Pago)
            .filter(
                Pago.instrumento_id == inst_binance.id,
                Pago.referencia == ab["ref"],
                Pago.anulado.is_(False),
            )
            .first()
        )
        if ex_p is None:
            p_new = Pago(
                fecha=ab["fecha"],
                tipo_movimiento=TipoMovimientoPago.EGRESO.value,
                instrumento_id=inst_binance.id,
                moneda="USDT",
                monto_moneda_origen=ab["monto"],
                usd_nominal=ab["monto"],
                usd_real=ab["monto"],
                referencia=ab["ref"],
                categoria="Abono CxP · Yeremi",
                nota=ab["nota"],
                origen_tipo="PAGO_CXP",
                origen_id=cxp_y.id,
                verificado_por_id=usuario_actual.id,
            )
            bd.add(p_new)
            bd.flush()
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=ab["fecha"],
                descripcion=f"{ab['nota']} (Ref {ab['ref']})",
                origen_tipo="PAGO_CXP",
                origen_id=f"CXP-YEREMY-{ab['ref']}",
                lineas=[
                    {"cuenta_codigo": "2.1.01", "debe_usd": ab["monto"], "haber_usd": Decimal("0"), "nota": f"Abono CxP Yeremi Ref {ab['ref']}"},
                    {"cuenta_codigo": "1.1.01", "debe_usd": Decimal("0"), "haber_usd": ab["monto"], "nota": f"Salida Binance USDT Ref {ab['ref']}"},
                ],
            )
            acciones.append(f"Abono Binance ${ab['monto']} (Ref {ab['ref']}) registrado")

    # 5. Saldar CxP Yeremi ($9,713.19 - $7,920.00 - $300.00 - $1,493.19 = $0.00)
    cxp_y.monto_pendiente_usd = Decimal("0.00")
    cxp_y.estado = "PAGADA"

    # 6. Registrar CxC MacBook Pro ($1,670.00 del 05/12/2026) a Yeremy Bonilla
    terc_y = (
        bd.query(Tercero)
        .filter(func.lower(Tercero.nombre).like("%yeremy%"))
        .first()
    )
    if terc_y is None:
        terc_y = Tercero(
            nombre="YEREMY BONILLA",
            tipo=TipoTercero.CLIENTE.value,
            documento="V-30603783",
            activo=True,
        )
        bd.add(terc_y)
        bd.flush()

    ref_mac = "CXC-MACBOOK-YEREMY-20261205"
    cxc_mac = (
        bd.query(CuentaPorCobrar)
        .filter(CuentaPorCobrar.nro_nota_anterior == ref_mac)
        .first()
    )
    if cxc_mac is None:
        cxc_mac = CuentaPorCobrar(
            venta_id=None,
            tipo=TipoCuentaPorCobrar.CLIENTE.value,
            cliente_id=terc_y.id,
            nro_nota_anterior=ref_mac,
            fecha_venta_original=date(2026, 12, 5),
            monto_original_usd=Decimal("1670.00"),
            saldo_pendiente_usd=Decimal("1670.00"),
            observaciones="MACBOOK PRO - LAPTOP ASIGNADA A YEREMY (05/12/2026) · Parte de pago cuenta por cobrar",
            estado=EstadoCuentaPorCobrar.PENDIENTE.value,
        )
        bd.add(cxc_mac)
        bd.flush()
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=date(2026, 12, 5),
            descripcion="CxC MacBook Pro asignada a Yeremy Bonilla ($1,670.00)",
            origen_tipo="CXC_YEREMY",
            origen_id=ref_mac,
            lineas=[
                {"cuenta_codigo": "1.1.02", "debe_usd": Decimal("1670.00"), "haber_usd": Decimal("0"), "nota": "CxC MacBook Pro Yeremy Bonilla"},
                {"cuenta_codigo": "3.1.01", "debe_usd": Decimal("0"), "haber_usd": Decimal("1670.00"), "nota": "Contrapartida asignación MacBook Pro Yeremy"},
            ],
        )
        acciones.append("CxC MacBook Pro Yeremy Bonilla ($1,670.00) registrada")

    bd.commit()

    def _saldo_inst_y(inst: InstrumentoFinanciero) -> float:
        pagos_i = (
            bd.query(Pago)
            .filter(Pago.instrumento_id == inst.id, Pago.anulado.is_(False))
            .all()
        )
        neto = Decimal("0")
        for p in pagos_i:
            m = Decimal(p.monto_moneda_origen or 0)
            neto += m if p.tipo_movimiento == TipoMovimientoPago.INGRESO.value else -m
        return float(_q2(Decimal(inst.saldo_inicial or 0) + neto))

    inst_admin = bd.query(InstrumentoFinanciero).filter(InstrumentoFinanciero.id == 5).first()
    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "acciones": acciones,
        "equipos_devueltos_total": len(resumen_eqs),
        "codigo_acta": codigo_acta,
        "acta_pdf_url": f"/api/admin/cxp/consignaciones/acta-devolucion/{codigo_acta}/pdf",
        "cxp_yeremi": {
            "id": cxp_y.id,
            "monto_original_usd": float(cxp_y.monto_original_usd),
            "monto_pendiente_usd": float(cxp_y.monto_pendiente_usd),
            "estado": cxp_y.estado,
        },
        "cxc_macbook_yeremy": {
            "id": cxc_mac.id,
            "cliente": terc_y.nombre,
            "monto_original_usd": float(cxc_mac.monto_original_usd),
            "saldo_pendiente_usd": float(cxc_mac.saldo_pendiente_usd),
            "estado": cxc_mac.estado,
        },
        "saldos_actualizados": {
            "binance_usdt": _saldo_inst_y(inst_binance),
            "efectivo_admin_usd": _saldo_inst_y(inst_admin) if inst_admin else None,
        },
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/limpiar-consignacion-yeremy-dic-2026")
def limpiar_consignacion_yeremy_dic_2026(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Limpieza final idempotente de la conciliación de Yeremy Bonilla:
    1. Elimina por completo el PrestamoPersonal #4 ($300 Cash reclasificado a CxP Yeremi).
    2. A los 9 Dell 3551 en stock (POR_PREPARAR) que corresponden a MegaLaptop les quita es_consignacion
       y les asigna el costo propio de MegaLaptop ($165.00).
    3. Al Dell 3551 vendido (44JR8D3) le mantiene el costo de Yeremy ($330.00) y le quita es_consignacion
       (ya liquidado dentro de CxP #2) para dejar la CxP total de consignaciones en $0.00.
    """
    from sqlalchemy import or_
    from app.modelos_admin import PrestamoPersonal
    from app.rutas.contabilidad import obtener_balance_general

    acciones: list[str] = []

    # 1. Eliminar por completo PrestamoPersonal #4 ($300 de Yeremy)
    pp_y = (
        bd.query(PrestamoPersonal)
        .filter(
            or_(
                PrestamoPersonal.id == 4,
                PrestamoPersonal.referencia == "CASH-ADEL-YEREMY-051226",
            )
        )
        .first()
    )
    if pp_y is not None:
        pp_id = pp_y.id
        bd.delete(pp_y)
        acciones.append(f"PrestamoPersonal #{pp_id} ($300 Yeremy) eliminado por completo")

    # 2. Los 9 Dell 3551 en stock (POR_PREPARAR) -> inventario propio MegaLaptop a $165.00
    seriales_9_propios = [
        "435W8D3", "GC9RM53", "9JVC7D3", "62ND7D3", "BKLL3D3",
        "3P2JM53", "5VYS8D3", "JPLL3D3", "BDYX8D3",
    ]
    eqs_9 = (
        bd.query(Equipo)
        .filter(func.upper(Equipo.serial).in_(seriales_9_propios))
        .all()
    )
    actualizados_9 = 0
    for eq in eqs_9:
        eq.es_consignacion = False
        eq.consignante_nombre = ""
        eq.costo_acordado_usd = None
        eq.costo_compra_usd = Decimal("165.00")
        eq.primer_costo_usd = Decimal("165.00")
        eq.costo_final_usd = Decimal("165.00")
        nota_ml = "Reclasificado a inventario propio MegaLaptop ($165.00) tras devolución de 24 equipos a Yeremy"
        if nota_ml not in (eq.nota or ""):
            eq.nota = f"{eq.nota} | {nota_ml}".strip(" |") if eq.nota else nota_ml
        actualizados_9 += 1
    if actualizados_9 > 0:
        acciones.append(f"{actualizados_9} equipos Dell 3551 en stock actualizados a inventario propio MegaLaptop ($165.00)")

    # 3. Equipo vendido 44JR8D3 -> mantiene costo de Yeremy ($330.00), quita es_consignacion (liquidado en CxP #2)
    eq_vend = bd.query(Equipo).filter(func.upper(Equipo.serial) == "44JR8D3").first()
    if eq_vend is not None:
        eq_vend.es_consignacion = False
        eq_vend.consignante_nombre = ""
        eq_vend.costo_compra_usd = Decimal("330.00")
        eq_vend.primer_costo_usd = Decimal("330.00")
        eq_vend.costo_final_usd = Decimal("330.00")
        nota_v = "Consignación Yeremy liquidada en CxP #2 ($330.00)"
        if nota_v not in (eq_vend.nota or ""):
            eq_vend.nota = f"{eq_vend.nota} | {nota_v}".strip(" |") if eq_vend.nota else nota_v
        acciones.append("44JR8D3 (VENDIDO) mantenido con costo Yeremy ($330.00) y liberado de CxP duplicada")

    bd.commit()

    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "acciones": acciones,
        "equipos_megalaptop_165": actualizados_9,
        "equipo_vendido_330": eq_vend.serial if eq_vend else None,
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/corregir-seriales-devolucion-yeremy")
def corregir_seriales_devolucion_yeremy(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Corrección idempotente 1-a-1 de 5 seriales en la devolución de consignación de Yeremy (DEV-CONS-20261215-0001).

    Reingresan a inventario propio MegaLaptop (POR_PREPARAR, $165.00):
      6JGD7D3, 7R16M53, 8XN5M53, G9CC6D3, 548V8D3
    Salen como devueltos a Yeremy (DEVUELTO_CONSIGNANTE, $330.00):
      3P2JM53, 7W2X8D3, 435W8D3, 63QSM53, BDYX8D3
    """
    import json
    from sqlalchemy import func
    from app.modelos_admin import AuditLog
    from app.modelos_logistica import (
        Equipo,
        EstadoEquipo,
        HistorialProcesoEquipo,
        MovimientoInventario,
        TipoMovimientoInventario,
    )
    from app.rutas.administracion import registrar_auditoria
    from app.rutas.contabilidad import obtener_balance_general

    seriales_reingresar = ["6JGD7D3", "7R16M53", "8XN5M53", "G9CC6D3", "548V8D3"]
    seriales_salir = ["3P2JM53", "7W2X8D3", "435W8D3", "63QSM53", "BDYX8D3"]
    codigo_acta = "DEV-CONS-20261215-0001"

    eqs_in = bd.query(Equipo).filter(func.upper(Equipo.serial).in_(seriales_reingresar)).all()
    eqs_out = bd.query(Equipo).filter(func.upper(Equipo.serial).in_(seriales_salir)).all()

    reingresados: list[str] = []
    for eq in eqs_in:
        est_ant = eq.estado
        eq.estado = EstadoEquipo.POR_PREPARAR.value
        eq.es_consignacion = False
        eq.consignante_nombre = ""
        eq.costo_acordado_usd = None
        eq.costo_compra_usd = Decimal("165.00")
        eq.primer_costo_usd = Decimal("165.00")
        eq.costo_final_usd = Decimal("165.00")
        nota_in = f"Reingresado a inventario propio MegaLaptop ($165.00) por corrección de seriales {codigo_acta}"
        if nota_in not in (eq.nota or ""):
            eq.nota = f"{eq.nota} | {nota_in}".strip(" |") if eq.nota else nota_in
        if est_ant != EstadoEquipo.POR_PREPARAR.value:
            bd.add(
                HistorialProcesoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=est_ant,
                    estado_nuevo=EstadoEquipo.POR_PREPARAR.value,
                    usuario_id=usuario_actual.id,
                    nota=nota_in,
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                    equipo_id=eq.id,
                    sucursal_id=eq.ubicacion_id,
                    cantidad=1,
                    costo_unitario_usd=Decimal("165.00"),
                    documento_ref=f"CORR-{codigo_acta}",
                    motivo=nota_in,
                    usuario_id=usuario_actual.id,
                )
            )
        reingresados.append(eq.serial)

    salidos: list[str] = []
    for eq in eqs_out:
        est_ant = eq.estado
        eq.estado = EstadoEquipo.DEVUELTO_CONSIGNANTE.value
        eq.es_consignacion = True
        eq.consignante_nombre = "Jeremy"
        eq.costo_acordado_usd = Decimal("330.00")
        eq.costo_compra_usd = Decimal("330.00")
        eq.primer_costo_usd = Decimal("330.00")
        eq.costo_final_usd = Decimal("330.00")
        nota_out = f"Devuelto a Yeremy Bonilla ({codigo_acta}) por corrección de seriales"
        if nota_out not in (eq.nota or ""):
            eq.nota = f"{eq.nota} | {nota_out}".strip(" |") if eq.nota else nota_out
        if est_ant != EstadoEquipo.DEVUELTO_CONSIGNANTE.value:
            bd.add(
                HistorialProcesoEquipo(
                    equipo_id=eq.id,
                    estado_anterior=est_ant,
                    estado_nuevo=EstadoEquipo.DEVUELTO_CONSIGNANTE.value,
                    usuario_id=usuario_actual.id,
                    nota=nota_out,
                )
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.BAJA.value,
                    equipo_id=eq.id,
                    sucursal_id=eq.ubicacion_id,
                    cantidad=1,
                    costo_unitario_usd=Decimal("330.00"),
                    documento_ref=codigo_acta,
                    motivo=nota_out,
                    usuario_id=usuario_actual.id,
                )
            )
        salidos.append(eq.serial)

    # Actualizar el registro del Acta DEV-CONS-20261215-0001 en AuditLog para que el PDF refleje los 24 seriales corregidos
    acta_actualizada = False
    aud_acta = (
        bd.query(AuditLog)
        .filter(
            AuditLog.accion == "DEVOLVER_CONSIGNACION",
            AuditLog.entidad_id == codigo_acta,
        )
        .order_by(AuditLog.id.desc())
        .first()
    )
    if aud_acta is not None and aud_acta.datos_nuevos_json:
        payload_acta = json.loads(aud_acta.datos_nuevos_json) if isinstance(aud_acta.datos_nuevos_json, str) else dict(aud_acta.datos_nuevos_json)
        set_in = {s.upper() for s in seriales_reingresar}
        equipos_acta = [
            e for e in (payload_acta.get("equipos") or [])
            if str(e.get("serial", "")).upper() not in set_in
        ]
        existentes_acta = {str(e.get("serial", "")).upper() for e in equipos_acta}
        for eq in eqs_out:
            if eq.serial.upper() not in existentes_acta:
                equipos_acta.append(
                    {
                        "id": eq.id,
                        "serial": eq.serial,
                        "modelo": eq.modelo or "Dell Inc. Precision 3551",
                        "ubicacion": eq.ubicacion.nombre if eq.ubicacion else "MegaLaptop",
                        "costo_acordado_usd": 330.0,
                    }
                )
        payload_acta["equipos"] = equipos_acta
        payload_acta["cantidad_equipos"] = len(equipos_acta)
        payload_acta["total_costo_acordado_usd"] = round(sum(float(e.get("costo_acordado_usd", 330.0)) for e in equipos_acta), 2)
        aud_acta.datos_nuevos_json = json.dumps(payload_acta, default=str, ensure_ascii=False)
        acta_actualizada = True

    registrar_auditoria(
        bd,
        usuario_actual,
        "INVENTARIO_CONSIGNACION",
        "CORR_SERIALES_YEREMY",
        codigo_acta,
        datos_anteriores={"salieron_por_error": seriales_reingresar},
        datos_nuevos={
            "reingresados_megalaptop": sorted(reingresados),
            "devueltos_yeremy": sorted(salidos),
            "acta_pdf_actualizada": acta_actualizada,
        },
    )
    bd.commit()

    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "reingresados_megalaptop": sorted(reingresados),
        "devueltos_yeremy": sorted(salidos),
        "acta_pdf_actualizada": acta_actualizada,
        "acta_pdf_url": f"/api/admin/cxp/consignaciones/acta-devolucion/{codigo_acta}/pdf",
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }


@enrutador.post("/asignar-costo-3551-sin-costo")
def asignar_costo_3551_sin_costo(
    usuario_actual: Usuario = Depends(requerir_admin),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Asigna de forma idempotente costo $165.00 a todas las Dell Precision 3551 sin costo (incluyendo VENDIDO) y actualiza VentaDetalle.costo_total_snapshot_usd."""
    from sqlalchemy import or_
    from app.modelos_finanzas import VentaDetalle
    from app.modelos_logistica import Equipo, EstadoEquipo
    from app.rutas.administracion import registrar_auditoria
    from app.rutas.contabilidad import obtener_balance_general

    costo_base = Decimal("165.00")
    eqs = (
        bd.query(Equipo)
        .filter(
            Equipo.modelo.ilike("%3551%"),
            Equipo.estado != EstadoEquipo.DEVUELTO_CONSIGNANTE.value,
            or_(Equipo.costo_compra_usd.is_(None), Equipo.costo_compra_usd <= Decimal("0")),
        )
        .order_by(Equipo.id.asc())
        .all()
    )

    actualizados: list[dict[str, Any]] = []
    ventas_detalle_actualizados = 0

    for eq in eqs:
        eq.costo_compra_usd = costo_base
        eq.primer_costo_usd = costo_base
        extras = (
            Decimal(eq.costo_flete_usd or 0)
            + Decimal(eq.costo_taller_usd or 0)
            + Decimal(eq.costo_componentes_usd or 0)
            + Decimal(eq.comision_preparacion_usd or 0)
        )
        eq.costo_final_usd = (costo_base + extras).quantize(Decimal("0.01"))
        nota_c = "Costo asignado $165.00 (lote Dell 3551 sin costo)"
        if nota_c not in (eq.nota or ""):
            eq.nota = f"{eq.nota} | {nota_c}".strip(" |") if eq.nota else nota_c

        dets = bd.query(VentaDetalle).filter(VentaDetalle.equipo_id == eq.id).all()
        for d in dets:
            if Decimal(d.costo_total_snapshot_usd or 0) <= Decimal("0"):
                d.costo_total_snapshot_usd = eq.costo_final_usd
                ventas_detalle_actualizados += 1

        actualizados.append(
            {
                "id": eq.id,
                "serial": eq.serial,
                "estado": eq.estado,
                "costo_compra_usd": float(eq.costo_compra_usd),
                "costo_final_usd": float(eq.costo_final_usd),
            }
        )

    if actualizados:
        registrar_auditoria(
            bd,
            usuario_actual,
            "INVENTARIO",
            "CORR_COSTO_3551",
            "DELL-3551-165",
            datos_anteriores={"cantidad_sin_costo": len(actualizados)},
            datos_nuevos={
                "costo_asignado_usd": 165.0,
                "equipos_actualizados": actualizados,
                "ventas_detalle_actualizados": ventas_detalle_actualizados,
            },
        )
    bd.commit()

    bal = obtener_balance_general(_usuario=usuario_actual, bd=bd)
    return {
        "ok": True,
        "cantidad_equipos": len(actualizados),
        "ventas_detalle_actualizados": ventas_detalle_actualizados,
        "equipos": actualizados,
        "balance_general": {
            "ecuacion_cuadrada": bal["ecuacion_cuadrada"],
            "diferencia_cuadre_usd": bal["diferencia_cuadre_usd"],
        },
    }
