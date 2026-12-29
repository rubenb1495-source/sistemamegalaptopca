"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Bell,
  CheckCircle2,
  Clock,
  Copy,
  ExternalLink,
  Loader2,
  MessageCircle,
  RefreshCw,
} from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { AlertaOperativaItem } from "@/components/CampanaAlertasOperativas";

interface AlertasFullResp {
  total: number;
  total_criticas: number;
  total_amarillas: number;
  por_modulo: Record<string, number>;
  alertas: AlertaOperativaItem[];
}

export default function PaginaCentroAlertas() {
  const [datos, setDatos] = useState<AlertasFullResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [evaluando, setEvaluando] = useState(false);
  const [modulo, setModulo] = useState("");
  const [severidad, setSeveridad] = useState("");
  const [incluirResueltas, setIncluirResueltas] = useState(false);
  const [mensaje, setMensaje] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [urlWa, setUrlWa] = useState("");

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (modulo) qs.set("modulo", modulo);
      if (severidad) qs.set("severidad", severidad);
      if (incluirResueltas) qs.set("incluir_resueltas", "true");
      const [resp, wa] = await Promise.all([
        solicitarApi<AlertasFullResp>(`/api/alertas${qs.toString() ? `?${qs.toString()}` : ""}`),
        solicitarApi<{ url_whatsapp: string }>("/api/alertas/resumen-whatsapp").catch(() => ({
          url_whatsapp: "",
        })),
      ]);
      setDatos(resp);
      setUrlWa(wa.url_whatsapp || "");
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando alertas operativas.");
    } finally {
      setCargando(false);
    }
  }, [modulo, severidad, incluirResueltas]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const evaluarAhora = async () => {
    setEvaluando(true);
    setError(null);
    try {
      const res = await solicitarApi<{
        creadas: number;
        actualizadas: number;
        resueltas: number;
        total_activas: number;
      }>("/api/alertas/evaluar", { method: "POST" });
      setMensaje(
        `Evaluación completada: ${res.creadas} nueva(s), ${res.actualizadas} actualizada(s), ${res.resueltas} auto-resuelta(s).`
      );
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo evaluar.");
    } finally {
      setEvaluando(false);
    }
  };

  const posponer = async (id: number, horas: number) => {
    await solicitarApi(`/api/alertas/${id}/posponer`, {
      method: "PATCH",
      body: JSON.stringify({ horas }),
    });
    setMensaje(`Alerta pospuesta ${horas}h.`);
    await cargar();
  };

  const resolver = async (id: number) => {
    await solicitarApi(`/api/alertas/${id}/resolver`, { method: "PATCH" });
    setMensaje("Alerta marcada como resuelta.");
    await cargar();
  };

  const copiarResumen = async () => {
    const res = await solicitarApi<{ mensaje_whatsapp: string }>("/api/alertas/resumen-whatsapp");
    await navigator.clipboard.writeText(res.mensaje_whatsapp);
    setMensaje("Resumen diario de alertas copiado para WhatsApp.");
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-[#152652] flex items-center gap-2">
            <Bell className="w-6 h-6 text-[#0FA8E0]" />
            Centro de Alarmas y Recordatorios Operativos
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Semáforo unificado de Préstamos, Garantías, Servicio Técnico y Traslados de Componentes.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => void evaluarAhora()}
            disabled={evaluando}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-black cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${evaluando ? "animate-spin" : ""}`} />
            Evaluar ahora
          </button>
          <button
            type="button"
            onClick={() => void copiarResumen()}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-black cursor-pointer"
          >
            <Copy className="w-3.5 h-3.5" />
            Copiar WhatsApp
          </button>
          {urlWa && (
            <a
              href={urlWa}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-black"
            >
              <MessageCircle className="w-3.5 h-3.5" />
              Enviar WhatsApp
            </a>
          )}
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-800">
          {error}
        </div>
      )}
      {mensaje && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-semibold text-emerald-800">
          {mensaje}
        </div>
      )}

      {/* KPIs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="rounded-2xl border border-slate-200 bg-white p-4">
          <p className="text-[11px] font-bold uppercase text-slate-500">Activas Totales</p>
          <p className="text-2xl font-black text-[#152652] mt-1">{datos?.total ?? 0}</p>
        </div>
        <div className="rounded-2xl border border-rose-300 bg-rose-50 p-4">
          <p className="text-[11px] font-bold uppercase text-rose-700 flex items-center gap-1">
            <AlertTriangle className="w-3.5 h-3.5" /> Críticas (ROJO)
          </p>
          <p className="text-2xl font-black text-rose-700 mt-1">{datos?.total_criticas ?? 0}</p>
        </div>
        <div className="rounded-2xl border border-amber-300 bg-amber-50 p-4">
          <p className="text-[11px] font-bold uppercase text-amber-800">Próximas (AMARILLO)</p>
          <p className="text-2xl font-black text-amber-800 mt-1">{datos?.total_amarillas ?? 0}</p>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-4 text-xs space-y-0.5">
          <p className="text-[10px] font-bold uppercase text-slate-500">Por Módulo</p>
          <p>Préstamos: <strong>{datos?.por_modulo?.PRESTAMO ?? 0}</strong> · Garantías: <strong>{datos?.por_modulo?.GARANTIA ?? 0}</strong></p>
          <p>Taller: <strong>{datos?.por_modulo?.SERVICIO_TECNICO ?? 0}</strong> · Traslados: <strong>{datos?.por_modulo?.TRASLADO_COMPONENTE ?? 0}</strong></p>
        </div>
      </div>

      {/* Filtros */}
      <div className="bg-white border border-slate-200 rounded-2xl p-4 flex flex-wrap items-center gap-3 text-xs">
        <select
          value={modulo}
          onChange={(e) => setModulo(e.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2 font-semibold"
        >
          <option value="">Todos los módulos</option>
          <option value="PRESTAMO">Préstamos</option>
          <option value="GARANTIA">Garantías</option>
          <option value="SERVICIO_TECNICO">Servicio Técnico</option>
          <option value="TRASLADO_COMPONENTE">Traslados / Componentes</option>
        </select>
        <select
          value={severidad}
          onChange={(e) => setSeveridad(e.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2 font-semibold"
        >
          <option value="">Todas las severidades</option>
          <option value="ROJO">🔴 ROJO (Críticas)</option>
          <option value="AMARILLO">🟡 AMARILLO (Próximas)</option>
        </select>
        <label className="flex items-center gap-2 font-semibold text-slate-700 cursor-pointer">
          <input
            type="checkbox"
            checked={incluirResueltas}
            onChange={(e) => setIncluirResueltas(e.target.checked)}
          />
          Incluir historial (pospuestas y resueltas)
        </label>
      </div>

      {/* Tabla */}
      <div className="bg-white border border-slate-200 rounded-2xl overflow-hidden">
        {cargando ? (
          <div className="p-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-[#0FA8E0]" />
            Cargando alarmas...
          </div>
        ) : !datos || datos.alertas.length === 0 ? (
          <p className="p-10 text-center text-xs text-slate-500">
            No hay alertas registradas con estos filtros.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Semáforo</th>
                  <th className="px-4 py-3">Módulo / Ref.</th>
                  <th className="px-4 py-3">Detalle</th>
                  <th className="px-4 py-3">Sede</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {datos.alertas.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-[10px] font-black ${
                          a.severidad === "ROJO"
                            ? "bg-rose-100 text-rose-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {a.severidad === "ROJO" ? "🔴 ROJO" : "🟡 AMARILLO"}
                      </span>
                    </td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <div className="font-bold text-slate-800">{a.modulo}</div>
                      <div className="font-mono text-[11px] text-[#1F3673]">
                        {a.referencia_codigo}
                      </div>
                    </td>
                    <td className="px-4 py-3">
                      <div className="font-bold text-slate-900">{a.titulo}</div>
                      <div className="text-[11px] text-slate-600">{a.descripcion}</div>
                    </td>
                    <td className="px-4 py-3 text-slate-700 whitespace-nowrap">{a.sede || "—"}</td>
                    <td className="px-4 py-3 whitespace-nowrap">
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700">
                        {a.estado}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1.5">
                        <Link
                          href={a.url_destino}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#1F3673] text-white text-[11px] font-bold"
                        >
                          <ExternalLink className="w-3 h-3" />
                          Ir
                        </Link>
                        {a.estado === "ACTIVA" && (
                          <>
                            <button
                              type="button"
                              onClick={() => void posponer(a.id, 2)}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 text-[11px] font-bold cursor-pointer"
                            >
                              <Clock className="w-3 h-3" />
                              2h
                            </button>
                            <button
                              type="button"
                              onClick={() => void posponer(a.id, 24)}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 text-[11px] font-bold cursor-pointer"
                            >
                              24h
                            </button>
                            <button
                              type="button"
                              onClick={() => void resolver(a.id)}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
                            >
                              <CheckCircle2 className="w-3 h-3" />
                              Resolver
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
    </div>
  );
}
