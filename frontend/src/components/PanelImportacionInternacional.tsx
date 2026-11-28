"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  CheckCircle2,
  Globe2,
  PackageCheck,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface CompraIntlResumen {
  id: number;
  numero_compra: string;
  fecha: string;
  proveedor: string;
  factura_orden: string;
  descripcion_lote: string;
  cantidad_equipos_esperados: number;
  equipos_recibidos: number;
  equipos_pendientes: number;
  estado: string;
  estado_etiqueta: string;
  monto_mercancia_usd?: number;
  taxes_usd?: number;
  envio_miami_usd?: number;
  subtotal_miami_usd?: number;
  envio_venezuela_usd?: number;
  costo_total_aterrizado_usd?: number;
}

interface FilaRecepcion {
  serial: string;
  modelo: string;
  configuracion: string;
  grado_estetico: string;
  ubicacion_id: string;
  proceso_inicial: "REVISION" | "PREPARACION" | "HOSPITAL" | "CEMENTERIO";
  primer_costo_usd: string;
  precio_promo_usd: string;
  nota: string;
}

export default function PanelImportacionInternacional({
  sucursales,
}: {
  sucursales: Sucursal[];
}) {
  const [lotes, setLotes] = useState<CompraIntlResumen[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [creando, setCreando] = useState(false);

  // Formulario nuevo lote internacional sin seriales
  const [proveedorNombre, setProveedorNombre] = useState("");
  const [facturaOrden, setFacturaOrden] = useState("");
  const [descripcionLote, setDescripcionLote] = useState("");
  const [cantidadEsperada, setCantidadEsperada] = useState("1");
  const [montoCompra, setMontoCompra] = useState("");
  const [taxesUsd, setTaxesUsd] = useState("0");
  const [envioMiami, setEnvioMiami] = useState("0");
  const [trackingGuia, setTrackingGuia] = useState("");

  // Modal recepción en Venezuela
  const [loteRecibir, setLoteRecibir] = useState<CompraIntlResumen | null>(null);
  const [envioVenezuela, setEnvioVenezuela] = useState("0");
  const [filasRec, setFilasRec] = useState<FilaRecepcion[]>([]);
  const [recibiendo, setRecibiendo] = useState(false);

  const cargarLotes = useCallback(async () => {
    try {
      const data = await solicitarApi<CompraIntlResumen[]>(
        "/api/logistica/compras/internacionales"
      );
      setLotes(data);
    } catch {
      setLotes([]);
    }
  }, []);

  useEffect(() => {
    void cargarLotes();
  }, [cargarLotes]);

  const subtotalMiamiLive = useMemo(() => {
    const m = Number(montoCompra || 0);
    const t = Number(taxesUsd || 0);
    const e = Number(envioMiami || 0);
    return (Number.isFinite(m) ? m : 0) + (Number.isFinite(t) ? t : 0) + (Number.isFinite(e) ? e : 0);
  }, [montoCompra, taxesUsd, envioMiami]);

  const crearLote = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setCreando(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<CompraIntlResumen>(
        "/api/logistica/compras/internacional",
        {
          method: "POST",
          body: JSON.stringify({
            proveedor_nombre: proveedorNombre.trim(),
            factura_orden: facturaOrden.trim(),
            descripcion_lote: descripcionLote.trim(),
            cantidad_equipos_esperados: Number(cantidadEsperada),
            monto_mercancia_usd: Number(montoCompra),
            taxes_usd: Number(taxesUsd || 0),
            envio_miami_usd: Number(envioMiami || 0),
            tracking_guia: trackingGuia.trim(),
          }),
        }
      );
      setExito(
        `Compra internacional ${res.numero_compra} registrada en estado En Tránsito · Subtotal Miami: ${formatearUsd(res.subtotal_miami_usd ?? subtotalMiamiLive)}.`
      );
      setProveedorNombre("");
      setFacturaOrden("");
      setDescripcionLote("");
      setCantidadEsperada("1");
      setMontoCompra("");
      setTaxesUsd("0");
      setEnvioMiami("0");
      setTrackingGuia("");
      await cargarLotes();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo registrar el lote internacional."
      );
    } finally {
      setCreando(false);
    }
  };

  const abrirRecepcion = (lote: CompraIntlResumen) => {
    setLoteRecibir(lote);
    setEnvioVenezuela("0");
    setError(null);
    const ubDefault = sucursales[0] ? String(sucursales[0].id) : "";
    const cant = Math.max(1, Math.min(lote.equipos_pendientes || 1, 20));
    const nuevas: FilaRecepcion[] = Array.from({ length: cant }, () => ({
      serial: "",
      modelo: "",
      configuracion: "",
      grado_estetico: "A",
      ubicacion_id: ubDefault,
      proceso_inicial: "PREPARACION",
      primer_costo_usd: "",
      precio_promo_usd: "0",
      nota: "",
    }));
    setFilasRec(nuevas);
  };

  const totalAterrizadoModal = useMemo(() => {
    if (!loteRecibir) return 0;
    const sub = loteRecibir.subtotal_miami_usd ?? 0;
    const prevVzla = loteRecibir.envio_venezuela_usd ?? 0;
    const nuevoVzla = Number(envioVenezuela || 0);
    return sub + prevVzla + (Number.isFinite(nuevoVzla) ? nuevoVzla : 0);
  }, [loteRecibir, envioVenezuela]);

  const primerCostoAuto = useMemo(() => {
    if (!loteRecibir || !loteRecibir.cantidad_equipos_esperados) return 0;
    return totalAterrizadoModal / loteRecibir.cantidad_equipos_esperados;
  }, [loteRecibir, totalAterrizadoModal]);

  const confirmarRecepcion = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!loteRecibir) return;
    setRecibiendo(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{
        numero_compra: string;
        equipos_creados: { serial: string; primer_costo_usd: number }[];
      }>(`/api/logistica/compras/${loteRecibir.id}/recibir-venezuela`, {
        method: "POST",
        body: JSON.stringify({
          envio_venezuela_usd: Number(envioVenezuela || 0),
          equipos: filasRec.map((f) => ({
            serial: f.serial.trim(),
            modelo: f.modelo.trim(),
            configuracion: f.configuracion.trim(),
            grado_estetico: f.grado_estetico.trim(),
            ubicacion_id: Number(f.ubicacion_id),
            proceso_inicial: f.proceso_inicial,
            primer_costo_usd: f.primer_costo_usd.trim()
              ? Number(f.primer_costo_usd)
              : null,
            precio_promo_usd: Number(f.precio_promo_usd || 0),
            nota: f.nota.trim(),
          })),
        }),
      });
      setExito(
        `Recepción registrada en ${res.numero_compra}: ${res.equipos_creados.length} serial(es) ingresados con Primer Costo calculado.`
      );
      setLoteRecibir(null);
      await cargarLotes();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo completar la recepción en Venezuela."
      );
    } finally {
      setRecibiendo(false);
    }
  };

  return (
    <div className="space-y-5 bg-white border border-slate-200 rounded-2xl p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-black text-[#152652] flex items-center gap-2">
            <Globe2 className="w-5 h-5 text-[#1F3673]" />
            Flujo de Compras Internacionales por Lote → Recepción y Primer Costo
          </h2>
          <p className="text-xs text-slate-500">
            Registra el lote en tránsito (sin seriales todavía) y desglosa por serial al llegar a
            Venezuela con prorrateo automático o ajuste manual de Primer Costo.
          </p>
        </div>
        <Link
          href="/dashboard/logistica/trazabilidad"
          className="px-3.5 py-2 rounded-xl border border-[#1F3673] text-[#1F3673] hover:bg-[#EEF4FB] text-xs font-bold"
        >
          Ver Trazabilidad por Serial →
        </Link>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* 1. Formulario Lote Internacional */}
      <form
        onSubmit={crearLote}
        className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 space-y-3"
      >
        <p className="text-xs font-black uppercase text-[#152652]">
          1. Registrar Lote Internacional (En Tránsito / Por Recibir)
        </p>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <input
            type="text"
            required
            value={proveedorNombre}
            onChange={(e) => setProveedorNombre(e.target.value)}
            placeholder="Proveedor USA *"
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          />
          <input
            type="text"
            value={facturaOrden}
            onChange={(e) => setFacturaOrden(e.target.value)}
            placeholder="Referencia / Orden #"
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white"
          />
          <input
            type="text"
            required
            value={descripcionLote}
            onChange={(e) => setDescripcionLote(e.target.value)}
            placeholder="Descripción previa del lote *"
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white sm:col-span-2"
          />
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
              Cant. Equipos *
            </label>
            <input
              type="number"
              min="1"
              required
              value={cantidadEsperada}
              onChange={(e) => setCantidadEsperada(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
              Monto Compra (USD) *
            </label>
            <input
              type="number"
              step="0.01"
              min="0.01"
              required
              value={montoCompra}
              onChange={(e) => setMontoCompra(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
              Taxes USA (USD)
            </label>
            <input
              type="number"
              step="0.01"
              min="0"
              value={taxesUsd}
              onChange={(e) => setTaxesUsd(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
            />
          </div>
          <div>
            <label className="block text-[10px] font-bold uppercase text-slate-500 mb-0.5">
              Envío a Miami (USD)
            </label>
            <input
              type="number"
              step="0.01"
              min="0"
              value={envioMiami}
              onChange={(e) => setEnvioMiami(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
            />
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="text-xs text-slate-600">
            Subtotal en Miami:{" "}
            <strong className="text-[#152652] text-sm cifra-tabular">
              {formatearUsd(subtotalMiamiLive)}
            </strong>
          </div>
          <button
            type="submit"
            disabled={creando}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] disabled:opacity-50 text-white text-xs font-bold cursor-pointer"
          >
            <Plus className="w-4 h-4" />
            {creando ? "Guardando lote..." : "Guardar Lote En Tránsito"}
          </button>
        </div>
      </form>

      {/* 2. Listado de Lotes Internacionales */}
      {lotes.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-slate-200">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-[11px] uppercase text-slate-600">
              <tr>
                <th className="px-3 py-2">Lote</th>
                <th className="px-3 py-2">Proveedor / Descripción</th>
                <th className="px-3 py-2 text-center">Recibidos</th>
                <th className="px-3 py-2 text-right">Subtotal Miami</th>
                <th className="px-3 py-2 text-right">Envío Vzla</th>
                <th className="px-3 py-2">Estado</th>
                <th className="px-3 py-2 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {lotes.map((l) => (
                <tr key={l.id}>
                  <td className="px-3 py-2 font-mono font-bold text-[#152652]">
                    {l.numero_compra}
                  </td>
                  <td className="px-3 py-2">
                    <p className="font-bold text-slate-800">{l.proveedor}</p>
                    <p className="text-[11px] text-slate-500">{l.descripcion_lote}</p>
                  </td>
                  <td className="px-3 py-2 text-center font-bold">
                    {l.equipos_recibidos} / {l.cantidad_equipos_esperados}
                  </td>
                  <td className="px-3 py-2 text-right font-bold cifra-tabular">
                    {formatearUsd(l.subtotal_miami_usd ?? 0)}
                  </td>
                  <td className="px-3 py-2 text-right cifra-tabular">
                    {formatearUsd(l.envio_venezuela_usd ?? 0)}
                  </td>
                  <td className="px-3 py-2">
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                        l.estado === "RECIBIDA"
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-amber-50 text-amber-800"
                      }`}
                    >
                      {l.estado_etiqueta}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-right">
                    {l.equipos_pendientes > 0 && (
                      <button
                        type="button"
                        onClick={() => abrirRecepcion(l)}
                        className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-bold cursor-pointer"
                      >
                        <PackageCheck className="w-3.5 h-3.5" />
                        Recibir ({l.equipos_pendientes})
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Modal Recepción en Venezuela */}
      {loteRecibir && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <form
            onSubmit={confirmarRecepcion}
            className="bg-white rounded-2xl border border-slate-200 max-w-5xl w-full max-h-[90vh] flex flex-col shadow-xl overflow-hidden"
          >
            <div className="px-5 py-4 bg-[#152652] text-white flex items-center justify-between">
              <div>
                <h3 className="text-sm font-black">
                  Recepción en Venezuela · {loteRecibir.numero_compra} ({loteRecibir.proveedor})
                </h3>
                <p className="text-[11px] text-sky-200">
                  Desglose por serial, asignación de proceso inicial y cálculo automático de Primer
                  Costo Aterrizado.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setLoteRecibir(null)}
                className="p-1.5 rounded-lg hover:bg-white/10 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 overflow-y-auto space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200">
                <div>
                  <p className="text-[10px] font-bold uppercase text-slate-500">Subtotal Miami</p>
                  <p className="text-base font-black text-slate-900">
                    {formatearUsd(loteRecibir.subtotal_miami_usd ?? 0)}
                  </p>
                </div>
                <div>
                  <label className="block text-[10px] font-bold uppercase text-slate-600 mb-0.5">
                    Gastos Envío Venezuela (USD)
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={envioVenezuela}
                    onChange={(e) => setEnvioVenezuela(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-bold"
                  />
                </div>
                <div>
                  <p className="text-[10px] font-bold uppercase text-slate-500">Total Aterrizado</p>
                  <p className="text-base font-black text-[#1F3673]">
                    {formatearUsd(totalAterrizadoModal)}
                  </p>
                </div>
                <div>
                  <p className="text-[10px] font-bold uppercase text-slate-500">
                    Primer Costo Prorrateado
                  </p>
                  <p className="text-base font-black text-emerald-700">
                    {formatearUsd(primerCostoAuto)} / eq.
                  </p>
                </div>
              </div>

              <div className="space-y-2">
                {filasRec.map((f, idx) => (
                  <div
                    key={idx}
                    className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2 p-2.5 rounded-xl border border-slate-200 bg-white items-center"
                  >
                    <input
                      type="text"
                      required
                      value={f.serial}
                      onChange={(e) =>
                        setFilasRec((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, serial: e.target.value } : x))
                        )
                      }
                      placeholder={`Serial #${idx + 1} *`}
                      className="px-2 py-1.5 rounded-lg border border-slate-300 font-mono uppercase font-bold"
                    />
                    <input
                      type="text"
                      required
                      value={f.modelo}
                      onChange={(e) =>
                        setFilasRec((prev) =>
                          prev.map((x, i) => (i === idx ? { ...x, modelo: e.target.value } : x))
                        )
                      }
                      placeholder="Modelo *"
                      className="px-2 py-1.5 rounded-lg border border-slate-300"
                    />
                    <input
                      type="text"
                      value={f.configuracion}
                      onChange={(e) =>
                        setFilasRec((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, configuracion: e.target.value } : x
                          )
                        )
                      }
                      placeholder="Specs (i5/16/256)"
                      className="px-2 py-1.5 rounded-lg border border-slate-300"
                    />
                    <select
                      value={f.ubicacion_id}
                      onChange={(e) =>
                        setFilasRec((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, ubicacion_id: e.target.value } : x
                          )
                        )
                      }
                      className="px-2 py-1.5 rounded-lg border border-slate-300 bg-white"
                    >
                      {sucursales.map((s) => (
                        <option key={s.id} value={String(s.id)}>
                          {s.nombre}
                        </option>
                      ))}
                    </select>
                    <select
                      value={f.proceso_inicial}
                      onChange={(e) =>
                        setFilasRec((prev) =>
                          prev.map((x, i) =>
                            i === idx
                              ? {
                                  ...x,
                                  proceso_inicial: e.target
                                    .value as FilaRecepcion["proceso_inicial"],
                                }
                              : x
                          )
                        )
                      }
                      className="px-2 py-1.5 rounded-lg border border-slate-300 bg-white font-bold"
                    >
                      <option value="REVISION">Revisión</option>
                      <option value="PREPARACION">Preparación</option>
                      <option value="HOSPITAL">Hospital</option>
                      <option value="CEMENTERIO">Cementerio</option>
                    </select>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={f.primer_costo_usd}
                      onChange={(e) =>
                        setFilasRec((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, primer_costo_usd: e.target.value } : x
                          )
                        )
                      }
                      placeholder={`Auto (${primerCostoAuto.toFixed(2)})`}
                      className="px-2 py-1.5 rounded-lg border border-slate-300 font-bold"
                    />
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={f.precio_promo_usd}
                      onChange={(e) =>
                        setFilasRec((prev) =>
                          prev.map((x, i) =>
                            i === idx ? { ...x, precio_promo_usd: e.target.value } : x
                          )
                        )
                      }
                      placeholder="Precio Promo $"
                      className="px-2 py-1.5 rounded-lg border border-slate-300"
                    />
                    <button
                      type="button"
                      disabled={filasRec.length <= 1}
                      onClick={() =>
                        setFilasRec((prev) => prev.filter((_, i) => i !== idx))
                      }
                      className="p-1.5 rounded-lg text-rose-600 hover:bg-rose-50 disabled:opacity-30 cursor-pointer justify-self-center"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <div className="px-5 py-3.5 bg-slate-50 border-t border-slate-200 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setLoteRecibir(null)}
                className="px-4 py-2 rounded-xl border border-slate-300 bg-white text-xs font-bold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={recibiendo}
                className="px-5 py-2 rounded-xl bg-emerald-700 hover:bg-emerald-800 disabled:opacity-50 text-white text-xs font-black cursor-pointer"
              >
                {recibiendo ? "Registrando recepción..." : "Confirmar Recepción y Primer Costo"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
