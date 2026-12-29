"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Cpu,
  DollarSign,
  Globe2,
  History,
  Laptop,
  Loader2,
  Package,
  Search,
  ShieldAlert,
  ShoppingCart,
  Truck,
  Wrench,
} from "lucide-react";
import PanelTrazabilidadComponente from "@/components/PanelTrazabilidadComponente";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import { suscribirEscaneoMovil } from "@/lib/escanerBus";

interface TrazabilidadRespuesta {
  equipo: {
    id: number;
    serial: string;
    modelo: string;
    configuracion: string;
    categoria: string;
    grado_estetico: string;
    estado: string;
    estado_etiqueta: string;
    ubicacion: string | null;
    estante_ubicacion?: string | null;
    precio_promo_usd: number;
    primer_costo_usd?: number;
    costo_componentes_usd?: number;
    comision_preparacion_usd?: number;
    costo_final_usd?: number;
  };
  compra_internacional: {
    id: number;
    numero_compra: string;
    origen: string;
    fecha: string;
    proveedor: string;
    factura_orden: string;
    tracking_guia: string;
    descripcion_lote: string;
    cantidad_equipos_esperados: number;
    monto_mercancia_usd?: number;
    taxes_usd?: number;
    envio_miami_usd?: number;
    subtotal_miami_usd?: number;
    envio_venezuela_usd?: number;
    costo_total_aterrizado_usd?: number;
  } | null;
  recepcion: {
    fecha_recepcion: string;
    ubicacion_actual: string | null;
    recibido_por: string | null;
    grado_estetico: string;
    proceso_inicial: string;
    nota: string;
    primer_costo_usd?: number;
  };
  historial_procesos: {
    id: number;
    fecha: string;
    estado_anterior: string;
    estado_nuevo: string;
    usuario: string | null;
    nota: string;
  }[];
  preparacion_y_costos: {
    preparaciones: {
      id: number;
      fecha: string;
      tecnico: string | null;
      tipo: string;
      resultado: string;
      nota: string;
      comision_preparacion_usd?: number;
      componentes: {
        sku: string;
        descripcion: string;
        cantidad: number;
        costo_unitario_usd?: number;
        subtotal_usd?: number;
      }[];
    }[];
    componentes_agregados: {
      preparacion_id: number;
      fecha: string;
      sku: string;
      descripcion: string;
      cantidad: number;
      costo_unitario_usd?: number;
      subtotal_usd?: number;
    }[];
    resumen_costos?: {
      primer_costo_usd: number;
      total_componentes_usd: number;
      total_comision_preparacion_usd: number;
      costo_final_usd: number;
    };
  };
  traslados: {
    id: number;
    numero_traslado: string;
    fecha_envio: string | null;
    fecha_recepcion: string | null;
    origen: string | null;
    destino: string | null;
    estado: string;
  }[];
  venta: {
    venta_id: number;
    numero_venta: string;
    fecha: string;
    sucursal: string | null;
    asesor: string;
    cliente: string;
    estado: string;
    sin_cargador: boolean;
    motivo_sin_cargador: string;
    precio_venta_promo_usd: number;
    precio_venta_regular_usd: number;
    costo_final_usd?: number;
    ganancia_real_usd?: number;
    margen_porcentaje?: number;
  } | null;
  incidentes_postventa: {
    origen: string;
    tipo: string;
    documento: string;
    fecha: string;
    sucursal: string | null;
    falla_reportada: string;
    tecnico: string | null;
    repuestos_adicionales: string[];
    estado: string;
    resolucion: string;
  }[];
  linea_tiempo: {
    fecha: string;
    categoria: string;
    titulo: string;
    detalle: string;
  }[];
}

export default function PaginaTrazabilidadSerial() {
  const [modoTab, setModoTab] = useState<"EQUIPOS" | "COMPONENTES">("EQUIPOS");
  const [skuInicial, setSkuInicial] = useState("");
  const [serialInput, setSerialInput] = useState("");
  const [datos, setDatos] = useState<TrazabilidadRespuesta | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const consultarSerial = useCallback(async (serial: string) => {
    const limpio = serial.trim();
    if (!limpio) return;
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<TrazabilidadRespuesta>(
        `/api/inventario/trazabilidad/${encodeURIComponent(limpio)}`
      );
      setDatos(resp);
    } catch (err) {
      setDatos(null);
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo consultar la trazabilidad del serial."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const s = params.get("serial");
    const sku = params.get("sku") || params.get("articulo_id");
    const tabParam = params.get("tab");
    if (sku || tabParam === "componentes") {
      setModoTab("COMPONENTES");
      if (sku) setSkuInicial(sku);
    } else if (s) {
      setModoTab("EQUIPOS");
      setSerialInput(s);
      void consultarSerial(s);
    }
  }, [consultarSerial]);

  useEffect(() => {
    return suscribirEscaneoMovil((sn) => {
      setSerialInput(sn);
      void consultarSerial(sn);
    });
  }, [consultarSerial]);

  const manejarSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void consultarSerial(serialInput);
  };

  const resumenCostos = datos?.preparacion_y_costos.resumen_costos;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-[#152652] flex items-center gap-2">
            <History className="w-6 h-6 text-[#1F3673]" />
            Trazabilidad Total (Equipos y Componentes)
          </h1>
          <p className="text-sm text-slate-500">
            Consulta la hoja de vida completa de cualquier equipo por serial o el Kardex y movimientos de cualquier componente/accesorio.
          </p>
        </div>
        <div className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-xs">
          <button
            type="button"
            onClick={() => setModoTab("EQUIPOS")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-bold transition cursor-pointer ${
              modoTab === "EQUIPOS"
                ? "bg-[#1F3673] text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Laptop className="w-3.5 h-3.5" />
            Equipos (por Serial)
          </button>
          <button
            type="button"
            onClick={() => setModoTab("COMPONENTES")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-bold transition cursor-pointer ${
              modoTab === "COMPONENTES"
                ? "bg-[#0FA8E0] text-white"
                : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            <Cpu className="w-3.5 h-3.5" />
            Componentes / Accesorios
          </button>
        </div>
      </div>

      {modoTab === "COMPONENTES" ? (
        <PanelTrazabilidadComponente
          skuInicial={skuInicial}
          onAbrirSerial={(sn) => {
            setModoTab("EQUIPOS");
            setSerialInput(sn);
            void consultarSerial(sn);
          }}
        />
      ) : (
        <>
      {/* Buscador por Serial */}
      <form
        onSubmit={manejarSubmit}
        className="bg-white border border-slate-200 rounded-2xl p-4 flex flex-col sm:flex-row gap-3"
      >
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={serialInput}
            onChange={(e) => setSerialInput(e.target.value)}
            placeholder="Ingresa el número de serial exacto (Ej. ML-IMP-001)..."
            className="w-full pl-10 pr-4 py-2.5 rounded-xl border border-slate-300 text-sm font-mono font-bold uppercase focus:outline-none focus:ring-2 focus:ring-[#1F3673]/30"
          />
        </div>
        <button
          type="submit"
          disabled={cargando || !serialInput.trim()}
          className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] disabled:opacity-50 text-white text-xs font-black cursor-pointer"
        >
          {cargando ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4" />}
          Consultar Hoja de Vida
        </button>
      </form>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {datos && (
        <div className="space-y-5">
          {/* Encabezado y Cascada Financiera */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-3 py-1 rounded-full bg-[#1F3673] text-white font-mono text-xs font-black">
                    {datos.equipo.serial}
                  </span>
                  <span className="px-2.5 py-1 rounded-full bg-sky-50 border border-sky-200 text-[#1F3673] text-xs font-bold">
                    {datos.equipo.estado_etiqueta}
                  </span>
                  <span className="px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 font-mono text-xs font-bold">
                    Estante: {datos.equipo.estante_ubicacion || "Sin asignar"}
                  </span>
                  {datos.equipo.grado_estetico && (
                    <span className="px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 text-xs font-bold">
                      Grado: {datos.equipo.grado_estetico}
                    </span>
                  )}
                </div>
                <h2 className="text-lg font-black text-slate-900 mt-2">
                  {datos.equipo.modelo}
                </h2>
                <p className="text-xs text-slate-500">
                  {datos.equipo.configuracion || "Sin especificaciones"} · Ubicación actual:{" "}
                  <strong className="text-slate-700">{datos.equipo.ubicacion || "—"}</strong>
                </p>
              </div>
              {datos.equipo.precio_promo_usd > 0 && (
                <div className="text-right">
                  <p className="text-[11px] uppercase font-bold text-slate-500">Precio Promo</p>
                  <p className="text-xl font-black text-emerald-700 cifra-tabular">
                    {formatearUsd(datos.equipo.precio_promo_usd)}
                  </p>
                </div>
              )}
            </div>

            {resumenCostos && (
              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 pt-3 border-t border-slate-100 text-xs">
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-[10px] font-bold uppercase text-slate-500">Primer Costo</p>
                  <p className="text-base font-black text-slate-900 cifra-tabular">
                    {formatearUsd(resumenCostos.primer_costo_usd)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-[10px] font-bold uppercase text-slate-500">+ Componentes</p>
                  <p className="text-base font-black text-sky-800 cifra-tabular">
                    {formatearUsd(resumenCostos.total_componentes_usd)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-[10px] font-bold uppercase text-slate-500">+ Comisión Prep.</p>
                  <p className="text-base font-black text-indigo-800 cifra-tabular">
                    {formatearUsd(resumenCostos.total_comision_preparacion_usd)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-[#EEF4FB] border border-[#1F3673]/30">
                  <p className="text-[10px] font-bold uppercase text-[#1F3673]">= Costo Final</p>
                  <p className="text-base font-black text-[#152652] cifra-tabular">
                    {formatearUsd(resumenCostos.costo_final_usd)}
                  </p>
                </div>
                {datos.venta && (
                  <>
                    <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200">
                      <p className="text-[10px] font-bold uppercase text-emerald-700">Precio Venta</p>
                      <p className="text-base font-black text-emerald-800 cifra-tabular">
                        {formatearUsd(datos.venta.precio_venta_promo_usd)}
                      </p>
                    </div>
                    <div className="p-3 rounded-xl bg-emerald-100/70 border border-emerald-300">
                      <p className="text-[10px] font-bold uppercase text-emerald-800">
                        Ganancia Real ({datos.venta.margen_porcentaje ?? 0}%)
                      </p>
                      <p className="text-base font-black text-emerald-900 cifra-tabular">
                        {formatearUsd(datos.venta.ganancia_real_usd ?? 0)}
                      </p>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>

          {/* 1. Compra Internacional y 2. Recepción */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <Globe2 className="w-4 h-4 text-[#1F3673]" />
                1. Compra Internacional
              </h3>
              {datos.compra_internacional ? (
                <div className="space-y-2 text-xs">
                  <p>
                    <strong>Lote:</strong> {datos.compra_internacional.numero_compra} ·{" "}
                    <strong>Fecha:</strong> {datos.compra_internacional.fecha}
                  </p>
                  <p>
                    <strong>Proveedor:</strong> {datos.compra_internacional.proveedor}
                    {datos.compra_internacional.factura_orden
                      ? ` · Ref: ${datos.compra_internacional.factura_orden}`
                      : ""}
                  </p>
                  <p>
                    <strong>Descripción previa:</strong>{" "}
                    {datos.compra_internacional.descripcion_lote || "—"}
                  </p>
                  {datos.compra_internacional.monto_mercancia_usd !== undefined && (
                    <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100">
                      <span>Monto compra: <strong>{formatearUsd(datos.compra_internacional.monto_mercancia_usd)}</strong></span>
                      <span>Taxes USA: <strong>{formatearUsd(datos.compra_internacional.taxes_usd ?? 0)}</strong></span>
                      <span>Envío a Miami: <strong>{formatearUsd(datos.compra_internacional.envio_miami_usd ?? 0)}</strong></span>
                      <span>Subtotal Miami: <strong>{formatearUsd(datos.compra_internacional.subtotal_miami_usd ?? 0)}</strong></span>
                      <span>Envío Venezuela: <strong>{formatearUsd(datos.compra_internacional.envio_venezuela_usd ?? 0)}</strong></span>
                      <span>Total Aterrizado: <strong className="text-[#1F3673]">{formatearUsd(datos.compra_internacional.costo_total_aterrizado_usd ?? 0)}</strong></span>
                    </div>
                  )}
                </div>
              ) : (
                <p className="text-xs text-slate-500">Sin lote de compra internacional vinculado.</p>
              )}
            </div>

            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <Package className="w-4 h-4 text-[#1F3673]" />
                2. Recepción en Venezuela
              </h3>
              <div className="space-y-2 text-xs">
                <p>
                  <strong>Fecha recepción:</strong> {datos.recepcion.fecha_recepcion} ·{" "}
                  <strong>Recibido por:</strong> {datos.recepcion.recibido_por || "—"}
                </p>
                <p>
                  <strong>Ubicación:</strong> {datos.recepcion.ubicacion_actual || "—"} ·{" "}
                  <strong>Proceso inicial:</strong>{" "}
                  <span className="px-2 py-0.5 rounded bg-sky-50 text-[#1F3673] font-bold">
                    {datos.recepcion.proceso_inicial || datos.equipo.estado_etiqueta}
                  </span>
                </p>
                {datos.recepcion.primer_costo_usd !== undefined && (
                  <p>
                    <strong>Primer Costo (Aterrizado):</strong>{" "}
                    <strong className="text-[#152652] text-sm">
                      {formatearUsd(datos.recepcion.primer_costo_usd)}
                    </strong>
                  </p>
                )}
                {datos.recepcion.nota && (
                  <p className="text-slate-600">
                    <strong>Observaciones:</strong> {datos.recepcion.nota}
                  </p>
                )}
              </div>
            </div>
          </div>

          {/* 3. Historial de Procesos y 4. Preparación / Componentes */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <Clock className="w-4 h-4 text-[#1F3673]" />
                3. Historial de Procesos ({datos.historial_procesos.length})
              </h3>
              {datos.historial_procesos.length === 0 ? (
                <p className="text-xs text-slate-500">Sin cambios de proceso registrados.</p>
              ) : (
                <div className="space-y-2">
                  {datos.historial_procesos.map((h) => (
                    <div
                      key={h.id}
                      className="p-2.5 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-slate-800 inline-flex items-center gap-1">
                          {h.estado_anterior} <ArrowRight className="w-3 h-3" /> {h.estado_nuevo}
                        </span>
                        <span className="text-[11px] text-slate-500">
                          {h.fecha.slice(0, 16).replace("T", " ")}
                        </span>
                      </div>
                      <p className="text-slate-600">
                        {h.nota} {h.usuario ? `· Por: ${h.usuario}` : ""}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <Wrench className="w-4 h-4 text-[#1F3673]" />
                4. Preparación y Componentes Agregados
              </h3>
              {datos.preparacion_y_costos.componentes_agregados.length === 0 &&
              datos.preparacion_y_costos.preparaciones.length === 0 ? (
                <p className="text-xs text-slate-500">Sin preparaciones ni componentes registrados.</p>
              ) : (
                <div className="space-y-2 text-xs">
                  {datos.preparacion_y_costos.componentes_agregados.map((c, idx) => (
                    <div
                      key={`${c.preparacion_id}-${idx}`}
                      className="flex items-center justify-between p-2.5 rounded-xl bg-slate-50 border border-slate-200"
                    >
                      <div>
                        <p className="font-bold text-slate-800">
                          {c.sku ? `${c.sku} — ` : ""}
                          {c.descripcion} (x{c.cantidad})
                        </p>
                        <p className="text-[11px] text-slate-500">Fecha: {c.fecha}</p>
                      </div>
                      {c.subtotal_usd !== undefined && (
                        <span className="font-black text-[#152652] cifra-tabular">
                          {formatearUsd(c.subtotal_usd)}
                        </span>
                      )}
                    </div>
                  ))}
                  {datos.preparacion_y_costos.preparaciones.map((pr) => (
                    <div
                      key={pr.id}
                      className="p-2.5 rounded-xl bg-indigo-50/60 border border-indigo-200 flex items-center justify-between"
                    >
                      <div>
                        <p className="font-bold text-indigo-950">
                          Preparación #{pr.id} ({pr.tipo}) → {pr.resultado}
                        </p>
                        <p className="text-[11px] text-indigo-800">
                          Técnico: {pr.tecnico || "—"} · {pr.fecha}
                        </p>
                      </div>
                      {pr.comision_preparacion_usd !== undefined && (
                        <span className="font-black text-indigo-900 cifra-tabular">
                          Comisión: {formatearUsd(pr.comision_preparacion_usd)}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* 5. Traslados, 6. Venta, 7. Incidentes Post-venta */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <Truck className="w-4 h-4 text-[#1F3673]" />
                5. Traslados ({datos.traslados.length})
              </h3>
              {datos.traslados.length === 0 ? (
                <p className="text-xs text-slate-500">Sin traslados registrados.</p>
              ) : (
                <div className="space-y-2 text-xs">
                  {datos.traslados.map((t) => (
                    <div key={t.id} className="p-2.5 rounded-xl bg-slate-50 border border-slate-200">
                      <p className="font-bold text-slate-800">
                        {t.numero_traslado} ({t.estado})
                      </p>
                      <p className="text-slate-600">
                        {t.origen} → {t.destino}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <ShoppingCart className="w-4 h-4 text-[#1F3673]" />
                6. Venta
              </h3>
              {datos.venta ? (
                <div className="space-y-1.5 text-xs">
                  <p>
                    <strong>Nota:</strong> {datos.venta.numero_venta} ({datos.venta.fecha})
                  </p>
                  <p>
                    <strong>Sede:</strong> {datos.venta.sucursal} · <strong>Asesor:</strong>{" "}
                    {datos.venta.asesor}
                  </p>
                  <p>
                    <strong>Cliente:</strong> {datos.venta.cliente}
                  </p>
                  <p className="inline-flex items-center gap-1">
                    <DollarSign className="w-3.5 h-3.5 text-emerald-700" />
                    <strong>Precio Venta:</strong> {formatearUsd(datos.venta.precio_venta_promo_usd)}
                    {datos.venta.ganancia_real_usd !== undefined && (
                      <>
                        {" · "}
                        <strong className="text-emerald-700">
                          Ganancia: {formatearUsd(datos.venta.ganancia_real_usd)}
                        </strong>
                      </>
                    )}
                  </p>
                  {datos.venta.sin_cargador && (
                    <p className="px-2 py-1 rounded bg-amber-50 border border-amber-200 text-amber-900 font-bold">
                      Entregado SIN cargador
                      {datos.venta.motivo_sin_cargador
                        ? ` (${datos.venta.motivo_sin_cargador})`
                        : ""}
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-xs text-slate-500">Equipo aún no vendido.</p>
              )}
            </div>

            <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-3">
              <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <ShieldAlert className="w-4 h-4 text-rose-600" />
                7. Incidentes Post-venta ({datos.incidentes_postventa.length})
              </h3>
              {datos.incidentes_postventa.length === 0 ? (
                <p className="text-xs text-emerald-700 inline-flex items-center gap-1 font-semibold">
                  <CheckCircle2 className="w-3.5 h-3.5" /> Sin incidentes ni garantías registradas.
                </p>
              ) : (
                <div className="space-y-2 text-xs">
                  {datos.incidentes_postventa.map((inc, idx) => (
                    <div
                      key={`${inc.documento}-${idx}`}
                      className="p-2.5 rounded-xl bg-rose-50/60 border border-rose-200 space-y-1"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-rose-900">
                          {inc.tipo} · {inc.documento}
                        </span>
                        <span className="px-1.5 py-0.5 rounded bg-white text-[10px] font-bold text-rose-800">
                          {inc.estado}
                        </span>
                      </div>
                      <p className="text-rose-950">
                        <strong>Falla:</strong> {inc.falla_reportada}
                      </p>
                      {inc.tecnico && (
                        <p className="text-slate-600">
                          <strong>Técnico:</strong> {inc.tecnico}
                        </p>
                      )}
                      {inc.resolucion && (
                        <p className="text-slate-700">
                          <strong>Resolución:</strong> {inc.resolucion}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
