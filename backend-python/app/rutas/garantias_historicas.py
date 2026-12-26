"""Módulo de Garantías (Estándar e Históricas — Equipos y Componentes Vendidos Antes del Sistema).
Reglas críticas:
- Cero impacto en ventas, caja y comisiones del mes actual.
- Vigencia automática de 180 días (6 meses) desde fecha_compra_original (America/Caracas).
- Excepción fuera de plazo (>180 días) exclusiva de DIRECCION / ADMINISTRACION con auditoría.
- Resolución por REPARADO / MANTENIMIENTO / CAMBIO_EQUIPO / CAMBIO_COMPONENTE con partida doble limpia.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.configuracion import configuracion
from app.modelos import CatalogoArticulo, RolUsuario, Sucursal, Usuario
from app.modelos_finanzas import Venta
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    MovimientoInventario,
    Tercero,
    TipoMovimientoInventario,
    TipoTercero,
)
from app.modelos_taller import (
    CasoPostventa,
    CasoRepuestoUsado,
    EstadoCasoPostventa,
    TipoCasoPostventa,
)
from app.rutas.administracion import registrar_auditoria
from app.rutas.contabilidad import crear_asiento_contable
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual
from app.utils.pdf_branding import construir_encabezado_corporativo, dibujar_marca_de_agua

enrutador = APIRouter(prefix="/api/garantias", tags=["Garantías e Históricas"])

DIAS_GARANTIA_ESTANDAR = 180
ROLES_EXCEPCION_PLAZO = {RolUsuario.DIRECCION.value, RolUsuario.ADMINISTRACION.value}


def _q2(v: Decimal | float | int | None) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _ahora_caracas() -> datetime:
    return datetime.now(ZoneInfo(configuracion.ZONA_HORARIA))


def _generar_numero_garantia(bd: Session, es_historica: bool) -> str:
    pref = "GH" if es_historica else "GT"
    hoy_s = _ahora_caracas().strftime("%Y%m%d")
    base = f"{pref}-{hoy_s}"
    ultimo = (
        bd.query(CasoPostventa)
        .filter(CasoPostventa.numero_caso.like(f"{base}-%"))
        .order_by(CasoPostventa.id.desc())
        .first()
    )
    seq = 1
    if ultimo is not None:
        try:
            seq = int(ultimo.numero_caso.rsplit("-", 1)[-1]) + 1
        except Exception:
            seq = 1
    cand = f"{base}-{seq:04d}"
    while bd.query(CasoPostventa).filter(CasoPostventa.numero_caso == cand).first() is not None:
        seq += 1
        cand = f"{base}-{seq:04d}"
    return cand


def _serializar_garantia(c: CasoPostventa, hoy: date) -> dict[str, Any]:
    dias_transcurridos: int | None = None
    vigencia_estado = "NO_APLICA"
    if c.fecha_compra_original is not None:
        dias_transcurridos = max(0, (hoy - c.fecha_compra_original).days)
        if dias_transcurridos <= DIAS_GARANTIA_ESTANDAR:
            vigencia_estado = "VIGENTE"
        elif c.excepcion_fuera_plazo:
            vigencia_estado = "EXCEPCION_APROBADA"
        else:
            vigencia_estado = "FUERA_DE_PLAZO"

    return {
        "id": c.id,
        "numero_caso": c.numero_caso,
        "tipo": c.tipo,
        "es_venta_historica": bool(c.es_venta_historica),
        "venta_id": c.venta_id,
        "tipo_item": c.tipo_item or "EQUIPO",
        "fecha_compra_original": c.fecha_compra_original.isoformat() if c.fecha_compra_original else None,
        "dias_transcurridos": dias_transcurridos,
        "vigencia_estado": vigencia_estado,
        "nro_nota_historica": c.nro_nota_historica or "",
        "serial_historico": c.serial_historico or "",
        "marca_modelo_historico": c.marca_modelo_historico or "",
        "descripcion_componente_historico": c.descripcion_componente_historico or "",
        "sucursal_venta_original": c.sucursal_venta_original or "",
        "trae_cargador": bool(c.trae_cargador),
        "excepcion_fuera_plazo": bool(c.excepcion_fuera_plazo),
        "sucursal_id": c.sucursal_id,
        "sucursal": c.sucursal.nombre if c.sucursal else "",
        "cliente_id": c.cliente_id,
        "cliente": c.cliente.nombre if c.cliente else "",
        "cliente_cedula": c.cliente.documento if c.cliente else "",
        "cliente_telefono": c.cliente.telefono if c.cliente else "",
        "equipo_id": c.equipo_id,
        "serial_o_codigo": c.serial_o_codigo,
        "descripcion_equipo": c.descripcion_equipo,
        "estado_fisico": c.estado_fisico,
        "falla_reportada": c.falla_reportada,
        "diagnostico": c.diagnostico,
        "trabajo_realizado": c.trabajo_realizado,
        "estado": c.estado,
        "resolucion_garantia": c.resolucion_garantia or "",
        "costo_garantia_usd": float(_q2(c.costo_garantia_usd)),
        "alerta_garantia": c.alerta_garantia or "",
        "fecha_ingreso": c.fecha_ingreso.isoformat() if c.fecha_ingreso else None,
        "fecha_cierre": c.fecha_cierre.isoformat() if c.fecha_cierre else None,
    }


class GarantiaCrearEntrada(BaseModel):
    es_venta_historica: bool = False
    venta_id: int | None = None
    sucursal_id: int | None = None
    cliente_id: int | None = None
    # Creación rápida de cliente si no existe cliente_id
    cliente_nombre: str | None = Field(default=None, max_length=160)
    cliente_cedula: str | None = Field(default=None, max_length=60)
    cliente_telefono: str | None = Field(default=None, max_length=60)
    # Datos ítem / compra
    tipo_item: Literal["EQUIPO", "COMPONENTE"] = "EQUIPO"
    equipo_id: int | None = None
    fecha_compra_original: date | None = None
    nro_nota_historica: str | None = Field(default=None, max_length=80)
    serial_historico: str | None = Field(default=None, max_length=100)
    marca_modelo_historico: str | None = Field(default=None, max_length=200)
    descripcion_componente_historico: str | None = Field(default=None, max_length=1000)
    sucursal_venta_original: str | None = Field(default=None, max_length=120)
    trae_cargador: bool = False
    excepcion_fuera_plazo: bool = False
    falla_reportada: str = Field(..., min_length=3, max_length=2000)
    estado_fisico: str = Field(default="", max_length=1000)


class GarantiaResolverEntrada(BaseModel):
    resolucion: Literal["REPARADO", "MANTENIMIENTO", "CAMBIO_EQUIPO", "CAMBIO_COMPONENTE"]
    diagnostico: str = Field(default="", max_length=2000)
    trabajo_realizado: str = Field(default="", max_length=2000)
    # Para REPARADO / MANTENIMIENTO (repuesto consumido opcional)
    repuesto_articulo_id: int | None = None
    repuesto_cantidad: int = Field(default=1, ge=1, le=50)
    # Para CAMBIO_EQUIPO (sustituto del inventario)
    equipo_sustituto_id: int | None = None
    # Cambio opcional de cargador al cambiar equipo (si el sustituto usa otro cargador)
    cargador_entregado_id: int | None = None
    cargador_devuelto_id: int | None = None
    cargador_devuelto_danado: bool = False
    # Para CAMBIO_COMPONENTE (sustituto del inventario)
    componente_sustituto_id: int | None = None
    componente_sustituto_cantidad: int = Field(default=1, ge=1, le=50)


@enrutador.get("")
def listar_garantias(
    solo_historicas: bool = Query(default=False),
    estado: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    q = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.cliente), joinedload(CasoPostventa.sucursal))
        .filter(CasoPostventa.tipo == TipoCasoPostventa.GARANTIA.value)
    )
    if solo_historicas:
        q = q.filter(CasoPostventa.es_venta_historica.is_(True))
    if estado and estado.strip():
        q = q.filter(func.upper(CasoPostventa.estado) == estado.strip().upper())

    casos = q.order_by(CasoPostventa.id.desc()).limit(200).all()
    salida = [_serializar_garantia(c, hoy) for c in casos]
    if busqueda and busqueda.strip():
        qb = busqueda.strip().lower()
        salida = [
            x
            for x in salida
            if qb in (
                f"{x['numero_caso']} {x['cliente']} {x['serial_o_codigo']} {x['serial_historico']} "
                f"{x['descripcion_equipo']} {x['nro_nota_historica']} {x['falla_reportada']}"
            ).lower()
        ]
    return salida


@enrutador.post("", status_code=status.HTTP_201_CREATED)
def crear_garantia(
    datos: GarantiaCrearEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Crea una garantía estándar (venta en sistema) o histórica (venta anterior al sistema).
    NO crea ventas, NO mueve caja y NO genera comisiones.
    """
    hoy = obtener_fecha_hoy()

    # 1. Resolver sucursal de recepción
    suc_id = datos.sucursal_id or usuario_actual.sucursal_id
    if suc_id is None:
        suc = bd.query(Sucursal).order_by(Sucursal.id.asc()).first()
        if suc is None:
            raise HTTPException(status_code=400, detail="No hay sucursales registradas en el sistema.")
        suc_id = suc.id

    # 2. Resolver o crear rápido el cliente
    cliente_id = datos.cliente_id
    if cliente_id is None and datos.cliente_nombre and datos.cliente_nombre.strip():
        nom_cli = datos.cliente_nombre.strip()
        doc_cli = (datos.cliente_cedula or "").strip()
        tel_cli = (datos.cliente_telefono or "").strip()
        cli_exist = None
        if doc_cli:
            cli_exist = bd.query(Tercero).filter(func.upper(Tercero.documento) == doc_cli.upper()).first()
        if cli_exist is None:
            cli_exist = Tercero(
                tipo=TipoTercero.CLIENTE.value,
                nombre=nom_cli,
                documento=doc_cli,
                telefono=tel_cli,
            )
            bd.add(cli_exist)
            bd.flush()
        cliente_id = cli_exist.id

    fecha_compra = datos.fecha_compra_original
    venta_obj: Venta | None = None
    eq_obj: Equipo | None = None
    serial_norm = (datos.serial_historico or "").strip().upper()

    if datos.es_venta_historica:
        if fecha_compra is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="La fecha de compra original es obligatoria para una garantía histórica.",
            )
        if datos.tipo_item == "EQUIPO" and not serial_norm:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El serial del equipo es obligatorio para una garantía histórica de tipo EQUIPO.",
            )
        if datos.tipo_item == "COMPONENTE" and not (datos.descripcion_componente_historico or "").strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Debes indicar la descripción del componente o accesorio.",
            )
    else:
        if datos.venta_id is not None:
            venta_obj = bd.query(Venta).filter(Venta.id == datos.venta_id).first()
            if venta_obj is None:
                raise HTTPException(status_code=404, detail="Venta no encontrada en el sistema.")
            fecha_compra = fecha_compra or venta_obj.fecha
            cliente_id = cliente_id or venta_obj.cliente_id
        if datos.equipo_id is not None:
            eq_obj = bd.query(Equipo).filter(Equipo.id == datos.equipo_id).first()
            if eq_obj is not None and not serial_norm:
                serial_norm = eq_obj.serial

    # 3. Validación estricta de vigencia (180 días = 6 meses)
    alerta_garantia: str | None = None
    excepcion_aprobada = False
    if fecha_compra is not None:
        dias = max(0, (hoy - fecha_compra).days)
        if dias > DIAS_GARANTIA_ESTANDAR:
            if not datos.excepcion_fuera_plazo:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Garantía fuera de plazo: han transcurrido {dias} días desde la compra "
                        f"({fecha_compra.isoformat()}), superando los {DIAS_GARANTIA_ESTANDAR} días (6 meses). "
                        "Requiere aprobación de Dirección o Administración (excepcion_fuera_plazo=true)."
                    ),
                )
            if usuario_actual.rol not in ROLES_EXCEPCION_PLAZO:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Solo Dirección o Administración puede autorizar una excepción de garantía fuera de los 6 meses.",
                )
            excepcion_aprobada = True
            alerta_garantia = f"EXCEPCIÓN FUERA DE PLAZO ({dias} días) autorizada por {usuario_actual.nombre}"
        else:
            alerta_garantia = f"VIGENTE ({dias} días de 180)"

    desc_item = (
        (datos.marca_modelo_historico or "").strip()
        if datos.tipo_item == "EQUIPO"
        else (datos.descripcion_componente_historico or "").strip()
    )
    if not desc_item and eq_obj is not None:
        desc_item = eq_obj.modelo or "Equipo"
    if not desc_item:
        desc_item = "Ítem en garantía"

    numero = _generar_numero_garantia(bd, datos.es_venta_historica)
    caso = CasoPostventa(
        numero_caso=numero,
        tipo=TipoCasoPostventa.GARANTIA.value,
        sucursal_id=suc_id,
        cliente_id=cliente_id,
        equipo_id=eq_obj.id if eq_obj else None,
        serial_o_codigo=serial_norm or (datos.nro_nota_historica or "SIN-SERIAL"),
        descripcion_equipo=desc_item[:255],
        tipo_marca_color=(datos.marca_modelo_historico or "")[:160],
        accesorios_recibidos="Cargador incluido" if datos.trae_cargador else "Sin cargador",
        estado_fisico=datos.estado_fisico.strip(),
        falla_reportada=datos.falla_reportada.strip(),
        estado=EstadoCasoPostventa.RECIBIDO.value,
        alerta_garantia=alerta_garantia,
        es_venta_historica=bool(datos.es_venta_historica),
        venta_id=venta_obj.id if venta_obj else None,
        tipo_item=datos.tipo_item,
        fecha_compra_original=fecha_compra,
        nro_nota_historica=(datos.nro_nota_historica or "").strip() or None,
        serial_historico=serial_norm or None,
        marca_modelo_historico=(datos.marca_modelo_historico or "").strip() or None,
        descripcion_componente_historico=(datos.descripcion_componente_historico or "").strip() or None,
        sucursal_venta_original=(datos.sucursal_venta_original or "").strip() or None,
        trae_cargador=bool(datos.trae_cargador),
        excepcion_fuera_plazo=excepcion_aprobada,
    )
    bd.add(caso)
    bd.flush()

    if excepcion_aprobada:
        registrar_auditoria(
            bd,
            usuario_actual,
            "GARANTIAS",
            "EXCEPCION_GARANTIA_FUERA_PLAZO",
            caso.numero_caso,
            None,
            {
                "es_venta_historica": bool(caso.es_venta_historica),
                "fecha_compra_original": fecha_compra.isoformat() if fecha_compra else None,
                "serial_historico": caso.serial_historico,
                "autorizado_por": usuario_actual.nombre,
            },
        )

    bd.commit()
    caso_full = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.cliente), joinedload(CasoPostventa.sucursal))
        .filter(CasoPostventa.id == caso.id)
        .first()
    )
    return _serializar_garantia(caso_full, hoy)


@enrutador.patch("/{garantia_id}/resolver")
def resolver_garantia(
    garantia_id: int,
    datos: GarantiaResolverEntrada,
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Resuelve una garantía (estándar o histórica) sin alterar ingresos por ventas ni comisiones."""
    hoy = obtener_fecha_hoy()
    caso = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.cliente), joinedload(CasoPostventa.sucursal))
        .filter(CasoPostventa.id == garantia_id, CasoPostventa.tipo == TipoCasoPostventa.GARANTIA.value)
        .first()
    )
    if caso is None:
        raise HTTPException(status_code=404, detail="Garantía no encontrada.")
    if caso.estado == EstadoCasoPostventa.ENTREGADO.value:
        raise HTTPException(status_code=400, detail="Esta garantía ya fue resuelta y entregada.")

    costo_garantia = Decimal("0.00")
    equipo_hospital_id: int | None = None

    if datos.resolucion in ("REPARADO", "MANTENIMIENTO"):
        if datos.repuesto_articulo_id is not None:
            art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.repuesto_articulo_id).first()
            if art is None:
                raise HTTPException(status_code=404, detail="Repuesto no encontrado en catálogo.")
            stock_disp = int(
                bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
                .filter(
                    MovimientoInventario.articulo_id == art.id,
                    MovimientoInventario.equipo_id.is_(None),
                )
                .scalar()
                or 0
            )
            if stock_disp < datos.repuesto_cantidad:
                raise HTTPException(
                    status_code=400,
                    detail=f"Stock insuficiente para '{art.sku}' (disponible: {stock_disp}).",
                )
            # Costo unitario de referencia
            ult_mov = (
                bd.query(MovimientoInventario)
                .filter(
                    MovimientoInventario.articulo_id == art.id,
                    MovimientoInventario.cantidad > 0,
                    MovimientoInventario.costo_unitario_usd > 0,
                )
                .order_by(MovimientoInventario.id.desc())
                .first()
            )
            costo_u = _q2(ult_mov.costo_unitario_usd if ult_mov else Decimal("0"))
            costo_garantia = _q2(costo_u * Decimal(datos.repuesto_cantidad))
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TALLER.value,
                    articulo_id=art.id,
                    sucursal_id=caso.sucursal_id,
                    cantidad=-int(datos.repuesto_cantidad),
                    costo_unitario_usd=costo_u,
                    documento_ref=caso.numero_caso,
                    motivo=f"Repuesto consumido en garantía {caso.numero_caso}",
                    usuario_id=usuario_actual.id,
                )
            )
            bd.add(
                CasoRepuestoUsado(
                    caso_id=caso.id,
                    articulo_id=art.id,
                    cantidad=int(datos.repuesto_cantidad),
                    costo_unitario_usd=costo_u,
                )
            )
            if costo_garantia > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=hoy,
                    descripcion=f"Costo repuesto garantía {caso.numero_caso}",
                    origen_tipo="GARANTIA_HISTORICA",
                    origen_id=caso.numero_caso,
                    lineas=[
                        {"cuenta_codigo": "6.1.03", "debe_usd": costo_garantia, "haber_usd": Decimal("0"), "nota": f"Gasto por garantía {caso.numero_caso}"},
                        {"cuenta_codigo": "1.1.05", "debe_usd": Decimal("0"), "haber_usd": costo_garantia, "nota": f"Salida repuesto {art.sku}"},
                    ],
                )

    elif datos.resolucion == "CAMBIO_EQUIPO":
        if datos.equipo_sustituto_id is None:
            raise HTTPException(
                status_code=400,
                detail="Debes indicar equipo_sustituto_id para resolver por CAMBIO_EQUIPO.",
            )
        eq_sust = bd.query(Equipo).filter(Equipo.id == datos.equipo_sustituto_id).first()
        if eq_sust is None:
            raise HTTPException(status_code=404, detail="Equipo sustituto no encontrado.")
        if eq_sust.estado not in (EstadoEquipo.LISTO.value, "DISPONIBLE"):
            raise HTTPException(
                status_code=400,
                detail=f"El equipo sustituto {eq_sust.serial} no está disponible (estado actual: {eq_sust.estado}).",
            )

        # 1. Ingresar equipo dañado al inventario en estado HOSPITAL
        sn_danado = (caso.serial_historico or caso.serial_o_codigo or f"GH-{caso.id}").strip().upper()
        eq_danado = bd.query(Equipo).filter(func.upper(Equipo.serial) == sn_danado).first()
        nota_hosp = f"Ingreso por cambio de garantía histórica ({caso.numero_caso})"
        if eq_danado is None:
            eq_danado = Equipo(
                serial=sn_danado,
                modelo=caso.marca_modelo_historico or caso.descripcion_equipo or "Equipo garantía histórica",
                configuracion="Ingreso por cambio de garantía histórica",
                ubicacion_id=caso.sucursal_id,
                estado=EstadoEquipo.HOSPITAL.value,
                costo_compra_usd=Decimal("0.00"),
                primer_costo_usd=Decimal("0.00"),
                costo_final_usd=Decimal("0.00"),
                precio_promo_usd=Decimal("0.00"),
                fecha_recepcion=hoy,
                nota=nota_hosp,
            )
            bd.add(eq_danado)
            bd.flush()
        else:
            eq_danado.estado = EstadoEquipo.HOSPITAL.value
            eq_danado.ubicacion_id = caso.sucursal_id
            eq_danado.nota = f"{eq_danado.nota} | {nota_hosp}".strip(" |")
        equipo_hospital_id = eq_danado.id
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                equipo_id=eq_danado.id,
                sucursal_id=caso.sucursal_id,
                cantidad=1,
                costo_unitario_usd=Decimal("0.00"),
                documento_ref=caso.numero_caso,
                motivo=nota_hosp,
                usuario_id=usuario_actual.id,
            )
        )

        # 2. Descontar equipo sustituto del stock y contabilizar su costo en Gasto por Garantías (sin venta)
        costo_sust = _q2(
            eq_sust.costo_final_usd
            if (eq_sust.costo_final_usd and Decimal(eq_sust.costo_final_usd) > 0)
            else Decimal(eq_sust.costo_compra_usd or 0)
        )
        costo_garantia = costo_sust
        eq_sust.estado = "ENTREGADO_GARANTIA"
        eq_sust.nota = f"{eq_sust.nota} | Entregado como sustituto en garantía {caso.numero_caso}".strip(" |")
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                equipo_id=eq_sust.id,
                sucursal_id=eq_sust.ubicacion_id,
                cantidad=-1,
                costo_unitario_usd=costo_sust,
                documento_ref=caso.numero_caso,
                motivo=f"Entrega sustituto por garantía {caso.numero_caso}",
                usuario_id=usuario_actual.id,
            )
        )
        if costo_garantia > 0:
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=hoy,
                descripcion=f"Cambio de equipo por garantía {caso.numero_caso} (Sustituto {eq_sust.serial})",
                origen_tipo="GARANTIA_HISTORICA",
                origen_id=caso.numero_caso,
                lineas=[
                    {"cuenta_codigo": "6.1.03", "debe_usd": costo_garantia, "haber_usd": Decimal("0"), "nota": f"Gasto por garantía {caso.numero_caso}"},
                    {"cuenta_codigo": "1.1.03", "debe_usd": Decimal("0"), "haber_usd": costo_garantia, "nota": f"Baja inventario equipo sustituto {eq_sust.serial}"},
                ],
            )

        # 3. Cambio opcional de cargador (si el equipo sustituto usa un cargador distinto)
        notas_cargador: list[str] = []
        if datos.cargador_entregado_id is not None:
            carg_ent = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.cargador_entregado_id).first()
            if carg_ent is None:
                raise HTTPException(status_code=404, detail="Cargador entregado no encontrado en el catálogo.")
            stock_carg = int(
                bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
                .filter(
                    MovimientoInventario.articulo_id == carg_ent.id,
                    MovimientoInventario.equipo_id.is_(None),
                )
                .scalar()
                or 0
            )
            if stock_carg < 1:
                raise HTTPException(
                    status_code=400,
                    detail=f"Stock insuficiente del cargador '{carg_ent.sku}' (disponible: {stock_carg}).",
                )
            ult_mov_ce = (
                bd.query(MovimientoInventario)
                .filter(
                    MovimientoInventario.articulo_id == carg_ent.id,
                    MovimientoInventario.cantidad > 0,
                    MovimientoInventario.costo_unitario_usd > 0,
                )
                .order_by(MovimientoInventario.id.desc())
                .first()
            )
            costo_ce = _q2(ult_mov_ce.costo_unitario_usd if ult_mov_ce else Decimal("0"))
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TALLER.value,
                    articulo_id=carg_ent.id,
                    sucursal_id=caso.sucursal_id,
                    cantidad=-1,
                    costo_unitario_usd=costo_ce,
                    documento_ref=caso.numero_caso,
                    motivo=f"Cargador entregado por cambio de equipo en garantía {caso.numero_caso}",
                    usuario_id=usuario_actual.id,
                )
            )
            costo_garantia = _q2(costo_garantia + costo_ce)
            notas_cargador.append(f"Cargador entregado: {carg_ent.sku} ({carg_ent.descripcion})")
            if costo_ce > 0:
                crear_asiento_contable(
                    bd=bd,
                    usuario=usuario_actual,
                    fecha_op=hoy,
                    descripcion=f"Cargador entregado por cambio de equipo {caso.numero_caso} ({carg_ent.sku})",
                    origen_tipo="GARANTIA_HISTORICA",
                    origen_id=f"{caso.numero_caso}-CARG-ENT",
                    lineas=[
                        {"cuenta_codigo": "6.1.03", "debe_usd": costo_ce, "haber_usd": Decimal("0"), "nota": f"Gasto cargador garantía {caso.numero_caso}"},
                        {"cuenta_codigo": "1.1.05", "debe_usd": Decimal("0"), "haber_usd": costo_ce, "nota": f"Salida cargador {carg_ent.sku}"},
                    ],
                )

        if datos.cargador_devuelto_id is not None:
            carg_dev = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.cargador_devuelto_id).first()
            if carg_dev is None:
                raise HTTPException(status_code=404, detail="Cargador devuelto no encontrado en el catálogo.")
            ult_mov_cd = (
                bd.query(MovimientoInventario)
                .filter(
                    MovimientoInventario.articulo_id == carg_dev.id,
                    MovimientoInventario.cantidad > 0,
                    MovimientoInventario.costo_unitario_usd > 0,
                )
                .order_by(MovimientoInventario.id.desc())
                .first()
            )
            costo_cd = _q2(ult_mov_cd.costo_unitario_usd if ult_mov_cd else Decimal("0"))
            if datos.cargador_devuelto_danado:
                from app.rutas.componentes_danados import registrar_componente_danado_interno

                registrar_componente_danado_interno(
                    bd,
                    usuario_id=usuario_actual.id,
                    sucursal_id=caso.sucursal_id,
                    descripcion=carg_dev.descripcion or "Cargador devuelto dañado",
                    cantidad=1,
                    origen="GARANTIA",
                    motivo_falla=f"Cargador devuelto dañado en cambio de equipo ({caso.numero_caso})",
                    articulo_id=carg_dev.id,
                    sku=carg_dev.sku or "",
                    equipo_id=equipo_hospital_id,
                    serial_equipo=caso.serial_o_codigo or "",
                    documento_ref=caso.numero_caso,
                    descontado_stock=False,
                    costo_unitario_usd=costo_cd,
                )
                notas_cargador.append(f"Cargador devuelto (DAÑADO → Almacén Dañados): {carg_dev.sku}")
            else:
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.AJUSTE_POSITIVO.value,
                        articulo_id=carg_dev.id,
                        sucursal_id=caso.sucursal_id,
                        cantidad=1,
                        costo_unitario_usd=costo_cd,
                        documento_ref=caso.numero_caso,
                        motivo=f"Reingreso cargador bueno por cambio de equipo en garantía {caso.numero_caso}",
                        usuario_id=usuario_actual.id,
                    )
                )
                notas_cargador.append(f"Cargador devuelto (reingreso stock): {carg_dev.sku}")
                if costo_cd > 0:
                    crear_asiento_contable(
                        bd=bd,
                        usuario=usuario_actual,
                        fecha_op=hoy,
                        descripcion=f"Reingreso cargador por cambio de equipo {caso.numero_caso} ({carg_dev.sku})",
                        origen_tipo="GARANTIA_HISTORICA",
                        origen_id=f"{caso.numero_caso}-CARG-DEV",
                        lineas=[
                            {"cuenta_codigo": "1.1.05", "debe_usd": costo_cd, "haber_usd": Decimal("0"), "nota": f"Reingreso cargador {carg_dev.sku}"},
                            {"cuenta_codigo": "6.1.03", "debe_usd": Decimal("0"), "haber_usd": costo_cd, "nota": f"Compensación cargador devuelto {caso.numero_caso}"},
                        ],
                    )
        if notas_cargador:
            sufijo_carg = " | ".join(notas_cargador)
            datos.trabajo_realizado = (
                f"{datos.trabajo_realizado.strip()} | {sufijo_carg}"
                if datos.trabajo_realizado.strip()
                else sufijo_carg
            )

    elif datos.resolucion == "CAMBIO_COMPONENTE":
        if datos.componente_sustituto_id is None:
            raise HTTPException(
                status_code=400,
                detail="Debes indicar componente_sustituto_id para resolver por CAMBIO_COMPONENTE.",
            )
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == datos.componente_sustituto_id).first()
        if art is None:
            raise HTTPException(status_code=404, detail="Componente sustituto no encontrado.")
        stock_disp = int(
            bd.query(func.coalesce(func.sum(MovimientoInventario.cantidad), 0))
            .filter(
                MovimientoInventario.articulo_id == art.id,
                MovimientoInventario.equipo_id.is_(None),
            )
            .scalar()
            or 0
        )
        if stock_disp < datos.componente_sustituto_cantidad:
            raise HTTPException(
                status_code=400,
                detail=f"Stock insuficiente para '{art.sku}' (disponible: {stock_disp}).",
            )
        ult_mov = (
            bd.query(MovimientoInventario)
            .filter(
                MovimientoInventario.articulo_id == art.id,
                MovimientoInventario.cantidad > 0,
                MovimientoInventario.costo_unitario_usd > 0,
            )
            .order_by(MovimientoInventario.id.desc())
            .first()
        )
        costo_u = _q2(ult_mov.costo_unitario_usd if ult_mov else Decimal("0"))
        costo_garantia = _q2(costo_u * Decimal(datos.componente_sustituto_cantidad))
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=art.id,
                sucursal_id=caso.sucursal_id,
                cantidad=-int(datos.componente_sustituto_cantidad),
                costo_unitario_usd=costo_u,
                documento_ref=caso.numero_caso,
                motivo=f"Entrega componente sustituto garantía {caso.numero_caso}",
                usuario_id=usuario_actual.id,
            )
        )
        # Ingresar la pieza dañada retirada al Almacén de Componentes Dañados
        from app.rutas.componentes_danados import registrar_componente_danado_interno

        registrar_componente_danado_interno(
            bd,
            usuario_id=usuario_actual.id,
            sucursal_id=caso.sucursal_id,
            descripcion=(
                getattr(caso, "descripcion_componente_historico", None)
                or art.descripcion
                or "Componente dañado (Garantía Histórica)"
            ),
            cantidad=int(datos.componente_sustituto_cantidad),
            origen="GARANTIA",
            motivo_falla=(caso.falla_reportada or datos.diagnostico or f"Cambio garantía {caso.numero_caso}")[:480],
            articulo_id=art.id,
            sku=art.sku or "",
            equipo_id=caso.equipo_id,
            serial_equipo=caso.serial_o_codigo or "",
            documento_ref=caso.numero_caso,
            descontado_stock=False,
            costo_unitario_usd=costo_u,
        )
        if costo_garantia > 0:
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=hoy,
                descripcion=f"Cambio de componente por garantía {caso.numero_caso} ({art.sku})",
                origen_tipo="GARANTIA_HISTORICA",
                origen_id=caso.numero_caso,
                lineas=[
                    {"cuenta_codigo": "6.1.03", "debe_usd": costo_garantia, "haber_usd": Decimal("0"), "nota": f"Gasto por garantía {caso.numero_caso}"},
                    {"cuenta_codigo": "1.1.05", "debe_usd": Decimal("0"), "haber_usd": costo_garantia, "nota": f"Baja inventario componente sustituto {art.sku}"},
                ],
            )

    caso.diagnostico = datos.diagnostico.strip() or caso.diagnostico
    caso.trabajo_realizado = datos.trabajo_realizado.strip() or f"Resuelto por {datos.resolucion}"
    caso.resolucion_garantia = datos.resolucion
    caso.costo_garantia_usd = costo_garantia
    caso.estado = EstadoCasoPostventa.ENTREGADO.value
    caso.fecha_cierre = _ahora_caracas()

    registrar_auditoria(
        bd,
        usuario_actual,
        "GARANTIAS",
        "RESOLVER_GARANTIA",
        caso.numero_caso,
        None,
        {
            "resolucion": datos.resolucion,
            "es_venta_historica": bool(caso.es_venta_historica),
            "costo_garantia_usd": float(costo_garantia),
            "equipo_hospital_id": equipo_hospital_id,
        },
    )
    bd.commit()
    res = _serializar_garantia(caso, hoy)
    res["equipo_hospital_id"] = equipo_hospital_id
    return res


@enrutador.get("/{garantia_id}/pdf")
def generar_comprobante_garantia_pdf(
    garantia_id: int,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> Response:
    """Genera Comprobante de Recepción de Garantía (PDF) con etiqueta GARANTÍA HISTÓRICA cuando aplica."""
    hoy = obtener_fecha_hoy()
    caso = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.cliente), joinedload(CasoPostventa.sucursal))
        .filter(CasoPostventa.id == garantia_id, CasoPostventa.tipo == TipoCasoPostventa.GARANTIA.value)
        .first()
    )
    if caso is None:
        raise HTTPException(status_code=404, detail="Garantía no encontrada.")

    datos = _serializar_garantia(caso, hoy)

    # Buscar equipos / componentes / cargadores entregados o reingresados en este caso
    movs_caso = (
        bd.query(MovimientoInventario)
        .options(
            joinedload(MovimientoInventario.equipo),
            joinedload(MovimientoInventario.articulo),
        )
        .filter(MovimientoInventario.documento_ref == caso.numero_caso)
        .order_by(MovimientoInventario.id.asc())
        .all()
    )
    equipos_entregados: list[str] = []
    articulos_entregados: list[str] = []
    articulos_devueltos: list[str] = []
    for mv in movs_caso:
        if mv.equipo is not None and int(mv.cantidad or 0) < 0:
            eq_e = mv.equipo
            specs_partes = []
            if (eq_e.configuracion or "").strip():
                specs_partes.append(eq_e.configuracion.strip())
            else:
                if getattr(eq_e, "ram_detectada", None):
                    specs_partes.append(str(eq_e.ram_detectada).strip())
                elif getattr(eq_e, "ram_gb", None):
                    specs_partes.append(f"{eq_e.ram_gb}GB RAM")
                if getattr(eq_e, "disco_detectado", None):
                    specs_partes.append(str(eq_e.disco_detectado).strip())
                elif getattr(eq_e, "ssd_gb", None):
                    specs_partes.append(f"{eq_e.ssd_gb}GB SSD")
            specs_txt = f" · Specs: {' / '.join(specs_partes)}" if specs_partes else ""
            equipos_entregados.append(
                f"<b>{eq_e.modelo or 'Equipo'}</b> · Serial: <b>{eq_e.serial}</b>{specs_txt}"
            )
        elif mv.articulo is not None and int(mv.cantidad or 0) < 0:
            cant_abs = abs(int(mv.cantidad or 0))
            articulos_entregados.append(
                f"{cant_abs}× <b>{mv.articulo.sku}</b> — {mv.articulo.descripcion}"
            )
        elif mv.articulo is not None and int(mv.cantidad or 0) > 0:
            cant_abs = abs(int(mv.cantidad or 0))
            articulos_devueltos.append(
                f"{cant_abs}× {mv.articulo.sku} — {mv.articulo.descripcion}"
            )

    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=letter,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
    )
    ancho_util = letter[0] - 1.2 * inch

    etiqueta = "GARANTÍA HISTÓRICA" if datos["es_venta_historica"] else "GARANTÍA DE SISTEMA"
    es_resuelta = datos["estado"] == EstadoCasoPostventa.ENTREGADO.value
    titulo_pref = (
        "COMPROBANTE DE CAMBIO / RESOLUCIÓN DE GARANTÍA"
        if es_resuelta
        else "COMPROBANTE DE RECEPCIÓN DE GARANTÍA"
    )
    titulo = f"{titulo_pref} — {datos['numero_caso']}  [{etiqueta}]"
    sub = f"Sede: {datos['sucursal'] or 'Principal'} · Fecha emisión: {_ahora_caracas().strftime('%d/%m/%Y %I:%M %p')} (America/Caracas)"

    estilo_txt = ParagraphStyle("GarTxt", fontName="Helvetica", fontSize=9, leading=12, textColor=colors.HexColor("#0F172A"))
    estilo_lbl = ParagraphStyle("GarLbl", fontName="Helvetica-Bold", fontSize=9, leading=12, textColor=colors.HexColor("#1F3673"))
    estilo_dest = ParagraphStyle("GarDest", fontName="Helvetica", fontSize=9.5, leading=13, textColor=colors.HexColor("#064E3B"))
    estilo_dest_lbl = ParagraphStyle("GarDestLbl", fontName="Helvetica-Bold", fontSize=9.5, leading=13, textColor=colors.HexColor("#065F46"))

    story: list[Any] = construir_encabezado_corporativo(
        titulo,
        subtitulo=sub,
        sede=datos["sucursal"] or None,
        tipo_documento="GARANTIA",
        ancho_util=ancho_util,
    )

    filas = [
        [Paragraph("Tipo de Garantía:", estilo_lbl), Paragraph(f"<b>{etiqueta}</b> · Vigencia: {datos['vigencia_estado']}", estilo_txt)],
        [Paragraph("Cliente:", estilo_lbl), Paragraph(f"{datos['cliente'] or '—'} · Doc: {datos['cliente_cedula'] or '—'} · Tel: {datos['cliente_telefono'] or '—'}", estilo_txt)],
        [Paragraph("Compra Original:", estilo_lbl), Paragraph(f"Fecha: {datos['fecha_compra_original'] or '—'} ({datos['dias_transcurridos'] if datos['dias_transcurridos'] is not None else '—'} días) · Nota/Ref: {datos['nro_nota_historica'] or '—'} · Sede: {datos['sucursal_venta_original'] or '—'}", estilo_txt)],
        [Paragraph("Ítem Recibido (Defectuoso):", estilo_lbl), Paragraph(f"{datos['tipo_item']} · {datos['descripcion_equipo']}", estilo_txt)],
        [Paragraph("Serial / Código Recibido:", estilo_lbl), Paragraph(datos["serial_historico"] or datos["serial_o_codigo"] or "—", estilo_txt)],
        [Paragraph("Cargador / Accesorios:", estilo_lbl), Paragraph("Trae cargador: SÍ" if datos["trae_cargador"] else "Trae cargador: NO", estilo_txt)],
        [Paragraph("Falla Reportada:", estilo_lbl), Paragraph(datos["falla_reportada"] or "—", estilo_txt)],
        [Paragraph("Estado Físico / Obs.:", estilo_lbl), Paragraph(datos["estado_fisico"] or "Sin observaciones físicas", estilo_txt)],
        [Paragraph("Estado / Resolución:", estilo_lbl), Paragraph(f"<b>{datos['estado']}</b>" + (f" · <b>{datos['resolucion_garantia']}</b>" if datos["resolucion_garantia"] else ""), estilo_txt)],
    ]
    if datos.get("diagnostico"):
        filas.append([Paragraph("Diagnóstico Técnico:", estilo_lbl), Paragraph(datos["diagnostico"], estilo_txt)])
    if datos.get("trabajo_realizado"):
        filas.append([Paragraph("Detalle / Solución:", estilo_lbl), Paragraph(datos["trabajo_realizado"], estilo_txt)])
    if datos.get("fecha_cierre"):
        filas.append([Paragraph("Fecha de Entrega:", estilo_lbl), Paragraph(str(datos["fecha_cierre"])[:19].replace("T", " "), estilo_txt)])

    tabla = Table(filas, colWidths=[1.9 * inch, ancho_util - 1.9 * inch])
    tabla.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EDF3FA")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.append(tabla)

    # Bloque destacado con el equipo y/o componentes entregados al cliente (soporte cliente y empresa)
    if equipos_entregados or articulos_entregados or articulos_devueltos:
        story.append(Spacer(1, 12))
        filas_ent: list[list[Any]] = []
        if equipos_entregados:
            filas_ent.append([
                Paragraph("Equipo Entregado al Cliente (Sustituto):", estilo_dest_lbl),
                Paragraph("<br/>".join(equipos_entregados), estilo_dest),
            ])
        if articulos_entregados:
            filas_ent.append([
                Paragraph("Componente / Cargador Entregado:", estilo_dest_lbl),
                Paragraph("<br/>".join(articulos_entregados), estilo_dest),
            ])
        if articulos_devueltos:
            filas_ent.append([
                Paragraph("Cargador / Ítem Devuelto por Cliente:", estilo_dest_lbl),
                Paragraph("<br/>".join(articulos_devueltos), estilo_dest),
            ])
        tabla_ent = Table(filas_ent, colWidths=[2.1 * inch, ancho_util - 2.1 * inch])
        tabla_ent.setStyle(
            TableStyle(
                [
                    ("GRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#10B981")),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
                    ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#D1FAE5")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(tabla_ent)
        story.append(Spacer(1, 6))
        story.append(
            Paragraph(
                "<i>Soporte oficial de entrega por garantía: el cliente declara recibir conforme el equipo y/o componentes detallados arriba bajo las condiciones vigentes de garantía de MegaLaptop C.A.</i>",
                ParagraphStyle("GarNota", fontName="Helvetica-Oblique", fontSize=8, leading=10.5, textColor=colors.HexColor("#475569")),
            )
        )

    story.append(Spacer(1, 30))

    firmas = Table(
        [
            ["__________________________________", "__________________________________"],
            ["Recibido por (MegaLaptop C.A.)", "Entregado / Conforme Cliente"],
        ],
        colWidths=[ancho_util / 2, ancho_util / 2],
    )
    firmas.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 1), (-1, 1), 8.5),
                ("TOPPADDING", (0, 1), (-1, 1), 6),
            ]
        )
    )
    story.append(firmas)
    doc.build(story, onFirstPage=dibujar_marca_de_agua, onLaterPages=dibujar_marca_de_agua)

    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="Garantia_{datos["numero_caso"]}.pdf"'},
    )
