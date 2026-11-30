"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ClipboardCopy,
  Download,
  Layers,
  List,
  Loader2,
  RefreshCw,
  Search,
  ShoppingCart,
  Wrench,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, obtenerToken, solicitarApi } from "@/servicios/api";

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

interface RequisicionItem {
  id: number;
  codigo: string;
  equipo_id: number;
  serial_equipo: string;
  marca_modelo: string;
  repuesto_solicitado: string;
  prioridad: "ALTA" | "MEDIA" | "BAJA" | string;
  observaciones_tecnico: string;
  tecnico_nombre: string;
  sucursal_id: number | null;
  sucursal: string;
  estado: "PENDIENTE" | "EN_COMPRA" | "RECIBIDO" | "INSTALADO" | "CANCELADO" | string;
  compra_id: number | null;
  fecha_solicitud: string | null;
  fecha_actualizacion: string | null;
}

interface GrupoRepuesto {
  repuesto: string;
  cantidad: number;
  prioridad_maxima: string;
  seriales: string[];
  codigos: string[];
  estados: string[];
}

interface RespuestaRequisiciones {
  resumen: {
    total: number;
    pendientes: number;
    en_compra: number;
    recibidos: number;
    instalados: number;
    alta_prioridad: number;
  };
  items: RequisicionItem[];
  agrupado_por_repuesto: GrupoRepuesto[];
}

function clasePrioridad(prioridad: string): string {
  switch (prioridad) {
    case "ALTA":
      return "bg-red-100 text-red-800 border-red-200";
    case "MEDIA":
      return "bg-amber-100 text-amber-800 border-amber-200";
    default:
      return "bg-slate-100 text-slate-700 border-slate-200";
  }
}

function claseEstado(estado: string): string {
  switch (estado) {
    case "PENDIENTE":
      return "bg-rose-100 text-rose-800";
    case "EN_COMPRA":
      return "bg-sky-100 text-sky-800";
    case "RECIBIDO":
      return "bg-emerald-100 text-emerald-800";
    case "INSTALADO":
      return "bg-indigo-100 text-indigo-800";
    case "CANCELADO":
      return "bg-slate-200 text-slate-600";
    default:
      return "bg-slate-100 text-slate-700";
  }
}

export default function PanelRequisicionesRepuestos() {
  const { usuario } = usarSesion();
  const puedeGestionar =
    usuario?.rol === "DIRECCION" ||
    usuario?.rol === "ADMINISTRACION" ||
    usuario?.rol === "LOGISTICA";

  const [vista, setVista] = useState<"SERIAL" | "AGRUPADA">("SERIAL");
  const [filtroEstado, setFiltroEstado] = useState("");
  const [filtroPrioridad, setFiltroPrioridad] = useState("");
  const [busqueda, setBusqueda] = useState("");

  const [datos, setDatos] = useState<RespuestaRequisiciones | null>(null);
  const [cargando, setCargando] = useState(true);
  const [actualizandoId, setActualizandoId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (filtroEstado) params.set("estado", filtroEstado);
      if (filtroPrioridad) params.set("prioridad", filtroPrioridad);
      if (busqueda.trim()) params.set("q", busqueda.trim());
      const qs = params.toString();
      const resp = await solicitarApi<RespuestaRequisiciones>(
        `/api/compras/requisiciones-repuestos${qs ? `?${qs}` : ""}`
      );
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las requisiciones de repuestos."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, filtroPrioridad, busqueda]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const cambiarEstado = async (
    reqId: number,
    nuevoEstado: "EN_COMPRA" | "RECIBIDO" | "INSTALADO" | "CANCELADO"
  ) => {
    setActualizandoId(reqId);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<
        RequisicionItem & { alerta_generada?: string }
      >(`/api/compras/requisiciones-repuestos/${reqId}/estado`, {
        method: "PATCH",
        body: JSON.stringify({ estado: nuevoEstado }),
      });
      setExito(
        resp.alerta_generada ||
          `Requisición ${resp.codigo} (${resp.serial_equipo}) actualizada a ${resp.estado}.`
      );
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar el estado de la requisición."
      );
    } finally {
      setActualizandoId(null);
    }
  };

  const exportarExcel = async () => {
    try {
      const token = obtenerToken();
      const qs = filtroEstado ? `?estado=${encodeURIComponent(filtroEstado)}` : "?estado=";
      const resp = await fetch(
        `${URL_BASE_API}/api/compras/requisiciones-repuestos/exportar-excel${qs}`,
        {
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        }
      );
      if (!resp.ok) throw new Error("Error descargando Excel de requisiciones.");
      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "MegaLaptop_Requisiciones_Repuestos.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo exportar la lista de compras."
      );
    }
  };

  const copiarWhatsApp = async () => {
    if (!datos || datos.agrupado_por_repuesto.length === 0) return;
    const lineas = [
      "*MEGALAPTOP C.A. — LISTA DE COMPRA DE REPUESTOS*",
      ...datos.agrupado_por_repuesto.map(
        (g) =>
          `• *${g.cantidad}x ${g.repuesto}* [${g.prioridad_maxima}] — Seriales: ${g.seriales.join(", ")}`
      ),
    ];
    try {
      await navigator.clipboard.writeText(lineas.join("\n"));
      setExito("Lista agrupada copiada al portapapeles para enviar por WhatsApp.");
    } catch {
      setError("No se pudo copiar al portapapeles.");
    }
  };

  return (
    <div className="space-y-5">
      {/* KPIs */}
      {datos && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-6">
          <div className="rounded-2xl border border-slate-200 bg-white p-3.5">
            <div className="text-[11px] font-semibold uppercase text-slate-500">
              Total
            </div>
            <div className="mt-1 text-xl font-bold text-[#1F3673]">
              {datos.resumen.total}
            </div>
          </div>
          <div className="rounded-2xl border border-rose-200 bg-rose-50/70 p-3.5">
            <div className="text-[11px] font-semibold uppercase text-rose-700">
              Pendientes
            </div>
            <div className="mt-1 text-xl font-bold text-rose-800">
              {datos.resumen.pendientes}
            </div>
          </div>
          <div className="rounded-2xl border border-sky-200 bg-sky-50/70 p-3.5">
            <div className="text-[11px] font-semibold uppercase text-sky-700">
              En Compra
            </div>
            <div className="mt-1 text-xl font-bold text-sky-900">
              {datos.resumen.en_compra}
            </div>
          </div>
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-3.5">
            <div className="text-[11px] font-semibold uppercase text-emerald-700">
              Recibidos
            </div>
            <div className="mt-1 text-xl font-bold text-emerald-800">
              {datos.resumen.recibidos}
            </div>
          </div>
          <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 p-3.5">
            <div className="text-[11px] font-semibold uppercase text-indigo-700">
              Instalados
            </div>
            <div className="mt-1 text-xl font-bold text-indigo-800">
              {datos.resumen.instalados}
            </div>
          </div>
          <div className="rounded-2xl border border-red-200 bg-red-50/70 p-3.5">
            <div className="text-[11px] font-semibold uppercase text-red-700">
              Prioridad ALTA
            </div>
            <div className="mt-1 text-xl font-bold text-red-800">
              {datos.resumen.alta_prioridad}
            </div>
          </div>
        </div>
      )}

      {/* Barra de controles */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center gap-2">
          {/* Toggle Vista */}
          <div className="inline-flex rounded-xl border border-slate-200 bg-slate-100 p-1">
            <button
              type="button"
              onClick={() => setVista("SERIAL")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                vista === "SERIAL"
                  ? "bg-[#1F3673] text-white shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <List className="h-3.5 w-3.5" />
              Vista por Serial
            </button>
            <button
              type="button"
              onClick={() => setVista("AGRUPADA")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-bold transition ${
                vista === "AGRUPADA"
                  ? "bg-[#1F3673] text-white shadow-xs"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Layers className="h-3.5 w-3.5" />
              Vista Agrupada para Comprar
            </button>
          </div>

          <div className="relative">
            <Search className="absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar serial, repuesto o código..."
              className="w-56 rounded-xl border border-slate-300 py-1.5 pl-8 pr-3 text-xs"
            />
          </div>

          <select
            value={filtroEstado}
            onChange={(e) => setFiltroEstado(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Todos los estados</option>
            <option value="PENDIENTE">Pendiente</option>
            <option value="EN_COMPRA">En Compra</option>
            <option value="RECIBIDO">Recibido</option>
            <option value="INSTALADO">Instalado</option>
            <option value="CANCELADO">Cancelado</option>
          </select>

          <select
            value={filtroPrioridad}
            onChange={(e) => setFiltroPrioridad(e.target.value)}
            className="rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Todas las prioridades</option>
            <option value="ALTA">ALTA</option>
            <option value="MEDIA">MEDIA</option>
            <option value="BAJA">BAJA</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void copiarWhatsApp()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
          >
            <ClipboardCopy className="h-3.5 w-3.5" />
            Copiar para WhatsApp
          </button>
          <button
            type="button"
            onClick={() => void exportarExcel()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5 text-[#1F3673]" />
            Exportar Excel (.xlsx)
          </button>
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100"
            title="Refrescar"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Contenido según vista */}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        {cargando ? (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" /> Cargando requisiciones...
          </div>
        ) : !datos || datos.items.length === 0 ? (
          <div className="py-12 text-center text-sm text-slate-500">
            No hay requisiciones de repuestos registradas con los filtros actuales.
          </div>
        ) : vista === "SERIAL" ? (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left font-bold uppercase tracking-wider text-slate-600">
                <tr>
                  <th className="px-4 py-3">Código / Serial</th>
                  <th className="px-4 py-3">Marca / Modelo</th>
                  <th className="px-4 py-3">Repuesto Solicitado</th>
                  <th className="px-4 py-3">Prioridad</th>
                  <th className="px-4 py-3">Observaciones Técnico</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.items.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3">
                      <div className="font-mono text-[11px] font-bold text-[#0FA8E0]">
                        {r.codigo}
                      </div>
                      <div className="font-mono font-bold text-[#1F3673]">
                        {r.serial_equipo}
                      </div>
                      {r.tecnico_nombre && (
                        <div className="text-[10px] text-slate-400">
                          Téc: {r.tecnico_nombre}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-slate-700">
                      <div className="font-medium">{r.marca_modelo || "—"}</div>
                      {r.sucursal && (
                        <div className="text-[10px] text-slate-400">
                          {r.sucursal}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 font-semibold text-slate-900">
                      {r.repuesto_solicitado}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${clasePrioridad(
                          r.prioridad
                        )}`}
                      >
                        {r.prioridad}
                      </span>
                    </td>
                    <td className="max-w-[220px] px-4 py-3 text-slate-600">
                      {r.observaciones_tecnico || "—"}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full px-2.5 py-0.5 text-[11px] font-bold ${claseEstado(
                          r.estado
                        )}`}
                      >
                        {r.estado}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      {!puedeGestionar ? (
                        <span className="text-[11px] text-slate-400">
                          Solo seguimiento
                        </span>
                      ) : (
                        <div className="inline-flex flex-wrap justify-end gap-1.5">
                          {r.estado === "PENDIENTE" && (
                            <button
                              type="button"
                              disabled={actualizandoId === r.id}
                              onClick={() => void cambiarEstado(r.id, "EN_COMPRA")}
                              className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-sky-700 disabled:opacity-50"
                            >
                              <ShoppingCart className="h-3 w-3" />
                              En Compra
                            </button>
                          )}
                          {(r.estado === "PENDIENTE" ||
                            r.estado === "EN_COMPRA") && (
                            <button
                              type="button"
                              disabled={actualizandoId === r.id}
                              onClick={() => void cambiarEstado(r.id, "RECIBIDO")}
                              className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50"
                            >
                              <CheckCircle2 className="h-3 w-3" />
                              Recibido
                            </button>
                          )}
                          {r.estado === "RECIBIDO" && (
                            <button
                              type="button"
                              disabled={actualizandoId === r.id}
                              onClick={() => void cambiarEstado(r.id, "INSTALADO")}
                              className="inline-flex items-center gap-1 rounded-lg bg-[#1F3673] px-2.5 py-1 text-[11px] font-bold text-white hover:bg-[#152652] disabled:opacity-50"
                            >
                              <Wrench className="h-3 w-3" />
                              Instalado
                            </button>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-xs">
              <thead className="bg-slate-50 text-left font-bold uppercase tracking-wider text-slate-600">
                <tr>
                  <th className="px-4 py-3">Repuesto a Comprar</th>
                  <th className="px-4 py-3 text-center">Cantidad</th>
                  <th className="px-4 py-3">Prioridad Máxima</th>
                  <th className="px-4 py-3">Seriales Asociados</th>
                  <th className="px-4 py-3">Códigos</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.agrupado_por_repuesto.map((g) => (
                  <tr key={g.repuesto} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-bold text-[#1F3673]">
                      {g.repuesto}
                    </td>
                    <td className="px-4 py-3 text-center">
                      <span className="inline-flex rounded-full bg-[#1F3673] px-2.5 py-0.5 text-xs font-bold text-white">
                        {g.cantidad}x
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${clasePrioridad(
                          g.prioridad_maxima
                        )}`}
                      >
                        {g.prioridad_maxima}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-slate-700">
                      {g.seriales.join(", ")}
                    </td>
                    <td className="px-4 py-3 font-mono text-[11px] text-slate-500">
                      {g.codigos.join(", ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
