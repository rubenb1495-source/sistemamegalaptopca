"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  DollarSign,
  ExternalLink,
  RefreshCw,
  Search,
  UserCheck,
  Wrench,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import type { PreparacionesRealizadasRespuesta } from "@/tipos/taller";

interface Props {
  esTecnico: boolean;
}

function primerDiaMesIso(): string {
  const hoy = new Date();
  const y = hoy.getFullYear();
  const m = String(hoy.getMonth() + 1).padStart(2, "0");
  return `${y}-${m}-01`;
}

function hoyIso(): string {
  const hoy = new Date();
  const y = hoy.getFullYear();
  const m = String(hoy.getMonth() + 1).padStart(2, "0");
  const d = String(hoy.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export default function PanelPreparacionesRealizadas({ esTecnico }: Props) {
  const [datos, setDatos] = useState<PreparacionesRealizadasRespuesta | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [tecnicoId, setTecnicoId] = useState<string>("");
  const [desde, setDesde] = useState<string>(primerDiaMesIso());
  const [hasta, setHasta] = useState<string>(hoyIso());
  const [busqueda, setBusqueda] = useState<string>("");

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (!esTecnico && tecnicoId) qs.set("tecnico_id", tecnicoId);
      if (desde) qs.set("desde", desde);
      if (hasta) qs.set("hasta", hasta);
      if (busqueda.trim()) qs.set("busqueda", busqueda.trim());
      const resp = await solicitarApi<PreparacionesRealizadasRespuesta>(
        `/api/taller/preparaciones/realizadas?${qs.toString()}`
      );
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el detalle de preparaciones realizadas."
      );
    } finally {
      setCargando(false);
    }
  }, [esTecnico, tecnicoId, desde, hasta, busqueda]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  return (
    <div className="space-y-4">
      {/* Filtros */}
      <div className="grid grid-cols-1 gap-3 rounded-2xl border border-slate-200 bg-white p-4 md:grid-cols-12">
        <div className="relative md:col-span-4">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            placeholder="Buscar serial, modelo, técnico o nota..."
            className="w-full rounded-xl border border-slate-300 py-2 pl-9 pr-3 text-sm"
          />
        </div>

        {!esTecnico && (
          <div className="md:col-span-3">
            <select
              value={tecnicoId}
              onChange={(e) => setTecnicoId(e.target.value)}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">Todos los técnicos</option>
              {(datos?.tecnicos_disponibles ?? []).map((t) => (
                <option key={t.id} value={String(t.id)}>
                  {t.nombre}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className={esTecnico ? "md:col-span-3" : "md:col-span-2"}>
          <input
            type="date"
            value={desde}
            onChange={(e) => setDesde(e.target.value)}
            className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
            title="Desde"
          />
        </div>
        <div className={esTecnico ? "md:col-span-3" : "md:col-span-2"}>
          <input
            type="date"
            value={hasta}
            onChange={(e) => setHasta(e.target.value)}
            className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm"
            title="Hasta"
          />
        </div>
        <div className={esTecnico ? "md:col-span-2 flex justify-end" : "md:col-span-1 flex justify-end"}>
          <button
            type="button"
            onClick={() => void cargar()}
            disabled={cargando}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#1F3673] px-3 py-2 text-xs font-bold text-white hover:bg-[#152652] disabled:opacity-60"
            title="Actualizar"
          >
            <RefreshCw className={`h-4 w-4 ${cargando ? "animate-spin" : ""}`} />
            {esTecnico ? "Actualizar" : ""}
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* KPIs */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-500">
              Equipos Preparados
            </span>
            <Wrench className="h-4 w-4 text-[#1F3673]" />
          </div>
          <p className="mt-1 text-2xl font-black text-slate-900 tabular-nums">
            {datos?.total_preparaciones ?? 0}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-500">
              Total Comisiones ($1/eq)
            </span>
            <DollarSign className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="mt-1 text-2xl font-black text-emerald-700 tabular-nums">
            {formatearUsd(datos?.total_pago_usd ?? 0)}
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold uppercase text-slate-500">
              Con Componentes Instalados
            </span>
            <Cpu className="h-4 w-4 text-[#0FA8E0]" />
          </div>
          <p className="mt-1 text-2xl font-black text-[#1F3673] tabular-nums">
            {datos?.con_componentes ?? 0}
          </p>
        </div>
      </div>

      {/* Resumen por técnico */}
      {!esTecnico && (datos?.por_tecnico?.length ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3">
          <span className="inline-flex items-center gap-1 text-xs font-bold text-slate-600">
            <UserCheck className="h-3.5 w-3.5 text-[#1F3673]" />
            Por técnico:
          </span>
          {datos!.por_tecnico.map((rt) => (
            <button
              key={rt.tecnico_id}
              type="button"
              onClick={() =>
                setTecnicoId((prev) =>
                  prev === String(rt.tecnico_id) ? "" : String(rt.tecnico_id)
                )
              }
              className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                tecnicoId === String(rt.tecnico_id)
                  ? "bg-[#1F3673] text-white"
                  : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
              }`}
            >
              {rt.tecnico_nombre}: <strong>{rt.cantidad}</strong> ({formatearUsd(rt.total_pago_usd)})
            </button>
          ))}
        </div>
      )}

      {/* Tabla detallada */}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
          <h2 className="text-sm font-bold text-slate-800">
            Detalle de Preparaciones Realizadas ({datos?.elementos.length ?? 0})
          </h2>
          <Link
            href="/dashboard/taller/mi-resumen"
            className="inline-flex items-center gap-1 text-xs font-semibold text-[#1F3673] hover:underline"
          >
            Ver Resumen Mensual Técnico
            <ExternalLink className="h-3.5 w-3.5" />
          </Link>
        </div>

        {cargando ? (
          <div className="p-8 text-center text-sm text-slate-500">
            Cargando historial de preparaciones...
          </div>
        ) : !datos || datos.elementos.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No se encontraron preparaciones registradas en el período seleccionado.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Fecha</th>
                  <th className="px-4 py-3">Técnico</th>
                  <th className="px-4 py-3">Serial</th>
                  <th className="px-4 py-3">Equipo / Especificaciones</th>
                  <th className="px-4 py-3">Componentes Instalados</th>
                  <th className="px-4 py-3">Resultado</th>
                  <th className="px-4 py-3">Nota</th>
                  <th className="px-4 py-3 text-right">Comisión</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.elementos.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50/70">
                    <td className="whitespace-nowrap px-4 py-3 font-medium text-slate-700">
                      {p.fecha}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 font-semibold text-slate-800">
                      {p.tecnico_nombre}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      {p.serial ? (
                        <Link
                          href={`/dashboard/logistica/trazabilidad?serial=${encodeURIComponent(p.serial)}`}
                          className="font-mono font-bold text-[#1F3673] hover:underline"
                          title="Ver trazabilidad completa del serial"
                        >
                          {p.serial}
                        </Link>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-semibold text-slate-900">
                        {p.modelo || "Sin modelo"}
                      </div>
                      {p.configuracion && (
                        <div className="max-w-xs truncate text-[11px] text-slate-500" title={p.configuracion}>
                          {p.configuracion}
                        </div>
                      )}
                      {p.ubicacion && (
                        <div className="text-[11px] text-slate-400">
                          Sede: {p.ubicacion}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {p.componentes.length === 0 ? (
                        <span className="text-slate-400">Sin componentes</span>
                      ) : (
                        <div className="flex flex-wrap gap-1">
                          {p.componentes.map((c, idx) => (
                            <span
                              key={`${p.id}-${c.articulo_id}-${idx}`}
                              className="inline-flex items-center rounded-md bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-800 ring-1 ring-sky-200"
                            >
                              {c.cantidad}x {c.nombre}
                            </span>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                          p.resultado === "LISTO"
                            ? "bg-emerald-100 text-emerald-800"
                            : p.resultado === "HOSPITAL"
                              ? "bg-rose-100 text-rose-800"
                              : "bg-slate-200 text-slate-700"
                        }`}
                      >
                        {p.resultado === "LISTO" && <CheckCircle2 className="h-3 w-3" />}
                        {p.resultado}
                      </span>
                    </td>
                    <td className="max-w-[200px] truncate px-4 py-3 text-slate-600" title={p.nota}>
                      {p.nota || "—"}
                    </td>
                    <td className="whitespace-nowrap px-4 py-3 text-right font-bold text-emerald-700 tabular-nums">
                      {formatearUsd(p.pago_tecnico_usd)}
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
