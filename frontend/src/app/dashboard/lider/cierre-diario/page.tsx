"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Award,
  BarChart3,
  CheckCircle2,
  ClipboardList,
  Copy,
  FileDown,
  FileSpreadsheet,
  MessageCircle,
  RefreshCw,
  Shield,
  TrendingUp,
  Users,
  Wrench,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
  URL_BASE_API,
} from "@/servicios/api";

type TabLider = "CIERRE" | "COMISIONES" | "MAS_VENDIDOS" | "GARANTIAS" | "SERVICIOS";

interface CierreComercialResp {
  fecha: string;
  sucursal: string;
  totales: {
    cantidad_ventas: number;
    unidades_vendidas: number;
    monto_total_usd: number;
    por_origen: Record<string, { ventas: number; unidades: number; monto_usd: number }>;
    por_metodo_pago: Record<string, number>;
    canjes_parte_pago_usd?: number;
    canjes_no_liquidos?: Record<string, number>;
  };
  resumen_asesores: Array<{
    asesor_id: number;
    asesor: string;
    sucursal: string;
    cantidad_ventas: number;
    unidades_vendidas: number;
    total_usd: number;
    ventas_lead: number;
    ventas_pasillo: number;
    ventas_otros: number;
    meta_diaria_unidades: number;
    cumplimiento_meta_pct: number;
  }>;
  detalle: Array<{
    venta_id: number;
    numero_nota: string;
    sucursal: string;
    asesor: string;
    cliente: string;
    producto: string;
    serial: string;
    cantidad: number;
    origen_venta: string;
    metodo_pago: string;
    monto_usd: number;
    tipo_entrega: string;
  }>;
  texto_whatsapp: string;
}

interface ComisionesLiderResp {
  desde: string;
  hasta: string;
  origen_filtro: string;
  origenes_disponibles: string[];
  asesores: Array<{ id: number; nombre: string; rol: string }>;
  sucursales: Array<{ id: number; nombre: string }>;
  totales: {
    cantidad_ventas: number;
    monto_total_usd: number;
    comision_total_usd: number;
    comision_liquidada_usd: number;
    comision_pendiente_usd: number;
    por_origen: Record<string, number>;
  };
  resumen_por_asesor: Array<{
    asesor_id: number;
    asesor: string;
    rol: string;
    sucursal: string;
    cantidad_ventas: number;
    monto_total_usd: number;
    ventas_lead: number;
    ventas_pasillo: number;
    ventas_otros: number;
    comision_acumulada_usd: number;
    comision_liquidada_usd: number;
    comision_pendiente_usd: number;
  }>;
  detalle: Array<{
    venta_id: number;
    numero_venta: string;
    fecha: string;
    sucursal: string;
    asesor: string;
    cliente: string;
    equipo_producto: string;
    origen_venta: string;
    monto_venta_usd: number;
    porcentaje_aplicado: number;
    comision_usd: number;
    estado_comision: string;
  }>;
}

interface MasVendidosResp {
  desde: string;
  hasta: string;
  sucursal: string;
  total_unidades: number;
  total_facturado_usd: number;
  items: Array<{
    ranking: number;
    producto: string;
    tipo: string;
    sku_o_categoria: string;
    unidades_vendidas: number;
    porcentaje_participacion: number;
    total_facturado_usd: number;
    stock_actual: number;
    alerta_stock: "AGOTADO" | "BAJO" | "OK";
  }>;
}

interface CasoPostventaItem {
  id: number;
  numero_caso: string;
  tipo: string;
  estado: string;
  fecha_ingreso?: string;
  sucursal?: string;
  cliente?: string;
  cliente_nombre?: string;
  descripcion_equipo?: string;
  serial_o_codigo?: string;
  tecnico?: string | null;
  tecnico_nombre?: string;
  diagnostico?: string;
  es_venta_historica?: boolean;
  fecha_compra_original?: string | null;
}

async function descargarBinario(ruta: string, nombreArchivo: string) {
  const res = await fetch(`${URL_BASE_API}${ruta}`, {
    headers: { Authorization: `Bearer ${obtenerToken() || ""}` },
  });
  if (!res.ok) throw new Error("No se pudo descargar el archivo.");
  const blob = await res.blob();
  const href = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = href;
  a.download = nombreArchivo;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(href);
}

export default function PanelLiderComercialPage() {
  const { usuario } = usarSesion();
  const hoy = fechaHoyCaracas();
  const inicioMes = `${hoy.slice(0, 7)}-01`;

  const [tab, setTab] = useState<TabLider>("CIERRE");
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiadoWa, setCopiadoWa] = useState(false);

  // Filtros
  const [fechaCierre, setFechaCierre] = useState(hoy);
  const [desde, setDesde] = useState(inicioMes);
  const [hasta, setHasta] = useState(hoy);
  const [sucursalId, setSucursalId] = useState<string>("");
  const [asesorId, setAsesorId] = useState<string>("");
  const [origenVenta, setOrigenVenta] = useState<string>("TODOS");
  const [grupoGt, setGrupoGt] = useState<"PENDIENTES" | "ENTREGADAS">("PENDIENTES");
  const [grupoSt, setGrupoSt] = useState<"PENDIENTES" | "ENTREGADAS">("PENDIENTES");

  // Datos
  const [cierre, setCierre] = useState<CierreComercialResp | null>(null);
  const [comisiones, setComisiones] = useState<ComisionesLiderResp | null>(null);
  const [masVendidos, setMasVendidos] = useState<MasVendidosResp | null>(null);
  const [casosGt, setCasosGt] = useState<CasoPostventaItem[]>([]);
  const [casosSt, setCasosSt] = useState<CasoPostventaItem[]>([]);

  const cargarTab = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qSuc = sucursalId ? `&sucursal_id=${sucursalId}` : "";
      if (tab === "CIERRE") {
        const [cResp, comMeta] = await Promise.all([
          solicitarApi<CierreComercialResp>(
            `/api/ventas/lider/cierre-diario?fecha=${fechaCierre}${qSuc}`
          ),
          comisiones
            ? Promise.resolve(comisiones)
            : solicitarApi<ComisionesLiderResp>(
                `/api/ventas/lider/comisiones?desde=${desde}&hasta=${hasta}`
              ).catch(() => null),
        ]);
        setCierre(cResp);
        if (comMeta && !comisiones) setComisiones(comMeta);
      } else if (tab === "COMISIONES") {
        const qAs = asesorId ? `&asesor_id=${asesorId}` : "";
        const qOr = origenVenta && origenVenta !== "TODOS" ? `&origen_venta=${origenVenta}` : "";
        const resp = await solicitarApi<ComisionesLiderResp>(
          `/api/ventas/lider/comisiones?desde=${desde}&hasta=${hasta}${qSuc}${qAs}${qOr}`
        );
        setComisiones(resp);
      } else if (tab === "MAS_VENDIDOS") {
        const resp = await solicitarApi<MasVendidosResp>(
          `/api/ventas/lider/mas-vendidos?desde=${desde}&hasta=${hasta}${qSuc}`
        );
        setMasVendidos(resp);
      } else if (tab === "GARANTIAS") {
        const resp = await solicitarApi<CasoPostventaItem[]>(
          `/api/taller/casos?tipo=GARANTIA&grupo_estado=${grupoGt}`
        );
        setCasosGt(resp);
      } else if (tab === "SERVICIOS") {
        const resp = await solicitarApi<CasoPostventaItem[]>(
          `/api/taller/casos?tipo=SERVICIO&grupo_estado=${grupoSt}`
        );
        setCasosSt(resp);
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la información comercial."
      );
    } finally {
      setCargando(false);
    }
  }, [tab, fechaCierre, desde, hasta, sucursalId, asesorId, origenVenta, grupoGt, grupoSt, comisiones]);

  useEffect(() => {
    void cargarTab();
  }, [tab, fechaCierre, desde, hasta, sucursalId, asesorId, origenVenta, grupoGt, grupoSt]);

  const copiarWhatsApp = async (texto: string) => {
    try {
      await navigator.clipboard.writeText(texto);
      setCopiadoWa(true);
      setTimeout(() => setCopiadoWa(false), 2500);
    } catch {
      setError("No se pudo copiar al portapapeles.");
    }
  };

  const abrirWhatsApp = (texto: string) => {
    window.open(`https://wa.me/?text=${encodeURIComponent(texto)}`, "_blank", "noopener,noreferrer");
  };

  const sucursales = comisiones?.sucursales || [];
  const asesores = comisiones?.asesores || [];
  const origenes = comisiones?.origenes_disponibles || [
    "LEAD",
    "PASILLO",
    "REFERIDO",
    "INSTAGRAM",
    "WHATSAPP",
    "RECOMPRA",
    "OTRO",
  ];

  const rolesPermitidos = ["DIRECCION", "ADMINISTRACION", "DIRECTOR", "LIDER_VENTAS", "LIDER"];
  if (usuario && !rolesPermitidos.includes(usuario.rol)) {
    return (
      <div className="p-6 max-w-xl mx-auto">
        <div className="rounded-2xl border border-red-200 bg-red-50 p-5 text-sm text-red-700 font-semibold">
          No tienes permisos para acceder al Panel del Líder Comercial.
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1400px] mx-auto">
      {/* Encabezado */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-black text-[#152652] flex items-center gap-2">
            <Award className="h-6 w-6 text-[#1F3673]" />
            Panel Integral del Líder Comercial
          </h1>
          <p className="text-xs text-slate-500">
            Cierre Diario Comercial, Comisiones por Origen, Ranking de Más Vendidos y Seguimiento de Garantías y Taller.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            href="/dashboard/lider/demanda"
            className="inline-flex items-center gap-1.5 rounded-xl border border-[#1F3673]/30 bg-[#EDF3FA] px-3.5 py-2 text-xs font-bold text-[#1F3673] hover:bg-[#1F3673] hover:text-white transition-colors"
          >
            <ClipboardList className="h-4 w-4" />
            Demanda sin Stock
          </Link>
          <button
            type="button"
            onClick={() => void cargarTab()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>
      </div>

      {/* Pestañas */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {(
          [
            { id: "CIERRE", label: "Cierre Diario Comercial", icon: TrendingUp },
            { id: "COMISIONES", label: "Comisiones por Asesor", icon: Users },
            { id: "MAS_VENDIDOS", label: "Ranking Más Vendidos", icon: BarChart3 },
            { id: "GARANTIAS", label: "Garantías (GT)", icon: Shield },
            { id: "SERVICIOS", label: "Servicios Técnicos (ST)", icon: Wrench },
          ] as const
        ).map((t) => {
          const Icon = t.icon;
          const activo = tab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold transition-colors cursor-pointer ${
                activo
                  ? "bg-[#1F3673] text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-50"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {t.label}
            </button>
          );
        })}
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}

      {/* TAB 1: CIERRE DIARIO COMERCIAL */}
      {tab === "CIERRE" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                  Fecha (Caracas)
                </label>
                <input
                  type="date"
                  value={fechaCierre}
                  onChange={(e) => setFechaCierre(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
                  Sucursal
                </label>
                <select
                  value={sucursalId}
                  onChange={(e) => setSucursalId(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
                >
                  <option value="">Todas las sedes</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {cierre && (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => void copiarWhatsApp(cierre.texto_whatsapp)}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white px-3.5 py-2 text-xs font-bold cursor-pointer"
                >
                  {copiadoWa ? <CheckCircle2 className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                  {copiadoWa ? "Copiado para WhatsApp" : "Copiar WhatsApp"}
                </button>
                <button
                  type="button"
                  onClick={() => abrirWhatsApp(cierre.texto_whatsapp)}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-600 text-emerald-700 hover:bg-emerald-50 px-3.5 py-2 text-xs font-bold cursor-pointer"
                >
                  <MessageCircle className="h-3.5 w-3.5" />
                  Abrir WhatsApp
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void descargarBinario(
                      `/api/ventas/lider/cierre-diario/pdf?fecha=${fechaCierre}${sucursalId ? `&sucursal_id=${sucursalId}` : ""}`,
                      `Cierre_Comercial_${fechaCierre}.pdf`
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white px-3.5 py-2 text-xs font-bold cursor-pointer"
                >
                  <FileDown className="h-3.5 w-3.5" />
                  Descargar PDF
                </button>
                <button
                  type="button"
                  onClick={() =>
                    void descargarBinario(
                      `/api/ventas/lider/cierre-diario/excel?fecha=${fechaCierre}${sucursalId ? `&sucursal_id=${sucursalId}` : ""}`,
                      `Cierre_Comercial_${fechaCierre}.xlsx`
                    )
                  }
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[#1F3673]/30 bg-white hover:bg-[#EDF3FA] text-[#1F3673] px-3.5 py-2 text-xs font-bold cursor-pointer"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5" />
                  Descargar Excel
                </button>
              </div>
            )}
          </div>

          {cierre && (
            <>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Ventas del Día</p>
                  <p className="text-2xl font-black text-[#152652] mt-1">{cierre.totales.cantidad_ventas}</p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Unidades Vendidas</p>
                  <p className="text-2xl font-black text-[#1F3673] mt-1">{cierre.totales.unidades_vendidas}</p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Total Facturado</p>
                  <p className="text-2xl font-black text-emerald-700 mt-1">
                    {formatearUsd(cierre.totales.monto_total_usd)}
                  </p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Por Origen</p>
                  <div className="flex flex-wrap gap-1.5 mt-1.5">
                    {Object.entries(cierre.totales.por_origen).length === 0 ? (
                      <span className="text-xs text-slate-400">Sin ventas</span>
                    ) : (
                      Object.entries(cierre.totales.por_origen).map(([orig, v]) => (
                        <span
                          key={orig}
                          className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold"
                        >
                          {orig}: {v.ventas}
                        </span>
                      ))
                    )}
                  </div>
                </div>
              </div>

              {(cierre.totales.canjes_parte_pago_usd ?? 0) > 0 && (
                <div className="rounded-2xl border border-amber-200 bg-amber-50/80 px-4 py-3 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-black uppercase text-amber-900">
                      Canjes / No Líquidos (Entran a Inventario)
                    </p>
                    <p className="text-[11px] text-amber-800">
                      Equipos recibidos como parte de pago — separados de los cobros líquidos del día.
                    </p>
                  </div>
                  <span className="text-lg font-black tabular-nums text-amber-900">
                    {formatearUsd(cierre.totales.canjes_parte_pago_usd || 0)}
                  </span>
                </div>
              )}

              {/* Resumen por Asesor */}
              <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
                <div className="px-4 py-3 bg-[#EDF3FA] border-b border-slate-200">
                  <h2 className="text-xs font-black uppercase text-[#152652]">
                    Resumen por Asesor ({cierre.fecha})
                  </h2>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                      <tr>
                        <th className="px-4 py-2.5">Asesor</th>
                        <th className="px-4 py-2.5">Sede</th>
                        <th className="px-4 py-2.5 text-right">Ventas</th>
                        <th className="px-4 py-2.5 text-right">Unidades</th>
                        <th className="px-4 py-2.5 text-right">Lead</th>
                        <th className="px-4 py-2.5 text-right">Pasillo</th>
                        <th className="px-4 py-2.5 text-right">Otros</th>
                        <th className="px-4 py-2.5 text-right">Meta Día</th>
                        <th className="px-4 py-2.5 text-right">Total USD</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {cierre.resumen_asesores.length === 0 ? (
                        <tr>
                          <td colSpan={9} className="px-4 py-6 text-center text-slate-400">
                            No hay ventas registradas para esta fecha.
                          </td>
                        </tr>
                      ) : (
                        cierre.resumen_asesores.map((a) => (
                          <tr key={a.asesor_id}>
                            <td className="px-4 py-2.5 font-bold text-[#152652]">{a.asesor}</td>
                            <td className="px-4 py-2.5 text-slate-600">{a.sucursal}</td>
                            <td className="px-4 py-2.5 text-right">{a.cantidad_ventas}</td>
                            <td className="px-4 py-2.5 text-right font-bold">{a.unidades_vendidas}</td>
                            <td className="px-4 py-2.5 text-right text-sky-700 font-semibold">{a.ventas_lead}</td>
                            <td className="px-4 py-2.5 text-right text-slate-700">{a.ventas_pasillo}</td>
                            <td className="px-4 py-2.5 text-right text-slate-500">{a.ventas_otros}</td>
                            <td className="px-4 py-2.5 text-right">
                              <span
                                className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                  a.cumplimiento_meta_pct >= 100
                                    ? "bg-emerald-100 text-emerald-800"
                                    : "bg-amber-100 text-amber-800"
                                }`}
                              >
                                {a.unidades_vendidas}/{a.meta_diaria_unidades} ({a.cumplimiento_meta_pct}%)
                              </span>
                            </td>
                            <td className="px-4 py-2.5 text-right font-black text-[#152652]">
                              {formatearUsd(a.total_usd)}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Detalle línea por línea */}
              <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
                <div className="px-4 py-3 bg-slate-50 border-b border-slate-200">
                  <h2 className="text-xs font-black uppercase text-[#152652]">
                    Detalle Línea por Línea de Ventas y Equipos
                  </h2>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                      <tr>
                        <th className="px-4 py-2.5">N° Nota</th>
                        <th className="px-4 py-2.5">Asesor</th>
                        <th className="px-4 py-2.5">Cliente</th>
                        <th className="px-4 py-2.5">Equipo / Producto</th>
                        <th className="px-4 py-2.5">Origen</th>
                        <th className="px-4 py-2.5">Método Pago</th>
                        <th className="px-4 py-2.5 text-right">Monto USD</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {cierre.detalle.length === 0 ? (
                        <tr>
                          <td colSpan={7} className="px-4 py-6 text-center text-slate-400">
                            Sin equipos vendidos en la fecha seleccionada.
                          </td>
                        </tr>
                      ) : (
                        cierre.detalle.map((d, idx) => (
                          <tr key={`${d.venta_id}-${idx}`}>
                            <td className="px-4 py-2.5 font-mono font-bold text-[#1F3673]">{d.numero_nota}</td>
                            <td className="px-4 py-2.5 font-semibold">{d.asesor}</td>
                            <td className="px-4 py-2.5 text-slate-600">{d.cliente}</td>
                            <td className="px-4 py-2.5">
                              <div className="font-semibold text-slate-800">{d.producto}</div>
                              {d.serial && (
                                <div className="text-[10px] font-mono text-slate-500">SN/SKU: {d.serial}</div>
                              )}
                            </td>
                            <td className="px-4 py-2.5">
                              <span className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold">
                                {d.origen_venta}
                              </span>
                            </td>
                            <td className="px-4 py-2.5 text-slate-600">{d.metodo_pago}</td>
                            <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(d.monto_usd)}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 2: COMISIONES POR ASESOR */}
      {tab === "COMISIONES" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 grid grid-cols-2 sm:grid-cols-5 gap-3">
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Desde</label>
              <input
                type="date"
                value={desde}
                onChange={(e) => setDesde(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Hasta</label>
              <input
                type="date"
                value={hasta}
                onChange={(e) => setHasta(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Asesor</label>
              <select
                value={asesorId}
                onChange={(e) => setAsesorId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
              >
                <option value="">Todos</option>
                {asesores.map((a) => (
                  <option key={a.id} value={String(a.id)}>
                    {a.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Sucursal</label>
              <select
                value={sucursalId}
                onChange={(e) => setSucursalId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
              >
                <option value="">Todas</option>
                {sucursales.map((s) => (
                  <option key={s.id} value={String(s.id)}>
                    {s.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Origen de Venta</label>
              <select
                value={origenVenta}
                onChange={(e) => setOrigenVenta(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-bold text-[#1F3673]"
              >
                <option value="TODOS">Todos los orígenes</option>
                {origenes.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {comisiones && (
            <>
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Ventas Filtradas</p>
                  <p className="text-2xl font-black text-[#152652] mt-1">{comisiones.totales.cantidad_ventas}</p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Monto Vendido</p>
                  <p className="text-2xl font-black text-[#1F3673] mt-1">
                    {formatearUsd(comisiones.totales.monto_total_usd)}
                  </p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Comisión Liquidada</p>
                  <p className="text-2xl font-black text-emerald-700 mt-1">
                    {formatearUsd(comisiones.totales.comision_liquidada_usd)}
                  </p>
                </div>
                <div className="rounded-2xl border border-slate-200 bg-white p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">Comisión Pendiente</p>
                  <p className="text-2xl font-black text-amber-600 mt-1">
                    {formatearUsd(comisiones.totales.comision_pendiente_usd)}
                  </p>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
                <div className="px-4 py-3 bg-[#EDF3FA] border-b border-slate-200">
                  <h2 className="text-xs font-black uppercase text-[#152652]">
                    Resumen de Comisiones por Asesor
                  </h2>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                      <tr>
                        <th className="px-4 py-2.5">Asesor</th>
                        <th className="px-4 py-2.5">Sede</th>
                        <th className="px-4 py-2.5 text-right">Ventas</th>
                        <th className="px-4 py-2.5 text-right">Lead / Pasillo / Otros</th>
                        <th className="px-4 py-2.5 text-right">Vendido USD</th>
                        <th className="px-4 py-2.5 text-right">Acumulada</th>
                        <th className="px-4 py-2.5 text-right">Liquidada</th>
                        <th className="px-4 py-2.5 text-right">Pendiente</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {comisiones.resumen_por_asesor.map((a) => (
                        <tr key={a.asesor_id}>
                          <td className="px-4 py-2.5 font-bold text-[#152652]">{a.asesor}</td>
                          <td className="px-4 py-2.5 text-slate-600">{a.sucursal}</td>
                          <td className="px-4 py-2.5 text-right font-bold">{a.cantidad_ventas}</td>
                          <td className="px-4 py-2.5 text-right">
                            <span className="text-sky-700 font-bold">{a.ventas_lead}</span> /{" "}
                            <span>{a.ventas_pasillo}</span> /{" "}
                            <span className="text-slate-500">{a.ventas_otros}</span>
                          </td>
                          <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(a.monto_total_usd)}</td>
                          <td className="px-4 py-2.5 text-right font-black text-[#1F3673]">
                            {formatearUsd(a.comision_acumulada_usd)}
                          </td>
                          <td className="px-4 py-2.5 text-right text-emerald-700 font-semibold">
                            {formatearUsd(a.comision_liquidada_usd)}
                          </td>
                          <td className="px-4 py-2.5 text-right text-amber-700 font-semibold">
                            {formatearUsd(a.comision_pendiente_usd)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
                <div className="px-4 py-3 bg-slate-50 border-b border-slate-200">
                  <h2 className="text-xs font-black uppercase text-[#152652]">
                    Detalle de Ventas y Comisiones
                  </h2>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                      <tr>
                        <th className="px-4 py-2.5">Fecha / Nota</th>
                        <th className="px-4 py-2.5">Asesor</th>
                        <th className="px-4 py-2.5">Equipo / Producto</th>
                        <th className="px-4 py-2.5">Origen</th>
                        <th className="px-4 py-2.5 text-right">Venta USD</th>
                        <th className="px-4 py-2.5 text-right">%</th>
                        <th className="px-4 py-2.5 text-right">Comisión</th>
                        <th className="px-4 py-2.5">Estado</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {comisiones.detalle.map((d) => (
                        <tr key={d.venta_id}>
                          <td className="px-4 py-2.5">
                            <div className="font-mono font-bold text-[#1F3673]">{d.numero_venta}</div>
                            <div className="text-[10px] text-slate-500">{d.fecha}</div>
                          </td>
                          <td className="px-4 py-2.5 font-semibold">{d.asesor}</td>
                          <td className="px-4 py-2.5 text-slate-700">{d.equipo_producto}</td>
                          <td className="px-4 py-2.5">
                            <span className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold">
                              {d.origen_venta}
                            </span>
                          </td>
                          <td className="px-4 py-2.5 text-right font-semibold">{formatearUsd(d.monto_venta_usd)}</td>
                          <td className="px-4 py-2.5 text-right text-slate-500">{d.porcentaje_aplicado}%</td>
                          <td className="px-4 py-2.5 text-right font-black text-[#152652]">
                            {formatearUsd(d.comision_usd)}
                          </td>
                          <td className="px-4 py-2.5">
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                d.estado_comision === "PAGADA"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : "bg-amber-100 text-amber-800"
                              }`}
                            >
                              {d.estado_comision}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {/* TAB 3: RANKING MÁS VENDIDOS */}
      {tab === "MAS_VENDIDOS" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 flex flex-wrap items-end justify-between gap-3">
            <div className="flex flex-wrap gap-3">
              <div>
                <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Desde</label>
                <input
                  type="date"
                  value={desde}
                  onChange={(e) => setDesde(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Hasta</label>
                <input
                  type="date"
                  value={hasta}
                  onChange={(e) => setHasta(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-xs"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">Sucursal</label>
                <select
                  value={sucursalId}
                  onChange={(e) => setSucursalId(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
                >
                  <option value="">Todas</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <button
              type="button"
              onClick={() =>
                void descargarBinario(
                  `/api/ventas/lider/mas-vendidos/excel?desde=${desde}&hasta=${hasta}${sucursalId ? `&sucursal_id=${sucursalId}` : ""}`,
                  `Ranking_Mas_Vendidos_${desde}_${hasta}.xlsx`
                )
              }
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white px-3.5 py-2 text-xs font-bold cursor-pointer"
            >
              <FileSpreadsheet className="h-3.5 w-3.5" />
              Exportar Excel (.xlsx)
            </button>
          </div>

          {masVendidos && (
            <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-[#EDF3FA] text-[#152652] uppercase text-[10px]">
                    <tr>
                      <th className="px-4 py-3">#</th>
                      <th className="px-4 py-3">Producto / Modelo</th>
                      <th className="px-4 py-3">Tipo</th>
                      <th className="px-4 py-3 text-right">Unidades</th>
                      <th className="px-4 py-3">% Participación</th>
                      <th className="px-4 py-3 text-right">Facturado USD</th>
                      <th className="px-4 py-3 text-right">Stock Disponible</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {masVendidos.items.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="px-4 py-6 text-center text-slate-400">
                          Sin ventas en el período seleccionado.
                        </td>
                      </tr>
                    ) : (
                      masVendidos.items.map((it) => (
                        <tr key={`${it.ranking}-${it.producto}`}>
                          <td className="px-4 py-2.5 font-black text-[#1F3673]">#{it.ranking}</td>
                          <td className="px-4 py-2.5 font-bold text-slate-800">{it.producto}</td>
                          <td className="px-4 py-2.5 text-slate-500">{it.tipo}</td>
                          <td className="px-4 py-2.5 text-right font-black">{it.unidades_vendidas}</td>
                          <td className="px-4 py-2.5">
                            <div className="flex items-center gap-2">
                              <div className="w-24 h-2 rounded-full bg-slate-100 overflow-hidden">
                                <div
                                  className="h-full bg-[#0FA8E0]"
                                  style={{ width: `${Math.min(100, it.porcentaje_participacion)}%` }}
                                />
                              </div>
                              <span className="font-semibold text-slate-600">
                                {it.porcentaje_participacion.toFixed(1)}%
                              </span>
                            </div>
                          </td>
                          <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(it.total_facturado_usd)}</td>
                          <td className="px-4 py-2.5 text-right">
                            <span
                              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[10px] font-bold ${
                                it.alerta_stock === "AGOTADO"
                                  ? "bg-red-100 text-red-700"
                                  : it.alerta_stock === "BAJO"
                                  ? "bg-amber-100 text-amber-800"
                                  : "bg-emerald-100 text-emerald-800"
                              }`}
                            >
                              {it.alerta_stock !== "OK" && <AlertTriangle className="h-3 w-3" />}
                              {it.stock_actual} und. ({it.alerta_stock})
                            </span>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 4: GARANTÍAS (GT) */}
      {tab === "GARANTIAS" && (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            {(["PENDIENTES", "ENTREGADAS"] as const).map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => setGrupoGt(g)}
                className={`px-3.5 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                  grupoGt === g
                    ? "bg-[#1F3673] text-white"
                    : "bg-white border border-slate-200 text-slate-600"
                }`}
              >
                {g === "PENDIENTES" ? "Pendientes / En Proceso" : "Entregadas / Resueltas"}
              </button>
            ))}
          </div>
          <TablaCasosSeguimiento casos={casosGt} vacio="No hay garantías en este estado." />
        </div>
      )}

      {/* TAB 5: SERVICIOS TÉCNICOS (ST) */}
      {tab === "SERVICIOS" && (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            {(["PENDIENTES", "ENTREGADAS"] as const).map((g) => (
              <button
                key={g}
                type="button"
                onClick={() => setGrupoSt(g)}
                className={`px-3.5 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                  grupoSt === g
                    ? "bg-[#1F3673] text-white"
                    : "bg-white border border-slate-200 text-slate-600"
                }`}
              >
                {g === "PENDIENTES" ? "Pendientes / En Taller / Listas" : "Entregadas"}
              </button>
            ))}
          </div>
          <TablaCasosSeguimiento casos={casosSt} vacio="No hay servicios técnicos en este estado." />
        </div>
      )}
    </div>
  );
}

function TablaCasosSeguimiento({
  casos,
  vacio,
}: {
  casos: CasoPostventaItem[];
  vacio: string;
}) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
            <tr>
              <th className="px-4 py-3">N° Caso</th>
              <th className="px-4 py-3">Sede</th>
              <th className="px-4 py-3">Cliente</th>
              <th className="px-4 py-3">Equipo / Serial</th>
              <th className="px-4 py-3">Técnico</th>
              <th className="px-4 py-3">Estado</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {casos.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                  {vacio}
                </td>
              </tr>
            ) : (
              casos.map((c) => (
                <tr key={c.id}>
                  <td className="px-4 py-2.5 font-mono font-bold text-[#1F3673]">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span>{c.numero_caso}</span>
                      {c.es_venta_historica && (
                        <span className="rounded-full bg-amber-100 text-amber-800 border border-amber-200 px-2 py-0.5 text-[10px] font-bold font-sans">
                          Histórica
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-slate-600">{c.sucursal || "—"}</td>
                  <td className="px-4 py-2.5 font-semibold">{c.cliente || c.cliente_nombre || "—"}</td>
                  <td className="px-4 py-2.5">
                    <div className="font-semibold text-slate-800">{c.descripcion_equipo || "—"}</div>
                    {c.serial_o_codigo && (
                      <div className="text-[10px] font-mono text-slate-500">{c.serial_o_codigo}</div>
                    )}
                  </td>
                  <td className="px-4 py-2.5 text-slate-600">{c.tecnico || c.tecnico_nombre || "Sin asignar"}</td>
                  <td className="px-4 py-2.5">
                    <span className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2.5 py-0.5 text-[10px] font-bold">
                      {c.estado}
                    </span>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
