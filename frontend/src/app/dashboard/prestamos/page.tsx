"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRightLeft,
  Boxes,
  CheckCircle2,
  ClipboardList,
  Copy,
  Eye,
  FileText,
  Laptop,
  Loader2,
  MessageCircle,
  Plus,
  RotateCcw,
  Search,
  Trash2,
  X,
  XCircle,
} from "lucide-react";
import {
  descargarPdfApi,
  ErrorApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import { usarSesion } from "@/contexto/SesionContexto";

interface PrestamoItem {
  id: number;
  tipo_item: "EQUIPO" | "COMPONENTE";
  equipo_id: number | null;
  serial: string;
  componente_id: number | null;
  sku: string;
  descripcion: string;
  cantidad_prestada: number;
  cantidad_devuelta: number;
  cantidad_convertida: number;
  cantidad_pendiente: number;
  estado_previo_equipo: string;
  estado_entrega: string;
  estado_devolucion: string;
  nota_devolucion: string;
  precio_sugerido_usd: number;
}

interface Prestamo {
  id: number;
  codigo: string;
  tipo_destinatario: string;
  destinatario_nombre: string;
  destinatario_documento: string;
  destinatario_telefono: string;
  sede_origen_id: number;
  sede_origen: string;
  responsable_id: number;
  responsable: string;
  fecha_prestamo: string;
  fecha_estimada_devolucion: string;
  fecha_devolucion_real: string | null;
  estado: string;
  mensaje: string;
  nota: string;
  prenota_id: number | null;
  prenota_numero: string | null;
  nota_venta_id: number | null;
  nota_venta_numero: string | null;
  cantidad_pendiente_total: number;
  mensaje_whatsapp: string;
  url_whatsapp: string;
  items: PrestamoItem[];
}

interface PrestamosListResp {
  kpis: {
    prestamos_activos: number;
    equipos_en_prestamo: number;
    componentes_prestados: number;
    prestamos_vencidos: number;
  };
  prestamos: Prestamo[];
}

interface SucursalOpt {
  id: number;
  nombre: string;
}

interface EquipoDisp {
  id: number;
  serial: string;
  modelo: string;
  configuracion?: string;
  ubicacion_id: number;
  estado: string;
  precio_promo_usd?: number;
}

interface SaldoComponente {
  articulo_id: number;
  sku: string;
  descripcion: string;
  sucursal_id: number;
  stock_actual: number;
  precio_promo_usd?: number;
}

interface InstrumentoOpt {
  id: number;
  nombre: string;
  moneda: string;
}

interface UsuarioOpt {
  id: number;
  nombre: string;
  rol: string;
  activo?: boolean;
}

const TIPOS_DESTINATARIO = [
  { value: "CLIENTE", label: "Cliente" },
  { value: "EMPLEADO_TECNICO", label: "Empleado / Técnico" },
  { value: "ALIADO_CONSIGNACION", label: "Aliado / Consignación" },
  { value: "SEDE_INTERNA", label: "Sede Interna" },
];

const BADGE_ESTADO: Record<string, string> = {
  ACTIVO: "bg-sky-100 text-sky-800 border-sky-200",
  DEVUELTO_PARCIAL: "bg-amber-100 text-amber-800 border-amber-200",
  DEVUELTO: "bg-emerald-100 text-emerald-800 border-emerald-200",
  CONVERTIDO_PRENOTA: "bg-indigo-100 text-indigo-800 border-indigo-200",
  CONVERTIDO_VENTA: "bg-teal-100 text-teal-800 border-teal-200",
  VENCIDO: "bg-rose-100 text-rose-800 border-rose-300",
  ANULADO: "bg-slate-200 text-slate-600 border-slate-300",
};

function hoyMasDias(dias: number): string {
  const d = new Date();
  d.setDate(d.getDate() + dias);
  return d.toISOString().slice(0, 10);
}

export default function PaginaPrestamosInventario() {
  const { usuario } = usarSesion();
  const puedeAnular =
    usuario?.rol === "DIRECCION" ||
    usuario?.rol === "ADMINISTRACION" ||
    usuario?.rol === "DIRECTOR";

  const [datos, setDatos] = useState<PrestamosListResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Filtros
  const [filtroEstado, setFiltroEstado] = useState("");
  const [filtroTipoDest, setFiltroTipoDest] = useState("");
  const [busqueda, setBusqueda] = useState("");

  // Catálogos auxiliares
  const [sucursales, setSucursales] = useState<SucursalOpt[]>([]);
  const [equiposDisp, setEquiposDisp] = useState<EquipoDisp[]>([]);
  const [componentesDisp, setComponentesDisp] = useState<SaldoComponente[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoOpt[]>([]);
  const [usuarios, setUsuarios] = useState<UsuarioOpt[]>([]);

  // Modal Nuevo Préstamo
  const [modalNuevo, setModalNuevo] = useState(false);
  const [sedeOrigenId, setSedeOrigenId] = useState<number>(1);
  const [tipoDest, setTipoDest] = useState("CLIENTE");
  const [destNombre, setDestNombre] = useState("");
  const [destDoc, setDestDoc] = useState("");
  const [destTel, setDestTel] = useState("");
  const [fechaEst, setFechaEst] = useState(hoyMasDias(3));
  const [mensajeNuevo, setMensajeNuevo] = useState("");
  const [notaNuevo, setNotaNuevo] = useState("");
  const [busqEq, setBusqEq] = useState("");
  const [busqComp, setBusqComp] = useState("");
  const [cantCompAdd, setCantCompAdd] = useState(1);
  const [carritoNuevo, setCarritoNuevo] = useState<
    {
      tipo_item: "EQUIPO" | "COMPONENTE";
      equipo_id?: number;
      serial?: string;
      componente_id?: number;
      sku?: string;
      descripcion: string;
      cantidad_prestada: number;
      estado_entrega: string;
    }[]
  >([]);
  const [guardando, setGuardando] = useState(false);

  // Modal Detalle
  const [prestamoDetalle, setPrestamoDetalle] = useState<Prestamo | null>(null);

  // Modal Devolución
  const [prestamoDevolver, setPrestamoDevolver] = useState<Prestamo | null>(null);
  const [devItems, setDevItems] = useState<
    Record<
      number,
      { seleccionado: boolean; cantidad: number; con_novedad: boolean; nota: string }
    >
  >({});
  const [notaDevGeneral, setNotaDevGeneral] = useState("");

  // Modal Conversión a Prenota / Nota de Venta
  const [prestamoConvertir, setPrestamoConvertir] = useState<Prestamo | null>(null);
  const [convDestino, setConvDestino] = useState<"PRENOTA" | "NOTA_VENTA">("PRENOTA");
  const [convClienteNombre, setConvClienteNombre] = useState("");
  const [convClienteDoc, setConvClienteDoc] = useState("");
  const [convClienteTel, setConvClienteTel] = useState("");
  const [convAsesorId, setConvAsesorId] = useState<number | "">("");
  const [convQuedaSaldo, setConvQuedaSaldo] = useState(false);
  const [convInstId, setConvInstId] = useState<number | "">("");
  const [convMontoPago, setConvMontoPago] = useState("");
  const [convRefPago, setConvRefPago] = useState("");
  const [convOrdenCashea, setConvOrdenCashea] = useState("");
  const [convNota, setConvNota] = useState("");
  const [convItems, setConvItems] = useState<
    Record<number, { seleccionado: boolean; cantidad: number; precio: string }>
  >({});
  const [resultadoConversion, setResultadoConversion] = useState<{
    tipo: string;
    id: number;
    numero: string;
  } | null>(null);

  const cargarPrestamos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (filtroEstado) qs.set("estado", filtroEstado);
      if (filtroTipoDest) qs.set("tipo_destinatario", filtroTipoDest);
      if (busqueda.trim()) qs.set("busqueda", busqueda.trim());
      const resp = await solicitarApi<PrestamosListResp>(
        `/api/prestamos${qs.toString() ? `?${qs.toString()}` : ""}`
      );
      setDatos(resp);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando préstamos.");
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, filtroTipoDest, busqueda]);

  useEffect(() => {
    void cargarPrestamos();
  }, [cargarPrestamos]);

  const cargarCatalogosModal = useCallback(async () => {
    try {
      const [sucs, eqs, kardex, insts, usrs] = await Promise.all([
        solicitarApi<SucursalOpt[]>("/api/sucursales").catch(() => []),
        solicitarApi<EquipoDisp[]>("/api/logistica/inventario/equipos?estado=LISTO").catch(() => []),
        solicitarApi<{ saldos: SaldoComponente[] }>("/api/logistica/inventario/kardex?solo_con_stock=true").catch(
          () => ({ saldos: [] })
        ),
        solicitarApi<InstrumentoOpt[]>("/api/tesoreria/instrumentos").catch(() => []),
        solicitarApi<UsuarioOpt[]>("/api/usuarios/operativos").catch(() => []),
      ]);
      setSucursales(sucs);
      if (sucs.length > 0 && !sucs.some((s) => s.id === sedeOrigenId)) {
        setSedeOrigenId(sucs[0].id);
      }
      setEquiposDisp(eqs);
      setComponentesDisp(kardex.saldos || []);
      setInstrumentos(insts);
      setUsuarios(usrs.filter((u) => u.activo !== false));
    } catch {
      // Silencioso
    }
  }, [sedeOrigenId]);

  useEffect(() => {
    void cargarCatalogosModal();
  }, [cargarCatalogosModal]);

  const equiposSede = useMemo(() => {
    const q = busqEq.trim().toLowerCase();
    return equiposDisp
      .filter((e) => e.ubicacion_id === sedeOrigenId)
      .filter((e) => !carritoNuevo.some((c) => c.equipo_id === e.id))
      .filter(
        (e) =>
          !q ||
          e.serial.toLowerCase().includes(q) ||
          (e.modelo || "").toLowerCase().includes(q)
      )
      .slice(0, 12);
  }, [equiposDisp, sedeOrigenId, busqEq, carritoNuevo]);

  const componentesSede = useMemo(() => {
    const q = busqComp.trim().toLowerCase();
    return componentesDisp
      .filter((c) => c.sucursal_id === sedeOrigenId && c.stock_actual > 0)
      .filter(
        (c) =>
          !q ||
          c.sku.toLowerCase().includes(q) ||
          c.descripcion.toLowerCase().includes(q)
      )
      .slice(0, 12);
  }, [componentesDisp, sedeOrigenId, busqComp]);

  const vistaPreviaWhatsApp = useMemo(() => {
    const sedeNom = sucursales.find((s) => s.id === sedeOrigenId)?.nombre || "MegaLaptop";
    const lineas = carritoNuevo.map((it) =>
      it.tipo_item === "EQUIPO"
        ? `• [Equipo] ${it.descripcion} · Serial: ${it.serial} (${it.estado_entrega})`
        : `• [Componente] ${it.descripcion} (${it.sku}) · Cant: ${it.cantidad_prestada}`
    );
    const partes = [
      `*NOTA DE PRÉSTAMO — MEGALAPTOP C.A.*`,
      `Sede: ${sedeNom}`,
      `Destinatario: ${destNombre || "(Nombre)"}`,
      `Retorno estimado: ${fechaEst}`,
      "",
      "*Ítems entregados:*",
      ...(lineas.length > 0 ? lineas : ["• (Agrega equipos o componentes)"]),
    ];
    if (mensajeNuevo.trim()) partes.push("", `Mensaje: ${mensajeNuevo.trim()}`);
    if (notaNuevo.trim()) partes.push("", `Nota / Observaciones: ${notaNuevo.trim()}`);
    return partes.join("\n");
  }, [sucursales, sedeOrigenId, destNombre, fechaEst, carritoNuevo, mensajeNuevo, notaNuevo]);

  const crearPrestamo = async (e: React.FormEvent) => {
    e.preventDefault();
    if (carritoNuevo.length === 0) {
      setError("Agrega al menos un equipo o componente al préstamo.");
      return;
    }
    setGuardando(true);
    setError(null);
    try {
      const resp = await solicitarApi<Prestamo>("/api/prestamos", {
        method: "POST",
        body: JSON.stringify({
          tipo_destinatario: tipoDest,
          destinatario_nombre: destNombre.trim(),
          destinatario_documento: destDoc.trim(),
          destinatario_telefono: destTel.trim(),
          sede_origen_id: sedeOrigenId,
          fecha_estimada_devolucion: fechaEst,
          mensaje: mensajeNuevo.trim(),
          nota: notaNuevo.trim(),
          items: carritoNuevo.map((c) => ({
            tipo_item: c.tipo_item,
            equipo_id: c.equipo_id,
            serial: c.serial || "",
            componente_id: c.componente_id,
            sku: c.sku || "",
            cantidad_prestada: c.cantidad_prestada,
            estado_entrega: c.estado_entrega,
          })),
        }),
      });
      setExito(`Préstamo ${resp.codigo} creado correctamente.`);
      setModalNuevo(false);
      setDestNombre("");
      setDestDoc("");
      setDestTel("");
      setMensajeNuevo("");
      setNotaNuevo("");
      setCarritoNuevo([]);
      await Promise.all([cargarPrestamos(), cargarCatalogosModal()]);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo crear el préstamo.");
    } finally {
      setGuardando(false);
    }
  };

  const abrirModalDevolucion = (p: Prestamo) => {
    const mapa: Record<
      number,
      { seleccionado: boolean; cantidad: number; con_novedad: boolean; nota: string }
    > = {};
    for (const it of p.items) {
      if (it.cantidad_pendiente > 0) {
        mapa[it.id] = {
          seleccionado: true,
          cantidad: it.cantidad_pendiente,
          con_novedad: false,
          nota: "",
        };
      }
    }
    setDevItems(mapa);
    setNotaDevGeneral("");
    setPrestamoDevolver(p);
  };

  const confirmarDevolucion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prestamoDevolver) return;
    const seleccion = Object.entries(devItems)
      .filter(([, v]) => v.seleccionado && v.cantidad > 0)
      .map(([id, v]) => ({
        item_id: Number(id),
        cantidad_devolver: v.cantidad,
        con_novedad: v.con_novedad,
        estado_devolucion: v.con_novedad ? "CON_NOVEDAD" : "OPERATIVO",
        nota_devolucion: v.nota.trim(),
      }));
    if (seleccion.length === 0) {
      setError("Selecciona al menos un ítem para devolver.");
      return;
    }
    setGuardando(true);
    setError(null);
    try {
      const resp = await solicitarApi<Prestamo>(
        `/api/prestamos/${prestamoDevolver.id}/devolver`,
        {
          method: "PATCH",
          body: JSON.stringify({ items: seleccion, nota_general: notaDevGeneral.trim() }),
        }
      );
      setExito(`Devolución registrada en ${resp.codigo} (${resp.estado}).`);
      setPrestamoDevolver(null);
      await Promise.all([cargarPrestamos(), cargarCatalogosModal()]);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error registrando devolución.");
    } finally {
      setGuardando(false);
    }
  };

  const abrirModalConversion = (p: Prestamo) => {
    const mapa: Record<number, { seleccionado: boolean; cantidad: number; precio: string }> = {};
    for (const it of p.items) {
      if (it.cantidad_pendiente > 0) {
        mapa[it.id] = {
          seleccionado: true,
          cantidad: it.cantidad_pendiente,
          precio: String(it.precio_sugerido_usd || 0),
        };
      }
    }
    setConvItems(mapa);
    setConvDestino("PRENOTA");
    setConvClienteNombre(p.destinatario_nombre);
    setConvClienteDoc(p.destinatario_documento || "");
    setConvClienteTel(p.destinatario_telefono || "");
    setConvAsesorId(usuario?.id || "");
    setConvQuedaSaldo(false);
    setConvInstId(instrumentos[0]?.id || "");
    setConvMontoPago("");
    setConvRefPago("");
    setConvOrdenCashea("");
    setConvNota("");
    setResultadoConversion(null);
    setPrestamoConvertir(p);
  };

  const totalConversionPreview = useMemo(() => {
    return Object.values(convItems).reduce((acc, v) => {
      if (!v.seleccionado) return acc;
      return acc + (Number(v.precio) || 0) * (v.cantidad || 0);
    }, 0);
  }, [convItems]);

  const confirmarConversion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!prestamoConvertir) return;
    const seleccion = Object.entries(convItems)
      .filter(([, v]) => v.seleccionado && v.cantidad > 0)
      .map(([id, v]) => ({
        item_id: Number(id),
        cantidad_convertir: v.cantidad,
        precio_unitario_usd: Number(v.precio) || 0,
      }));
    if (seleccion.length === 0) {
      setError("Selecciona al menos un ítem para convertir.");
      return;
    }

    const pagos: { instrumento_id: number; monto_moneda_origen: number; referencia: string }[] = [];
    if (convDestino === "NOTA_VENTA" && !convQuedaSaldo && convInstId && Number(convMontoPago) > 0) {
      pagos.push({
        instrumento_id: Number(convInstId),
        monto_moneda_origen: Number(convMontoPago),
        referencia: convRefPago.trim(),
      });
    }

    setGuardando(true);
    setError(null);
    try {
      const resp = await solicitarApi<{
        prestamo: Prestamo;
        documento: { tipo: string; id: number; numero: string };
      }>(`/api/prestamos/${prestamoConvertir.id}/convertir`, {
        method: "POST",
        body: JSON.stringify({
          destino: convDestino,
          items: seleccion,
          cliente_nombre: convClienteNombre.trim(),
          cliente_documento: convClienteDoc.trim(),
          cliente_telefono: convClienteTel.trim(),
          asesor_id: convAsesorId ? Number(convAsesorId) : undefined,
          sucursal_id: prestamoConvertir.sede_origen_id,
          vigencia_horas: 48,
          pagos,
          queda_con_saldo: convQuedaSaldo || pagos.length === 0,
          sin_cargador: true,
          numero_orden_cashea: convOrdenCashea.trim(),
          nota: convNota.trim(),
        }),
      });
      setResultadoConversion(resp.documento);
      setExito(
        `Préstamo ${prestamoConvertir.codigo} convertido a ${resp.documento.tipo} ${resp.documento.numero}.`
      );
      await Promise.all([cargarPrestamos(), cargarCatalogosModal()]);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error convirtiendo préstamo.");
    } finally {
      setGuardando(false);
    }
  };

  const anularPrestamo = async (p: Prestamo) => {
    const motivo = window.prompt(`Motivo de anulación para ${p.codigo}:`);
    if (!motivo || motivo.trim().length < 3) return;
    setError(null);
    try {
      await solicitarApi(`/api/prestamos/${p.id}/anular`, {
        method: "PATCH",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setExito(`Préstamo ${p.codigo} anulado y stock revertido.`);
      setPrestamoDetalle(null);
      await Promise.all([cargarPrestamos(), cargarCatalogosModal()]);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo anular el préstamo.");
    }
  };

  const copiarTexto = async (txt: string, label: string) => {
    try {
      await navigator.clipboard.writeText(txt);
      setExito(`${label} copiado al portapapeles.`);
    } catch {
      setError("No se pudo copiar al portapapeles.");
    }
  };

  const kpis = datos?.kpis || {
    prestamos_activos: 0,
    equipos_en_prestamo: 0,
    componentes_prestados: 0,
    prestamos_vencidos: 0,
  };

  return (
    <div className="space-y-6">
      {/* Encabezado */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-[#152652] flex items-center gap-2">
            <ClipboardList className="w-6 h-6 text-[#0FA8E0]" />
            Préstamos de Equipos y Componentes
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Control de salidas en préstamo, Nota PDF con firmas, mensaje WhatsApp y conversión directa a Prenota o Nota de Venta.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setError(null);
            setModalNuevo(true);
            void cargarCatalogosModal();
          }}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#0FA8E0] hover:bg-[#0b8fc0] text-white text-xs font-black shadow-sm cursor-pointer"
        >
          <Plus className="w-4 h-4" />
          Nuevo Préstamo
        </button>
      </div>

      {/* Alertas */}
      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-800 flex items-center justify-between gap-2">
          <span>{error}</span>
          <button type="button" onClick={() => setError(null)} className="cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}
      {exito && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-semibold text-emerald-800 flex items-center justify-between gap-2">
          <span>{exito}</span>
          <button type="button" onClick={() => setExito(null)} className="cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* 4 Tarjetas KPI */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <button
          type="button"
          onClick={() => setFiltroEstado(filtroEstado === "ACTIVO" ? "" : "ACTIVO")}
          className="rounded-2xl border border-slate-200 bg-white p-4 text-left hover:border-[#0FA8E0] transition cursor-pointer"
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase text-slate-500">Préstamos Activos</span>
            <ClipboardList className="w-4 h-4 text-[#0FA8E0]" />
          </div>
          <p className="text-2xl font-black text-[#152652] mt-2 tabular-nums">
            {kpis.prestamos_activos}
          </p>
        </button>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase text-slate-500">Equipos en Préstamo</span>
            <Laptop className="w-4 h-4 text-[#1F3673]" />
          </div>
          <p className="text-2xl font-black text-[#1F3673] mt-2 tabular-nums">
            {kpis.equipos_en_prestamo}
          </p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase text-slate-500">Componentes Prestados</span>
            <Boxes className="w-4 h-4 text-indigo-600" />
          </div>
          <p className="text-2xl font-black text-indigo-700 mt-2 tabular-nums">
            {kpis.componentes_prestados}
          </p>
        </div>
        <button
          type="button"
          onClick={() => setFiltroEstado(filtroEstado === "VENCIDO" ? "" : "VENCIDO")}
          className={`rounded-2xl border p-4 text-left transition cursor-pointer ${
            kpis.prestamos_vencidos > 0
              ? "border-rose-300 bg-rose-50 ring-1 ring-rose-200"
              : "border-slate-200 bg-white"
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase text-rose-700">Préstamos Vencidos</span>
            <AlertTriangle className="w-4 h-4 text-rose-600" />
          </div>
          <p className="text-2xl font-black text-rose-700 mt-2 tabular-nums">
            {kpis.prestamos_vencidos}
          </p>
        </button>
      </div>

      {/* Filtros */}
      <div className="bg-white border border-slate-200 rounded-2xl p-4 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            placeholder="Buscar por código PR-, serial, SKU o destinatario..."
            className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold"
          />
        </div>
        <select
          value={filtroEstado}
          onChange={(e) => setFiltroEstado(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
        >
          <option value="">Todos los estados</option>
          <option value="ACTIVO">ACTIVO</option>
          <option value="VENCIDO">VENCIDO</option>
          <option value="DEVUELTO_PARCIAL">DEVUELTO_PARCIAL</option>
          <option value="DEVUELTO">DEVUELTO</option>
          <option value="CONVERTIDO_PRENOTA">CONVERTIDO_PRENOTA</option>
          <option value="CONVERTIDO_VENTA">CONVERTIDO_VENTA</option>
          <option value="ANULADO">ANULADO</option>
        </select>
        <select
          value={filtroTipoDest}
          onChange={(e) => setFiltroTipoDest(e.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold"
        >
          <option value="">Todos los destinatarios</option>
          {TIPOS_DESTINATARIO.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
      </div>

      {/* Tabla */}
      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        {cargando ? (
          <div className="p-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-[#0FA8E0]" />
            Cargando préstamos...
          </div>
        ) : !datos || datos.prestamos.length === 0 ? (
          <p className="p-10 text-center text-xs text-slate-500">
            No hay préstamos registrados con los filtros actuales.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Código / Fecha</th>
                  <th className="px-4 py-3">Destinatario</th>
                  <th className="px-4 py-3">Sede</th>
                  <th className="px-4 py-3">Ítems</th>
                  <th className="px-4 py-3">Retorno Est.</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.prestamos.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 whitespace-nowrap">
                      <div className="font-mono font-black text-[#1F3673]">{p.codigo}</div>
                      <div className="text-[11px] text-slate-500">{p.fecha_prestamo}</div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-bold text-slate-900">{p.destinatario_nombre}</div>
                      <div className="text-[11px] text-slate-500">
                        {p.tipo_destinatario.replace(/_/g, " ")}
                        {p.destinatario_documento ? ` · ${p.destinatario_documento}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-semibold text-slate-700 whitespace-nowrap">
                      {p.sede_origen}
                    </td>
                    <td className="px-4 py-3">
                      <div className="space-y-0.5 max-w-[260px]">
                        {p.items.slice(0, 2).map((it) => (
                          <div key={it.id} className="text-[11px] truncate">
                            <span className="font-mono font-bold text-[#1F3673]">
                              {it.tipo_item === "EQUIPO" ? it.serial : it.sku}
                            </span>{" "}
                            <span className="text-slate-600">
                              ×{it.cantidad_prestada}
                              {it.cantidad_pendiente > 0 && (
                                <span className="text-amber-700 font-semibold">
                                  {" "}
                                  (pend: {it.cantidad_pendiente})
                                </span>
                              )}
                            </span>
                          </div>
                        ))}
                        {p.items.length > 2 && (
                          <div className="text-[10px] text-slate-400">
                            +{p.items.length - 2} ítem(s) más
                          </div>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] whitespace-nowrap">
                      <span
                        className={
                          p.estado === "VENCIDO" ? "font-black text-rose-700" : "text-slate-700"
                        }
                      >
                        {p.fecha_estimada_devolucion}
                      </span>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span
                        className={`inline-flex items-center px-2.5 py-0.5 rounded-full border text-[10px] font-black ${
                          BADGE_ESTADO[p.estado] || "bg-slate-100 text-slate-700"
                        }`}
                      >
                        {p.estado}
                      </span>
                      {p.prenota_numero && (
                        <div className="text-[10px] font-mono font-bold text-indigo-700 mt-0.5">
                          Prenota: {p.prenota_numero}
                        </div>
                      )}
                      {p.nota_venta_numero && (
                        <div className="text-[10px] font-mono font-bold text-teal-700 mt-0.5">
                          Venta: {p.nota_venta_numero}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap items-center justify-end gap-1.5">
                        <button
                          type="button"
                          onClick={() => setPrestamoDetalle(p)}
                          title="Ver detalle"
                          className="p-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 cursor-pointer"
                        >
                          <Eye className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            void descargarPdfApi(
                              `/api/prestamos/${p.id}/nota-pdf`,
                              `Nota_Prestamo_${p.codigo}.pdf`
                            )
                          }
                          title="Descargar Nota PDF"
                          className="p-1.5 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white cursor-pointer"
                        >
                          <FileText className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void copiarTexto(p.mensaje_whatsapp, `Mensaje ${p.codigo}`)}
                          title="Copiar mensaje WhatsApp"
                          className="p-1.5 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 cursor-pointer"
                        >
                          <Copy className="w-3.5 h-3.5" />
                        </button>
                        <a
                          href={p.url_whatsapp}
                          target="_blank"
                          rel="noopener noreferrer"
                          title="Abrir en WhatsApp"
                          className="p-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white"
                        >
                          <MessageCircle className="w-3.5 h-3.5" />
                        </a>
                        {p.cantidad_pendiente_total > 0 && p.estado !== "ANULADO" && (
                          <>
                            <button
                              type="button"
                              onClick={() => abrirModalDevolucion(p)}
                              title="Registrar Devolución"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-amber-500 hover:bg-amber-600 text-white text-[11px] font-bold cursor-pointer"
                            >
                              <RotateCcw className="w-3 h-3" />
                              Devolver
                            </button>
                            <button
                              type="button"
                              onClick={() => abrirModalConversion(p)}
                              title="Convertir a Prenota o Nota de Venta"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#0FA8E0] hover:bg-[#0b8fc0] text-white text-[11px] font-bold cursor-pointer"
                            >
                              <ArrowRightLeft className="w-3 h-3" />
                              Convertir
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* MODAL NUEVO PRÉSTAMO */}
      {modalNuevo && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={crearPrestamo}
            className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-4xl max-h-[92vh] overflow-y-auto"
          >
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between sticky top-0 bg-white z-10">
              <h2 className="text-base font-black text-[#152652]">
                + Nuevo Préstamo de Equipos / Componentes
              </h2>
              <button
                type="button"
                onClick={() => setModalNuevo(false)}
                className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-6 space-y-5">
              {/* Datos destinatario y sede */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="text-[11px] font-bold text-slate-600">Sede Origen *</label>
                  <select
                    value={sedeOrigenId}
                    onChange={(e) => {
                      setSedeOrigenId(Number(e.target.value));
                      setCarritoNuevo([]);
                    }}
                    className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
                  >
                    {sucursales.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">Tipo Destinatario *</label>
                  <select
                    value={tipoDest}
                    onChange={(e) => setTipoDest(e.target.value)}
                    className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
                  >
                    {TIPOS_DESTINATARIO.map((t) => (
                      <option key={t.value} value={t.value}>
                        {t.label}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">Retorno Estimado *</label>
                  <input
                    type="date"
                    required
                    value={fechaEst}
                    onChange={(e) => setFechaEst(e.target.value)}
                    className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">Nombre Destinatario *</label>
                  <input
                    type="text"
                    required
                    value={destNombre}
                    onChange={(e) => setDestNombre(e.target.value)}
                    placeholder="Nombre completo o razón social"
                    className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">Cédula / RIF</label>
                  <input
                    type="text"
                    value={destDoc}
                    onChange={(e) => setDestDoc(e.target.value)}
                    placeholder="V-12345678 / J-..."
                    className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-600">Teléfono WhatsApp</label>
                  <input
                    type="text"
                    value={destTel}
                    onChange={(e) => setDestTel(e.target.value)}
                    placeholder="04141234567"
                    className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
                  />
                </div>
              </div>

              {/* Selectores multi-ítem */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {/* Equipos */}
                <div className="rounded-xl border border-slate-200 p-3.5 space-y-2">
                  <p className="text-xs font-black text-[#152652] flex items-center gap-1.5">
                    <Laptop className="w-4 h-4 text-[#0FA8E0]" />
                    Agregar Equipo (por Serial)
                  </p>
                  <input
                    type="text"
                    value={busqEq}
                    onChange={(e) => setBusqEq(e.target.value)}
                    placeholder="Buscar serial o modelo disponible en sede..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                  />
                  <div className="max-h-36 overflow-y-auto divide-y divide-slate-100">
                    {equiposSede.map((eq) => (
                      <div
                        key={eq.id}
                        className="py-1.5 flex items-center justify-between gap-2 text-xs"
                      >
                        <div className="min-w-0">
                          <span className="font-mono font-bold text-[#1F3673]">{eq.serial}</span>
                          <span className="ml-1.5 text-slate-600 truncate">{eq.modelo}</span>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            setCarritoNuevo((prev) => [
                              ...prev,
                              {
                                tipo_item: "EQUIPO",
                                equipo_id: eq.id,
                                serial: eq.serial,
                                descripcion: eq.modelo || eq.serial,
                                cantidad_prestada: 1,
                                estado_entrega: "OPERATIVO",
                              },
                            ])
                          }
                          className="shrink-0 px-2 py-1 rounded-md bg-sky-100 hover:bg-sky-200 text-[#1F3673] text-[11px] font-bold cursor-pointer"
                        >
                          + Agregar
                        </button>
                      </div>
                    ))}
                    {equiposSede.length === 0 && (
                      <p className="py-3 text-center text-[11px] text-slate-400">
                        Sin equipos disponibles con ese filtro en la sede.
                      </p>
                    )}
                  </div>
                </div>

                {/* Componentes */}
                <div className="rounded-xl border border-slate-200 p-3.5 space-y-2">
                  <div className="flex items-center justify-between">
                    <p className="text-xs font-black text-[#152652] flex items-center gap-1.5">
                      <Boxes className="w-4 h-4 text-indigo-600" />
                      Agregar Componente / Accesorio
                    </p>
                    <div className="flex items-center gap-1 text-[11px]">
                      <span className="text-slate-500 font-bold">Cant:</span>
                      <input
                        type="number"
                        min={1}
                        value={cantCompAdd}
                        onChange={(e) => setCantCompAdd(Math.max(1, Number(e.target.value) || 1))}
                        className="w-14 rounded-md border border-slate-300 px-1.5 py-0.5 text-center font-bold"
                      />
                    </div>
                  </div>
                  <input
                    type="text"
                    value={busqComp}
                    onChange={(e) => setBusqComp(e.target.value)}
                    placeholder="Buscar SKU o nombre con stock en sede..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                  />
                  <div className="max-h-36 overflow-y-auto divide-y divide-slate-100">
                    {componentesSede.map((comp) => (
                      <div
                        key={`${comp.articulo_id}-${comp.sucursal_id}`}
                        className="py-1.5 flex items-center justify-between gap-2 text-xs"
                      >
                        <div className="min-w-0">
                          <span className="font-mono font-bold text-indigo-700">{comp.sku}</span>
                          <span className="ml-1.5 text-slate-600">{comp.descripcion}</span>
                          <span className="ml-1.5 text-[10px] font-bold text-emerald-700">
                            (disp: {comp.stock_actual})
                          </span>
                        </div>
                        <button
                          type="button"
                          onClick={() => {
                            const cant = Math.min(cantCompAdd, comp.stock_actual);
                            setCarritoNuevo((prev) => [
                              ...prev,
                              {
                                tipo_item: "COMPONENTE",
                                componente_id: comp.articulo_id,
                                sku: comp.sku,
                                descripcion: comp.descripcion,
                                cantidad_prestada: cant,
                                estado_entrega: "OPERATIVO",
                              },
                            ]);
                          }}
                          className="shrink-0 px-2 py-1 rounded-md bg-indigo-100 hover:bg-indigo-200 text-indigo-800 text-[11px] font-bold cursor-pointer"
                        >
                          + Agregar
                        </button>
                      </div>
                    ))}
                    {componentesSede.length === 0 && (
                      <p className="py-3 text-center text-[11px] text-slate-400">
                        Sin componentes con stock en la sede.
                      </p>
                    )}
                  </div>
                </div>
              </div>

              {/* Carrito de ítems seleccionados */}
              <div className="rounded-xl border border-slate-200 overflow-hidden">
                <div className="px-4 py-2 bg-slate-50 border-b border-slate-200 text-xs font-black text-[#152652]">
                  Ítems a prestar ({carritoNuevo.length})
                </div>
                {carritoNuevo.length === 0 ? (
                  <p className="p-4 text-center text-xs text-slate-400">
                    Agrega al menos un equipo o componente arriba.
                  </p>
                ) : (
                  <div className="divide-y divide-slate-100">
                    {carritoNuevo.map((it, idx) => (
                      <div
                        key={idx}
                        className="px-4 py-2 flex flex-wrap items-center justify-between gap-2 text-xs"
                      >
                        <div>
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold mr-2">
                            {it.tipo_item}
                          </span>
                          <span className="font-mono font-bold text-[#1F3673]">
                            {it.serial || it.sku}
                          </span>{" "}
                          — {it.descripcion} (×{it.cantidad_prestada})
                        </div>
                        <div className="flex items-center gap-2">
                          <select
                            value={it.estado_entrega}
                            onChange={(e) =>
                              setCarritoNuevo((prev) =>
                                prev.map((x, i) =>
                                  i === idx ? { ...x, estado_entrega: e.target.value } : x
                                )
                              )
                            }
                            className="rounded-lg border border-slate-300 px-2 py-1 text-[11px] font-semibold"
                          >
                            <option value="OPERATIVO">OPERATIVO</option>
                            <option value="CON_DETALLES">CON_DETALLES</option>
                          </select>
                          <button
                            type="button"
                            onClick={() =>
                              setCarritoNuevo((prev) => prev.filter((_, i) => i !== idx))
                            }
                            className="p-1 rounded-lg hover:bg-rose-50 text-rose-600 cursor-pointer"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Mensaje WhatsApp + Nota PDF + Vista Previa */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="space-y-3">
                  <div>
                    <label className="text-[11px] font-bold text-slate-600">
                      Mensaje (para WhatsApp)
                    </label>
                    <textarea
                      rows={2}
                      value={mensajeNuevo}
                      onChange={(e) => setMensajeNuevo(e.target.value)}
                      placeholder="Ej. Te enviamos el equipo en prueba por 48 horas..."
                      className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-bold text-slate-600">
                      Nota / Observaciones (se imprime en Nota PDF)
                    </label>
                    <textarea
                      rows={3}
                      value={notaNuevo}
                      onChange={(e) => setNotaNuevo(e.target.value)}
                      placeholder="Condiciones de entrega, accesorios adicionales, cláusula especial..."
                      className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs"
                    />
                  </div>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3.5">
                  <p className="text-[11px] font-black text-emerald-800 uppercase mb-1.5 flex items-center gap-1">
                    <MessageCircle className="w-3.5 h-3.5" />
                    Vista previa Mensaje WhatsApp
                  </p>
                  <pre className="text-[11px] text-slate-700 whitespace-pre-wrap font-sans leading-relaxed">
                    {vistaPreviaWhatsApp}
                  </pre>
                </div>
              </div>
            </div>

            <div className="px-6 py-3.5 border-t border-slate-200 bg-slate-50 flex items-center justify-end gap-2 sticky bottom-0">
              <button
                type="button"
                onClick={() => setModalNuevo(false)}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando || carritoNuevo.length === 0}
                className="inline-flex items-center gap-1.5 px-5 py-2 rounded-xl bg-[#0FA8E0] hover:bg-[#0b8fc0] disabled:opacity-50 text-white text-xs font-black cursor-pointer"
              >
                {guardando && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Guardar Préstamo
              </button>
            </div>
          </form>
        </div>
      )}

      {/* MODAL DETALLE */}
      {prestamoDetalle && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-2xl max-h-[90vh] overflow-y-auto">
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between">
              <div>
                <h2 className="text-base font-black text-[#152652]">
                  Préstamo {prestamoDetalle.codigo}
                </h2>
                <p className="text-xs text-slate-500">
                  {prestamoDetalle.destinatario_nombre} · {prestamoDetalle.sede_origen}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setPrestamoDetalle(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-6 space-y-4 text-xs">
              <div className="flex flex-wrap gap-2">
                <span
                  className={`px-2.5 py-1 rounded-full border text-[11px] font-black ${
                    BADGE_ESTADO[prestamoDetalle.estado] || ""
                  }`}
                >
                  {prestamoDetalle.estado}
                </span>
                {prestamoDetalle.prenota_id && (
                  <Link
                    href="/dashboard/cotizaciones"
                    className="px-3 py-1 rounded-full bg-indigo-100 text-indigo-800 font-bold hover:underline"
                  >
                    Ver Prenota {prestamoDetalle.prenota_numero} →
                  </Link>
                )}
                {prestamoDetalle.nota_venta_id && (
                  <Link
                    href="/dashboard/ventas"
                    className="px-3 py-1 rounded-full bg-teal-100 text-teal-800 font-bold hover:underline"
                  >
                    Ver Nota de Venta {prestamoDetalle.nota_venta_numero} →
                  </Link>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 divide-y divide-slate-100">
                {prestamoDetalle.items.map((it) => (
                  <div key={it.id} className="p-3 flex items-center justify-between gap-2">
                    <div>
                      <span className="font-mono font-bold text-[#1F3673]">
                        {it.serial || it.sku}
                      </span>{" "}
                      — {it.descripcion}
                      <p className="text-[11px] text-slate-500">
                        Prestado: {it.cantidad_prestada} · Devuelto: {it.cantidad_devuelta} · Convertido: {it.cantidad_convertida} ·{" "}
                        <strong>Pendiente: {it.cantidad_pendiente}</strong>
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-[11px] font-semibold text-slate-600">
                        {it.estado_devolucion || it.estado_entrega}
                      </span>
                      <button
                        type="button"
                        onClick={() =>
                          void descargarPdfApi(
                            it.tipo_item === "EQUIPO"
                              ? `/api/qr/equipo/${encodeURIComponent(it.serial)}/etiqueta-pdf`
                              : `/api/qr/componente/${encodeURIComponent(it.sku)}/etiqueta-pdf?copias=${it.cantidad_prestada}`,
                            `QR_${it.serial || it.sku}.pdf`
                          )
                        }
                        title="Imprimir Etiqueta QR"
                        className="px-2 py-1 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white text-[10px] font-bold cursor-pointer"
                      >
                        Imprimir QR
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              {prestamoDetalle.nota && (
                <div className="rounded-xl bg-slate-50 border border-slate-200 p-3">
                  <p className="font-bold text-slate-600 mb-1">Nota / Observaciones:</p>
                  <p className="whitespace-pre-wrap text-slate-800">{prestamoDetalle.nota}</p>
                </div>
              )}

              <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3">
                <div className="flex items-center justify-between mb-1">
                  <p className="font-bold text-emerald-800">Mensaje WhatsApp:</p>
                  <button
                    type="button"
                    onClick={() =>
                      void copiarTexto(prestamoDetalle.mensaje_whatsapp, "Mensaje WhatsApp")
                    }
                    className="text-[11px] font-bold text-emerald-800 underline cursor-pointer"
                  >
                    Copiar
                  </button>
                </div>
                <pre className="text-[11px] whitespace-pre-wrap font-sans text-slate-700">
                  {prestamoDetalle.mensaje_whatsapp}
                </pre>
              </div>
            </div>
            <div className="px-6 py-3.5 border-t border-slate-200 bg-slate-50 flex items-center justify-between">
              <div>
                {puedeAnular &&
                  prestamoDetalle.estado !== "ANULADO" &&
                  prestamoDetalle.items.every(
                    (i) => i.cantidad_devuelta === 0 && i.cantidad_convertida === 0
                  ) && (
                    <button
                      type="button"
                      onClick={() => void anularPrestamo(prestamoDetalle)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold cursor-pointer"
                    >
                      <XCircle className="w-3.5 h-3.5" />
                      Anular Préstamo
                    </button>
                  )}
              </div>
              <button
                type="button"
                onClick={() => setPrestamoDetalle(null)}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL DEVOLUCIÓN */}
      {prestamoDevolver && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <form
            onSubmit={confirmarDevolucion}
            className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-xl"
          >
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between">
              <h2 className="text-base font-black text-[#152652]">
                Registrar Devolución — {prestamoDevolver.codigo}
              </h2>
              <button
                type="button"
                onClick={() => setPrestamoDevolver(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-6 space-y-3 text-xs max-h-[70vh] overflow-y-auto">
              {prestamoDevolver.items
                .filter((i) => i.cantidad_pendiente > 0)
                .map((it) => {
                  const st = devItems[it.id];
                  if (!st) return null;
                  return (
                    <div key={it.id} className="rounded-xl border border-slate-200 p-3 space-y-2">
                      <div className="flex items-center justify-between gap-2">
                        <label className="flex items-center gap-2 font-bold">
                          <input
                            type="checkbox"
                            checked={st.seleccionado}
                            onChange={(e) =>
                              setDevItems((prev) => ({
                                ...prev,
                                [it.id]: { ...st, seleccionado: e.target.checked },
                              }))
                            }
                          />
                          <span className="font-mono text-[#1F3673]">{it.serial || it.sku}</span>
                          <span>{it.descripcion}</span>
                        </label>
                        {it.tipo_item === "COMPONENTE" && (
                          <input
                            type="number"
                            min={1}
                            max={it.cantidad_pendiente}
                            value={st.cantidad}
                            onChange={(e) =>
                              setDevItems((prev) => ({
                                ...prev,
                                [it.id]: {
                                  ...st,
                                  cantidad: Math.min(
                                    it.cantidad_pendiente,
                                    Math.max(1, Number(e.target.value) || 1)
                                  ),
                                },
                              }))
                            }
                            className="w-16 rounded-lg border border-slate-300 px-2 py-1 text-center font-bold"
                          />
                        )}
                      </div>
                      <div className="flex flex-wrap items-center gap-3">
                        {it.tipo_item === "EQUIPO" && (
                          <label className="flex items-center gap-1.5 text-rose-700 font-semibold">
                            <input
                              type="checkbox"
                              checked={st.con_novedad}
                              onChange={(e) =>
                                setDevItems((prev) => ({
                                  ...prev,
                                  [it.id]: { ...st, con_novedad: e.target.checked },
                                }))
                              }
                            />
                            Devuelto con novedad (enviar a Incidencias)
                          </label>
                        )}
                        <input
                          type="text"
                          value={st.nota}
                          onChange={(e) =>
                            setDevItems((prev) => ({
                              ...prev,
                              [it.id]: { ...st, nota: e.target.value },
                            }))
                          }
                          placeholder="Nota de devolución (opcional)"
                          className="flex-1 rounded-lg border border-slate-300 px-2.5 py-1 text-xs"
                        />
                      </div>
                    </div>
                  );
                })}
              <div>
                <label className="text-[11px] font-bold text-slate-600">Observación general</label>
                <input
                  type="text"
                  value={notaDevGeneral}
                  onChange={(e) => setNotaDevGeneral(e.target.value)}
                  className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
            </div>
            <div className="px-6 py-3.5 border-t border-slate-200 bg-slate-50 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setPrestamoDevolver(null)}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-600 text-white text-xs font-black cursor-pointer"
              >
                {guardando ? "Guardando..." : "Confirmar Devolución"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* MODAL CONVERSIÓN A PRENOTA / NOTA DE VENTA */}
      {prestamoConvertir && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4 overflow-y-auto">
          <form
            onSubmit={confirmarConversion}
            className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-2xl max-h-[92vh] overflow-y-auto"
          >
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between">
              <h2 className="text-base font-black text-[#152652]">
                Convertir Préstamo {prestamoConvertir.codigo}
              </h2>
              <button
                type="button"
                onClick={() => setPrestamoConvertir(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {resultadoConversion ? (
              <div className="p-6 space-y-4 text-center">
                <CheckCircle2 className="w-12 h-12 text-emerald-600 mx-auto" />
                <h3 className="text-lg font-black text-[#152652]">
                  ¡Conversión exitosa a {resultadoConversion.tipo}!
                </h3>
                <p className="text-sm font-mono font-bold text-[#0FA8E0]">
                  Documento generado: {resultadoConversion.numero}
                </p>
                <div className="flex flex-wrap justify-center gap-3 pt-2">
                  {resultadoConversion.tipo === "PRENOTA" ? (
                    <Link
                      href="/dashboard/cotizaciones"
                      className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-xs font-black"
                    >
                      Ir a Prenotas / Cotizaciones →
                    </Link>
                  ) : (
                    <>
                      <Link
                        href="/dashboard/ventas"
                        className="px-4 py-2 rounded-xl bg-teal-600 text-white text-xs font-black"
                      >
                        Ver en Historial de Ventas →
                      </Link>
                      <button
                        type="button"
                        onClick={() =>
                          void descargarPdfApi(
                            `/api/ventas/${resultadoConversion.id}/nota-pdf`,
                            `Nota_${resultadoConversion.numero}.pdf`
                          )
                        }
                        className="px-4 py-2 rounded-xl bg-[#1F3673] text-white text-xs font-black cursor-pointer"
                      >
                        Descargar Nota de Venta PDF
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    onClick={() => setPrestamoConvertir(null)}
                    className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
                  >
                    Cerrar
                  </button>
                </div>
              </div>
            ) : (
              <>
                <div className="p-6 space-y-4 text-xs">
                  {/* Destino */}
                  <div className="grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => setConvDestino("PRENOTA")}
                      className={`p-3 rounded-xl border text-left cursor-pointer ${
                        convDestino === "PRENOTA"
                          ? "border-indigo-500 bg-indigo-50 ring-2 ring-indigo-200"
                          : "border-slate-200"
                      }`}
                    >
                      <p className="font-black text-indigo-800">Prenota (Cotización 48h)</p>
                      <p className="text-[11px] text-slate-600">
                        Reserva los seriales sin cobrar aún.
                      </p>
                    </button>
                    <button
                      type="button"
                      onClick={() => setConvDestino("NOTA_VENTA")}
                      className={`p-3 rounded-xl border text-left cursor-pointer ${
                        convDestino === "NOTA_VENTA"
                          ? "border-teal-500 bg-teal-50 ring-2 ring-teal-200"
                          : "border-slate-200"
                      }`}
                    >
                      <p className="font-black text-teal-800">Nota de Venta</p>
                      <p className="text-[11px] text-slate-600">
                        Factura directamente sin doble descuento de stock.
                      </p>
                    </button>
                  </div>

                  {/* Cliente y Asesor */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="text-[11px] font-bold text-slate-600">Cliente *</label>
                      <input
                        type="text"
                        required
                        value={convClienteNombre}
                        onChange={(e) => setConvClienteNombre(e.target.value)}
                        className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] font-bold text-slate-600">Cédula / RIF</label>
                      <input
                        type="text"
                        value={convClienteDoc}
                        onChange={(e) => setConvClienteDoc(e.target.value)}
                        className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] font-bold text-slate-600">Teléfono</label>
                      <input
                        type="text"
                        value={convClienteTel}
                        onChange={(e) => setConvClienteTel(e.target.value)}
                        className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                      />
                    </div>
                    <div>
                      <label className="text-[11px] font-bold text-slate-600">Asesor / Vendedor</label>
                      <select
                        value={convAsesorId}
                        onChange={(e) => setConvAsesorId(Number(e.target.value) || "")}
                        className="w-full mt-1 rounded-xl border border-slate-300 px-3 py-1.5 text-xs font-semibold"
                      >
                        <option value="">Usuario actual</option>
                        {usuarios.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.nombre} ({u.rol})
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>

                  {/* Ítems a convertir */}
                  <div className="rounded-xl border border-slate-200 divide-y divide-slate-100">
                    {prestamoConvertir.items
                      .filter((i) => i.cantidad_pendiente > 0)
                      .map((it) => {
                        const st = convItems[it.id];
                        if (!st) return null;
                        return (
                          <div key={it.id} className="p-3 flex flex-wrap items-center justify-between gap-2">
                            <label className="flex items-center gap-2 font-bold">
                              <input
                                type="checkbox"
                                checked={st.seleccionado}
                                onChange={(e) =>
                                  setConvItems((prev) => ({
                                    ...prev,
                                    [it.id]: { ...st, seleccionado: e.target.checked },
                                  }))
                                }
                              />
                              <span className="font-mono text-[#1F3673]">{it.serial || it.sku}</span>
                              <span>{it.descripcion}</span>
                            </label>
                            <div className="flex items-center gap-2">
                              {it.tipo_item === "COMPONENTE" && (
                                <input
                                  type="number"
                                  min={1}
                                  max={it.cantidad_pendiente}
                                  value={st.cantidad}
                                  onChange={(e) =>
                                    setConvItems((prev) => ({
                                      ...prev,
                                      [it.id]: {
                                        ...st,
                                        cantidad: Math.min(
                                          it.cantidad_pendiente,
                                          Math.max(1, Number(e.target.value) || 1)
                                        ),
                                      },
                                    }))
                                  }
                                  className="w-16 rounded-lg border border-slate-300 px-2 py-1 text-center font-bold"
                                />
                              )}
                              <div className="flex items-center gap-1">
                                <span className="text-slate-500 font-bold">USD:</span>
                                <input
                                  type="number"
                                  step="0.01"
                                  min={0}
                                  value={st.precio}
                                  onChange={(e) =>
                                    setConvItems((prev) => ({
                                      ...prev,
                                      [it.id]: { ...st, precio: e.target.value },
                                    }))
                                  }
                                  className="w-24 rounded-lg border border-slate-300 px-2 py-1 text-right font-bold"
                                />
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    <div className="p-3 bg-slate-50 flex justify-between font-black text-[#152652]">
                      <span>Total Estimado:</span>
                      <span>{formatearUsd(totalConversionPreview)}</span>
                    </div>
                  </div>

                  {/* Datos de pago si es NOTA_VENTA */}
                  {convDestino === "NOTA_VENTA" && (
                    <div className="rounded-xl border border-teal-200 bg-teal-50/40 p-3.5 space-y-2.5">
                      <label className="flex items-center gap-2 font-bold text-teal-900">
                        <input
                          type="checkbox"
                          checked={convQuedaSaldo}
                          onChange={(e) => setConvQuedaSaldo(e.target.checked)}
                        />
                        Dejar con saldo pendiente (Cuenta por Cobrar)
                      </label>
                      {!convQuedaSaldo && (
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                          <select
                            value={convInstId}
                            onChange={(e) => setConvInstId(Number(e.target.value) || "")}
                            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
                          >
                            <option value="">Método de pago...</option>
                            {instrumentos.map((ins) => (
                              <option key={ins.id} value={ins.id}>
                                {ins.nombre} ({ins.moneda})
                              </option>
                            ))}
                          </select>
                          <input
                            type="number"
                            step="0.01"
                            min={0}
                            value={convMontoPago}
                            onChange={(e) => setConvMontoPago(e.target.value)}
                            placeholder={`Monto (${totalConversionPreview.toFixed(2)})`}
                            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
                          />
                          <input
                            type="text"
                            value={convRefPago}
                            onChange={(e) => setConvRefPago(e.target.value)}
                            placeholder="Referencia / Orden Cashea"
                            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                          />
                        </div>
                      )}
                      <input
                        type="text"
                        value={convOrdenCashea}
                        onChange={(e) => setConvOrdenCashea(e.target.value)}
                        placeholder="N° Orden Cashea (solo si aplica Cashea)"
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                      />
                    </div>
                  )}

                  <input
                    type="text"
                    value={convNota}
                    onChange={(e) => setConvNota(e.target.value)}
                    placeholder="Nota adicional para el documento (opcional)"
                    className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                  />
                </div>

                <div className="px-6 py-3.5 border-t border-slate-200 bg-slate-50 flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setPrestamoConvertir(null)}
                    className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold cursor-pointer"
                  >
                    Cancelar
                  </button>
                  <button
                    type="submit"
                    disabled={guardando}
                    className="px-5 py-2 rounded-xl bg-[#0FA8E0] hover:bg-[#0b8fc0] text-white text-xs font-black cursor-pointer"
                  >
                    {guardando
                      ? "Procesando..."
                      : convDestino === "PRENOTA"
                      ? "Generar Prenota"
                      : "Generar Nota de Venta"}
                  </button>
                </div>
              </>
            )}
          </form>
        </div>
      )}
    </div>
  );
}
