"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Download,
  FileSpreadsheet,
  FileText,
  Lock,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  ErrorApi,
  descargarExcelApi,
  descargarPdfApi,
  fechaHoyCaracas,
} from "@/servicios/api";

export type TipoExportInventario = "equipos" | "componentes" | "accesorios" | "todos";

interface Props {
  abierto: boolean;
  alCerrar: () => void;
  tipoInicial: TipoExportInventario;
  puedeVerCostos: boolean;
  filtros?: {
    ubicacion_id?: number | string | null;
    estado?: string | null;
    estante?: string | null;
    busqueda?: string | null;
  };
  resumenFiltros?: string;
}

const OPCIONES_TIPO: { id: TipoExportInventario; titulo: string; desc: string }[] = [
  { id: "equipos", titulo: "Equipos", desc: "Equipos serializados con estante, estado y precios" },
  { id: "componentes", titulo: "Componentes", desc: "Repuestos (RAM, SSD, baterías, pantallas, etc.)" },
  { id: "accesorios", titulo: "Accesorios", desc: "Cargadores, bolsos, mouses y periféricos" },
  { id: "todos", titulo: "Todo el Inventario (Consolidado)", desc: "Resumen + Equipos + Componentes + Accesorios" },
];

export default function ModalExportarInventario({
  abierto,
  alCerrar,
  tipoInicial,
  puedeVerCostos,
  filtros,
  resumenFiltros,
}: Props) {
  const [tipo, setTipo] = useState<TipoExportInventario>(tipoInicial);
  const [conCosto, setConCosto] = useState(false);
  const [descargando, setDescargando] = useState<"xlsx" | "pdf" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (abierto) {
      setTipo(tipoInicial);
      setConCosto(false);
      setError(null);
    }
  }, [abierto, tipoInicial]);

  if (!abierto) return null;

  const ejecutarDescarga = async (formato: "xlsx" | "pdf") => {
    setError(null);
    setDescargando(formato);
    try {
      const qs = new URLSearchParams();
      qs.set("formato", formato);
      qs.set("tipo", tipo);
      const usarCosto = puedeVerCostos && conCosto;
      qs.set("con_costo", usarCosto ? "true" : "false");

      if (filtros?.ubicacion_id !== undefined && filtros?.ubicacion_id !== null && String(filtros.ubicacion_id).trim() !== "") {
        qs.set("ubicacion_id", String(filtros.ubicacion_id));
      }
      if (filtros?.estado && filtros.estado.trim()) {
        qs.set("estado", filtros.estado.trim());
      }
      if (filtros?.estante && filtros.estante.trim()) {
        qs.set("estante", filtros.estante.trim());
      }
      if (filtros?.busqueda && filtros.busqueda.trim()) {
        qs.set("busqueda", filtros.busqueda.trim());
      }

      const tipoNombre =
        tipo === "equipos"
          ? "Equipos"
          : tipo === "componentes"
          ? "Componentes"
          : tipo === "accesorios"
          ? "Accesorios"
          : "Completo";
      const modoNombre = usarCosto ? "ConCosto" : "SinCosto";
      const nombreArchivo = `Inventario_MegaLaptop_${tipoNombre}_${modoNombre}_${fechaHoyCaracas()}.${formato}`;
      const ruta = `/api/inventario/exportar?${qs.toString()}`;

      if (formato === "xlsx") {
        await descargarExcelApi(ruta, nombreArchivo);
      } else {
        await descargarPdfApi(ruta, nombreArchivo);
      }
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar la exportación del inventario."
      );
    } finally {
      setDescargando(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-[1px] flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-lg w-full shadow-2xl border border-slate-200 overflow-hidden">
        {/* Cabecera */}
        <div className="bg-[#1F3673] px-5 py-4 flex items-center justify-between text-white">
          <div className="flex items-center gap-2.5">
            <Download className="w-5 h-5 text-sky-300" />
            <div>
              <h3 className="text-base font-black">Exportar Inventario</h3>
              <p className="text-[11px] text-sky-100">
                MegaLaptop C.A. · Excel (.xlsx) o PDF horizontal (.pdf)
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg hover:bg-white/15 transition-colors cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-5">
          {error && (
            <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* 1. Qué exportar */}
          <div className="space-y-2">
            <p className="text-xs font-black uppercase tracking-wide text-slate-600">
              1. Qué inventario exportar
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {OPCIONES_TIPO.map((op) => {
                const activo = tipo === op.id;
                return (
                  <button
                    key={op.id}
                    type="button"
                    onClick={() => setTipo(op.id)}
                    className={`text-left p-3 rounded-xl border transition-all cursor-pointer ${
                      activo
                        ? "border-[#1F3673] bg-[#EDF3FA] ring-2 ring-[#1F3673]/20"
                        : "border-slate-200 bg-white hover:bg-slate-50"
                    }`}
                  >
                    <p className={`text-xs font-black ${activo ? "text-[#1F3673]" : "text-slate-800"}`}>
                      {op.titulo}
                    </p>
                    <p className="text-[11px] text-slate-500 mt-0.5 leading-snug">{op.desc}</p>
                  </button>
                );
              })}
            </div>
          </div>

          {/* 2. Modo Sin Costo / Con Costo */}
          <div className="space-y-2">
            <p className="text-xs font-black uppercase tracking-wide text-slate-600">
              2. Nivel de información
            </p>
            <div className={`grid gap-2 ${puedeVerCostos ? "grid-cols-2" : "grid-cols-1"}`}>
              <button
                type="button"
                onClick={() => setConCosto(false)}
                className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                  !conCosto
                    ? "border-emerald-600 bg-emerald-50 ring-2 ring-emerald-500/20"
                    : "border-slate-200 bg-white hover:bg-slate-50"
                }`}
              >
                <p className="text-xs font-black text-emerald-900 flex items-center gap-1.5">
                  <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
                  Sin Costo
                </p>
                <p className="text-[11px] text-slate-600 mt-0.5">
                  Solo precios de venta (Promo y Regular), stock y ubicación.
                </p>
              </button>

              {puedeVerCostos && (
                <button
                  type="button"
                  onClick={() => setConCosto(true)}
                  className={`p-3 rounded-xl border text-left transition-all cursor-pointer ${
                    conCosto
                      ? "border-amber-600 bg-amber-50 ring-2 ring-amber-500/20"
                      : "border-slate-200 bg-white hover:bg-slate-50"
                  }`}
                >
                  <p className="text-xs font-black text-amber-900 flex items-center gap-1.5">
                    <Lock className="w-3.5 h-3.5 text-amber-600" />
                    Con Costo
                  </p>
                  <p className="text-[11px] text-slate-600 mt-0.5">
                    Incluye Primer Costo, Costo Final / Unitario y Valoración Total.
                  </p>
                </button>
              )}
            </div>
          </div>

          {/* Filtros aplicados */}
          {resumenFiltros && (
            <div className="px-3 py-2 rounded-xl bg-slate-50 border border-slate-200 text-[11px] text-slate-600">
              <strong>Filtros activos incluidos:</strong> {resumenFiltros}
            </div>
          )}

          {/* 3. Botones de Formato */}
          <div className="pt-1 flex flex-wrap items-center justify-end gap-2.5 border-t border-slate-100">
            <button
              type="button"
              onClick={alCerrar}
              disabled={descargando !== null}
              className="px-4 py-2.5 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="button"
              disabled={descargando !== null}
              onClick={() => void ejecutarDescarga("xlsx")}
              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-emerald-700 hover:bg-emerald-800 disabled:opacity-60 text-white text-xs font-black cursor-pointer"
            >
              <FileSpreadsheet className="w-4 h-4" />
              {descargando === "xlsx" ? "Generando Excel..." : "Descargar Excel (.xlsx)"}
            </button>
            <button
              type="button"
              disabled={descargando !== null}
              onClick={() => void ejecutarDescarga("pdf")}
              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] disabled:opacity-60 text-white text-xs font-black cursor-pointer"
            >
              <FileText className="w-4 h-4" />
              {descargando === "pdf" ? "Generando PDF..." : "Descargar PDF (.pdf)"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
