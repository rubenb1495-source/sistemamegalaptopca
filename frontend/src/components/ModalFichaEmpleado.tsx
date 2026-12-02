"use client";

import React, { useEffect, useState } from "react";
import {
  Banknote,
  Briefcase,
  FileDown,
  Loader2,
  ShieldCheck,
  TrendingUp,
  User,
  Wallet,
  X,
} from "lucide-react";
import {
  ErrorApi,
  formatearUsd,
  obtenerToken,
  solicitarApi,
  URL_BASE_API,
} from "@/servicios/api";

interface FichaIntegralResp {
  perfil: {
    usuario_id: number;
    nombre: string;
    cedula: string;
    telefono: string;
    correo: string;
    usuario: string;
    rol: string;
    modalidad: string;
    sucursal: string;
    cargo: string;
    fecha_ingreso: string | null;
    fecha_egreso: string | null;
    horas_jornada_diaria: number;
    tipo_contrato: string;
    cuenta_bancaria_pago: string;
    tiene_acceso: boolean;
    activo: boolean;
  };
  paquete_salarial: {
    salario_base_usd: number;
    bono_alimentacion_usd: number;
    bonos_fijos_usd: number;
    total_mensual_usd: number;
    quincena_base_usd: number;
    salario_diario_usd: number;
    salario_hora_usd: number;
    esquema_comision: string;
  };
  estado_quincena_actual: {
    quincena: string;
    etiqueta_quincena: string;
    sueldo_quincenal_asignado: number;
    total_pagado_quincena: number;
    faltante_sueldo: number;
    quincena_pagada_completa: boolean;
  };
  resumen_deudas: {
    total_otorgado_usd: number;
    total_descontado_usd: number;
    saldo_pendiente_usd: number;
    items: Array<{
      id: number;
      fecha: string;
      tipo: string;
      monto_original_usd: number;
      saldo_pendiente_usd: number;
      estado: string;
      nota: string;
    }>;
  };
  historial_pagos_nomina: Array<{
    detalle_id: number;
    codigo: string;
    periodo: string;
    estado: string;
    referencia: string;
    neto_pagar_usd: number;
    descuentos_usd: number;
    dias_laborados: number;
    comprobante_pdf_url: string;
  }>;
  resumen_comercial: {
    cantidad_ventas_recientes: number;
    monto_vendido_reciente_usd: number;
    ultimas_ventas: Array<{
      id: number;
      numero_venta: string;
      fecha: string;
      origen_venta: string;
      total_promo_usd: number;
      estado_comision: string;
    }>;
  };
}

interface Props {
  usuarioId: number | null;
  alCerrar: () => void;
}

export default function ModalFichaEmpleado({ usuarioId, alCerrar }: Props) {
  const [ficha, setFicha] = useState<FichaIntegralResp | null>(null);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"PERFIL" | "PAGOS" | "DEUDAS" | "VENTAS">("PERFIL");

  useEffect(() => {
    if (!usuarioId) {
      setFicha(null);
      return;
    }
    let cancelado = false;
    const cargar = async () => {
      setCargando(true);
      setError(null);
      try {
        const resp = await solicitarApi<FichaIntegralResp>(
          `/api/nomina/ficha/${usuarioId}`
        );
        if (!cancelado) setFicha(resp);
      } catch (err) {
        if (!cancelado) {
          setError(
            err instanceof ErrorApi
              ? err.message
              : "No se pudo cargar la ficha integral del colaborador."
          );
        }
      } finally {
        if (!cancelado) setCargando(false);
      }
    };
    void cargar();
    return () => {
      cancelado = true;
    };
  }, [usuarioId]);

  if (!usuarioId) return null;

  const descargarPdf = async (url: string, codigo: string) => {
    try {
      const res = await fetch(`${URL_BASE_API}${url}`, {
        headers: { Authorization: `Bearer ${obtenerToken() || ""}` },
      });
      if (!res.ok) return;
      const blob = await res.blob();
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href;
      a.download = `Comprobante_${codigo}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(href);
    } catch {}
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-3xl max-h-[90vh] flex flex-col rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden">
        <div className="px-5 py-4 bg-[#1F3673] text-white flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-white/15 flex items-center justify-center">
              <User className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-black">
                {ficha ? ficha.perfil.nombre : "Ficha Integral del Colaborador"}
              </h3>
              <p className="text-[11px] text-white/80">
                {ficha
                  ? `${ficha.perfil.cargo} · ${ficha.perfil.sucursal} · C.I. ${ficha.perfil.cedula || "N/A"}`
                  : "Cargando información..."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={alCerrar}
            className="p-1.5 rounded-lg hover:bg-white/15 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="px-5 pt-3 pb-2 border-b border-slate-200 flex flex-wrap gap-2 bg-slate-50">
          {(
            [
              { id: "PERFIL", label: "Perfil y Paquete Salarial", icon: Briefcase },
              { id: "PAGOS", label: "Historial Pagos PDF", icon: Banknote },
              { id: "DEUDAS", label: "Adelantos y Préstamos", icon: Wallet },
              { id: "VENTAS", label: "Resumen Comercial", icon: TrendingUp },
            ] as const
          ).map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold cursor-pointer ${
                  tab === t.id
                    ? "bg-[#1F3673] text-white"
                    : "bg-white border border-slate-200 text-slate-600"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>

        <div className="p-5 overflow-y-auto space-y-4 flex-1">
          {cargando ? (
            <div className="py-12 flex items-center justify-center text-slate-500 gap-2 text-xs">
              <Loader2 className="w-5 h-5 animate-spin text-[#1F3673]" />
              Cargando ficha integral...
            </div>
          ) : error ? (
            <div className="rounded-xl bg-red-50 border border-red-200 p-4 text-xs text-red-700 font-semibold">
              {error}
            </div>
          ) : ficha ? (
            <>
              {tab === "PERFIL" && (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 tabular-nums">
                    <div className="rounded-xl border border-slate-200 p-3 bg-slate-50/70">
                      <p className="text-[10px] font-bold uppercase text-slate-500">Total Mensual</p>
                      <p className="text-lg font-black text-[#152652]">
                        {formatearUsd(ficha.paquete_salarial.total_mensual_usd)}
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-200 p-3 bg-slate-50/70">
                      <p className="text-[10px] font-bold uppercase text-slate-500">Quincena Base</p>
                      <p className="text-lg font-black text-[#1F3673]">
                        {formatearUsd(ficha.paquete_salarial.quincena_base_usd)}
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-200 p-3 bg-slate-50/70">
                      <p className="text-[10px] font-bold uppercase text-slate-500">Diario / Hora</p>
                      <p className="text-sm font-black text-slate-800 mt-1">
                        {formatearUsd(ficha.paquete_salarial.salario_diario_usd)} / ${ficha.paquete_salarial.salario_hora_usd.toFixed(2)}
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-200 p-3 bg-slate-50/70">
                      <p className="text-[10px] font-bold uppercase text-slate-500">Deuda Pendiente</p>
                      <p className="text-lg font-black text-amber-700">
                        {formatearUsd(ficha.resumen_deudas.saldo_pendiente_usd)}
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                    <div className="rounded-xl border border-slate-200 p-3.5 space-y-1.5">
                      <p className="font-black text-[#152652] uppercase text-[11px] flex items-center gap-1.5">
                        <ShieldCheck className="w-3.5 h-3.5 text-[#1F3673]" />
                        Datos Personales y Acceso
                      </p>
                      <p><span className="text-slate-500">Teléfono:</span> <strong>{ficha.perfil.telefono || "—"}</strong></p>
                      <p><span className="text-slate-500">Correo:</span> <strong>{ficha.perfil.correo || "—"}</strong></p>
                      <p><span className="text-slate-500">Usuario acceso:</span> <strong>{ficha.perfil.tiene_acceso ? ficha.perfil.usuario || "Activo" : "Sin acceso al sistema"}</strong></p>
                      <p><span className="text-slate-500">Ingreso / Egreso:</span> <strong>{ficha.perfil.fecha_ingreso || "—"}</strong> / <strong>{ficha.perfil.fecha_egreso || "Activo"}</strong></p>
                    </div>
                    <div className="rounded-xl border border-slate-200 p-3.5 space-y-1.5">
                      <p className="font-black text-[#152652] uppercase text-[11px]">
                        Condiciones Laborales y Pago
                      </p>
                      <p><span className="text-slate-500">Sueldo Base:</span> <strong>{formatearUsd(ficha.paquete_salarial.salario_base_usd)}</strong></p>
                      <p><span className="text-slate-500">Bonos Mensuales:</span> <strong>{formatearUsd(ficha.paquete_salarial.bono_alimentacion_usd + ficha.paquete_salarial.bonos_fijos_usd)}</strong></p>
                      <p><span className="text-slate-500">Comisiones:</span> <strong>{ficha.paquete_salarial.esquema_comision}</strong></p>
                      <p><span className="text-slate-500">Cuenta / Pago Móvil:</span> <strong>{ficha.perfil.cuenta_bancaria_pago || "No registrada"}</strong></p>
                    </div>
                  </div>
                </div>
              )}

              {tab === "PAGOS" && (
                <div className="rounded-xl border border-slate-200 overflow-hidden">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                      <tr>
                        <th className="px-3 py-2">Código / Periodo</th>
                        <th className="px-3 py-2 text-right">Días</th>
                        <th className="px-3 py-2 text-right">Neto USD</th>
                        <th className="px-3 py-2 text-right">Comprobante</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {ficha.historial_pagos_nomina.length === 0 ? (
                        <tr>
                          <td colSpan={4} className="px-3 py-6 text-center text-slate-400">
                            Sin pagos de nómina registrados.
                          </td>
                        </tr>
                      ) : (
                        ficha.historial_pagos_nomina.map((p) => (
                          <tr key={p.detalle_id}>
                            <td className="px-3 py-2">
                              <div className="font-mono font-bold text-[#1F3673]">{p.codigo}</div>
                              <div className="text-[10px] text-slate-500">{p.periodo}</div>
                            </td>
                            <td className="px-3 py-2 text-right font-semibold">{p.dias_laborados}</td>
                            <td className="px-3 py-2 text-right font-black text-[#152652]">
                              {formatearUsd(p.neto_pagar_usd)}
                            </td>
                            <td className="px-3 py-2 text-right">
                              <button
                                type="button"
                                onClick={() => void descargarPdf(p.comprobante_pdf_url, p.codigo)}
                                className="inline-flex items-center gap-1 rounded-lg bg-[#1F3673] text-white px-2.5 py-1 text-[10px] font-bold cursor-pointer"
                              >
                                <FileDown className="w-3 h-3" />
                                PDF
                              </button>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              )}

              {tab === "DEUDAS" && (
                <div className="rounded-xl border border-slate-200 overflow-hidden">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                      <tr>
                        <th className="px-3 py-2">Fecha</th>
                        <th className="px-3 py-2">Tipo</th>
                        <th className="px-3 py-2 text-right">Original</th>
                        <th className="px-3 py-2 text-right">Pendiente</th>
                        <th className="px-3 py-2">Estado</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {ficha.resumen_deudas.items.length === 0 ? (
                        <tr>
                          <td colSpan={5} className="px-3 py-6 text-center text-slate-400">
                            Sin adelantos ni préstamos registrados.
                          </td>
                        </tr>
                      ) : (
                        ficha.resumen_deudas.items.map((d) => (
                          <tr key={d.id}>
                            <td className="px-3 py-2 font-mono text-[11px]">{d.fecha}</td>
                            <td className="px-3 py-2 font-semibold">{d.tipo}</td>
                            <td className="px-3 py-2 text-right">{formatearUsd(d.monto_original_usd)}</td>
                            <td className="px-3 py-2 text-right font-black text-amber-700">
                              {formatearUsd(d.saldo_pendiente_usd)}
                            </td>
                            <td className="px-3 py-2">
                              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold">
                                {d.estado}
                              </span>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              )}

              {tab === "VENTAS" && (
                <div className="space-y-3">
                  <div className="text-xs text-slate-600">
                    Ventas recientes: <strong>{ficha.resumen_comercial.cantidad_ventas_recientes}</strong> ·
                    Monto facturado: <strong>{formatearUsd(ficha.resumen_comercial.monto_vendido_reciente_usd)}</strong>
                  </div>
                  <div className="rounded-xl border border-slate-200 overflow-hidden">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                        <tr>
                          <th className="px-3 py-2">Nota</th>
                          <th className="px-3 py-2">Fecha</th>
                          <th className="px-3 py-2">Origen</th>
                          <th className="px-3 py-2 text-right">Total USD</th>
                          <th className="px-3 py-2">Comisión</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {ficha.resumen_comercial.ultimas_ventas.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="px-3 py-6 text-center text-slate-400">
                              Sin ventas recientes asignadas.
                            </td>
                          </tr>
                        ) : (
                          ficha.resumen_comercial.ultimas_ventas.map((v) => (
                            <tr key={v.id}>
                              <td className="px-3 py-2 font-mono font-bold text-[#1F3673]">{v.numero_venta}</td>
                              <td className="px-3 py-2 font-mono text-[11px]">{v.fecha}</td>
                              <td className="px-3 py-2 font-semibold">{v.origen_venta}</td>
                              <td className="px-3 py-2 text-right font-bold">{formatearUsd(v.total_promo_usd)}</td>
                              <td className="px-3 py-2 text-[10px] font-bold">{v.estado_comision}</td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          ) : null}
        </div>
      </div>
    </div>
  );
}
