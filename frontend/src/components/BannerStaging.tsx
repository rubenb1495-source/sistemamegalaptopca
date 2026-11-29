"use client";

import React, { useEffect, useState } from "react";

export default function BannerStaging() {
  const [esStaging, setEsStaging] = useState(
    () => (process.env.NEXT_PUBLIC_APP_ENV || "").trim().toLowerCase() === "staging"
  );

  useEffect(() => {
    const envVar = (process.env.NEXT_PUBLIC_APP_ENV || "").trim().toLowerCase();
    const host = (window.location.hostname || "").trim().toLowerCase();
    const detectar =
      envVar === "staging" ||
      host.includes("staging") ||
      host === "localhost" ||
      host === "127.0.0.1";
    setEsStaging(detectar);
  }, []);

  if (!esStaging) return null;

  return (
    <>
      <div
        role="status"
        aria-live="polite"
        className="fixed top-0 inset-x-0 z-[9999] h-8 bg-amber-100 border-b border-amber-300 text-amber-950 flex items-center justify-center px-3 text-[11px] sm:text-xs font-bold tracking-wide shadow-xs"
      >
        <span className="truncate">
          🧪 AMBIENTE DE PRUEBAS (STAGING) — MEGALAPTOP · Los datos registrados aquí NO afectan producción
        </span>
      </div>
      <div className="h-8 w-full shrink-0" aria-hidden="true" />
    </>
  );
}
