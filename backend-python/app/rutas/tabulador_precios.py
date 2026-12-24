from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.base_datos import obtener_bd
from app.modelos import RolUsuario, Usuario
from app.modelos_logistica import Equipo, EstadoEquipo
from app.modelos_tabulador import TabuladorPrecioAdicional, TabuladorPrecioCpu
from app.rutas.administracion import registrar_auditoria
from app.seguridad import obtener_usuario_actual, requerir_roles
from app.servicios.tabulador_precios import (
    aplicar_tabulador_a_equipo,
    asegurar_semilla_tabulador,
    calcular_costo_total_equipo,
    calcular_precio_tabulador,
    evaluar_alerta_margen,
    obtener_adicionales,
)

enrutador = APIRouter(prefix="/api", tags=["Tabulador de Precios 2026"])

ESTADOS_RECALCULABLES = {
    EstadoEquipo.EN_TRANSITO.value,
    EstadoEquipo.PENDIENTE_REVISION.value,
    EstadoEquipo.POR_PREPARAR.value,
    EstadoEquipo.EN_PREPARACION.value,
    EstadoEquipo.LISTO.value,
    EstadoEquipo.HOSPITAL.value,
}


def _q2(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _serializar_cpu(row: TabuladorPrecioCpu) -> dict[str, Any]:
    return {
        "id": row.id,
        "marca_cpu": row.marca_cpu,
        "familia": row.familia,
        "generacion_serie": row.generacion_serie,
        "pantalla_base": row.pantalla_base,
        "equivalente_intel": row.equivalente_intel,
        "ejemplos": row.ejemplos,
        "precio_base_usd": float(row.precio_base_usd or 0),
        "activo": bool(row.activo),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serializar_adicionales(row: TabuladorPrecioAdicional) -> dict[str, Any]:
    return {
        "id": row.id,
        "ssd_128": float(row.ssd_128 or 0),
        "ssd_256": float(row.ssd_256 or 0),
        "ssd_480_512": float(row.ssd_480_512 or 0),
        "ssd_1tb": float(row.ssd_1tb or 0),
        "ram_bloque_8gb_ddr3": float(row.ram_bloque_8gb_ddr3 or 0),
        "ram_bloque_8gb_ddr4": float(row.ram_bloque_8gb_ddr4 or 0),
        "pantalla_12_5": float(row.pantalla_12_5 or 0),
        "pantalla_13": float(row.pantalla_13 or 0),
        "pantalla_14": float(row.pantalla_14 or 0),
        "pantalla_15_6": float(row.pantalla_15_6 or 0),
        "pantalla_17_3": float(row.pantalla_17_3 or 0),
        "pantalla_tactil": float(row.pantalla_tactil or 0),
        "grafica_dedicada": float(row.grafica_dedicada or 0),
        "procesador_serie_h": float(row.procesador_serie_h or 0),
        "umbral_alerta_margen_pct": float(row.umbral_alerta_margen_pct or 15),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _buscar_equipo_por_id_o_serial(bd: Session, id_o_serial: str) -> Equipo:
    clave = (id_o_serial or "").strip()
    eq = None
    if clave.isdigit():
        eq = bd.query(Equipo).filter(Equipo.id == int(clave)).first()
    if eq is None:
        eq = bd.query(Equipo).filter(func.upper(Equipo.serial) == clave.upper()).first()
    if eq is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Equipo '{id_o_serial}' no encontrado.",
        )
    return eq


def _recalcular_equipos_no_personalizados(bd: Session) -> dict[str, int]:
    """Recalcula todos los equipos disponibles/en taller cuya bandera precio_personalizado == False."""
    equipos = (
        bd.query(Equipo)
        .filter(
            Equipo.estado.in_(list(ESTADOS_RECALCULABLES)),
            Equipo.marca_cpu.isnot(None),
            Equipo.familia_cpu.isnot(None),
        )
        .all()
    )
    recalculados = 0
    preservados_manual = 0
    for eq in equipos:
        era_manual = bool(eq.precio_personalizado)
        res = aplicar_tabulador_a_equipo(bd, eq)
        if res.get("encontrado"):
            if era_manual:
                preservados_manual += 1
            else:
                recalculados += 1
    return {
        "equipos_recalculados": recalculados,
        "equipos_manuales_preservados": preservados_manual,
    }


@enrutador.post("/tabulador-precios/sincronizar-desde-specs")
def sincronizar_tabulador_desde_specs(
    solo_sin_precio: bool = True,
    usuario: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION.value)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Infiere specs estructuradas desde `configuracion` y aplica el Tabulador 2026 a equipos sin precio (o todos no manuales)."""
    from app.servicios.tabulador_precios import inferir_y_poblar_specs_tabulador

    asegurar_semilla_tabulador(bd)
    equipos = (
        bd.query(Equipo)
        .filter(Equipo.estado.in_(list(ESTADOS_RECALCULABLES)))
        .all()
    )
    actualizados: list[dict[str, Any]] = []
    for eq in equipos:
        if eq.precio_personalizado:
            continue
        if solo_sin_precio and Decimal(eq.precio_promo_usd or 0) > Decimal("0"):
            continue
        if inferir_y_poblar_specs_tabulador(eq, sobrescribir=False):
            res = aplicar_tabulador_a_equipo(bd, eq)
            if res.get("encontrado") and res.get("precio_tabulador_usd") is not None:
                actualizados.append(
                    {
                        "serial": eq.serial,
                        "modelo": eq.modelo,
                        "cpu": f"{eq.marca_cpu} {eq.familia_cpu} {eq.generacion_cpu}",
                        "ram_gb": eq.ram_gb,
                        "ssd_gb": eq.ssd_gb,
                        "precio_promo_usd": float(eq.precio_promo_usd or 0),
                    }
                )
    bd.commit()
    return {
        "ok": True,
        "solo_sin_precio": solo_sin_precio,
        "cantidad_actualizados": len(actualizados),
        "equipos": actualizados,
    }


class ActualizarCpuEntrada(BaseModel):
    precio_base_usd: float = Field(..., ge=0)
    equivalente_intel: str | None = None
    ejemplos: str | None = None
    activo: bool | None = None
    recalcular_inventario: bool = True


class ActualizarAdicionalesEntrada(BaseModel):
    ssd_128: float | None = Field(default=None, ge=0)
    ssd_256: float | None = Field(default=None, ge=0)
    ssd_480_512: float | None = Field(default=None, ge=0)
    ssd_1tb: float | None = Field(default=None, ge=0)
    ram_bloque_8gb_ddr3: float | None = Field(default=None, ge=0)
    ram_bloque_8gb_ddr4: float | None = Field(default=None, ge=0)
    pantalla_12_5: float | None = Field(default=None, ge=0)
    pantalla_13: float | None = Field(default=None, ge=0)
    pantalla_14: float | None = Field(default=None, ge=0)
    pantalla_15_6: float | None = Field(default=None, ge=0)
    pantalla_17_3: float | None = Field(default=None, ge=0)
    pantalla_tactil: float | None = Field(default=None, ge=0)
    grafica_dedicada: float | None = Field(default=None, ge=0)
    procesador_serie_h: float | None = Field(default=None, ge=0)
    umbral_alerta_margen_pct: float | None = Field(default=None, ge=0, le=90)
    recalcular_inventario: bool = True


class AjustePorcentualEntrada(BaseModel):
    tipo_ajuste: Literal["PORCENTAJE", "MONTO_USD"] = "PORCENTAJE"
    porcentaje: float | None = Field(default=None, ge=-50, le=200)
    monto_usd: float | None = Field(default=None, ge=-500, le=1000)
    marca_cpu: Literal["TODAS", "INTEL", "AMD"] = "TODAS"
    incluir_adicionales: bool = False
    redondear_entero: bool = True
    motivo: str = Field(default="Ajuste global de tabulador", max_length=255)


class CalcularTabuladorEntrada(BaseModel):
    marca_cpu: str
    familia_cpu: str
    generacion_cpu: str = ""
    ram_gb: int = 8
    tipo_ram: str | None = None
    ssd_gb: int = 128
    pantalla_pulgadas: str = '14"'
    es_serie_h: bool = False
    es_tactil: bool = False
    tiene_grafica_dedicada: bool = False
    procesador_texto: str | None = None
    costo_total_usd: float | None = None


class PrecioManualEntrada(BaseModel):
    precio_venta_usd: float = Field(..., gt=0)
    motivo: str = Field(..., min_length=3, max_length=500)
    alcance: Literal["SOLO_SERIAL", "LOTE_MISMO_MODELO"] = "SOLO_SERIAL"


@enrutador.get("/tabulador-precios")
def obtener_tabulador_precios(
    bd: Session = Depends(obtener_bd),
    _usuario: Usuario = Depends(obtener_usuario_actual),
) -> dict[str, Any]:
    asegurar_semilla_tabulador(bd)
    filas_cpu = (
        bd.query(TabuladorPrecioCpu)
        .order_by(TabuladorPrecioCpu.marca_cpu.asc(), TabuladorPrecioCpu.id.asc())
        .all()
    )
    adic = obtener_adicionales(bd)
    return {
        "cpu": [_serializar_cpu(f) for f in filas_cpu],
        "adicionales": _serializar_adicionales(adic),
    }


@enrutador.put("/tabulador-precios/cpu/{cpu_id}")
def actualizar_cpu_tabulador(
    cpu_id: int,
    datos: ActualizarCpuEntrada,
    bd: Session = Depends(obtener_bd),
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
) -> dict[str, Any]:
    asegurar_semilla_tabulador(bd)
    fila = bd.query(TabuladorPrecioCpu).filter(TabuladorPrecioCpu.id == cpu_id).first()
    if not fila:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Registro de CPU no encontrado.")

    anterior = _serializar_cpu(fila)
    fila.precio_base_usd = _q2(datos.precio_base_usd)
    if datos.equivalente_intel is not None:
        fila.equivalente_intel = datos.equivalente_intel.strip() or None
    if datos.ejemplos is not None:
        fila.ejemplos = datos.ejemplos.strip() or None
    if datos.activo is not None:
        fila.activo = bool(datos.activo)
    bd.flush()

    resumen_recalc = (
        _recalcular_equipos_no_personalizados(bd)
        if datos.recalcular_inventario
        else {"equipos_recalculados": 0, "equipos_manuales_preservados": 0}
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "TABULADOR_PRECIOS",
        "EDITAR_TABULADOR_CPU",
        str(fila.id),
        anterior,
        _serializar_cpu(fila),
    )
    bd.commit()
    bd.refresh(fila)
    return {
        "ok": True,
        "cpu": _serializar_cpu(fila),
        **resumen_recalc,
    }


@enrutador.put("/tabulador-precios/adicionales")
def actualizar_adicionales_tabulador(
    datos: ActualizarAdicionalesEntrada,
    bd: Session = Depends(obtener_bd),
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
) -> dict[str, Any]:
    asegurar_semilla_tabulador(bd)
    adic = obtener_adicionales(bd)
    anterior = _serializar_adicionales(adic)

    campos = (
        "ssd_128",
        "ssd_256",
        "ssd_480_512",
        "ssd_1tb",
        "ram_bloque_8gb_ddr3",
        "ram_bloque_8gb_ddr4",
        "pantalla_12_5",
        "pantalla_13",
        "pantalla_14",
        "pantalla_15_6",
        "pantalla_17_3",
        "pantalla_tactil",
        "grafica_dedicada",
        "procesador_serie_h",
        "umbral_alerta_margen_pct",
    )
    for campo in campos:
        val = getattr(datos, campo)
        if val is not None:
            setattr(adic, campo, _q2(val))
    bd.flush()

    resumen_recalc = (
        _recalcular_equipos_no_personalizados(bd)
        if datos.recalcular_inventario
        else {"equipos_recalculados": 0, "equipos_manuales_preservados": 0}
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "TABULADOR_PRECIOS",
        "EDITAR_TABULADOR_ADICIONALES",
        str(adic.id),
        anterior,
        _serializar_adicionales(adic),
    )
    bd.commit()
    bd.refresh(adic)
    return {
        "ok": True,
        "adicionales": _serializar_adicionales(adic),
        **resumen_recalc,
    }


@enrutador.post("/tabulador-precios/ajuste-porcentual")
def aplicar_ajuste_porcentual_tabulador(
    datos: AjustePorcentualEntrada,
    bd: Session = Depends(obtener_bd),
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
) -> dict[str, Any]:
    es_monto_fijo = datos.tipo_ajuste == "MONTO_USD" or (
        datos.monto_usd is not None and datos.porcentaje is None
    )
    if es_monto_fijo:
        delta_usd = float(datos.monto_usd or 0)
        if abs(delta_usd) < 0.0001:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El monto fijo en USD debe ser distinto de 0.",
            )
    else:
        pct = float(datos.porcentaje or 0)
        if abs(pct) < 0.0001:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El porcentaje de ajuste debe ser distinto de 0.",
            )

    asegurar_semilla_tabulador(bd)
    factor = Decimal("1") + (Decimal(str(datos.porcentaje or 0)) / Decimal("100"))
    delta_dec = Decimal(str(datos.monto_usd or 0))

    def _aplicar_cambio(val: Decimal) -> Decimal:
        if es_monto_fijo:
            nuevo = max(Decimal("0.00"), val + delta_dec)
            return _q2(nuevo)
        nuevo = max(Decimal("0.00"), val * factor)
        if datos.redondear_entero:
            return nuevo.quantize(Decimal("1"), rounding=ROUND_HALF_UP).quantize(Decimal("0.01"))
        return _q2(nuevo)

    q = bd.query(TabuladorPrecioCpu).filter(TabuladorPrecioCpu.activo.is_(True))
    if datos.marca_cpu in ("INTEL", "AMD"):
        q = q.filter(TabuladorPrecioCpu.marca_cpu == datos.marca_cpu)
    filas = q.all()

    actualizadas_cpu = 0
    for f in filas:
        f.precio_base_usd = _aplicar_cambio(Decimal(f.precio_base_usd or 0))
        actualizadas_cpu += 1

    if datos.incluir_adicionales:
        adic = obtener_adicionales(bd)
        for campo in (
            "ssd_256",
            "ssd_480_512",
            "ssd_1tb",
            "ram_bloque_8gb_ddr3",
            "ram_bloque_8gb_ddr4",
            "pantalla_15_6",
            "pantalla_17_3",
            "pantalla_tactil",
            "grafica_dedicada",
            "procesador_serie_h",
        ):
            setattr(adic, campo, _aplicar_cambio(Decimal(getattr(adic, campo) or 0)))

    bd.flush()
    resumen_recalc = _recalcular_equipos_no_personalizados(bd)

    accion_aud = (
        "AJUSTE_MONTO_USD_TABULADOR" if es_monto_fijo else "AJUSTE_PORCENTUAL_TABULADOR"
    )
    etiqueta_cambio = (
        f"{float(datos.monto_usd or 0):+.2f} USD"
        if es_monto_fijo
        else f"{float(datos.porcentaje or 0):+.2f}%"
    )

    registrar_auditoria(
        bd,
        usuario_actual,
        "TABULADOR_PRECIOS",
        accion_aud,
        datos.marca_cpu,
        {
            "tipo_ajuste": "MONTO_USD" if es_monto_fijo else "PORCENTAJE",
            "porcentaje": datos.porcentaje,
            "monto_usd": datos.monto_usd,
            "marca_cpu": datos.marca_cpu,
        },
        {
            "filas_cpu_actualizadas": actualizadas_cpu,
            "incluir_adicionales": datos.incluir_adicionales,
            "motivo": datos.motivo,
            **resumen_recalc,
        },
    )
    bd.commit()
    return {
        "ok": True,
        "tipo_ajuste": "MONTO_USD" if es_monto_fijo else "PORCENTAJE",
        "porcentaje": datos.porcentaje,
        "monto_usd": datos.monto_usd,
        "filas_cpu_actualizadas": actualizadas_cpu,
        **resumen_recalc,
        "mensaje": (
            f"Ajuste de {etiqueta_cambio} aplicado a {actualizadas_cpu} fila(s) CPU. "
            f"Recalculados {resumen_recalc['equipos_recalculados']} equipo(s); "
            f"{resumen_recalc['equipos_manuales_preservados']} con precio manual preservados."
        ),
    }


@enrutador.post("/tabulador-precios/calcular")
def calcular_preview_tabulador(
    datos: CalcularTabuladorEntrada,
    bd: Session = Depends(obtener_bd),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
) -> dict[str, Any]:
    res = calcular_precio_tabulador(
        bd,
        marca_cpu=datos.marca_cpu,
        familia_cpu=datos.familia_cpu,
        generacion_cpu=datos.generacion_cpu,
        ram_gb=datos.ram_gb,
        tipo_ram=datos.tipo_ram,
        ssd_gb=datos.ssd_gb,
        pantalla_pulgadas=datos.pantalla_pulgadas,
        es_serie_h=datos.es_serie_h,
        es_tactil=datos.es_tactil,
        tiene_grafica_dedicada=datos.tiene_grafica_dedicada,
        procesador_texto=datos.procesador_texto,
    )
    puede_ver_costos = usuario_actual.rol in (
        RolUsuario.DIRECCION.value,
        RolUsuario.ADMINISTRACION.value,
    )
    if (
        puede_ver_costos
        and res.get("encontrado")
        and datos.costo_total_usd is not None
        and datos.costo_total_usd > 0
    ):
        adic = obtener_adicionales(bd)
        tipo_alerta, alerta_activa, margen_pct = evaluar_alerta_margen(
            res["precio_tabulador_usd"],
            datos.costo_total_usd,
            adic.umbral_alerta_margen_pct,
        )
        res["alerta_margen_bajo"] = alerta_activa
        res["tipo_alerta_margen"] = tipo_alerta
        res["margen_bruto_pct"] = margen_pct
    return res


@enrutador.patch("/inventario/equipos/{id_o_serial}/precio-manual")
def editar_precio_manual_equipo(
    id_o_serial: str,
    datos: PrecioManualEntrada,
    bd: Session = Depends(obtener_bd),
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
) -> dict[str, Any]:
    asegurar_semilla_tabulador(bd)
    adic = obtener_adicionales(bd)
    equipo = _buscar_equipo_por_id_o_serial(bd, id_o_serial)

    motivo_limpio = datos.motivo.strip()
    if not motivo_limpio:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El motivo del cambio manual de precio es obligatorio.",
        )

    nuevo_precio = _q2(datos.precio_venta_usd)
    objetivos: list[Equipo] = [equipo]

    if datos.alcance == "LOTE_MISMO_MODELO":
        if equipo.compra_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Este equipo no está asociado a una compra/lote. Usa alcance SOLO_SERIAL.",
            )
        objetivos = (
            bd.query(Equipo)
            .filter(
                Equipo.compra_id == equipo.compra_id,
                func.upper(func.trim(Equipo.modelo)) == (equipo.modelo or "").strip().upper(),
                Equipo.estado.in_(list(ESTADOS_RECALCULABLES)),
            )
            .all()
        )
        if not objetivos:
            objetivos = [equipo]

    seriales_actualizados: list[str] = []
    precio_anterior_principal = float(equipo.precio_promo_usd or 0)

    for eq in objetivos:
        eq.precio_promo_usd = nuevo_precio
        eq.precio_personalizado = True
        eq.motivo_precio_personalizado = motivo_limpio
        costo_eq = calcular_costo_total_equipo(eq)
        _tipo, alerta_activa, _margen = evaluar_alerta_margen(
            nuevo_precio,
            costo_eq,
            adic.umbral_alerta_margen_pct,
        )
        eq.alerta_margen_bajo = alerta_activa
        seriales_actualizados.append(eq.serial)

    registrar_auditoria(
        bd,
        usuario_actual,
        "INVENTARIO_EQUIPOS",
        "CAMBIO_PRECIO_MANUAL",
        str(equipo.id),
        {
            "serial": equipo.serial,
            "compra_id": equipo.compra_id,
            "modelo": equipo.modelo,
            "precio_tabulador_usd": float(equipo.precio_tabulador_usd) if equipo.precio_tabulador_usd is not None else None,
            "precio_anterior": precio_anterior_principal,
        },
        {
            "serial": equipo.serial,
            "compra_id": equipo.compra_id,
            "alcance": datos.alcance,
            "precio_nuevo": float(nuevo_precio),
            "motivo": motivo_limpio,
            "usuario_id": usuario_actual.id,
            "equipos_afectados": len(seriales_actualizados),
            "seriales_afectados": seriales_actualizados[:50],
        },
    )
    bd.commit()
    bd.refresh(equipo)

    costo_principal = calcular_costo_total_equipo(equipo)
    tipo_alerta, alerta_activa, margen_pct = evaluar_alerta_margen(
        equipo.precio_promo_usd,
        costo_principal,
        adic.umbral_alerta_margen_pct,
    )

    return {
        "ok": True,
        "equipo_id": equipo.id,
        "serial": equipo.serial,
        "alcance": datos.alcance,
        "equipos_afectados": len(seriales_actualizados),
        "seriales_afectados": seriales_actualizados,
        "precio_venta_usd": float(equipo.precio_promo_usd),
        "precio_tabulador_usd": float(equipo.precio_tabulador_usd) if equipo.precio_tabulador_usd is not None else None,
        "precio_personalizado": True,
        "motivo_precio_personalizado": equipo.motivo_precio_personalizado,
        "alerta_margen_bajo": alerta_activa,
        "tipo_alerta_margen": tipo_alerta,
        "margen_bruto_pct": margen_pct,
        "mensaje": (
            f"Precio manual ${float(nuevo_precio):.2f} aplicado a {len(seriales_actualizados)} equipo(s)."
        ),
    }


@enrutador.post("/inventario/equipos/{id_o_serial}/restaurar-precio-tabulador")
def restaurar_precio_tabulador_equipo(
    id_o_serial: str,
    bd: Session = Depends(obtener_bd),
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
) -> dict[str, Any]:
    asegurar_semilla_tabulador(bd)
    equipo = _buscar_equipo_por_id_o_serial(bd, id_o_serial)

    precio_anterior = float(equipo.precio_promo_usd or 0)
    motivo_anterior = equipo.motivo_precio_personalizado

    equipo.precio_personalizado = False
    equipo.motivo_precio_personalizado = None

    res = aplicar_tabulador_a_equipo(bd, equipo)
    if not res.get("encontrado") and equipo.precio_tabulador_usd is not None:
        equipo.precio_promo_usd = _q2(equipo.precio_tabulador_usd)

    registrar_auditoria(
        bd,
        usuario_actual,
        "INVENTARIO_EQUIPOS",
        "RESTAURAR_PRECIO_TABULADOR",
        str(equipo.id),
        {
            "serial": equipo.serial,
            "precio_anterior": precio_anterior,
            "motivo_anterior": motivo_anterior,
        },
        {
            "serial": equipo.serial,
            "precio_nuevo": float(equipo.precio_promo_usd or 0),
            "precio_tabulador_usd": float(equipo.precio_tabulador_usd) if equipo.precio_tabulador_usd is not None else None,
            "precio_personalizado": False,
        },
    )
    bd.commit()
    bd.refresh(equipo)

    return {
        "ok": True,
        "equipo_id": equipo.id,
        "serial": equipo.serial,
        "precio_venta_usd": float(equipo.precio_promo_usd or 0),
        "precio_tabulador_usd": float(equipo.precio_tabulador_usd) if equipo.precio_tabulador_usd is not None else None,
        "precio_personalizado": False,
        "alerta_margen_bajo": bool(equipo.alerta_margen_bajo),
        "tipo_alerta_margen": res.get("tipo_alerta_margen"),
        "margen_bruto_pct": res.get("margen_bruto_pct"),
        "mensaje": f"Equipo {equipo.serial} restaurado al precio automático del tabulador (${float(equipo.precio_promo_usd or 0):.2f}).",
    }
