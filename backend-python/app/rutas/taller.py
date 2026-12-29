from __future__ import annotations

import json
from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import extract, func, or_, or_
from sqlalchemy.orm import Session, joinedload

from app.base_datos import obtener_bd
from app.esquemas_logistica import normalizar_serial
from app.esquemas_taller import (
    CasoActualizarEntrada,
    CasoCrearEntrada,
    DesgloseEquipoEntrada,
    PreparacionCrearEntrada,
    PresupuestoAprobarEntrada,
    PresupuestoCrearEntrada,
    RepuestoEstadoEntrada,
)
from app.modelos import CatalogoArticulo, CatalogoPrecio, RolUsuario, Sucursal, TipoArticulo, Usuario
from app.modelos_finanzas import EstadoVenta, Venta, VentaDetalle
from app.modelos_logistica import (
    Equipo,
    EstadoEquipo,
    HistorialProcesoEquipo,
    MovimientoInventario,
    Tercero,
    TipoMovimientoInventario,
)
from app.modelos_taller import (
    CasoPostventa,
    CasoPresupuesto,
    CasoRepuestoUsado,
    EstadoCasoPostventa,
    EstadoRepuestoSolicitado,
    OrigenRepuestoSolicitado,
    Preparacion,
    PreparacionComponente,
    RepuestoSolicitado,
    ResultadoPreparacion,
    TipoCasoPostventa,
    TipoPreparacion,
)
from app.rutas.logistica import calcular_stock_componente, obtener_bodega
from app.rutas.tasas import obtener_fecha_hoy
from app.seguridad import obtener_usuario_actual, puede_ver_costos, requerir_roles


enrutador = APIRouter(prefix="/api/taller", tags=["Taller Técnico y Postventa"])

ROLES_TALLER: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
    RolUsuario.LIDER.value,
    RolUsuario.TECNICO.value,
)

ROLES_ACTUALIZAR_REPUESTOS: tuple[str, ...] = (
    RolUsuario.DIRECCION.value,
    RolUsuario.ADMINISTRACION.value,
    RolUsuario.LOGISTICA.value,
)


def redondear_usd(valor: Decimal) -> float:
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def obtener_costo_referencia_articulo(bd: Session, articulo_id: int) -> Decimal:
    hoy = obtener_fecha_hoy()
    precio = (
        bd.query(CatalogoPrecio)
        .filter(
            CatalogoPrecio.articulo_id == articulo_id,
            CatalogoPrecio.fecha_vigencia <= hoy,
        )
        .order_by(CatalogoPrecio.fecha_vigencia.desc(), CatalogoPrecio.id.desc())
        .first()
    )
    if precio and precio.costo_referencia_usd is not None and precio.costo_referencia_usd > Decimal("0"):
        return precio.costo_referencia_usd
    ult_mov = (
        bd.query(MovimientoInventario)
        .filter(
            MovimientoInventario.articulo_id == articulo_id,
            MovimientoInventario.cantidad > 0,
            MovimientoInventario.costo_unitario_usd > Decimal("0"),
        )
        .order_by(MovimientoInventario.id.desc())
        .first()
    )
    if ult_mov and ult_mov.costo_unitario_usd is not None:
        return Decimal(ult_mov.costo_unitario_usd)
    return Decimal("0.00")


def generar_numero_caso(bd: Session, tipo: TipoCasoPostventa) -> str:
    prefijo = "GT" if tipo == TipoCasoPostventa.GARANTIA else "ST"
    cantidad = (
        bd.query(func.count(CasoPostventa.id))
        .filter(CasoPostventa.numero_caso.like(f"{prefijo}-%"))
        .scalar()
        or 0
    )
    secuencia = int(cantidad) + 1
    while True:
        candidato = f"{prefijo}-{secuencia:04d}"
        existe = bd.query(CasoPostventa.id).filter(CasoPostventa.numero_caso == candidato).first()
        if not existe:
            return candidato
        secuencia += 1


# ---------------- Cola de Taller y Preparaciones ----------------

@enrutador.get("/cola")
def obtener_cola_taller(
    estado: str | None = Query(default=None),
    sucursal_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    incluir_costos = puede_ver_costos(usuario_actual.rol)

    estados_cola = [
        EstadoEquipo.PENDIENTE_REVISION.value,
        EstadoEquipo.POR_PREPARAR.value,
        EstadoEquipo.EN_PREPARACION.value,
        EstadoEquipo.HOSPITAL.value,
    ]
    if estado in estados_cola:
        estados_filtro = [estado]
    else:
        estados_filtro = estados_cola

    consulta = (
        bd.query(Equipo)
        .options(joinedload(Equipo.ubicacion))
        .filter(Equipo.estado.in_(estados_filtro))
    )
    if sucursal_id is not None:
        consulta = consulta.filter(Equipo.ubicacion_id == sucursal_id)

    equipos = consulta.order_by(Equipo.id.asc()).all()
    equipos_ids = [e.id for e in equipos]

    repuestos_recibidos_ids: set[int] = set()
    repuestos_pendientes_map: dict[int, list[str]] = {}
    if equipos_ids:
        repuestos = (
            bd.query(RepuestoSolicitado)
            .filter(RepuestoSolicitado.equipo_id.in_(equipos_ids))
            .all()
        )
        for r in repuestos:
            if r.equipo_id is None:
                continue
            if r.estado == EstadoRepuestoSolicitado.RECIBIDO.value:
                repuestos_recibidos_ids.add(r.equipo_id)
            elif r.estado in (
                EstadoRepuestoSolicitado.PENDIENTE.value,
                EstadoRepuestoSolicitado.COMPRADO.value,
            ):
                repuestos_pendientes_map.setdefault(r.equipo_id, []).append(r.descripcion_repuesto)

    salida: list[dict[str, Any]] = []
    for eq in equipos:
        fecha_base = eq.fecha_recepcion or eq.creado_en.date()
        dias = max(0, (hoy - fecha_base).days)
        item: dict[str, Any] = {
            "id": eq.id,
            "serial": eq.serial,
            "modelo": eq.modelo,
            "configuracion": eq.configuracion,
            "categoria": eq.categoria,
            "grado_estetico": getattr(eq, "grado_estetico", "") or "",
            "ubicacion_id": eq.ubicacion_id,
            "ubicacion": eq.ubicacion.nombre if eq.ubicacion else None,
            "estado": eq.estado,
            "dias_en_taller": dias,
            "repuesto_disponible": eq.id in repuestos_recibidos_ids,
            "repuestos_pendientes": repuestos_pendientes_map.get(eq.id, []),
            "nota": eq.nota,
        }
        if incluir_costos:
            primer_c = eq.primer_costo_usd if (eq.primer_costo_usd and eq.primer_costo_usd > 0) else ((eq.costo_compra_usd or Decimal("0")) + (eq.costo_flete_usd or Decimal("0")))
            comp_c = eq.costo_componentes_usd or Decimal("0")
            com_c = eq.comision_preparacion_usd or Decimal("0")
            final_c = eq.costo_final_usd if (eq.costo_final_usd and eq.costo_final_usd > 0) else (primer_c + (eq.costo_taller_usd or Decimal("0")))
            item["costo_taller_usd"] = redondear_usd(eq.costo_taller_usd)
            item["primer_costo_usd"] = redondear_usd(primer_c)
            item["costo_componentes_usd"] = redondear_usd(comp_c)
            item["comision_preparacion_usd"] = redondear_usd(com_c)
            item["costo_final_usd"] = redondear_usd(final_c)
        salida.append(item)

    return salida


@enrutador.post("/preparaciones", status_code=status.HTTP_201_CREATED)
def registrar_preparacion(
    datos: PreparacionCrearEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_TALLER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    equipo = bd.query(Equipo).filter(Equipo.id == datos.equipo_id).first()
    if equipo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El equipo indicado no existe en el inventario.",
        )

    # Control anti-duplicado de preparaciones (permite re-preparación automática por devolución/desglose o corrección con motivo)
    from app.rutas.preparacion_masiva import evaluar_estado_preparacion_previa

    ev_prev = evaluar_estado_preparacion_previa(bd, equipo)
    nota_prefijo = ""
    if ev_prev["bloqueado"]:
        if not datos.es_correccion:
            p_info = ev_prev.get("ultima_preparacion") or {}
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"El serial '{equipo.serial}' ya fue preparado el {p_info.get('fecha') or 'N/A'} "
                    f"por {p_info.get('tecnico') or 'Técnico'}. Márcalo como Corrección con motivo "
                    f"o registra primero un Desglose si le retiraron componentes."
                ),
            )
        if len((datos.motivo_correccion or "").strip()) < 5:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Para registrar una Corrección de preparación debes explicar el motivo (mínimo 5 caracteres).",
            )
        nota_prefijo = f"[CORRECCIÓN: {datos.motivo_correccion.strip()}] "
    elif ev_prev["tipo_carga"] == "REPREP_DEVOLUCION":
        nota_prefijo = "[RE-PREP DEVOLUCIÓN] "
    elif ev_prev["tipo_carga"] == "REPREP_DESGLOSE":
        nota_prefijo = "[RE-PREP DESGLOSE] "

    if datos.tipo == TipoPreparacion.ESPECIAL:
        if datos.pago_tecnico_usd is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Para una preparación ESPECIAL debes indicar pago_tecnico_usd.",
            )
        pago_tecnico = datos.pago_tecnico_usd
    elif ev_prev["bloqueado"] and datos.es_correccion:
        # Candado anti-doble pago en corrección estándar
        pago_tecnico = Decimal("0.00")
    else:
        pago_tecnico = (
            datos.pago_tecnico_usd
            if (datos.pago_tecnico_usd is not None and datos.pago_tecnico_usd > Decimal("0"))
            else Decimal("1.00")
        )

    tecnico_prep_id = usuario_actual.id
    if usuario_actual.rol != RolUsuario.TECNICO.value:
        tec_activo = (
            bd.query(Usuario)
            .filter(Usuario.rol == RolUsuario.TECNICO.value, Usuario.activo.is_(True))
            .order_by(Usuario.id.asc())
            .first()
        )
        if tec_activo is not None:
            tecnico_prep_id = tec_activo.id

    if datos.resultado == ResultadoPreparacion.HOSPITAL:
        if not datos.repuestos_faltantes and not datos.nota.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Al enviar un equipo a HOSPITAL debes indicar al menos un repuesto faltante o una nota explicativa.",
            )

    bodega = obtener_bodega(bd)

    # Validar stock en Bodega antes de aplicar descuentos (sin permitir negativo)
    articulos_info: list[tuple[CatalogoArticulo, int, Decimal]] = []
    for comp in datos.componentes_usados:
        art = bd.query(CatalogoArticulo).filter(CatalogoArticulo.id == comp.articulo_id).first()
        if art is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"El componente ID {comp.articulo_id} no existe en el catálogo.",
            )
        disponible = calcular_stock_componente(bd, art.id, bodega.id)
        if disponible < comp.cantidad:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Stock insuficiente en Bodega para '{art.sku}' (disponible: {disponible}, solicitado: {comp.cantidad}).",
            )
        costo_ref = obtener_costo_referencia_articulo(bd, art.id)
        articulos_info.append((art, comp.cantidad, costo_ref))

    hoy = obtener_fecha_hoy()
    es_admin_prep = usuario_actual.rol in (
        RolUsuario.DIRECCION.value,
        RolUsuario.ADMINISTRACION.value,
    )
    es_especial_tipo = datos.tipo == TipoPreparacion.ESPECIAL
    aprobada_esp_init: bool | None = (
        True if (es_especial_tipo and es_admin_prep) else (False if es_especial_tipo else None)
    )
    aprobada_por_init = usuario_actual.id if (es_especial_tipo and es_admin_prep) else None
    comision_aplicable_ahora = (
        pago_tecnico if (not es_especial_tipo or aprobada_esp_init is True) else Decimal("0.00")
    )

    prep = Preparacion(
        equipo_id=equipo.id,
        tecnico_id=tecnico_prep_id,
        fecha=hoy,
        tipo=datos.tipo.value,
        pago_tecnico_usd=pago_tecnico,
        resultado=datos.resultado.value,
        nota=(nota_prefijo + datos.nota.strip()).strip(),
        estado_comision="PENDIENTE",
        anulada=False,
        aprobada_especial=aprobada_esp_init,
        aprobada_por_id=aprobada_por_init,
    )
    bd.add(prep)
    bd.flush()

    from app.modelos_contabilidad import EquipoComponenteInstalado
    from app.servicios.contabilidad import crear_asiento_contable
    from app.servicios.tabulador_precios import aplicar_tabulador_a_equipo

    costo_componentes_total = Decimal("0.00")
    for art, cant, costo_ref in articulos_info:
        bd.add(
            PreparacionComponente(
                preparacion_id=prep.id,
                articulo_id=art.id,
                cantidad=cant,
                costo_unitario_snapshot_usd=costo_ref,
            )
        )
        bd.add(
            EquipoComponenteInstalado(
                equipo_id=equipo.id,
                articulo_id=art.id,
                sku=art.sku,
                descripcion=art.descripcion,
                cantidad=cant,
                costo_unitario_usd=costo_ref,
                costo_total_usd=costo_ref * Decimal(cant),
                instalado_por_id=usuario_actual.id,
            )
        )
        bd.add(
            MovimientoInventario(
                tipo=TipoMovimientoInventario.TALLER.value,
                articulo_id=art.id,
                equipo_id=None,
                sucursal_id=bodega.id,
                cantidad=-cant,
                costo_unitario_usd=costo_ref,
                documento_ref=f"PREP-{prep.id}",
                motivo=f"Componente instalado en {equipo.serial} (Taller)",
                usuario_id=usuario_actual.id,
            )
        )
        costo_componentes_total += costo_ref * Decimal(cant)

    # Actualizar estado y desglose completo de costos del equipo (sin alterar modelo, SKU ni costo_compra_usd)
    estado_anterior = equipo.estado
    primer_base = (
        equipo.primer_costo_usd
        if (equipo.primer_costo_usd and equipo.primer_costo_usd > Decimal("0"))
        else ((equipo.costo_compra_usd or Decimal("0.00")) + (equipo.costo_flete_usd or Decimal("0.00")))
    )
    equipo.primer_costo_usd = primer_base
    equipo.costo_componentes_usd = (equipo.costo_componentes_usd or Decimal("0.00")) + costo_componentes_total
    equipo.comision_preparacion_usd = (equipo.comision_preparacion_usd or Decimal("0.00")) + comision_aplicable_ahora
    equipo.costo_taller_usd = equipo.costo_componentes_usd + equipo.comision_preparacion_usd
    equipo.costo_final_usd = primer_base + equipo.costo_componentes_usd + equipo.comision_preparacion_usd
    equipo.estado = datos.resultado.value
    if datos.nota.strip():
        equipo.nota = datos.nota.strip()

    if datos.resultado == ResultadoPreparacion.LISTO:
        aplicar_tabulador_a_equipo(bd, equipo)

    cuenta_destino_prep = "1.1.03" if datos.resultado == ResultadoPreparacion.LISTO else "1.1.04"
    if costo_componentes_total > Decimal("0"):
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Costeo preparación {datos.tipo.value} {equipo.serial}",
            origen_tipo="PREPARACION",
            origen_id=prep.id,
            lineas=[
                {
                    "cuenta_codigo": cuenta_destino_prep,
                    "debe_usd": costo_componentes_total,
                    "haber_usd": Decimal("0"),
                    "nota": f"Componentes instalados en {equipo.serial}",
                },
                {
                    "cuenta_codigo": "1.1.05",
                    "debe_usd": Decimal("0"),
                    "haber_usd": costo_componentes_total,
                    "nota": f"Salida almacén componentes para {equipo.serial}",
                },
            ],
        )
    if es_especial_tipo and aprobada_esp_init is True and comision_aplicable_ahora > Decimal("0"):
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Mano de obra preparación especial {equipo.serial}",
            origen_tipo="PREPARACION_ESPECIAL",
            origen_id=prep.id,
            lineas=[
                {
                    "cuenta_codigo": cuenta_destino_prep,
                    "debe_usd": comision_aplicable_ahora,
                    "haber_usd": Decimal("0"),
                    "nota": f"Mano de obra especial {equipo.serial}",
                },
                {
                    "cuenta_codigo": "2.1.02",
                    "debe_usd": Decimal("0"),
                    "haber_usd": comision_aplicable_ahora,
                    "nota": f"Comisión por pagar preparación especial #{prep.id}",
                },
            ],
        )

    bd.add(
        HistorialProcesoEquipo(
            equipo_id=equipo.id,
            estado_anterior=estado_anterior,
            estado_nuevo=equipo.estado,
            usuario_id=usuario_actual.id,
            nota=(
                f"Preparación {datos.tipo.value} (#{prep.id}): {len(articulos_info)} componente(s), "
                f"comisión ${float(pago_tecnico):.2f}, costo final ${float(equipo.costo_final_usd):.2f}"
                + (f" · {datos.nota.strip()}" if datos.nota.strip() else "")
            ),
        )
    )

    bd.add(
        MovimientoInventario(
            tipo=TipoMovimientoInventario.TALLER.value,
            articulo_id=equipo.articulo_id,
            equipo_id=equipo.id,
            sucursal_id=equipo.ubicacion_id,
            cantidad=0,
            costo_unitario_usd=pago_tecnico + costo_componentes_total,
            documento_ref=f"PREP-{prep.id}",
            motivo=f"Preparación {datos.tipo.value} → {datos.resultado.value}",
            usuario_id=usuario_actual.id,
        )
    )

    repuestos_creados: list[int] = []
    if datos.resultado == ResultadoPreparacion.HOSPITAL:
        for rep in datos.repuestos_faltantes:
            nuevo_rep = RepuestoSolicitado(
                origen=OrigenRepuestoSolicitado.HOSPITAL.value,
                equipo_id=equipo.id,
                articulo_id=rep.articulo_id,
                descripcion_repuesto=rep.descripcion.strip(),
                cantidad=rep.cantidad,
                estado=EstadoRepuestoSolicitado.PENDIENTE.value,
                solicitado_por_id=usuario_actual.id,
            )
            bd.add(nuevo_rep)
            bd.flush()
            repuestos_creados.append(nuevo_rep.id)

    bd.commit()

    respuesta: dict[str, Any] = {
        "id": prep.id,
        "equipo_id": equipo.id,
        "serial": equipo.serial,
        "resultado": equipo.estado,
        "pago_tecnico_usd": redondear_usd(pago_tecnico),
        "componentes_descontados": len(articulos_info),
        "repuestos_solicitados_ids": repuestos_creados,
    }
    if puede_ver_costos(usuario_actual.rol):
        respuesta["costo_taller_usd"] = redondear_usd(equipo.costo_taller_usd)
        respuesta["primer_costo_usd"] = redondear_usd(equipo.primer_costo_usd)
        respuesta["costo_componentes_usd"] = redondear_usd(equipo.costo_componentes_usd)
        respuesta["comision_preparacion_usd"] = redondear_usd(equipo.comision_preparacion_usd)
        respuesta["costo_final_usd"] = redondear_usd(equipo.costo_final_usd)
    return respuesta


# ---------------- Conexión Hospital ↔ Repuestos por Comprar ----------------

@enrutador.get("/repuestos-solicitados")
def listar_repuestos_solicitados(
    estado: EstadoRepuestoSolicitado | None = Query(default=None),
    origen: OrigenRepuestoSolicitado | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    consulta = bd.query(RepuestoSolicitado).options(
        joinedload(RepuestoSolicitado.equipo),
        joinedload(RepuestoSolicitado.caso),
        joinedload(RepuestoSolicitado.articulo),
        joinedload(RepuestoSolicitado.solicitado_por),
    )
    if estado is not None:
        consulta = consulta.filter(RepuestoSolicitado.estado == estado.value)
    if origen is not None:
        consulta = consulta.filter(RepuestoSolicitado.origen == origen.value)

    filas = consulta.order_by(RepuestoSolicitado.id.desc()).all()
    return [
        {
            "id": r.id,
            "origen": r.origen,
            "equipo_id": r.equipo_id,
            "serial": r.equipo.serial if r.equipo else None,
            "caso_id": r.caso_id,
            "numero_caso": r.caso.numero_caso if r.caso else None,
            "articulo_id": r.articulo_id,
            "sku": r.articulo.sku if r.articulo else None,
            "descripcion_repuesto": r.descripcion_repuesto,
            "cantidad": r.cantidad,
            "estado": r.estado,
            "solicitado_por": r.solicitado_por.nombre if r.solicitado_por else None,
            "fecha_solicitud": r.fecha_solicitud.isoformat(),
            "fecha_recepcion": r.fecha_recepcion.isoformat() if r.fecha_recepcion else None,
            "notificado_tecnico": r.notificado_tecnico,
        }
        for r in filas
    ]


@enrutador.patch("/repuestos-solicitados/{repuesto_id}/estado")
def actualizar_estado_repuesto(
    repuesto_id: int,
    datos: RepuestoEstadoEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_ACTUALIZAR_REPUESTOS)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    repuesto = (
        bd.query(RepuestoSolicitado)
        .filter(RepuestoSolicitado.id == repuesto_id)
        .first()
    )
    if repuesto is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Solicitud de repuesto no encontrada.",
        )

    repuesto.estado = datos.estado
    if datos.estado == EstadoRepuestoSolicitado.RECIBIDO.value:
        repuesto.fecha_recepcion = datetime.now(timezone.utc)
        repuesto.notificado_tecnico = True

    bd.commit()
    return {
        "id": repuesto.id,
        "estado": repuesto.estado,
        "notificado_tecnico": repuesto.notificado_tecnico,
        "fecha_recepcion": repuesto.fecha_recepcion.isoformat() if repuesto.fecha_recepcion else None,
    }


# ---------------- Casos de Garantía (GT) y Servicio Técnico (ST) ----------------

def serializar_caso(caso: CasoPostventa, hoy_date) -> dict[str, Any]:
    fecha_fin = caso.fecha_cierre.date() if caso.fecha_cierre else hoy_date
    dias_abiertos = max(0, (fecha_fin - caso.fecha_ingreso.date()).days)

    ultimo_presupuesto = caso.presupuestos[0] if caso.presupuestos else None
    presupuesto_dict = None
    if ultimo_presupuesto is not None:
        try:
            repuestos_lista = json.loads(ultimo_presupuesto.repuestos_json)
        except json.JSONDecodeError:
            repuestos_lista = []
        presupuesto_dict = {
            "id": ultimo_presupuesto.id,
            "mano_obra_usd": redondear_usd(ultimo_presupuesto.mano_obra_usd),
            "repuestos": repuestos_lista,
            "total_promo_usd": redondear_usd(ultimo_presupuesto.total_promo_usd),
            "aprobado_cliente": ultimo_presupuesto.aprobado_cliente,
            "fecha_envio": ultimo_presupuesto.fecha_envio.isoformat(),
            "fecha_respuesta": (
                ultimo_presupuesto.fecha_respuesta.isoformat()
                if ultimo_presupuesto.fecha_respuesta
                else None
            ),
            "nota_cliente": ultimo_presupuesto.nota_cliente,
        }

    return {
        "id": caso.id,
        "numero_caso": caso.numero_caso,
        "tipo": caso.tipo,
        "sucursal_id": caso.sucursal_id,
        "sucursal": caso.sucursal.nombre if caso.sucursal else None,
        "cliente_id": caso.cliente_id,
        "cliente": caso.cliente.nombre if caso.cliente else "Cliente general",
        "equipo_id": caso.equipo_id,
        "serial_o_codigo": caso.serial_o_codigo,
        "descripcion_equipo": caso.descripcion_equipo,
        "tipo_marca_color": caso.tipo_marca_color,
        "accesorios_recibidos": caso.accesorios_recibidos,
        "estado_fisico": caso.estado_fisico,
        "clave_equipo": caso.clave_equipo,
        "falla_reportada": caso.falla_reportada,
        "tecnico_id": caso.tecnico_id,
        "tecnico": caso.tecnico.nombre if caso.tecnico else None,
        "diagnostico": caso.diagnostico,
        "trabajo_realizado": caso.trabajo_realizado,
        "estado": caso.estado,
        "alerta_garantia": caso.alerta_garantia,
        "dias_abiertos": dias_abiertos,
        "fecha_ingreso": caso.fecha_ingreso.isoformat(),
        "fecha_cierre": caso.fecha_cierre.isoformat() if caso.fecha_cierre else None,
        "presupuesto": presupuesto_dict,
        "es_venta_historica": bool(getattr(caso, "es_venta_historica", False)),
        "venta_id": getattr(caso, "venta_id", None),
        "tipo_item": getattr(caso, "tipo_item", "EQUIPO") or "EQUIPO",
        "fecha_compra_original": (
            caso.fecha_compra_original.isoformat()
            if getattr(caso, "fecha_compra_original", None)
            else None
        ),
        "nro_nota_historica": getattr(caso, "nro_nota_historica", None),
        "serial_historico": getattr(caso, "serial_historico", None),
        "marca_modelo_historico": getattr(caso, "marca_modelo_historico", None),
        "descripcion_componente_historico": getattr(caso, "descripcion_componente_historico", None),
        "sucursal_venta_original": getattr(caso, "sucursal_venta_original", None),
        "trae_cargador": bool(getattr(caso, "trae_cargador", False)),
        "excepcion_fuera_plazo": bool(getattr(caso, "excepcion_fuera_plazo", False)),
        "resolucion_garantia": getattr(caso, "resolucion_garantia", None),
    }


@enrutador.get("/casos")
def listar_casos(
    tipo: TipoCasoPostventa | None = Query(default=None),
    estado: EstadoCasoPostventa | None = Query(default=None),
    grupo_estado: str | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> list[dict[str, Any]]:
    hoy = obtener_fecha_hoy()
    consulta = bd.query(CasoPostventa).options(
        joinedload(CasoPostventa.sucursal),
        joinedload(CasoPostventa.cliente),
        joinedload(CasoPostventa.tecnico),
        joinedload(CasoPostventa.presupuestos),
    )
    if tipo is not None:
        consulta = consulta.filter(CasoPostventa.tipo == tipo.value)
    if estado is not None:
        consulta = consulta.filter(CasoPostventa.estado == estado.value)
    if grupo_estado and grupo_estado.strip():
        ge = grupo_estado.strip().upper()
        if ge in ("ENTREGADAS", "ENTREGADOS", "RESUELTAS", "RESUELTOS"):
            consulta = consulta.filter(
                CasoPostventa.estado.in_(
                    [EstadoCasoPostventa.ENTREGADO.value, EstadoCasoPostventa.RECHAZADO.value]
                )
            )
        elif ge in ("PENDIENTES", "EN_PROCESO", "ACTIVOS"):
            consulta = consulta.filter(
                ~CasoPostventa.estado.in_(
                    [EstadoCasoPostventa.ENTREGADO.value, EstadoCasoPostventa.RECHAZADO.value]
                )
            )
    if busqueda and busqueda.strip():
        txt = busqueda.strip()
        consulta = consulta.filter(
            or_(
                CasoPostventa.numero_caso.ilike(f"%{txt}%"),
                CasoPostventa.serial_o_codigo.ilike(f"%{txt}%"),
                CasoPostventa.descripcion_equipo.ilike(f"%{txt}%"),
            )
        )

    casos = consulta.order_by(CasoPostventa.id.desc()).all()
    return [serializar_caso(c, hoy) for c in casos]


@enrutador.post("/casos", status_code=status.HTTP_201_CREATED)
def crear_caso(
    datos: CasoCrearEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    sucursal = bd.query(Sucursal).filter(Sucursal.id == datos.sucursal_id).first()
    if sucursal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="La sucursal seleccionada no existe.",
        )

    if datos.cliente_id is not None:
        cliente = bd.query(Tercero).filter(Tercero.id == datos.cliente_id).first()
        if cliente is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="El cliente seleccionado no existe.",
            )

    serial_norm = ""
    equipo_encontrado: Equipo | None = None
    alerta_garantia: str | None = None
    hoy = obtener_fecha_hoy()

    if datos.serial_o_codigo.strip():
        serial_norm = normalizar_serial(datos.serial_o_codigo)
        equipo_encontrado = bd.query(Equipo).filter(Equipo.serial == serial_norm).first()

        if datos.tipo == TipoCasoPostventa.GARANTIA and equipo_encontrado is not None:
            mov_venta = (
                bd.query(MovimientoInventario)
                .filter(
                    MovimientoInventario.equipo_id == equipo_encontrado.id,
                    MovimientoInventario.tipo == TipoMovimientoInventario.VENTA.value,
                )
                .order_by(MovimientoInventario.fecha.desc())
                .first()
            )
            fecha_ref = (
                mov_venta.fecha.date()
                if mov_venta
                else (equipo_encontrado.fecha_recepcion or equipo_encontrado.creado_en.date())
            )
            dias_transcurridos = (hoy - fecha_ref).days
            if dias_transcurridos > 180:
                alerta_garantia = (
                    f"Garantía vencida: han transcurrido {dias_transcurridos} días "
                    "(límite de cobertura: 180 días)."
                )

    numero_caso = generar_numero_caso(bd, datos.tipo)
    nuevo = CasoPostventa(
        numero_caso=numero_caso,
        tipo=datos.tipo.value,
        sucursal_id=datos.sucursal_id,
        cliente_id=datos.cliente_id,
        equipo_id=equipo_encontrado.id if equipo_encontrado else None,
        serial_o_codigo=serial_norm,
        descripcion_equipo=datos.descripcion_equipo.strip(),
        tipo_marca_color=datos.tipo_marca_color.strip(),
        accesorios_recibidos=datos.accesorios_recibidos.strip(),
        estado_fisico=datos.estado_fisico.strip(),
        clave_equipo=datos.clave_equipo.strip(),
        falla_reportada=datos.falla_reportada.strip(),
        estado=EstadoCasoPostventa.RECIBIDO.value,
        alerta_garantia=alerta_garantia,
    )
    bd.add(nuevo)
    bd.commit()

    caso_completo = (
        bd.query(CasoPostventa)
        .options(
            joinedload(CasoPostventa.sucursal),
            joinedload(CasoPostventa.cliente),
            joinedload(CasoPostventa.tecnico),
            joinedload(CasoPostventa.presupuestos),
        )
        .filter(CasoPostventa.id == nuevo.id)
        .first()
    )
    return serializar_caso(caso_completo, hoy)


@enrutador.post("/casos/{caso_id}/presupuesto", status_code=status.HTTP_201_CREATED)
def crear_presupuesto_caso(
    caso_id: int,
    datos: PresupuestoCrearEntrada,
    _usuario: Usuario = Depends(requerir_roles(*ROLES_TALLER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    caso = bd.query(CasoPostventa).filter(CasoPostventa.id == caso_id).first()
    if caso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Caso no encontrado.")
    if caso.tipo != TipoCasoPostventa.SERVICIO.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Los presupuestos solo aplican para casos de Servicio Técnico (ST).",
        )

    repuestos_serializados = [
        {
            "articulo_id": r.articulo_id,
            "descripcion": r.descripcion.strip(),
            "cantidad": r.cantidad,
            "precio_promo_usd": redondear_usd(r.precio_promo_usd),
        }
        for r in datos.repuestos
    ]
    total_repuestos = sum(
        (r.precio_promo_usd * Decimal(r.cantidad) for r in datos.repuestos),
        Decimal("0.00"),
    )
    total_promo = datos.mano_obra_usd + total_repuestos

    presupuesto = CasoPresupuesto(
        caso_id=caso.id,
        mano_obra_usd=datos.mano_obra_usd,
        repuestos_json=json.dumps(repuestos_serializados, ensure_ascii=False),
        total_promo_usd=total_promo,
        aprobado_cliente=None,
    )
    bd.add(presupuesto)
    caso.estado = EstadoCasoPostventa.ESPERANDO_APROBACION.value
    bd.commit()
    bd.refresh(presupuesto)

    return {
        "id": presupuesto.id,
        "caso_id": caso.id,
        "numero_caso": caso.numero_caso,
        "estado_caso": caso.estado,
        "mano_obra_usd": redondear_usd(presupuesto.mano_obra_usd),
        "repuestos": repuestos_serializados,
        "total_promo_usd": redondear_usd(presupuesto.total_promo_usd),
    }


@enrutador.patch("/casos/{caso_id}/aprobar-presupuesto")
def aprobar_presupuesto_caso(
    caso_id: int,
    datos: PresupuestoAprobarEntrada,
    _usuario: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    caso = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.presupuestos))
        .filter(CasoPostventa.id == caso_id)
        .first()
    )
    if caso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Caso no encontrado.")
    if not caso.presupuestos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Este caso aún no tiene un presupuesto enviado.",
        )

    presupuesto = caso.presupuestos[0]
    presupuesto.aprobado_cliente = datos.aprobado
    presupuesto.fecha_respuesta = datetime.now(timezone.utc)
    presupuesto.nota_cliente = datos.nota_cliente.strip()

    caso.estado = (
        EstadoCasoPostventa.AUTORIZADO.value
        if datos.aprobado
        else EstadoCasoPostventa.LISTO_PARA_ENTREGAR.value
    )
    bd.commit()

    return {
        "caso_id": caso.id,
        "numero_caso": caso.numero_caso,
        "aprobado_cliente": presupuesto.aprobado_cliente,
        "estado": caso.estado,
    }


@enrutador.patch("/casos/{caso_id}/actualizar")
def actualizar_caso(
    caso_id: int,
    datos: CasoActualizarEntrada,
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_TALLER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    caso = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.presupuestos))
        .filter(CasoPostventa.id == caso_id)
        .first()
    )
    if caso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Caso no encontrado.")

    # Regla estricta: ST no puede pasar a TERMINADO sin presupuesto aprobado
    presupuesto_aprobado = next(
        (p for p in caso.presupuestos if p.aprobado_cliente is True),
        None,
    )
    if (
        caso.tipo == TipoCasoPostventa.SERVICIO.value
        and datos.resultado_estado == EstadoCasoPostventa.TERMINADO
        and presupuesto_aprobado is None
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No se puede marcar como TERMINADO un Servicio Técnico (ST) sin presupuesto aprobado por el cliente.",
        )

    if datos.tecnico_id is not None:
        caso.tecnico_id = datos.tecnico_id
    elif caso.tecnico_id is None:
        caso.tecnico_id = usuario_actual.id

    if datos.diagnostico.strip():
        caso.diagnostico = datos.diagnostico.strip()
    if datos.trabajo_realizado.strip():
        caso.trabajo_realizado = datos.trabajo_realizado.strip()

    # Si termina, descontar repuestos usados de Bodega (o los del presupuesto aprobado si no se pasaron)
    if datos.resultado_estado == EstadoCasoPostventa.TERMINADO:
        repuestos_a_descontar: list[tuple[int, int]] = [
            (r.articulo_id, r.cantidad) for r in datos.repuestos_usados
        ]
        if not repuestos_a_descontar and presupuesto_aprobado is not None:
            try:
                lista_pres = json.loads(presupuesto_aprobado.repuestos_json)
            except json.JSONDecodeError:
                lista_pres = []
            for item in lista_pres:
                if item.get("articulo_id"):
                    repuestos_a_descontar.append((int(item["articulo_id"]), int(item.get("cantidad", 1))))

        if repuestos_a_descontar:
            bodega = obtener_bodega(bd)
            for art_id, cant in repuestos_a_descontar:
                disponible = calcular_stock_componente(bd, art_id, bodega.id)
                if disponible < cant:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Stock insuficiente en Bodega para el repuesto ID {art_id} (disponible: {disponible}).",
                    )
                costo_ref = obtener_costo_referencia_articulo(bd, art_id)
                bd.add(
                    CasoRepuestoUsado(
                        caso_id=caso.id,
                        articulo_id=art_id,
                        cantidad=cant,
                        costo_unitario_snapshot_usd=costo_ref,
                    )
                )
                bd.add(
                    MovimientoInventario(
                        tipo=TipoMovimientoInventario.TALLER.value,
                        articulo_id=art_id,
                        equipo_id=None,
                        sucursal_id=bodega.id,
                        cantidad=-cant,
                        costo_unitario_usd=costo_ref,
                        documento_ref=caso.numero_caso,
                        motivo=f"Repuesto usado en caso {caso.numero_caso}",
                        usuario_id=usuario_actual.id,
                    )
                )
        caso.fecha_cierre = datetime.now(timezone.utc)

    for rep in datos.repuestos_faltantes:
        bd.add(
            RepuestoSolicitado(
                origen=OrigenRepuestoSolicitado.CASO_TECNICO.value,
                caso_id=caso.id,
                equipo_id=caso.equipo_id,
                articulo_id=rep.articulo_id,
                descripcion_repuesto=rep.descripcion.strip(),
                cantidad=rep.cantidad,
                estado=EstadoRepuestoSolicitado.PENDIENTE.value,
                solicitado_por_id=usuario_actual.id,
            )
        )

    caso.estado = datos.resultado_estado.value
    bd.commit()

    hoy = obtener_fecha_hoy()
    caso_actualizado = (
        bd.query(CasoPostventa)
        .options(
            joinedload(CasoPostventa.sucursal),
            joinedload(CasoPostventa.cliente),
            joinedload(CasoPostventa.tecnico),
            joinedload(CasoPostventa.presupuestos),
        )
        .filter(CasoPostventa.id == caso.id)
        .first()
    )
    return serializar_caso(caso_actualizado, hoy)


@enrutador.delete("/casos/{caso_id}")
def eliminar_caso(
    caso_id: int,
    usuario_actual: Usuario = Depends(requerir_roles(RolUsuario.DIRECCION)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Elimina permanentemente un caso de Taller (GT / ST) y sus dependencias (exclusivo DIRECCION)."""
    caso = bd.query(CasoPostventa).filter(CasoPostventa.id == caso_id).first()
    if caso is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Caso no encontrado.")

    numero_caso = caso.numero_caso

    # Desvincular devoluciones/garantías que referencien este caso
    from app.modelos_operaciones import DevolucionGarantia

    bd.query(DevolucionGarantia).filter(
        DevolucionGarantia.caso_taller_id == caso.id
    ).update({DevolucionGarantia.caso_taller_id: None}, synchronize_session=False)

    # Eliminar dependencias del caso
    bd.query(RepuestoSolicitado).filter(RepuestoSolicitado.caso_id == caso.id).delete(
        synchronize_session=False
    )
    bd.query(CasoPresupuesto).filter(CasoPresupuesto.caso_id == caso.id).delete(
        synchronize_session=False
    )
    bd.query(CasoRepuestoUsado).filter(CasoRepuestoUsado.caso_id == caso.id).delete(
        synchronize_session=False
    )
    # Revertir movimientos de inventario descontados para este caso (si los hubo)
    bd.query(MovimientoInventario).filter(
        MovimientoInventario.tipo == TipoMovimientoInventario.TALLER.value,
        MovimientoInventario.documento_ref == numero_caso,
    ).delete(synchronize_session=False)

    bd.delete(caso)
    bd.commit()

    return {
        "eliminado": True,
        "caso_id": caso_id,
        "numero_caso": numero_caso,
        "eliminado_por": usuario_actual.nombre,
        "mensaje": f"Caso {numero_caso} eliminado permanentemente.",
    }


def _listar_tecnicos_disponibles(bd: Session) -> list[dict[str, Any]]:
    ids_con_prep = {
        r[0]
        for r in bd.query(Preparacion.tecnico_id).distinct().all()
        if r[0] is not None
    }
    consulta = bd.query(Usuario).filter(Usuario.activo.is_(True))
    if ids_con_prep:
        consulta = consulta.filter(
            or_(
                Usuario.rol == RolUsuario.TECNICO.value,
                Usuario.id.in_(ids_con_prep),
            )
        )
    else:
        consulta = consulta.filter(Usuario.rol == RolUsuario.TECNICO.value)
    usuarios = consulta.order_by(Usuario.nombre.asc()).all()
    return [
        {"id": u.id, "nombre": u.nombre, "rol": u.rol}
        for u in usuarios
    ]


def _serializar_preparacion_detalle(p: Preparacion) -> dict[str, Any]:
    eq = p.equipo
    componentes = [
        {
            "articulo_id": pc.articulo_id,
            "sku": pc.articulo.sku if pc.articulo else None,
            "nombre": pc.articulo.nombre if pc.articulo else f"Artículo #{pc.articulo_id}",
            "cantidad": pc.cantidad,
        }
        for pc in (p.componentes or [])
    ]
    comisionable = (not bool(p.anulada)) and (
        p.tipo != TipoPreparacion.ESPECIAL.value
        or p.aprobada_especial is None
        or p.aprobada_especial is True
    )
    return {
        "id": p.id,
        "fecha": p.fecha.isoformat(),
        "creado_en": p.creado_en.isoformat() if p.creado_en else None,
        "tecnico_id": p.tecnico_id,
        "tecnico_nombre": p.tecnico.nombre if p.tecnico else f"Usuario #{p.tecnico_id}",
        "equipo_id": p.equipo_id,
        "serial": eq.serial if eq else None,
        "modelo": eq.modelo if eq else "",
        "configuracion": eq.configuracion if eq else "",
        "ubicacion": eq.ubicacion.nombre if (eq and eq.ubicacion) else None,
        "estado_actual_equipo": eq.estado if eq else None,
        "tipo": p.tipo,
        "resultado": p.resultado,
        "pago_tecnico_usd": redondear_usd(p.pago_tecnico_usd),
        "estado_comision": p.estado_comision,
        "anulada": bool(p.anulada),
        "aprobada_especial": p.aprobada_especial,
        "aprobada_por_id": p.aprobada_por_id,
        "aprobada_por": p.aprobada_por.nombre if getattr(p, "aprobada_por", None) else None,
        "motivo_anulacion": p.motivo_anulacion or "",
        "comisionable": comisionable,
        "nota": p.nota or "",
        "componentes": componentes,
    }


@enrutador.get("/preparaciones/realizadas")
def listar_preparaciones_realizadas(
    tecnico_id: int | None = Query(default=None),
    desde: date | None = Query(default=None),
    hasta: date | None = Query(default=None),
    busqueda: str | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Listado detallado de preparaciones realizadas por técnico (serial, modelo, componentes, pago y nota)."""
    consulta = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo).joinedload(Equipo.ubicacion),
            joinedload(Preparacion.tecnico),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
    )

    # Si es técnico, solo puede consultar sus propias preparaciones
    if usuario_actual.rol == RolUsuario.TECNICO.value:
        consulta = consulta.filter(Preparacion.tecnico_id == usuario_actual.id)
    elif tecnico_id is not None:
        consulta = consulta.filter(Preparacion.tecnico_id == tecnico_id)

    if desde is not None:
        consulta = consulta.filter(Preparacion.fecha >= desde)
    if hasta is not None:
        consulta = consulta.filter(Preparacion.fecha <= hasta)

    preparaciones = consulta.order_by(Preparacion.fecha.desc(), Preparacion.id.desc()).all()

    q = (busqueda or "").strip().lower()
    if q:
        preparaciones = [
            p
            for p in preparaciones
            if q in (p.equipo.serial.lower() if p.equipo and p.equipo.serial else "")
            or q in (p.equipo.modelo.lower() if p.equipo and p.equipo.modelo else "")
            or q in (p.equipo.configuracion.lower() if p.equipo and p.equipo.configuracion else "")
            or q in (p.tecnico.nombre.lower() if p.tecnico and p.tecnico.nombre else "")
            or q in (p.nota or "").lower()
        ]

    elementos = [_serializar_preparacion_detalle(p) for p in preparaciones]
    total_pago = sum(
        (
            p.pago_tecnico_usd
            for p in preparaciones
            if (not bool(p.anulada))
            and (
                p.tipo != TipoPreparacion.ESPECIAL.value
                or p.aprobada_especial is None
                or p.aprobada_especial is True
            )
        ),
        Decimal("0.00"),
    )
    con_componentes = sum(1 for item in elementos if len(item["componentes"]) > 0)

    resumen_tecnicos: dict[int, dict[str, Any]] = {}
    for p in preparaciones:
        if bool(p.anulada):
            continue
        es_pagable = (
            p.tipo != TipoPreparacion.ESPECIAL.value
            or p.aprobada_especial is None
            or p.aprobada_especial is True
        )
        tid = p.tecnico_id
        if tid not in resumen_tecnicos:
            resumen_tecnicos[tid] = {
                "tecnico_id": tid,
                "tecnico_nombre": p.tecnico.nombre if p.tecnico else f"Usuario #{tid}",
                "cantidad": 0,
                "total_pago_usd": Decimal("0.00"),
            }
        resumen_tecnicos[tid]["cantidad"] += 1
        if es_pagable:
            resumen_tecnicos[tid]["total_pago_usd"] += p.pago_tecnico_usd

    por_tecnico = [
        {
            "tecnico_id": r["tecnico_id"],
            "tecnico_nombre": r["tecnico_nombre"],
            "cantidad": r["cantidad"],
            "total_pago_usd": redondear_usd(r["total_pago_usd"]),
        }
        for r in sorted(resumen_tecnicos.values(), key=lambda x: (-x["cantidad"], x["tecnico_nombre"]))
    ]

    tecnicos_disp = (
        [{"id": usuario_actual.id, "nombre": usuario_actual.nombre, "rol": usuario_actual.rol}]
        if usuario_actual.rol == RolUsuario.TECNICO.value
        else _listar_tecnicos_disponibles(bd)
    )

    return {
        "total_preparaciones": len(elementos),
        "total_pago_usd": redondear_usd(total_pago),
        "con_componentes": con_componentes,
        "por_tecnico": por_tecnico,
        "tecnicos_disponibles": tecnicos_disp,
        "elementos": elementos,
    }


# ---------------- Resumen Mensual del Técnico (sin costos) ----------------

@enrutador.get("/resumen-tecnico")
def obtener_resumen_tecnico(
    mes: int | None = Query(default=None, ge=1, le=12),
    anio: int | None = Query(default=None, ge=2020, le=2100),
    tecnico_id: int | None = Query(default=None),
    usuario_actual: Usuario = Depends(obtener_usuario_actual),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    hoy = obtener_fecha_hoy()
    mes_obj = mes or hoy.month
    anio_obj = anio or hoy.year

    # Si es técnico, solo puede consultar su propio resumen
    if usuario_actual.rol == RolUsuario.TECNICO.value:
        id_objetivo = usuario_actual.id
    else:
        id_objetivo = tecnico_id or usuario_actual.id

    tecnico = bd.query(Usuario).filter(Usuario.id == id_objetivo).first()
    if tecnico is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Técnico no encontrado.")

    preparaciones = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo).joinedload(Equipo.ubicacion),
            joinedload(Preparacion.tecnico),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
        .filter(
            Preparacion.tecnico_id == id_objetivo,
            extract("month", Preparacion.fecha) == mes_obj,
            extract("year", Preparacion.fecha) == anio_obj,
            Preparacion.anulada.is_(False),
            or_(
                Preparacion.tipo != TipoPreparacion.ESPECIAL.value,
                Preparacion.aprobada_especial.is_(None),
                Preparacion.aprobada_especial.is_(True),
            ),
        )
        .order_by(Preparacion.fecha.desc(), Preparacion.id.desc())
        .all()
    )
    pago_preparaciones = sum((p.pago_tecnico_usd for p in preparaciones), Decimal("0.00"))

    estados_comisionables = {
        EstadoCasoPostventa.TERMINADO.value,
        EstadoCasoPostventa.LISTO_PARA_ENTREGAR.value,
        EstadoCasoPostventa.ENTREGADO.value,
    }
    casos_st = (
        bd.query(CasoPostventa)
        .options(joinedload(CasoPostventa.presupuestos))
        .filter(
            CasoPostventa.tecnico_id == id_objetivo,
            CasoPostventa.tipo == TipoCasoPostventa.SERVICIO.value,
            CasoPostventa.estado.in_(estados_comisionables),
            extract("month", CasoPostventa.fecha_ingreso) == mes_obj,
            extract("year", CasoPostventa.fecha_ingreso) == anio_obj,
        )
        .all()
    )

    comision_servicios = Decimal("0.00")
    detalle_servicios: list[dict[str, Any]] = []
    for c in casos_st:
        # Si el caso ST ya está vinculado a una Nota de Venta POS (venta_id),
        # su comisión 50% ya se contabiliza desde la venta POS (evita duplicidad).
        if getattr(c, "venta_id", None) is not None:
            continue
        pres_aprobado = next((p for p in c.presupuestos if p.aprobado_cliente is True), None)
        if pres_aprobado is None:
            continue
        comision = (pres_aprobado.mano_obra_usd * Decimal("0.50")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        comision_servicios += comision
        detalle_servicios.append(
            {
                "numero_caso": c.numero_caso,
                "descripcion_equipo": c.descripcion_equipo,
                "mano_obra_usd": redondear_usd(pres_aprobado.mano_obra_usd),
                "comision_50_usd": redondear_usd(comision),
                "estado": c.estado,
            }
        )

    # Servicios técnicos cobrados desde el POS (50% sobre Precio Promo USD de líneas de servicio)
    ventas_servicios_pos = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles).joinedload(VentaDetalle.articulo))
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.tecnico_id == id_objetivo,
            extract("month", Venta.fecha) == mes_obj,
            extract("year", Venta.fecha) == anio_obj,
        )
        .order_by(Venta.fecha.desc(), Venta.id.desc())
        .all()
    )
    for v in ventas_servicios_pos:
        for det in v.detalles:
            if det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value:
                subtotal_promo = det.precio_promo_usd * Decimal(det.cantidad)
                comision = (subtotal_promo * Decimal("0.50")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                comision_servicios += comision
                detalle_servicios.append(
                    {
                        "numero_caso": v.numero_venta,
                        "descripcion_equipo": (det.descripcion_servicio or det.descripcion),
                        "mano_obra_usd": redondear_usd(subtotal_promo),
                        "comision_50_usd": redondear_usd(comision),
                        "estado": v.estado,
                    }
                )

    # Ventas donde el técnico figura como asesor (1% sobre Precio Promo USD de productos/equipos/componentes)
    ventas_como_asesor = (
        bd.query(Venta)
        .options(joinedload(Venta.detalles).joinedload(VentaDetalle.articulo))
        .filter(
            Venta.estado != EstadoVenta.ANULADA.value,
            Venta.asesor_id == id_objetivo,
            extract("month", Venta.fecha) == mes_obj,
            extract("year", Venta.fecha) == anio_obj,
        )
        .all()
    )
    base_ventas_asesor = Decimal("0.00")
    for v in ventas_como_asesor:
        for det in v.detalles:
            es_servicio = det.articulo is not None and det.articulo.tipo == TipoArticulo.SERVICIO.value
            if not es_servicio:
                base_ventas_asesor += det.precio_promo_usd * Decimal(det.cantidad)

    comision_asesor = (base_ventas_asesor * Decimal("0.02")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    total_mes = pago_preparaciones + comision_servicios + comision_asesor

    tecnicos_disp = (
        [{"id": usuario_actual.id, "nombre": usuario_actual.nombre, "rol": usuario_actual.rol}]
        if usuario_actual.rol == RolUsuario.TECNICO.value
        else _listar_tecnicos_disponibles(bd)
    )

    return {
        "tecnico_id": tecnico.id,
        "tecnico_nombre": tecnico.nombre,
        "mes": mes_obj,
        "anio": anio_obj,
        "cantidad_preparaciones": len(preparaciones),
        "pago_preparaciones_usd": redondear_usd(pago_preparaciones),
        "cantidad_servicios": len(detalle_servicios),
        "comision_servicios_usd": redondear_usd(comision_servicios),
        "comision_asesor_usd": redondear_usd(comision_asesor),
        "total_mes_usd": redondear_usd(total_mes),
        "tecnicos_disponibles": tecnicos_disp,
        "detalle_preparaciones": [
            _serializar_preparacion_detalle(p) for p in preparaciones
        ],
        "detalle_servicios": detalle_servicios,
    }


@enrutador.post("/equipos/{equipo_id}/desglosar")
def desglosar_equipo(
    equipo_id: int,
    datos: "DesgloseEquipoEntrada",
    usuario_actual: Usuario = Depends(requerir_roles(*ROLES_TALLER)),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """
    Registra que a un equipo se le retiraron componentes (desglose), lo devuelve a POR_PREPARAR
    y deja trazabilidad en HistorialEstadoEquipo / Auditoría para habilitar su re-preparación automática.
    """
    from app.modelos_logistica import HistorialEstadoEquipo
    from app.rutas.administracion import registrar_auditoria

    equipo = bd.query(Equipo).filter(Equipo.id == equipo_id).first()
    if equipo is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="El equipo indicado no existe en el inventario.",
        )
    if equipo.estado == EstadoEquipo.VENDIDO.value:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El equipo '{equipo.serial}' ya fue VENDIDO y no puede desglosarse.",
        )

    estado_anterior = equipo.estado
    equipo.estado = EstadoEquipo.POR_PREPARAR.value
    comp_txt = datos.componentes_retirados.strip()
    nota_extra = f" | {datos.nota.strip()}" if datos.nota.strip() else ""
    nota_completa = f"DESGLOSE — Componentes retirados: {comp_txt}{nota_extra}"
    equipo.nota = nota_completa[:500]

    bd.add(
        HistorialEstadoEquipo(
            equipo_id=equipo.id,
            estado_anterior=estado_anterior,
            estado_nuevo=EstadoEquipo.POR_PREPARAR.value,
            usuario_id=usuario_actual.id,
            nota_tecnica=nota_completa,
        )
    )
    bd.add(
        HistorialProcesoEquipo(
            equipo_id=equipo.id,
            estado_anterior=estado_anterior,
            estado_nuevo=EstadoEquipo.POR_PREPARAR.value,
            usuario_id=usuario_actual.id,
            nota=nota_completa,
        )
    )
    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="TALLER",
        accion="EQUIPO_DESGLOSADO",
        entidad_id=equipo.id,
        datos_anteriores={"estado": estado_anterior},
        datos_nuevos={
            "serial": equipo.serial,
            "estado": EstadoEquipo.POR_PREPARAR.value,
            "componentes_retirados": comp_txt,
        },
    )
    bd.commit()
    return {
        "mensaje": f"Equipo {equipo.serial} marcado como DESGLOSADO (pasa a POR_PREPARAR y queda habilitado para re-preparación).",
        "equipo_id": equipo.id,
        "serial": equipo.serial,
        "estado_anterior": estado_anterior,
        "estado_nuevo": equipo.estado,
        "nota": nota_completa,
    }


class AprobarEspecialEntrada(BaseModel):
    aprobada: bool
    motivo: str = Field(default="", max_length=400)


class AnularPreparacionEntrada(BaseModel):
    motivo: str = Field(..., min_length=4, max_length=400)


@enrutador.patch("/preparaciones/{preparacion_id}/aprobar-especial")
def aprobar_preparacion_especial(
    preparacion_id: int,
    datos: AprobarEspecialEntrada,
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Aprobación obligatoria de Dirección/Admin para preparaciones ESPECIALES antes de sumar al costo y comisiones."""
    from app.rutas.administracion import registrar_auditoria
    from app.servicios.contabilidad import crear_asiento_contable

    prep = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo),
            joinedload(Preparacion.tecnico),
            joinedload(Preparacion.aprobada_por),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
        .filter(Preparacion.id == preparacion_id)
        .first()
    )
    if prep is None:
        raise HTTPException(status_code=404, detail="Preparación no encontrada.")
    if prep.tipo != TipoPreparacion.ESPECIAL.value:
        raise HTTPException(status_code=400, detail="Solo las preparaciones de tipo ESPECIAL requieren aprobación.")
    if prep.anulada:
        raise HTTPException(status_code=400, detail="Esta preparación ya se encuentra anulada.")
    if prep.aprobada_especial is True:
        raise HTTPException(status_code=400, detail="Esta preparación especial ya fue aprobada.")

    eq = prep.equipo
    monto = Decimal(prep.pago_tecnico_usd or 0)
    hoy = obtener_fecha_hoy()

    if datos.aprobada:
        prep.aprobada_especial = True
        prep.aprobada_por_id = usuario_actual.id
        prep.estado_comision = "PENDIENTE"
        if eq is not None and monto > Decimal("0"):
            primer_base = (
                eq.primer_costo_usd
                if (eq.primer_costo_usd and eq.primer_costo_usd > Decimal("0"))
                else ((eq.costo_compra_usd or Decimal("0.00")) + (eq.costo_flete_usd or Decimal("0.00")))
            )
            eq.primer_costo_usd = primer_base
            eq.comision_preparacion_usd = (eq.comision_preparacion_usd or Decimal("0.00")) + monto
            eq.costo_taller_usd = (eq.costo_componentes_usd or Decimal("0.00")) + eq.comision_preparacion_usd
            eq.costo_final_usd = primer_base + (eq.costo_componentes_usd or Decimal("0.00")) + eq.comision_preparacion_usd
            cta_dest = "1.1.03" if eq.estado == EstadoEquipo.LISTO.value else "1.1.04"
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=hoy,
                descripcion=f"Aprobación mano de obra preparación especial {eq.serial} (#{prep.id})",
                origen_tipo="PREPARACION_ESPECIAL",
                origen_id=prep.id,
                lineas=[
                    {"cuenta_codigo": cta_dest, "debe_usd": monto, "haber_usd": Decimal("0"), "nota": f"Mano de obra especial {eq.serial}"},
                    {"cuenta_codigo": "2.1.02", "debe_usd": Decimal("0"), "haber_usd": monto, "nota": f"Comisión por pagar preparación especial #{prep.id}"},
                ],
            )
            bd.add(
                MovimientoInventario(
                    tipo=TipoMovimientoInventario.TALLER.value,
                    articulo_id=eq.articulo_id,
                    equipo_id=eq.id,
                    sucursal_id=eq.ubicacion_id,
                    cantidad=0,
                    costo_unitario_usd=monto,
                    documento_ref=f"PREP-ESP-{prep.id}",
                    motivo=f"Aprobación preparación especial #{prep.id} (${float(monto):.2f})",
                    usuario_id=usuario_actual.id,
                )
            )
        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="TALLER",
            accion="PREPARACION_ESPECIAL_APROBADA",
            entidad_id=prep.id,
            datos_nuevos={"serial": eq.serial if eq else "", "pago_tecnico_usd": redondear_usd(monto)},
        )
    else:
        prep.aprobada_especial = False
        prep.aprobada_por_id = usuario_actual.id
        prep.anulada = True
        prep.estado_comision = "ANULADA"
        prep.motivo_anulacion = (datos.motivo or "Rechazada por Dirección/Administración").strip()
        registrar_auditoria(
            bd,
            usuario=usuario_actual,
            modulo="TALLER",
            accion="PREPARACION_ESPECIAL_RECHAZADA",
            entidad_id=prep.id,
            datos_nuevos={"serial": eq.serial if eq else "", "motivo": prep.motivo_anulacion},
        )

    bd.commit()
    bd.refresh(prep)
    return _serializar_preparacion_detalle(prep)


@enrutador.patch("/preparaciones/{preparacion_id}/anular")
def anular_preparacion(
    preparacion_id: int,
    datos: AnularPreparacionEntrada,
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Anula una preparación (solo Dirección/Admin), revierte su comisión del costo del equipo y la excluye de comisiones/nómina."""
    from app.rutas.administracion import registrar_auditoria
    from app.servicios.contabilidad import crear_asiento_contable

    prep = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo),
            joinedload(Preparacion.tecnico),
            joinedload(Preparacion.aprobada_por),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
        .filter(Preparacion.id == preparacion_id)
        .first()
    )
    if prep is None:
        raise HTTPException(status_code=404, detail="Preparación no encontrada.")
    if prep.anulada:
        raise HTTPException(status_code=400, detail="Esta preparación ya está anulada.")

    eq = prep.equipo
    monto = Decimal(prep.pago_tecnico_usd or 0)
    estaba_aplicada = (
        prep.tipo != TipoPreparacion.ESPECIAL.value
        or prep.aprobada_especial is None
        or prep.aprobada_especial is True
    )
    era_especial_aprobada = (
        prep.tipo == TipoPreparacion.ESPECIAL.value and prep.aprobada_especial is True
    )
    hoy = obtener_fecha_hoy()

    prep.anulada = True
    prep.estado_comision = "ANULADA"
    prep.motivo_anulacion = datos.motivo.strip()

    if eq is not None and estaba_aplicada and monto > Decimal("0"):
        primer_base = (
            eq.primer_costo_usd
            if (eq.primer_costo_usd and eq.primer_costo_usd > Decimal("0"))
            else ((eq.costo_compra_usd or Decimal("0.00")) + (eq.costo_flete_usd or Decimal("0.00")))
        )
        nueva_com = max(Decimal("0.00"), (eq.comision_preparacion_usd or Decimal("0.00")) - monto)
        eq.comision_preparacion_usd = nueva_com
        eq.costo_taller_usd = (eq.costo_componentes_usd or Decimal("0.00")) + nueva_com
        eq.costo_final_usd = primer_base + (eq.costo_componentes_usd or Decimal("0.00")) + nueva_com

        if era_especial_aprobada:
            cta_orig = "1.1.03" if eq.estado == EstadoEquipo.LISTO.value else "1.1.04"
            crear_asiento_contable(
                bd=bd,
                usuario=usuario_actual,
                fecha_op=hoy,
                descripcion=f"Reverso anulación preparación especial {eq.serial} (#{prep.id})",
                origen_tipo="PREPARACION_ANULADA",
                origen_id=prep.id,
                lineas=[
                    {"cuenta_codigo": "2.1.02", "debe_usd": monto, "haber_usd": Decimal("0"), "nota": f"Reverso comisión por pagar prep #{prep.id}"},
                    {"cuenta_codigo": cta_orig, "debe_usd": Decimal("0"), "haber_usd": monto, "nota": f"Reverso mano de obra especial {eq.serial}"},
                ],
            )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="TALLER",
        accion="PREPARACION_ANULADA",
        entidad_id=prep.id,
        datos_nuevos={
            "serial": eq.serial if eq else "",
            "monto_revertido_usd": redondear_usd(monto) if estaba_aplicada else 0.0,
            "motivo": prep.motivo_anulacion,
        },
    )
    bd.commit()
    bd.refresh(prep)
    return _serializar_preparacion_detalle(prep)


class AjustarEspecialEntrada(BaseModel):
    pago_tecnico_usd: Decimal = Field(..., gt=Decimal("0"))
    nota: str | None = Field(default=None, max_length=500)


@enrutador.patch("/preparaciones/{preparacion_id}/ajustar-especial")
def ajustar_preparacion_especial(
    preparacion_id: int,
    datos: AjustarEspecialEntrada,
    usuario_actual: Usuario = Depends(
        requerir_roles(RolUsuario.DIRECCION, RolUsuario.ADMINISTRACION)
    ),
    bd: Session = Depends(obtener_bd),
) -> dict[str, Any]:
    """Permite a Dirección/Admin corregir/convertir una preparación a ESPECIAL con su monto real, ajustando equipo y contabilidad."""
    from app.rutas.administracion import registrar_auditoria
    from app.servicios.contabilidad import crear_asiento_contable

    prep = (
        bd.query(Preparacion)
        .options(
            joinedload(Preparacion.equipo),
            joinedload(Preparacion.tecnico),
            joinedload(Preparacion.aprobada_por),
            joinedload(Preparacion.componentes).joinedload(PreparacionComponente.articulo),
        )
        .filter(Preparacion.id == preparacion_id)
        .first()
    )
    if prep is None:
        raise HTTPException(status_code=404, detail="Preparación no encontrada.")
    if prep.anulada:
        raise HTTPException(status_code=400, detail="No se puede ajustar una preparación anulada.")

    monto_nuevo = Decimal(str(datos.pago_tecnico_usd)).quantize(Decimal("0.01"))
    ya_aplicado = (
        Decimal(prep.pago_tecnico_usd or 0)
        if (
            prep.tipo != TipoPreparacion.ESPECIAL.value
            or prep.aprobada_especial is None
            or prep.aprobada_especial is True
        )
        else Decimal("0.00")
    )
    delta = (monto_nuevo - ya_aplicado).quantize(Decimal("0.01"))

    eq = prep.equipo
    hoy = obtener_fecha_hoy()
    prep_anterior = {
        "tipo": prep.tipo,
        "pago_tecnico_usd": redondear_usd(Decimal(prep.pago_tecnico_usd or 0)),
        "aprobada_especial": prep.aprobada_especial,
    }

    prep.tipo = TipoPreparacion.ESPECIAL.value
    prep.pago_tecnico_usd = monto_nuevo
    prep.aprobada_especial = True
    prep.aprobada_por_id = usuario_actual.id
    if datos.nota is not None and datos.nota.strip():
        prep.nota = datos.nota.strip()[:500]

    if eq is not None and delta != Decimal("0.00"):
        primer_base = (
            eq.primer_costo_usd
            if (eq.primer_costo_usd and eq.primer_costo_usd > Decimal("0"))
            else ((eq.costo_compra_usd or Decimal("0.00")) + (eq.costo_flete_usd or Decimal("0.00")))
        )
        eq.primer_costo_usd = primer_base
        nueva_com = max(Decimal("0.00"), (eq.comision_preparacion_usd or Decimal("0.00")) + delta)
        eq.comision_preparacion_usd = nueva_com
        eq.costo_taller_usd = (eq.costo_componentes_usd or Decimal("0.00")) + nueva_com
        eq.costo_final_usd = primer_base + (eq.costo_componentes_usd or Decimal("0.00")) + nueva_com

        cta_costo = (
            "5.1.01"
            if eq.estado == EstadoEquipo.VENDIDO.value
            else ("1.1.03" if eq.estado == EstadoEquipo.LISTO.value else "1.1.04")
        )
        if delta > Decimal("0"):
            lineas = [
                {"cuenta_codigo": cta_costo, "debe_usd": delta, "haber_usd": Decimal("0"), "nota": f"Ajuste prep. especial {eq.serial} (#{prep.id})"},
                {"cuenta_codigo": "2.1.02", "debe_usd": Decimal("0"), "haber_usd": delta, "nota": f"Comisión por pagar ajuste prep #{prep.id}"},
            ]
        else:
            abs_d = abs(delta)
            lineas = [
                {"cuenta_codigo": "2.1.02", "debe_usd": abs_d, "haber_usd": Decimal("0"), "nota": f"Reverso ajuste prep #{prep.id}"},
                {"cuenta_codigo": cta_costo, "debe_usd": Decimal("0"), "haber_usd": abs_d, "nota": f"Reverso costo prep. especial {eq.serial}"},
            ]
        crear_asiento_contable(
            bd=bd,
            usuario=usuario_actual,
            fecha_op=hoy,
            descripcion=f"Ajuste preparación especial {eq.serial} (#{prep.id}) -> ${float(monto_nuevo):.2f}",
            origen_tipo="PREPARACION_ESPECIAL",
            origen_id=prep.id,
            lineas=lineas,
        )

    registrar_auditoria(
        bd,
        usuario=usuario_actual,
        modulo="TALLER",
        accion="PREPARACION_ESPECIAL_AJUSTADA",
        entidad_id=prep.id,
        datos_anteriores=prep_anterior,
        datos_nuevos={
            "serial": eq.serial if eq else "",
            "tipo": prep.tipo,
            "pago_tecnico_usd": redondear_usd(monto_nuevo),
            "delta_usd": redondear_usd(delta),
        },
    )
    bd.commit()
    bd.refresh(prep)
    return _serializar_preparacion_detalle(prep)
