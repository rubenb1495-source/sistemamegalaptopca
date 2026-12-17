"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CreditCard,
  FileDown,
  Handshake,
  Package,
  RefreshCw,
  Undo2,
  X,
} from "lucide-react";
import { ModalAbonarCxpMercancia } from "@/components/ModalesCompensacionFinanzas";
import {
  descargarPdfApi,
  ErrorApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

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

interface EquipoConsignacionStock {
  id: number;
  serial: string;
  modelo: string;
  configuracion?: string;
  estado: string;
  ubicacion: string;
  costo_acordado_usd: number;
}

interface EquipoConsignacionDevuelto {
  id: number;
  serial: string;
  modelo: string;
  ubicacion: string;
  costo_acordado_usd: number;
  nota: string;
}

interface ConsignacionCxP {
  consignante_nombre: string;
  equipos_vendidos_count: number;
  equipos_en_stock_count: number;
  equipos_devueltos_count?: number;
  total_acordado_usd: number;
  total_abonado_usd: number;
  saldo_pendiente_usd: number;
  estado: "PENDIENTE" | "PARCIAL" | "PAGADA" | "EN_STOCK" | "DEVUELTO" | string;
  equipos_vendidos: EquipoConsignacionVendido[];
  equipos_en_stock?: EquipoConsignacionStock[];
  equipos_devueltos?: EquipoConsignacionDevuelto[];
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
  const [cxpMercancia, setCxpMercancia] = useState<ProveedorCxP | null>(null);
  const [montoUsd, setMontoUsd] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [referencia, setReferencia] = useState("");
  const [nota, setNota] = useState("");
  const [procesando, setProcesando] = useState(false);

  // Modal devolución de equipos en consignación
  const [modalDevolver, setModalDevolver] = useState<ConsignacionCxP | null>(null);
  const [idsDevolver, setIdsDevolver] = useState<number[]>([]);
  const [motivoDevolucion, setMotivoDevolucion] = useState("Devolución de equipos en consignación");
  const [recibidoPor, setRecibidoPor] = useState("");
  const [devolviendo, setDevolviendo] = useState(false);
  const [ultimaActaPdf, setUltimaActaPdf] = useState<{ codigo: string; url: string } | null>(null);

  const abrirModalDevolver = (c: ConsignacionCxP) => {
    setError(null);
    setExito(null);
    setModalDevolver(c);
    setIdsDevolver([]);
    setMotivoDevolucion("Devolución de equipos en consignación");
    setRecibidoPor(c.consignante_nombre);
  };

  const toggleEquipoDevolver = (id: number) => {
    setIdsDevolver((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const confirmarDevolucion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!modalDevolver || idsDevolver.length === 0) {
      setError("Selecciona al menos un equipo para devolver al consignante.");
      return;
    }
    setDevolviendo(true);
    setError(null);
    try {
      const resp = await solicitarApi<{
        codigo_acta: string;
        acta_pdf_url: string;
        mensaje: string;
      }>("/api/admin/cxp/consignaciones/devolver", {
        method: "POST",
        body: JSON.stringify({
          equipo_ids: idsDevolver,
          motivo: motivoDevolucion.trim(),
          recibido_por: recibidoPor.trim(),
        }),
      });
      setUltimaActaPdf({ codigo: resp.codigo_acta, url: resp.acta_pdf_url });
      setExito(resp.mensaje);
      setModalDevolver(null);
      await cargar();
      onPagoRegistrado?.();
      try {
        await descargarPdfApi(resp.acta_pdf_url, `Acta_Devolucion_${resp.codigo_acta}.pdf`);
      } catch {
        // El botón de descarga manual queda visible en el banner de éxito
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar la devolución de consignación."
      );
    } finally {
      setDevolviendo(false);
    }
  };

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
        <div className="flex flex-wrap items-center gap-3">
          {datos &&
            datos.proveedores.some(
              (p) => p.estado !== "PAGADA" && p.monto_pendiente_usd > 0.01
            ) && (
              <button
                type="button"
                onClick={() => {
                  const primera = datos.proveedores.find(
                    (p) => p.estado !== "PAGADA" && p.monto_pendiente_usd > 0.01
                  );
                  if (primera) setCxpMercancia(primera);
                }}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-amber-500 hover:bg-amber-600 text-white text-xs font-bold transition cursor-pointer shadow-xs"
              >
                <Package className="w-3.5 h-3.5" />
                Abonar CxP con Mercancía
              </button>
            )}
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
                              {(c.equipos_devueltos_count ?? 0) > 0
                                ? ` · ${c.equipos_devueltos_count} devuelto(s)`
                                : ""}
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

                        <div className="flex flex-wrap items-center gap-2">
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
                          {c.equipos_en_stock_count > 0 && (
                            <button
                              type="button"
                              onClick={() => abrirModalDevolver(c)}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-bold cursor-pointer"
                              title="Devolver equipos no vendidos al consignante y generar Acta PDF"
                            >
                              <Undo2 className="w-3.5 h-3.5" />
                              Devolver Equipos ({c.equipos_en_stock_count})
                            </button>
                          )}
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
                        <td className="px-3 py-2 text-right space-x-1.5 whitespace-nowrap">
                          {p.monto_pendiente_usd > 0.01 ? (
                            <>
                              <button
                                type="button"
                                onClick={() => setCxpMercancia(p)}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-sky-300 bg-sky-50 text-sky-900 hover:bg-sky-100 font-bold cursor-pointer"
                                title="Abonar entregando equipos disponibles de inventario (no líquido)"
                              >
                                <Package className="w-3.5 h-3.5" />
                                Abonar con Mercancía
                              </button>
                              <button
                                type="button"
                                onClick={() => abrirModalProveedor(p)}
                                className="px-2.5 py-1 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer"
                              >
                                Abonar
                              </button>
                            </>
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

      {/* Banner descarga rápida de Acta de Devolución recién generada */}
      {ultimaActaPdf && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
          <span className="font-semibold">
            Acta de devolución lista: <strong>{ultimaActaPdf.codigo}</strong>
          </span>
          <button
            type="button"
            onClick={() =>
              void descargarPdfApi(
                ultimaActaPdf.url,
                `Acta_Devolucion_${ultimaActaPdf.codigo}.pdf`
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 px-3 py-1.5 text-xs font-bold text-white cursor-pointer"
          >
            <FileDown className="w-3.5 h-3.5" />
            Descargar Acta PDF
          </button>
        </div>
      )}

      {/* Modal Devolver Equipos en Consignación */}
      {modalDevolver && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4 backdrop-blur-xs"
          onClick={() => setModalDevolver(null)}
        >
          <div
            className="bg-white rounded-2xl max-w-2xl w-full max-h-[88vh] flex flex-col shadow-2xl border border-slate-200 overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between bg-[#152652] px-5 py-4 text-white">
              <div>
                <h3 className="text-base font-black flex items-center gap-2">
                  <Undo2 className="w-5 h-5 text-[#0FA8E0]" />
                  Devolver Equipos en Consignación — {modalDevolver.consignante_nombre}
                </h3>
                <p className="text-xs text-sky-200 mt-0.5">
                  Solo equipos NO vendidos. Salen del stock sin afectar caja ni CxP y generan Acta PDF.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setModalDevolver(null)}
                className="rounded-lg p-1.5 text-slate-300 hover:bg-white/10 hover:text-white cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <form onSubmit={confirmarDevolucion} className="p-5 overflow-y-auto space-y-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-700">
                  Selecciona los equipos a devolver ({idsDevolver.length} seleccionado(s) de{" "}
                  {modalDevolver.equipos_en_stock?.length ?? 0})
                </span>
                {(modalDevolver.equipos_en_stock?.length ?? 0) > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      const todos = (modalDevolver.equipos_en_stock || []).map((e) => e.id);
                      setIdsDevolver(idsDevolver.length === todos.length ? [] : todos);
                    }}
                    className="text-xs font-bold text-[#1F3673] hover:underline cursor-pointer"
                  >
                    {idsDevolver.length === (modalDevolver.equipos_en_stock?.length ?? 0)
                      ? "Deseleccionar todos"
                      : "Seleccionar todos"}
                  </button>
                )}
              </div>

              <div className="rounded-xl border border-slate-200 divide-y divide-slate-100 max-h-60 overflow-y-auto">
                {(modalDevolver.equipos_en_stock || []).length === 0 ? (
                  <p className="p-6 text-center text-xs text-slate-500">
                    No hay equipos en stock pendientes de devolución para este consignante.
                  </p>
                ) : (
                  (modalDevolver.equipos_en_stock || []).map((eq) => {
                    const marcado = idsDevolver.includes(eq.id);
                    return (
                      <label
                        key={eq.id}
                        className={`flex items-center justify-between gap-3 px-3.5 py-2.5 text-xs cursor-pointer transition ${
                          marcado ? "bg-amber-50/80" : "hover:bg-slate-50"
                        }`}
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <input
                            type="checkbox"
                            checked={marcado}
                            onChange={() => toggleEquipoDevolver(eq.id)}
                            className="h-4 w-4 rounded border-slate-300 text-[#1F3673]"
                          />
                          <div className="min-w-0">
                            <p className="font-mono font-bold text-slate-900">
                              {eq.serial}{" "}
                              <span className="font-sans font-semibold text-slate-700">
                                · {eq.modelo}
                              </span>
                            </p>
                            <p className="text-[11px] text-slate-500 truncate">
                              {eq.ubicacion || "Sin sede"} · Estado: {eq.estado}
                            </p>
                          </div>
                        </div>
                        <span className="font-bold text-slate-700 whitespace-nowrap">
                          Ref. {formatearUsd(eq.costo_acordado_usd)}
                        </span>
                      </label>
                    );
                  })
                )}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Recibido por (Consignante / Representante)
                  </label>
                  <input
                    type="text"
                    value={recibidoPor}
                    onChange={(e) => setRecibidoPor(e.target.value)}
                    placeholder="Nombre y cédula de quien retira"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Motivo de devolución
                  </label>
                  <input
                    type="text"
                    value={motivoDevolucion}
                    onChange={(e) => setMotivoDevolucion(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalDevolver(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={devolviendo || idsDevolver.length === 0}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
                >
                  <Undo2 className="w-3.5 h-3.5" />
                  {devolviendo
                    ? "Procesando devolución..."
                    : `Confirmar Devolución (${idsDevolver.length}) y Generar Acta PDF`}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      {cxpMercancia && (
        <ModalAbonarCxpMercancia
          key={cxpMercancia.id}
          cxp={cxpMercancia}
          todasCxp={(datos?.proveedores || []).filter(
            (p) => p.estado !== "PAGADA" && p.monto_pendiente_usd > 0.01
          )}
          onCambiarCxp={(id) => {
            const next = datos?.proveedores.find((p) => p.id === id);
            if (next) setCxpMercancia(next);
          }}
          onCerrar={() => setCxpMercancia(null)}
          onCompletado={(msg) => {
            setExito(msg);
            void cargar();
            onPagoRegistrado?.();
          }}
        />
      )}
    </div>
  );
}
