"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Download, FileSpreadsheet, Loader2, ShieldCheck } from "lucide-react";
import { obtenerToken, solicitarApi } from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface AuditItem {
  id: number;
  usuario_nombre: string;
  rol: string;
  fecha_hora: string | null;
  modulo: string;
  accion: string;
  entidad_id: string;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

export default function PaginaAuditoriaInterna() {
  const [items, setItems] = useState<AuditItem[]>([]);
  const [modulo, setModulo] = useState("");
  const [cargando, setCargando] = useState(true);

  const cargar = useCallback(async () => {
    setCargando(true);
    try {
      const qs = modulo.trim()
        ? `?modulo=${encodeURIComponent(modulo.trim())}`
        : "";
      const res = await solicitarApi<AuditItem[]>(`/api/admin/auditoria${qs}`);
      setItems(res);
    } catch {
      setItems([]);
    } finally {
      setCargando(false);
    }
  }, [modulo]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  usarAutoRefresco(cargar);

  const exportar = async (fmt: "xlsx" | "csv") => {
    const token = obtenerToken();
    const qs = modulo.trim()
      ? `?modulo=${encodeURIComponent(modulo.trim())}`
      : "";
    const res = await fetch(
      `${URL_BASE_API}/api/admin/auditoria/exportar/${fmt}${qs}`,
      { headers: token ? { Authorization: `Bearer ${token}` } : {} }
    );
    if (!res.ok) return;
    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `auditoria_megalaptop.${fmt}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-black text-[#152652] flex items-center gap-2">
            <ShieldCheck className="w-5 h-5 text-[#0FA8E0]" />
            Auditoría Interna del Sistema
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Trazabilidad inmutable de operaciones críticas exportable a Excel y CSV.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={modulo}
            onChange={(e) => setModulo(e.target.value)}
            placeholder="Filtrar módulo (VENTAS, NOMINA...)"
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          />
          <button
            type="button"
            onClick={() => void exportar("xlsx")}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            Exportar Excel
          </button>
          <button
            type="button"
            onClick={() => void exportar("csv")}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            CSV
          </button>
        </div>
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        {cargando ? (
          <div className="py-12 flex items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="w-4 h-4 animate-spin text-[#1F3673]" />
            Cargando bitácora de auditoría...
          </div>
        ) : items.length === 0 ? (
          <p className="py-12 text-center text-xs text-slate-500">
            No hay registros de auditoría para este filtro.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[11px]">
                <tr>
                  <th className="px-4 py-3">Fecha / Hora</th>
                  <th className="px-4 py-3">Usuario</th>
                  <th className="px-4 py-3">Módulo</th>
                  <th className="px-4 py-3">Acción</th>
                  <th className="px-4 py-3">Referencia</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5 font-mono text-[11px] text-slate-600">
                      {a.fecha_hora ? a.fecha_hora.replace("T", " ").slice(0, 19) : "—"}
                    </td>
                    <td className="px-4 py-2.5 font-bold text-slate-800">
                      {a.usuario_nombre}{" "}
                      <span className="text-[10px] font-normal text-slate-500">
                        ({a.rol})
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-bold text-[#1F3673]">
                      {a.modulo}
                    </td>
                    <td className="px-4 py-2.5">{a.accion}</td>
                    <td className="px-4 py-2.5 font-mono text-[11px]">
                      {a.entidad_id || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
