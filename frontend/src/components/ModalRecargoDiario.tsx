"use client";

import React, { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2, RefreshCw, X } from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";
interface TasaHoy {
  fecha: string;
  tasa_bcv: number;
  tasa_usdt: number;
  recargo_porcentaje?: number;
  recargo_confirmado?: boolean;
}

export default function ModalRecargoDiario({ esAdmin }: { esAdmin: boolean }) {
  const [tasa, setTasa] = useState<TasaHoy | null>(null);
  const [abierto, setAbierto] = useState(false);
  const [bcv, setBcv] = useState("");
  const [usdt, setUsdt] = useState("");
  const [recargo, setRecargo] = useState("10");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!esAdmin) return;
    const claveHoy = `ml_recargo_omitido_${new Date().toISOString().slice(0, 10)}`;
    if (typeof window !== "undefined" && sessionStorage.getItem(claveHoy) === "1") {
      return;
    }
    let vivo = true;
    solicitarApi<TasaHoy>("/api/tasas/hoy")
      .then((res) => {
        if (!vivo) return;
        const confirmado = (res as unknown as { recargo_confirmado?: boolean })
          .recargo_confirmado;
        if (confirmado === false) {
          setTasa(res);
          setBcv(String(res.tasa_bcv || ""));
          setUsdt(String(res.tasa_usdt || ""));
          setRecargo(String(res.recargo_porcentaje ?? 10));
          setAbierto(true);
        }
      })
      .catch(() => {});
    return () => {
      vivo = false;
    };
  }, [esAdmin]);

  if (!abierto || !tasa) return null;

  const cerrarTemporal = () => {
    const claveHoy = `ml_recargo_omitido_${new Date().toISOString().slice(0, 10)}`;
    if (typeof window !== "undefined") {
      sessionStorage.setItem(claveHoy, "1");
    }
    setAbierto(false);
  };

  const confirmar = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    try {
      await solicitarApi("/api/tasas/hoy/confirmar", {
        method: "POST",
        body: JSON.stringify({
          tasa_bcv: Number(bcv),
          tasa_usdt: Number(usdt),
          recargo_porcentaje: Number(recargo),
        }),
      });
      setAbierto(false);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo confirmar la tasa diaria."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden">
        <div className="bg-[#1F3673] text-white px-5 py-3.5 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <RefreshCw className="w-4 h-4 text-[#0FA8E0]" />
            <span className="font-black text-sm">
              Confirmar Tasa y Recargo Diario
            </span>
          </div>
          <button
            type="button"
            onClick={cerrarTemporal}
            className="text-white/80 hover:text-white cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={confirmar} className="p-5 space-y-3 text-xs">
          <div className="rounded-xl bg-amber-50 border border-amber-200 p-3 flex items-start gap-2 text-amber-900">
            <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" />
            <span>
              La tasa y el recargo de hoy (<strong>{tasa.fecha}</strong>) aún no han
              sido confirmados. Confírmalos para asegurar precios regulares exactos en el POS.
            </span>
          </div>

          {error && (
            <div className="rounded-xl bg-red-50 border border-red-200 p-2.5 text-red-700 font-semibold">
              {error}
            </div>
          )}

          <div className="grid grid-cols-3 gap-2">
            <div>
              <label className="block font-bold text-slate-600 mb-1">
                Tasa BCV (Bs)
              </label>
              <input
                type="number"
                step="0.0001"
                required
                value={bcv}
                onChange={(e) => setBcv(e.target.value)}
                className="w-full px-2.5 py-2 rounded-xl border border-slate-300 font-bold"
              />
            </div>
            <div>
              <label className="block font-bold text-slate-600 mb-1">
                Tasa USDT (Bs)
              </label>
              <input
                type="number"
                step="0.0001"
                required
                value={usdt}
                onChange={(e) => setUsdt(e.target.value)}
                className="w-full px-2.5 py-2 rounded-xl border border-slate-300 font-bold"
              />
            </div>
            <div>
              <label className="block font-bold text-slate-600 mb-1">
                Recargo (%)
              </label>
              <input
                type="number"
                step="0.1"
                required
                value={recargo}
                onChange={(e) => setRecargo(e.target.value)}
                className="w-full px-2.5 py-2 rounded-xl border border-slate-300 font-bold"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={cerrarTemporal}
              className="px-3.5 py-2 rounded-xl border border-slate-300 text-slate-700 font-bold cursor-pointer"
            >
              Recordar luego
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer disabled:opacity-50"
            >
              {guardando ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <CheckCircle2 className="w-3.5 h-3.5" />
              )}
              Confirmar Tasa Hoy
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
