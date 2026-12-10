"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  PackageCheck,
  Plus,
  QrCode,
  RefreshCw,
  ScanBarcode,
  Trash2,
} from "lucide-react";
import {
  ErrorApi,
  abrirPdfEnPestanaApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import { suscribirEscaneoMovil } from "@/lib/escanerBus";
import type { Sucursal } from "@/tipos/dominio";

interface EquipoEnTransitoCompra {
  id: number;
  serial: string;
  modelo: string;
  configuracion: string;
  categoria: string;
  precio_promo_usd: number;
  costo_compra_usd?: number;
}

interface CompraPendienteRecepcion {
  id: number;
  numero_compra: string;
  origen: string;
  proveedor: string;
  fecha: string;
  factura_orden: string;
  estado: string;
  cantidad_equipos_esperados: number;
  equipos_recibidos: number;
  equipos_pendientes: number;
  equipos_en_transito: EquipoEnTransitoCompra[];
  monto_mercancia_usd?: number;
  envio_usd?: number;
  otros_gastos_usd?: number;
  nota: string;
}

interface FilaEquipoRecibir {
  serial: string;
  modelo: string;
  ram: string;
  almacenamiento: string;
  estado_inicial: string;
  observaciones_llegada: string;
  es_precargado: boolean;
}

interface ResultadoRecepcionParcial {
  compra_id: number;
  numero_compra: string;
  estado_compra: string;
  equipos_recibidos: number;
  equipos_descartados: number;
  restantes_en_transito: number;
  flete_prorrateado_usd: number;
  seriales: string[];
}

export default function PanelRecepcionCompras() {
  const [compras, setCompras] = useState<CompraPendienteRecepcion[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<ResultadoRecepcionParcial | null>(
    null
  );

  const [compraId, setCompraId] = useState<string>("");
  const [sucursalId, setSucursalId] = useState<string>("");
  const [envioAdicional, setEnvioAdicional] = useState<string>("0");
  const [notaRecepcion, setNotaRecepcion] = useState<string>("");
  const [cerrarCompra, setCerrarCompra] = useState<boolean>(false);

  const [inputSerial, setInputSerial] = useState<string>("");
  const [inputModelo, setInputModelo] = useState<string>("");
  const [inputRam, setInputRam] = useState<string>("");
  const [inputDisco, setInputDisco] = useState<string>("");
  const [estadoInicialDef, setEstadoInicialDef] =
    useState<string>("POR_PREPARAR");

  const [equiposLista, setEquiposLista] = useState<FilaEquipoRecibir[]>([]);
  const [serialesDescartar, setSerialesDescartar] = useState<string[]>([]);
  const [procesando, setProcesando] = useState(false);

  const inputSerialRef = useRef<HTMLInputElement>(null);

  const cargarDatos = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [respCompras, respSuc] = await Promise.all([
        solicitarApi<CompraPendienteRecepcion[]>(
          "/api/logistica/compras/pendientes-recepcion"
        ),
        solicitarApi<Sucursal[]>("/api/sucursales"),
      ]);
      setCompras(respCompras);
      setSucursales(respSuc);
      if (!sucursalId && respSuc.length > 0) {
        const almacen =
          respSuc.find((s) => s.nombre.toLowerCase().includes("cristal")) ||
          respSuc[0];
        setSucursalId(String(almacen.id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las compras pendientes de recepción."
      );
    } finally {
      setCargando(false);
    }
  }, [sucursalId]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  const compraActual = compras.find((c) => String(c.id) === compraId) || null;

  const agregarSerialALista = useCallback(
    (serialCrudo: string, modeloManual?: string) => {
      const sn = serialCrudo.trim().replace(/\s+/g, "").toUpperCase();
      if (!sn) return;
      if (equiposLista.some((e) => e.serial === sn)) {
        setInputSerial("");
        return;
      }
      const precargado = compraActual?.equipos_en_transito.find(
        (e) => e.serial.toUpperCase() === sn
      );
      setSerialesDescartar((prev) => prev.filter((x) => x !== sn));
      setEquiposLista((prev) => [
        ...prev,
        {
          serial: sn,
          modelo: precargado?.modelo || modeloManual?.trim() || inputModelo.trim(),
          ram: inputRam.trim(),
          almacenamiento: inputDisco.trim(),
          estado_inicial: estadoInicialDef,
          observaciones_llegada: "",
          es_precargado: Boolean(precargado),
        },
      ]);
      setInputSerial("");
      inputSerialRef.current?.focus();
    },
    [compraActual, equiposLista, inputModelo, inputRam, inputDisco, estadoInicialDef]
  );

  // Escáner QR Móvil -> Windows
  useEffect(() => {
    return suscribirEscaneoMovil((serial) => {
      if (compraId) {
        agregarSerialALista(serial);
      }
    });
  }, [compraId, agregarSerialALista]);

  const confirmarRecepcion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!compraId) {
      setError("Selecciona la compra que deseas recibir.");
      return;
    }
    if (!sucursalId) {
      setError("Selecciona la sucursal o almacén destino.");
      return;
    }
    if (equiposLista.length === 0 && serialesDescartar.length === 0) {
      setError(
        "Escanea o selecciona al menos un equipo para recibir (o marca seriales EN_TRANSITO a descartar)."
      );
      return;
    }
    setProcesando(true);
    setError(null);
    setResultado(null);
    try {
      const resp = await solicitarApi<ResultadoRecepcionParcial>(
        `/api/logistica/compras/${compraId}/recibir`,
        {
          method: "POST",
          body: JSON.stringify({
            sucursal_destino_id: Number(sucursalId),
            cerrar_compra: cerrarCompra,
            envio_adicional_usd: Number(envioAdicional || 0),
            nota_recepcion: notaRecepcion.trim(),
            equipos: equiposLista.map((eq) => ({
              serial: eq.serial,
              modelo: eq.modelo,
              ram: eq.ram,
              almacenamiento: eq.almacenamiento,
              estado_inicial: eq.estado_inicial,
              observaciones_llegada: eq.observaciones_llegada,
            })),
            seriales_descartar: serialesDescartar,
          }),
        }
      );
      setResultado(resp);
      setEquiposLista([]);
      setSerialesDescartar([]);
      setEnvioAdicional("0");
      setNotaRecepcion("");
      setCerrarCompra(false);
      await cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la recepción parcial."
      );
    } finally {
      setProcesando(false);
    }
  };

  return (
    <div className="space-y-5">
      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {resultado && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-2xl p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-emerald-800 font-bold text-sm">
              <CheckCircle2 className="w-5 h-5" />
              <span>
                Compra {resultado.numero_compra} →{" "}
                <strong>{resultado.estado_compra}</strong> ·{" "}
                {resultado.equipos_recibidos} recibido(s)
                {resultado.equipos_descartados > 0
                  ? ` · ${resultado.equipos_descartados} descartado(s)`
                  : ""}
                {resultado.restantes_en_transito > 0
                  ? ` · ${resultado.restantes_en_transito} aún EN_TRANSITO`
                  : ""}
                {" · "}Flete prorrateado:{" "}
                {formatearUsd(resultado.flete_prorrateado_usd)}/eq
              </span>
            </div>
            <button
              type="button"
              onClick={() =>
                void abrirPdfEnPestanaApi(
                  `/api/compras/${resultado.compra_id}/etiquetas-pdf?formato=termica`
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer"
            >
              <QrCode className="w-3.5 h-3.5" />
              Imprimir Etiquetas 50×30mm
            </button>
          </div>
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-black text-[#1F3673]">
              Recepción Parcial o Total de Compras (Escáner 1 a 1)
            </h3>
            <p className="text-xs text-slate-500">
              Confirma seriales precargados EN_TRANSITO, ingresa seriales nuevos/distintos,
              suma envíos progresivos y prorratea flete automáticamente.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void cargarDatos()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Actualizar
          </button>
        </div>

        {cargando ? (
          <div className="h-28 rounded-xl bg-slate-100 animate-pulse" />
        ) : compras.length === 0 ? (
          <div className="text-center py-8 space-y-2">
            <PackageCheck className="w-10 h-10 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-600">
              No hay compras pendientes ni en recepción parcial.
            </p>
          </div>
        ) : (
          <form onSubmit={confirmarRecepcion} className="space-y-5">
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Compra pendiente / parcial
                </label>
                <select
                  required
                  value={compraId}
                  onChange={(e) => {
                    setCompraId(e.target.value);
                    setEquiposLista([]);
                    setSerialesDescartar([]);
                  }}
                  className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Seleccionar compra...</option>
                  {compras.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.numero_compra} · {c.proveedor} ({c.estado} ·{" "}
                      {c.equipos_recibidos} rec / {c.equipos_pendientes} pend)
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Sucursal / Almacén destino
                </label>
                <select
                  required
                  value={sucursalId}
                  onChange={(e) => setSucursalId(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Seleccionar almacén...</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Envío adicional de esta entrega (USD)
                </label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={envioAdicional}
                  onChange={(e) => setEnvioAdicional(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm"
                  placeholder="0.00"
                />
              </div>
            </div>

            {compraActual && compraActual.equipos_en_transito.length > 0 && (
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 space-y-2">
                <p className="text-xs font-bold text-[#1F3673]">
                  Equipos precargados EN_TRANSITO en {compraActual.numero_compra} (
                  {compraActual.equipos_en_transito.length}):
                </p>
                <div className="flex flex-wrap gap-2">
                  {compraActual.equipos_en_transito.map((eq) => {
                    const yaAgregado = equiposLista.some(
                      (x) => x.serial === eq.serial.toUpperCase()
                    );
                    const marcadoDescartar = serialesDescartar.includes(
                      eq.serial.toUpperCase()
                    );
                    return (
                      <div
                        key={eq.id}
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs ${
                          yaAgregado
                            ? "border-emerald-300 bg-emerald-50 text-emerald-800"
                            : marcadoDescartar
                            ? "border-red-300 bg-red-50 text-red-700 line-through"
                            : "border-slate-300 bg-white text-slate-700"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => agregarSerialALista(eq.serial, eq.modelo)}
                          className="font-mono font-bold hover:underline cursor-pointer"
                          title="Marcar como recibido"
                        >
                          {eq.serial}
                        </button>
                        {eq.modelo && (
                          <span className="text-[11px] opacity-75">
                            ({eq.modelo})
                          </span>
                        )}
                        {!yaAgregado && (
                          <button
                            type="button"
                            onClick={() =>
                              setSerialesDescartar((prev) =>
                                prev.includes(eq.serial.toUpperCase())
                                  ? prev.filter((x) => x !== eq.serial.toUpperCase())
                                  : [...prev, eq.serial.toUpperCase()]
                              )
                            }
                            title="Quitar equipo EN_TRANSITO no recibido"
                            className="text-red-500 hover:text-red-700 cursor-pointer ml-1"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {compraActual && (
              <div className="rounded-xl border border-[#1F3673]/20 bg-[#EEF4FB]/50 p-4 space-y-3">
                <div className="flex items-center gap-2 text-xs font-bold text-[#1F3673]">
                  <ScanBarcode className="w-4 h-4" />
                  <span>
                    Escanea o escribe el serial (compatible con Escáner QR Móvil)
                  </span>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-6 gap-2">
                  <input
                    ref={inputSerialRef}
                    type="text"
                    value={inputSerial}
                    onChange={(e) => setInputSerial(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        agregarSerialALista(inputSerial);
                      }
                    }}
                    placeholder="Serial..."
                    className="md:col-span-2 px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm font-mono uppercase"
                  />
                  <input
                    type="text"
                    value={inputModelo}
                    onChange={(e) => setInputModelo(e.target.value)}
                    placeholder="Modelo (si es serial nuevo)"
                    className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm"
                  />
                  <input
                    type="text"
                    value={inputRam}
                    onChange={(e) => setInputRam(e.target.value)}
                    placeholder="RAM (ej. 8GB)"
                    className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-sm"
                  />
                  <select
                    value={estadoInicialDef}
                    onChange={(e) => setEstadoInicialDef(e.target.value)}
                    className="px-2.5 py-2 rounded-xl border border-slate-300 bg-white text-xs font-bold"
                  >
                    <option value="POR_PREPARAR">Por Preparar</option>
                    <option value="LISTO">Listo (POS)</option>
                    <option value="HOSPITAL">Hospital</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => agregarSerialALista(inputSerial)}
                    className="inline-flex items-center justify-center gap-1 px-3 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer"
                  >
                    <Plus className="w-4 h-4" />
                    Agregar
                  </button>
                </div>

                {equiposLista.length > 0 && (
                  <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-500 uppercase">
                        <tr>
                          <th className="px-3 py-2">Serial</th>
                          <th className="px-3 py-2">Modelo</th>
                          <th className="px-3 py-2">Estado inicial</th>
                          <th className="px-3 py-2">Origen</th>
                          <th className="px-3 py-2 text-right">Quitar</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {equiposLista.map((eq) => (
                          <tr key={eq.serial}>
                            <td className="px-3 py-2 font-mono font-bold">
                              {eq.serial}
                            </td>
                            <td className="px-3 py-2">{eq.modelo || "—"}</td>
                            <td className="px-3 py-2">{eq.estado_inicial}</td>
                            <td className="px-3 py-2">
                              <span
                                className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                  eq.es_precargado
                                    ? "bg-blue-50 text-blue-700"
                                    : "bg-amber-50 text-amber-800"
                                }`}
                              >
                                {eq.es_precargado ? "Precargado" : "Serial nuevo"}
                              </span>
                            </td>
                            <td className="px-3 py-2 text-right">
                              <button
                                type="button"
                                onClick={() =>
                                  setEquiposLista((prev) =>
                                    prev.filter((x) => x.serial !== eq.serial)
                                  )
                                }
                                className="text-red-600 hover:underline font-bold cursor-pointer"
                              >
                                Quitar
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-4 pt-2 border-t border-slate-100">
              <div className="flex flex-wrap items-center gap-4">
                <input
                  type="text"
                  value={notaRecepcion}
                  onChange={(e) => setNotaRecepcion(e.target.value)}
                  placeholder="Nota opcional de esta recepción..."
                  className="px-3 py-2 rounded-xl border border-slate-300 text-xs w-64"
                />
                <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={cerrarCompra}
                    onChange={(e) => setCerrarCompra(e.target.checked)}
                  />
                  Marcar compra como RECIBIDA al confirmar (si no quedan EN_TRANSITO)
                </label>
              </div>
              <button
                type="submit"
                disabled={procesando || !compraId}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
              >
                <CheckCircle2 className="w-4 h-4" />
                {procesando
                  ? "Confirmando..."
                  : `Confirmar Recepción (${equiposLista.length} eq.)`}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
