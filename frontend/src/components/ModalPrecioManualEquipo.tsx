"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, Calculator, RotateCcw, X } from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import type { EquipoInventario } from "@/tipos/logistica";

interface Props {
  equipo: EquipoInventario | null;
  onCerrar: () => void;
  onActualizado: (mensaje: string) => void;
}

export default function ModalPrecioManualEquipo({
  equipo,
  onCerrar,
  onActualizado,
}: Props) {
  const [precio, setPrecio] = useState("");
  const [motivo, setMotivo] = useState("");
  const [alcance, setAlcance] = useState<"SOLO_SERIAL" | "LOTE_MISMO_MODELO">("SOLO_SERIAL");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!equipo) return;
    setPrecio(String(equipo.precio_promo_usd ?? ""));
    setMotivo(equipo.motivo_precio_personalizado || "");
    setAlcance("SOLO_SERIAL");
    setError(null);
  }, [equipo]);

  if (!equipo) return null;

  const manejarGuardar = async (e: React.FormEvent) => {
    e.preventDefault();
    const val = Number(precio);
    if (!Number.isFinite(val) || val <= 0) {
      setError("Ingresa un precio de venta válido mayor a 0.");
      return;
    }
    if (motivo.trim().length < 3) {
      setError("El motivo del cambio manual es obligatorio (mín. 3 caracteres).");
      return;
    }
    setGuardando(true);
    setError(null);
    try {
      const res = await solicitarApi<{ mensaje: string }>(
        `/api/inventario/equipos/${encodeURIComponent(equipo.serial)}/precio-manual`,
        {
          method: "PATCH",
          body: JSON.stringify({
            precio_venta_usd: val,
            motivo: motivo.trim(),
            alcance,
          }),
        }
      );
      onActualizado(res.mensaje);
      onCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar el precio manual."
      );
    } finally {
      setGuardando(false);
    }
  };

  const manejarRestaurar = async () => {
    setGuardando(true);
    setError(null);
    try {
      const res = await solicitarApi<{ mensaje: string }>(
        `/api/inventario/equipos/${encodeURIComponent(equipo.serial)}/restaurar-precio-tabulador`,
        { method: "POST" }
      );
      onActualizado(res.mensaje);
      onCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo restaurar el precio al tabulador."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h3 className="text-lg font-black text-[#152652] flex items-center gap-2">
              <Calculator className="w-5 h-5 text-[#1F3673]" />
              Editar Precio · {equipo.serial}
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">{equipo.modelo}</p>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs flex flex-wrap justify-between gap-2">
          <span>
            Precio Tabulador:{" "}
            <strong>
              {equipo.precio_tabulador_usd != null
                ? formatearUsd(equipo.precio_tabulador_usd)
                : "Sin calcular"}
            </strong>
          </span>
          <span>
            Actual: <strong className="text-emerald-700">{formatearUsd(equipo.precio_promo_usd)}</strong>
          </span>
        </div>

        {error && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={manejarGuardar} className="space-y-3">
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Nuevo precio de venta Promo (USD) *
            </label>
            <input
              type="number"
              step="0.01"
              min="1"
              required
              value={precio}
              onChange={(e) => setPrecio(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-bold"
            />
          </div>

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Motivo del precio manual (auditoría) *
            </label>
            <input
              type="text"
              required
              minLength={3}
              value={motivo}
              onChange={(e) => setMotivo(e.target.value)}
              placeholder="Ej. Promoción especial / detalle estético / lote corporativo"
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>

          <div className="space-y-1.5">
            <span className="block text-xs font-bold text-slate-700">Alcance del cambio</span>
            <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="radio"
                name="alcance"
                checked={alcance === "SOLO_SERIAL"}
                onChange={() => setAlcance("SOLO_SERIAL")}
              />
              Solo este serial ({equipo.serial})
            </label>
            {equipo.compra_id && (
              <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="radio"
                  name="alcance"
                  checked={alcance === "LOTE_MISMO_MODELO"}
                  onChange={() => setAlcance("LOTE_MISMO_MODELO")}
                />
                Todos los equipos de este modelo en esta compra ({equipo.numero_compra || `Compra #${equipo.compra_id}`})
              </label>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
            {equipo.precio_personalizado ? (
              <button
                type="button"
                disabled={guardando}
                onClick={() => void manejarRestaurar()}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-amber-300 bg-amber-50 hover:bg-amber-100 text-amber-900 text-xs font-bold cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Restaurar al Tabulador
              </button>
            ) : (
              <span />
            )}

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onCerrar}
                className="px-3.5 py-2 rounded-xl border border-slate-300 text-xs font-semibold cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={guardando}
                className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
              >
                {guardando ? "Guardando..." : "Guardar Precio Manual"}
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
