"use client";

import React from "react";
import { Laptop } from "lucide-react";
import { MARCA_MEGALAPTOP } from "@/config/brand";

interface LogoMarcaProps {
  variante?: "horizontal" | "vertical" | "isotipo";
  tema?: "oscuro" | "claro" | "mono-blanco";
  tamano?: "sm" | "md" | "lg";
  className?: string;
}

/**
 * Componente de identidad visual de MegaLaptop C.A.
 * Muestra un imagotipo tipográfico limpio hasta que se inyecten los PNG oficiales
 * en /public/brand/ y se active `MARCA_MEGALAPTOP.usarImagenLogo = true`.
 */
export default function LogoMarca({
  variante = "horizontal",
  tema = "claro",
  tamano = "md",
  className = "",
}: LogoMarcaProps) {
  const esOscuro = tema === "oscuro" || tema === "mono-blanco";

  if (MARCA_MEGALAPTOP.usarImagenLogo) {
    if (variante === "isotipo") {
      const dim = tamano === "sm" ? 28 : tamano === "lg" ? 56 : 36;
      return (
        <div className={`inline-flex items-center justify-center p-1 select-none ${className}`}>
          <img
            src={MARCA_MEGALAPTOP.rutasBrand.isotipo}
            alt={MARCA_MEGALAPTOP.nombreComercial}
            width={dim}
            height={dim}
            className="object-contain shrink-0"
            style={{ width: dim, height: dim }}
          />
        </div>
      );
    }

    const rutaHorizontal =
      tema === "claro"
        ? MARCA_MEGALAPTOP.rutasBrand.logo
        : MARCA_MEGALAPTOP.rutasBrand.logoBlanco;

    const altura =
      variante === "vertical"
        ? tamano === "lg"
          ? 56
          : tamano === "sm"
          ? 30
          : 42
        : tamano === "lg"
        ? 54
        : tamano === "sm"
        ? 30
        : 38;

    return (
      <div className={`inline-flex items-center py-1 px-0.5 select-none ${className}`}>
        <img
          src={rutaHorizontal}
          alt={MARCA_MEGALAPTOP.nombreComercial}
          className="object-contain w-auto max-w-full"
          style={{ height: altura }}
        />
      </div>
    );
  }

  const badgeDim = tamano === "sm" ? "w-8 h-8" : tamano === "lg" ? "w-12 h-12" : "w-9 h-9";
  const iconDim = tamano === "sm" ? "w-4 h-4" : tamano === "lg" ? "w-6 h-6" : "w-5 h-5";

  if (variante === "isotipo") {
    return (
      <div
        className={`inline-flex items-center justify-center rounded-xl select-none shrink-0 ${badgeDim} ${
          esOscuro ? "bg-white/15 text-white" : "bg-brand-primary text-white"
        } ${className}`}
        title={MARCA_MEGALAPTOP.nombreComercial}
      >
        <Laptop className={iconDim} />
      </div>
    );
  }

  const textSize = tamano === "sm" ? "text-base" : tamano === "lg" ? "text-2xl" : "text-lg";

  return (
    <div className={`inline-flex items-center gap-2.5 py-1 px-0.5 select-none ${className}`}>
      <span
        className={`inline-flex items-center justify-center rounded-xl shrink-0 ${badgeDim} ${
          esOscuro ? "bg-white/15 text-white" : "bg-brand-primary text-white"
        }`}
      >
        <Laptop className={iconDim} />
      </span>
      <div className="flex flex-col leading-none text-left">
        <span
          className={`font-black tracking-tight ${textSize} ${
            esOscuro ? "text-white" : "text-brand-primary"
          }`}
        >
          MegaLaptop
        </span>
        <span
          className={`text-[10px] font-semibold uppercase tracking-[0.18em] mt-0.5 ${
            esOscuro ? "text-white/70" : "text-slate-500"
          }`}
        >
          C.A.
        </span>
      </div>
    </div>
  );
}
