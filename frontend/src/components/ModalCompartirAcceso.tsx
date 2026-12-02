"use client";

import React, { useState } from "react";
import { Check, Copy, KeyRound, MessageCircle, X } from "lucide-react";

export interface DatosAccesoCompartir {
  nombre: string;
  usuario: string;
  claveTemporal: string;
  rol?: string;
}

export default function ModalCompartirAcceso({
  datos,
  onCerrar,
}: {
  datos: DatosAccesoCompartir | null;
  onCerrar: () => void;
}) {
  const [copiado, setCopiado] = useState(false);

  if (!datos) return null;

  const urlSistema =
    typeof window !== "undefined"
      ? `${window.location.origin}/login`
      : "https://megalaptop-web.vercel.app/login";

  const mensaje = [
    `🔐 *Acceso al Sistema MegaLaptop C.A.*`,
    `Hola *${datos.nombre}*, tus credenciales temporales son:`,
    `• *Enlace:* ${urlSistema}`,
    `• *Usuario:* ${datos.usuario}`,
    `• *Clave temporal:* ${datos.claveTemporal}`,
    datos.rol ? `• *Rol:* ${datos.rol}` : "",
    ``,
    `Al iniciar sesión el sistema te pedirá crear tu contraseña personal.`,
  ]
    .filter(Boolean)
    .join("\n");

  const copiar = () => {
    void navigator.clipboard.writeText(mensaje);
    setCopiado(true);
    setTimeout(() => setCopiado(false), 2000);
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden">
        <div className="bg-[#1F3673] text-white px-5 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-[#0FA8E0]" />
            <span className="font-black text-sm">Compartir Acceso Temporal</span>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="text-white/80 hover:text-white cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          <pre className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 whitespace-pre-wrap font-mono text-[11px] text-slate-800">
            {mensaje}
          </pre>

          <div className="flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              onClick={copiar}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer"
            >
              {copiado ? (
                <Check className="w-3.5 h-3.5" />
              ) : (
                <Copy className="w-3.5 h-3.5" />
              )}
              {copiado ? "Copiado" : "Copiar Credenciales"}
            </button>
            <a
              href={`https://wa.me/?text=${encodeURIComponent(mensaje)}`}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold"
            >
              <MessageCircle className="w-3.5 h-3.5" />
              Enviar por WhatsApp
            </a>
          </div>
        </div>
      </div>
    </div>
  );
}
