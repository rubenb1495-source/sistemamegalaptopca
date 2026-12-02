"use client";

import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, ArrowLeft, CheckCircle2, Loader2, Sparkles } from "lucide-react";
import LogoMarca from "@/components/LogoMarca";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { RespuestaLogin } from "@/tipos/dominio";

function ContenidoMagicLink() {
  const params = useSearchParams();
  const router = useRouter();
  const { establecerSesionDirecta } = usarSesion();

  const [estado, setEstado] = useState<"VALIDANDO" | "EXITO" | "ERROR">("VALIDANDO");
  const [mensaje, setMensaje] = useState("Verificando tu enlace mágico de acceso...");

  useEffect(() => {
    const token = (params.get("token") || "").trim();
    if (!token) {
      setEstado("ERROR");
      setMensaje("El enlace mágico está incompleto o no incluye un token válido.");
      return;
    }

    let cancelado = false;
    const validar = async () => {
      try {
        const resp = await solicitarApi<RespuestaLogin>(
          "/api/auth/magic-link/verificar",
          {
            method: "POST",
            body: JSON.stringify({ token }),
          }
        );
        if (cancelado) return;
        await establecerSesionDirecta(resp);
        setEstado("EXITO");
        setMensaje("Acceso verificado. Redirigiendo al panel de MegaLaptop C.A....");
        setTimeout(() => {
          router.replace("/dashboard/tasas");
        }, 450);
      } catch (err) {
        if (cancelado) return;
        setEstado("ERROR");
        setMensaje(
          err instanceof ErrorApi
            ? err.message
            : "El enlace mágico ha expirado o ya fue utilizado."
        );
      }
    };

    void validar();
    return () => {
      cancelado = true;
    };
  }, [params, router, establecerSesionDirecta]);

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-slate-50">
      <div className="w-full max-w-md rounded-3xl bg-white border border-slate-200 shadow-xl overflow-hidden">
        <div className="h-1.5 w-full bg-[#1F3673]" />
        <div className="p-8 text-center space-y-5">
          <div className="flex justify-center">
            <LogoMarca variante="horizontal" />
          </div>

          {estado === "VALIDANDO" && (
            <div className="space-y-3 py-2">
              <div className="w-12 h-12 rounded-2xl bg-[#1F3673]/10 text-[#1F3673] mx-auto flex items-center justify-center">
                <Loader2 className="w-6 h-6 animate-spin" />
              </div>
              <h1 className="text-lg font-black text-[#152652]">
                Validando enlace mágico
              </h1>
              <p className="text-sm text-slate-600">{mensaje}</p>
            </div>
          )}

          {estado === "EXITO" && (
            <div className="space-y-3 py-2">
              <div className="w-12 h-12 rounded-2xl bg-emerald-50 text-emerald-600 mx-auto flex items-center justify-center">
                <CheckCircle2 className="w-6 h-6" />
              </div>
              <h1 className="text-lg font-black text-[#152652]">
                ¡Acceso concedido!
              </h1>
              <p className="text-sm text-slate-600">{mensaje}</p>
            </div>
          )}

          {estado === "ERROR" && (
            <div className="space-y-4 py-2">
              <div className="w-12 h-12 rounded-2xl bg-red-50 text-red-600 mx-auto flex items-center justify-center">
                <AlertCircle className="w-6 h-6" />
              </div>
              <div className="space-y-1">
                <h1 className="text-lg font-black text-[#152652]">
                  Enlace no válido o expirado
                </h1>
                <p className="text-sm text-red-700">{mensaje}</p>
              </div>
              <Link
                href="/login"
                className="inline-flex items-center justify-center gap-2 w-full py-2.5 px-4 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-sm font-bold transition-colors"
              >
                <ArrowLeft className="w-4 h-4" />
                Volver al inicio de sesión
              </Link>
            </div>
          )}

          <div className="pt-2 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
            <Sparkles className="w-3.5 h-3.5 text-[#0FA8E0]" />
            <span>Acceso seguro de un solo uso · MegaLaptop C.A.</span>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function PaginaMagicLink() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen flex items-center justify-center bg-slate-50">
          <Loader2 className="w-6 h-6 animate-spin text-[#1F3673]" />
        </div>
      }
    >
      <ContenidoMagicLink />
    </Suspense>
  );
}
