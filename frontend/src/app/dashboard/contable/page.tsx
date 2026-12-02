"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  BarChart3,
  BookOpen,
  Building,
  CheckCircle2,
  Layers,
  Scale,
} from "lucide-react";
import ModulePanelLayout from "@/components/ModulePanelLayout";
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

interface BalanceResp {
  ecuacion_cuadrada: boolean;
  diferencia_cuadre_usd: number;
  total_activos_usd: number;
  total_pasivos_usd: number;
  total_patrimonio_usd: number;
}

interface PlanCuentaItem {
  id: number;
  codigo: string;
  nombre: string;
  tipo: string;
  naturaleza: string;
  activa: boolean;
}

interface AsientoItem {
  id: number;
  fecha: string;
  descripcion: string;
  origen_tipo: string;
  estado: string;
  total_debe_usd: number;
  total_haber_usd: number;
}

interface EstadoResultadosResp {
  ingresos_usd: number;
  costo_ventas_usd: number;
  utilidad_bruta_usd: number;
  gastos_variables_usd: number;
  margen_contribucion_usd: number;
  gastos_fijos_usd: number;
  utilidad_operativa_ebit_usd: number;
  gastos_financieros_usd: number;
  impuestos_usd: number;
  utilidad_neta_usd: number;
  cuentas?: Array<{
    codigo: string;
    nombre: string;
    tipo: string;
    monto_usd: number;
  }>;
}

interface ActivoFijoItem {
  id: number;
  codigo_interno?: string;
  nombre: string;
  categoria?: string;
  sucursal_nombre?: string;
  ubicacion_interna?: string;
  cantidad?: number;
  valor_compra_usd?: number;
  valor_total_usd?: number;
  estado?: string;
}

interface ActivosResumenResp {
  items?: ActivoFijoItem[];
  resumen: {
    total_registros: number;
    total_unidades: number;
    valor_total_usd: number;
  };
}

export default function GestionContablePage() {
  const { usuario } = usarSesion();
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("plan_diario");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busquedaCuenta, setBusquedaCuenta] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [balance, setBalance] = useState<BalanceResp | null>(null);
  const [planCuentas, setPlanCuentas] = useState<PlanCuentaItem[]>([]);
  const [asientos, setAsientos] = useState<AsientoItem[]>([]);
  const [pnl, setPnl] = useState<EstadoResultadosResp | null>(null);
  const [activosRes, setActivosRes] = useState<ActivosResumenResp["resumen"] | null>(null);
  const [activosLista, setActivosLista] = useState<ActivoFijoItem[]>([]);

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
      const qs = new URLSearchParams({ fecha_inicio: desde, fecha_fin: hasta });
      const [bal, plan, asnts, er, af] = await Promise.all([
        solicitarApi<BalanceResp>("/api/contabilidad/balance-general").catch(() => null),
        solicitarApi<PlanCuentaItem[]>("/api/contabilidad/plan-cuentas").catch(() => []),
        solicitarApi<AsientoItem[]>(`/api/contabilidad/asientos?${qs.toString()}`).catch(() => []),
        solicitarApi<EstadoResultadosResp>(`/api/contabilidad/estado-resultados?${qs.toString()}`).catch(() => null),
        solicitarApi<ActivosResumenResp>("/api/activos-fijos").catch(() => null),
      ]);
      setBalance(bal);
      setPlanCuentas(Array.isArray(plan) ? plan : []);
      setAsientos(Array.isArray(asnts) ? asnts : []);
      setPnl(er);
      setActivosRes(af?.resumen || null);
      setActivosLista(af?.items || []);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Contable.");
    } finally {
      setCargando(false);
    }
  }, [permitido, desde, hasta]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  if (usuario && !permitido) {
    return (
      <div className="p-6 max-w-xl mx-auto">
        <div className="rounded-2xl border border-red-200 bg-red-50 p-5 text-sm font-semibold text-red-700">
          Acceso restringido (403): Gestión Contable solo está disponible para Dirección y Administración.
        </div>
      </div>
    );
  }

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

  const cuentasFiltradas = planCuentas.filter((c) => {
    const q = busquedaCuenta.trim().toLowerCase();
    if (!q) return true;
    return `${c.codigo} ${c.nombre} ${c.tipo}`.toLowerCase().includes(q);
  });

  const asientosApertura = asientos.filter((a) =>
    (a.origen_tipo || "").toUpperCase().includes("APERTURA")
  );

  return (
    <ModulePanelLayout
      titulo="Gestión Contable y Balance"
      subtitulo="Plan de Cuentas, Libro Diario por partida doble, Balance General, Estado de Resultados (P&L), Activos Fijos y Saldos de Apertura."
      icono={<Scale className="w-5 h-5" />}
      desde={desde}
      hasta={hasta}
      onCambiarDesde={setDesde}
      onCambiarHasta={setHasta}
      onExportarPdf={() => void descargar(`/api/contabilidad/balance-general/export?formato=pdf`, `Balance_General_${hoy}.pdf`)}
      onExportarExcel={() => void descargar(`/api/contabilidad/balance-general/export?formato=xlsx`, `Balance_General_${hoy}.xlsx`)}
      onActualizar={() => void cargar()}
      cargando={cargando}
      error={error}
      kpis={[
        {
          label: "Total Activos",
          value: formatearUsd(balance?.total_activos_usd || 0),
          sublabel: "Corrientes + Activos Fijos",
          tone: "brand",
        },
        {
          label: "Pasivos + Patrimonio",
          value: formatearUsd((balance?.total_pasivos_usd || 0) + (balance?.total_patrimonio_usd || 0)),
          sublabel: `Pasivo: ${formatearUsd(balance?.total_pasivos_usd || 0)}`,
          tone: "default",
        },
        {
          label: "Cuadre Contable",
          value: balance?.ecuacion_cuadrada ? "CUADRADO" : "REVISAR",
          sublabel: `Varianza: ${formatearUsd(balance?.diferencia_cuadre_usd || 0)}`,
          tone: balance?.ecuacion_cuadrada ? "success" : "danger",
        },
        {
          label: "Activos Fijos (1.2.01)",
          value: formatearUsd(activosRes?.valor_total_usd || 0),
          sublabel: `${activosRes?.total_unidades || 0} unidades en sedes/almacenes`,
          tone: "default",
        },
      ]}
      tabs={[
        { id: "plan_diario", label: "Plan de Cuentas y Diario", icon: <BookOpen className="w-3.5 h-3.5" />, badge: asientos.length },
        { id: "balance_pnl", label: "Balance General y P&L", icon: <BarChart3 className="w-3.5 h-3.5" /> },
        { id: "activos", label: "Activos Fijos", icon: <Building className="w-3.5 h-3.5" />, badge: activosLista.length },
        { id: "apertura", label: "Saldos de Apertura", icon: <Layers className="w-3.5 h-3.5" />, badge: asientosApertura.length },
      ]}
      tabActiva={tab}
      onCambiarTab={setTab}
    >
      {tab === "plan_diario" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
            <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs font-black uppercase text-[#152652]">
                Libro Diario · Asientos Contables ({desde} a {hasta})
              </span>
              <span className="text-[11px] font-semibold text-slate-500">
                {asientos.length} asientos contabilizados
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left tabular-nums">
                <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                  <tr>
                    <th className="px-4 py-2.5">Fecha</th>
                    <th className="px-4 py-2.5">Descripción</th>
                    <th className="px-4 py-2.5">Origen</th>
                    <th className="px-4 py-2.5 text-right">Debe USD</th>
                    <th className="px-4 py-2.5 text-right">Haber USD</th>
                    <th className="px-4 py-2.5">Estado</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {asientos.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                        No hay asientos en el período seleccionado.
                      </td>
                    </tr>
                  ) : (
                    asientos.slice(0, 50).map((a) => (
                      <tr key={a.id}>
                        <td className="px-4 py-2 font-mono text-slate-600">{a.fecha}</td>
                        <td className="px-4 py-2 font-semibold text-[#152652]">{a.descripcion}</td>
                        <td className="px-4 py-2">
                          <span className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold">
                            {a.origen_tipo}
                          </span>
                        </td>
                        <td className="px-4 py-2 text-right font-bold">{formatearUsd(a.total_debe_usd || 0)}</td>
                        <td className="px-4 py-2 text-right font-bold">{formatearUsd(a.total_haber_usd || 0)}</td>
                        <td className="px-4 py-2">
                          <span className="rounded-full bg-emerald-100 text-emerald-800 px-2 py-0.5 text-[10px] font-bold">
                            {a.estado}
                          </span>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
            <div className="p-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs font-black uppercase text-[#152652]">Plan de Cuentas ({planCuentas.length})</span>
              <input
                type="text"
                value={busquedaCuenta}
                onChange={(e) => setBusquedaCuenta(e.target.value)}
                placeholder="Filtrar por código, cuenta o tipo..."
                className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs w-full max-w-xs"
              />
            </div>
            <div className="overflow-x-auto max-h-[360px]">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-500 uppercase text-[10px] sticky top-0">
                  <tr>
                    <th className="px-4 py-2">Código</th>
                    <th className="px-4 py-2">Nombre de Cuenta</th>
                    <th className="px-4 py-2">Tipo</th>
                    <th className="px-4 py-2">Naturaleza</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {cuentasFiltradas.map((c) => (
                    <tr key={c.id}>
                      <td className="px-4 py-2 font-mono font-bold text-[#1F3673]">{c.codigo}</td>
                      <td className="px-4 py-2 font-semibold text-[#152652]">{c.nombre}</td>
                      <td className="px-4 py-2 text-[11px] text-slate-600">{c.tipo}</td>
                      <td className="px-4 py-2 text-[11px] text-slate-500">{c.naturaleza}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "balance_pnl" && (
        <div className="space-y-4">
          <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Ecuación Patrimonial · Balance General
              </h2>
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold ${
                  balance?.ecuacion_cuadrada
                    ? "bg-emerald-100 text-emerald-800"
                    : "bg-red-100 text-red-700"
                }`}
              >
                Varianza: {formatearUsd(balance?.diferencia_cuadre_usd || 0)}
              </span>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 tabular-nums">
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <p className="text-[10px] font-bold uppercase text-slate-500">Total Activos</p>
                <p className="text-xl font-black text-[#1F3673] mt-1">{formatearUsd(balance?.total_activos_usd || 0)}</p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <p className="text-[10px] font-bold uppercase text-slate-500">Total Pasivos</p>
                <p className="text-xl font-black text-slate-800 mt-1">{formatearUsd(balance?.total_pasivos_usd || 0)}</p>
              </div>
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                <p className="text-[10px] font-bold uppercase text-slate-500">Total Patrimonio</p>
                <p className="text-xl font-black text-emerald-700 mt-1">{formatearUsd(balance?.total_patrimonio_usd || 0)}</p>
              </div>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
            <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
              <span className="text-xs font-black uppercase text-[#152652]">
                Estado de Resultados (P&amp;L) · {desde} a {hasta}
              </span>
              <span className="text-xs font-black text-[#1F3673] tabular-nums">
                Utilidad Neta: {formatearUsd(pnl?.utilidad_neta_usd || 0)}
              </span>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 p-4 border-b border-slate-100 tabular-nums">
              <div>
                <p className="text-[10px] font-bold uppercase text-slate-500">Ingresos</p>
                <p className="text-base font-black text-[#152652]">{formatearUsd(pnl?.ingresos_usd || 0)}</p>
              </div>
              <div>
                <p className="text-[10px] font-bold uppercase text-slate-500">Costo de Ventas</p>
                <p className="text-base font-black text-slate-700">{formatearUsd(pnl?.costo_ventas_usd || 0)}</p>
              </div>
              <div>
                <p className="text-[10px] font-bold uppercase text-slate-500">Utilidad Bruta</p>
                <p className="text-base font-black text-emerald-700">{formatearUsd(pnl?.utilidad_bruta_usd || 0)}</p>
              </div>
              <div>
                <p className="text-[10px] font-bold uppercase text-slate-500">Gastos Operativos</p>
                <p className="text-base font-black text-amber-700">
                  {formatearUsd((pnl?.gastos_variables_usd || 0) + (pnl?.gastos_fijos_usd || 0))}
                </p>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left tabular-nums">
                <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                  <tr>
                    <th className="px-4 py-2">Código</th>
                    <th className="px-4 py-2">Cuenta</th>
                    <th className="px-4 py-2">Tipo</th>
                    <th className="px-4 py-2 text-right">Monto USD</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {!pnl?.cuentas || pnl.cuentas.length === 0 ? (
                    <tr>
                      <td colSpan={4} className="px-4 py-6 text-center text-slate-400">
                        Sin movimientos de resultados en el rango seleccionado.
                      </td>
                    </tr>
                  ) : (
                    pnl.cuentas.map((c) => (
                      <tr key={c.codigo}>
                        <td className="px-4 py-2 font-mono font-bold text-[#1F3673]">{c.codigo}</td>
                        <td className="px-4 py-2 font-semibold text-[#152652]">{c.nombre}</td>
                        <td className="px-4 py-2 text-[11px] text-slate-500">{c.tipo}</td>
                        <td className="px-4 py-2 text-right font-bold">{formatearUsd(c.monto_usd || 0)}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "activos" && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-black uppercase text-[#152652]">
              Inventario de Activos Fijos por Tienda y Almacén (Cuenta 1.2.01)
            </span>
            <span className="text-xs font-bold text-[#1F3673] tabular-nums">
              Total: {formatearUsd(activosRes?.valor_total_usd || 0)} ({activosRes?.total_unidades || 0} und.)
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">Código</th>
                  <th className="px-4 py-2.5">Activo Fijo</th>
                  <th className="px-4 py-2.5">Categoría</th>
                  <th className="px-4 py-2.5">Sede / Almacén</th>
                  <th className="px-4 py-2.5 text-right">Cant.</th>
                  <th className="px-4 py-2.5 text-right">Valor USD</th>
                  <th className="px-4 py-2.5">Estado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {activosLista.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-6 text-center text-slate-400">
                      No hay activos fijos registrados.
                    </td>
                  </tr>
                ) : (
                  activosLista.map((af) => (
                    <tr key={af.id}>
                      <td className="px-4 py-2 font-mono font-bold text-[#1F3673]">{af.codigo_interno || `AF-${af.id}`}</td>
                      <td className="px-4 py-2 font-semibold text-[#152652]">{af.nombre}</td>
                      <td className="px-4 py-2 text-slate-600">{af.categoria || "—"}</td>
                      <td className="px-4 py-2 text-slate-600">{af.sucursal_nombre || af.ubicacion_interna || "General"}</td>
                      <td className="px-4 py-2 text-right">{af.cantidad ?? 1}</td>
                      <td className="px-4 py-2 text-right font-bold">
                        {formatearUsd(af.valor_total_usd ?? af.valor_compra_usd ?? 0)}
                      </td>
                      <td className="px-4 py-2">
                        <span className="rounded-full bg-emerald-100 text-emerald-800 px-2 py-0.5 text-[10px] font-bold">
                          {af.estado || "ACTIVO"}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "apertura" && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
            <span className="text-xs font-black uppercase text-[#152652]">
              Saldos de Apertura y Capital Inicial (Cuenta 3.1.01)
            </span>
            <span className="text-[11px] font-semibold text-slate-500">
              {asientosApertura.length} asientos de apertura
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">Fecha</th>
                  <th className="px-4 py-2.5">Descripción</th>
                  <th className="px-4 py-2.5 text-right">Debe USD</th>
                  <th className="px-4 py-2.5 text-right">Haber USD</th>
                  <th className="px-4 py-2.5">Estado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {asientosApertura.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-slate-400">
                      Sin asientos de apertura registrados en el rango consultado.
                    </td>
                  </tr>
                ) : (
                  asientosApertura.map((a) => (
                    <tr key={a.id}>
                      <td className="px-4 py-2 font-mono text-slate-600">{a.fecha}</td>
                      <td className="px-4 py-2 font-semibold text-[#152652]">{a.descripcion}</td>
                      <td className="px-4 py-2 text-right font-bold">{formatearUsd(a.total_debe_usd || 0)}</td>
                      <td className="px-4 py-2 text-right font-bold">{formatearUsd(a.total_haber_usd || 0)}</td>
                      <td className="px-4 py-2">
                        <span className="rounded-full bg-emerald-100 text-emerald-800 px-2 py-0.5 text-[10px] font-bold">
                          {a.estado}
                        </span>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </ModulePanelLayout>
  );
}
