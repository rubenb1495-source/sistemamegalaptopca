"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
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

interface ActivosResumenResp {
  resumen: {
    total_registros: number;
    total_unidades: number;
    valor_total_usd: number;
  };
}

export default function GestionContablePage() {
  const { usuario } = usarSesion();
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("balance");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [balance, setBalance] = useState<BalanceResp | null>(null);
  const [activosRes, setActivosRes] = useState<ActivosResumenResp["resumen"] | null>(null);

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
      const [bal, af] = await Promise.all([
        solicitarApi<BalanceResp>("/api/contabilidad/balance-general").catch(() => null),
        solicitarApi<ActivosResumenResp>("/api/activos-fijos").catch(() => null),
      ]);
      setBalance(bal);
      setActivosRes(af?.resumen || null);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Contable.");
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

  return (
    <ModulePanelLayout
      titulo="Gestión Contable y Balance"
      subtitulo="Plan de Cuentas, Libro Diario por partida doble, Balance General, Estado de Resultados (P&L), Activos Fijos y Apertura."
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
        { id: "balance", label: "Balance y Libro Diario", icon: <BookOpen className="w-3.5 h-3.5" /> },
        { id: "pnl", label: "Estado de Resultados (P&L)", icon: <BarChart3 className="w-3.5 h-3.5" /> },
        { id: "activos", label: "Activos Fijos", icon: <Building className="w-3.5 h-3.5" /> },
        { id: "apertura", label: "Apertura y Saldos Iniciales", icon: <Layers className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onCambiarTab={setTab}
    >
      <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
        {tab === "balance" && (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <h2 className="text-sm font-black text-[#152652] flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                Plan de Cuentas, Libro Diario y Balance General
              </h2>
              <p className="text-xs text-slate-500">
                Consulta asientos por partida doble, verifica CxC Cashea (1.1.02.02) y exporta el Balance General en PDF/Excel.
              </p>
            </div>
            <Link
              href="/dashboard/contabilidad"
              className="rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white px-4 py-2 text-xs font-bold"
            >
              Abrir Contabilidad Completa →
            </Link>
          </div>
        )}
        {tab === "pnl" && (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <h2 className="text-sm font-black text-[#152652]">Estado de Resultados (P&L) y Reparto de Utilidades</h2>
              <p className="text-xs text-slate-500">
                Revisa utilidad bruta, gastos operativos, resumen ejecutivo WhatsApp y acta de reparto de utilidades.
              </p>
            </div>
            <div className="flex gap-2">
              <Link href="/dashboard/contabilidad?tab=pnl" className="rounded-xl bg-[#1F3673] text-white px-4 py-2 text-xs font-bold">
                Ver P&L →
              </Link>
              <Link href="/dashboard/finanzas/utilidades" className="rounded-xl border border-[#1F3673]/30 text-[#1F3673] px-4 py-2 text-xs font-bold">
                Reparto Utilidades →
              </Link>
            </div>
          </div>
        )}
        {tab === "activos" && (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <h2 className="text-sm font-black text-[#152652]">Inventario de Activos Fijos por Tienda y Almacén</h2>
              <p className="text-xs text-slate-500">
                Alta individual, plantilla Excel, carga masiva en 2 pasos, traslados con comprobante PDF y Actas por sede.
              </p>
            </div>
            <Link href="/dashboard/finanzas/activos-fijos" className="rounded-xl bg-[#1F3673] text-white px-4 py-2 text-xs font-bold">
              Abrir Activos Fijos →
            </Link>
          </div>
        )}
        {tab === "apertura" && (
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <h2 className="text-sm font-black text-[#152652]">Apertura y Saldos Iniciales</h2>
              <p className="text-xs text-slate-500">
                Carga guiada de inventario inicial, saldos de cajas/bancos, CxC y CxP contra Capital Inicial (3.1.01).
              </p>
            </div>
            <Link href="/dashboard/finanzas/apertura" className="rounded-xl bg-[#1F3673] text-white px-4 py-2 text-xs font-bold">
              Abrir Apertura Inicial →
            </Link>
          </div>
        )}
      </div>
    </ModulePanelLayout>
  );
}
