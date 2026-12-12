"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, X } from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";
import type { CasoPostventa } from "@/tipos/taller";

interface EquipoDisponible {
  id: number;
  serial: string;
  modelo: string;
  estado: string;
}

interface ArticuloItem {
  id: number;
  sku: string;
  nombre: string;
}

interface Props {
  caso: CasoPostventa | null;
  onCerrar: () => void;
  onResuelta: (mensaje: string) => void;
}

type TipoResolucion =
  | "REPARADO"
  | "MANTENIMIENTO"
  | "CAMBIO_EQUIPO"
  | "CAMBIO_COMPONENTE";

export default function ModalResolverGarantia({
  caso,
  onCerrar,
  onResuelta,
}: Props) {
  const [resolucion, setResolucion] = useState<TipoResolucion>("REPARADO");
  const [equipos, setEquipos] = useState<EquipoDisponible[]>([]);
  const [articulos, setArticulos] = useState<ArticuloItem[]>([]);
  const [equipoSustitutoId, setEquipoSustitutoId] = useState("");
  const [articuloId, setArticuloId] = useState("");
  const [cantidad, setCantidad] = useState("1");
  const [nota, setNota] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!caso) return;
    setError(null);
    setResolucion("REPARADO");
    setEquipoSustitutoId("");
    setArticuloId("");
    setCantidad("1");
    setNota("");

    Promise.all([
      solicitarApi<EquipoDisponible[]>("/api/equipos?estado=LISTO").catch(() => []),
      solicitarApi<ArticuloItem[]>("/api/articulos").catch(() => []),
    ]).then(([eqs, arts]) => {
      setEquipos(Array.isArray(eqs) ? eqs : []);
      setArticulos(Array.isArray(arts) ? arts : []);
    });
  }, [caso]);

  if (!caso) return null;

  const manejarResolver = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setGuardando(true);
    try {
      const payload: Record<string, unknown> = {
        resolucion,
        trabajo_realizado: nota.trim(),
      };
      if (resolucion === "CAMBIO_EQUIPO") {
        if (!equipoSustitutoId) {
          setError("Selecciona el equipo sustituto a entregar.");
          setGuardando(false);
          return;
        }
        payload.equipo_sustituto_id = Number(equipoSustitutoId);
      } else if (resolucion === "CAMBIO_COMPONENTE") {
        if (!articuloId) {
          setError("Selecciona el componente sustituto a entregar.");
          setGuardando(false);
          return;
        }
        payload.componente_sustituto_id = Number(articuloId);
        payload.componente_sustituto_cantidad = Math.max(1, Number(cantidad) || 1);
      } else if (articuloId) {
        payload.repuesto_articulo_id = Number(articuloId);
        payload.repuesto_cantidad = Math.max(1, Number(cantidad) || 1);
      }

      await solicitarApi(`/api/garantias/${caso.id}/resolver`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      onResuelta(`Garantía ${caso.numero_caso} resuelta (${resolucion}).`);
      onCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo resolver la garantía."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h3 className="text-lg font-black text-[#1F3673] flex items-center gap-2">
              <CheckCircle2 className="w-5 h-5" />
              Resolver Garantía · {caso.numero_caso}
            </h3>
            <p className="text-xs text-slate-500">
              {caso.descripcion_equipo}
              {caso.serial_o_codigo ? ` · Serial: ${caso.serial_o_codigo}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onCerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {error && (
          <div className="flex items-center gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={manejarResolver} className="space-y-3">
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Tipo de resolución
            </label>
            <select
              value={resolucion}
              onChange={(e) => setResolucion(e.target.value as TipoResolucion)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="REPARADO">Reparado (entrega mismo ítem)</option>
              <option value="MANTENIMIENTO">Mantenimiento (entrega mismo ítem)</option>
              <option value="CAMBIO_EQUIPO">
                Cambio de Equipo (dañado → HOSPITAL, entrega sustituto)
              </option>
              <option value="CAMBIO_COMPONENTE">
                Cambio de Componente (descuenta sustituto del stock)
              </option>
            </select>
          </div>

          {resolucion === "CAMBIO_EQUIPO" && (
            <div className="space-y-2">
              <label className="block text-xs font-bold text-slate-700">
                Equipo sustituto disponible *
              </label>
              <select
                required
                value={equipoSustitutoId}
                onChange={(e) => setEquipoSustitutoId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">Seleccionar equipo LISTO...</option>
                {equipos.map((eq) => (
                  <option key={eq.id} value={eq.id}>
                    {eq.serial} — {eq.modelo}
                  </option>
                ))}
              </select>
              <p className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2">
                El equipo defectuoso ingresará automáticamente al inventario en estado <strong>HOSPITAL</strong> y el costo del sustituto se contabilizará en <strong>Gasto por Garantías (6.1.03)</strong> sin generar ingresos por ventas.
              </p>
            </div>
          )}

          {(resolucion === "CAMBIO_COMPONENTE" ||
            resolucion === "REPARADO" ||
            resolucion === "MANTENIMIENTO") && (
            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2">
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  {resolucion === "CAMBIO_COMPONENTE"
                    ? "Componente sustituto *"
                    : "Repuesto consumido (opcional)"}
                </label>
                <select
                  required={resolucion === "CAMBIO_COMPONENTE"}
                  value={articuloId}
                  onChange={(e) => setArticuloId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">
                    {resolucion === "CAMBIO_COMPONENTE"
                      ? "Seleccionar componente..."
                      : "Ninguno"}
                  </option>
                  {articulos.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.sku} — {a.nombre}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Cantidad
                </label>
                <input
                  type="number"
                  min={1}
                  value={cantidad}
                  onChange={(e) => setCantidad(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
            </div>
          )}

          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Nota de resolución / entrega
            </label>
            <textarea
              rows={2}
              value={nota}
              onChange={(e) => setNota(e.target.value)}
              placeholder="Detalle técnico de la solución entregada..."
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onCerrar}
              className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
            >
              {guardando ? "Aplicando..." : "Confirmar resolución"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
