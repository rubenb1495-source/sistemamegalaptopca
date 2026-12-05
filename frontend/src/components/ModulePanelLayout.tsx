"use client";

import React from "react";
import { FileDown, FileSpreadsheet, RefreshCw } from "lucide-react";
import { usarAutoRefresco } from "@/lib/autoSync";

export interface ModuleKpiItem {
  label: string;
  value: string;
  sublabel?: string;
  tone?: "default" | "brand" | "success" | "warning" | "danger";
}

export interface ModuleTabItem {
  id: string;
  label: string;
  icon?: React.ReactNode;
  badge?: string | number;
}

export interface ModuleSucursalOption {
  id: number;
  nombre: string;
}

interface ModulePanelLayoutProps {
  titulo: string;
  subtitulo: string;
  icono: React.ReactNode;
  kpis: ModuleKpiItem[];
  tabs: ModuleTabItem[];
  tabActiva: string;
  onCambiarTab: (id: string) => void;
  sucursales?: ModuleSucursalOption[];
  sucursalId?: string;
  onCambiarSucursal?: (id: string) => void;
  desde?: string;
  hasta?: string;
  onCambiarDesde?: (v: string) => void;
  onCambiarHasta?: (v: string) => void;
  accionPrincipal?: {
    label: string;
    icon?: React.ReactNode;
    onClick: () => void;
  };
  onExportarPdf?: () => void;
  onExportarExcel?: () => void;
  onActualizar?: () => void;
  cargando?: boolean;
  error?: string | null;
  exito?: string | null;
  children: React.ReactNode;
}

const TONE_CLASS: Record<NonNullable<ModuleKpiItem["tone"]>, string> = {
  default: "text-[#152652]",
  brand: "text-[#1F3673]",
  success: "text-emerald-700",
  warning: "text-amber-700",
  danger: "text-red-700",
};

export default function ModulePanelLayout({
  titulo,
  subtitulo,
  icono,
  kpis,
  tabs,
  tabActiva,
  onCambiarTab,
  sucursales,
  sucursalId,
  onCambiarSucursal,
  desde,
  hasta,
  onCambiarDesde,
  onCambiarHasta,
  accionPrincipal,
  onExportarPdf,
  onExportarExcel,
  onActualizar,
  cargando = false,
  error,
  exito,
  children,
}: ModulePanelLayoutProps) {
  usarAutoRefresco(onActualizar, { deshabilitado: !onActualizar });

  return (
    <div className="p-4 sm:p-6 space-y-5 max-w-[1440px] mx-auto">
      {/* 1. Encabezado Unificado */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-xl bg-[#1F3673] text-white flex items-center justify-center shrink-0">
              {icono}
            </div>
            <div>
              <h1 className="text-xl sm:text-2xl font-black text-[#152652] leading-tight">
                {titulo}
              </h1>
              <p className="text-xs text-slate-500 mt-0.5">{subtitulo}</p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {accionPrincipal && (
              <button
                type="button"
                onClick={accionPrincipal.onClick}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white px-3.5 py-2 text-xs font-bold shadow-xs transition-colors cursor-pointer"
              >
                {accionPrincipal.icon}
                {accionPrincipal.label}
              </button>
            )}
            {onExportarPdf && (
              <button
                type="button"
                onClick={onExportarPdf}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#1F3673]/30 bg-white hover:bg-[#EDF3FA] text-[#1F3673] px-3 py-2 text-xs font-bold transition-colors cursor-pointer"
              >
                <FileDown className="w-3.5 h-3.5" />
                Exportar PDF
              </button>
            )}
            {onExportarExcel && (
              <button
                type="button"
                onClick={onExportarExcel}
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-600/30 bg-emerald-50/70 hover:bg-emerald-100 text-emerald-800 px-3 py-2 text-xs font-bold transition-colors cursor-pointer"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" />
                Exportar Excel
              </button>
            )}
            {onActualizar && (
              <button
                type="button"
                onClick={onActualizar}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 px-3 py-2 text-xs font-bold cursor-pointer"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
                Actualizar
              </button>
            )}
          </div>
        </div>

        {(onCambiarSucursal || onCambiarDesde || onCambiarHasta) && (
          <div className="flex flex-wrap items-end gap-3 pt-3 border-t border-slate-100">
            {onCambiarSucursal && (
              <div>
                <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                  Sucursal / Almacén
                </label>
                <select
                  value={sucursalId || ""}
                  onChange={(e) => onCambiarSucursal(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-slate-700"
                >
                  <option value="">Todas las sedes</option>
                  {(sucursales || []).map((s) => (
                    <option key={s.id} value={String(s.id)}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {onCambiarDesde && (
              <div>
                <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                  Desde
                </label>
                <input
                  type="date"
                  value={desde || ""}
                  onChange={(e) => onCambiarDesde(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700"
                />
              </div>
            )}
            {onCambiarHasta && (
              <div>
                <label className="block text-[10px] font-bold uppercase text-slate-500 mb-1">
                  Hasta
                </label>
                <input
                  type="date"
                  value={hasta || ""}
                  onChange={(e) => onCambiarHasta(e.target.value)}
                  className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700"
                />
              </div>
            )}
          </div>
        )}
      </div>

      {/* 2. Fila de 4 Tarjetas KPI */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        {kpis.slice(0, 4).map((kpi, i) => (
          <div
            key={`${kpi.label}-${i}`}
            className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs flex flex-col justify-between min-h-[104px]"
          >
            <p className="text-[11px] font-bold uppercase tracking-wide text-slate-500">
              {kpi.label}
            </p>
            <p className={`text-2xl font-black tabular-nums mt-1 ${TONE_CLASS[kpi.tone || "default"]}`}>
              {kpi.value}
            </p>
            {kpi.sublabel && (
              <p className="text-[11px] text-slate-500 mt-1 truncate">{kpi.sublabel}</p>
            )}
          </div>
        ))}
      </div>

      {/* 3. Barra de Pestañas Internas */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2.5">
        {tabs.map((t) => {
          const activa = tabActiva === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => onCambiarTab(t.id)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold transition-colors cursor-pointer ${
                activa
                  ? "bg-[#1F3673] text-white shadow-xs"
                  : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-50"
              }`}
            >
              {t.icon}
              <span>{t.label}</span>
              {t.badge !== undefined && (
                <span
                  className={`px-1.5 py-0.5 rounded-full text-[10px] font-black ${
                    activa ? "bg-white/20 text-white" : "bg-slate-100 text-slate-600"
                  }`}
                >
                  {t.badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}
      {exito && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-700">
          {exito}
        </div>
      )}

      {/* 4. Contenido del Módulo */}
      <div>{children}</div>
    </div>
  );
}
