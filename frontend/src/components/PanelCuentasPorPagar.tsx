"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CreditCard,
  Handshake,
  RefreshCw,
  X,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface InstrumentoBasico {
  id: number;
  nombre: string;
  moneda: string;
}

interface EquipoConsignacionVendido {
  id: number;
  serial: string;
  modelo: string;
  costo_acordado_usd: number;
}

interface AbonoConsignacionItem {
  pago_id: number;
  fecha: string | null;
  monto_usd: number;
  instrumento: string;
  referencia: string;
  nota: string;
}

interface ConsignacionCxP {
  consignante_nombre: string;
  equipos_vendidos_count: number;
  equipos_en_stock_count: number;
  total_acordado_usd: number;
  total_abonado_usd: number;
  saldo_pendiente_usd: number;
  estado: "PENDIENTE" | "PARCIAL" | "PAGADA" | "EN_STOCK" | string;
  equipos_vendidos: EquipoConsignacionVendido[];
  abonos: AbonoConsignacionItem[];
}

interface ProveedorCxP {
  id: number;
  proveedor_nombre: string;
  concepto: string;
  referencia: string;
  monto_original_usd: number;
  monto_pagado_usd: number;
  monto_pendiente_usd: number;
  estado: string;
  fecha_emision: string | null;
  fecha_vencimiento: string | null;
}

interface RespuestaCxP {
  resumen: {
    total_consignaciones_pendiente_usd: number;
    total_proveedores_pendiente_usd: number;
    total_cxp_pendiente_usd: number;
  };
  consignaciones: ConsignacionCxP[];
  proveedores: ProveedorCxP[];
}

export default function PanelCuentasPorPagar({
  instrumentos,
  onPagoRegistrado,
}: {
  instrumentos: InstrumentoBasico[];
  onPagoRegistrado?: () => void;
}) {
  const [datos, setDatos] = useState<RespuestaCxP | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [expandido, setExpandido] = useState<string | null>(null);

  // Modal abono (consignación o proveedor)
  const [modalTipo, setModalTipo] = useState<"consignacion" | "proveedor" | null>(null);
  const [modalConsignante, setModalConsignante] = useState<ConsignacionCxP | null>(null);
  const [modalProveedor, setModalProveedor] = useState<ProveedorCxP | null>(null);
  const [montoUsd, setMontoUsd] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [referencia, setReferencia] = useState("");
  const [nota, setNota] = useState("");
  const [procesando, setProcesando] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<RespuestaCxP>("/api/admin/cxp");
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las cuentas por pagar."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const abrirModalConsignacion = (c: ConsignacionCxP) => {
    setError(null);
    setExito(null);
    setModalTipo("consignacion");
    setModalConsignante(c);
    setModalProveedor(null);
    setMontoUsd(String(c.saldo_pendiente_usd));
    setInstrumentoId(instrumentos[0] ? String(instrumentos[0].id) : "");
    setReferencia("");
    setNota(`Abono a consignación · ${c.consignante_nombre}`);
  };

  const abrirModalProveedor = (p: ProveedorCxP) => {
    setError(null);
    setExito(null);
    setModalTipo("proveedor");
    setModalProveedor(p);
    setModalConsignante(null);
    setMontoUsd(String(p.monto_pendiente_usd));
    setInstrumentoId(instrumentos[0] ? String(instrumentos[0].id) : "");
    setReferencia(p.referencia || "");
    setNota(`Abono a proveedor · ${p.proveedor_nombre}`);
  };

  const cerrarModal = () => {
    setModalTipo(null);
    setModalConsignante(null);
    setModalProveedor(null);
  };

  const confirmarAbono = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!instrumentoId) {
      setError("Selecciona la caja o banco de salida.");
      return;
    }
    const montoNum = Number(montoUsd);
    if (!Number.isFinite(montoNum) || montoNum <= 0) {
      setError("Ingresa un monto válido mayor a 0.");
      return;
    }
    setProcesando(true);
    setError(null);
    setExito(null);
    try {
      if (modalTipo === "consignacion" && modalConsignante) {
        const res = await solicitarApi<{
          consignante_nombre: string;
          monto_abonado_usd: number;
          saldo_pendiente_usd: number;
          estado: string;
        }>("/api/admin/cxp/consignaciones/abonar", {
          method: "POST",
          body: JSON.stringify({
            consignante_nombre: modalConsignante.consignante_nombre,
            monto_usd: montoNum,
            instrumento_pago_id: Number(instrumentoId),
            referencia: referencia.trim(),
            nota: nota.trim(),
          }),
        });
        setExito(
          `Abono de ${formatearUsd(res.monto_abonado_usd)} registrado a ${res.consignante_nombre}. Saldo restante: ${formatearUsd(res.saldo_pendiente_usd)} (${res.estado}).`
        );
      } else if (modalTipo === "proveedor" && modalProveedor) {
        const res = await solicitarApi<{
          proveedor_nombre: string;
          monto_abonado_usd: number;
          monto_pendiente_usd: number;
          estado: string;
        }>(`/api/admin/cxp/${modalProveedor.id}/pagar`, {
          method: "POST",
          body: JSON.stringify({
            monto_usd: montoNum,
            instrumento_pago_id: Number(instrumentoId),
            referencia: referencia.trim(),
            nota: nota.trim(),
          }),
        });
        setExito(
          `Abono de ${formatearUsd(res.monto_abonado_usd)} registrado a ${res.proveedor_nombre}. Saldo restante: ${formatearUsd(res.monto_pendiente_usd)} (${res.estado}).`
        );
      }
      cerrarModal();
      await cargar();
      onPagoRegistrado?.();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el abono."
      );
    } finally {
      setProcesando(false);
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-[#1F3673]/20 p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-[#EEF4FB] text-[#1F3673] flex items-center justify-center">
            <Handshake className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-base font-black text-[#1F3673]">
              Cuentas por Pagar · Consignaciones y Proveedores
            </h3>
            <p className="text-xs text-slate-500">
              Registra abonos parciales o totales. Cada abono descuenta de Tesorería y rebaja automáticamente el pasivo 2.1.01 en Balance General.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {datos && (
            <div className="text-right">
              <p className="text-[10px] font-bold uppercase text-slate-400">
                Saldo Pendiente Total
              </p>
              <p className="text-lg font-black text-[#1F3673]">
                {formatearUsd(datos.resumen.total_cxp_pendiente_usd)}
              </p>
            </div>
          )}
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Actualizar
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 font-semibold">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {cargando ? (
        <div className="h-20 rounded-xl bg-slate-100 animate-pulse" />
      ) : !datos || (datos.consignaciones.length === 0 && datos.proveedores.length === 0) ? (
        <p className="text-xs text-slate-500 text-center py-4">
          No hay cuentas por pagar de consignaciones ni proveedores registradas actualmente.
        </p>
      ) : (
        <div className="space-y-4">
          {/* Consignaciones */}
          {datos.consignaciones.length > 0 && (
            <div className="space-y-2">
              <h4 className="text-xs font-black uppercase tracking-wide text-slate-600">
                Equipos en Consignación ({datos.consignaciones.length} consignante(s))
              </h4>
              <div className="divide-y divide-slate-100 border border-slate-200 rounded-xl overflow-hidden">
                {datos.consignaciones.map((c) => {
                  const abierto = expandido === c.consignante_nombre;
                  return (
                    <div key={c.consignante_nombre} className="p-3.5 bg-white">
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-bold text-sm text-slate-900">
                              {c.consignante_nombre}
                            </span>
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                c.estado === "PAGADA"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : c.estado === "PARCIAL"
                                  ? "bg-amber-100 text-amber-800"
                                  : c.estado === "EN_STOCK"
                                  ? "bg-slate-100 text-slate-600"
                                  : "bg-rose-100 text-rose-800"
                              }`}
                            >
                              {c.estado}
                            </span>
                            <span className="text-xs text-slate-500">
                              {c.equipos_vendidos_count} vendido(s) · {c.equipos_en_stock_count} en stock
                            </span>
                          </div>
                          <div className="flex flex-wrap gap-4 mt-1 text-xs">
                            <span className="text-slate-600">
                              Acordado (vendidos): <strong>{formatearUsd(c.total_acordado_usd)}</strong>
                            </span>
                            <span className="text-emerald-700">
                              Abonado: <strong>{formatearUsd(c.total_abonado_usd)}</strong>
                            </span>
                            <span className="text-rose-700 font-bold">
                              Saldo pendiente: {formatearUsd(c.saldo_pendiente_usd)}
                            </span>
                          </div>
                        </div>

                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() =>
                              setExpandido(abierto ? null : c.consignante_nombre)
                            }
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 cursor-pointer"
                          >
                            {abierto ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                            Detalle ({c.abonos.length} abonos)
                          </button>
                          {c.saldo_pendiente_usd > 0.01 && (
                            <button
                              type="button"
                              onClick={() => abrirModalConsignacion(c)}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer"
                            >
                              <CreditCard className="w-3.5 h-3.5" />
                              Registrar Abono
                            </button>
                          )}
                        </div>
                      </div>

                      {abierto && (
                        <div className="mt-3 pt-3 border-t border-slate-100 grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                          <div className="rounded-lg bg-slate-50 p-3 space-y-1">
                            <p className="font-bold text-slate-700">
                              Equipos vendidos ({c.equipos_vendidos.length})
                            </p>
                            {c.equipos_vendidos.length === 0 ? (
                              <p className="text-slate-400">Sin equipos vendidos aún.</p>
                            ) : (
                              c.equipos_vendidos.map((eq) => (
                                <div key={eq.id} className="flex justify-between">
                                  <span className="font-mono">
                                    {eq.serial} · {eq.modelo}
                                  </span>
                                  <span className="font-bold">
                                    {formatearUsd(eq.costo_acordado_usd)}
                                  </span>
                                </div>
                              ))
                            )}
                          </div>
                          <div className="rounded-lg bg-emerald-50/50 p-3 space-y-1">
                            <p className="font-bold text-emerald-900">
                              Historial de abonos ({c.abonos.length})
                            </p>
                            {c.abonos.length === 0 ? (
                              <p className="text-slate-400">Sin abonos registrados todavía.</p>
                            ) : (
                              c.abonos.map((ab) => (
                                <div key={ab.pago_id} className="flex justify-between gap-2">
                                  <span>
                                    {ab.fecha} · {ab.instrumento} {ab.referencia ? `(${ab.referencia})` : ""}
                                  </span>
                                  <span className="font-bold text-emerald-700">
                                    {formatearUsd(ab.monto_usd)}
                                  </span>
                                </div>
                              ))
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Proveedores a crédito */}
          {datos.proveedores.length > 0 && (
            <div className="space-y-2">
              <h4 className="text-xs font-black uppercase tracking-wide text-slate-600">
                Proveedores a Crédito ({datos.proveedores.length})
              </h4>
              <div className="overflow-x-auto border border-slate-200 rounded-xl">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 text-slate-500 uppercase">
                    <tr>
                      <th className="px-3 py-2">Proveedor</th>
                      <th className="px-3 py-2">Concepto</th>
                      <th className="px-3 py-2 text-right">Original</th>
                      <th className="px-3 py-2 text-right">Abonado</th>
                      <th className="px-3 py-2 text-right">Pendiente</th>
                      <th className="px-3 py-2 text-right">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {datos.proveedores.map((p) => (
                      <tr key={p.id}>
                        <td className="px-3 py-2 font-bold text-slate-900">
                          {p.proveedor_nombre}
                        </td>
                        <td className="px-3 py-2 text-slate-600">{p.concepto}</td>
                        <td className="px-3 py-2 text-right">
                          {formatearUsd(p.monto_original_usd)}
                        </td>
                        <td className="px-3 py-2 text-right text-emerald-700 font-semibold">
                          {formatearUsd(p.monto_pagado_usd)}
                        </td>
                        <td className="px-3 py-2 text-right text-rose-700 font-bold">
                          {formatearUsd(p.monto_pendiente_usd)}
                        </td>
                        <td className="px-3 py-2 text-right">
                          {p.monto_pendiente_usd > 0.01 ? (
                            <button
                              type="button"
                              onClick={() => abrirModalProveedor(p)}
                              className="px-2.5 py-1 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer"
                            >
                              Abonar
                            </button>
                          ) : (
                            <span className="text-emerald-700 font-bold">PAGADA</span>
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
      )}

      {/* Modal registrar abono */}
      {modalTipo && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-black text-[#1F3673]">
                {modalTipo === "consignacion"
                  ? `Abonar a Consignación · ${modalConsignante?.consignante_nombre}`
                  : `Abonar a Proveedor · ${modalProveedor?.proveedor_nombre}`}
              </h3>
              <button
                type="button"
                onClick={cerrarModal}
                className="text-slate-400 hover:text-slate-600 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-xs text-slate-600">
              Saldo pendiente actual:{" "}
              <strong className="text-rose-700">
                {formatearUsd(
                  modalTipo === "consignacion"
                    ? modalConsignante?.saldo_pendiente_usd || 0
                    : modalProveedor?.monto_pendiente_usd || 0
                )}
              </strong>{" "}
              (puedes escribir un monto menor para hacer un abono parcial).
            </p>
            <form onSubmit={confirmarAbono} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Monto a abonar (USD)
                </label>
                <input
                  type="number"
                  required
                  min="0.01"
                  step="0.01"
                  value={montoUsd}
                  onChange={(e) => setMontoUsd(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-bold"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Caja / Banco de salida
                </label>
                <select
                  required
                  value={instrumentoId}
                  onChange={(e) => setInstrumentoId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Seleccionar caja/banco...</option>
                  {instrumentos.map((inst) => (
                    <option key={inst.id} value={inst.id}>
                      {inst.nombre} ({inst.moneda})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Referencia / Comprobante
                </label>
                <input
                  type="text"
                  value={referencia}
                  onChange={(e) => setReferencia(e.target.value)}
                  placeholder="Ej. Zelle #1234 / Binance / Efectivo"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Nota
                </label>
                <input
                  type="text"
                  value={nota}
                  onChange={(e) => setNota(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={cerrarModal}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
                >
                  {procesando ? "Registrando..." : "Confirmar Abono"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
