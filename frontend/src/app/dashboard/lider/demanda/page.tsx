"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  ClipboardList,
  Copy,
  FileDown,
  FileSpreadsheet,
  Loader2,
  MessageCircle,
  Plus,
  RefreshCw,
} from "lucide-react";
import {
  ErrorApi,
  obtenerToken,
  solicitarApi,
  URL_BASE_API,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface DemandaItem {
  id: number;
  fecha: string | null;
  sucursal: string;
  usuario: string;
  categoria: string;
  producto_solicitado: string;
  especificaciones_o_nota: string;
  cantidad_solicitada: number;
  medio_contacto: string;
  telefono_cliente: string;
}

interface ReporteDemandaResp {
  total_solicitudes: number;
  unidades_totales: number;
  totales_por_medio: Record<string, number>;
  texto_whatsapp: string;
  items: Array<{
    ranking: number;
    producto_solicitado: string;
    categoria: string;
    veces_pedido: number;
    unidades_totales: number;
    desglose_medios: Record<string, number>;
    ultima_fecha: string | null;
    sucursales: string[];
  }>;
}

const CATEGORIAS = ["LAPTOP", "IPAD_TABLET", "COMPONENTE", "ACCESORIO", "OTRO"] as const;
const MEDIOS = [
  "WHATSAPP",
  "INSTAGRAM",
  "PASILLO_TIENDA",
  "TIKTOK",
  "FACEBOOK",
  "LLAMADA",
  "REFERIDO",
  "OTRO",
] as const;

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

export default function DemandaSinStockPage() {
  const [producto, setProducto] = useState("");
  const [categoria, setCategoria] = useState<string>("LAPTOP");
  const [medio, setMedio] = useState<string>("WHATSAPP");
  const [cantidad, setCantidad] = useState("1");
  const [nota, setNota] = useState("");
  const [telefono, setTelefono] = useState("");

  const [guardando, setGuardando] = useState(false);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [copiadoWa, setCopiadoWa] = useState(false);

  const [filtroCat, setFiltroCat] = useState("");
  const [filtroMedio, setFiltroMedio] = useState("");

  const [sugerencias, setSugerencias] = useState<string[]>([]);
  const [historial, setHistorial] = useState<DemandaItem[]>([]);
  const [reporte, setReporte] = useState<ReporteDemandaResp | null>(null);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (filtroCat) qs.set("categoria", filtroCat);
      if (filtroMedio) qs.set("medio_contacto", filtroMedio);
      const qStr = qs.toString() ? `?${qs.toString()}` : "";

      const [histResp, repResp] = await Promise.all([
        solicitarApi<{ sugerencias: string[]; items: DemandaItem[] }>(
          `/api/ventas/demanda-sin-stock${qStr}`
        ),
        solicitarApi<ReporteDemandaResp>(
          `/api/ventas/demanda-sin-stock/reporte${qStr}`
        ),
      ]);
      setSugerencias(histResp.sugerencias || []);
      setHistorial(histResp.items || []);
      setReporte(repResp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el módulo de demanda sin stock."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroCat, filtroMedio]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const registrar = async (e: React.FormEvent) => {
    e.preventDefault();
    if (producto.trim().length < 2) {
      setError("Escribe el producto o modelo solicitado.");
      return;
    }
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/ventas/demanda-sin-stock", {
        method: "POST",
        body: JSON.stringify({
          categoria,
          producto_solicitado: producto.trim(),
          especificaciones_o_nota: nota.trim(),
          cantidad_solicitada: Math.max(1, Number(cantidad) || 1),
          medio_contacto: medio,
          telefono_cliente: telefono.trim(),
        }),
      });
      setExito(`Registrado: "${producto.trim()}" (${medio}).`);
      setProducto("");
      setNota("");
      setTelefono("");
      setCantidad("1");
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar la solicitud."
      );
    } finally {
      setGuardando(false);
    }
  };

  const maxVeces = Math.max(1, ...(reporte?.items.map((i) => i.veces_pedido) || [1]));

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1400px] mx-auto">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-black text-[#152652] flex items-center gap-2">
            <ClipboardList className="h-6 w-6 text-[#1F3673]" />
            Demanda Insatisfecha (Productos Más Pedidos sin Stock)
          </h1>
          <p className="text-xs text-slate-500">
            Registro ágil para todo el equipo comercial. Alimenta el reporte de compras futuras ordenado por demanda real.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void cargarTodo()}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${cargando ? "animate-spin" : ""}`} />
          Actualizar
        </button>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}
      {exito && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-700 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4" />
          <span>{exito}</span>
        </div>
      )}

      {/* Formulario rápido de 10 segundos */}
      <form
        onSubmit={(e) => void registrar(e)}
        className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4 shadow-xs"
      >
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-black uppercase text-[#152652]">
            Registrar Pedido sin Stock (10 segundos)
          </h2>
          <span className="text-[11px] text-slate-400">
            Usa las sugerencias para agrupar modelos iguales
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-12 gap-3">
          <div className="sm:col-span-5">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Producto / Modelo Solicitado *
            </label>
            <input
              type="text"
              list="sugerencias-demanda"
              required
              value={producto}
              onChange={(e) => setProducto(e.target.value)}
              placeholder="Ej. Lenovo ThinkPad T14 i5 16GB"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold"
            />
            <datalist id="sugerencias-demanda">
              {sugerencias.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </div>
          <div className="sm:col-span-2">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Categoría
            </label>
            <select
              value={categoria}
              onChange={(e) => setCategoria(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
            >
              {CATEGORIAS.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-3">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Medio de Contacto
            </label>
            <select
              value={medio}
              onChange={(e) => setMedio(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-bold text-[#1F3673]"
            >
              {MEDIOS.map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-2">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Cantidad
            </label>
            <input
              type="number"
              min={1}
              value={cantidad}
              onChange={(e) => setCantidad(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
            />
          </div>
          <div className="sm:col-span-6">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Especificaciones / Presupuesto (opcional)
            </label>
            <input
              type="text"
              value={nota}
              onChange={(e) => setNota(e.target.value)}
              placeholder="Ej. Busca 16GB RAM / 512GB SSD, presupuesto ~$350"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
            />
          </div>
          <div className="sm:col-span-3">
            <label className="block text-[11px] font-bold uppercase text-slate-500 mb-1">
              Teléfono Cliente (opcional)
            </label>
            <input
              type="text"
              value={telefono}
              onChange={(e) => setTelefono(e.target.value)}
              placeholder="0414-XXXXXXX (para avisarle)"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
            />
          </div>
          <div className="sm:col-span-3 flex items-end">
            <button
              type="submit"
              disabled={guardando}
              className="w-full inline-flex items-center justify-center gap-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white px-4 py-2 text-xs font-bold cursor-pointer disabled:opacity-60"
            >
              {guardando ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
              Anotar Pedido
            </button>
          </div>
        </div>
      </form>

      {/* Reporte de Compras Futuras */}
      {reporte && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="px-5 py-3.5 bg-[#EDF3FA] border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-xs font-black uppercase text-[#152652]">
                Reporte de Compras Futuras ({reporte.total_solicitudes} solicitudes · {reporte.unidades_totales} unidades)
              </h2>
              <div className="flex flex-wrap gap-1.5 mt-1">
                {Object.entries(reporte.totales_por_medio).map(([m, c]) => (
                  <span
                    key={m}
                    className="rounded-full bg-white border border-[#1F3673]/20 text-[#1F3673] px-2 py-0.5 text-[10px] font-bold"
                  >
                    {m}: {c}
                  </span>
                ))}
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={filtroCat}
                onChange={(e) => setFiltroCat(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
              >
                <option value="">Todas categorías</option>
                {CATEGORIAS.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <select
                value={filtroMedio}
                onChange={(e) => setFiltroMedio(e.target.value)}
                className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
              >
                <option value="">Todos medios</option>
                {MEDIOS.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={async () => {
                  await navigator.clipboard.writeText(reporte.texto_whatsapp);
                  setCopiadoWa(true);
                  setTimeout(() => setCopiadoWa(false), 2500);
                }}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white px-3 py-1.5 text-xs font-bold cursor-pointer"
              >
                {copiadoWa ? <CheckCircle2 className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copiadoWa ? "Copiado" : "WhatsApp"}
              </button>
              <button
                type="button"
                onClick={() =>
                  window.open(
                    `https://wa.me/?text=${encodeURIComponent(reporte.texto_whatsapp)}`,
                    "_blank",
                    "noopener,noreferrer"
                  )
                }
                className="inline-flex items-center gap-1 rounded-lg border border-emerald-600 text-emerald-700 px-2.5 py-1.5 text-xs font-bold cursor-pointer"
              >
                <MessageCircle className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() =>
                  void descargarBinario(
                    "/api/ventas/demanda-sin-stock/reporte/pdf",
                    "Demanda_Sin_Stock_MegaLaptop.pdf"
                  )
                }
                className="inline-flex items-center gap-1 rounded-lg bg-[#1F3673] text-white px-3 py-1.5 text-xs font-bold cursor-pointer"
              >
                <FileDown className="h-3.5 w-3.5" />
                PDF
              </button>
              <button
                type="button"
                onClick={() =>
                  void descargarBinario(
                    "/api/ventas/demanda-sin-stock/reporte/excel",
                    "Demanda_Sin_Stock_MegaLaptop.xlsx"
                  )
                }
                className="inline-flex items-center gap-1 rounded-lg border border-[#1F3673]/30 bg-white text-[#1F3673] px-3 py-1.5 text-xs font-bold cursor-pointer"
              >
                <FileSpreadsheet className="h-3.5 w-3.5" />
                Excel
              </button>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">#</th>
                  <th className="px-4 py-2.5">Producto Solicitado</th>
                  <th className="px-4 py-2.5">Cat.</th>
                  <th className="px-4 py-2.5">Demanda</th>
                  <th className="px-4 py-2.5 text-right">Unidades</th>
                  <th className="px-4 py-2.5">Desglose por Medio</th>
                  <th className="px-4 py-2.5">Última Vez</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {reporte.items.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-6 text-center text-slate-400">
                      Aún no hay productos sin stock registrados.
                    </td>
                  </tr>
                ) : (
                  reporte.items.map((it) => (
                    <tr key={`${it.ranking}-${it.producto_solicitado}`}>
                      <td className="px-4 py-2.5 font-black text-[#1F3673]">#{it.ranking}</td>
                      <td className="px-4 py-2.5 font-bold text-[#152652]">{it.producto_solicitado}</td>
                      <td className="px-4 py-2.5 text-slate-500">{it.categoria}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <div className="w-24 h-2 rounded-full bg-slate-100 overflow-hidden">
                            <div
                              className="h-full bg-[#1F3673]"
                              style={{ width: `${Math.round((it.veces_pedido / maxVeces) * 100)}%` }}
                            />
                          </div>
                          <span className="font-black text-[#152652]">{it.veces_pedido} veces</span>
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-right font-bold">{it.unidades_totales}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap gap-1">
                          {Object.entries(it.desglose_medios).map(([m, c]) => (
                            <span
                              key={m}
                              className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold"
                            >
                              {m}: {c}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 font-mono text-[11px] text-slate-500">
                        {(it.ultima_fecha || "").slice(0, 10)}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Historial detallado */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        <div className="px-5 py-3 bg-slate-50 border-b border-slate-200">
          <h2 className="text-xs font-black uppercase text-[#152652]">
            Historial Reciente de Solicitudes ({historial.length})
          </h2>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
              <tr>
                <th className="px-4 py-2.5">Fecha</th>
                <th className="px-4 py-2.5">Sede / Asesor</th>
                <th className="px-4 py-2.5">Producto</th>
                <th className="px-4 py-2.5">Medio</th>
                <th className="px-4 py-2.5 text-right">Cant.</th>
                <th className="px-4 py-2.5">Nota / Teléfono</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {historial.slice(0, 50).map((d) => (
                <tr key={d.id}>
                  <td className="px-4 py-2 font-mono text-[11px] text-slate-500">
                    {(d.fecha || "").slice(0, 10)}
                  </td>
                  <td className="px-4 py-2">
                    <div className="font-semibold text-slate-700">{d.usuario}</div>
                    <div className="text-[10px] text-slate-500">{d.sucursal}</div>
                  </td>
                  <td className="px-4 py-2 font-bold text-[#152652]">{d.producto_solicitado}</td>
                  <td className="px-4 py-2">
                    <span className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold">
                      {d.medio_contacto}
                    </span>
                  </td>
                  <td className="px-4 py-2 text-right font-bold">{d.cantidad_solicitada}</td>
                  <td className="px-4 py-2 text-slate-600">
                    <div>{d.especificaciones_o_nota || "—"}</div>
                    {d.telefono_cliente && (
                      <div className="text-[10px] font-mono text-emerald-700">Tel: {d.telefono_cliente}</div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
