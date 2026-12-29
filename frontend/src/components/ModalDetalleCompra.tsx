"use client";

import React, { useEffect, useState } from "react";
import {
  AlertCircle,
  Building2,
  Cpu,
  CreditCard,
  Laptop,
  Loader2,
  Package,
  X,
} from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface DetalleCompraResp {
  compra: {
    id: number;
    codigo: string;
    tipo_ingreso: string;
    estado: string;
    fecha_compra: string | null;
    factura_orden: string;
    proveedor_nombre: string;
    tracking_guia: string;
    costo_flete_usd: number;
    total_compra_usd: number;
    pagado_contado_usd: number;
    saldo_por_pagar_usd: number;
    registrado_por: string;
    fecha_recepcion: string | null;
    recibido_por: string;
    nota: string;
    creado_en: string | null;
  };
  equipos: {
    id: number;
    serial: string;
    sku: string;
    modelo: string;
    ubicacion: string;
    estado: string;
    costo_compra_usd: number;
    costo_flete_usd: number;
    costo_final_usd: number;
    precio_promo_usd: number;
  }[];
  componentes: {
    id: number;
    articulo_id: number;
    sku: string;
    descripcion: string;
    categoria: string;
    cantidad: number;
    cantidad_recibida: number;
    costo_unitario_usd: number;
    costo_flete_unitario_usd: number;
    subtotal_usd: number;
  }[];
  pagos: {
    id: number;
    fecha: string | null;
    instrumento: string;
    moneda: string;
    monto_moneda_origen: number;
    usd_nominal: number;
    referencia: string;
    nota: string;
  }[];
  cuentas_por_pagar: {
    id: number;
    proveedor_nombre: string;
    concepto: string;
    referencia: string;
    fecha_vencimiento: string | null;
    monto_original_usd: number;
    monto_pendiente_usd: number;
    estado: string;
  }[];
}

export default function ModalDetalleCompra({
  compraId,
  alCerrar,
}: {
  compraId: number;
  alCerrar: () => void;
}) {
  const [datos, setDatos] = useState<DetalleCompraResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let activo = true;
    const cargar = async () => {
      setCargando(true);
      setError(null);
      try {
        const resp = await solicitarApi<DetalleCompraResp>(
          `/api/logistica/ingresos/${compraId}/detalle`
        );
        if (activo) setDatos(resp);
      } catch (err) {
        if (activo) {
          setError(
            err instanceof ErrorApi
              ? err.message
              : "No se pudo cargar el detalle de la compra."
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
  }, [compraId]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-3 sm:p-6 backdrop-blur-xs">
      <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 bg-slate-50 px-6 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-full bg-[#1F3673] px-2.5 py-0.5 font-mono text-xs font-bold text-white">
                {datos?.compra.codigo || `Compra #${compraId}`}
              </span>
              {datos?.compra.estado && (
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                    datos.compra.estado === "RECIBIDA"
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-amber-100 text-amber-800"
                  }`}
                >
                  {datos.compra.estado}
                </span>
              )}
              {datos?.compra.factura_orden && (
                <span className="text-xs font-semibold text-slate-600">
                  Doc: {datos.compra.factura_orden}
                </span>
              )}
            </div>
            <h3 className="mt-1 truncate text-lg font-extrabold text-slate-900">
              {datos?.compra.proveedor_nombre || "Cargando detalle de compra..."}
            </h3>
            {datos && (
              <p className="mt-0.5 text-xs text-slate-500">
                Fecha: {datos.compra.fecha_compra || "—"} · Registrado por:{" "}
                <strong>{datos.compra.registrado_por || "—"}</strong>
                {datos.compra.recibido_por
                  ? ` · Recibido por: ${datos.compra.recibido_por}`
                  : ""}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="rounded-lg p-2 text-slate-500 hover:bg-slate-200/70 hover:text-slate-900"
            aria-label="Cerrar"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 space-y-5 overflow-y-auto p-6">
          {cargando && (
            <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              Cargando detalle de compra...
            </div>
          )}

          {error && (
            <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
              <AlertCircle className="h-4 w-4 shrink-0" />
              {error}
            </div>
          )}

          {!cargando && datos && (
            <>
              {/* KPIs financieros */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="text-[11px] font-bold uppercase text-slate-500">
                    Total de la Compra
                  </p>
                  <p className="mt-1 text-xl font-black text-slate-900">
                    {formatearUsd(datos.compra.total_compra_usd)}
                  </p>
                </div>
                <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-4">
                  <p className="text-[11px] font-bold uppercase text-emerald-700">
                    Pagado de Contado
                  </p>
                  <p className="mt-1 text-xl font-black text-emerald-700">
                    {formatearUsd(datos.compra.pagado_contado_usd)}
                  </p>
                </div>
                <div
                  className={`rounded-xl border p-4 ${
                    datos.compra.saldo_por_pagar_usd > 0.009
                      ? "border-amber-200 bg-amber-50/70"
                      : "border-slate-200 bg-slate-50"
                  }`}
                >
                  <p className="text-[11px] font-bold uppercase text-slate-500">
                    Saldo Por Pagar (CxP)
                  </p>
                  <p
                    className={`mt-1 text-xl font-black ${
                      datos.compra.saldo_por_pagar_usd > 0.009
                        ? "text-amber-700"
                        : "text-slate-700"
                    }`}
                  >
                    {formatearUsd(datos.compra.saldo_por_pagar_usd)}
                  </p>
                </div>
              </div>

              {/* Método de Pago / Cuenta por Pagar */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <h4 className="mb-2.5 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
                    <CreditCard className="h-3.5 w-3.5 text-emerald-600" />
                    Método de Pago Usado ({datos.pagos.length})
                  </h4>
                  {datos.pagos.length === 0 ? (
                    <p className="text-xs text-slate-500">
                      Sin pagos de contado registrados en caja/banco.
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {datos.pagos.map((p) => (
                        <div
                          key={p.id}
                          className="rounded-lg border border-emerald-100 bg-emerald-50/40 p-2.5 text-xs"
                        >
                          <div className="flex items-center justify-between font-bold text-slate-900">
                            <span>
                              {p.instrumento} ({p.moneda})
                            </span>
                            <span className="text-emerald-700">
                              {formatearUsd(p.usd_nominal)}
                            </span>
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-600">
                            Ref: <span className="font-mono">{p.referencia || "—"}</span> · Fecha:{" "}
                            {p.fecha || "—"}
                          </div>
                          {p.nota && (
                            <p className="mt-0.5 text-[11px] text-slate-500">{p.nota}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <h4 className="mb-2.5 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
                    <Building2 className="h-3.5 w-3.5 text-amber-600" />
                    Cuenta Por Pagar / Acreedor ({datos.cuentas_por_pagar.length})
                  </h4>
                  {datos.cuentas_por_pagar.length === 0 ? (
                    <p className="text-xs text-slate-500">
                      Esta compra no generó deuda pendiente (CxP).
                    </p>
                  ) : (
                    <div className="space-y-2">
                      {datos.cuentas_por_pagar.map((cxp) => (
                        <div
                          key={cxp.id}
                          className="rounded-lg border border-amber-200 bg-amber-50/60 p-2.5 text-xs"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold text-slate-900">
                              Se debe a: {cxp.proveedor_nombre}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                                cxp.estado === "PAGADA"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : "bg-amber-200 text-amber-900"
                              }`}
                            >
                              {cxp.estado}
                            </span>
                          </div>
                          <div className="mt-1 flex items-center justify-between text-[11px] text-slate-700">
                            <span>Original: {formatearUsd(cxp.monto_original_usd)}</span>
                            <span className="font-black text-amber-800">
                              Pendiente: {formatearUsd(cxp.monto_pendiente_usd)}
                            </span>
                          </div>
                          <div className="mt-0.5 text-[11px] text-slate-500">
                            Ref: <span className="font-mono">{cxp.referencia || "—"}</span>
                            {cxp.fecha_vencimiento ? ` · Vence: ${cxp.fecha_vencimiento}` : ""}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Detalle de Componentes Comprados */}
              {datos.componentes.length > 0 && (
                <div>
                  <h4 className="mb-2 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
                    <Cpu className="h-3.5 w-3.5 text-[#0FA8E0]" />
                    Componentes / Accesorios Comprados ({datos.componentes.length} ítem(s))
                  </h4>
                  <div className="overflow-x-auto rounded-xl border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-200 bg-slate-50 text-[10px] uppercase text-slate-500">
                        <tr>
                          <th className="px-3 py-2">SKU</th>
                          <th className="px-3 py-2">Descripción</th>
                          <th className="px-3 py-2 text-center">Cant.</th>
                          <th className="px-3 py-2 text-right">Costo Unit.</th>
                          <th className="px-3 py-2 text-right">Subtotal</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {datos.componentes.map((comp) => (
                          <tr key={comp.id}>
                            <td className="px-3 py-2 font-mono font-bold text-[#1F3673]">
                              {comp.sku}
                            </td>
                            <td className="px-3 py-2 font-medium text-slate-800">
                              {comp.descripcion}
                            </td>
                            <td className="px-3 py-2 text-center font-bold">
                              {comp.cantidad}
                            </td>
                            <td className="px-3 py-2 text-right tabular-nums">
                              {formatearUsd(comp.costo_unitario_usd + comp.costo_flete_unitario_usd)}
                            </td>
                            <td className="px-3 py-2 text-right font-bold text-slate-900 tabular-nums">
                              {formatearUsd(comp.subtotal_usd)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Detalle de Equipos Comprados */}
              {datos.equipos.length > 0 && (
                <div>
                  <h4 className="mb-2 flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-600">
                    <Laptop className="h-3.5 w-3.5 text-[#1F3673]" />
                    Equipos Comprados ({datos.equipos.length})
                  </h4>
                  <div className="overflow-x-auto rounded-xl border border-slate-200">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-200 bg-slate-50 text-[10px] uppercase text-slate-500">
                        <tr>
                          <th className="px-3 py-2">Serial</th>
                          <th className="px-3 py-2">Modelo / SKU</th>
                          <th className="px-3 py-2">Ubicación</th>
                          <th className="px-3 py-2">Estado</th>
                          <th className="px-3 py-2 text-right">Costo Compra</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {datos.equipos.map((eq) => (
                          <tr key={eq.id}>
                            <td className="px-3 py-2 font-mono font-bold text-[#1F3673]">
                              {eq.serial}
                            </td>
                            <td className="px-3 py-2">
                              <div className="font-semibold text-slate-800">{eq.modelo}</div>
                              {eq.sku && (
                                <div className="font-mono text-[10px] text-slate-400">
                                  {eq.sku}
                                </div>
                              )}
                            </td>
                            <td className="px-3 py-2 text-slate-600">{eq.ubicacion || "—"}</td>
                            <td className="px-3 py-2">
                              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-700">
                                {eq.estado}
                              </span>
                            </td>
                            <td className="px-3 py-2 text-right font-bold text-slate-900 tabular-nums">
                              {formatearUsd(eq.costo_compra_usd + eq.costo_flete_usd)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {datos.componentes.length === 0 && datos.equipos.length === 0 && (
                <div className="flex items-center justify-center gap-2 rounded-xl border border-dashed border-slate-200 p-6 text-xs text-slate-500">
                  <Package className="h-4 w-4" />
                  Sin ítems detallados asociados a esta compra.
                </div>
              )}

              {datos.compra.nota && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-600">
                  <strong className="text-slate-700">Observaciones:</strong> {datos.compra.nota}
                </div>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <div className="flex justify-end border-t border-slate-200 bg-slate-50 px-6 py-3">
          <button
            type="button"
            onClick={alCerrar}
            className="rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
          >
            Cerrar
          </button>
        </div>
      </div>
    </div>
  );
}
