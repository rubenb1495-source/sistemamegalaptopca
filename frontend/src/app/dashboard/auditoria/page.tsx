"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  FileSearch,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import ModulePanelLayout from "@/components/ModulePanelLayout";
import TarjetaRespaldoBD from "@/components/TarjetaRespaldoBD";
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

interface IntegridadMensualRespuesta {
  fecha_inicio: string;
  fecha_fin: string;
  verificado_en: string;
  estado_general: "INTEGRO" | "CON_OBSERVACIONES";
  checks: { nombre: string; estado: "OK" | "ALERTA"; detalle: string }[];
  resumen: {
    ventas_activas: number;
    ventas_anuladas: number;
    ventas_total_promo_usd: number;
    primera_nota: string;
    ultima_nota: string;
    pagos_total: number;
    pagos_ingresos: number;
    pagos_egresos: number;
    instrumentos_activos: number;
    compras_mes: number;
    compras_total_usd: number;
    compras_por_estado: Record<string, number>;
    equipos_total_bd: number;
    equipos_por_estado: Record<string, number>;
    equipos_recibidos_mes: number;
    preparaciones_mes: number;
    catalogo_skus_activos: number;
    traslados_mes: number;
    traslados_por_estado: Record<string, number>;
    gastos_mes: number;
    gastos_total_usd: number;
    activos_fijos_total: number;
    cxc_pendientes: number;
    cxc_pagadas: number;
    cxc_saldo_pendiente_usd: number;
    ordenes_st_mes: number;
    casos_postventa_total: number;
    auditoria_eventos_mes: number;
  };
  eventos_criticos: {
    id: number;
    fecha: string;
    usuario: string;
    rol: string;
    modulo: string;
    accion: string;
    entidad_id: string;
  }[];
}

interface AuditItem {
  id: number;
  fecha?: string;
  creado_en?: string;
  usuario?: string;
  usuario_nombre?: string;
  rol?: string;
  modulo: string;
  accion: string;
  registro_id?: string | number | null;
  datos_nuevos?: string | Record<string, unknown>;
}

const FILTROS_OPERATIVOS = [
  { id: "TODAS", label: "Todas" },
  { id: "ANULACION", label: "Anulaciones" },
  { id: "PRECIO", label: "Precios / Costos" },
  { id: "CASHEA", label: "Órdenes Cashea" },
  { id: "SIN_CARGADOR", label: "Sin Cargador" },
  { id: "TRASLADO", label: "Traslados" },
];

export default function AuditoriaUnificadaPage() {
  const { usuario } = usarSesion();
  const hoy = fechaHoyCaracas();
  const [tab, setTab] = useState("integridad");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [filtroOperativo, setFiltroOperativo] = useState("TODAS");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [logs, setLogs] = useState<AuditItem[]>([]);
  const [integridad, setIntegridad] = useState<IntegridadMensualRespuesta | null>(null);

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
      const qs = new URLSearchParams();
      if (desde) qs.set("fecha_inicio", desde);
      if (hasta) qs.set("fecha_fin", hasta);
      const [resp, integ] = await Promise.all([
        solicitarApi<AuditItem[] | { items?: AuditItem[] }>("/api/admin/auditoria"),
        solicitarApi<IntegridadMensualRespuesta>(
          `/api/finanzas/auditoria/integridad-mensual?${qs.toString()}`
        ).catch(() => null),
      ]);
      const arr = Array.isArray(resp) ? resp : resp?.items || [];
      setLogs(arr);
      setIntegridad(integ);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Auditoría.");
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
          Acceso restringido (403): Auditoría solo está disponible para Dirección y Administración.
        </div>
      </div>
    );
  }

  const logsSeguridad = logs.filter(
    (l) =>
      (l.modulo || "").toUpperCase().includes("SEGURIDAD") ||
      (l.accion || "").toUpperCase().includes("LOGIN") ||
      (l.accion || "").toUpperCase().includes("PASSKEY") ||
      (l.accion || "").toUpperCase().includes("MAGIC")
  );
  const logsOperativos = logs.filter((l) => !logsSeguridad.includes(l));

  const listaActiva = (tab === "seguridad" ? logsSeguridad : logsOperativos).filter((l) => {
    if (tab === "operativa" && filtroOperativo !== "TODAS") {
      const blob = `${l.modulo} ${l.accion} ${typeof l.datos_nuevos === "string" ? l.datos_nuevos : JSON.stringify(l.datos_nuevos || "")}`.toUpperCase();
      if (filtroOperativo === "ANULACION" && !blob.includes("ANUL")) return false;
      if (filtroOperativo === "PRECIO" && !(blob.includes("PRECIO") || blob.includes("COSTO"))) return false;
      if (filtroOperativo === "CASHEA" && !blob.includes("CASHEA")) return false;
      if (filtroOperativo === "SIN_CARGADOR" && !blob.includes("CARGADOR")) return false;
      if (filtroOperativo === "TRASLADO" && !blob.includes("TRASLADO")) return false;
    }
    const q = busqueda.trim().toLowerCase();
    if (!q) return true;
    return `${l.usuario || l.usuario_nombre || ""} ${l.modulo} ${l.accion} ${l.registro_id || ""}`.toLowerCase().includes(q);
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
      titulo="Auditoría y Seguridad del Sistema"
      subtitulo="Bitácora de actividad y accesos, auditoría operativa (anulaciones, precios/costos, Cashea, sin cargador, traslados) y respaldos BD."
      icono={<ShieldCheck className="w-5 h-5" />}
      desde={desde}
      hasta={hasta}
      onCambiarDesde={setDesde}
      onCambiarHasta={setHasta}
      onExportarExcel={() => void descargar(`/api/admin/auditoria/exportar/xlsx`, `Auditoria_MegaLaptop_${hoy}.xlsx`)}
      onActualizar={() => void cargar()}
      cargando={cargando}
      error={error}
      kpis={[
        { label: "Eventos Totales", value: String(logs.length), sublabel: "Historial auditable", tone: "brand" },
        { label: "Actividad y Accesos", value: String(logsSeguridad.length), sublabel: "Logins, Passkeys, bloqueos", tone: "success" },
        { label: "Auditoría Operativa", value: String(logsOperativos.length), sublabel: "Anulaciones, Cashea, traslados", tone: "default" },
        { label: "Respaldos BD", value: "ACTIVO", sublabel: "Descarga manual verificada", tone: "success" },
      ]}
      tabs={[
        { id: "integridad", label: "Integridad del Mes", icon: <ShieldCheck className="w-3.5 h-3.5" /> },
        { id: "seguridad", label: "Actividad y Accesos", icon: <ShieldAlert className="w-3.5 h-3.5" />, badge: logsSeguridad.length },
        { id: "operativa", label: "Auditoría Operativa", icon: <FileSearch className="w-3.5 h-3.5" />, badge: logsOperativos.length },
        { id: "respaldos", label: "Respaldos BD", icon: <Database className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onCambiarTab={setTab}
    >
      {tab === "integridad" ? (
        <div className="space-y-4">
          {!integridad ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-500">
              Cargando verificación de integridad mensual...
            </div>
          ) : (
            <>
              <div
                className={`rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 ${
                  integridad.estado_general === "INTEGRO"
                    ? "bg-emerald-50 border-emerald-200 text-emerald-900"
                    : "bg-amber-50 border-amber-200 text-amber-900"
                }`}
              >
                <div className="flex items-center gap-2.5">
                  {integridad.estado_general === "INTEGRO" ? (
                    <CheckCircle2 className="w-5 h-5 text-emerald-600 shrink-0" />
                  ) : (
                    <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0" />
                  )}
                  <div>
                    <p className="text-sm font-black">
                      {integridad.estado_general === "INTEGRO"
                        ? "Base de datos íntegra — 0 inconsistencias detectadas"
                        : "Verificación con observaciones — revisa los controles en alerta"}
                    </p>
                    <p className="text-[11px] opacity-80">
                      Período {integridad.fecha_inicio} al {integridad.fecha_fin} · Verificado: {integridad.verificado_en}
                    </p>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
                {integridad.checks.map((ck) => (
                  <div
                    key={ck.nombre}
                    className={`rounded-2xl border p-3.5 bg-white ${
                      ck.estado === "OK" ? "border-emerald-200" : "border-amber-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span className="text-xs font-black text-[#152652]">{ck.nombre}</span>
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          ck.estado === "OK"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {ck.estado}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-600">{ck.detalle}</p>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4 tabular-nums">
                <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-1.5 text-xs">
                  <p className="font-black uppercase text-[11px] text-[#1F3673]">Ventas y Tesorería</p>
                  <p>Ventas activas: <strong>{integridad.resumen.ventas_activas}</strong> ({formatearUsd(integridad.resumen.ventas_total_promo_usd)}) · Anuladas: {integridad.resumen.ventas_anuladas}</p>
                  <p>Rango de notas: <strong className="font-mono">{integridad.resumen.primera_nota}</strong> a <strong className="font-mono">{integridad.resumen.ultima_nota}</strong></p>
                  <p>Pagos / movimientos: <strong>{integridad.resumen.pagos_total}</strong> ({integridad.resumen.pagos_ingresos} ingresos · {integridad.resumen.pagos_egresos} egresos)</p>
                  <p>Cajas y bancos activos: <strong>{integridad.resumen.instrumentos_activos}</strong></p>
                </div>

                <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-1.5 text-xs">
                  <p className="font-black uppercase text-[11px] text-[#1F3673]">Inventario, Compras y Traslados</p>
                  <p>Total equipos en BD: <strong>{integridad.resumen.equipos_total_bd}</strong> (SKUs catálogo: {integridad.resumen.catalogo_skus_activos})</p>
                  <p>Recibidos en período: <strong>{integridad.resumen.equipos_recibidos_mes}</strong> · Preparaciones: <strong>{integridad.resumen.preparaciones_mes}</strong></p>
                  <p>Compras del período: <strong>{integridad.resumen.compras_mes}</strong> ({formatearUsd(integridad.resumen.compras_total_usd)})</p>
                  <p>Traslados del período: <strong>{integridad.resumen.traslados_mes}</strong></p>
                  <div className="flex flex-wrap gap-1 pt-1">
                    {Object.entries(integridad.resumen.equipos_por_estado).map(([k, v]) => (
                      <span key={k} className="px-1.5 py-0.5 rounded bg-slate-100 text-[10px] font-bold text-slate-700">
                        {k}: {v}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-1.5 text-xs">
                  <p className="font-black uppercase text-[11px] text-[#1F3673]">Finanzas, Activos y Taller</p>
                  <p>Gastos operativos del período: <strong>{integridad.resumen.gastos_mes}</strong> ({formatearUsd(integridad.resumen.gastos_total_usd)})</p>
                  <p>Activos fijos registrados: <strong>{integridad.resumen.activos_fijos_total}</strong></p>
                  <p>CxC pendientes: <strong>{integridad.resumen.cxc_pendientes}</strong> ({formatearUsd(integridad.resumen.cxc_saldo_pendiente_usd)}) · Pagadas: {integridad.resumen.cxc_pagadas}</p>
                  <p>Órdenes Servicio Técnico: <strong>{integridad.resumen.ordenes_st_mes}</strong> · Casos postventa: {integridad.resumen.casos_postventa_total}</p>
                  <p>Eventos en bitácora del mes: <strong>{integridad.resumen.auditoria_eventos_mes}</strong></p>
                </div>
              </div>

              <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
                <div className="px-4 py-3 border-b border-slate-100 bg-slate-50">
                  <h4 className="text-xs font-black uppercase text-[#152652]">
                    Anulaciones, Eliminaciones y Correcciones en el Período ({integridad.eventos_criticos.length})
                  </h4>
                </div>
                {integridad.eventos_criticos.length === 0 ? (
                  <p className="p-5 text-center text-xs text-slate-500">
                    No se registró ninguna anulación ni eliminación en este período.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-xs tabular-nums text-left">
                      <thead className="bg-slate-50 text-[10px] uppercase text-slate-500 font-bold border-b border-slate-100">
                        <tr>
                          <th className="px-3 py-2">Fecha / Hora</th>
                          <th className="px-3 py-2">Usuario</th>
                          <th className="px-3 py-2">Módulo</th>
                          <th className="px-3 py-2">Acción</th>
                          <th className="px-3 py-2">Referencia</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {integridad.eventos_criticos.map((ev) => (
                          <tr key={ev.id} className="hover:bg-slate-50">
                            <td className="px-3 py-2 text-slate-600">{ev.fecha}</td>
                            <td className="px-3 py-2 font-bold text-[#152652]">{ev.usuario}</td>
                            <td className="px-3 py-2 font-semibold text-slate-700">{ev.modulo}</td>
                            <td className="px-3 py-2 font-bold text-[#1F3673]">{ev.accion}</td>
                            <td className="px-3 py-2 font-mono text-slate-600">{ev.entidad_id}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      ) : tab === "respaldos" ? (
        <TarjetaRespaldoBD />
      ) : (
        <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
          <div className="p-3 bg-slate-50 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar por usuario, módulo o acción..."
              className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs w-full max-w-sm"
            />
            {tab === "operativa" && (
              <div className="flex flex-wrap gap-1.5">
                {FILTROS_OPERATIVOS.map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setFiltroOperativo(f.id)}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold transition-colors cursor-pointer ${
                      filtroOperativo === f.id
                        ? "bg-[#1F3673] text-white"
                        : "bg-white border border-slate-200 text-slate-600 hover:bg-slate-100"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            )}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-4 py-2.5">Fecha</th>
                  <th className="px-4 py-2.5">Usuario</th>
                  <th className="px-4 py-2.5">Módulo</th>
                  <th className="px-4 py-2.5">Acción</th>
                  <th className="px-4 py-2.5">Referencia</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {listaActiva.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-6 text-center text-slate-400">
                      Sin registros en esta categoría.
                    </td>
                  </tr>
                ) : (
                  listaActiva.slice(0, 100).map((l) => (
                    <tr key={l.id}>
                      <td className="px-4 py-2 font-mono text-[11px] text-slate-500">
                        {(l.fecha || l.creado_en || "").slice(0, 19).replace("T", " ")}
                      </td>
                      <td className="px-4 py-2 font-bold text-[#152652]">
                        {l.usuario || l.usuario_nombre || "Sistema"}
                      </td>
                      <td className="px-4 py-2">
                        <span className="rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold">
                          {l.modulo}
                        </span>
                      </td>
                      <td className="px-4 py-2 font-semibold">{l.accion}</td>
                      <td className="px-4 py-2 font-mono text-[11px] text-slate-500">
                        {l.registro_id ?? "—"}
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
