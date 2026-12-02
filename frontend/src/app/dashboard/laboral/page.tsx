"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Award,
  Banknote,
  Eye,
  UserPlus,
  Users,
  Wallet,
} from "lucide-react";
import ModalFichaEmpleado from "@/components/ModalFichaEmpleado";
import ModalNuevoIngresoPersonal from "@/components/ModalNuevoIngresoPersonal";
import ModulePanelLayout from "@/components/ModulePanelLayout";
import PanelNominaPagoRapido from "@/components/PanelNominaPagoRapido";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  esRolAdministrativo,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal, Usuario } from "@/tipos/dominio";

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

interface DeudaResumen {
  usuario_id: number;
  nombre: string;
  sucursal: string;
  total_adelantos_otorgados_usd: number;
  total_descontado_usd: number;
  saldo_pendiente_usd: number;
}

export default function GestionLaboralPage() {
  const { usuario } = usarSesion();
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("fichas");
  const [sucursalId, setSucursalId] = useState("");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [personal, setPersonal] = useState<Usuario[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);
  const [deudas, setDeudas] = useState<DeudaResumen[]>([]);
  const [fichaId, setFichaId] = useState<number | null>(null);
  const [modalIngreso, setModalIngreso] = useState(false);

  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;
  const permitido = esAdmin || usuario?.rol === "DIRECTOR";

  const cargar = useCallback(async () => {
    if (!permitido) {
      setCargando(false);
      return;
    }
    setCargando(true);
    setError(null);
    try {
      const [usrs, sucs, insts, dds] = await Promise.all([
        solicitarApi<Usuario[]>("/api/usuarios").catch(() => []),
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<InstrumentoSimple[]>("/api/instrumentos?solo_liquidos=true").catch(() => []),
        solicitarApi<DeudaResumen[]>("/api/admin/nominas/deudas-empleados").catch(() => []),
      ]);
      setPersonal(usrs);
      setSucursales(sucs);
      setInstrumentos(insts);
      setDeudas(dds);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Laboral.");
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
          Acceso restringido (403): Gestión Laboral solo está disponible para Dirección y Administración.
        </div>
      </div>
    );
  }

  const activos = personal.filter((u) => u.activo);
  const nominaMensual = activos.reduce((a, u) => a + Number(u.sueldo_base_usd ?? u.salario_base_usd ?? 0), 0);
  const totalDeudasPend = deudas.reduce((a, d) => a + (d.saldo_pendiente_usd || 0), 0);
  const conDobleEscala = activos.filter(
    (u) => Number(u.comision_pasillo_pct || 0) > 0 || Number(u.comision_leads_pct || 0) > 0
  ).length;

  const filtrados = personal.filter((u) => {
    if (sucursalId && String(u.sucursal?.id || "") !== sucursalId) return false;
    const q = busqueda.trim().toLowerCase();
    if (!q) return true;
    return `${u.nombre} ${u.cedula || ""} ${u.rol} ${u.cargo || ""}`.toLowerCase().includes(q);
  });

  return (
    <ModulePanelLayout
      titulo="Gestión Laboral y Nómina"
      subtitulo="Fichas de empleados con doble escala de comisiones (Pasillo y Leads), nómina quincenal con prorrateos, deudas y comprobantes PDF."
      icono={<Users className="w-5 h-5" />}
      sucursales={sucursales}
      sucursalId={sucursalId}
      onCambiarSucursal={setSucursalId}
      desde={desde}
      hasta={hasta}
      onCambiarDesde={setDesde}
      onCambiarHasta={setHasta}
      accionPrincipal={
        esAdmin
          ? {
              label: "Nuevo Ingreso Unificado",
              icon: <UserPlus className="w-3.5 h-3.5" />,
              onClick: () => setModalIngreso(true),
            }
          : undefined
      }
      onActualizar={() => void cargar()}
      cargando={cargando}
      error={error}
      kpis={[
        { label: "Personal Activo", value: String(activos.length), sublabel: `${personal.length} totales registrados`, tone: "brand" },
        { label: "Nómina Base Mensual", value: formatearUsd(nominaMensual), sublabel: `Quincena base: ${formatearUsd(nominaMensual / 2)}`, tone: "default" },
        { label: "Con Doble Escala Com.", value: String(conDobleEscala), sublabel: "Pasillo % + Leads % activos", tone: "success" },
        { label: "Deudas / Adelantos", value: formatearUsd(totalDeudasPend), sublabel: "Saldo pendiente por descontar", tone: totalDeudasPend > 0 ? "warning" : "success" },
      ]}
      tabs={[
        { id: "fichas", label: "Fichas de Empleados", icon: <Users className="w-3.5 h-3.5" />, badge: filtrados.length },
        { id: "nomina", label: "Nómina Quincenal", icon: <Banknote className="w-3.5 h-3.5" /> },
        { id: "deudas", label: "Adelantos y Deudas", icon: <Wallet className="w-3.5 h-3.5" /> },
        { id: "comisiones", label: "Liquidación Comisiones", icon: <Award className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onCambiarTab={setTab}
    >
      {tab === "fichas" && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="p-3.5 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar colaborador por nombre, cédula o rol..."
              className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs w-full max-w-sm"
            />
            <Link href="/dashboard/usuarios" className="text-xs font-bold text-[#1F3673] hover:underline">
              Administrar accesos y roles →
            </Link>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">Colaborador</th>
                  <th className="px-4 py-2.5">Rol / Sede</th>
                  <th className="px-4 py-2.5">Ingreso / Egreso</th>
                  <th className="px-4 py-2.5">Esquema de Remuneración</th>
                  <th className="px-4 py-2.5">Estado</th>
                  <th className="px-4 py-2.5 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {filtrados.map((u) => {
                  const sueldo = Number(u.sueldo_base_usd ?? u.salario_base_usd ?? 0);
                  const pas = Number(u.comision_pasillo_pct ?? 0);
                  const lead = Number(u.comision_leads_pct ?? 0);
                  return (
                    <tr key={u.id}>
                      <td className="px-4 py-2.5">
                        <div className="font-bold text-[#152652]">{u.nombre}</div>
                        <div className="text-[10px] text-slate-500">{u.cedula || "Sin cédula"} · {u.telefono || "—"}</div>
                      </td>
                      <td className="px-4 py-2.5">
                        <span className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold">
                          {u.rol}
                        </span>
                        <div className="text-[10px] text-slate-500 mt-0.5">{u.sucursal?.nombre || "General"}</div>
                      </td>
                      <td className="px-4 py-2.5 font-mono text-[11px] text-slate-600">
                        {u.fecha_ingreso || "—"} / {u.fecha_egreso || "Activo"}
                      </td>
                      <td className="px-4 py-2.5">
                        <span className="font-bold text-[#152652]">${sueldo.toFixed(0)}/mes</span>
                        <span className="text-slate-400 mx-1">·</span>
                        <span className="text-[#1F3673] font-semibold">Pasillo {pas}%</span>
                        <span className="text-slate-400 mx-1">·</span>
                        <span className="text-[#0FA8E0] font-semibold">Leads {lead}%</span>
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                            u.activo ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-700"
                          }`}
                        >
                          {u.activo ? "ACTIVO" : "INACTIVO"}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => setFichaId(u.id)}
                          className="inline-flex items-center gap-1 rounded-lg border border-[#1F3673]/30 bg-[#EDF3FA] hover:bg-[#1F3673] hover:text-white text-[#1F3673] px-2.5 py-1 text-[11px] font-bold cursor-pointer transition-colors"
                        >
                          <Eye className="w-3 h-3" />
                          Ver Ficha
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "nomina" && (
        <PanelNominaPagoRapido
          instrumentos={instrumentos}
          esAdmin={esAdmin}
          onPagoRegistrado={cargar}
        />
      )}

      {tab === "deudas" && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">Colaborador</th>
                  <th className="px-4 py-2.5">Sede</th>
                  <th className="px-4 py-2.5 text-right">Total Otorgado</th>
                  <th className="px-4 py-2.5 text-right">Descontado</th>
                  <th className="px-4 py-2.5 text-right">Saldo Pendiente</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {deudas.filter((d) => d.total_adelantos_otorgados_usd > 0).length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-slate-400">
                      Sin adelantos ni préstamos registrados.
                    </td>
                  </tr>
                ) : (
                  deudas
                    .filter((d) => d.total_adelantos_otorgados_usd > 0)
                    .map((d) => (
                      <tr key={d.usuario_id}>
                        <td className="px-4 py-2.5 font-bold text-[#152652]">{d.nombre}</td>
                        <td className="px-4 py-2.5 text-slate-600">{d.sucursal}</td>
                        <td className="px-4 py-2.5 text-right">{formatearUsd(d.total_adelantos_otorgados_usd)}</td>
                        <td className="px-4 py-2.5 text-right text-emerald-700 font-semibold">{formatearUsd(d.total_descontado_usd)}</td>
                        <td className="px-4 py-2.5 text-right font-black text-amber-700">{formatearUsd(d.saldo_pendiente_usd)}</td>
                      </tr>
                    ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "comisiones" && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <h3 className="text-sm font-black text-[#152652]">Liquidación de Comisiones (Pasillo vs. Leads)</h3>
            <p className="text-xs text-slate-500">
              Calcula y liquida comisiones automáticamente usando los porcentajes configurados en la ficha de cada empleado.
            </p>
          </div>
          <Link
            href="/dashboard/finanzas/comisiones"
            className="rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white px-4 py-2 text-xs font-bold"
          >
            Abrir Módulo de Liquidaciones →
          </Link>
        </div>
      )}

      <ModalFichaEmpleado usuarioId={fichaId} alCerrar={() => setFichaId(null)} />
      <ModalNuevoIngresoPersonal
        abierto={modalIngreso}
        sucursales={sucursales}
        alCerrar={() => setModalIngreso(false)}
        alGuardar={cargar}
      />
    </ModulePanelLayout>
  );
}
