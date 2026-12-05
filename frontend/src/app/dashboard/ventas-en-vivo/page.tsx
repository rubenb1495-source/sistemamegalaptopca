"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Award,
  Download,
  Maximize2,
  Minimize2,
  RefreshCw,
  Target,
  TrendingUp,
  Trophy,
  Users,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  descargarPdfApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface EquipoMeta {
  id: number;
  codigo: string;
  nombre: string;
  lider_nombre: string | null;
  sucursal_nombre: string | null;
  color_hex: string;
  meta_mensual_usd: number;
  total_vendido_usd: number;
  falta_meta_usd: number;
  progreso_porcentaje: number;
  cantidad_ventas: number;
  equipos_vendidos: number;
}

interface AsesorRanking {
  asesor_id: number | null;
  nombre: string;
  equipo_id: number | null;
  cantidad_ventas: number;
  total_usd: number;
}

interface VentaReciente {
  id: number;
  numero_venta: string;
  fecha: string;
  hora: string;
  sucursal: string;
  asesor: string;
  cliente: string;
  total_usd: number;
  items_count: number;
  origen_venta: string;
  es_cashea: boolean;
}

interface DashboardVivoResp {
  fecha_hoy: string;
  fecha_inicio: string;
  fecha_fin: string;
  meta_global_usd: number;
  total_global_usd: number;
  falta_meta_global_usd: number;
  progreso_global_porcentaje: number;
  cantidad_ventas_periodo: number;
  ventas_hoy_count: number;
  ventas_hoy_usd: number;
  equipos_vendidos_hoy: number;
  equipos: EquipoMeta[];
  ranking_asesores: AsesorRanking[];
  ultimas_ventas: VentaReciente[];
}

export default function PaginaVentasEnVivo() {
  const { usuario } = usarSesion();
  const [datos, setDatos] = useState<DashboardVivoResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [modoTv, setModoTv] = useState(false);
  const [descargandoExcel, setDescargandoExcel] = useState(false);
  const [ultimaActualizacion, setUltimaActualizacion] = useState<string>("");

  const rolesPermitidosVivo = ["DIRECCION", "ADMINISTRACION", "DIRECTOR", "LIDER_VENTAS", "LIDER"];
  const permitidoVivo = !usuario || rolesPermitidosVivo.includes(usuario.rol);

  const cargar = useCallback(async () => {
    if (!permitidoVivo) {
      setCargando(false);
      return;
    }
    try {
      const resp = await solicitarApi<DashboardVivoResp>(
        "/api/ventas/dashboard-vivo"
      );
      setDatos(resp);
      setError(null);
      setUltimaActualizacion(
        new Date().toLocaleTimeString("es-VE", {
          hour: "2-digit",
          minute: "2-digit",
          second: "2-digit",
        })
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el tablero de Ventas en Vivo."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargar();
    const id = setInterval(() => {
      void cargar();
    }, 30000);
    return () => clearInterval(id);
  }, [cargar]);

  usarAutoRefresco(cargar);

  const exportarExcel = async () => {
    setDescargandoExcel(true);
    try {
      await descargarPdfApi(
        "/api/ventas/reporte-excel",
        `MegaLaptop_Ventas_${datos?.fecha_hoy || "mes"}.xlsx`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo descargar el reporte Excel."
      );
    } finally {
      setDescargandoExcel(false);
    }
  };

  if (!permitidoVivo) {
    return (
      <div className="p-6 max-w-xl mx-auto">
        <div className="rounded-2xl border border-red-200 bg-red-50 p-5 text-sm font-semibold text-red-700">
          No tienes permisos para acceder a Ventas en Vivo (solo Dirección, Administración y Líder de Ventas).
        </div>
      </div>
    );
  }

  return (
    <div
      className={
        modoTv
          ? "fixed inset-0 z-50 bg-[#0B1633] text-white overflow-y-auto p-6 space-y-6"
          : "space-y-6"
      }
    >
      {/* Cabecera */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1
            className={`text-2xl font-black flex items-center gap-2 ${
              modoTv ? "text-white" : "text-[#1F3673]"
            }`}
          >
            <Activity className="w-6 h-6 text-[#0FA8E0] animate-pulse" />
            Ventas en Vivo · MegaLaptop C.A.
          </h1>
          <p
            className={`text-xs ${
              modoTv ? "text-sky-200" : "text-slate-500"
            }`}
          >
            Actualización automática cada 30 s{" "}
            {ultimaActualizacion ? `· Última sync: ${ultimaActualizacion}` : ""}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void cargar()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-bold cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Actualizar
          </button>
          <button
            type="button"
            onClick={() => void exportarExcel()}
            disabled={descargandoExcel}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
          >
            <Download className="w-3.5 h-3.5" />
            {descargandoExcel ? "Generando..." : "Exportar Excel (.xlsx)"}
          </button>
          <button
            type="button"
            onClick={() => setModoTv((prev) => !prev)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer border border-[#0FA8E0]/40"
          >
            {modoTv ? (
              <>
                <Minimize2 className="w-3.5 h-3.5" /> Salir Modo TV
              </>
            ) : (
              <>
                <Maximize2 className="w-3.5 h-3.5" /> Modo TV
              </>
            )}
          </button>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm">
          {error}
        </div>
      )}

      {cargando || !datos ? (
        <div className="p-10 rounded-2xl bg-white/10 border border-slate-200/30 text-center text-sm">
          Cargando tablero en vivo...
        </div>
      ) : (
        <>
          {/* Barra de Meta Global */}
          <div
            className={`rounded-2xl p-6 border ${
              modoTv
                ? "bg-[#152652] border-[#0FA8E0]/40"
                : "bg-gradient-to-r from-[#1F3673] to-[#152652] text-white border-[#1F3673]"
            }`}
          >
            <div className="flex flex-wrap items-end justify-between gap-4 mb-3">
              <div>
                <p className="text-xs font-bold uppercase tracking-wider text-sky-300 flex items-center gap-1.5">
                  <Target className="w-4 h-4" /> Meta Global Mensual
                </p>
                <p className="text-3xl sm:text-4xl font-black mt-1">
                  {formatearUsd(datos.total_global_usd)}{" "}
                  <span className="text-base font-semibold text-sky-200">
                    / {formatearUsd(datos.meta_global_usd)}
                  </span>
                </p>
              </div>
              <div className="text-right">
                <span className="text-3xl font-black text-[#0FA8E0]">
                  {datos.progreso_global_porcentaje.toFixed(1)}%
                </span>
                <p className="text-xs text-sky-200">
                  Faltan {formatearUsd(datos.falta_meta_global_usd)}
                </p>
              </div>
            </div>
            <div className="w-full h-4 rounded-full bg-white/15 overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-[#0FA8E0] to-emerald-400 transition-all duration-700"
                style={{
                  width: `${Math.min(100, Math.max(0, datos.progreso_global_porcentaje))}%`,
                }}
              />
            </div>

            <div className="grid grid-cols-3 gap-4 mt-5 pt-4 border-t border-white/15 text-center">
              <div>
                <p className="text-[11px] uppercase text-sky-200">Ventas Hoy</p>
                <p className="text-xl font-black">
                  {formatearUsd(datos.ventas_hoy_usd)}
                </p>
                <p className="text-[11px] text-sky-300">
                  {datos.ventas_hoy_count} nota(s)
                </p>
              </div>
              <div>
                <p className="text-[11px] uppercase text-sky-200">Equipos Hoy</p>
                <p className="text-xl font-black">{datos.equipos_vendidos_hoy}</p>
                <p className="text-[11px] text-sky-300">unidades entregadas</p>
              </div>
              <div>
                <p className="text-[11px] uppercase text-sky-200">
                  Notas del Mes
                </p>
                <p className="text-xl font-black">
                  {datos.cantidad_ventas_periodo}
                </p>
                <p className="text-[11px] text-sky-300">
                  {datos.fecha_inicio} → {datos.fecha_fin}
                </p>
              </div>
            </div>
          </div>

          {/* Duelo de los 2 Equipos */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {datos.equipos.map((eq) => (
              <div
                key={eq.id}
                className={`rounded-2xl p-5 border space-y-3 ${
                  modoTv
                    ? "bg-[#152652]/80 border-sky-400/30 text-white"
                    : "bg-white border-slate-200 text-slate-900"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div>
                    <p className="text-xs font-bold uppercase text-[#0FA8E0] flex items-center gap-1.5">
                      <Users className="w-3.5 h-3.5" /> {eq.codigo}
                    </p>
                    <h2 className="text-lg font-black">{eq.nombre}</h2>
                  </div>
                  <span className="text-2xl font-black text-[#0FA8E0]">
                    {eq.progreso_porcentaje.toFixed(1)}%
                  </span>
                </div>
                <div className="w-full h-3 rounded-full bg-slate-200/30 overflow-hidden">
                  <div
                    className="h-full rounded-full transition-all duration-700"
                    style={{
                      width: `${Math.min(100, Math.max(0, eq.progreso_porcentaje))}%`,
                      backgroundColor: eq.color_hex || "#0FA8E0",
                    }}
                  />
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span>
                    Vendido:{" "}
                    <strong>{formatearUsd(eq.total_vendido_usd)}</strong>
                  </span>
                  <span>
                    Meta: <strong>{formatearUsd(eq.meta_mensual_usd)}</strong>
                  </span>
                </div>
                <div className="flex items-center justify-between text-[11px] opacity-80">
                  <span>{eq.cantidad_ventas} venta(s)</span>
                  <span>{eq.equipos_vendidos} equipo(s)</span>
                  <span>Falta: {formatearUsd(eq.falta_meta_usd)}</span>
                </div>
              </div>
            ))}
          </div>

          {/* Ranking y Feed en Vivo */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div
              className={`rounded-2xl p-5 border ${
                modoTv
                  ? "bg-[#152652]/80 border-sky-400/30 text-white"
                  : "bg-white border-slate-200 text-slate-900"
              }`}
            >
              <h3 className="font-black text-sm flex items-center gap-2 mb-3">
                <Trophy className="w-4 h-4 text-amber-500" />
                Ranking de Asesores (Mes)
              </h3>
              {datos.ranking_asesores.length === 0 ? (
                <p className="text-xs opacity-70">Sin ventas en el mes aún.</p>
              ) : (
                <div className="space-y-2">
                  {datos.ranking_asesores.slice(0, 8).map((r, i) => (
                    <div
                      key={`${r.nombre}-${i}`}
                      className="flex items-center justify-between p-2.5 rounded-xl bg-slate-500/10 text-xs"
                    >
                      <div className="flex items-center gap-2">
                        <span className="w-5 h-5 rounded-full bg-[#0FA8E0] text-white font-black flex items-center justify-center text-[10px]">
                          {i + 1}
                        </span>
                        <span className="font-bold">{r.nombre}</span>
                      </div>
                      <div className="text-right">
                        <p className="font-black">{formatearUsd(r.total_usd)}</p>
                        <p className="text-[10px] opacity-70">
                          {r.cantidad_ventas} ventas
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div
              className={`lg:col-span-2 rounded-2xl p-5 border ${
                modoTv
                  ? "bg-[#152652]/80 border-sky-400/30 text-white"
                  : "bg-white border-slate-200 text-slate-900"
              }`}
            >
              <h3 className="font-black text-sm flex items-center gap-2 mb-3">
                <TrendingUp className="w-4 h-4 text-emerald-500" />
                Últimas Ventas Registradas
              </h3>
              {datos.ultimas_ventas.length === 0 ? (
                <p className="text-xs opacity-70">
                  Aún no hay ventas registradas en este mes.
                </p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="border-b border-slate-500/20 text-[11px] uppercase opacity-70">
                      <tr>
                        <th className="py-2 pr-3">Nota</th>
                        <th className="py-2 pr-3">Sede</th>
                        <th className="py-2 pr-3">Asesor</th>
                        <th className="py-2 pr-3">Origen</th>
                        <th className="py-2 text-right">Total USD</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-500/15">
                      {datos.ultimas_ventas.map((v) => (
                        <tr key={v.id}>
                          <td className="py-2 pr-3 font-mono font-bold">
                            {v.numero_venta}
                            {v.es_cashea && (
                              <span className="ml-1.5 px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-600 text-[10px]">
                                Cashea
                              </span>
                            )}
                          </td>
                          <td className="py-2 pr-3">{v.sucursal}</td>
                          <td className="py-2 pr-3">{v.asesor}</td>
                          <td className="py-2 pr-3">
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-600 font-bold text-[10px]">
                              <Award className="w-3 h-3" /> {v.origen_venta}
                            </span>
                          </td>
                          <td className="py-2 text-right font-black">
                            {formatearUsd(v.total_usd)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
