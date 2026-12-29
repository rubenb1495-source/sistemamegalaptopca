"use client";

import React, { useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  Download,
  FileSpreadsheet,
  Loader2,
  PackageMinus,
  Upload,
  Wrench,
  X,
} from "lucide-react";
import { parsearErrorApi } from "@/lib/apiErrors";
import { obtenerToken } from "@/servicios/api";

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export async function descargarPlantillaPreparacion28(
  formato: "xlsx" | "csv" = "xlsx"
): Promise<void> {
  const token = obtenerToken();
  const resp = await fetch(
    `${URL_BASE_API}/api/preparacion/carga-masiva/plantilla?formato=${formato}`,
    {
      headers: token ? { Authorization: `Bearer ${token}` } : undefined,
    }
  );
  if (!resp.ok) {
    throw new Error("No se pudo descargar la plantilla de 28 columnas.");
  }
  const blob = await resp.blob();
  const url = window.URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `MegaLaptop_Plantilla_Preparacion_28cols.${formato}`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

interface ComponentePreview {
  tipo_slot: string;
  articulo_id: number;
  sku: string;
  descripcion: string;
  sucursal_id: number;
  sucursal: string;
  cantidad: number;
  stock_disponible: number;
  costo_unitario_usd?: number;
}

interface RequisicionPreview {
  repuesto_solicitado: string;
  prioridad: "ALTA" | "MEDIA" | "BAJA" | string;
  observaciones_tecnico: string;
}

interface FilaPreview28 {
  fila: number;
  valida: boolean;
  errores: string[];
  advertencias: string[];
  serial: string;
  equipo_id: number | null;
  existe_equipo: boolean;
  marca_modelo: string;
  fecha: string;
  tecnico: string;
  tecnico_id?: number | null;
  tecnico_resuelto?: string | null;
  tecnico_requiere_mapeo?: boolean;
  windows_os: string;
  licencia_bios: string;
  procesador: string;
  gpu_video: string;
  ram_detectada: string;
  disco_detectado: string;
  bateria_salud_real: string;
  mac_address: string;
  observaciones_tecnico: string;
  pago_tecnico_usd?: number;
  precio_especial_usd?: number | null;
  tipo_preparacion?: "ESTANDAR" | "ESPECIAL" | string;
  detalle_reparacion_adicional?: string;
  tipo_carga?: "NUEVA" | "REPREP_DEVOLUCION" | "REPREP_DESGLOSE" | "CORRECCION" | "BLOQUEADO_DUPLICADO" | string;
  bloqueado_duplicado?: boolean;
  es_correccion?: boolean;
  motivo_correccion?: string;
  motivo_habilitacion?: string;
  ultima_preparacion?: {
    id: number;
    fecha: string;
    tecnico: string;
    resultado: string;
    tipo: string;
  } | null;
  estado_actual: string;
  estado_destino: "LISTO" | "POR_INCIDENCIA" | string;
  componentes_a_descontar: ComponentePreview[];
  requisiciones_a_crear: RequisicionPreview[];
}

interface RespuestaPreview28 {
  nombre_archivo?: string;
  total_filas: number;
  validas_count: number;
  errores_count: number;
  bloqueados_duplicado_count?: number;
  correcciones_count?: number;
  resumen_listo: number;
  resumen_incidencia: number;
  total_requisiciones_nuevas: number;
  total_pago_tecnico_usd?: number;
  tecnicos_activos?: { id: number; nombre: string }[];
  filas: FilaPreview28[];
}

interface RespuestaConfirmar28 {
  mensaje: string;
  total_procesados: number;
  equipos_listos: number;
  equipos_por_incidencia: number;
  componentes_descontados: number;
  requisiciones_creadas: {
    id: number;
    codigo: string;
    serial_equipo: string;
    repuesto_solicitado: string;
    prioridad: string;
    estado: string;
  }[];
}

interface Props {
  abierto: boolean;
  alCerrar: () => void;
  alCompletar: (mensaje: string) => void;
}

function badgePrioridad(prioridad: string): string {
  switch (prioridad) {
    case "ALTA":
      return "bg-red-100 text-red-800 border-red-200";
    case "MEDIA":
      return "bg-amber-100 text-amber-800 border-amber-200";
    default:
      return "bg-slate-100 text-slate-700 border-slate-200";
  }
}

export default function ModalCargaMasivaPreparacion({
  abierto,
  alCerrar,
  alCompletar,
}: Props) {
  const [archivo, setArchivo] = useState<File | null>(null);
  const [preview, setPreview] = useState<RespuestaPreview28 | null>(null);
  const [correcciones, setCorrecciones] = useState<Record<string, string>>({});
  const [tecnicosMap, setTecnicosMap] = useState<Record<string, number>>({});
  const [analizando, setAnalizando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  if (!abierto) return null;

  const reiniciar = () => {
    setArchivo(null);
    setPreview(null);
    setCorrecciones({});
    setTecnicosMap({});
    setError(null);
    setExito(null);
  };

  const cerrarModal = () => {
    reiniciar();
    alCerrar();
  };

  const analizarArchivo = async (
    file: File,
    mapaCorrecciones: Record<string, string> = {},
    mapaTecnicos: Record<string, number> = {}
  ) => {
    setArchivo(file);
    if (
      Object.keys(mapaCorrecciones).length === 0 &&
      Object.keys(mapaTecnicos).length === 0
    ) {
      setCorrecciones({});
      setTecnicosMap({});
      setPreview(null);
    }
    setError(null);
    setExito(null);
    setAnalizando(true);
    try {
      const formData = new FormData();
      formData.append("archivo", file);
      if (Object.keys(mapaCorrecciones).length > 0) {
        formData.append("correcciones_json", JSON.stringify(mapaCorrecciones));
      }
      if (Object.keys(mapaTecnicos).length > 0) {
        formData.append("tecnicos_json", JSON.stringify(mapaTecnicos));
      }
      const token = obtenerToken();
      const resp = await fetch(
        `${URL_BASE_API}/api/preparacion/carga-masiva/preview`,
        {
          method: "POST",
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
          body: formData,
        }
      );
      const cuerpo = await resp.json().catch(() => null);
      if (!resp.ok) {
        const { message } = parsearErrorApi(cuerpo, resp.status);
        throw new Error(message);
      }
      setPreview(cuerpo as RespuestaPreview28);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo analizar el archivo de preparación."
      );
    } finally {
      setAnalizando(false);
    }
  };

  const toggleCorreccion = (serial: string, activar: boolean) => {
    setCorrecciones((prev) => {
      const next = { ...prev };
      if (activar) {
        next[serial] = next[serial] ?? "";
      } else {
        delete next[serial];
      }
      return next;
    });
  };

  const confirmarCarga = async () => {
    if (!archivo || !preview) return;
    setConfirmando(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append("archivo", archivo);
      if (Object.keys(correcciones).length > 0) {
        formData.append("correcciones_json", JSON.stringify(correcciones));
      }
      if (Object.keys(tecnicosMap).length > 0) {
        formData.append("tecnicos_json", JSON.stringify(tecnicosMap));
      }
      const token = obtenerToken();
      const resp = await fetch(
        `${URL_BASE_API}/api/preparacion/carga-masiva/confirmar`,
        {
          method: "POST",
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
          body: formData,
        }
      );
      const cuerpo = await resp.json().catch(() => null);
      if (!resp.ok) {
        const { message } = parsearErrorApi(cuerpo, resp.status);
        throw new Error(message);
      }
      const data = cuerpo as RespuestaConfirmar28;
      setExito(data.mensaje);
      alCompletar(data.mensaje);
      setTimeout(() => {
        cerrarModal();
      }, 900);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo confirmar la carga masiva."
      );
    } finally {
      setConfirmando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4 backdrop-blur-xs">
      <div className="flex max-h-[92vh] w-full max-w-6xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-200 bg-[#1F3673] px-6 py-4 text-white">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/15">
              <FileSpreadsheet className="h-5 w-5 text-[#0FA8E0]" />
            </div>
            <div>
              <h2 className="text-base font-bold">
                Carga Masiva de Revisión y Preparación (28 Columnas)
              </h2>
              <p className="text-xs text-slate-200">
                CSV (; o ,) / Excel (.xlsx) con limpieza automática, descuento de almacén y requisiciones casadas por Serial.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={cerrarModal}
            className="rounded-lg p-1.5 text-slate-200 hover:bg-white/10 hover:text-white"
            aria-label="Cerrar"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-6">
          {/* Acciones de plantilla y carga */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4">
            <div className="space-y-1">
              <div className="text-xs font-bold uppercase tracking-wider text-[#1F3673]">
                1. Selecciona el archivo de diagnóstico (.csv o .xlsx)
              </div>
              <p className="text-xs text-slate-600">
                Se limpian caracteres mal codificados (ej. <code>MÃ³dulo(s)</code>) y se filtran memorias USB en <code>Disco_Detectado_Placa</code>.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <a
                href="/descargas/MESH_MEGALAPTOP_USB.zip"
                download="MESH_MEGALAPTOP_USB.zip"
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-300 bg-emerald-50 px-3 py-2 text-xs font-bold text-emerald-900 hover:bg-emerald-100"
              >
                <Download className="h-3.5 w-3.5 text-emerald-700" />
                MESH USB (.zip)
              </a>
              <button
                type="button"
                onClick={() => void descargarPlantillaPreparacion28("xlsx")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
              >
                <Download className="h-3.5 w-3.5 text-[#1F3673]" />
                Plantilla .xlsx (31 cols)
              </button>
              <button
                type="button"
                onClick={() => void descargarPlantillaPreparacion28("csv")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
              >
                <Download className="h-3.5 w-3.5 text-[#0FA8E0]" />
                Plantilla .csv
              </button>
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#1F3673] px-4 py-2 text-xs font-bold text-white hover:bg-[#152652]">
                <Upload className="h-3.5 w-3.5" />
                {archivo ? "Cambiar Archivo" : "Subir CSV / Excel"}
                <input
                  type="file"
                  accept=".csv,.xlsx"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void analizarArchivo(f);
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
          </div>

          {analizando && (
            <div className="flex items-center justify-center gap-2 rounded-xl border border-sky-200 bg-sky-50 py-8 text-sm font-medium text-[#1F3673]">
              <Loader2 className="h-5 w-5 animate-spin text-[#0FA8E0]" />
              Analizando archivo, validando seriales y stock de almacén...
            </div>
          )}

          {error && (
            <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {exito && (
            <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{exito}</span>
            </div>
          )}

          {/* Resumen KPIs + Tabla de Vista Previa */}
          {preview && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-6">
                <div className="rounded-xl border border-slate-200 bg-white p-3">
                  <div className="text-[11px] font-semibold uppercase text-slate-500">
                    Total Filas
                  </div>
                  <div className="mt-1 text-xl font-bold text-[#1F3673]">
                    {preview.total_filas}
                  </div>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-3">
                  <div className="text-[11px] font-semibold uppercase text-emerald-700">
                    Pasarán a LISTO
                  </div>
                  <div className="mt-1 text-xl font-bold text-emerald-800">
                    {preview.resumen_listo}
                  </div>
                </div>
                <div className="rounded-xl border border-rose-200 bg-rose-50/70 p-3">
                  <div className="text-[11px] font-semibold uppercase text-rose-700">
                    POR_INCIDENCIA
                  </div>
                  <div className="mt-1 text-xl font-bold text-rose-800">
                    {preview.resumen_incidencia}
                  </div>
                </div>
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3">
                  <div className="text-[11px] font-semibold uppercase text-amber-700">
                    Requisiciones
                  </div>
                  <div className="mt-1 text-xl font-bold text-amber-800">
                    {preview.total_requisiciones_nuevas}
                  </div>
                </div>
                <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-3">
                  <div className="text-[11px] font-semibold uppercase text-sky-700">
                    Válidas
                  </div>
                  <div className="mt-1 text-xl font-bold text-sky-900">
                    {preview.validas_count}
                  </div>
                </div>
                <div
                  className={`rounded-xl border p-3 ${
                    preview.errores_count > 0
                      ? "border-red-300 bg-red-50"
                      : "border-slate-200 bg-slate-50"
                  }`}
                >
                  <div className="text-[11px] font-semibold uppercase text-red-700">
                    Con Error
                  </div>
                  <div className="mt-1 text-xl font-bold text-red-800">
                    {preview.errores_count}
                  </div>
                </div>
              </div>

              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="min-w-full divide-y divide-slate-200 text-xs">
                  <thead className="bg-slate-100 text-left font-bold uppercase tracking-wider text-slate-600">
                    <tr>
                      <th className="px-3 py-2.5">Fila</th>
                      <th className="px-3 py-2.5">Serial / Equipo</th>
                      <th className="px-3 py-2.5">Control / Tipo</th>
                      <th className="px-3 py-2.5">Ficha Limpia</th>
                      <th className="px-3 py-2.5">Estado Destino</th>
                      <th className="px-3 py-2.5">Pago Prep.</th>
                      <th className="px-3 py-2.5">Descuento Almacén</th>
                      <th className="px-3 py-2.5">Requisiciones Automáticas</th>
                      <th className="px-3 py-2.5">Validación</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 bg-white">
                    {preview.filas.map((f) => (
                      <tr
                        key={`${f.fila}-${f.serial}`}
                        className={
                          f.valida ? "hover:bg-slate-50/70" : "bg-red-50/50"
                        }
                      >
                        <td className="px-3 py-2.5 font-mono text-slate-500">
                          #{f.fila}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="font-mono font-bold text-[#1F3673]">
                            {f.serial || "SIN SERIAL"}
                          </div>
                          <div className="text-[11px] text-slate-600">
                            {f.marca_modelo || "—"}
                          </div>
                          {f.tecnico && (
                            <div className="text-[10px] text-slate-400">
                              Técnico: {f.tecnico}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2.5 min-w-[190px]">
                          {f.tipo_carga === "NUEVA" && (
                            <span className="inline-flex items-center rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                              NUEVA
                            </span>
                          )}
                          {f.tipo_carga === "REPREP_DEVOLUCION" && (
                            <div className="space-y-0.5">
                              <span className="inline-flex items-center rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-bold text-blue-800">
                                RE-PREP (DEVOLUCIÓN)
                              </span>
                              {f.motivo_habilitacion && (
                                <p className="text-[10px] text-blue-700 leading-snug">
                                  {f.motivo_habilitacion}
                                </p>
                              )}
                            </div>
                          )}
                          {f.tipo_carga === "REPREP_DESGLOSE" && (
                            <div className="space-y-0.5">
                              <span className="inline-flex items-center rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-bold text-sky-900">
                                RE-PREP (DESGLOSE)
                              </span>
                              {f.motivo_habilitacion && (
                                <p className="text-[10px] text-sky-800 leading-snug">
                                  {f.motivo_habilitacion}
                                </p>
                              )}
                            </div>
                          )}
                          {(f.tipo_carga === "BLOQUEADO_DUPLICADO" || f.tipo_carga === "CORRECCION") && (
                            <div className="space-y-1.5">
                              <span
                                className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                  f.tipo_carga === "CORRECCION"
                                    ? "bg-amber-100 text-amber-900 border border-amber-300"
                                    : "bg-red-100 text-red-800 border border-red-300"
                                }`}
                              >
                                {f.tipo_carga === "CORRECCION"
                                  ? "CORRECCIÓN ($0.00)"
                                  : "BLOQUEADO (YA PREPARADO)"}
                              </span>
                              {f.ultima_preparacion && (
                                <p className="text-[10px] text-slate-500">
                                  Prev.: {f.ultima_preparacion.fecha} ({f.ultima_preparacion.tecnico})
                                </p>
                              )}
                              <label className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-700 cursor-pointer">
                                <input
                                  type="checkbox"
                                  checked={f.serial in correcciones || Boolean(f.es_correccion)}
                                  onChange={(e) => {
                                    const activar = e.target.checked;
                                    toggleCorreccion(f.serial, activar);
                                    if (!activar && archivo) {
                                      const next = { ...correcciones };
                                      delete next[f.serial];
                                      void analizarArchivo(archivo, next, tecnicosMap);
                                    }
                                  }}
                                />
                                Marcar como Corrección
                              </label>
                              {(f.serial in correcciones || Boolean(f.es_correccion)) && (
                                <div className="space-y-1">
                                  <input
                                    type="text"
                                    value={correcciones[f.serial] ?? f.motivo_correccion ?? ""}
                                    onChange={(e) =>
                                      setCorrecciones((prev) => ({
                                        ...prev,
                                        [f.serial]: e.target.value,
                                      }))
                                    }
                                    placeholder="¿Por qué es corrección? (mín. 5 chars)"
                                    className="w-full rounded-lg border border-amber-300 bg-white px-2 py-1 text-[11px] text-slate-800"
                                  />
                                  <button
                                    type="button"
                                    disabled={analizando || !archivo}
                                    onClick={() => archivo && void analizarArchivo(archivo, correcciones, tecnicosMap)}
                                    className="rounded-lg bg-amber-600 px-2 py-1 text-[10px] font-bold text-white hover:bg-amber-700 cursor-pointer disabled:opacity-50"
                                  >
                                    Validar corrección
                                  </button>
                                </div>
                              )}
                            </div>
                          )}
                          {f.tecnico_requiere_mapeo && (preview?.tecnicos_activos?.length ?? 0) > 0 && (
                            <div className="mt-1.5 space-y-1 rounded-lg border border-amber-300 bg-amber-50 p-1.5">
                              <p className="text-[10px] font-bold text-amber-900">
                                Mapear técnico ({f.tecnico || "vacío"}):
                              </p>
                              <select
                                value={tecnicosMap[f.serial] ?? ""}
                                onChange={(e) => {
                                  const val = Number(e.target.value);
                                  if (!val) return;
                                  const nextMap = { ...tecnicosMap, [f.serial]: val };
                                  setTecnicosMap(nextMap);
                                  if (archivo) {
                                    void analizarArchivo(archivo, correcciones, nextMap);
                                  }
                                }}
                                className="w-full rounded-md border border-amber-300 bg-white px-2 py-1 text-[11px] font-semibold text-slate-800"
                              >
                                <option value="">Seleccionar técnico activo...</option>
                                {preview?.tecnicos_activos?.map((t) => (
                                  <option key={t.id} value={t.id}>
                                    {t.nombre}
                                  </option>
                                ))}
                              </select>
                            </div>
                          )}
                        </td>
                        <td className="max-w-[230px] px-3 py-2.5 text-[11px] text-slate-700">
                          <div className="truncate" title={f.procesador}>
                            <strong>CPU:</strong> {f.procesador || "—"}
                          </div>
                          <div className="truncate" title={f.ram_detectada}>
                            <strong>RAM:</strong> {f.ram_detectada || "—"}
                          </div>
                          <div className="truncate" title={f.disco_detectado}>
                            <strong>Disco:</strong> {f.disco_detectado || "—"}
                          </div>
                          {f.bateria_salud_real && (
                            <div className="truncate">
                              <strong>Batería:</strong> {f.bateria_salud_real}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          {f.estado_destino === "LISTO" ? (
                            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-bold text-emerald-800">
                              <CheckCircle2 className="h-3 w-3" />
                              LISTO
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded-full bg-rose-100 px-2.5 py-1 text-[11px] font-bold text-rose-800">
                              <Wrench className="h-3 w-3" />
                              POR_INCIDENCIA
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          <div className="space-y-1">
                            <span
                              className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-bold ${
                                f.tipo_preparacion === "ESPECIAL"
                                  ? "bg-amber-100 text-amber-900 border border-amber-300"
                                  : "bg-slate-100 text-slate-700"
                              }`}
                            >
                              ${Number(f.pago_tecnico_usd ?? 1).toFixed(2)}{" "}
                              {f.tipo_preparacion === "ESPECIAL" ? "Especial" : "Estándar"}
                            </span>
                            {f.detalle_reparacion_adicional && (
                              <div className="text-[10px] text-amber-800 font-medium max-w-[160px] leading-snug">
                                {f.detalle_reparacion_adicional}
                              </div>
                            )}
                          </div>
                        </td>
                        <td className="px-3 py-2.5">
                          {f.componentes_a_descontar.length === 0 ? (
                            <span className="text-slate-400">Sin cambios</span>
                          ) : (
                            <ul className="space-y-1">
                              {f.componentes_a_descontar.map((c, idx) => (
                                <li
                                  key={`${c.sku}-${idx}`}
                                  className="inline-flex items-center gap-1 rounded-lg bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-[#1F3673]"
                                >
                                  <PackageMinus className="h-3 w-3 text-[#0FA8E0]" />
                                  <span>
                                    1x {c.descripcion} ({c.sucursal})
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          {f.requisiciones_a_crear.length === 0 ? (
                            <span className="text-slate-400">—</span>
                          ) : (
                            <div className="space-y-1">
                              {f.requisiciones_a_crear.map((r, idx) => (
                                <div
                                  key={`${r.repuesto_solicitado}-${idx}`}
                                  className="flex items-center gap-1.5"
                                >
                                  <span
                                    className={`rounded-md border px-1.5 py-0.5 text-[10px] font-bold ${badgePrioridad(
                                      r.prioridad
                                    )}`}
                                  >
                                    {r.prioridad}
                                  </span>
                                  <span className="font-medium text-slate-800">
                                    {r.repuesto_solicitado}
                                  </span>
                                </div>
                              ))}
                              {f.observaciones_tecnico && (
                                <div className="text-[10px] italic text-slate-500">
                                  “{f.observaciones_tecnico}”
                                </div>
                              )}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-2.5">
                          {f.errores.length > 0 ? (
                            <ul className="space-y-1 text-[11px] font-medium text-red-700">
                              {f.errores.map((er, i) => (
                                <li key={i} className="flex items-start gap-1">
                                  <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" />
                                  <span>{er}</span>
                                </li>
                              ))}
                            </ul>
                          ) : f.advertencias.length > 0 ? (
                            <ul className="space-y-1 text-[11px] text-amber-700">
                              {f.advertencias.map((adv, i) => (
                                <li key={i} className="flex items-start gap-1">
                                  <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                                  <span>{adv}</span>
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <span className="inline-flex items-center gap-1 font-semibold text-emerald-700">
                              <CheckCircle2 className="h-3.5 w-3.5" /> OK
                            </span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50 px-6 py-4">
          <div className="text-xs text-slate-600">
            {preview ? (
              preview.errores_count > 0 ? (
                <span className="font-semibold text-red-700">
                  Corrige los {preview.errores_count} error(es) en el archivo antes de confirmar.
                </span>
              ) : (
                <span className="font-semibold text-emerald-700">
                  Todo validado: listo para aplicar en una transacción atómica.
                </span>
              )
            ) : (
              <span>Sube un archivo .csv o .xlsx para ver la vista previa validada.</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={cerrarModal}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              Cancelar
            </button>
            <button
              type="button"
              disabled={
                !preview ||
                preview.errores_count > 0 ||
                preview.validas_count === 0 ||
                confirmando
              }
              onClick={() => void confirmarCarga()}
              className="inline-flex items-center gap-2 rounded-xl bg-[#1F3673] px-5 py-2 text-xs font-bold text-white hover:bg-[#152652] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {confirmando ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <CheckCircle2 className="h-4 w-4 text-[#0FA8E0]" />
              )}
              Confirmar Carga Masiva
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
