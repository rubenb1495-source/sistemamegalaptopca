"use client";

import React, { useEffect, useState } from "react";
import { Download } from "lucide-react";

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

export default function InstaladorPwa() {
  const [evento, setEvento] = useState<BeforeInstallPromptEvent | null>(null);
  const [instalada, setInstalada] = useState(false);

  useEffect(() => {
    const manejar = (e: Event) => {
      e.preventDefault();
      setEvento(e as BeforeInstallPromptEvent);
    };
    const alInstalar = () => {
      setInstalada(true);
      setEvento(null);
    };
    window.addEventListener("beforeinstallprompt", manejar);
    window.addEventListener("appinstalled", alInstalar);
    return () => {
      window.removeEventListener("beforeinstallprompt", manejar);
      window.removeEventListener("appinstalled", alInstalar);
    };
  }, []);

  if (!evento || instalada) return null;

  const instalar = async () => {
    await evento.prompt();
    const res = await evento.userChoice;
    if (res.outcome === "accepted") {
      setEvento(null);
    }
  };

  return (
    <button
      type="button"
      onClick={() => void instalar()}
      className="inline-flex items-center gap-1.5 rounded-xl border border-[#1F3673]/30 bg-[#EDF3FA] hover:bg-sky-100 px-3 py-1.5 text-[11px] font-bold text-[#1F3673] cursor-pointer transition-colors"
    >
      <Download className="w-3.5 h-3.5" />
      Instalar App
    </button>
  );
}
