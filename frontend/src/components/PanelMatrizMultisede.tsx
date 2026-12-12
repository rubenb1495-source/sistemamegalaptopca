"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Filter,
  Loader2,
  Package,
  Printer,
  QrCode,
  RefreshCw,
  Search,
  Truck,
  Warehouse,
  X,
} from "lucide-react";
import { ErrorApi, abrirPdfEnPestanaApi, solicitarApi } from "@/servicios/api";

export type TipoMatrizMultisede = "equipos" | "componentes" | "accesorios";

interface UbicacionMatriz {
  id: number;
  nombre: string;
  es_deposito: boolean;
  es_deposito_principal: boolean;
}

interface CeldaSede {
  disponibles: number;
  en_proceso: number;
}

interface SerialDetalle {
  id: number;
  serial: string;
  estado: string;
  estante_ubicacion: string;
  ubicacion_id: number;
  ubicacion_nombre: string;
  disponible: boolean;
}

interface TiendaFaltante {
  sucursal_id: number;
  nombre: string;
  disponibles: number;
}

interface FilaMatriz {
  id: string;
  articulo_id?: number;
  tipo: TipoMatrizMultisede;
  sku: string;
  producto: string;
  caracteristicas: string;
  stock_minimo: number;
  por_sede: Record<string, CeldaSede>;
  seriales_por_sede?: Record<string, SerialDetalle[]>;
  seriales_deposito_disponibles?: SerialDetalle[];
  total_disponibles: number;
  total_en_proceso: number;
  total_global: number;
  deposito_disponibles: number;
  tiendas_faltantes: TiendaFaltante[];
  estado_reposicion: "REPONER" | "COMPRAR" | "OK";
  deposito_origen_id: number | null;
  tienda_destino_sugerida_id: number | null;
}

interface RespuestaMatriz {
  tipo: TipoMatrizMultisede;
  solo_reponer: boolean;
  deposito_principal_id: number | null;
  ubicaciones: UbicacionMatriz[];
  resumen: {
    total_filas: number;
    reponer: number;
    comprar: number;
    ok: number;
  };
  filas: FilaMatriz[];
}

interface Props {
  tipo: TipoMatrizMultisede;
  alCompletarTraslado?: (mensaje: string) => void;
}

export default function PanelMatrizMultisede({
  tipo,
  alCompletarTraslado,
}: Props) {
  const [datos, setDatos] = useState<RespuestaMatriz | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [busqueda, setBusqueda] = useState("");
  const [soloReponer, setSoloReponer] = useState(false);
  const [expandidas, setExpandidas] = useState<Record<string, boolean>>({});

  // Modal rápido de Reposición / Traslado
  const [filaReponer, setFilaReponer] = useState<FilaMatriz | null>(null);
  const [origenId, setOrigenId] = useState<string>("");
  const [destinoId, setDestinoId] = useState<string>("");
  const [cantidadComp, setCantidadComp] = useState<string>("1");
  const [equiposSel, setEquiposSel] = useState<number[]>([]);
  const [notaTraslado, setNotaTraslado] = useState<string>("");
  const [enviandoTraslado, setEnviandoTraslado] = useState(false);

  const cargarMatriz = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set("tipo", tipo);
      if (soloReponer) params.set("solo_reponer", "true");
      if (busqueda.trim()) params.set("busqueda", busqueda.trim());
      const resp = await solicitarApi<RespuestaMatriz>(
        `/api/inventario/matriz-multisede?${params.toString()}`
      );
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar la matriz multi-sede."
      );
    } finally {
      setCargando(false);
    }
  }, [tipo, soloReponer, busqueda]);

  useEffect(() => {
    const t = setTimeout(() => {
      void cargarMatriz();
    }, 150);
    return () => clearTimeout(t);
  }, [cargarMatriz]);

  const toggleExpandir = (id: string) => {
    setExpandidas((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const abrirModalReponer = (fila: FilaMatriz) => {
    setError(null);
    setExito(null);
    setFilaReponer(fila);
    const orig =
      fila.deposito_origen_id ?? datos?.deposito_principal_id ?? "";
    const dest = fila.tienda_destino_sugerida_id ?? "";
    setOrigenId(orig ? String(orig) : "");
    setDestinoId(dest ? String(dest) : "");
    setCantidadComp("1");
    if (fila.tipo === "equipos") {
      const disp = fila.seriales_deposito_disponibles || [];
      setEquiposSel(disp.length > 0 ? [disp[0].id] : []);
    } else {
      setEquiposSel([]);
    }
    setNotaTraslado(`Reposición desde Matriz Multi-Sede (${fila.producto})`);
  };

  const enviarReposicion = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!filaReponer) return;
    setError(null);
    if (!origenId || !destinoId) {
      setError("Selecciona el depósito de origen y la tienda de destino.");
      return;
    }
    if (origenId === destinoId) {
      setError("El origen y el destino no pueden ser la misma ubicación.");
      return;
    }

    const payload: Record<string, unknown> = {
      origen_id: Number(origenId),
      destino_id: Number(destinoId),
      nota: notaTraslado.trim(),
    };

    if (filaReponer.tipo === "equipos") {
      if (equiposSel.length === 0) {
        setError("Selecciona al menos un serial disponible para trasladar.");
        return;
      }
      payload.equipos_ids = equiposSel;
      payload.componentes = [];
    } else {
      const cant = Math.max(1, Number(cantidadComp) || 1);
      payload.equipos_ids = [];
      payload.componentes = [
        { articulo_id: filaReponer.articulo_id, cantidad: cant },
      ];
    }

    setEnviandoTraslado(true);
    try {
      const creado = await solicitarApi<{ numero_traslado: string }>(
        "/api/logistica/traslados",
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );
      const msg = `Traslado de reposición ${creado.numero_traslado} creado (EN_TRANSITO).`;
      setFilaReponer(null);
      setExito(msg);
      alCompletarTraslado?.(msg);
      await cargarMatriz();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo crear el traslado de reposición."
      );
    } finally {
      setEnviandoTraslado(false);
    }
  };

  const ubicaciones = datos?.ubicaciones || [];
  const filas = datos?.filas || [];
  const resumen = datos?.resumen || {
    total_filas: 0,
    reponer: 0,
    comprar: 0,
    ok: 0,
  };

  const badgeSemaforo = (estado: FilaMatriz["estado_reposicion"]) => {
    if (estado === "REPONER") {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-black bg-amber-100 text-amber-800 border border-amber-300">
          <AlertTriangle className="w-3.5 h-3.5" />
          REPONER
        </span>
      );
    }
    if (estado === "COMPRAR") {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-black bg-rose-100 text-rose-900 border border-rose-300">
          <AlertCircle className="w-3.5 h-3.5" />
          COMPRAR
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 border border-emerald-200">
        <CheckCircle2 className="w-3.5 h-3.5" />
        OK
      </span>
    );
  };

  return (
    <div className="space-y-4">
      {/* Barra superior: búsqueda + filtro rápido 1 clic + resumen */}
      <div className="bg-white p-4 rounded-2xl border border-slate-200 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder={
                tipo === "equipos"
                  ? "Buscar modelo, características, serial o estante..."
                  : "Buscar por SKU, nombre o categoría..."
              }
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setSoloReponer((v) => !v)}
              className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-xs font-black transition cursor-pointer border ${
                soloReponer
                  ? "bg-amber-600 text-white border-amber-700 shadow-xs"
                  : "bg-amber-50 text-amber-900 border-amber-200 hover:bg-amber-100"
              }`}
            >
              <Filter className="w-3.5 h-3.5" />
              Ver solo faltantes por reponer
              <span
                className={`px-1.5 py-0.5 rounded-full text-[11px] font-mono ${
                  soloReponer
                    ? "bg-white/20 text-white"
                    : "bg-amber-200 text-amber-900"
                }`}
              >
                {resumen.reponer}
              </span>
            </button>

            <button
              type="button"
              onClick={() => void cargarMatriz()}
              title="Actualizar matriz"
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
              Actualizar
            </button>
          </div>
        </div>

        {/* Resumen Semáforo */}
        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100 text-xs">
          <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-700 font-bold">
            Total: {resumen.total_filas}
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-amber-100 text-amber-900 font-bold">
            Reponer: {resumen.reponer}
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-rose-100 text-rose-900 font-bold">
            Comprar (Agotado): {resumen.comprar}
          </span>
          <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-800 font-bold">
            OK: {resumen.ok}
          </span>
          {tipo === "equipos" && (
            <span className="ml-auto text-[11px] text-slate-500">
              Haz clic en cualquier modelo para ver seriales, estante y estado por sede.
            </span>
          )}
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Tabla Matriz */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden shadow-xs">
        {cargando && !datos ? (
          <div className="p-10 text-center text-slate-500 text-sm flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin" />
            Cargando matriz multi-sede...
          </div>
        ) : filas.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Package className="w-10 h-10 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-600">
              {soloReponer
                ? "Excelente: no hay faltantes pendientes por reponer desde el depósito."
                : "No se encontraron productos para esta vista."}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-4 py-3 min-w-[260px]">
                    {tipo === "equipos"
                      ? "Modelo y Características"
                      : "SKU / Producto"}
                  </th>
                  {ubicaciones.map((ub) => (
                    <th key={ub.id} className="px-3 py-3 text-center min-w-[115px]">
                      <div className="flex flex-col items-center gap-0.5">
                        <span className="font-bold text-slate-700">
                          {ub.nombre}
                        </span>
                        {ub.es_deposito && (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-[#EDF3FA] text-[#1F3673] text-[9px] font-black">
                            <Warehouse className="w-2.5 h-2.5" />
                            {ub.es_deposito_principal ? "DEPÓSITO PPAL" : "DEPÓSITO"}
                          </span>
                        )}
                      </div>
                    </th>
                  ))}
                  <th className="px-3 py-3 text-center">Total</th>
                  <th className="px-3 py-3 text-center">Estado</th>
                  <th className="px-4 py-3 text-right">Acción</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filas.map((fila) => {
                  const abierta = Boolean(expandidas[fila.id]);
                  const esEquipo = fila.tipo === "equipos";

                  return (
                    <React.Fragment key={fila.id}>
                      <tr
                        onClick={
                          esEquipo ? () => toggleExpandir(fila.id) : undefined
                        }
                        className={`transition ${
                          esEquipo ? "cursor-pointer hover:bg-slate-50" : "hover:bg-slate-50/60"
                        } ${abierta ? "bg-[#EDF3FA]/40" : ""}`}
                      >
                        <td className="px-4 py-3">
                          <div className="flex items-start gap-2">
                            {esEquipo && (
                              <span className="mt-0.5 text-slate-400">
                                {abierta ? (
                                  <ChevronDown className="w-4 h-4 text-[#1F3673]" />
                                ) : (
                                  <ChevronRight className="w-4 h-4" />
                                )}
                              </span>
                            )}
                            <div>
                              <div className="font-bold text-slate-900">
                                {fila.producto}
                              </div>
                              <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500 mt-0.5">
                                {fila.sku && (
                                  <span className="font-mono font-bold text-[#1F3673] bg-slate-100 px-1.5 py-0.5 rounded">
                                    {fila.sku}
                                  </span>
                                )}
                                {fila.caracteristicas && (
                                  <span>{fila.caracteristicas}</span>
                                )}
                              </div>
                            </div>
                          </div>
                        </td>

                        {ubicaciones.map((ub) => {
                          const celda = fila.por_sede[String(ub.id)] || {
                            disponibles: 0,
                            en_proceso: 0,
                          };
                          const faltaEnTiendaConDeposito =
                            !ub.es_deposito &&
                            celda.disponibles < fila.stock_minimo &&
                            fila.deposito_disponibles > 0;

                          return (
                            <td key={ub.id} className="px-3 py-3 text-center">
                              <div
                                className={`inline-flex flex-col items-center justify-center min-w-[54px] px-2.5 py-1 rounded-xl tabular-nums ${
                                  faltaEnTiendaConDeposito
                                    ? "bg-amber-50 border border-amber-300 text-amber-900"
                                    : celda.disponibles === 0
                                    ? "text-slate-400"
                                    : ub.es_deposito
                                    ? "bg-[#EDF3FA] text-[#1F3673] font-black"
                                    : "text-slate-900 font-black"
                                }`}
                              >
                                <span className="text-base leading-tight font-black">
                                  {celda.disponibles}
                                </span>
                                {esEquipo && celda.en_proceso > 0 && (
                                  <span className="text-[10px] font-bold text-sky-700 bg-sky-100 px-1.5 py-0.2 rounded-full mt-0.5">
                                    +{celda.en_proceso} prep.
                                  </span>
                                )}
                              </div>
                            </td>
                          );
                        })}

                        <td className="px-3 py-3 text-center tabular-nums">
                          <div className="font-black text-slate-900 text-base">
                            {fila.total_disponibles}
                          </div>
                          {esEquipo && fila.total_en_proceso > 0 && (
                            <div className="text-[10px] font-semibold text-slate-500">
                              +{fila.total_en_proceso} proc.
                            </div>
                          )}
                        </td>

                        <td className="px-3 py-3 text-center">
                          {badgeSemaforo(fila.estado_reposicion)}
                        </td>

                        <td
                          className="px-4 py-3 text-right whitespace-nowrap"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <div className="inline-flex items-center justify-end gap-1.5 flex-wrap">
                            {!esEquipo && fila.articulo_id && (
                              <>
                                <button
                                  type="button"
                                  onClick={() =>
                                    void abrirPdfEnPestanaApi(
                                      `/api/inventario/articulos/${fila.articulo_id}/etiqueta-pdf?formato=termica&copias=1`
                                    )
                                  }
                                  title="Imprimir etiqueta térmica 50×30mm con QR del SKU"
                                  className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-[#1F3673] hover:text-white text-xs font-bold text-[#1F3673] transition-colors cursor-pointer"
                                >
                                  <Printer className="w-3.5 h-3.5" />
                                  QR 50×30
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    void abrirPdfEnPestanaApi(
                                      `/api/inventario/articulos/${fila.articulo_id}/etiqueta-pdf?formato=carta&copias=1`
                                    )
                                  }
                                  title="Imprimir etiqueta en hoja Carta con QR del SKU"
                                  className="inline-flex items-center gap-1 px-2 py-1.5 rounded-lg border border-slate-200 bg-slate-50 hover:bg-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
                                >
                                  Carta
                                </button>
                              </>
                            )}
                            {fila.estado_reposicion === "REPONER" ? (
                              <button
                                type="button"
                                onClick={() => abrirModalReponer(fila)}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold shadow-xs cursor-pointer"
                              >
                                <Truck className="w-3.5 h-3.5" />
                                Reponer / Trasladar
                              </button>
                            ) : esEquipo ? (
                              <button
                                type="button"
                                onClick={() => toggleExpandir(fila.id)}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-[#1F3673] hover:text-white text-xs font-bold text-[#1F3673] transition-colors cursor-pointer"
                                title="Desplegar seriales para imprimir QR"
                              >
                                <QrCode className="w-3.5 h-3.5" />
                                Seriales / QR
                              </button>
                            ) : null}
                          </div>
                        </td>
                      </tr>

                      {/* Fila desplegable en Equipos: seriales + estante + estado por sede */}
                      {esEquipo && abierta && (
                        <tr className="bg-slate-50/90">
                          <td
                            colSpan={ubicaciones.length + 4}
                            className="px-6 py-4 border-t border-slate-200/70"
                          >
                            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                              {ubicaciones.map((ub) => {
                                const lista =
                                  fila.seriales_por_sede?.[String(ub.id)] || [];
                                if (lista.length === 0) return null;
                                return (
                                  <div
                                    key={ub.id}
                                    className="bg-white rounded-xl border border-slate-200 p-3 space-y-2"
                                  >
                                    <div className="flex items-center justify-between text-xs font-black text-[#1F3673] border-b border-slate-100 pb-1.5">
                                      <span>{ub.nombre}</span>
                                      <span className="font-mono text-slate-500">
                                        {lista.length} und.
                                      </span>
                                    </div>
                                    <div className="space-y-1.5 max-h-48 overflow-y-auto">
                                      {lista.map((s) => (
                                        <div
                                          key={s.id}
                                          className="flex items-center justify-between gap-2 text-xs py-1 px-2 rounded-lg bg-slate-50"
                                        >
                                          <div className="flex items-center gap-2 min-w-0">
                                            <Link
                                              href={`/dashboard/logistica/trazabilidad?serial=${encodeURIComponent(
                                                s.serial
                                              )}`}
                                              className="font-mono font-bold text-[#1F3673] hover:underline inline-flex items-center gap-1"
                                            >
                                              {s.serial}
                                              <ExternalLink className="w-3 h-3" />
                                            </Link>
                                            {s.estante_ubicacion && (
                                              <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 font-mono text-[10px] font-bold">
                                                {s.estante_ubicacion}
                                              </span>
                                            )}
                                          </div>
                                          <div className="flex items-center gap-1 shrink-0">
                                            <button
                                              type="button"
                                              onClick={() =>
                                                void abrirPdfEnPestanaApi(
                                                  `/api/inventario/equipos/${encodeURIComponent(
                                                    s.serial
                                                  )}/etiqueta-pdf?formato=termica&tipo=recepcion`
                                                )
                                              }
                                              title="Imprimir etiqueta QR Recepción 50×30mm"
                                              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded border border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-600 hover:text-white text-[10px] font-bold cursor-pointer"
                                            >
                                              <QrCode className="w-2.5 h-2.5" />
                                              Recep.
                                            </button>
                                            <button
                                              type="button"
                                              onClick={() =>
                                                void abrirPdfEnPestanaApi(
                                                  `/api/inventario/equipos/${encodeURIComponent(
                                                    s.serial
                                                  )}/etiqueta-pdf?formato=termica&tipo=final`
                                                )
                                              }
                                              title="Imprimir etiqueta QR Final 50×30mm"
                                              className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded border border-slate-300 bg-white text-[#1F3673] hover:bg-[#1F3673] hover:text-white text-[10px] font-bold cursor-pointer"
                                            >
                                              <QrCode className="w-2.5 h-2.5" />
                                              Final
                                            </button>
                                            <span
                                              className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                                                s.disponible
                                                  ? "bg-emerald-100 text-emerald-800"
                                                  : "bg-amber-100 text-amber-800"
                                              }`}
                                            >
                                              {s.estado}
                                            </span>
                                          </div>
                                        </div>
                                      ))}
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal Rápido: Reponer / Trasladar */}
      {filaReponer && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-lg font-black text-[#1F3673] flex items-center gap-2">
                  <Truck className="w-5 h-5 text-amber-600" />
                  Reponer / Nuevo Traslado
                </h3>
                <p className="text-xs text-slate-600 mt-0.5">
                  {filaReponer.sku ? `${filaReponer.sku} · ` : ""}
                  {filaReponer.producto}
                  {filaReponer.caracteristicas
                    ? ` (${filaReponer.caracteristicas})`
                    : ""}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setFilaReponer(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={enviarReposicion} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Origen (Depósito)
                  </label>
                  <select
                    required
                    value={origenId}
                    onChange={(e) => setOrigenId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar origen...</option>
                    {ubicaciones.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.nombre} (disp:{" "}
                        {filaReponer.por_sede[String(u.id)]?.disponibles ?? 0})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Destino (Tienda faltante)
                  </label>
                  <select
                    required
                    value={destinoId}
                    onChange={(e) => setDestinoId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar destino...</option>
                    {ubicaciones
                      .filter((u) => String(u.id) !== origenId)
                      .map((u) => (
                        <option key={u.id} value={u.id}>
                          {u.nombre} (actual:{" "}
                          {filaReponer.por_sede[String(u.id)]?.disponibles ?? 0})
                        </option>
                      ))}
                  </select>
                </div>
              </div>

              {filaReponer.tipo === "equipos" ? (
                <div className="space-y-1.5">
                  <label className="block text-xs font-bold text-slate-700">
                    Seriales disponibles en origen ({equiposSel.length} seleccionados)
                  </label>
                  <div className="max-h-40 overflow-y-auto border border-slate-200 rounded-xl p-2 space-y-1 bg-slate-50">
                    {(
                      filaReponer.seriales_por_sede?.[origenId] ||
                      filaReponer.seriales_deposito_disponibles ||
                      []
                    )
                      .filter((s) => s.disponible)
                      .map((s) => {
                        const checked = equiposSel.includes(s.id);
                        return (
                          <label
                            key={s.id}
                            className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-white border border-slate-200 text-xs cursor-pointer"
                          >
                            <span className="inline-flex items-center gap-2 font-mono font-bold text-slate-800">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={(e) =>
                                  setEquiposSel((prev) =>
                                    e.target.checked
                                      ? [...prev, s.id]
                                      : prev.filter((id) => id !== s.id)
                                  )
                                }
                              />
                              {s.serial}
                            </span>
                            {s.estante_ubicacion && (
                              <span className="text-[10px] font-mono text-indigo-700 bg-indigo-50 px-1.5 py-0.5 rounded">
                                Estante {s.estante_ubicacion}
                              </span>
                            )}
                          </label>
                        );
                      })}
                  </div>
                </div>
              ) : (
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Cantidad a trasladar (máx. disponible:{" "}
                    {filaReponer.por_sede[origenId]?.disponibles ??
                      filaReponer.deposito_disponibles}
                    )
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={Math.max(
                      1,
                      filaReponer.por_sede[origenId]?.disponibles ??
                        filaReponer.deposito_disponibles
                    )}
                    required
                    value={cantidadComp}
                    onChange={(e) => setCantidadComp(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
              )}

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nota de despacho
                </label>
                <input
                  type="text"
                  value={notaTraslado}
                  onChange={(e) => setNotaTraslado(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setFilaReponer(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={enviandoTraslado}
                  className="px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
                >
                  {enviandoTraslado
                    ? "Creando traslado..."
                    : "Confirmar Reposición"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
