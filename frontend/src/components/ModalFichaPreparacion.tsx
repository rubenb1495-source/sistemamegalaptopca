"use client";

import React, { useEffect, useMemo, useState } from "react";
import { AlertCircle, CheckCircle2, Plus, Trash2, Wrench, X } from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import type { ArticuloCatalogo, CatalogoPaginado } from "@/tipos/dominio";

interface EquipoFicha {
  id: number;
  serial: string;
  modelo: string;
  estado: string;
  primer_costo_usd?: number;
  costo_compra_usd?: number;
  costo_flete_usd?: number;
  costo_componentes_usd?: number;
  comision_preparacion_usd?: number;
  costo_final_usd?: number;
}

interface CompSel {
  articulo_id: string;
  cantidad: number;
}

export default function ModalFichaPreparacion({
  equipo,
  alCerrar,
  alGuardarExito,
}: {
  equipo: EquipoFicha | null;
  alCerrar: () => void;
  alGuardarExito: (msg: string) => void;
}) {
  const [catalogo, setCatalogo] = useState<ArticuloCatalogo[]>([]);
  const [componentes, setComponentes] = useState<CompSel[]>([]);
  const [cargadorSelId, setCargadorSelId] = useState<string>("");
  const [tipoPrep, setTipoPrep] = useState<"ESTANDAR" | "ESPECIAL">("ESTANDAR");
  const [comisionUsd, setComisionUsd] = useState("1.00");
  const [resultado, setResultado] = useState<"LISTO" | "HOSPITAL" | "CEMENTERIO">("LISTO");
  const [nota, setNota] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!equipo) return;
    setComponentes([]);
    setCargadorSelId("");
    setTipoPrep("ESTANDAR");
    setComisionUsd("1.00");
    setResultado("LISTO");
    setNota("");
    setError(null);
    solicitarApi<CatalogoPaginado>("/api/catalogo?por_pagina=1000")
      .then((res) =>
        setCatalogo(res.elementos.filter((a) => a.tipo !== "SERVICIO" && a.tipo !== "EQUIPO"))
      )
      .catch(() => setCatalogo([]));
  }, [equipo]);

  const primerCosto = useMemo(() => {
    if (!equipo) return 0;
    if (equipo.primer_costo_usd && equipo.primer_costo_usd > 0) return equipo.primer_costo_usd;
    return (equipo.costo_compra_usd ?? 0) + (equipo.costo_flete_usd ?? 0);
  }, [equipo]);

  const cargadoresDisponibles = useMemo(
    () =>
      catalogo.filter((a) => {
        const txt = `${a.sku} ${a.descripcion} ${a.categoria || ""}`.toLowerCase();
        return txt.includes("cargador") || txt.includes("charger");
      }),
    [catalogo]
  );

  const costoCompsNuevos = useMemo(() => {
    const base = componentes.reduce((acc, c) => {
      const art = catalogo.find((a) => String(a.id) === c.articulo_id);
      return acc + (art?.costo_referencia_usd ?? 0) * c.cantidad;
    }, 0);
    if (cargadorSelId && !componentes.some((c) => c.articulo_id === cargadorSelId)) {
      const carg = catalogo.find((a) => String(a.id) === cargadorSelId);
      return base + (carg?.costo_referencia_usd ?? 0);
    }
    return base;
  }, [componentes, catalogo, cargadorSelId]);

  const costoFinalEstimado = useMemo(() => {
    const prevComp = equipo?.costo_componentes_usd ?? 0;
    const prevCom = equipo?.comision_preparacion_usd ?? 0;
    const nuevaCom = Number(comisionUsd || 0);
    return primerCosto + prevComp + costoCompsNuevos + prevCom + (Number.isFinite(nuevaCom) ? nuevaCom : 0);
  }, [equipo, primerCosto, costoCompsNuevos, comisionUsd]);

  if (!equipo) return null;

  const guardar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    try {
      const validos = componentes
        .filter((c) => c.articulo_id && c.cantidad > 0)
        .map((c) => ({ articulo_id: Number(c.articulo_id), cantidad: c.cantidad }));
      if (cargadorSelId && !validos.some((v) => String(v.articulo_id) === cargadorSelId)) {
        validos.push({ articulo_id: Number(cargadorSelId), cantidad: 1 });
      }

      const res = await solicitarApi<{
        serial: string;
        resultado: string;
        costo_final_usd?: number;
      }>("/api/taller/preparaciones", {
        method: "POST",
        body: JSON.stringify({
          equipo_id: equipo.id,
          tipo: tipoPrep,
          pago_tecnico_usd: Number(comisionUsd || 0),
          resultado,
          componentes_usados: validos,
          repuestos_faltantes: [],
          nota: nota.trim(),
        }),
      });
      alGuardarExito(
        `Serial ${res.serial} actualizado a ${res.resultado}.` +
          (res.costo_final_usd !== undefined
            ? ` Costo Final oficial: ${formatearUsd(res.costo_final_usd)}.`
            : "")
      );
      alCerrar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo guardar la preparación.");
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
      <form
        onSubmit={guardar}
        className="bg-white rounded-2xl border border-slate-200 max-w-2xl w-full shadow-xl overflow-hidden"
      >
        <div className="px-5 py-4 bg-[#152652] text-white flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Wrench className="w-5 h-5 text-[#0FA8E0]" />
            <div>
              <h3 className="text-sm font-black">
                Ficha de Preparación · {equipo.serial}
              </h3>
              <p className="text-[11px] text-sky-200">{equipo.modelo}</p>
            </div>
          </div>
          <button type="button" onClick={alCerrar} className="p-1.5 rounded-lg hover:bg-white/10 cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          {error && (
            <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-red-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {/* Resumen Costo Final en vivo */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 p-3 rounded-xl bg-slate-50 border border-slate-200">
            <div>
              <p className="text-[10px] font-bold uppercase text-slate-500">Primer Costo</p>
              <p className="text-sm font-black text-slate-900">{formatearUsd(primerCosto)}</p>
            </div>
            <div>
              <p className="text-[10px] font-bold uppercase text-slate-500">+ Componentes</p>
              <p className="text-sm font-black text-sky-800">
                {formatearUsd((equipo.costo_componentes_usd ?? 0) + costoCompsNuevos)}
              </p>
            </div>
            <div>
              <p className="text-[10px] font-bold uppercase text-slate-500">+ Comisión</p>
              <p className="text-sm font-black text-indigo-800">
                {formatearUsd((equipo.comision_preparacion_usd ?? 0) + Number(comisionUsd || 0))}
              </p>
            </div>
            <div className="p-2 rounded-lg bg-[#EEF4FB] border border-[#1F3673]/30">
              <p className="text-[10px] font-bold uppercase text-[#1F3673]">= Costo Final</p>
              <p className="text-sm font-black text-[#152652]">
                {formatearUsd(costoFinalEstimado)}
              </p>
            </div>
          </div>

          {/* Componentes agregados */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label className="font-bold text-slate-700">
                Componentes / Repuestos agregados del inventario
              </label>
              <button
                type="button"
                onClick={() =>
                  setComponentes((prev) => [
                    ...prev,
                    { articulo_id: catalogo[0] ? String(catalogo[0].id) : "", cantidad: 1 },
                  ])
                }
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#1F3673] text-white font-bold cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5" />
                Agregar Componente
              </button>
            </div>
            {/* Selector rápido de Cargador */}
            {cargadoresDisponibles.length > 0 && (
              <div className="rounded-xl border border-[#1F3673]/25 bg-[#EEF4FB]/60 p-3 space-y-1.5">
                <label className="block text-[11px] font-bold text-[#1F3673]">
                  Cargador a incluir con el equipo (descuenta stock y suma al costo)
                </label>
                <select
                  value={cargadorSelId}
                  onChange={(e) => setCargadorSelId(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-semibold"
                >
                  <option value="">Sin cargador adicional</option>
                  {cargadoresDisponibles.map((a) => (
                    <option key={a.id} value={String(a.id)}>
                      {a.sku} — {a.descripcion} (Costo: {formatearUsd(a.costo_referencia_usd)})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {componentes.map((c, idx) => (
              <div key={idx} className="flex items-center gap-2">
                <select
                  value={c.articulo_id}
                  onChange={(e) =>
                    setComponentes((prev) =>
                      prev.map((x, i) => (i === idx ? { ...x, articulo_id: e.target.value } : x))
                    )
                  }
                  className="flex-1 px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                >
                  {catalogo.map((a) => (
                    <option key={a.id} value={String(a.id)}>
                      {a.sku} — {a.descripcion} (Costo: {formatearUsd(a.costo_referencia_usd)})
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min="1"
                  value={c.cantidad}
                  onChange={(e) =>
                    setComponentes((prev) =>
                      prev.map((x, i) =>
                        i === idx ? { ...x, cantidad: Math.max(1, Number(e.target.value)) } : x
                      )
                    )
                  }
                  className="w-16 px-2 py-1.5 rounded-lg border border-slate-300 font-bold text-center"
                />
                <button
                  type="button"
                  onClick={() => setComponentes((prev) => prev.filter((_, i) => i !== idx))}
                  className="p-1.5 text-rose-600 hover:bg-rose-50 rounded-lg cursor-pointer"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-[11px] font-bold text-slate-600 mb-1">
                Tipo Preparación
              </label>
              <select
                value={tipoPrep}
                onChange={(e) => setTipoPrep(e.target.value as "ESTANDAR" | "ESPECIAL")}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-semibold"
              >
                <option value="ESTANDAR">Estándar</option>
                <option value="ESPECIAL">Especial</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 mb-1">
                Comisión Preparación (USD)
              </label>
              <input
                type="number"
                step="0.01"
                min="0"
                required
                value={comisionUsd}
                onChange={(e) => setComisionUsd(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
              />
            </div>
            <div>
              <label className="block text-[11px] font-bold text-slate-600 mb-1">
                Estado Resultante
              </label>
              <select
                value={resultado}
                onChange={(e) =>
                  setResultado(e.target.value as "LISTO" | "HOSPITAL" | "CEMENTERIO")
                }
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
              >
                <option value="LISTO">Disponible (Listo para Venta)</option>
                <option value="HOSPITAL">Hospital (Requiere Repuesto)</option>
                <option value="CEMENTERIO">Cementerio (Descarte)</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-bold text-slate-600 mb-1">
              Notas de preparación
            </label>
            <input
              type="text"
              value={nota}
              onChange={(e) => setNota(e.target.value)}
              placeholder="Ej. Instalado SSD 512GB + batería nueva, probado 100%"
              className="w-full px-3 py-2 rounded-xl border border-slate-300"
            />
          </div>
        </div>

        <div className="px-5 py-3.5 bg-slate-50 border-t border-slate-200 flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={alCerrar}
            className="px-4 py-2 rounded-xl border border-slate-300 bg-white text-xs font-bold cursor-pointer"
          >
            Cancelar
          </button>
          <button
            type="submit"
            disabled={guardando}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-emerald-700 hover:bg-emerald-800 disabled:opacity-50 text-white text-xs font-black cursor-pointer"
          >
            <CheckCircle2 className="w-4 h-4" />
            {guardando ? "Guardando..." : "Guardar Preparación y Fijar Costo Final"}
          </button>
        </div>
      </form>
    </div>
  );
}
