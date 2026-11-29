"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Globe2, ClipboardList } from "lucide-react";
import PanelImportacionInternacional from "@/components/PanelImportacionInternacional";
import { solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

export default function PaginaImportacionesLotes() {
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [cargando, setCargando] = useState(true);

  useEffect(() => {
    solicitarApi<Sucursal[]>("/api/sucursales")
      .then((res) => setSucursales(res))
      .catch(() => setSucursales([]))
      .finally(() => setCargando(false));
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#1F3673] flex items-center gap-2">
            <Globe2 className="w-6 h-6 text-[#0FA8E0]" />
            Importaciones Internacionales · Lotes y Primer Costo
          </h1>
          <p className="text-sm text-slate-600">
            Ciclo completo: Lote en Tránsito → Recepción en Venezuela por Serial (Primer Costo) → Preparación (Costo Final) → Trazabilidad.
          </p>
        </div>
        <Link
          href="/dashboard/logistica/trazabilidad"
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold"
        >
          <ClipboardList className="w-4 h-4" />
          Ver Trazabilidad por Serial
        </Link>
      </div>

      {cargando ? (
        <div className="p-8 rounded-2xl bg-white border border-slate-200 text-center text-sm text-slate-500">
          Cargando sedes y lotes internacionales...
        </div>
      ) : (
        <PanelImportacionInternacional sucursales={sucursales} />
      )}
    </div>
  );
}
