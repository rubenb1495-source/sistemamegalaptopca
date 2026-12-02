"use client";

import React, { useEffect, useState } from "react";
import {
  Check,
  Copy,
  FileSpreadsheet,
  FileText,
  Loader2,
  MessageCircle,
  X,
} from "lucide-react";
import {
  ErrorApi,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

interface ResumenEjecutivoPL {
  periodo: { fecha_inicio: string; fecha_fin: string };
  ingresos_ventas_usd: number;
  costo_ventas_usd: number;
  utilidad_bruta_usd: number;
  gastos_operativos_usd: number;
  nomina_usd: number;
  comisiones_pagadas_usd: number;
  impuestos_parafiscales_usd: number;
  resultado_cambiario_usd: number;
  utilidad_neta_operativa_usd: number;
  margen_bruto_pct: number;
  margen_neto_pct: number;
  texto_whatsapp: string;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function ModalResumenEjecutivoPL({
  abierto,
  onCerrar,
  fechaInicio,
  fechaFin,
}: {
  abierto: boolean;
  onCerrar: () => void;
  fechaInicio?: string;
  fechaFin?: string;
}) {
  const [data, setData] = useState<ResumenEjecutivoPL | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiado, setCopiado] = useState(false);

  useEffect(() => {
    if (!abierto) return;
    let vivo = true;
    const cargar = async () => {
      setCargando(true);
      setError(null);
      try {
        const params = new URLSearchParams();
        if (fechaInicio) params.set("fecha_inicio", fechaInicio);
        if (fechaFin) params.set("fecha_fin", fechaFin);
        const qs = params.toString() ? `?${params.toString()}` : "";
        const res = await solicitarApi<ResumenEjecutivoPL>(
          `/api/admin/estado-resultados/resumen-ejecutivo${qs}`
        );
        if (vivo) setData(res);
      } catch (err) {
        if (vivo) {
          setError(
            err instanceof ErrorApi
              ? err.message
              : "No se pudo cargar el Resumen Ejecutivo P&L."
          );
        }
      } finally {
        if (vivo) setCargando(false);
      }
    };
    void cargar();
    return () => {
      vivo = false;
    };
  }, [abierto, fechaInicio, fechaFin]);

  if (!abierto) return null;

  const descargar = async (tipo: "pdf" | "excel") => {
    const token = obtenerToken();
    const params = new URLSearchParams();
    if (fechaInicio) params.set("fecha_inicio", fechaInicio);
    if (fechaFin) params.set("fecha_fin", fechaFin);
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(
      `${URL_BASE_API}/api/admin/estado-resultados/${tipo}${qs}`,
      { headers: token ? { Authorization: `Bearer ${token}` } : {} }
    );
    if (!res.ok) return;
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download =
      tipo === "pdf"
        ? "estado_resultados_megalaptop.pdf"
        : "estado_resultados_megalaptop.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  };

  const copiarWa = () => {
    if (!data?.texto_whatsapp) return;
    void navigator.clipboard.writeText(data.texto_whatsapp);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2000);
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-lg w-full shadow-2xl border border-slate-200 overflow-hidden">
        <div className="bg-[#1F3673] text-white px-5 py-3.5 flex items-center justify-between">
          <div>
            <h3 className="font-black text-sm">Resumen Ejecutivo P&amp;L</h3>
            <p className="text-[11px] text-sky-100">
              MegaLaptop C.A. · Listo para WhatsApp, PDF y Excel
            </p>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="text-white/80 hover:text-white cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          {cargando ? (
            <div className="py-10 flex items-center justify-center gap-2 text-slate-500">
              <Loader2 className="w-4 h-4 animate-spin text-[#1F3673]" />
              Calculando Estado de Resultados...
            </div>
          ) : error ? (
            <div className="rounded-xl bg-red-50 border border-red-200 p-3 text-red-700 font-semibold">
              {error}
            </div>
          ) : data ? (
            <>
              <div className="grid grid-cols-3 gap-2">
                <div className="rounded-xl bg-slate-50 border border-slate-200 p-3">
                  <p className="text-[10px] font-bold uppercase text-slate-500">
                    Ingresos
                  </p>
                  <p className="text-sm font-black text-[#152652] mt-0.5">
                    {formatearUsd(data.ingresos_ventas_usd)}
                  </p>
                </div>
                <div className="rounded-xl bg-sky-50 border border-sky-200 p-3">
                  <p className="text-[10px] font-bold uppercase text-[#1F3673]">
                    Util. Bruta ({data.margen_bruto_pct.toFixed(1)}%)
                  </p>
                  <p className="text-sm font-black text-[#1F3673] mt-0.5">
                    {formatearUsd(data.utilidad_bruta_usd)}
                  </p>
                </div>
                <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-3">
                  <p className="text-[10px] font-bold uppercase text-emerald-700">
                    Util. Neta ({data.margen_neto_pct.toFixed(1)}%)
                  </p>
                  <p className="text-sm font-black text-emerald-800 mt-0.5">
                    {formatearUsd(data.utilidad_neta_operativa_usd)}
                  </p>
                </div>
              </div>

              <pre className="rounded-xl bg-slate-900 text-slate-100 p-3.5 text-[11px] whitespace-pre-wrap font-mono leading-relaxed max-h-64 overflow-y-auto">
                {data.texto_whatsapp}
              </pre>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={() => void descargar("pdf")}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 text-slate-700 font-bold hover:bg-slate-50 cursor-pointer"
                  >
                    <FileText className="w-3.5 h-3.5 text-[#1F3673]" />
                    PDF
                  </button>
                  <button
                    type="button"
                    onClick={() => void descargar("excel")}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 text-slate-700 font-bold hover:bg-slate-50 cursor-pointer"
                  >
                    <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-700" />
                    Excel
                  </button>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={copiarWa}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer"
                  >
                    {copiado ? (
                      <Check className="w-3.5 h-3.5" />
                    ) : (
                      <Copy className="w-3.5 h-3.5" />
                    )}
                    {copiado ? "Copiado" : "Copiar WhatsApp"}
                  </button>
                  <a
                    href={`https://wa.me/?text=${encodeURIComponent(data.texto_whatsapp)}`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold"
                  >
                    <MessageCircle className="w-3.5 h-3.5" />
                    WhatsApp
                  </a>
                </div>
              </div>
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
