"use client";

import React, { useEffect, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, FileSpreadsheet, PlusCircle, Upload } from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import { ErrorApi, solicitarApi, subirArchivoApi } from "@/servicios/api";
import type {
  InstrumentoFinanciero,
  ResultadoConciliacion,
} from "@/tipos/finanzas";

export default function PaginaConciliacion() {
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [instrumentoId, setInstrumentoId] = useState("");
  const [resultado, setResultado] = useState<ResultadoConciliacion | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [pestana, setPestana] = useState<
    "cuadrados" | "sin_banco" | "sin_sistema"
  >("cuadrados");
  const [cargando, setCargando] = useState(false);
  const [conciliandoId, setConciliandoId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  useEffect(() => {
    void solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos?solo_liquidos=true")
      .then((lista) => {
        setInstrumentos(lista);
        if (lista[0]) setInstrumentoId(String(lista[0].id));
      })
      .catch(() => {});
  }, []);

  const importarExtracto = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const archivo = e.target.files?.[0];
    if (!archivo || !instrumentoId) return;
    setError(null);
    setExito(null);
    setCargando(true);
    try {
      const form = new FormData();
      form.append("instrumento_id", instrumentoId);
      form.append("archivo", archivo);
      const resp = await subirArchivoApi<ResultadoConciliacion>(
        "/api/finanzas/conciliacion/importar",
        form
      );
      setResultado(resp);
      setExito(
        `Extracto procesado: ${resp.cuadrados.length} cuadrados automáticamente.`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo importar el extracto bancario."
      );
    } finally {
      setCargando(false);
      e.target.value = "";
    }
  };

  const listaActiva = useMemo(() => {
    if (!resultado) return [];
    const base =
      pestana === "cuadrados"
        ? resultado.cuadrados
        : pestana === "sin_banco"
        ? resultado.registrados_sin_banco
        : resultado.en_banco_sin_registrar;
    const q = busqueda.trim().toLowerCase();
    if (!q) return base;
    return base.filter((item) =>
      JSON.stringify(item).toLowerCase().includes(q)
    );
  }, [resultado, pestana, busqueda]);

  const totalActiva = resultado
    ? pestana === "cuadrados"
      ? resultado.cuadrados.length
      : pestana === "sin_banco"
      ? resultado.registrados_sin_banco.length
      : resultado.en_banco_sin_registrar.length
    : 0;

  const registrarYConciliar = async (item: Record<string, unknown>) => {
    const extId = Number(item.extracto_id ?? item.id ?? 0);
    if (!extId) return;
    setError(null);
    setExito(null);
    setConciliandoId(extId);
    try {
      const montoNum = Number(item.monto_con_signo ?? item.monto ?? 0);
      const resp = await solicitarApi<{ pago_id: number }>(
        `/api/finanzas/conciliacion/extractos/${extId}/registrar-y-conciliar`,
        {
          method: "POST",
          body: JSON.stringify({
            categoria: montoNum < 0 ? "COMISION_BANCARIA" : "INGRESO_BANCARIO",
            nota: String(item.descripcion || item.referencia || `Extracto #${extId}`),
            registrar_como_gasto: montoNum < 0,
          }),
        }
      );
      setResultado((prev) => {
        if (!prev) return prev;
        const movido = prev.en_banco_sin_registrar.find(
          (x) => x.extracto_id === extId
        );
        return {
          ...prev,
          en_banco_sin_registrar: prev.en_banco_sin_registrar.filter(
            (x) => x.extracto_id !== extId
          ),
          cuadrados: movido
            ? [
                {
                  pago_id: resp.pago_id,
                  extracto_id: extId,
                  referencia: movido.referencia,
                  monto: movido.monto,
                },
                ...prev.cuadrados,
              ]
            : prev.cuadrados,
        };
      });
      setExito(`Movimiento #${extId} registrado y conciliado automáticamente.`);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar y conciliar el movimiento."
      );
    } finally {
      setConciliandoId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900 flex items-center gap-2">
            <FileSpreadsheet className="w-6 h-6 text-[#003566]" />
            Conciliación Bancaria (CSV / Excel)
          </h2>
          <p className="text-sm text-slate-500">
            Cruce automático por instrumento, referencia y monto.
          </p>
        </div>

        <div className="flex flex-wrap gap-2 items-center">
          <select
            value={instrumentoId}
            onChange={(e) => setInstrumentoId(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
          >
            {instrumentos.map((i) => (
              <option key={i.id} value={i.id}>
                {i.nombre} ({i.moneda})
              </option>
            ))}
          </select>

          <label className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#003566] text-white text-sm font-bold cursor-pointer">
            <Upload className="w-4 h-4" />
            <span>{cargando ? "Procesando..." : "Importar Extracto"}</span>
            <input
              type="file"
              accept=".csv,.xlsx"
              onChange={importarExtracto}
              className="hidden"
            />
          </label>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {resultado ? (
        <div className="space-y-4">
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setPestana("cuadrados")}
              className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                pestana === "cuadrados"
                  ? "bg-emerald-600 text-white"
                  : "bg-white border border-slate-200"
              }`}
            >
              Cuadrados ({resultado.cuadrados.length})
            </button>
            <button
              type="button"
              onClick={() => setPestana("sin_banco")}
              className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                pestana === "sin_banco"
                  ? "bg-amber-600 text-white"
                  : "bg-white border border-slate-200"
              }`}
            >
              Faltan en banco ({resultado.registrados_sin_banco.length})
            </button>
            <button
              type="button"
              onClick={() => setPestana("sin_sistema")}
              className={`px-4 py-2 rounded-xl text-xs font-bold cursor-pointer ${
                pestana === "sin_sistema"
                  ? "bg-red-600 text-white"
                  : "bg-white border border-slate-200"
              }`}
            >
              Faltan en sistema ({resultado.en_banco_sin_registrar.length})
            </button>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3 text-xs">
            <BuscadorTabla
              valor={busqueda}
              alCambiar={setBusqueda}
              placeholder="Buscar por referencia, monto, fecha o descripción..."
              totalRegistros={totalActiva}
              totalFiltrados={listaActiva.length}
            />
            {listaActiva.length === 0 ? (
              <p className="py-8 text-center text-sm text-slate-500">
                No hay movimientos en esta pestaña.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="bg-[#EEF4FB] text-[#1F3673] uppercase">
                    <tr>
                      <th className="px-3 py-2.5">Fecha</th>
                      <th className="px-3 py-2.5">Referencia</th>
                      <th className="px-3 py-2.5">Descripción / Nota</th>
                      <th className="px-3 py-2.5 text-right">Monto</th>
                      {pestana === "sin_sistema" && (
                        <th className="px-3 py-2.5 text-right">Acción Rápida</th>
                      )}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {listaActiva.map((raw, idx) => {
                      const item = raw as Record<string, unknown>;
                      const extId = Number(item.extracto_id ?? item.id ?? 0);
                      const monto = Number(item.monto_con_signo ?? item.monto ?? item.monto_moneda_origen ?? 0);
                      return (
                        <tr key={extId || idx} className="hover:bg-[#EEF4FB]/40">
                          <td className="px-3 py-2.5 font-semibold text-slate-800 whitespace-nowrap">
                            {String(item.fecha ?? "—")}
                          </td>
                          <td className="px-3 py-2.5 font-mono text-slate-700">
                            {String(item.referencia ?? "—")}
                          </td>
                          <td className="px-3 py-2.5 text-slate-600 max-w-md truncate">
                            {String(item.descripcion ?? item.nota ?? item.concepto ?? "—")}
                          </td>
                          <td
                            className={`px-3 py-2.5 text-right font-bold tabular-nums whitespace-nowrap ${
                              monto < 0 ? "text-rose-700" : "text-emerald-700"
                            }`}
                          >
                            {monto.toLocaleString("es-VE", {
                              minimumFractionDigits: 2,
                              maximumFractionDigits: 2,
                            })}
                          </td>
                          {pestana === "sin_sistema" && (
                            <td className="px-3 py-2.5 text-right whitespace-nowrap">
                              {extId > 0 && (
                                <button
                                  type="button"
                                  disabled={conciliandoId === extId}
                                  onClick={() => void registrarYConciliar(item)}
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#1F3673] hover:bg-[#152652] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
                                >
                                  <PlusCircle className="w-3.5 h-3.5" />
                                  {conciliandoId === extId
                                    ? "Conciliando..."
                                    : "+ Registrar y Conciliar"}
                                </button>
                              )}
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-sm text-slate-500">
          Selecciona un instrumento bancario y sube un extracto CSV o Excel para
          iniciar el cruce automático.
        </div>
      )}
    </div>
  );
}
