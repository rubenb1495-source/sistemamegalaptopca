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
  MessageCircle,
  RefreshCw,
  X,
} from "lucide-react";
import { solicitarApi } from "@/servicios/api";

export interface AlertaOperativaItem {
  id: number;
  modulo: "PRESTAMO" | "GARANTIA" | "SERVICIO_TECNICO" | "TRASLADO_COMPONENTE";
  referencia_id: number;
  referencia_codigo: string;
  severidad: "AMARILLO" | "ROJO";
  titulo: string;
  descripcion: string;
  sede: string | null;
  estado: "ACTIVA" | "POSPUESTA" | "RESUELTA";
  url_destino: string;
  creada_en: string | null;
}

interface AlertasResp {
  total: number;
  total_criticas: number;
  total_amarillas: number;
  por_modulo: Record<string, number>;
  alertas: AlertaOperativaItem[];
}

const PESTAÑAS = [
  { id: "", label: "Todas" },
  { id: "PRESTAMO", label: "Préstamos" },
  { id: "GARANTIA", label: "Garantías" },
  { id: "SERVICIO_TECNICO", label: "Taller" },
  { id: "TRASLADO_COMPONENTE", label: "Traslados" },
];

export default function CampanaAlertasOperativas() {
  const [abierto, setAbierto] = useState(false);
  const [tab, setTab] = useState("");
  const [datos, setDatos] = useState<AlertasResp | null>(null);
  const [cargando, setCargando] = useState(false);
  const [copiado, setCopiado] = useState(false);
  const [toastCriticas, setToastCriticas] = useState<number>(0);

  const cargar = useCallback(async (evaluar = false) => {
    setCargando(true);
    try {
      const resp = await solicitarApi<AlertasResp>(
        `/api/alertas${evaluar ? "?evaluar=true" : ""}`
      );
      setDatos(resp);
      if (resp.total_criticas > 0) {
        const yaMostro = sessionStorage.getItem("ml_toast_alertas_rojo");
        if (!yaMostro) {
          sessionStorage.setItem("ml_toast_alertas_rojo", "1");
          setToastCriticas(resp.total_criticas);
        }
      }
    } catch {
      // Silencioso para no interrumpir navegación
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    const ultimaEval = Number(sessionStorage.getItem("ml_ultima_eval_alertas") || "0");
    const ahora = Date.now();
    const debeEvaluar = ahora - ultimaEval > 5 * 60 * 1000;
    if (debeEvaluar) {
      sessionStorage.setItem("ml_ultima_eval_alertas", String(ahora));
    }
    void cargar(debeEvaluar);
    const timer = setInterval(() => void cargar(false), 3 * 60 * 1000);
    return () => clearInterval(timer);
  }, [cargar]);

  const posponer = async (id: number, horas = 2) => {
    try {
      await solicitarApi(`/api/alertas/${id}/posponer`, {
        method: "PATCH",
        body: JSON.stringify({ horas }),
      });
      await cargar(false);
    } catch {
      // noop
    }
  };

  const resolver = async (id: number) => {
    try {
      await solicitarApi(`/api/alertas/${id}/resolver`, { method: "PATCH" });
      await cargar(false);
    } catch {
      // noop
    }
  };

  const copiarResumenWhatsApp = async () => {
    try {
      const res = await solicitarApi<{ mensaje_whatsapp: string }>(
        "/api/alertas/resumen-whatsapp"
      );
      await navigator.clipboard.writeText(res.mensaje_whatsapp);
      setCopiado(true);
      setTimeout(() => setCopiado(false), 2500);
    } catch {
      // noop
    }
  };

  const lista = (datos?.alertas || []).filter((a) => !tab || a.modulo === tab);
  const total = datos?.total || 0;
  const criticas = datos?.total_criticas || 0;

  return (
    <>
      <div className="relative">
        <button
          type="button"
          onClick={() => {
            setAbierto((prev) => !prev);
            if (!abierto) void cargar(false);
          }}
          title="Centro de Alarmas Operativas"
          className={`relative inline-flex items-center justify-center p-1.5 rounded-lg border transition cursor-pointer ${
            criticas > 0
              ? "bg-rose-50 border-rose-300 text-rose-700 hover:bg-rose-100"
              : "bg-white border-slate-200 text-slate-700 hover:bg-slate-50"
          }`}
        >
          <Bell className="w-4 h-4" />
          {total > 0 && (
            <span className="absolute -top-1.5 -right-1.5 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-600 text-white text-[10px] font-black flex items-center justify-center tabular-nums shadow">
              {total > 99 ? "99+" : total}
            </span>
          )}
        </button>

        {abierto && (
          <>
            <div className="fixed inset-0 z-40" onClick={() => setAbierto(false)} />
            <div className="absolute right-0 mt-2 w-[370px] sm:w-[420px] max-w-[94vw] z-50 bg-white rounded-2xl border border-slate-200 shadow-2xl overflow-hidden">
              <div className="px-4 py-3 bg-[#152652] text-white flex items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-black flex items-center gap-1.5">
                    <Bell className="w-3.5 h-3.5 text-[#0FA8E0]" />
                    Alarmas Operativas ({total})
                  </p>
                  <p className="text-[10px] text-sky-200">
                    🔴 {criticas} críticas · 🟡 {datos?.total_amarillas || 0} próximas
                  </p>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void cargar(true)}
                    title="Re-evaluar ahora"
                    className="p-1.5 rounded-lg bg-white/10 hover:bg-white/20 cursor-pointer"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setAbierto(false)}
                    className="p-1.5 rounded-lg bg-white/10 hover:bg-white/20 cursor-pointer"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {/* Pestañas */}
              <div className="px-2 py-2 bg-slate-50 border-b border-slate-200 flex gap-1 overflow-x-auto">
                {PESTAÑAS.map((t) => {
                  const cnt = t.id ? datos?.por_modulo?.[t.id] || 0 : total;
                  const activa = tab === t.id;
                  return (
                    <button
                      key={t.id || "all"}
                      type="button"
                      onClick={() => setTab(t.id)}
                      className={`px-2.5 py-1 rounded-lg text-[11px] font-bold whitespace-nowrap cursor-pointer ${
                        activa
                          ? "bg-[#0FA8E0] text-white"
                          : "text-slate-600 hover:bg-slate-200/70"
                      }`}
                    >
                      {t.label} {cnt > 0 ? `(${cnt})` : ""}
                    </button>
                  );
                })}
              </div>

              {/* Listado */}
              <div className="max-h-[360px] overflow-y-auto divide-y divide-slate-100">
                {lista.length === 0 ? (
                  <p className="p-6 text-center text-xs text-slate-400">
                    Sin alertas activas en esta categoría.
                  </p>
                ) : (
                  lista.map((a) => (
                    <div key={a.id} className="p-3 hover:bg-slate-50/80 space-y-1.5">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <span
                            className={`inline-block px-1.5 py-0.5 rounded text-[9px] font-black mr-1.5 ${
                              a.severidad === "ROJO"
                                ? "bg-rose-100 text-rose-800"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {a.severidad}
                          </span>
                          <span className="text-xs font-bold text-slate-900">{a.titulo}</span>
                        </div>
                      </div>
                      <p className="text-[11px] text-slate-600 leading-snug">{a.descripcion}</p>
                      <div className="flex flex-wrap items-center gap-1.5 pt-1">
                        <Link
                          href={a.url_destino}
                          onClick={() => setAbierto(false)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-[#1F3673] text-white text-[10px] font-bold"
                        >
                          <ExternalLink className="w-3 h-3" />
                          Ir al registro
                        </Link>
                        <button
                          type="button"
                          onClick={() => void posponer(a.id, 2)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-slate-300 text-slate-700 hover:bg-slate-100 text-[10px] font-bold cursor-pointer"
                        >
                          <Clock className="w-3 h-3" />
                          Posponer 2h
                        </button>
                        <button
                          type="button"
                          onClick={() => void resolver(a.id)}
                          className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md border border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 text-[10px] font-bold cursor-pointer"
                        >
                          <CheckCircle2 className="w-3 h-3" />
                          Resolver
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>

              {/* Pie */}
              <div className="px-3 py-2.5 bg-slate-50 border-t border-slate-200 flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => void copiarResumenWhatsApp()}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-[11px] font-bold cursor-pointer"
                >
                  {copiado ? <CheckCircle2 className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                  {copiado ? "¡Copiado!" : "Copiar resumen WhatsApp"}
                </button>
                <Link
                  href="/dashboard/alertas"
                  onClick={() => setAbierto(false)}
                  className="text-[11px] font-black text-[#1F3673] hover:underline"
                >
                  Ver todas →
                </Link>
              </div>
            </div>
          </>
        )}
      </div>

      {/* Toast discreto al iniciar sesión si hay alertas ROJO */}
      {toastCriticas > 0 && (
        <div className="fixed bottom-4 right-4 z-50 max-w-sm rounded-2xl bg-[#152652] text-white border border-rose-400/50 shadow-2xl p-3.5 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
          <div className="text-xs flex-1">
            <p className="font-black">
              Tienes {toastCriticas} alarma{toastCriticas > 1 ? "s" : ""} crítica
              {toastCriticas > 1 ? "s" : ""} (ROJO)
            </p>
            <p className="text-[11px] text-sky-200 mt-0.5">
              Revisa préstamos vencidos, garantías, taller o traslados pendientes.
            </p>
            <div className="flex gap-2 mt-2">
              <Link
                href="/dashboard/alertas"
                onClick={() => setToastCriticas(0)}
                className="px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-[11px] font-bold"
              >
                Ver alarmas
              </Link>
              <button
                type="button"
                onClick={() => setToastCriticas(0)}
                className="px-2 py-1 rounded-lg bg-white/10 hover:bg-white/20 text-[11px] font-semibold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setToastCriticas(0)}
            className="text-slate-300 hover:text-white cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}
    </>
  );
}
