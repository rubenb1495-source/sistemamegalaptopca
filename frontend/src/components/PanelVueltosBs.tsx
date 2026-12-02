"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Loader2,
  Send,
  Smartphone,
  X,
} from "lucide-react";
import {
  ErrorApi,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

interface VueltoItem {
  id: number;
  venta_id: number;
  numero_venta: string;
  sucursal: string;
  cliente: string;
  fecha_venta: string;
  fecha_limite_pago: string;
  monto_usd: number;
  tasa_usdt_aplicada: number;
  monto_bs: number;
  telefono_destino: string;
  cedula_destino: string;
  banco_destino: string;
  nota: string;
  estado: "PENDIENTE" | "PAGADO" | "ANULADO";
  fecha_pago: string | null;
  instrumento_pago: string;
  referencia_pago: string;
  pagado_por: string;
}

interface CuentaBsItem {
  id: number;
  nombre: string;
  moneda: string;
}

interface RespuestaVueltos {
  resumen: {
    total_registros: number;
    cantidad_pendientes: number;
    cantidad_vencidos?: number;
    cantidad_pagados: number;
    total_pendiente_usd: number;
    total_pendiente_bs: number;
    total_pagado_usd: number;
    total_pagado_bs: number;
  };
  tasa_bcv_hoy?: number;
  tasa_usdt_hoy?: number;
  items: VueltoItem[];
  cuentas_bs_disponibles?: CuentaBsItem[];
}

export default function PanelVueltosBs({ esAdmin }: { esAdmin: boolean }) {
  const [data, setData] = useState<RespuestaVueltos | null>(null);
  const [cargando, setCargando] = useState(true);
  const [filtroEstado, setFiltroEstado] = useState<"PENDIENTE" | "PAGADO" | "">(
    "PENDIENTE"
  );
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [vueltoSel, setVueltoSel] = useState<VueltoItem | null>(null);
  const [cuentaSalidaId, setCuentaSalidaId] = useState("");
  const [referenciaPago, setReferenciaPago] = useState("");
  const [notaPago, setNotaPago] = useState("");
  const [tipoTasaPago, setTipoTasaPago] = useState<"ORIGINAL" | "USDT" | "BCV" | "BS_EXACTO">("ORIGINAL");
  const [montoBsOverride, setMontoBsOverride] = useState("");
  const [pagando, setPagando] = useState(false);
  const [copiadoId, setCopiadoId] = useState<number | null>(null);

  const calcularMontoBsFinal = (v: VueltoItem): number => {
    if (tipoTasaPago === "USDT" && (data?.tasa_usdt_hoy || 0) > 0) {
      return Math.round(v.monto_usd * (data?.tasa_usdt_hoy || 0) * 100) / 100;
    }
    if (tipoTasaPago === "BCV" && (data?.tasa_bcv_hoy || 0) > 0) {
      return Math.round(v.monto_usd * (data?.tasa_bcv_hoy || 0) * 100) / 100;
    }
    if (tipoTasaPago === "BS_EXACTO") {
      const n = Number(montoBsOverride);
      return Number.isFinite(n) && n > 0 ? n : v.monto_bs;
    }
    return v.monto_bs;
  };

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = filtroEstado ? `?estado=${filtroEstado}` : "";
      const res = await solicitarApi<RespuestaVueltos>(
        `/api/administracion/vueltos${qs}`
      );
      setData(res);
      const cuentas = res.cuentas_bs_disponibles || [];
      if (cuentas.length > 0 && !cuentaSalidaId) {
        setCuentaSalidaId(String(cuentas[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron cargar las solicitudes de vueltos en Bs."
      );
    } finally {
      setCargando(false);
    }
  }, [filtroEstado, cuentaSalidaId]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const copiarDatosPm = (v: VueltoItem) => {
    const texto = [
      `Nota: ${v.numero_venta}`,
      `Cliente: ${v.cliente}`,
      `Banco: ${v.banco_destino || "—"}`,
      `Teléfono: ${v.telefono_destino || "—"}`,
      `Cédula/RIF: ${v.cedula_destino || "—"}`,
      `Monto Bs: ${v.monto_bs.toFixed(2)} (USDT ${v.tasa_usdt_aplicada.toFixed(2)})`,
    ].join("\n");
    void navigator.clipboard.writeText(texto);
    setCopiadoId(v.id);
    setTimeout(() => setCopiadoId(null), 2000);
  };

  const confirmarPago = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!vueltoSel) return;
    if (!cuentaSalidaId) {
      setError("Selecciona la cuenta en Bolívares desde la que se pagó el vuelto.");
      return;
    }
    setPagando(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/administracion/vueltos/${vueltoSel.id}/pagar`, {
        method: "POST",
        body: JSON.stringify({
          instrumento_pago_id: Number(cuentaSalidaId),
          referencia_pago: referenciaPago.trim(),
          nota: notaPago.trim(),
          tipo_tasa: tipoTasaPago,
          monto_bs_override:
            tipoTasaPago === "BS_EXACTO" ? Number(montoBsOverride || 0) : null,
        }),
      });
      setExito(
        `Vuelto de la nota ${vueltoSel.numero_venta} marcado como PAGADO y conciliado en Tesorería y Contabilidad.`
      );
      setVueltoSel(null);
      setReferenciaPago("");
      setNotaPago("");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el pago del vuelto."
      );
    } finally {
      setPagando(false);
    }
  };

  const resumen = data?.resumen;
  const cuentasBs = data?.cuentas_bs_disponibles || [];
  const items = data?.items || [];

  return (
    <div className="space-y-5">
      {resumen && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="rounded-2xl border border-amber-200 bg-amber-50/80 p-4">
            <p className="text-[11px] font-bold uppercase text-amber-800">
              Pendientes por Pagar
            </p>
            <p className="text-2xl font-black text-amber-950 mt-1">
              {resumen.cantidad_pendientes}
            </p>
            <p className="text-xs text-amber-800 mt-0.5">
              {formatearUsd(resumen.total_pendiente_usd)} ·{" "}
              {formatearBs(resumen.total_pendiente_bs)}
            </p>
          </div>
          <div className="rounded-2xl border border-rose-200 bg-rose-50/80 p-4">
            <p className="text-[11px] font-bold uppercase text-rose-800">
              Vencidos
            </p>
            <p className="text-2xl font-black text-rose-900 mt-1">
              {resumen.cantidad_vencidos ?? 0}
            </p>
            <p className="text-xs text-rose-700 mt-0.5">
              Plazo: próximo día hábil AM
            </p>
          </div>
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50/80 p-4">
            <p className="text-[11px] font-bold uppercase text-emerald-800">
              Pagados y Conciliados
            </p>
            <p className="text-2xl font-black text-emerald-900 mt-1">
              {resumen.cantidad_pagados}
            </p>
            <p className="text-xs text-emerald-800 mt-0.5">
              {formatearUsd(resumen.total_pagado_usd)} ·{" "}
              {formatearBs(resumen.total_pagado_bs)}
            </p>
          </div>
          <div className="rounded-2xl border border-sky-200 bg-sky-50/80 p-4">
            <p className="text-[11px] font-bold uppercase text-[#1F3673]">
              Total Histórico
            </p>
            <p className="text-2xl font-black text-[#1F3673] mt-1">
              {resumen.total_registros}
            </p>
            <p className="text-xs text-slate-600 mt-0.5">
              Calculados a tasa USDT
            </p>
          </div>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          {(["PENDIENTE", "PAGADO", ""] as const).map((est) => (
            <button
              key={est || "ALL"}
              type="button"
              onClick={() => setFiltroEstado(est)}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer ${
                filtroEstado === est
                  ? "bg-[#1F3673] text-white"
                  : "bg-white border border-slate-200 text-slate-700 hover:bg-slate-50"
              }`}
            >
              {est === "PENDIENTE"
                ? "Pendientes"
                : est === "PAGADO"
                ? "Pagados"
                : "Todos"}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={() => void cargar()}
          className="px-3 py-1.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-bold cursor-pointer"
        >
          Actualizar
        </button>
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        {cargando ? (
          <div className="flex items-center justify-center gap-2 py-12 text-xs text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin text-[#1F3673]" />
            Cargando vueltos en Bs por Pago Móvil...
          </div>
        ) : items.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-500">
            No hay vueltos en Bs registrados para este filtro.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left whitespace-nowrap">
              <thead className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500">
                <tr>
                  <th className="px-3 py-3">Nota / Fecha</th>
                  <th className="px-3 py-3">Cliente / Destino Pago Móvil</th>
                  <th className="px-3 py-3 text-right">USD / Tasa USDT</th>
                  <th className="px-3 py-3 text-right">Monto Bs</th>
                  <th className="px-3 py-3">Fecha Límite</th>
                  <th className="px-3 py-3">Estado</th>
                  <th className="px-3 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((v) => (
                  <tr key={v.id} className="hover:bg-slate-50/70">
                    <td className="px-3 py-2.5">
                      <p className="font-mono font-bold text-[#1F3673]">
                        {v.numero_venta}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        {v.fecha_venta} · {v.sucursal}
                      </p>
                    </td>
                    <td className="px-3 py-2.5">
                      <p className="font-bold text-slate-800">{v.cliente}</p>
                      <p className="text-[11px] text-slate-600 font-mono flex items-center gap-1">
                        <Smartphone className="w-3 h-3 text-[#0FA8E0]" />
                        {v.banco_destino || "Banco N/D"} ·{" "}
                        {v.telefono_destino || "—"} · {v.cedula_destino || "—"}
                      </p>
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <p className="font-bold">{formatearUsd(v.monto_usd)}</p>
                      <p className="text-[10px] text-slate-500">
                        USDT {v.tasa_usdt_aplicada.toFixed(2)}
                      </p>
                    </td>
                    <td className="px-3 py-2.5 text-right font-black text-[#1F3673]">
                      {formatearBs(v.monto_bs)}
                    </td>
                    <td className="px-3 py-2.5">
                      <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-700">
                        <Clock className="w-3 h-3 text-amber-600" />
                        {v.fecha_limite_pago}
                      </span>
                    </td>
                    <td className="px-3 py-2.5">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          v.estado === "PAGADO"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {v.estado}
                      </span>
                      {v.referencia_pago && (
                        <p className="text-[10px] text-slate-500 font-mono mt-0.5">
                          Ref: {v.referencia_pago}
                        </p>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => copiarDatosPm(v)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 text-[11px] font-bold cursor-pointer"
                        >
                          {copiadoId === v.id ? (
                            <Check className="w-3 h-3 text-emerald-600" />
                          ) : (
                            <Copy className="w-3 h-3" />
                          )}
                          {copiadoId === v.id ? "Copiado" : "Copiar PM"}
                        </button>
                        {esAdmin && v.estado === "PENDIENTE" && (
                          <button
                            type="button"
                            onClick={() => {
                              setVueltoSel(v);
                              setReferenciaPago("");
                              setNotaPago("");
                              setTipoTasaPago("ORIGINAL");
                              setMontoBsOverride(String(v.monto_bs.toFixed(2)));
                            }}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white text-[11px] font-bold cursor-pointer"
                          >
                            <Send className="w-3 h-3" />
                            Marcar Pagado
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {vueltoSel && esAdmin && (
        <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden">
            <div className="flex items-center justify-between bg-[#1F3673] px-5 py-3.5 text-white">
              <span className="font-bold text-sm">
                Pagar Vuelto Pago Móvil · {vueltoSel.numero_venta}
              </span>
              <button
                type="button"
                onClick={() => setVueltoSel(null)}
                className="text-white/80 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={confirmarPago} className="p-5 space-y-3 text-xs">
              <div className="space-y-1.5">
                <p className="text-[10px] font-bold uppercase text-slate-600">
                  Modalidad de cálculo en Bs al pagar
                </p>
                <div className="grid grid-cols-4 gap-1.5">
                  {(
                    [
                      { id: "ORIGINAL", label: "Original" },
                      { id: "USDT", label: "Tasa USDT" },
                      { id: "BCV", label: "Tasa BCV" },
                      { id: "BS_EXACTO", label: "Bs Exacto" },
                    ] as const
                  ).map((op) => (
                    <button
                      key={op.id}
                      type="button"
                      onClick={() => setTipoTasaPago(op.id)}
                      className={`px-2 py-1.5 rounded-lg text-[11px] font-bold border cursor-pointer ${
                        tipoTasaPago === op.id
                          ? "bg-[#1F3673] text-white border-[#1F3673]"
                          : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
                      }`}
                    >
                      {op.label}
                    </button>
                  ))}
                </div>
                {tipoTasaPago === "BS_EXACTO" && (
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={montoBsOverride}
                    onChange={(e) => setMontoBsOverride(e.target.value)}
                    placeholder="Monto exacto en Bs a transferir"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold"
                  />
                )}
              </div>
              <div className="rounded-xl bg-sky-50 border border-sky-200 p-3 space-y-1">
                <p className="font-bold text-[#1F3673]">
                  Monto a transferir: {formatearBs(calcularMontoBsFinal(vueltoSel))} (
                  {formatearUsd(vueltoSel.monto_usd)} ·{" "}
                  {tipoTasaPago === "BCV"
                    ? `BCV ${(data?.tasa_bcv_hoy || vueltoSel.tasa_usdt_aplicada).toFixed(2)}`
                    : tipoTasaPago === "USDT"
                    ? `USDT ${(data?.tasa_usdt_hoy || vueltoSel.tasa_usdt_aplicada).toFixed(2)}`
                    : tipoTasaPago === "BS_EXACTO"
                    ? "Bs Exacto"
                    : `Tasa ${vueltoSel.tasa_usdt_aplicada.toFixed(2)}`}
                  )
                </p>
                <p className="text-slate-700 font-mono">
                  {vueltoSel.banco_destino} · {vueltoSel.telefono_destino} ·{" "}
                  {vueltoSel.cedula_destino}
                </p>
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  Cuenta Bancaria en Bs de salida *
                </label>
                <select
                  required
                  value={cuentaSalidaId}
                  onChange={(e) => setCuentaSalidaId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs"
                >
                  {cuentasBs.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.nombre} ({c.moneda})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  N° Referencia Pago Móvil *
                </label>
                <input
                  type="text"
                  required
                  value={referenciaPago}
                  onChange={(e) => setReferenciaPago(e.target.value)}
                  placeholder="Ej: 00458912"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono text-xs"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  Nota (opcional)
                </label>
                <input
                  type="text"
                  value={notaPago}
                  onChange={(e) => setNotaPago(e.target.value)}
                  placeholder="Observación del pago..."
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setVueltoSel(null)}
                  className="px-3.5 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={pagando}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  {pagando ? "Registrando..." : "Confirmar Pago"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
