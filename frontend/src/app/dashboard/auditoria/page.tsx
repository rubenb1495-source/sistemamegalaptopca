"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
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
  obtenerToken,
  solicitarApi,
  URL_BASE_API,
} from "@/servicios/api";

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
  const [tab, setTab] = useState("seguridad");
  const [desde, setDesde] = useState(`${hoy.slice(0, 7)}-01`);
  const [hasta, setHasta] = useState(hoy);
  const [busqueda, setBusqueda] = useState("");
  const [filtroOperativo, setFiltroOperativo] = useState("TODAS");
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [logs, setLogs] = useState<AuditItem[]>([]);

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
      const resp = await solicitarApi<AuditItem[] | { items?: AuditItem[] }>("/api/admin/auditoria");
      const arr = Array.isArray(resp) ? resp : resp?.items || [];
      setLogs(arr);
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error cargando Auditoría.");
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
        { id: "seguridad", label: "Actividad y Accesos", icon: <ShieldAlert className="w-3.5 h-3.5" />, badge: logsSeguridad.length },
        { id: "operativa", label: "Auditoría Operativa", icon: <FileSearch className="w-3.5 h-3.5" />, badge: logsOperativos.length },
        { id: "respaldos", label: "Respaldos BD", icon: <Database className="w-3.5 h-3.5" /> },
      ]}
      tabActiva={tab}
      onCambiarTab={setTab}
    >
      {tab === "respaldos" ? (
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
