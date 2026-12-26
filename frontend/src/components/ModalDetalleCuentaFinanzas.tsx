"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  BookOpen,
  CreditCard,
  FileText,
  History,
  Link2,
  ShieldCheck,
  X,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface LineaAsientoDetalle {
  cuenta_codigo: string;
  cuenta_nombre: string;
  debe_usd: number;
  haber_usd: number;
  nota: string;
}

interface AsientoDetalleCuenta {
  id: number;
  fecha: string | null;
  origen_tipo: string;
  origen_id: string;
  descripcion: string;
  creado_por: string;
  toca_caja_bancos: boolean;
  total_debe_usd: number;
  total_haber_usd: number;
  detalles: LineaAsientoDetalle[];
}

interface PagoDetalleCuenta {
  id: number;
  fecha: string | null;
  tipo_movimiento: string;
  tipo_documento: string;
  instrumento: string;
  moneda: string;
  monto_moneda_origen: number;
  usd_nominal: number;
  usd_real: number;
  referencia: string;
  estado_verificacion: string;
  nota: string;
}

interface AuditDetalleCuenta {
  id: number;
  fecha: string | null;
  modulo: string;
  accion: string;
  entidad_id: string;
  usuario: string;
  resumen: string;
  severidad: string;
}

interface CuentaRelacionada {
  id: number;
  tipo: "CXC" | "CXP";
  contraparte: string;
  referencia: string;
  concepto: string;
  monto_original_usd: number;
  monto_pendiente_usd: number;
  estado: string;
}

interface RespuestaDetalleCuenta {
  tipo_cuenta: "CXC" | "CXP";
  cuenta: {
    id: number;
    contraparte: string;
    referencia: string;
    sucursal: string;
    fecha: string | null;
    fecha_vencimiento: string | null;
    estado: string;
    monto_original_usd: number;
    monto_abonado_usd: number;
    saldo_pendiente_usd: number;
    observaciones: string;
  };
  pagos: PagoDetalleCuenta[];
  asientos: AsientoDetalleCuenta[];
  auditoria: AuditDetalleCuenta[];
  cuentas_relacionadas: CuentaRelacionada[];
}

export function ModalDetalleCuentaFinanzas({
  tipo,
  cuentaId,
  onCerrar,
  onSeleccionarCuenta,
}: {
  tipo: "CXC" | "CXP";
  cuentaId: number;
  onCerrar: () => void;
  onSeleccionarCuenta?: (nuevoTipo: "CXC" | "CXP", nuevoId: number) => void;
}) {
  const [datos, setDatos] = useState<RespuestaDetalleCuenta | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let activo = true;
    const cargar = async () => {
      setCargando(true);
      setError(null);
      try {
        const ruta =
          tipo === "CXC"
            ? `/api/finanzas/cxc/${cuentaId}/detalle`
            : `/api/finanzas/cxp/${cuentaId}/detalle`;
        const resp = await solicitarApi<RespuestaDetalleCuenta>(ruta);
        if (activo) setDatos(resp);
      } catch (err) {
        if (activo) {
          setError(
            err instanceof ErrorApi
              ? err.message
              : "No se pudo cargar el detalle de la cuenta."
          );
        }
      } finally {
        if (activo) setCargando(false);
      }
    };
    void cargar();
    return () => {
      activo = false;
    };
  }, [tipo, cuentaId]);

  const badgeEstado = (estado: string) => {
    if (estado === "PAGADA") {
      return "bg-emerald-50 text-emerald-700 border-emerald-200";
    }
    if (estado === "PARCIAL") {
      return "bg-amber-50 text-amber-700 border-amber-200";
    }
    return "bg-rose-50 text-rose-700 border-rose-200";
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-3 sm:p-6">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-4xl max-h-[90vh] flex flex-col overflow-hidden">
        {/* Header */}
        <div className="px-6 py-4 bg-slate-50 border-b border-slate-200 flex items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold border ${
                  tipo === "CXC"
                    ? "bg-sky-50 text-[#0FA8E0] border-sky-200"
                    : "bg-indigo-50 text-indigo-700 border-indigo-200"
                }`}
              >
                {tipo === "CXC" ? "CUENTA POR COBRAR" : "CUENTA POR PAGAR"} #{cuentaId}
              </span>
              {datos?.cuenta.estado && (
                <span
                  className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold border ${badgeEstado(
                    datos.cuenta.estado
                  )}`}
                >
                  {datos.cuenta.estado}
                </span>
              )}
              {datos?.cuenta.referencia && (
                <span className="text-xs font-mono font-semibold text-slate-600">
                  {datos.cuenta.referencia}
                </span>
              )}
            </div>
            <h3 className="text-lg font-extrabold text-slate-900 mt-1 truncate">
              {datos?.cuenta.contraparte || "Cargando detalle..."}
            </h3>
            {datos && (
              <p className="text-xs text-slate-500 mt-0.5">
                {datos.cuenta.sucursal}
                {datos.cuenta.fecha ? ` · Fecha: ${datos.cuenta.fecha}` : ""}
                {datos.cuenta.fecha_vencimiento
                  ? ` · Vence: ${datos.cuenta.fecha_vencimiento}`
                  : ""}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-2 rounded-lg text-slate-500 hover:bg-slate-200/70 hover:text-slate-900 transition-colors shrink-0"
            aria-label="Cerrar detalle"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Body */}
        <div className="p-6 overflow-y-auto space-y-6 flex-1">
          {cargando && (
            <div className="py-12 text-center text-sm text-slate-500">
              Cargando historial de cruces, pagos y asientos contables...
            </div>
          )}

          {error && (
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-sm flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              {error}
            </div>
          )}

          {!cargando && datos && (
            <>
              {/* 3 KPIs de saldo */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div className="p-4 rounded-xl bg-slate-50 border border-slate-200">
                  <p className="text-[11px] font-bold uppercase text-slate-500">
                    Monto Original
                  </p>
                  <p className="text-xl font-black text-slate-900 mt-1">
                    {formatearUsd(datos.cuenta.monto_original_usd)}
                  </p>
                </div>
                <div className="p-4 rounded-xl bg-emerald-50/70 border border-emerald-200">
                  <p className="text-[11px] font-bold uppercase text-emerald-700">
                    Total Abonado / Cruzado
                  </p>
                  <p className="text-xl font-black text-emerald-700 mt-1">
                    {formatearUsd(datos.cuenta.monto_abonado_usd)}
                  </p>
                </div>
                <div
                  className={`p-4 rounded-xl border ${
                    datos.cuenta.saldo_pendiente_usd > 0.009
                      ? "bg-amber-50/70 border-amber-200"
                      : "bg-slate-50 border-slate-200"
                  }`}
                >
                  <p className="text-[11px] font-bold uppercase text-slate-500">
                    Saldo Pendiente
                  </p>
                  <p
                    className={`text-xl font-black mt-1 ${
                      datos.cuenta.saldo_pendiente_usd > 0.009
                        ? "text-amber-700"
                        : "text-slate-700"
                    }`}
                  >
                    {formatearUsd(datos.cuenta.saldo_pendiente_usd)}
                  </p>
                </div>
              </div>

              {/* Observaciones / Concepto */}
              {datos.cuenta.observaciones && (
                <div className="p-4 rounded-xl bg-sky-50/50 border border-sky-200/80">
                  <p className="text-[11px] font-bold uppercase text-sky-800 flex items-center gap-1.5 mb-1">
                    <FileText className="w-3.5 h-3.5" />
                    Detalle / Observaciones de la Cuenta
                  </p>
                  <p className="text-sm text-slate-700 whitespace-pre-wrap">
                    {datos.cuenta.observaciones}
                  </p>
                </div>
              )}

              {/* Cuentas relacionadas del mismo tercero */}
              {datos.cuentas_relacionadas.length > 0 && (
                <div>
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 flex items-center gap-1.5 mb-2.5">
                    <Link2 className="w-3.5 h-3.5 text-[#0FA8E0]" />
                    Otras cuentas vinculadas a {datos.cuenta.contraparte} ({datos.cuentas_relacionadas.length})
                  </h4>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    {datos.cuentas_relacionadas.map((rel) => (
                      <button
                        key={`${rel.tipo}-${rel.id}`}
                        type="button"
                        onClick={() =>
                          onSeleccionarCuenta && onSeleccionarCuenta(rel.tipo, rel.id)
                        }
                        className="text-left p-3 rounded-xl border border-slate-200 hover:border-[#0FA8E0] hover:bg-sky-50/40 transition-colors flex items-center justify-between gap-3"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                              {rel.tipo} #{rel.id}
                            </span>
                            <span
                              className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${badgeEstado(
                                rel.estado
                              )}`}
                            >
                              {rel.estado}
                            </span>
                            <span className="text-xs font-mono text-slate-500 truncate">
                              {rel.referencia}
                            </span>
                          </div>
                          <p className="text-xs text-slate-700 truncate mt-1">
                            {rel.concepto || rel.contraparte}
                          </p>
                        </div>
                        <div className="text-right shrink-0 flex items-center gap-2">
                          <div>
                            <p className="text-xs font-bold text-slate-900">
                              {formatearUsd(rel.monto_pendiente_usd)}
                            </p>
                            <p className="text-[10px] text-slate-400">
                              de {formatearUsd(rel.monto_original_usd)}
                            </p>
                          </div>
                          <ArrowRight className="w-3.5 h-3.5 text-slate-400" />
                        </div>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {/* Asientos Contables y Cruces */}
              <div>
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 flex items-center gap-1.5 mb-2.5">
                  <BookOpen className="w-3.5 h-3.5 text-[#0FA8E0]" />
                  Detalle de Cruces, Mercancía y Asientos Contables ({datos.asientos.length})
                </h4>
                {datos.asientos.length === 0 ? (
                  <div className="p-4 rounded-xl border border-dashed border-slate-200 text-xs text-slate-500 text-center">
                    No hay asientos contables de cruce vinculados directamente a esta cuenta.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {datos.asientos.map((a) => (
                      <div
                        key={a.id}
                        className="rounded-xl border border-slate-200 overflow-hidden bg-white"
                      >
                        <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-100 flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-xs font-mono font-bold text-slate-700">
                              {a.fecha || "—"}
                            </span>
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-indigo-50 text-indigo-700 border border-indigo-200">
                              {a.origen_tipo}
                            </span>
                            {a.origen_id && (
                              <span className="text-[11px] font-mono text-slate-500">
                                {a.origen_id}
                              </span>
                            )}
                            {!a.toca_caja_bancos && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200">
                                No líquido (sin 1.1.01)
                              </span>
                            )}
                          </div>
                          <span className="text-xs font-extrabold text-slate-900">
                            {formatearUsd(a.total_debe_usd)}
                          </span>
                        </div>
                        <div className="px-4 py-2.5">
                          <p className="text-sm font-semibold text-slate-800 mb-2">
                            {a.descripcion}
                          </p>
                          <div className="overflow-x-auto">
                            <table className="w-full text-xs">
                              <thead>
                                <tr className="text-[10px] uppercase text-slate-400 border-b border-slate-100">
                                  <th className="py-1 text-left">Cuenta</th>
                                  <th className="py-1 text-left">Detalle</th>
                                  <th className="py-1 text-right">Debe</th>
                                  <th className="py-1 text-right">Haber</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-50">
                                {a.detalles.map((d, idx) => (
                                  <tr key={idx}>
                                    <td className="py-1.5 pr-2 font-mono text-slate-700 whitespace-nowrap">
                                      {d.cuenta_codigo}{" "}
                                      <span className="font-sans text-slate-600">
                                        {d.cuenta_nombre}
                                      </span>
                                    </td>
                                    <td className="py-1.5 pr-2 text-slate-500">
                                      {d.nota || "—"}
                                    </td>
                                    <td className="py-1.5 text-right font-semibold text-slate-800 whitespace-nowrap">
                                      {d.debe_usd > 0 ? formatearUsd(d.debe_usd) : "—"}
                                    </td>
                                    <td className="py-1.5 text-right font-semibold text-slate-800 whitespace-nowrap">
                                      {d.haber_usd > 0 ? formatearUsd(d.haber_usd) : "—"}
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                          <p className="text-[10px] text-slate-400 mt-1.5">
                            Asiento #{a.id} · Registrado por: {a.creado_por || "Sistema"}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Pagos / Abonos Líquidos */}
              <div>
                <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 flex items-center gap-1.5 mb-2.5">
                  <CreditCard className="w-3.5 h-3.5 text-emerald-600" />
                  Pagos y Abonos en Tesorería ({datos.pagos.length})
                </h4>
                {datos.pagos.length === 0 ? (
                  <div className="p-4 rounded-xl border border-dashed border-slate-200 text-xs text-slate-500 text-center">
                    No hay pagos líquidos registrados directamente contra esta cuenta.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-slate-200">
                    <table className="w-full text-xs">
                      <thead className="bg-slate-50 text-[10px] uppercase text-slate-500 border-b border-slate-200">
                        <tr>
                          <th className="px-3 py-2 text-left">Fecha</th>
                          <th className="px-3 py-2 text-left">Instrumento</th>
                          <th className="px-3 py-2 text-left">Ref</th>
                          <th className="px-3 py-2 text-right">Monto</th>
                          <th className="px-3 py-2 text-left">Nota</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {datos.pagos.map((p) => (
                          <tr key={p.id}>
                            <td className="px-3 py-2 font-mono text-slate-700 whitespace-nowrap">
                              {p.fecha || "—"}
                            </td>
                            <td className="px-3 py-2 font-semibold text-slate-800">
                              {p.instrumento || p.tipo_documento}
                            </td>
                            <td className="px-3 py-2 font-mono text-slate-600">
                              {p.referencia || "—"}
                            </td>
                            <td className="px-3 py-2 text-right font-bold text-emerald-700 whitespace-nowrap">
                              {formatearUsd(p.usd_nominal)}
                              {p.moneda !== "USD" && (
                                <span className="block text-[10px] font-normal text-slate-400">
                                  {p.monto_moneda_origen.toLocaleString("es-VE", {
                                    minimumFractionDigits: 2,
                                  })}{" "}
                                  {p.moneda}
                                </span>
                              )}
                            </td>
                            <td className="px-3 py-2 text-slate-600 max-w-xs truncate">
                              {p.nota || "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Auditoría */}
              {datos.auditoria.length > 0 && (
                <div>
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-600 flex items-center gap-1.5 mb-2.5">
                    <ShieldCheck className="w-3.5 h-3.5 text-slate-500" />
                    Trazabilidad y Auditoría ({datos.auditoria.length})
                  </h4>
                  <div className="space-y-1.5">
                    {datos.auditoria.map((au) => (
                      <div
                        key={au.id}
                        className="px-3 py-2 rounded-lg bg-slate-50 border border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <History className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                          <span className="font-bold text-slate-700">
                            {au.accion}
                          </span>
                          <span className="text-slate-500 truncate">
                            {au.resumen || au.entidad_id}
                          </span>
                        </div>
                        <span className="text-[11px] text-slate-400 shrink-0">
                          {au.usuario || "Sistema"} ·{" "}
                          {au.fecha ? au.fecha.slice(0, 16).replace("T", " ") : ""}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 bg-slate-50 border-t border-slate-200 flex justify-end">
          <button
            type="button"
            onClick={onCerrar}
            className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold"
          >
            Cerrar
          </button>
        </div>
      </div>
    </div>
  );
}
