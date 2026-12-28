"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Award,
  Banknote,
  CheckCircle2,
  Eye,
  FileText,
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
  abrirPdfEnPestanaApi,
  esRolAdministrativo,
  fechaHoyCaracas,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal, Usuario } from "@/tipos/dominio";

interface NominaDetalleSimple {
  id: number;
  personal_id: number;
  nombre_trabajador: string;
  cargo: string;
  neto_pagar_usd: number;
  observacion?: string;
}

interface NominaItem {
  id: number;
  codigo: string;
  tipo_periodo: string;
  fecha_inicio: string;
  fecha_fin: string;
  total_neto_usd: number;
  estado: string;
  referencia_pago: string;
  detalles: NominaDetalleSimple[];
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

interface PrestamoDetalleItem {
  id: number;
  fecha: string;
  tipo: string;
  referencia: string;
  monto_original_usd: number;
  descontado_usd: number;
  saldo_pendiente_usd: number;
  estado: string;
  nota: string;
  comprobante_pdf_url?: string;
}

interface DeudaResumen {
  usuario_id: number;
  nombre: string;
  sucursal: string;
  total_adelantos_otorgados_usd: number;
  total_descontado_usd: number;
  saldo_pendiente_usd: number;
  historial?: PrestamoDetalleItem[];
}

interface ComisionAsesorResumen {
  asesor_id: number;
  asesor: string;
  sucursal?: string;
  cantidad_ventas: number;
  monto_total_vendido_usd: number;
  ventas_lead: number;
  ventas_pasillo: number;
  ventas_otros: number;
  comision_acumulada_usd: number;
  comision_liquidada_usd: number;
  comision_pendiente_usd: number;
}

interface ComisionesResp {
  resumen_por_asesor?: ComisionAsesorResumen[];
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
  const [nominas, setNominas] = useState<NominaItem[]>([]);
  const [nominaAPagar, setNominaAPagar] = useState<NominaItem | null>(null);
  const [instPagoNomId, setInstPagoNomId] = useState<string>("");
  const [refPagoNom, setRefPagoNom] = useState<string>("");
  const [pagandoNom, setPagandoNom] = useState(false);
  const [exitoNom, setExitoNom] = useState<string | null>(null);
  const [modalDiasPend, setModalDiasPend] = useState(false);
  const [dpUsuarioId, setDpUsuarioId] = useState("");
  const [dpDias, setDpDias] = useState("1");
  const [dpInicio, setDpInicio] = useState(fechaHoyCaracas());
  const [dpFin, setDpFin] = useState(fechaHoyCaracas());
  const [dpMontoManual, setDpMontoManual] = useState("");
  const [dpObs, setDpObs] = useState("");
  const [guardandoDp, setGuardandoDp] = useState(false);
  const [comisionesAsesores, setComisionesAsesores] = useState<ComisionAsesorResumen[]>([]);
  const [fichaId, setFichaId] = useState<number | null>(null);
  const [modalIngreso, setModalIngreso] = useState(false);
  const [mostrarFormAdelanto, setMostrarFormAdelanto] = useState(true);
  const [deudaExpandidaUid, setDeudaExpandidaUid] = useState<number | null>(null);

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
      const qs = new URLSearchParams({ fecha_inicio: desde, fecha_fin: hasta });
      if (sucursalId) qs.set("sucursal_id", sucursalId);

      const [usrs, sucs, insts, dds, noms, coms] = await Promise.all([
        solicitarApi<Usuario[]>("/api/usuarios").catch(() => []),
        solicitarApi<Sucursal[]>("/api/sucursales").catch(() => []),
        solicitarApi<InstrumentoSimple[]>("/api/finanzas/instrumentos?solo_liquidos=true").catch(() => []),
        solicitarApi<DeudaResumen[]>("/api/admin/nominas/deudas-empleados").catch(() => []),
        solicitarApi<NominaItem[]>("/api/admin/nominas").catch(() => []),
        solicitarApi<ComisionesResp>(`/api/ventas/lider/comisiones?${qs.toString()}`).catch(
          () => ({} as ComisionesResp)
        ),
      ]);
      setPersonal(usrs);
      setSucursales(sucs);
      setInstrumentos(insts);
      setDeudas(dds);
      setNominas(noms);
      setComisionesAsesores(coms?.resumen_por_asesor || []);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Gestión Laboral.");
    } finally {
      setCargando(false);
    }
  }, [permitido, desde, hasta, sucursalId]);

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
        {
          id: "nomina",
          label: "Nómina Quincenal",
          icon: <Banknote className="w-3.5 h-3.5" />,
          badge: nominas.filter((n) => n.estado === "BORRADOR").length || undefined,
        },
        { id: "deudas", label: "Adelantos y Deudas", icon: <Wallet className="w-3.5 h-3.5" /> },
        { id: "comisiones", label: "Liquidación Comisiones", icon: <Award className="w-3.5 h-3.5" />, badge: comisionesAsesores.length },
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
            <span className="text-[11px] font-semibold text-slate-500">
              {filtrados.length} colaboradores mostrados
            </span>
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
        <div className="space-y-5">
          {exitoNom && (
            <div className="flex items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-bold text-emerald-800">
              <span className="flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                {exitoNom}
              </span>
              <button
                type="button"
                onClick={() => setExitoNom(null)}
                className="text-emerald-700 hover:underline cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          )}

          {/* Tabla de Nóminas, Días Pendientes y Comisiones por Pagar */}
          <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
            <div className="px-4 py-3 bg-[#EDF3FA] border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-xs font-black uppercase tracking-wide text-[#1F3673]">
                  Nóminas, Días Pendientes y Comisiones por Pagar
                </h3>
                <p className="text-[11px] text-slate-600">
                  Incluye días pendientes de meses anteriores (ej. Ariadna 27–30 nov) y comisiones pendientes de pago.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span className="px-2.5 py-1 rounded-full bg-amber-100 text-amber-800 text-[11px] font-black">
                  {nominas.filter((n) => n.estado === "BORRADOR").length} pendiente(s)
                </span>
                {esAdmin && (
                  <button
                    type="button"
                    onClick={() => {
                      const primero = personal.find((p) => p.activo) || personal[0];
                      setDpUsuarioId(primero ? String(primero.id) : "");
                      setDpDias("1");
                      setDpInicio(fechaHoyCaracas());
                      setDpFin(fechaHoyCaracas());
                      setDpMontoManual("");
                      setDpObs("");
                      setModalDiasPend(true);
                    }}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-[11px] font-black cursor-pointer"
                  >
                    + Cargar Días Pendientes
                  </button>
                )}
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left tabular-nums">
                <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                  <tr>
                    <th className="px-4 py-2.5">Código / Tipo</th>
                    <th className="px-4 py-2.5">Período</th>
                    <th className="px-4 py-2.5">Beneficiario(s)</th>
                    <th className="px-4 py-2.5 text-right">Total USD</th>
                    <th className="px-4 py-2.5">Estado</th>
                    <th className="px-4 py-2.5 text-right">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {nominas.length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                        Sin nóminas o días pendientes registrados.
                      </td>
                    </tr>
                  ) : (
                    nominas.map((n) => (
                      <tr key={n.id} className="hover:bg-slate-50/70">
                        <td className="px-4 py-2.5">
                          <p className="font-mono font-bold text-[#152652]">{n.codigo}</p>
                          <p className="text-[10px] font-semibold text-slate-500">{n.tipo_periodo}</p>
                        </td>
                        <td className="px-4 py-2.5 text-slate-700 whitespace-nowrap">
                          {n.fecha_inicio} → {n.fecha_fin}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="space-y-0.5">
                            {(n.detalles || []).map((d) => (
                              <p key={d.id} className="text-[11px] text-slate-700">
                                <span className="font-semibold">{d.nombre_trabajador}</span>:{" "}
                                <span className="font-bold text-[#1F3673]">{formatearUsd(d.neto_pagar_usd)}</span>
                              </p>
                            ))}
                          </div>
                        </td>
                        <td className="px-4 py-2.5 text-right font-black text-slate-900">
                          {formatearUsd(n.total_neto_usd)}
                        </td>
                        <td className="px-4 py-2.5">
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              n.estado === "PAGADA"
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            {n.estado === "BORRADOR" ? "PENDIENTE" : n.estado}
                          </span>
                        </td>
                        <td className="px-4 py-2.5 text-right whitespace-nowrap space-x-1.5">
                          {n.estado === "BORRADOR" && esAdmin && (
                            <button
                              type="button"
                              onClick={() => {
                                setNominaAPagar(n);
                                setInstPagoNomId(String(instrumentos[0]?.id ?? ""));
                                setRefPagoNom(n.codigo);
                              }}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white text-[11px] font-bold cursor-pointer"
                            >
                              <Banknote className="w-3.5 h-3.5" />
                              Pagar
                            </button>
                          )}
                          {n.detalles && n.detalles.length > 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                void abrirPdfEnPestanaApi(
                                  `/api/admin/nominas/${n.id}/recibo/${n.detalles[0].id}/pdf`
                                )
                              }
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-slate-700 text-[11px] font-bold cursor-pointer"
                            >
                              <FileText className="w-3.5 h-3.5 text-[#1F3673]" />
                              Recibo PDF
                            </button>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <PanelNominaPagoRapido
            instrumentos={instrumentos}
            esAdmin={permitido}
            onPagoRegistrado={cargar}
          />

          {/* Modal para elegir Caja/Banco y confirmar pago de Nómina/Pendiente */}
          {nominaAPagar && (
            <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
              <div className="bg-white rounded-2xl max-w-md w-full p-5 shadow-2xl space-y-4">
                <div>
                  <h3 className="text-base font-black text-slate-900">
                    Registrar Pago — {nominaAPagar.codigo}
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Monto a pagar: <strong className="text-[#1F3673]">{formatearUsd(nominaAPagar.total_neto_usd)}</strong>
                  </p>
                </div>
                <form
                  onSubmit={async (e) => {
                    e.preventDefault();
                    if (!instPagoNomId) return;
                    setPagandoNom(true);
                    setError(null);
                    try {
                      await solicitarApi(`/api/admin/nominas/${nominaAPagar.id}/pagar`, {
                        method: "POST",
                        body: JSON.stringify({
                          instrumento_pago_id: Number(instPagoNomId),
                          referencia_pago: refPagoNom.trim() || nominaAPagar.codigo,
                        }),
                      });
                      setExitoNom(`Pago de ${nominaAPagar.codigo} (${formatearUsd(nominaAPagar.total_neto_usd)}) registrado correctamente.`);
                      setNominaAPagar(null);
                      await cargar();
                    } catch (err) {
                      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar el pago.");
                    } finally {
                      setPagandoNom(false);
                    }
                  }}
                  className="space-y-3"
                >
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Caja o Banco de salida
                    </label>
                    <select
                      required
                      value={instPagoNomId}
                      onChange={(e) => setInstPagoNomId(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
                    >
                      {instrumentos.map((inst) => (
                        <option key={inst.id} value={inst.id}>
                          {inst.nombre} ({inst.moneda})
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Referencia de pago
                    </label>
                    <input
                      type="text"
                      required
                      value={refPagoNom}
                      onChange={(e) => setRefPagoNom(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono"
                    />
                  </div>
                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => setNominaAPagar(null)}
                      disabled={pagandoNom}
                      className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      disabled={pagandoNom}
                      className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-black disabled:opacity-50 cursor-pointer"
                    >
                      {pagandoNom ? "Procesando..." : "Confirmar Pago"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {/* Modal para cargar nuevos Días Pendientes por Pagar */}
          {modalDiasPend && (() => {
            const empSel = personal.find((p) => String(p.id) === dpUsuarioId);
            const sueldoBase = Number(empSel?.sueldo_base_usd ?? empSel?.salario_base_usd ?? 0);
            const tarifaDiaria = sueldoBase > 0 ? sueldoBase / 30 : 0;
            const diasNum = Math.max(0, Number(dpDias) || 0);
            const montoCalc = dpMontoManual.trim()
              ? Math.max(0, Number(dpMontoManual) || 0)
              : tarifaDiaria * diasNum;

            return (
              <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
                <div className="bg-white rounded-2xl max-w-md w-full p-5 shadow-2xl space-y-4">
                  <div>
                    <h3 className="text-base font-black text-slate-900">
                      Cargar Días Pendientes por Pagar
                    </h3>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Crea un pendiente individual en estado <strong>PENDIENTE</strong> para pagarlo cuando corresponda.
                    </p>
                  </div>
                  <form
                    onSubmit={async (e) => {
                      e.preventDefault();
                      if (!dpUsuarioId || diasNum <= 0) return;
                      setGuardandoDp(true);
                      setError(null);
                      try {
                        const resp = await solicitarApi<{ codigo: string; trabajador: string; total_neto_usd: number }>(
                          "/api/admin/nominas/dias-pendientes",
                          {
                            method: "POST",
                            body: JSON.stringify({
                              usuario_id: Number(dpUsuarioId),
                              dias: diasNum,
                              fecha_inicio: dpInicio,
                              fecha_fin: dpFin,
                              monto_personalizado_usd: dpMontoManual.trim() ? Number(dpMontoManual) : null,
                              observacion: dpObs.trim(),
                            }),
                          }
                        );
                        setExitoNom(
                          `Días pendientes cargados: ${resp.codigo} (${resp.trabajador}) por ${formatearUsd(resp.total_neto_usd)}.`
                        );
                        setModalDiasPend(false);
                        await cargar();
                      } catch (err) {
                        setError(err instanceof ErrorApi ? err.message : "No se pudieron cargar los días pendientes.");
                      } finally {
                        setGuardandoDp(false);
                      }
                    }}
                    className="space-y-3"
                  >
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Colaborador
                      </label>
                      <select
                        required
                        value={dpUsuarioId}
                        onChange={(e) => setDpUsuarioId(e.target.value)}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-semibold bg-white"
                      >
                        {personal.filter((p) => p.activo).map((p) => {
                          const sb = Number(p.sueldo_base_usd ?? p.salario_base_usd ?? 0);
                          return (
                            <option key={p.id} value={p.id}>
                              {p.nombre} ({sb > 0 ? `$${(sb / 30).toFixed(2)}/día` : "Sin sueldo base"})
                            </option>
                          );
                        })}
                      </select>
                    </div>
                    <div className="grid grid-cols-3 gap-2">
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">
                          Días
                        </label>
                        <input
                          type="number"
                          step="0.5"
                          min="0.5"
                          max="60"
                          required
                          value={dpDias}
                          onChange={(e) => setDpDias(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-black tabular-nums"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">
                          Desde
                        </label>
                        <input
                          type="date"
                          required
                          value={dpInicio}
                          onChange={(e) => setDpInicio(e.target.value)}
                          className="w-full px-2.5 py-2 rounded-xl border border-slate-300 text-xs"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-bold text-slate-700 mb-1">
                          Hasta
                        </label>
                        <input
                          type="date"
                          required
                          value={dpFin}
                          onChange={(e) => setDpFin(e.target.value)}
                          className="w-full px-2.5 py-2 rounded-xl border border-slate-300 text-xs"
                        />
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-2 items-end">
                      <div className="p-2.5 rounded-xl bg-[#EDF3FA] border border-[#1F3673]/20">
                        <p className="text-[10px] font-bold uppercase text-slate-500">Total a registrar</p>
                        <p className="text-base font-black text-[#1F3673] tabular-nums">
                          {formatearUsd(montoCalc)}
                        </p>
                      </div>
                      <div>
                        <label className="block text-[11px] font-bold text-slate-700 mb-1">
                          Monto manual USD (opcional)
                        </label>
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          value={dpMontoManual}
                          onChange={(e) => setDpMontoManual(e.target.value)}
                          placeholder={tarifaDiaria > 0 ? "Automático" : "Requerido"}
                          className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold tabular-nums"
                        />
                      </div>
                    </div>
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Observación
                      </label>
                      <input
                        type="text"
                        value={dpObs}
                        onChange={(e) => setDpObs(e.target.value)}
                        placeholder="Ej. Días pendientes del mes pasado..."
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                      />
                    </div>
                    <div className="flex justify-end gap-2 pt-2">
                      <button
                        type="button"
                        onClick={() => setModalDiasPend(false)}
                        disabled={guardandoDp}
                        className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-bold text-slate-700 cursor-pointer"
                      >
                        Cancelar
                      </button>
                      <button
                        type="submit"
                        disabled={guardandoDp || montoCalc <= 0}
                        className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-black disabled:opacity-50 cursor-pointer"
                      >
                        {guardandoDp ? "Guardando..." : "Guardar Días Pendientes"}
                      </button>
                    </div>
                  </form>
                </div>
              </div>
            );
          })()}
        </div>
      )}

      {tab === "deudas" && (
        <div className="space-y-5">
          <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
            <div className="px-4 py-3 bg-[#EDF3FA] border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-xs font-black uppercase tracking-wide text-[#1F3673]">
                  Adelantos de Sueldo y Préstamos al Personal
                </h3>
                <p className="text-[11px] text-slate-600">
                  Los adelantos y préstamos siempre están habilitados (incluso con la quincena pagada al 100%) y generan comprobante PDF con bloque de firmas.
                </p>
              </div>
              {permitido && (
                <button
                  type="button"
                  onClick={() => setMostrarFormAdelanto((v) => !v)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-[11px] font-black cursor-pointer"
                >
                  <Wallet className="w-3.5 h-3.5" />
                  {mostrarFormAdelanto ? "Ocultar formulario" : "+ Registrar Adelanto / Préstamo"}
                </button>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left tabular-nums">
                <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                  <tr>
                    <th className="px-4 py-2.5">Colaborador</th>
                    <th className="px-4 py-2.5">Sede</th>
                    <th className="px-4 py-2.5 text-right">Total Otorgado</th>
                    <th className="px-4 py-2.5 text-right">Descontado</th>
                    <th className="px-4 py-2.5 text-right">Saldo Pendiente</th>
                    <th className="px-4 py-2.5 text-right">Detalle / PDF</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {deudas.filter((d) => d.total_adelantos_otorgados_usd > 0).length === 0 ? (
                    <tr>
                      <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                        Sin adelantos ni préstamos registrados.
                      </td>
                    </tr>
                  ) : (
                    deudas
                      .filter((d) => d.total_adelantos_otorgados_usd > 0)
                      .map((d) => {
                        const expandido = deudaExpandidaUid === d.usuario_id;
                        return (
                          <React.Fragment key={d.usuario_id}>
                            <tr className="hover:bg-slate-50/70">
                              <td className="px-4 py-2.5 font-bold text-[#152652]">{d.nombre}</td>
                              <td className="px-4 py-2.5 text-slate-600">{d.sucursal}</td>
                              <td className="px-4 py-2.5 text-right">{formatearUsd(d.total_adelantos_otorgados_usd)}</td>
                              <td className="px-4 py-2.5 text-right text-emerald-700 font-semibold">{formatearUsd(d.total_descontado_usd)}</td>
                              <td className="px-4 py-2.5 text-right font-black text-amber-700">{formatearUsd(d.saldo_pendiente_usd)}</td>
                              <td className="px-4 py-2.5 text-right">
                                <button
                                  type="button"
                                  onClick={() => setDeudaExpandidaUid(expandido ? null : d.usuario_id)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-[#1F3673]/30 bg-[#EDF3FA] hover:bg-[#1F3673] hover:text-white text-[#1F3673] px-2.5 py-1 text-[11px] font-bold cursor-pointer transition-colors"
                                >
                                  <Eye className="w-3 h-3" />
                                  {expandido ? "Ocultar" : `Ver (${d.historial?.length || 0})`}
                                </button>
                              </td>
                            </tr>
                            {expandido && d.historial && d.historial.length > 0 && (
                              <tr className="bg-slate-50/80">
                                <td colSpan={6} className="px-4 py-3">
                                  <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
                                    <table className="w-full text-[11px] text-left tabular-nums">
                                      <thead className="bg-slate-50 text-slate-500 uppercase text-[10px] border-b border-slate-200">
                                        <tr>
                                          <th className="px-3 py-1.5">Fecha</th>
                                          <th className="px-3 py-1.5">Tipo / Ref</th>
                                          <th className="px-3 py-1.5">Nota</th>
                                          <th className="px-3 py-1.5 text-right">Original</th>
                                          <th className="px-3 py-1.5 text-right">Pendiente</th>
                                          <th className="px-3 py-1.5">Estado</th>
                                          <th className="px-3 py-1.5 text-right">Recibo</th>
                                        </tr>
                                      </thead>
                                      <tbody className="divide-y divide-slate-100">
                                        {d.historial.map((p) => (
                                          <tr key={p.id}>
                                            <td className="px-3 py-1.5 font-mono text-slate-600">{p.fecha}</td>
                                            <td className="px-3 py-1.5">
                                              <span className="font-bold text-[#1F3673]">{p.tipo}</span>
                                              <span className="ml-1.5 font-mono text-slate-400">{p.referencia}</span>
                                            </td>
                                            <td className="px-3 py-1.5 text-slate-600">{p.nota || "—"}</td>
                                            <td className="px-3 py-1.5 text-right font-semibold">{formatearUsd(p.monto_original_usd)}</td>
                                            <td className="px-3 py-1.5 text-right font-black text-amber-700">{formatearUsd(p.saldo_pendiente_usd)}</td>
                                            <td className="px-3 py-1.5">
                                              <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${p.estado === "PAGADO" ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
                                                {p.estado}
                                              </span>
                                            </td>
                                            <td className="px-3 py-1.5 text-right">
                                              <button
                                                type="button"
                                                onClick={() =>
                                                  void abrirPdfEnPestanaApi(
                                                    p.comprobante_pdf_url || `/api/admin/nominas/prestamos/${p.id}/comprobante-pdf`
                                                  )
                                                }
                                                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-slate-700 text-[10px] font-bold cursor-pointer"
                                              >
                                                <FileText className="w-3 h-3 text-[#1F3673]" />
                                                PDF
                                              </button>
                                            </td>
                                          </tr>
                                        ))}
                                      </tbody>
                                    </table>
                                  </div>
                                </td>
                              </tr>
                            )}
                          </React.Fragment>
                        );
                      })
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {mostrarFormAdelanto && (
            <PanelNominaPagoRapido
              key="panel-adelanto-deudas"
              instrumentos={instrumentos}
              esAdmin={permitido}
              tipoPagoInicial="ADELANTO"
              onPagoRegistrado={cargar}
            />
          )}
        </div>
      )}

      {tab === "comisiones" && (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-xs font-black uppercase text-[#152652]">
                Liquidación de Comisiones por Asesor (Pasillo vs. Leads)
              </h3>
              <p className="text-[11px] text-slate-500">
                Calculado dinámicamente desde los porcentajes configurados en la ficha de cada empleado ({desde} a {hasta}).
              </p>
            </div>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">Asesor</th>
                  <th className="px-4 py-2.5 text-right">Ventas</th>
                  <th className="px-4 py-2.5 text-right">Vendido USD</th>
                  <th className="px-4 py-2.5 text-right">Leads / Pasillo / Otros</th>
                  <th className="px-4 py-2.5 text-right">Acumulada</th>
                  <th className="px-4 py-2.5 text-right">Liquidada</th>
                  <th className="px-4 py-2.5 text-right">Pendiente</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {comisionesAsesores.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-6 text-center text-slate-400">
                      Sin comisiones registradas en el rango seleccionado.
                    </td>
                  </tr>
                ) : (
                  comisionesAsesores.map((c) => (
                    <tr key={c.asesor_id}>
                      <td className="px-4 py-2.5 font-bold text-[#152652]">{c.asesor}</td>
                      <td className="px-4 py-2.5 text-right">{c.cantidad_ventas}</td>
                      <td className="px-4 py-2.5 text-right font-semibold">{formatearUsd(c.monto_total_vendido_usd || 0)}</td>
                      <td className="px-4 py-2.5 text-right text-[11px]">
                        <span className="text-[#0FA8E0] font-bold">{c.ventas_lead || 0}L</span>
                        {" / "}
                        <span className="text-[#1F3673] font-bold">{c.ventas_pasillo || 0}P</span>
                        {" / "}
                        <span className="text-slate-500">{c.ventas_otros || 0}O</span>
                      </td>
                      <td className="px-4 py-2.5 text-right font-bold">{formatearUsd(c.comision_acumulada_usd || 0)}</td>
                      <td className="px-4 py-2.5 text-right text-emerald-700 font-semibold">{formatearUsd(c.comision_liquidada_usd || 0)}</td>
                      <td className="px-4 py-2.5 text-right font-black text-amber-700">{formatearUsd(c.comision_pendiente_usd || 0)}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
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
