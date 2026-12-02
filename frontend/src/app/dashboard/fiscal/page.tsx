"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowLeftRight,
  Building2,
  CreditCard,
  FileDown,
  FileText,
  Landmark,
  ShieldCheck,
} from "lucide-react";
import ModulePanelLayout from "@/components/ModulePanelLayout";
import { MARCA_MEGALAPTOP } from "@/config/brand";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  esRolAdministrativo,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
  URL_BASE_API,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface RetencionItem {
  id: number;
  numero_comprobante: string;
  tipo: string;
  rif_sujeto: string;
  razon_social: string;
  fecha_emision: string;
  periodo_fiscal: string;
  base_imponible_bs: number;
  porcentaje_retencion: number;
  monto_retenido_bs: number;
  monto_retenido_usd: number;
}

interface ObligacionFiscalItem {
  id: number;
  concepto: string;
  tipo?: string;
  periodo_fiscal?: string;
  fecha_vencimiento?: string;
  monto_usd: number;
  estado: string;
}

interface TasaItem {
  id: number;
  fecha: string;
  fecha_valor_bcv?: string | null;
  tasa_bcv: number;
  tasa_usdt: number;
  recargo_porcentaje: number;
  fuente_tasa?: string;
}

interface CasheaResumen {
  total_pendiente_usd?: number;
  total_comisiones_usd?: number;
  total_iva_islr_usd?: number;
  cantidad_ordenes?: number;
}

export default function GestionFiscalPage() {
  const { usuario, tasaHoy } = usarSesion();
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("empresa");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [sucursalId, setSucursalId] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [retenciones, setRetenciones] = useState<RetencionItem[]>([]);
  const [obligaciones, setObligaciones] = useState<ObligacionFiscalItem[]>([]);
  const [tasas, setTasas] = useState<TasaItem[]>([]);
  const [casheaResumen, setCasheaResumen] = useState<CasheaResumen>({});
  const [busqueda, setBusqueda] = useState("");

  const permitido = usuario
    ? esRolAdministrativo(usuario.rol) || usuario.rol === "DIRECTOR"
    : false;

  const cargar = useCallback(async () => {
    if (!permitido) {
      setCargando(false);
      return;
    }
    setCargando(true);
    setError(null);
    try {
      const [sucs, rets, obls, histTasas, cashea] = await Promise.all([
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<RetencionItem[]>("/api/admin/fiscal/retenciones").catch(() => []),
        solicitarApi<ObligacionFiscalItem[]>("/api/admin/fiscal/obligaciones").catch(() => []),
        solicitarApi<TasaItem[]>("/api/tasas/historial").catch(() => []),
        solicitarApi<Record<string, unknown>>("/api/finanzas/cashea/ordenes").catch(() => ({})),
      ]);
      setSucursales(sucs);
      setRetenciones(rets);
      setObligaciones(Array.isArray(obls) ? obls : []);
      setTasas(Array.isArray(histTasas) ? histTasas : []);
      const res = (cashea as { resumen?: CasheaResumen })?.resumen || {};
      setCasheaResumen(res);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Fiscal.");
    } finally {
      setCargando(false);
    }
  }, [permitido]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  if (usuario && !permitido) {
    return (
      <div className="p-6 max-w-xl mx-auto">
        <div className="rounded-2xl border border-red-200 bg-red-50 p-5 text-sm font-semibold text-red-700">
          Acceso restringido (403): Gestión Fiscal solo está disponible para Dirección y Administración.
        </div>
      </div>
    );
  }

  const totalRetUsd = retenciones.reduce((acc, r) => acc + (r.monto_retenido_usd || 0), 0);
  const retFiltradas = retenciones.filter((r) => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return true;
    return `${r.numero_comprobante} ${r.razon_social} ${r.rif_sujeto} ${r.tipo}`.toLowerCase().includes(q);
  });

  const descargar = async (ruta: string, nombre: string) => {
    try {
      const res = await fetch(`${URL_BASE_API}${ruta}`, {
        headers: { Authorization: `Bearer ${obtenerToken() || ""}` },
      });
      if (!res.ok) return;
      const blob = await res.blob();
      const href = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = href;
      a.download = nombre;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(href);
    } catch {}
  };

  return (
    <ModulePanelLayout
      titulo="Gestión Fiscal · SENIAT"
      subtitulo="Configuración fiscal de la empresa, tasas oficiales BCV/USDT, retenciones IVA/ISLR/IGTF y reportes fiscales."
      icono={<Landmark className="w-5 h-5" />}
      sucursales={sucursales}
      sucursalId={sucursalId}
      onCambiarSucursal={setSucursalId}
      desde={desde}
      hasta={hasta}
      onCambiarDesde={setDesde}
      onCambiarHasta={setHasta}
      onExportarPdf={() => void descargar(`/api/admin/conciliacion/pdf`, `Reporte_Fiscal_${hoy}.pdf`)}
      onExportarExcel={() =>
        void descargar(
          `/api/admin/fiscal/libros/excel?desde=${encodeURIComponent(desde)}&hasta=${encodeURIComponent(hasta)}`,
          `Libros_Fiscales_${hoy}.xlsx`
        )
      }
      onActualizar={() => void cargar()}
      cargando={cargando}
      error={error}
      kpis={[
        {
          label: "Tasa Oficial BCV",
          value: tasaHoy ? `Bs. ${Number(tasaHoy.tasa_bcv || 0).toFixed(2)}` : "—",
          sublabel: tasaHoy?.fecha_valor_bcv ? `Valor: ${tasaHoy.fecha_valor_bcv}` : "America/Caracas",
          tone: "brand",
        },
        {
          label: "Tasa USDT",
          value: tasaHoy ? `Bs. ${Number(tasaHoy.tasa_usdt || 0).toFixed(2)}` : "—",
          sublabel: `Recargo: ${tasaHoy?.recargo_porcentaje ?? 0}%`,
          tone: "default",
        },
        {
          label: "Retenciones Emitidas",
          value: formatearUsd(totalRetUsd),
          sublabel: `${retenciones.length} comprobantes IVA/ISLR`,
          tone: "success",
        },
        {
          label: "IVA / ISLR Cashea",
          value: formatearUsd(casheaResumen.total_iva_islr_usd || 0),
          sublabel: `${casheaResumen.cantidad_ordenes || 0} órdenes fiscales`,
          tone: "warning",
        },
      ]}
      tabs={[
        { id: "empresa", label: "Empresa y Sedes", icon: <Building2 className="w-3.5 h-3.5" /> },
        { id: "tasas", label: "Tasas BCV / USDT", icon: <ArrowLeftRight className="w-3.5 h-3.5" />, badge: tasas.length },
        { id: "retenciones", label: "Impuestos y Retenciones", icon: <FileText className="w-3.5 h-3.5" />, badge: retenciones.length },
        { id: "cashea", label: "Desglose Fiscal Cashea", icon: <CreditCard className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onCambiarTab={setTab}
    >
      {tab === "empresa" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
          <div>
            <h2 className="text-sm font-black text-[#152652] flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-[#1F3673]" />
              {MARCA_MEGALAPTOP.razonSocial}
            </h2>
            <p className="text-xs text-slate-500 mt-1">
              RIF: <strong>{MARCA_MEGALAPTOP.rif}</strong> · Contribuyente Formal / Especial · Zona Horaria America/Caracas
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {sucursales.map((s) => (
              <div key={s.id} className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <p className="text-xs font-black text-[#152652]">{s.nombre}</p>
                <p className="text-[11px] text-slate-500 mt-0.5">{s.direccion || "Valencia, Carabobo"}</p>
                <span className="inline-block mt-2 rounded-full bg-emerald-100 text-emerald-800 px-2 py-0.5 text-[10px] font-bold">
                  {s.estado}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "tasas" && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
            <span className="text-xs font-black uppercase text-[#152652]">Historial Oficial de Tasas BCV y USDT</span>
            <span className="text-[11px] font-semibold text-slate-500">Últimos {Math.min(tasas.length, 30)} registros</span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">Fecha</th>
                  <th className="px-4 py-2.5">Fecha Valor BCV</th>
                  <th className="px-4 py-2.5 text-right">BCV (Bs/$)</th>
                  <th className="px-4 py-2.5 text-right">USDT (Bs/$)</th>
                  <th className="px-4 py-2.5 text-right">Recargo %</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {tasas.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-slate-400">
                      No hay tasas registradas en el historial.
                    </td>
                  </tr>
                ) : (
                  tasas.slice(0, 30).map((t) => (
                    <tr key={t.id}>
                      <td className="px-4 py-2 font-mono font-bold text-[#152652]">{t.fecha}</td>
                      <td className="px-4 py-2 font-mono text-slate-600">{t.fecha_valor_bcv || t.fecha}</td>
                      <td className="px-4 py-2 text-right font-bold text-[#1F3673]">{Number(t.tasa_bcv).toFixed(4)}</td>
                      <td className="px-4 py-2 text-right font-bold">{Number(t.tasa_usdt).toFixed(4)}</td>
                      <td className="px-4 py-2 text-right">{Number(t.recargo_porcentaje).toFixed(2)}%</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "retenciones" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
            <div className="p-3 border-b border-slate-200 bg-slate-50 flex flex-wrap items-center justify-between gap-3">
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar comprobante, RIF o proveedor..."
                className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs w-full max-w-sm"
              />
              <span className="text-[11px] font-semibold text-slate-500">
                IVA 16% · ISLR 2% · IGTF · SENIAT
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left tabular-nums">
                <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                  <tr>
                    <th className="px-4 py-2.5">Comprobante</th>
                    <th className="px-4 py-2.5">Tipo</th>
                    <th className="px-4 py-2.5">Sujeto / RIF</th>
                    <th className="px-4 py-2.5">Emisión</th>
                    <th className="px-4 py-2.5 text-right">% Ret.</th>
                    <th className="px-4 py-2.5 text-right">Retenido USD</th>
                    <th className="px-4 py-2.5 text-right">PDF</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {retFiltradas.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="px-4 py-6 text-center text-slate-400">
                        No hay retenciones registradas.
                      </td>
                    </tr>
                  ) : (
                    retFiltradas.map((r) => (
                      <tr key={r.id}>
                        <td className="px-4 py-2 font-mono font-bold text-[#1F3673]">{r.numero_comprobante}</td>
                        <td className="px-4 py-2 font-bold">{r.tipo}</td>
                        <td className="px-4 py-2">{r.razon_social} ({r.rif_sujeto})</td>
                        <td className="px-4 py-2 font-mono text-slate-500">{r.fecha_emision}</td>
                        <td className="px-4 py-2 text-right">{r.porcentaje_retencion}%</td>
                        <td className="px-4 py-2 text-right font-black text-[#152652]">{formatearUsd(r.monto_retenido_usd)}</td>
                        <td className="px-4 py-2 text-right">
                          <button
                            type="button"
                            onClick={() =>
                              void descargar(
                                `/api/admin/fiscal/retenciones/${r.id}/pdf`,
                                `Retencion_${r.numero_comprobante}.pdf`
                              )
                            }
                            className="inline-flex items-center gap-1 rounded-lg border border-[#1F3673]/30 bg-[#EDF3FA] hover:bg-[#1F3673] hover:text-white text-[#1F3673] px-2 py-1 text-[10px] font-bold cursor-pointer transition-colors"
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
          </div>

          {obligaciones.length > 0 && (
            <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
              <div className="px-4 py-2.5 bg-slate-50 border-b border-slate-200">
                <span className="text-xs font-black uppercase text-[#152652]">Calendario de Obligaciones Fiscales</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left tabular-nums">
                  <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                    <tr>
                      <th className="px-4 py-2">Concepto</th>
                      <th className="px-4 py-2">Período</th>
                      <th className="px-4 py-2">Vencimiento</th>
                      <th className="px-4 py-2 text-right">Monto USD</th>
                      <th className="px-4 py-2">Estado</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {obligaciones.map((o) => (
                      <tr key={o.id}>
                        <td className="px-4 py-2 font-bold text-[#152652]">{o.concepto}</td>
                        <td className="px-4 py-2 font-mono text-slate-600">{o.periodo_fiscal || "—"}</td>
                        <td className="px-4 py-2 font-mono text-slate-600">{o.fecha_vencimiento || "—"}</td>
                        <td className="px-4 py-2 text-right font-bold">{formatearUsd(o.monto_usd || 0)}</td>
                        <td className="px-4 py-2">
                          <span className="rounded-full bg-slate-100 text-slate-700 px-2 py-0.5 text-[10px] font-bold">
                            {o.estado}
                          </span>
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

      {tab === "cashea" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
          <div>
            <h3 className="text-sm font-black text-[#152652]">Desglose Fiscal de Liquidaciones Cashea</h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Resumen de retenciones IVA 16%, ISLR 2% y comisiones asociadas a liquidaciones Cashea.
            </p>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
              <p className="text-[10px] font-bold uppercase text-slate-500">Órdenes Registradas</p>
              <p className="text-xl font-black text-[#152652] tabular-nums mt-1">
                {casheaResumen.cantidad_ordenes || 0}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
              <p className="text-[10px] font-bold uppercase text-slate-500">Pendiente por Liquidar</p>
              <p className="text-xl font-black text-[#1F3673] tabular-nums mt-1">
                {formatearUsd(casheaResumen.total_pendiente_usd || 0)}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
              <p className="text-[10px] font-bold uppercase text-slate-500">Comisiones Cashea</p>
              <p className="text-xl font-black text-slate-800 tabular-nums mt-1">
                {formatearUsd(casheaResumen.total_comisiones_usd || 0)}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-amber-50/70 p-3.5">
              <p className="text-[10px] font-bold uppercase text-amber-700">IVA 16% + ISLR 2%</p>
              <p className="text-xl font-black text-amber-800 tabular-nums mt-1">
                {formatearUsd(casheaResumen.total_iva_islr_usd || 0)}
              </p>
            </div>
          </div>
        </div>
      )}
    </ModulePanelLayout>
  );
}
