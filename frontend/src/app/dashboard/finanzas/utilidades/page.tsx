"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  Loader2,
  PieChart,
  Plus,
  Users,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  esRolAdministrativo,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface SocioItem {
  id: number;
  nombre: string;
  porcentaje_participacion: number;
  activo: boolean;
}

interface SimulacionUtilidad {
  periodo_mes: string;
  utilidad_neta_mes_usd: number;
  monto_a_distribuir_usd: number;
  porcentaje_total_socios: number;
  distribucion: {
    socio_id: number;
    socio_nombre: string;
    porcentaje_participacion: number;
    monto_usd: number;
  }[];
}

interface RepartoItem {
  id: number;
  periodo_mes: string;
  utilidad_neta_base_usd: number;
  monto_distribuido_usd: number;
  fecha_pago: string;
  instrumento: string;
  notas: string;
  detalles: {
    id: number;
    socio_nombre: string;
    porcentaje_aplicado: number;
    monto_usd: number;
    referencia: string;
  }[];
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function PaginaRepartoUtilidades() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;

  const mesActual = new Date().toISOString().slice(0, 7);
  const [socios, setSocios] = useState<SocioItem[]>([]);
  const [repartos, setRepartos] = useState<RepartoItem[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);
  const [sim, setSim] = useState<SimulacionUtilidad | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Form Socio
  const [nombreSocio, setNombreSocio] = useState("");
  const [pctSocio, setPctSocio] = useState("");
  const [guardandoSocio, setGuardandoSocio] = useState(false);

  // Form Reparto
  const [periodoMes, setPeriodoMes] = useState(mesActual);
  const [montoDistribuir, setMontoDistribuir] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [notasReparto, setNotasReparto] = useState("");
  const [registrandoReparto, setRegistrandoReparto] = useState(false);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [rSoc, rRep, rInst, rSim] = await Promise.all([
        solicitarApi<SocioItem[]>("/api/contabilidad/socios"),
        solicitarApi<RepartoItem[]>("/api/contabilidad/utilidades/repartos"),
        solicitarApi<InstrumentoSimple[]>("/api/finanzas/instrumentos?solo_liquidos=true"),
        solicitarApi<SimulacionUtilidad>(
          `/api/contabilidad/utilidades/simular?periodo_mes=${periodoMes}`
        ),
      ]);
      setSocios(rSoc);
      setRepartos(rRep);
      setInstrumentos(rInst);
      setSim(rSim);
      if (rInst.length > 0 && !instrumentoId) {
        setInstrumentoId(String(rInst[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el módulo de Utilidades y Socios."
      );
    } finally {
      setCargando(false);
    }
  }, [periodoMes, instrumentoId]);

  useEffect(() => {
    void cargarTodo();
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const crearSocio = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!nombreSocio.trim() || Number(pctSocio) <= 0) return;
    setGuardandoSocio(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/contabilidad/socios", {
        method: "POST",
        body: JSON.stringify({
          nombre: nombreSocio.trim(),
          porcentaje_participacion: Number(pctSocio),
          activo: true,
        }),
      });
      setNombreSocio("");
      setPctSocio("");
      setExito("Socio registrado correctamente.");
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo registrar el socio."
      );
    } finally {
      setGuardandoSocio(false);
    }
  };

  const registrarReparto = async (e: React.FormEvent) => {
    e.preventDefault();
    const monto = Number(montoDistribuir || sim?.utilidad_neta_mes_usd || 0);
    if (monto <= 0 || !instrumentoId) {
      setError("Indica un monto a distribuir mayor a 0 y el instrumento de salida.");
      return;
    }
    setRegistrandoReparto(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/contabilidad/utilidades/repartos", {
        method: "POST",
        body: JSON.stringify({
          periodo_mes: periodoMes,
          monto_distribuido_usd: monto,
          instrumento_id: Number(instrumentoId),
          notas: notasReparto.trim(),
        }),
      });
      setMontoDistribuir("");
      setNotasReparto("");
      setExito("Reparto de utilidades registrado y contabilizado automáticamente.");
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el reparto de utilidades."
      );
    } finally {
      setRegistrandoReparto(false);
    }
  };

  const descargarActaPdf = async (repartoId: number, periodo: string) => {
    const token = obtenerToken();
    const res = await fetch(
      `${URL_BASE_API}/api/contabilidad/utilidades/repartos/${repartoId}/pdf`,
      { headers: token ? { Authorization: `Bearer ${token}` } : {} }
    );
    if (!res.ok) return;
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    window.open(url, "_blank", "noopener,noreferrer");
    setTimeout(() => window.URL.revokeObjectURL(url), 60000);
    void periodo;
  };

  const totalPct = socios
    .filter((s) => s.activo)
    .reduce((acc, s) => acc + s.porcentaje_participacion, 0);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-black text-[#152652] flex items-center gap-2">
            <PieChart className="w-5 h-5 text-[#0FA8E0]" />
            Socios y Reparto de Utilidades
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Gestiona la participación accionaria, simula dividendos por período, contabiliza el egreso y descarga el Acta PDF.
          </p>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {cargando ? (
        <div className="py-12 flex items-center justify-center gap-2 text-xs text-slate-500">
          <Loader2 className="w-4 h-4 animate-spin text-[#1F3673]" />
          Cargando socios y utilidades...
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Panel Socios */}
          <div className="lg:col-span-5 rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-black text-[#152652] flex items-center gap-1.5">
                <Users className="w-4 h-4 text-[#1F3673]" />
                Socios Activos ({totalPct.toFixed(1)}% / 100%)
              </h2>
            </div>

            {esAdmin && (
              <form onSubmit={crearSocio} className="grid grid-cols-12 gap-2">
                <input
                  type="text"
                  required
                  value={nombreSocio}
                  onChange={(e) => setNombreSocio(e.target.value)}
                  placeholder="Nombre del socio"
                  className="col-span-7 px-3 py-2 rounded-xl border border-slate-300 text-xs"
                />
                <input
                  type="number"
                  step="0.01"
                  min="0.01"
                  max="100"
                  required
                  value={pctSocio}
                  onChange={(e) => setPctSocio(e.target.value)}
                  placeholder="%"
                  className="col-span-3 px-2.5 py-2 rounded-xl border border-slate-300 text-xs font-bold"
                />
                <button
                  type="submit"
                  disabled={guardandoSocio}
                  className="col-span-2 inline-flex items-center justify-center rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold text-xs cursor-pointer"
                >
                  <Plus className="w-4 h-4" />
                </button>
              </form>
            )}

            <div className="divide-y divide-slate-100 rounded-xl border border-slate-200">
              {socios.length === 0 ? (
                <p className="p-4 text-center text-xs text-slate-500">
                  No hay socios registrados aún.
                </p>
              ) : (
                socios.map((s) => (
                  <div
                    key={s.id}
                    className="px-3.5 py-2.5 flex items-center justify-between text-xs"
                  >
                    <span className="font-bold text-slate-800">{s.nombre}</span>
                    <span className="px-2 py-0.5 rounded-full bg-[#EDF3FA] text-[#1F3673] font-black">
                      {s.porcentaje_participacion.toFixed(2)}%
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Simulador y Registro de Reparto */}
          <div className="lg:col-span-7 rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
            <h2 className="text-sm font-black text-[#152652]">
              Simular y Registrar Reparto de Utilidades
            </h2>
            <form onSubmit={registrarReparto} className="space-y-3 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block font-bold text-slate-600 mb-1">
                    Período (Mes)
                  </label>
                  <input
                    type="month"
                    value={periodoMes}
                    onChange={(e) => setPeriodoMes(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">
                    Monto a Distribuir (USD)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    value={montoDistribuir}
                    onChange={(e) => setMontoDistribuir(e.target.value)}
                    placeholder={
                      sim ? sim.utilidad_neta_mes_usd.toFixed(2) : "0.00"
                    }
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">
                    Caja / Banco Salida
                  </label>
                  <select
                    value={instrumentoId}
                    onChange={(e) => setInstrumentoId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
                  >
                    {instrumentos.map((i) => (
                      <option key={i.id} value={String(i.id)}>
                        {i.nombre} ({i.moneda})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {sim && (
                <div className="rounded-xl bg-[#EDF3FA]/70 border border-[#1F3673]/20 p-3 space-y-1.5">
                  <p className="font-bold text-[#152652]">
                    Utilidad Neta del Período ({sim.periodo_mes}):{" "}
                    {formatearUsd(sim.utilidad_neta_mes_usd)}
                  </p>
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 pt-1">
                    {sim.distribucion.map((d) => {
                      const base = Number(
                        montoDistribuir || sim.utilidad_neta_mes_usd || 0
                      );
                      const calc = (base * d.porcentaje_participacion) / 100;
                      return (
                        <div
                          key={d.socio_id}
                          className="rounded-lg bg-white border border-slate-200 px-2.5 py-1.5"
                        >
                          <p className="font-bold text-slate-800 truncate">
                            {d.socio_nombre} ({d.porcentaje_participacion}%)
                          </p>
                          <p className="font-black text-emerald-700">
                            {formatearUsd(calc)}
                          </p>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="text"
                  value={notasReparto}
                  onChange={(e) => setNotasReparto(e.target.value)}
                  placeholder="Nota / acta de distribución (opcional)"
                  className="flex-1 px-3 py-2 rounded-xl border border-slate-300"
                />
                {esAdmin && (
                  <button
                    type="submit"
                    disabled={registrandoReparto}
                    className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer disabled:opacity-50"
                  >
                    {registrandoReparto && (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    )}
                    Registrar Reparto
                  </button>
                )}
              </div>
            </form>
          </div>

          {/* Historial de Repartos */}
          <div className="lg:col-span-12 rounded-2xl border border-slate-200 bg-white overflow-hidden">
            <div className="px-5 py-3.5 bg-slate-50 border-b border-slate-200">
              <h2 className="text-sm font-black text-[#152652]">
                Historial de Repartos Emitidos
              </h2>
            </div>
            {repartos.length === 0 ? (
              <p className="p-8 text-center text-xs text-slate-500">
                Aún no se han emitido repartos de utilidades.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 text-slate-500 uppercase text-[11px]">
                    <tr>
                      <th className="px-4 py-3">Período / Fecha</th>
                      <th className="px-4 py-3">Instrumento</th>
                      <th className="px-4 py-3 text-right">Distribuido</th>
                      <th className="px-4 py-3">Detalle Socios</th>
                      <th className="px-4 py-3 text-right">Acta PDF</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {repartos.map((r) => (
                      <tr key={r.id}>
                        <td className="px-4 py-3">
                          <p className="font-bold text-[#152652]">
                            {r.periodo_mes}
                          </p>
                          <p className="text-[11px] text-slate-500">
                            {r.fecha_pago}
                          </p>
                        </td>
                        <td className="px-4 py-3 font-semibold">
                          {r.instrumento}
                        </td>
                        <td className="px-4 py-3 text-right font-black text-emerald-700">
                          {formatearUsd(r.monto_distribuido_usd)}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-1">
                            {r.detalles.map((d) => (
                              <span
                                key={d.id}
                                className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-semibold text-[10px]"
                              >
                                {d.socio_nombre}: {formatearUsd(d.monto_usd)} (
                                {d.porcentaje_aplicado}%)
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            type="button"
                            onClick={() =>
                              void descargarActaPdf(r.id, r.periodo_mes)
                            }
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 hover:bg-slate-100 text-[#1F3673] font-bold cursor-pointer"
                          >
                            <FileText className="w-3.5 h-3.5" />
                            Acta PDF
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
