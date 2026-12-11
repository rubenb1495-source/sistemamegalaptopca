"use client";

import React, { useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  MapPin,
  ShieldCheck,
  Upload,
  X,
} from "lucide-react";
import {
  ErrorApi,
  descargarExcelApi,
  solicitarApi,
} from "@/servicios/api";

interface FilaActualizar {
  fila: number;
  equipo_id: number;
  serial: string;
  modelo: string;
  estante_actual: string;
  nuevo_estante: string;
  observacion: string;
}

interface FilaSinCambios {
  fila: number;
  serial: string;
  estante_actual: string;
  motivo: string;
}

interface FilaError {
  fila: number;
  serial: string;
  detalle: string;
}

interface ResultadoValidacionEstantes {
  almacen_id: number;
  almacen_nombre: string;
  total_filas: number;
  listos_count: number;
  sin_cambios_count: number;
  errores_count: number;
  puede_aplicar: boolean;
  listos_para_actualizar: FilaActualizar[];
  sin_cambios: FilaSinCambios[];
  errores: FilaError[];
}

interface ResultadoAplicacionEstantes {
  ok: boolean;
  almacen_nombre: string;
  actualizados_count: number;
  sin_cambios_count: number;
}

export default function ModalEstantesCristal({
  abierto,
  alCerrar,
  alCompletar,
}: {
  abierto: boolean;
  alCerrar: () => void;
  alCompletar: (mensaje: string) => void;
}) {
  const [archivo, setArchivo] = useState<File | null>(null);
  const [validando, setValidando] = useState(false);
  const [aplicando, setAplicando] = useState(false);
  const [descargando, setDescargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<ResultadoValidacionEstantes | null>(null);

  if (!abierto) return null;

  const descargarPlantilla = async () => {
    setDescargando(true);
    setError(null);
    try {
      await descargarExcelApi(
        "/api/inventario/almacen-cristal/plantilla-estantes",
        "MegaLaptop_Plantilla_Estantes_Almacen_Cristal.xlsx"
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo descargar la planilla de estantes."
      );
    } finally {
      setDescargando(false);
    }
  };

  const ejecutarValidacion = async (fileObj: File) => {
    setArchivo(fileObj);
    setPreview(null);
    setError(null);
    setValidando(true);
    try {
      const fd = new FormData();
      fd.append("archivo", fileObj);
      const resp = await solicitarApi<ResultadoValidacionEstantes>(
        "/api/inventario/almacen-cristal/estantes/validar",
        { method: "POST", body: fd }
      );
      setPreview(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo validar la planilla Excel."
      );
    } finally {
      setValidando(false);
    }
  };

  const confirmarAplicacion = async () => {
    if (!archivo || !preview || !preview.puede_aplicar) return;
    setAplicando(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      const resp = await solicitarApi<ResultadoAplicacionEstantes>(
        "/api/inventario/almacen-cristal/estantes/aplicar",
        { method: "POST", body: fd }
      );
      setArchivo(null);
      setPreview(null);
      alCompletar(
        `Reestructuración aplicada en ${resp.almacen_nombre}: ${resp.actualizados_count} equipo(s) reubicados (${resp.sin_cambios_count} sin cambios). Respaldo de auditoría guardado.`
      );
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo aplicar la reubicación de estantes."
      );
    } finally {
      setAplicando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-4xl w-full shadow-2xl overflow-hidden my-6">
        <div className="bg-[#1F3673] text-white px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <MapPin className="w-5 h-5 text-[#0FA8E0]" />
            <div>
              <h3 className="text-base font-black">
                Subir Planilla de Reubicación — Almacén Cristal
              </h3>
              <p className="text-xs text-blue-100">
                Validación previa (Dry-Run) + aplicación atómica. Solo actualiza estantes; nunca modifica costos, precios ni estados.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1 rounded-lg hover:bg-white/10 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-6 space-y-5 max-h-[78vh] overflow-y-auto">
          {/* Paso 1: Descargar y subir */}
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-1">
              <p className="text-xs font-bold text-[#1F3673]">
                1. Descarga la planilla prellenada, llena la columna verde NUEVO_ESTANTE y súbela aquí:
              </p>
              <p className="text-[11px] text-slate-500">
                Nomenclatura sugerida: <span className="font-mono font-bold">A-01</span>,{" "}
                <span className="font-mono font-bold">B-02</span>,{" "}
                <span className="font-mono font-bold">E1-N2</span>. No alteres la columna SERIAL.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={descargando}
                onClick={() => void descargarPlantilla()}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#1F3673]/30 bg-white hover:bg-[#EEF4FB] text-[#1F3673] text-xs font-bold cursor-pointer"
              >
                <Download className="w-4 h-4" />
                {descargando ? "Generando..." : "Descargar Planilla (.xlsx)"}
              </button>
              <label className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer">
                <Upload className="w-4 h-4" />
                {archivo ? "Cambiar Excel (.xlsx)" : "Seleccionar Excel (.xlsx)"}
                <input
                  type="file"
                  accept=".xlsx"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void ejecutarValidacion(f);
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
          </div>

          {error && (
            <div className="flex items-center gap-2 p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {validando && (
            <div className="flex items-center justify-center gap-2 py-8 text-sm font-bold text-[#1F3673]">
              <Loader2 className="w-5 h-5 animate-spin" />
              Validando planilla en modo simulación (sin modificar datos)...
            </div>
          )}

          {preview && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="rounded-xl border border-slate-200 p-3">
                  <p className="text-[10px] font-bold uppercase text-slate-400">Total Filas</p>
                  <p className="text-xl font-black text-slate-900">{preview.total_filas}</p>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                  <p className="text-[10px] font-bold uppercase text-emerald-700">Listos para actualizar</p>
                  <p className="text-xl font-black text-emerald-800">{preview.listos_count}</p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <p className="text-[10px] font-bold uppercase text-slate-500">Sin cambios (omitidos)</p>
                  <p className="text-xl font-black text-slate-700">{preview.sin_cambios_count}</p>
                </div>
                <div
                  className={`rounded-xl border p-3 ${
                    preview.errores_count > 0
                      ? "border-red-300 bg-red-50"
                      : "border-emerald-200 bg-white"
                  }`}
                >
                  <p className="text-[10px] font-bold uppercase text-red-700">Errores bloqueantes</p>
                  <p className="text-xl font-black text-red-700">{preview.errores_count}</p>
                </div>
              </div>

              {/* Errores bloqueantes */}
              {preview.errores.length > 0 && (
                <div className="rounded-xl border border-red-200 bg-red-50/70 p-4 space-y-2">
                  <p className="text-xs font-black text-red-800">
                    Errores detectados (corrige el Excel y vuelve a subirlo; no se aplicó ningún cambio):
                  </p>
                  <div className="max-h-44 overflow-y-auto bg-white rounded-lg border border-red-200">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-red-50 text-red-900 uppercase">
                        <tr>
                          <th className="px-3 py-1.5">Fila</th>
                          <th className="px-3 py-1.5">Serial</th>
                          <th className="px-3 py-1.5">Detalle del error</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-red-100">
                        {preview.errores.map((er, i) => (
                          <tr key={i}>
                            <td className="px-3 py-1.5 font-mono font-bold text-red-700">
                              #{er.fila}
                            </td>
                            <td className="px-3 py-1.5 font-mono">{er.serial || "—"}</td>
                            <td className="px-3 py-1.5 text-red-800">{er.detalle}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Vista previa de actualizaciones */}
              {preview.listos_para_actualizar.length > 0 && (
                <div className="rounded-xl border border-emerald-200 bg-white overflow-hidden">
                  <div className="px-4 py-2.5 bg-emerald-50 border-b border-emerald-200 flex items-center gap-2 text-xs font-black text-emerald-900">
                    <FileSpreadsheet className="w-4 h-4" />
                    Vista previa de reubicaciones ({preview.listos_count})
                  </div>
                  <div className="max-h-56 overflow-y-auto">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-500 uppercase">
                        <tr>
                          <th className="px-3 py-2">Fila</th>
                          <th className="px-3 py-2">Serial</th>
                          <th className="px-3 py-2">Modelo</th>
                          <th className="px-3 py-2">Estante Actual → Nuevo Estante</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {preview.listos_para_actualizar.map((it) => (
                          <tr key={it.equipo_id}>
                            <td className="px-3 py-2 font-mono text-slate-500">#{it.fila}</td>
                            <td className="px-3 py-2 font-mono font-bold text-slate-900">
                              {it.serial}
                            </td>
                            <td className="px-3 py-2 text-slate-600">{it.modelo || "—"}</td>
                            <td className="px-3 py-2 font-mono font-bold">
                              <span className="text-slate-500">{it.estante_actual}</span>{" "}
                              →{" "}
                              <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800">
                                {it.nuevo_estante}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="px-6 py-4 bg-slate-50 border-t border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-xs text-slate-600">
            <ShieldCheck className="w-4 h-4 text-[#1F3673]" />
            <span>
              {preview?.puede_aplicar
                ? `Validación aprobada: ${preview.listos_count} cambio(s) listos en transacción atómica.`
                : "Sube tu planilla para validar antes de confirmar."}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={alCerrar}
              className="px-4 py-2 rounded-xl border border-slate-300 bg-white text-xs font-bold text-slate-700 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="button"
              disabled={!preview?.puede_aplicar || aplicando}
              onClick={() => void confirmarAplicacion()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] disabled:opacity-40 text-white text-xs font-bold cursor-pointer"
            >
              <CheckCircle2 className="w-4 h-4" />
              {aplicando
                ? "Aplicando..."
                : `Confirmar y Aplicar (${preview?.listos_count || 0})`}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
