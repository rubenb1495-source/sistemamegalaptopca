"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowDownCircle,
  ArrowUpCircle,
  Building2,
  Cpu,
  History,
  Loader2,
  Search,
  ShieldAlert,
  ShoppingBag,
  Wrench,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import type { ArticuloCatalogo, CatalogoPaginado } from "@/tipos/dominio";

interface TrazabilidadComponenteResp {
  articulo: {
    id: number;
    sku: string;
    descripcion: string;
    tipo: string;
    categoria: string;
    precio_promo_usd: number;
    costo_referencia_usd?: number;
  };
  resumen: {
    stock_total: number;
    total_entradas: number;
    total_salidas: number;
    total_movimientos: number;
    total_danados: number;
  };
  stock_por_sucursal: {
    sucursal_id: number;
    sucursal: string;
    stock: number;
  }[];
  compras: {
    compra_id: number;
    numero_compra: string;
    fecha: string | null;
    proveedor: string;
    estado: string;
    cantidad: number;
    cantidad_recibida: number;
    costo_unitario_usd?: number;
    subtotal_usd?: number;
  }[];
  instalaciones: {
    id: number;
    fecha: string | null;
    equipo_id: number;
    serial: string | null;
    modelo: string;
    cantidad: number;
    instalado_por: string;
    costo_total_usd?: number;
  }[];
  danados: {
    id: number;
    codigo: string;
    fecha: string | null;
    serial_equipo: string | null;
    cantidad: number;
    origen: string;
    ubicacion_actual: string;
    estado: string;
    motivo: string;
  }[];
  movimientos: {
    id: number;
    fecha: string | null;
    tipo: string;
    sucursal_id: number | null;
    sucursal: string;
    cantidad: number;
    saldo_despues: number;
    documento_ref: string;
    motivo: string;
    serial_equipo: string | null;
    usuario: string;
    costo_unitario_usd?: number;
  }[];
}

export default function PanelTrazabilidadComponente({
  skuInicial = "",
  onAbrirSerial,
}: {
  skuInicial?: string;
  onAbrirSerial?: (serial: string) => void;
}) {
  const [catalogo, setCatalogo] = useState<ArticuloCatalogo[]>([]);
  const [busqueda, setBusqueda] = useState(skuInicial);
  const [filtroSucursal, setFiltroSucursal] = useState("");
  const [filtroTipo, setFiltroTipo] = useState("");
  const [datos, setDatos] = useState<TrazabilidadComponenteResp | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void solicitarApi<CatalogoPaginado>("/api/catalogo?por_pagina=1000")
      .then((res) =>
        setCatalogo((res.elementos || []).filter((a) => a.tipo !== "EQUIPO"))
      )
      .catch(() => setCatalogo([]));
  }, []);

  const consultarComponente = useCallback(async (identificador: string) => {
    const limpio = identificador.trim();
    if (!limpio) return;
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<TrazabilidadComponenteResp>(
        `/api/inventario/trazabilidad-componente/${encodeURIComponent(limpio)}`
      );
      setDatos(resp);
      setFiltroSucursal("");
      setFiltroTipo("");
    } catch (err) {
      setDatos(null);
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo consultar la trazabilidad del componente."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    if (skuInicial) {
      setBusqueda(skuInicial);
      void consultarComponente(skuInicial);
    }
  }, [skuInicial, consultarComponente]);

  const sugerencias = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q || datos?.articulo.sku.toLowerCase() === q) return [];
    return catalogo
      .filter(
        (a) =>
          a.sku.toLowerCase().includes(q) ||
          a.descripcion.toLowerCase().includes(q) ||
          (a.categoria || "").toLowerCase().includes(q)
      )
      .slice(0, 8);
  }, [catalogo, busqueda, datos]);

  const sucursalActiva = useMemo(() => {
    if (!datos || !filtroSucursal) return null;
    return (
      datos.stock_por_sucursal.find(
        (s) => String(s.sucursal_id) === filtroSucursal
      ) || null
    );
  }, [datos, filtroSucursal]);

  const { saldoSedePorId, entradasVista, salidasVista } = useMemo(() => {
    const mapa = new Map<number, number>();
    if (!datos) {
      return { saldoSedePorId: mapa, entradasVista: 0, salidasVista: 0 };
    }
    if (!filtroSucursal) {
      return {
        saldoSedePorId: mapa,
        entradasVista: datos.resumen.total_entradas,
        salidasVista: datos.resumen.total_salidas,
      };
    }
    // Movimientos vienen ordenados DESC desde el backend; recorremos cronológicamente (ASC) para el saldo acumulado real de la sede
    const movsSedeAsc = [...datos.movimientos]
      .filter((m) => String(m.sucursal_id || "") === filtroSucursal)
      .reverse();
    let saldo = 0;
    let ent = 0;
    let sal = 0;
    for (const m of movsSedeAsc) {
      saldo += m.cantidad;
      if (m.cantidad > 0) ent += m.cantidad;
      else if (m.cantidad < 0) sal += Math.abs(m.cantidad);
      mapa.set(m.id, saldo);
    }
    return { saldoSedePorId: mapa, entradasVista: ent, salidasVista: sal };
  }, [datos, filtroSucursal]);

  const movimientosFiltrados = useMemo(() => {
    if (!datos) return [];
    return datos.movimientos.filter((m) => {
      if (filtroSucursal && String(m.sucursal_id || "") !== filtroSucursal) return false;
      if (filtroTipo && m.tipo !== filtroTipo) return false;
      return true;
    });
  }, [datos, filtroSucursal, filtroTipo]);

  const manejarSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const matchExacto = catalogo.find(
      (a) => a.sku.toLowerCase() === busqueda.trim().toLowerCase()
    );
    if (matchExacto) {
      void consultarComponente(String(matchExacto.id));
    } else if (sugerencias.length === 1) {
      setBusqueda(sugerencias[0].sku);
      void consultarComponente(String(sugerencias[0].id));
    } else {
      void consultarComponente(busqueda);
    }
  };

  return (
    <div className="space-y-5">
      {/* Buscador de Componente por SKU o Descripción */}
      <div className="relative">
        <form
          onSubmit={manejarSubmit}
          className="bg-white border border-slate-200 rounded-2xl p-4 flex flex-col sm:flex-row gap-3"
        >
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Busca componente por SKU, modelo o nombre (Ej. BAT-, RAM, Pantalla 14, Cargador Dell)..."
              className="w-full pl-10 pr-4 py-2.5 rounded-xl border border-slate-300 text-sm font-semibold focus:outline-none focus:ring-2 focus:ring-[#0FA8E0]/40"
            />
          </div>
          <button
            type="submit"
            disabled={cargando || !busqueda.trim()}
            className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-[#0FA8E0] hover:bg-[#0b8fc0] disabled:opacity-50 text-white text-xs font-black cursor-pointer"
          >
            {cargando ? <Loader2 className="w-4 h-4 animate-spin" /> : <Cpu className="w-4 h-4" />}
            Consultar Kardex
          </button>
        </form>

        {sugerencias.length > 0 && (
          <div className="absolute left-0 right-0 z-20 mt-1 rounded-xl border border-slate-200 bg-white shadow-xl divide-y divide-slate-100 overflow-hidden">
            {sugerencias.map((a) => (
              <button
                key={a.id}
                type="button"
                onClick={() => {
                  setBusqueda(a.sku);
                  void consultarComponente(String(a.id));
                }}
                className="w-full px-4 py-2.5 text-left hover:bg-sky-50 flex items-center justify-between gap-3 cursor-pointer"
              >
                <div className="min-w-0">
                  <span className="font-mono text-xs font-bold text-[#1F3673]">
                    {a.sku}
                  </span>
                  <span className="ml-2 text-xs text-slate-700">{a.descripcion}</span>
                </div>
                <span className="shrink-0 rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-600">
                  {a.tipo}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {datos && (
        <div className="space-y-5">
          {/* Cabecera + KPIs */}
          <div className="bg-white border border-slate-200 rounded-2xl p-5 space-y-4">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="px-3 py-1 rounded-full bg-[#0FA8E0] text-white font-mono text-xs font-black">
                    {datos.articulo.sku}
                  </span>
                  <span className="px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 text-xs font-bold">
                    {datos.articulo.tipo} · {datos.articulo.categoria}
                  </span>
                </div>
                <h2 className="text-lg font-black text-slate-900 mt-2">
                  {datos.articulo.descripcion}
                </h2>
              </div>
              <div className="flex flex-wrap gap-3 text-right">
                {datos.articulo.costo_referencia_usd !== undefined && (
                  <div className="px-3 py-1.5 rounded-xl bg-slate-50 border border-slate-200">
                    <p className="text-[10px] uppercase font-bold text-slate-500">Costo Ref.</p>
                    <p className="text-base font-black text-slate-900">
                      {formatearUsd(datos.articulo.costo_referencia_usd)}
                    </p>
                  </div>
                )}
                <div className="px-3 py-1.5 rounded-xl bg-emerald-50 border border-emerald-200">
                  <p className="text-[10px] uppercase font-bold text-emerald-700">Precio Promo</p>
                  <p className="text-base font-black text-emerald-700">
                    {formatearUsd(datos.articulo.precio_promo_usd)}
                  </p>
                </div>
                <div className="px-3 py-1.5 rounded-xl bg-[#1F3673] text-white">
                  <p className="text-[10px] uppercase font-bold text-sky-200">Stock Total</p>
                  <p className="text-base font-black">{datos.resumen.stock_total} und.</p>
                </div>
              </div>
            </div>

            {/* Stock por sede (clickeables para filtrar Kardex y saldo por tienda) */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5 pt-3 border-t border-slate-100">
              {datos.stock_por_sucursal.map((s) => {
                const activa = filtroSucursal === String(s.sucursal_id);
                return (
                  <button
                    key={s.sucursal_id}
                    type="button"
                    onClick={() =>
                      setFiltroSucursal((prev) =>
                        prev === String(s.sucursal_id) ? "" : String(s.sucursal_id)
                      )
                    }
                    title={`Click para ${activa ? "ver todas las sedes" : `filtrar Kardex de ${s.sucursal}`}`}
                    className={`rounded-xl border p-3 flex items-center justify-between text-left transition-all cursor-pointer ${
                      activa
                        ? "border-[#0FA8E0] bg-sky-50 ring-2 ring-[#0FA8E0]/30"
                        : "border-slate-200 bg-slate-50/70 hover:border-[#0FA8E0]/60 hover:bg-sky-50/40"
                    }`}
                  >
                    <div className="min-w-0">
                      <p className="text-[10px] font-bold uppercase text-slate-500 flex items-center gap-1">
                        <Building2 className={`w-3 h-3 shrink-0 ${activa ? "text-[#0FA8E0]" : "text-[#1F3673]"}`} />
                        <span className="truncate">{s.sucursal}</span>
                      </p>
                      <p className="text-[10px] font-semibold text-[#0FA8E0] mt-0.5">
                        {activa ? "Filtrando esta sede" : "Click para filtrar"}
                      </p>
                    </div>
                    <span
                      className={`text-base font-black tabular-nums ml-2 ${
                        s.stock > 0 ? "text-[#1F3673]" : "text-slate-400"
                      }`}
                    >
                      {s.stock}
                    </span>
                  </button>
                );
              })}
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 p-3 text-xs flex items-center justify-between">
                <span className="font-bold text-emerald-800 flex items-center gap-1">
                  <ArrowUpCircle className="w-3.5 h-3.5 shrink-0" />
                  <span>{sucursalActiva ? "Entradas sede" : "Entradas"}</span>
                </span>
                <span className="font-black text-emerald-800 tabular-nums">+{entradasVista}</span>
              </div>
              <div className="rounded-xl border border-rose-200 bg-rose-50/60 p-3 text-xs flex items-center justify-between">
                <span className="font-bold text-rose-800 flex items-center gap-1">
                  <ArrowDownCircle className="w-3.5 h-3.5 shrink-0" />
                  <span>{sucursalActiva ? "Salidas sede" : "Salidas"}</span>
                </span>
                <span className="font-black text-rose-800 tabular-nums">-{salidasVista}</span>
              </div>
            </div>
          </div>

          {/* Kardex Completo de Movimientos */}
          <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-200 bg-slate-50 flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-bold text-[#152652] flex items-center gap-1.5">
                <History className="w-4 h-4 text-[#0FA8E0]" />
                Kardex de Movimientos ({movimientosFiltrados.length})
                {sucursalActiva && (
                  <span className="ml-1 inline-flex items-center gap-1 rounded-full bg-sky-100 px-2.5 py-0.5 text-[11px] font-bold text-[#1F3673]">
                    {sucursalActiva.sucursal} · Stock: {sucursalActiva.stock}
                  </span>
                )}
              </h3>
              <div className="flex flex-wrap gap-2">
                <select
                  value={filtroSucursal}
                  onChange={(e) => setFiltroSucursal(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold"
                >
                  <option value="">Todas las sedes</option>
                  {datos.stock_por_sucursal.map((s) => (
                    <option key={s.sucursal_id} value={String(s.sucursal_id)}>
                      {s.sucursal}
                    </option>
                  ))}
                </select>
                <select
                  value={filtroTipo}
                  onChange={(e) => setFiltroTipo(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold"
                >
                  <option value="">Todos los tipos</option>
                  <option value="COMPRA">COMPRA</option>
                  <option value="VENTA">VENTA</option>
                  <option value="TALLER">TALLER / PREP</option>
                  <option value="TRASLADO_SALIDA">TRASLADO_SALIDA</option>
                  <option value="TRASLADO_ENTRADA">TRASLADO_ENTRADA</option>
                  <option value="AJUSTE_POSITIVO">AJUSTE_POSITIVO</option>
                  <option value="AJUSTE_NEGATIVO">AJUSTE_NEGATIVO</option>
                </select>
              </div>
            </div>
            {movimientosFiltrados.length === 0 ? (
              <p className="p-6 text-center text-xs text-slate-500">
                No hay movimientos registrados con este filtro.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-2.5">Fecha</th>
                      <th className="px-4 py-2.5">Tipo</th>
                      <th className="px-4 py-2.5">Sede / Almacén</th>
                      <th className="px-4 py-2.5">Documento / Motivo</th>
                      <th className="px-4 py-2.5 text-right">Cant.</th>
                      <th className="px-4 py-2.5 text-right">
                        {sucursalActiva ? "Saldo Sede" : "Saldo Global"}
                      </th>
                      <th className="px-4 py-2.5">Responsable</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {movimientosFiltrados.map((m) => (
                      <tr key={m.id} className="hover:bg-slate-50/70">
                        <td className="px-4 py-2.5 font-mono text-[11px] text-slate-600 whitespace-nowrap">
                          {m.fecha ? m.fecha.slice(0, 16).replace("T", " ") : "—"}
                        </td>
                        <td className="px-4 py-2.5 whitespace-nowrap">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              m.cantidad > 0
                                ? "bg-emerald-100 text-emerald-800"
                                : m.cantidad < 0
                                ? "bg-rose-100 text-rose-800"
                                : "bg-slate-100 text-slate-700"
                            }`}
                          >
                            {m.tipo}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 font-semibold text-slate-700">
                          {m.sucursal}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="font-mono text-[11px] font-bold text-[#1F3673]">
                            {m.documento_ref || "—"}
                          </div>
                          <div className="text-[11px] text-slate-600">{m.motivo}</div>
                        </td>
                        <td
                          className={`px-4 py-2.5 text-right font-black tabular-nums ${
                            m.cantidad > 0 ? "text-emerald-700" : "text-rose-700"
                          }`}
                        >
                          {m.cantidad > 0 ? `+${m.cantidad}` : m.cantidad}
                        </td>
                        <td className="px-4 py-2.5 text-right font-bold text-slate-900 tabular-nums">
                          {sucursalActiva
                            ? saldoSedePorId.get(m.id) ?? m.saldo_despues
                            : m.saldo_despues}
                        </td>
                        <td className="px-4 py-2.5 text-slate-600">{m.usuario}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Compras + Instalaciones en Equipos + Dañados */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
              <div className="px-5 py-3 border-b border-slate-200 bg-slate-50 font-bold text-xs uppercase text-slate-600 flex items-center gap-1.5">
                <ShoppingBag className="w-3.5 h-3.5 text-[#1F3673]" />
                Compras Registradas ({datos.compras.length})
              </div>
              {datos.compras.length === 0 ? (
                <p className="p-5 text-xs text-slate-400 text-center">
                  Sin compras registradas para este SKU.
                </p>
              ) : (
                <div className="divide-y divide-slate-100">
                  {datos.compras.map((c, idx) => (
                    <div key={`${c.compra_id}-${idx}`} className="px-4 py-3 text-xs flex items-center justify-between gap-2">
                      <div>
                        <p className="font-mono font-bold text-[#1F3673]">
                          {c.numero_compra} · <span className="font-sans text-slate-700">{c.proveedor || "Proveedor"}</span>
                        </p>
                        <p className="text-[11px] text-slate-500">
                          {c.fecha || "—"} · Cant: <strong>{c.cantidad}</strong> ({c.estado})
                        </p>
                      </div>
                      {c.costo_unitario_usd !== undefined && (
                        <div className="text-right tabular-nums">
                          <p className="font-bold text-slate-900">{formatearUsd(c.subtotal_usd || 0)}</p>
                          <p className="text-[10px] text-slate-500">{formatearUsd(c.costo_unitario_usd)} c/u</p>
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
              <div className="px-5 py-3 border-b border-slate-200 bg-slate-50 font-bold text-xs uppercase text-slate-600 flex items-center gap-1.5">
                <Wrench className="w-3.5 h-3.5 text-[#0FA8E0]" />
                Instalado en Equipos ({datos.instalaciones.length})
              </div>
              {datos.instalaciones.length === 0 ? (
                <p className="p-5 text-xs text-slate-400 text-center">
                  Sin instalaciones registradas en laptops.
                </p>
              ) : (
                <div className="divide-y divide-slate-100 max-h-64 overflow-y-auto">
                  {datos.instalaciones.map((ins) => (
                    <div key={ins.id} className="px-4 py-2.5 text-xs flex items-center justify-between gap-2">
                      <div>
                        {ins.serial ? (
                          <button
                            type="button"
                            onClick={() => onAbrirSerial && onAbrirSerial(ins.serial!)}
                            className="font-mono font-bold text-[#1F3673] hover:underline cursor-pointer"
                          >
                            {ins.serial}
                          </button>
                        ) : (
                          <span className="font-mono text-slate-500">Equipo #{ins.equipo_id}</span>
                        )}
                        <span className="ml-2 text-slate-700">{ins.modelo}</span>
                        <p className="text-[10px] text-slate-500">
                          {ins.fecha ? ins.fecha.slice(0, 10) : "—"} · Por: {ins.instalado_por}
                        </p>
                      </div>
                      <span className="font-bold text-sky-800 shrink-0">x{ins.cantidad}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {datos.danados.length > 0 && (
            <div className="bg-white border border-rose-200 rounded-2xl overflow-hidden">
              <div className="px-5 py-3 border-b border-rose-200 bg-rose-50 font-bold text-xs uppercase text-rose-800 flex items-center gap-1.5">
                <ShieldAlert className="w-3.5 h-3.5" />
                Componentes Dañados / Garantías ({datos.danados.length})
              </div>
              <div className="divide-y divide-rose-100">
                {datos.danados.map((d) => (
                  <div key={d.id} className="px-4 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-mono font-bold text-rose-800">{d.codigo}</span>
                      {d.serial_equipo && (
                        <span className="ml-2 font-mono text-slate-600">Serial: {d.serial_equipo}</span>
                      )}
                      <p className="text-[11px] text-slate-600">{d.motivo}</p>
                    </div>
                    <div className="text-right">
                      <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-800">
                        {d.estado} · {d.ubicacion_actual}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
