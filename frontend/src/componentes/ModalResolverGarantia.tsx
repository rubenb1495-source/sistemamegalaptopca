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
  ubicacion_nombre?: string | null;
}

interface ArticuloItem {
  id: number;
  sku: string;
  descripcion: string;
  nombre?: string;
  tipo?: string;
  categoria?: string;
}

interface CatalogoResp {
  elementos?: ArticuloItem[];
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
  const [cambiarCargador, setCambiarCargador] = useState(false);
  const [busquedaCargador, setBusquedaCargador] = useState("");
  const [cargadorEntregadoId, setCargadorEntregadoId] = useState("");
  const [cargadorDevueltoId, setCargadorDevueltoId] = useState("");
  const [cargadorDevueltoDanado, setCargadorDevueltoDanado] = useState(false);
  const [articuloId, setArticuloId] = useState("");
  const [busquedaItem, setBusquedaItem] = useState("");
  const [cantidad, setCantidad] = useState("1");
  const [nota, setNota] = useState("");
  const [cargandoCatalogo, setCargandoCatalogo] = useState(false);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!caso) return;
    setError(null);
    setResolucion(caso.tipo_item === "COMPONENTE" ? "CAMBIO_COMPONENTE" : "REPARADO");
    setEquipoSustitutoId("");
    setCambiarCargador(false);
    setBusquedaCargador("");
    setCargadorEntregadoId("");
    setCargadorDevueltoId("");
    setCargadorDevueltoDanado(false);
    setArticuloId("");
    setBusquedaItem("");
    setCantidad("1");
    setNota("");
    setCargandoCatalogo(true);

    Promise.all([
      solicitarApi<EquipoDisponible[]>(
        "/api/logistica/inventario/equipos?estado=LISTO&por_pagina=500"
      ).catch(() => []),
      solicitarApi<CatalogoResp | ArticuloItem[]>(
        "/api/catalogo?por_pagina=1000"
      ).catch(() => []),
    ])
      .then(([eqs, artsResp]) => {
        setEquipos(Array.isArray(eqs) ? eqs : []);
        const listaArts = Array.isArray(artsResp)
          ? artsResp
          : Array.isArray(artsResp?.elementos)
          ? artsResp.elementos
          : [];
        setArticulos(
          listaArts.filter((a) => (a.tipo || "").toUpperCase() !== "SERVICIO")
        );
      })
      .finally(() => setCargandoCatalogo(false));
  }, [caso]);

  if (!caso) return null;

  const qItem = busquedaItem.trim().toLowerCase();
  const equiposFiltrados = qItem
    ? equipos.filter(
        (eq) =>
          (eq.serial || "").toLowerCase().includes(qItem) ||
          (eq.modelo || "").toLowerCase().includes(qItem)
      )
    : equipos;
  const articulosFiltrados = qItem
    ? articulos.filter(
        (a) =>
          (a.sku || "").toLowerCase().includes(qItem) ||
          (a.descripcion || a.nombre || "").toLowerCase().includes(qItem) ||
          (a.categoria || "").toLowerCase().includes(qItem)
      )
    : articulos;

  const qCarg = busquedaCargador.trim().toLowerCase();
  const soloCargadores = articulos.filter(
    (a) =>
      (a.sku || "").toLowerCase().includes("carg") ||
      (a.descripcion || a.nombre || "").toLowerCase().includes("cargador") ||
      (a.categoria || "").toLowerCase().includes("cargador")
  );
  const cargadoresFiltrados = qCarg
    ? articulos.filter(
        (a) =>
          (a.sku || "").toLowerCase().includes(qCarg) ||
          (a.descripcion || a.nombre || "").toLowerCase().includes(qCarg)
      )
    : soloCargadores.length > 0
    ? soloCargadores
    : articulos;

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
        if (cambiarCargador) {
          if (cargadorEntregadoId) {
            payload.cargador_entregado_id = Number(cargadorEntregadoId);
          }
          if (cargadorDevueltoId) {
            payload.cargador_devuelto_id = Number(cargadorDevueltoId);
            payload.cargador_devuelto_danado = cargadorDevueltoDanado;
          }
        }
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
              <input
                type="text"
                value={busquedaItem}
                onChange={(e) => setBusquedaItem(e.target.value)}
                placeholder="Filtrar por serial o modelo..."
                className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
              />
              <select
                required
                value={equipoSustitutoId}
                onChange={(e) => setEquipoSustitutoId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">
                  {cargandoCatalogo
                    ? "Cargando equipos disponibles..."
                    : `Seleccionar equipo LISTO (${equiposFiltrados.length})...`}
                </option>
                {equiposFiltrados.map((eq) => (
                  <option key={eq.id} value={eq.id}>
                    {eq.serial} — {eq.modelo}
                  </option>
                ))}
              </select>

              <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-2.5 space-y-2">
                <label className="inline-flex items-center gap-2 text-xs font-bold text-sky-900 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={cambiarCargador}
                    onChange={(e) => setCambiarCargador(e.target.checked)}
                    className="rounded border-sky-400"
                  />
                  ¿Cambiar también el cargador?
                </label>
                {cambiarCargador && (
                  <div className="space-y-2 pt-1">
                    <input
                      type="text"
                      value={busquedaCargador}
                      onChange={(e) => setBusquedaCargador(e.target.value)}
                      placeholder="Buscar cargador por marca, punta o SKU..."
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                    />
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <div>
                        <label className="block text-[11px] font-bold text-slate-700 mb-0.5">
                          Cargador entregado (-1 stock)
                        </label>
                        <select
                          value={cargadorEntregadoId}
                          onChange={(e) => setCargadorEntregadoId(e.target.value)}
                          className="w-full px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                        >
                          <option value="">Ninguno...</option>
                          {cargadoresFiltrados.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.sku} — {c.descripcion || c.nombre}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-[11px] font-bold text-slate-700 mb-0.5">
                          Cargador devuelto (+1 stock)
                        </label>
                        <select
                          value={cargadorDevueltoId}
                          onChange={(e) => setCargadorDevueltoId(e.target.value)}
                          className="w-full px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                        >
                          <option value="">Ninguno...</option>
                          {cargadoresFiltrados.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.sku} — {c.descripcion || c.nombre}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>
                    {cargadorDevueltoId && (
                      <label className="inline-flex items-center gap-2 text-[11px] font-semibold text-amber-900 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={cargadorDevueltoDanado}
                          onChange={(e) => setCargadorDevueltoDanado(e.target.checked)}
                          className="rounded border-amber-400"
                        />
                        Cargador devuelto dañado (enviar al Almacén de Componentes Dañados)
                      </label>
                    )}
                  </div>
                )}
              </div>

              <p className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-2">
                El equipo defectuoso ingresará automáticamente al inventario en estado <strong>HOSPITAL</strong> y el costo del sustituto se contabilizará en <strong>Gasto por Garantías (6.1.03)</strong> sin generar ingresos por ventas.
              </p>
            </div>
          )}

          {(resolucion === "CAMBIO_COMPONENTE" ||
            resolucion === "REPARADO" ||
            resolucion === "MANTENIMIENTO") && (
            <div className="space-y-2">
              <input
                type="text"
                value={busquedaItem}
                onChange={(e) => setBusquedaItem(e.target.value)}
                placeholder="Buscar componente/batería por SKU o descripción (ej. batería, 01AV427, SSD)..."
                className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
              />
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
                      {cargandoCatalogo
                        ? "Cargando componentes..."
                        : resolucion === "CAMBIO_COMPONENTE"
                        ? `Seleccionar componente (${articulosFiltrados.length})...`
                        : "Ninguno"}
                    </option>
                    {articulosFiltrados.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.sku} — {a.descripcion || a.nombre}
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
