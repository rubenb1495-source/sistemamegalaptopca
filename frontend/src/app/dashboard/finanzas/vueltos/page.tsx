"use client";

import React from "react";
import { Smartphone } from "lucide-react";
import PanelVueltosBs from "@/components/PanelVueltosBs";
import { usarSesion } from "@/contexto/SesionContexto";
import { esRolAdministrativo } from "@/servicios/api";

export default function PaginaVueltosPagoMovil() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-black text-[#152652] flex items-center gap-2">
          <Smartphone className="w-5 h-5 text-[#0FA8E0]" />
          Vueltos en Bs por Pago Móvil
        </h1>
        <p className="text-xs text-slate-600 mt-0.5">
          Control y pago de vueltos pendientes en Bolívares con selector de tasa (Original, USDT, BCV o Bs Exacto) y conciliación automática.
        </p>
      </div>
      <PanelVueltosBs esAdmin={esAdmin} />
    </div>
  );
}
