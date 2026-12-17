"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowLeftRight,
  CheckCircle2,
  FileDown,
  Loader2,
  Package,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import {
  descargarPdfApi,
  ErrorApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

interface EquipoRecibidoForm {
  marca: string;
  modelo: string;
  serial: string;
  trae_cargador: boolean;
  valor_acordado_usd: string;
  observaciones: string;
}

interface EquipoDisponibleApi {
  id: number;
  serial: string;
  marca?: string;
  modelo?: string;
  estado: string;
  ubicacion_nombre?: string;
  costo_compra_usd?: number;
  costo_final_usd?: number;
}

interface ProveedorCxPOption {
  id: number;
  proveedor_nombre: string;
  concepto: string;
  monto_pendiente_usd: number;
  estado: string;
}

// ============================================================================
// 1. Modal: Cobrar CxC recibiendo Mercancía
// ============================================================================

export function ModalCobrarCxcMercancia({
  cxc,
  todasCxc,
  onCambiarCxc,
  onCerrar,
  onCompletado,
}: {
  cxc: {
    id: number;
    numero_venta?: string | null;
    cliente: string;
    saldo_pendiente_usd: number;
  };
  todasCxc?: {
    id: number;
    numero_venta?: string | null;
    cliente: string;
    saldo_pendiente_usd: number;
  }[];
  onCambiarCxc?: (id: number) => void;
  onCerrar: () => void;
  onCompletado: (mensaje: string, pdfUrl?: string, codigo?: string) => void;
}) {
  const [equipos, setEquipos] = useState<EquipoRecibidoForm[]>([
    {
      marca: "",
      modelo: "",
      serial: "",
      trae_cargador: false,
      valor_acordado_usd: String(cxc.saldo_pendiente_usd || ""),
      observaciones: "",
    },
  ]);
  const [generarSaldoFavor, setGenerarSaldoFavor] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<{
    codigo: string;
    pdfUrl: string;
    nuevoSaldo: number;
    cxpId: number | null;
  } | null>(null);

  const totalAcordado = useMemo(
    () => equipos.reduce((acc, e) => acc + (parseFloat(e.valor_acordado_usd || "0") || 0), 0),
    [equipos]
  );
  const excedeSaldo = totalAcordado > cxc.saldo_pendiente_usd + 0.01;

  const actualizarItem = (idx: number, patch: Partial<EquipoRecibidoForm>) => {
    setEquipos((prev) => prev.map((it, i) => (i === idx ? { ...it, ...patch } : it)));
  };

  const agregarFila = () => {
    setEquipos((prev) => [
      ...prev,
      {
        marca: "",
        modelo: "",
        serial: "",
        trae_cargador: false,
        valor_acordado_usd: "",
        observaciones: "",
      },
    ]);
  };

  const quitarFila = (idx: number) => {
    setEquipos((prev) => (prev.length > 1 ? prev.filter((_, i) => i !== idx) : prev));
  };

  const manejarEnviar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (excedeSaldo && !generarSaldoFavor) {
      setError(
        `El total acordado (${formatearUsd(totalAcordado)}) excede el saldo pendiente (${formatearUsd(
          cxc.saldo_pendiente_usd
        )}). Marca "Generar saldo a favor (CxP)" o ajusta el valor.`
      );
      return;
    }
    setGuardando(true);
    try {
      const resp = await solicitarApi<{
        codigo: string;
        saldo_pendiente_usd: number;
        cxp_generada_id: number | null;
        comprobante_pdf_url: string;
      }>(`/api/finanzas/cxc/${cxc.id}/cobrar-con-mercancia`, {
        method: "POST",
        body: JSON.stringify({
          equipos: equipos.map((it) => ({
            marca: it.marca.trim(),
            modelo: it.modelo.trim(),
            serial: it.serial.trim().toUpperCase(),
            trae_cargador: it.trae_cargador,
            valor_acordado_usd: parseFloat(it.valor_acordado_usd || "0"),
            observaciones: it.observaciones.trim(),
          })),
          generar_saldo_a_favor: generarSaldoFavor,
          motivo: motivo.trim(),
        }),
      });
      setResultado({
        codigo: resp.codigo,
        pdfUrl: resp.comprobante_pdf_url,
        nuevoSaldo: resp.saldo_pendiente_usd,
        cxpId: resp.cxp_generada_id,
      });
      onCompletado(
        `Cobro con mercancía ${resp.codigo} registrado. Nuevo saldo CxC: ${formatearUsd(resp.saldo_pendiente_usd)}.`,
        resp.comprobante_pdf_url,
        resp.codigo
      );
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar el cobro con mercancía.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 my-6">
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-base font-black text-[#152652] flex items-center gap-2">
              <Package className="w-5 h-5 text-[#0FA8E0]" />
              Cobrar CxC con Mercancía (No Líquido)
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              {cxc.cliente} · {cxc.numero_venta || `CxC #${cxc.id}`} · Saldo pendiente:{" "}
              <strong className="text-[#152652]">{formatearUsd(cxc.saldo_pendiente_usd)}</strong>
            </p>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {todasCxc && todasCxc.length > 1 && onCambiarCxc && !resultado && (
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Seleccionar Cuenta por Cobrar (CxC)
            </label>
            <select
              value={cxc.id}
              onChange={(e) => onCambiarCxc(Number(e.target.value))}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-semibold"
            >
              {todasCxc.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.numero_venta || `CxC #${x.id}`} · {x.cliente} · Saldo:{" "}
                  {formatearUsd(x.saldo_pendiente_usd)}
                </option>
              ))}
            </select>
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {resultado ? (
          <div className="space-y-4 py-2">
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-sm space-y-1">
              <p className="font-black flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Compensación {resultado.codigo} aplicada correctamente
              </p>
              <p className="text-xs">
                Nuevo saldo CxC: <strong>{formatearUsd(resultado.nuevoSaldo)}</strong>
                {resultado.cxpId ? ` · Saldo a favor generado en CxP #${resultado.cxpId}` : ""}
              </p>
              <p className="text-[11px] text-emerald-700">
                Los equipos ingresaron en estado POR_PREPARAR y se contabilizó Débito 1.1.04 / Crédito 1.1.02 (sin tocar Caja/Bancos).
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(resultado.pdfUrl, `Comprobante_${resultado.codigo}.pdf`)
                }
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#0FA8E0] hover:bg-[#0c8fbf] text-white text-xs font-bold cursor-pointer"
              >
                <FileDown className="w-4 h-4" />
                Descargar Comprobante PDF
              </button>
              <button
                type="button"
                onClick={onCerrar}
                className="px-4 py-2 rounded-xl bg-[#1F3673] text-white text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={manejarEnviar} className="space-y-4">
            <div className="space-y-3 max-h-[45vh] overflow-y-auto pr-1">
              {equipos.map((it, idx) => (
                <div
                  key={idx}
                  className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/70 space-y-2.5"
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-[#1F3673]">Equipo #{idx + 1}</span>
                    {equipos.length > 1 && (
                      <button
                        type="button"
                        onClick={() => quitarFila(idx)}
                        className="text-xs text-red-600 hover:underline inline-flex items-center gap-1 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        Quitar
                      </button>
                    )}
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                    <input
                      type="text"
                      required
                      placeholder="Marca *"
                      value={it.marca}
                      onChange={(e) => actualizarItem(idx, { marca: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                    />
                    <input
                      type="text"
                      required
                      placeholder="Modelo *"
                      value={it.modelo}
                      onChange={(e) => actualizarItem(idx, { modelo: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs"
                    />
                    <input
                      type="text"
                      required
                      placeholder="Serial *"
                      value={it.serial}
                      onChange={(e) => actualizarItem(idx, { serial: e.target.value.toUpperCase() })}
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-mono uppercase"
                    />
                    <input
                      type="number"
                      step="0.01"
                      min="0.01"
                      required
                      placeholder="Valor USD *"
                      value={it.valor_acordado_usd}
                      onChange={(e) => actualizarItem(idx, { valor_acordado_usd: e.target.value })}
                      className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <label className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={it.trae_cargador}
                        onChange={(e) => actualizarItem(idx, { trae_cargador: e.target.checked })}
                      />
                      ¿Trae cargador?
                    </label>
                    <input
                      type="text"
                      placeholder="Observaciones físicas (opcional)"
                      value={it.observaciones}
                      onChange={(e) => actualizarItem(idx, { observaciones: e.target.value })}
                      className="flex-1 min-w-[200px] rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs"
                    />
                  </div>
                </div>
              ))}
            </div>

            <button
              type="button"
              onClick={agregarFila}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#1F3673]/30 text-[#1F3673] hover:bg-[#EEF4FB] text-xs font-bold cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
              Agregar otro equipo
            </button>

            <div className="rounded-xl bg-[#EEF4FB] border border-[#1F3673]/20 p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span>
                Total Mercancía: <strong className="text-[#152652]">{formatearUsd(totalAcordado)}</strong>
              </span>
              <span>
                Saldo CxC tras cobro:{" "}
                <strong className="text-emerald-700">
                  {formatearUsd(Math.max(0, cxc.saldo_pendiente_usd - totalAcordado))}
                </strong>
              </span>
            </div>

            {excedeSaldo && (
              <label className="flex items-center gap-2 p-3 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 font-semibold cursor-pointer">
                <input
                  type="checkbox"
                  checked={generarSaldoFavor}
                  onChange={(e) => setGenerarSaldoFavor(e.target.checked)}
                />
                Generar saldo a favor en CxP por el excedente (
                {formatearUsd(totalAcordado - cxc.saldo_pendiente_usd)})
              </label>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Motivo / Nota (opcional)
              </label>
              <input
                type="text"
                value={motivo}
                onChange={(e) => setMotivo(e.target.value)}
                placeholder="Ej. Acuerdo de cobro con equipos usados..."
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
              >
                {guardando && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Confirmar Cobro con Mercancía
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// 2. Modal: Cruzar CxC existente contra CxP existente
// ============================================================================

export function ModalCruzarCxcCxp({
  cxc,
  todasCxc,
  onCambiarCxc,
  onCerrar,
  onCompletado,
}: {
  cxc: {
    id: number;
    numero_venta?: string | null;
    cliente: string;
    saldo_pendiente_usd: number;
  };
  todasCxc?: {
    id: number;
    numero_venta?: string | null;
    cliente: string;
    saldo_pendiente_usd: number;
  }[];
  onCambiarCxc?: (id: number) => void;
  onCerrar: () => void;
  onCompletado: (mensaje: string, pdfUrl?: string, codigo?: string) => void;
}) {
  const [cxps, setCxps] = useState<ProveedorCxPOption[]>([]);
  const [cargando, setCargando] = useState(true);
  const [cxpId, setCxpId] = useState("");
  const [montoUsd, setMontoUsd] = useState("");
  const [motivo, setMotivo] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<{
    codigo: string;
    pdfUrl: string;
    cxcNuevo: number;
    cxpNuevo: number;
  } | null>(null);

  useEffect(() => {
    setCargando(true);
    solicitarApi<{ proveedores: ProveedorCxPOption[] }>("/api/admin/cxp")
      .then((res) => {
        const pendientes = (res.proveedores || []).filter((p) => p.monto_pendiente_usd > 0.01);
        setCxps(pendientes);
        if (pendientes[0]) {
          setCxpId(String(pendientes[0].id));
          const maxC = Math.min(cxc.saldo_pendiente_usd, pendientes[0].monto_pendiente_usd);
          setMontoUsd(maxC.toFixed(2));
        }
      })
      .catch(() => setError("No se pudieron cargar las CxP pendientes."))
      .finally(() => setCargando(false));
  }, [cxc.saldo_pendiente_usd]);

  const cxpSel = useMemo(() => cxps.find((p) => String(p.id) === cxpId) || null, [cxps, cxpId]);
  const maxCruce = cxpSel ? Math.min(cxc.saldo_pendiente_usd, cxpSel.monto_pendiente_usd) : 0;

  const manejarEnviar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!cxpSel) {
      setError("Selecciona una CxP pendiente.");
      return;
    }
    setGuardando(true);
    try {
      const resp = await solicitarApi<{
        codigo: string;
        cxc_saldo_pendiente_usd: number;
        cxp_monto_pendiente_usd: number;
        comprobante_pdf_url: string;
      }>("/api/finanzas/cruzar-cxc-cxp", {
        method: "POST",
        body: JSON.stringify({
          cxc_id: cxc.id,
          cxp_id: cxpSel.id,
          monto_usd: parseFloat(montoUsd || "0"),
          motivo: motivo.trim(),
        }),
      });
      setResultado({
        codigo: resp.codigo,
        pdfUrl: resp.comprobante_pdf_url,
        cxcNuevo: resp.cxc_saldo_pendiente_usd,
        cxpNuevo: resp.cxp_monto_pendiente_usd,
      });
      onCompletado(
        `Cruce ${resp.codigo} aplicado. CxC: ${formatearUsd(resp.cxc_saldo_pendiente_usd)} · CxP: ${formatearUsd(resp.cxp_monto_pendiente_usd)}.`,
        resp.comprobante_pdf_url,
        resp.codigo
      );
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo ejecutar el cruce.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-base font-black text-[#152652] flex items-center gap-2">
              <ArrowLeftRight className="w-5 h-5 text-[#0FA8E0]" />
              Cruzar CxC contra CxP (No Líquido)
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              CxC: <strong>{cxc.cliente}</strong> · Saldo:{" "}
              <strong className="text-[#152652]">{formatearUsd(cxc.saldo_pendiente_usd)}</strong>
            </p>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {todasCxc && todasCxc.length > 1 && onCambiarCxc && !resultado && (
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Cuenta por Cobrar (CxC) a cruzar
            </label>
            <select
              value={cxc.id}
              onChange={(e) => onCambiarCxc(Number(e.target.value))}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-semibold"
            >
              {todasCxc.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.numero_venta || `CxC #${x.id}`} · {x.cliente} · Saldo:{" "}
                  {formatearUsd(x.saldo_pendiente_usd)}
                </option>
              ))}
            </select>
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {resultado ? (
          <div className="space-y-4">
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs space-y-1">
              <p className="font-black text-sm flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Cruce {resultado.codigo} contabilizado
              </p>
              <p>
                Nuevo saldo CxC: <strong>{formatearUsd(resultado.cxcNuevo)}</strong> · Nuevo saldo CxP:{" "}
                <strong>{formatearUsd(resultado.cxpNuevo)}</strong>
              </p>
              <p className="text-[11px] text-emerald-700">
                Asiento Débito 2.1.01 / Crédito 1.1.02 generado sin tocar Caja/Bancos (1.1.01).
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(resultado.pdfUrl, `Comprobante_${resultado.codigo}.pdf`)
                }
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#0FA8E0] hover:bg-[#0c8fbf] text-white text-xs font-bold cursor-pointer"
              >
                <FileDown className="w-4 h-4" />
                Descargar Comprobante PDF
              </button>
              <button
                type="button"
                onClick={onCerrar}
                className="px-4 py-2 rounded-xl bg-[#1F3673] text-white text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        ) : cargando ? (
          <div className="py-8 flex justify-center">
            <Loader2 className="w-5 h-5 animate-spin text-[#1F3673]" />
          </div>
        ) : cxps.length === 0 ? (
          <div className="space-y-4">
            <p className="text-xs text-slate-500 text-center py-4">
              No hay Cuentas por Pagar (CxP) con saldo pendiente disponibles para cruzar.
            </p>
            <div className="flex justify-end">
              <button
                type="button"
                onClick={onCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={manejarEnviar} className="space-y-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Cuenta por Pagar (CxP) a cruzar *
              </label>
              <select
                required
                value={cxpId}
                onChange={(e) => {
                  setCxpId(e.target.value);
                  const found = cxps.find((x) => String(x.id) === e.target.value);
                  if (found) {
                    setMontoUsd(Math.min(cxc.saldo_pendiente_usd, found.monto_pendiente_usd).toFixed(2));
                  }
                }}
                className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-xs"
              >
                {cxps.map((p) => (
                  <option key={p.id} value={p.id}>
                    #{p.id} · {p.proveedor_nombre} — Pendiente: {formatearUsd(p.monto_pendiente_usd)} ({p.concepto.slice(0, 40)})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Monto a cruzar (USD) * — Máximo: {formatearUsd(maxCruce)}
              </label>
              <input
                type="number"
                step="0.01"
                min="0.01"
                max={maxCruce}
                required
                value={montoUsd}
                onChange={(e) => setMontoUsd(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-sm font-bold"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Motivo del cruce *
              </label>
              <input
                type="text"
                required
                minLength={3}
                value={motivo}
                onChange={(e) => setMotivo(e.target.value)}
                placeholder="Ej. Compensación de saldos entre cuentas del mismo aliado"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
              >
                {guardando && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Ejecutar Cruce
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// 3. Modal: Abonar CxP entregando Mercancía
// ============================================================================

export function ModalAbonarCxpMercancia({
  cxp,
  todasCxp,
  onCambiarCxp,
  onCerrar,
  onCompletado,
}: {
  cxp: {
    id: number;
    proveedor_nombre: string;
    concepto: string;
    monto_pendiente_usd: number;
  };
  todasCxp?: {
    id: number;
    proveedor_nombre: string;
    concepto: string;
    monto_pendiente_usd: number;
  }[];
  onCambiarCxp?: (id: number) => void;
  onCerrar: () => void;
  onCompletado: (mensaje: string, pdfUrl?: string, codigo?: string) => void;
}) {
  const [modo, setModo] = useState<"AL_COSTO" | "PRECIO_ACORDADO">("AL_COSTO");
  const [equiposDisp, setEquiposDisp] = useState<EquipoDisponibleApi[]>([]);
  const [cargando, setCargando] = useState(true);
  const [busqueda, setBusqueda] = useState("");
  const [seleccionados, setSeleccionados] = useState<Record<number, string>>({});
  const [motivo, setMotivo] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<{
    codigo: string;
    pdfUrl: string;
    nuevoSaldo: number;
    diferencia: number;
  } | null>(null);

  useEffect(() => {
    setCargando(true);
    Promise.all([
      solicitarApi<EquipoDisponibleApi[]>("/api/logistica/inventario/equipos?estado=LISTO").catch(() => []),
      solicitarApi<EquipoDisponibleApi[]>("/api/logistica/inventario/equipos?estado=POR_PREPARAR").catch(() => []),
    ])
      .then(([listos, prep]) => {
        const mapa = new Map<number, EquipoDisponibleApi>();
        for (const e of [...listos, ...prep]) mapa.set(e.id, e);
        setEquiposDisp(Array.from(mapa.values()));
      })
      .finally(() => setCargando(false));
  }, []);

  const costoDeEquipo = (eq: EquipoDisponibleApi) =>
    Number(eq.costo_final_usd && eq.costo_final_usd > 0 ? eq.costo_final_usd : eq.costo_compra_usd || 0);

  const toggleEquipo = (eq: EquipoDisponibleApi) => {
    setSeleccionados((prev) => {
      const next = { ...prev };
      if (next[eq.id] !== undefined) {
        delete next[eq.id];
      } else {
        const c = costoDeEquipo(eq);
        next[eq.id] = c > 0 ? c.toFixed(2) : "";
      }
      return next;
    });
  };

  const filtrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return equiposDisp.slice(0, 60);
    return equiposDisp
      .filter(
        (e) =>
          e.serial.toLowerCase().includes(q) ||
          (e.modelo || "").toLowerCase().includes(q) ||
          (e.marca || "").toLowerCase().includes(q)
      )
      .slice(0, 60);
  }, [equiposDisp, busqueda]);

  const resumenSel = useMemo(() => {
    let totalAcordado = 0;
    let totalCosto = 0;
    let count = 0;
    for (const eq of equiposDisp) {
      if (seleccionados[eq.id] !== undefined) {
        count += 1;
        const c = costoDeEquipo(eq);
        totalCosto += c;
        totalAcordado += modo === "AL_COSTO" ? c : parseFloat(seleccionados[eq.id] || "0") || 0;
      }
    }
    return { count, totalAcordado, totalCosto, diferencia: totalAcordado - totalCosto };
  }, [equiposDisp, seleccionados, modo]);

  const manejarEnviar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (resumenSel.count === 0) {
      setError("Selecciona al menos un equipo disponible para entregar.");
      return;
    }
    setGuardando(true);
    try {
      const items = Object.entries(seleccionados).map(([idStr, valStr]) => {
        const idNum = Number(idStr);
        const eq = equiposDisp.find((x) => x.id === idNum);
        const val = modo === "AL_COSTO" ? costoDeEquipo(eq!) : parseFloat(valStr || "0");
        return {
          equipo_id: idNum,
          valor_acordado_usd: val > 0 ? val : undefined,
        };
      });
      const resp = await solicitarApi<{
        codigo: string;
        monto_pendiente_usd: number;
        diferencia_compensacion_usd: number;
        comprobante_pdf_url: string;
      }>(`/api/finanzas/cxp/${cxp.id}/abonar-con-mercancia`, {
        method: "POST",
        body: JSON.stringify({
          modo,
          equipos: items,
          motivo: motivo.trim(),
        }),
      });
      setResultado({
        codigo: resp.codigo,
        pdfUrl: resp.comprobante_pdf_url,
        nuevoSaldo: resp.monto_pendiente_usd,
        diferencia: resp.diferencia_compensacion_usd,
      });
      onCompletado(
        `Abono con mercancía ${resp.codigo} aplicado a ${cxp.proveedor_nombre}. Nuevo saldo CxP: ${formatearUsd(resp.monto_pendiente_usd)}.`,
        resp.comprobante_pdf_url,
        resp.codigo
      );
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar el abono con mercancía.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 my-6">
        <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-3">
          <div>
            <h3 className="text-base font-black text-[#152652] flex items-center gap-2">
              <Package className="w-5 h-5 text-[#0FA8E0]" />
              Abonar CxP entregando Mercancía (No Líquido)
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              {cxp.proveedor_nombre} · {cxp.concepto} · Pendiente:{" "}
              <strong className="text-rose-700">{formatearUsd(cxp.monto_pendiente_usd)}</strong>
            </p>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {todasCxp && todasCxp.length > 1 && onCambiarCxp && !resultado && (
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Seleccionar Cuenta por Pagar (CxP)
            </label>
            <select
              value={cxp.id}
              onChange={(e) => onCambiarCxp(Number(e.target.value))}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white font-semibold"
            >
              {todasCxp.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.proveedor_nombre} · {x.concepto} · Pendiente:{" "}
                  {formatearUsd(x.monto_pendiente_usd)}
                </option>
              ))}
            </select>
          </div>
        )}

        {error && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        {resultado ? (
          <div className="space-y-4">
            <div className="p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 text-xs space-y-1">
              <p className="font-black text-sm flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Abono {resultado.codigo} registrado
              </p>
              <p>
                Nuevo saldo CxP: <strong>{formatearUsd(resultado.nuevoSaldo)}</strong>
                {Math.abs(resultado.diferencia) > 0.005
                  ? ` · Resultado compensación: ${formatearUsd(resultado.diferencia)}`
                  : ""}
              </p>
              <p className="text-[11px] text-emerald-700">
                Los seriales pasaron a ENTREGADO_COMPENSACION y se contabilizó sin tocar Caja/Bancos (1.1.01).
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(resultado.pdfUrl, `Comprobante_${resultado.codigo}.pdf`)
                }
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#0FA8E0] hover:bg-[#0c8fbf] text-white text-xs font-bold cursor-pointer"
              >
                <FileDown className="w-4 h-4" />
                Descargar Comprobante PDF
              </button>
              <button
                type="button"
                onClick={onCerrar}
                className="px-4 py-2 rounded-xl bg-[#1F3673] text-white text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        ) : (
          <form onSubmit={manejarEnviar} className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex rounded-xl bg-slate-100 p-1">
                <button
                  type="button"
                  onClick={() => setModo("AL_COSTO")}
                  className={`px-3 py-1 rounded-lg text-xs font-bold cursor-pointer ${
                    modo === "AL_COSTO" ? "bg-[#1F3673] text-white" : "text-slate-600"
                  }`}
                >
                  Al Costo
                </button>
                <button
                  type="button"
                  onClick={() => setModo("PRECIO_ACORDADO")}
                  className={`px-3 py-1 rounded-lg text-xs font-bold cursor-pointer ${
                    modo === "PRECIO_ACORDADO" ? "bg-[#1F3673] text-white" : "text-slate-600"
                  }`}
                >
                  Precio Acordado
                </button>
              </div>
              <div className="relative flex-1 min-w-[200px]">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.target.value)}
                  placeholder="Buscar serial o modelo (LISTO / POR_PREPARAR)..."
                  className="w-full rounded-xl border border-slate-300 pl-8 pr-3 py-1.5 text-xs"
                />
              </div>
            </div>

            {cargando ? (
              <div className="py-8 flex justify-center">
                <Loader2 className="w-5 h-5 animate-spin text-[#1F3673]" />
              </div>
            ) : (
              <div className="max-h-56 overflow-y-auto border border-slate-200 rounded-xl divide-y divide-slate-100">
                {filtrados.length === 0 ? (
                  <p className="p-4 text-center text-xs text-slate-400">
                    No se encontraron equipos disponibles.
                  </p>
                ) : (
                  filtrados.map((eq) => {
                    const activo = seleccionados[eq.id] !== undefined;
                    const costo = costoDeEquipo(eq);
                    return (
                      <div
                        key={eq.id}
                        className={`flex items-center justify-between gap-2 px-3 py-2 text-xs ${
                          activo ? "bg-[#EEF4FB]" : "bg-white hover:bg-slate-50"
                        }`}
                      >
                        <label className="flex items-center gap-2 flex-1 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={activo}
                            onChange={() => toggleEquipo(eq)}
                          />
                          <div>
                            <p className="font-mono font-bold text-slate-900">
                              {eq.serial}{" "}
                              <span className="font-sans font-normal text-slate-600">
                                · {eq.marca} {eq.modelo}
                              </span>
                            </p>
                            <p className="text-[10px] text-slate-500">
                              {eq.estado} · Costo: {formatearUsd(costo)}
                            </p>
                          </div>
                        </label>
                        {activo && modo === "PRECIO_ACORDADO" && (
                          <input
                            type="number"
                            step="0.01"
                            min="0.01"
                            required
                            value={seleccionados[eq.id]}
                            onChange={(e) =>
                              setSeleccionados((prev) => ({ ...prev, [eq.id]: e.target.value }))
                            }
                            placeholder="Valor USD"
                            className="w-24 rounded-lg border border-[#1F3673]/40 bg-white px-2 py-1 text-xs font-bold text-right"
                          />
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            )}

            <div className="rounded-xl bg-[#EEF4FB] border border-[#1F3673]/20 p-3 flex flex-wrap items-center justify-between gap-2 text-xs">
              <span>
                Seleccionados: <strong>{resumenSel.count}</strong> · Costo real:{" "}
                <strong>{formatearUsd(resumenSel.totalCosto)}</strong>
              </span>
              <span>
                Valor acordado:{" "}
                <strong className="text-[#152652]">{formatearUsd(resumenSel.totalAcordado)}</strong>
              </span>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Motivo / Observación (opcional)
              </label>
              <input
                type="text"
                value={motivo}
                onChange={(e) => setMotivo(e.target.value)}
                placeholder="Ej. Entrega de equipos como abono a cuenta por pagar"
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={onCerrar}
                className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando || resumenSel.count === 0}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
              >
                {guardando && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                Confirmar Abono con Mercancía
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
