"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowDownLeft,
  ArrowUpRight,
  BookOpen,
  Eye,
  Loader2,
  RefreshCw,
  Search,
  Trash2,
  Wallet,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import { usarAutoRefresco } from "@/lib/autoSync";

interface SaldoCuentaItem {
  id: number;
  nombre: string;
  moneda: string;
  tipo_instrumento: string;
  sucursal_id: number | null;
  saldo_moneda_origen: number;
  saldo_usd: number;
  cantidad_movimientos: number;
}

interface MovimientoLibroItem {
  id: number;
  fecha: string;
  tipo_movimiento: "INGRESO" | "EGRESO" | string;
  tipo_documento: string;
  instrumento_id: number;
  instrumento: string;
  moneda: string;
  monto_moneda_origen: number;
  monto_firmado: number;
  usd_nominal: number;
  usd_real: number;
  usd_firmado: number;
  tasa_bcv_dia: number;
  tasa_usdt_dia: number;
  referencia: string;
  nota: string;
  tercero_nombre: string;
  venta_id: number | null;
  numero_venta: string | null;
  asesor: string;
  sucursal: string;
  categoria_gasto: string;
  estado_verificacion: string;
  conciliado: boolean;
  verificado_por: string;
}

interface LibroResp {
  saldos_cuentas: SaldoCuentaItem[];
  movimientos: MovimientoLibroItem[];
  resumen: {
    total_registros: number;
    mostrados: number;
    cantidad_entradas: number;
    cantidad_salidas: number;
    total_entradas_usd: number;
    total_salidas_usd: number;
    neto_usd: number;
    total_entradas_bs: number;
    total_salidas_bs: number;
    neto_bs: number;
  };
}

export default function PanelLibroBancosCajas() {
  const { usuario } = usarSesion();
  const esDireccion = (usuario?.rol || "").toUpperCase() === "DIRECCION";

  const [datos, setDatos] = useState<LibroResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [instrumentoId, setInstrumentoId] = useState<string>("");
  const [tipoMovimiento, setTipoMovimiento] = useState<string>("");
  const [tipoDocumento, setTipoDocumento] = useState<string>("");
  const [fechaDesde, setFechaDesde] = useState<string>("");
  const [fechaHasta, setFechaHasta] = useState<string>("");
  const [busqueda, setBusqueda] = useState<string>("");
  const [detalleMovimiento, setDetalleMovimiento] =
    useState<MovimientoLibroItem | null>(null);

  const cargarLibro = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const qs = new URLSearchParams();
      if (instrumentoId) qs.set("instrumento_id", instrumentoId);
      if (tipoMovimiento) qs.set("tipo_movimiento", tipoMovimiento);
      if (tipoDocumento) qs.set("tipo_documento", tipoDocumento);
      if (fechaDesde) qs.set("fecha_desde", fechaDesde);
      if (fechaHasta) qs.set("fecha_hasta", fechaHasta);
      if (busqueda.trim()) qs.set("busqueda", busqueda.trim());
      const sufijo = qs.toString() ? `?${qs.toString()}` : "";
      const resp = await solicitarApi<LibroResp>(
        `/api/finanzas/tesoreria/libro-movimientos${sufijo}`
      );
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el libro detallado de bancos y cajas."
      );
    } finally {
      setCargando(false);
    }
  }, [instrumentoId, tipoMovimiento, tipoDocumento, fechaDesde, fechaHasta, busqueda]);

  useEffect(() => {
    const t = setTimeout(() => {
      void cargarLibro();
    }, 150);
    return () => clearTimeout(t);
  }, [cargarLibro]);

  usarAutoRefresco(() => {
    void cargarLibro();
  });

  const anularMovimiento = async (mov: MovimientoLibroItem) => {
    if (!esDireccion) return;
    const motivo = window.prompt(
      `Motivo para anular el movimiento #${mov.id} (${mov.instrumento} · ${formatearUsd(mov.usd_real)}):`,
      "Corrección administrativa"
    );
    if (motivo === null) return;
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/finanzas/tesoreria/movimientos/${mov.id}`, {
        method: "DELETE",
        body: JSON.stringify({ motivo: motivo.trim() || "Anulado por Dirección" }),
      });
      setDetalleMovimiento(null);
      setExito(`Movimiento #${mov.id} anulado correctamente.`);
      await cargarLibro();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo anular el movimiento."
      );
    }
  };

  const limpiarFiltros = () => {
    setInstrumentoId("");
    setTipoMovimiento("");
    setTipoDocumento("");
    setFechaDesde("");
    setFechaHasta("");
    setBusqueda("");
  };

  const formatearOrigen = (moneda: string, monto: number) =>
    moneda === "BS" ? formatearBs(monto) : `${formatearUsd(monto)} ${moneda}`;

  return (
    <div className="space-y-5">
      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          {error}
        </div>
      )}
      {exito && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-800">
          {exito}
        </div>
      )}

      {/* Saldos actuales por Banco / Caja (click para filtrar) */}
      {datos && datos.saldos_cuentas.length > 0 && (
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-black uppercase tracking-wider text-[#152652] flex items-center gap-1.5">
              <Wallet className="w-4 h-4 text-[#1F3673]" />
              Saldos Actuales por Banco y Caja (haz clic para filtrar)
            </h2>
            {instrumentoId && (
              <button
                type="button"
                onClick={() => setInstrumentoId("")}
                className="text-xs font-bold text-[#1F3673] hover:underline cursor-pointer"
              >
                Ver todas las cuentas
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {datos.saldos_cuentas.map((c) => {
              const activa = instrumentoId === String(c.id);
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => setInstrumentoId(activa ? "" : String(c.id))}
                  className={`text-left rounded-2xl border p-3.5 transition-all cursor-pointer ${
                    activa
                      ? "border-[#1F3673] bg-[#EDF3FA] ring-2 ring-[#1F3673]/20"
                      : "border-slate-200 bg-white hover:border-[#1F3673]/40 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-bold text-[#152652] truncate">
                      {c.nombre}
                    </span>
                    <span className="px-2 py-0.5 rounded-full text-[10px] font-black bg-slate-100 text-slate-700">
                      {c.moneda}
                    </span>
                  </div>
                  <p
                    className={`mt-1.5 text-lg font-black tabular-nums ${
                      c.saldo_moneda_origen < 0 ? "text-red-700" : "text-[#1F3673]"
                    }`}
                  >
                    {formatearOrigen(c.moneda, c.saldo_moneda_origen)}
                  </p>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500 tabular-nums">
                    <span>Eq: {formatearUsd(c.saldo_usd)}</span>
                    <span>{c.cantidad_movimientos} mov.</span>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* Buscador y Filtros */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-6 gap-2.5">
          <div className="md:col-span-2 relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar cliente, proveedor, nota, ref., monto..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs"
            />
          </div>
          <select
            value={instrumentoId}
            onChange={(e) => setInstrumentoId(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-slate-700"
          >
            <option value="">Todas las cuentas</option>
            {(datos?.saldos_cuentas || []).map((c) => (
              <option key={c.id} value={String(c.id)}>
                {c.nombre} ({c.moneda})
              </option>
            ))}
          </select>
          <select
            value={tipoMovimiento}
            onChange={(e) => setTipoMovimiento(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-slate-700"
          >
            <option value="">Entradas y Salidas</option>
            <option value="INGRESO">Solo Entradas (Ingresos)</option>
            <option value="EGRESO">Solo Salidas (Egresos)</option>
          </select>
          <input
            type="date"
            value={fechaDesde}
            onChange={(e) => setFechaDesde(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 text-xs"
            aria-label="Fecha desde"
          />
          <input
            type="date"
            value={fechaHasta}
            onChange={(e) => setFechaHasta(e.target.value)}
            className="px-3 py-2 rounded-xl border border-slate-300 text-xs"
            aria-label="Fecha hasta"
          />
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select
              value={tipoDocumento}
              onChange={(e) => setTipoDocumento(e.target.value)}
              className="px-3 py-1.5 rounded-xl border border-slate-300 bg-white text-xs font-semibold text-slate-700"
            >
              <option value="">Todos los documentos</option>
              <option value="VENTA">VENTA</option>
              <option value="GASTO">GASTO</option>
              <option value="ABONO_CXC">ABONO_CXC</option>
              <option value="TRASLADO_CAJA_ADMIN">TRASLADO_CAJA_ADMIN</option>
              <option value="TESORERIA">TESORERIA</option>
              <option value="COMISION">COMISION</option>
              <option value="NOMINA">NOMINA</option>
              <option value="APERTURA">APERTURA</option>
            </select>
            {(instrumentoId || tipoMovimiento || tipoDocumento || fechaDesde || fechaHasta || busqueda) && (
              <button
                type="button"
                onClick={limpiarFiltros}
                className="px-3 py-1.5 rounded-xl border border-slate-200 hover:bg-slate-50 text-slate-600 text-xs font-bold cursor-pointer"
              >
                Limpiar filtros
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={() => void cargarLibro()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-bold text-slate-700 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${cargando ? "animate-spin" : ""}`} />
            Actualizar
          </button>
        </div>

        {/* KPIs del filtro activo */}
        {datos && (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 pt-2 border-t border-slate-100 tabular-nums">
            <div className="rounded-xl bg-emerald-50/70 border border-emerald-200 p-3">
              <p className="text-[10px] font-bold uppercase text-emerald-700">
                Entradas ({datos.resumen.cantidad_entradas})
              </p>
              <p className="text-lg font-black text-emerald-800">
                +{formatearUsd(datos.resumen.total_entradas_usd)}
              </p>
              {datos.resumen.total_entradas_bs > 0 && (
                <p className="text-[11px] text-emerald-700">
                  {formatearBs(datos.resumen.total_entradas_bs)}
                </p>
              )}
            </div>
            <div className="rounded-xl bg-red-50/70 border border-red-200 p-3">
              <p className="text-[10px] font-bold uppercase text-red-700">
                Salidas ({datos.resumen.cantidad_salidas})
              </p>
              <p className="text-lg font-black text-red-800">
                -{formatearUsd(datos.resumen.total_salidas_usd)}
              </p>
              {datos.resumen.total_salidas_bs > 0 && (
                <p className="text-[11px] text-red-700">
                  {formatearBs(datos.resumen.total_salidas_bs)}
                </p>
              )}
            </div>
            <div className="rounded-xl bg-[#EDF3FA] border border-[#1F3673]/20 p-3">
              <p className="text-[10px] font-bold uppercase text-[#1F3673]">
                Flujo Neto del Filtro
              </p>
              <p
                className={`text-lg font-black ${
                  datos.resumen.neto_usd >= 0 ? "text-[#152652]" : "text-red-700"
                }`}
              >
                {datos.resumen.neto_usd >= 0 ? "+" : ""}
                {formatearUsd(datos.resumen.neto_usd)}
              </p>
            </div>
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-3">
              <p className="text-[10px] font-bold uppercase text-slate-500">
                Movimientos Mostrados
              </p>
              <p className="text-lg font-black text-[#152652]">
                {datos.resumen.mostrados} / {datos.resumen.total_registros}
              </p>
            </div>
          </div>
        )}
      </div>

      {/* Tabla detallada de Entradas y Salidas */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-xs">
        <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
          <span className="text-xs font-black uppercase text-[#152652] flex items-center gap-1.5">
            <BookOpen className="w-4 h-4 text-[#1F3673]" />
            Libro Detallado de Bancos y Cajas
          </span>
          <span className="text-[11px] text-slate-500">
            Haz clic en cualquier fila para ver el detalle completo
          </span>
        </div>

        {cargando ? (
          <div className="flex items-center justify-center gap-2 py-16 text-xs text-slate-500">
            <Loader2 className="w-4 h-4 animate-spin text-[#1F3673]" />
            Cargando movimientos...
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left tabular-nums">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px] border-b border-slate-200">
                <tr>
                  <th className="px-3 py-2.5">Fecha</th>
                  <th className="px-3 py-2.5">Cuenta / Banco</th>
                  <th className="px-3 py-2.5">Tipo</th>
                  <th className="px-3 py-2.5">Documento / Venta</th>
                  <th className="px-3 py-2.5">Tercero / Concepto</th>
                  <th className="px-3 py-2.5">Referencia</th>
                  <th className="px-3 py-2.5 text-right">Monto Origen</th>
                  <th className="px-3 py-2.5 text-right">Monto USD</th>
                  <th className="px-3 py-2.5 text-center">Conc.</th>
                  <th className="px-3 py-2.5 text-right">Ver</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {!datos || datos.movimientos.length === 0 ? (
                  <tr>
                    <td colSpan={10} className="px-4 py-8 text-center text-slate-400">
                      No se encontraron movimientos con los filtros actuales.
                    </td>
                  </tr>
                ) : (
                  datos.movimientos.map((m) => {
                    const esEntrada = m.tipo_movimiento === "INGRESO";
                    return (
                      <tr
                        key={m.id}
                        onClick={() => setDetalleMovimiento(m)}
                        className="hover:bg-[#EDF3FA]/40 cursor-pointer transition-colors"
                      >
                        <td className="px-3 py-2 font-mono text-slate-600 whitespace-nowrap">
                          {m.fecha}
                        </td>
                        <td className="px-3 py-2 font-bold text-[#152652]">
                          {m.instrumento}
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              esEntrada
                                ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                                : "bg-red-50 text-red-700 border border-red-200"
                            }`}
                          >
                            {esEntrada ? (
                              <ArrowDownLeft className="w-3 h-3" />
                            ) : (
                              <ArrowUpRight className="w-3 h-3" />
                            )}
                            {esEntrada ? "ENTRADA" : "SALIDA"}
                          </span>
                        </td>
                        <td className="px-3 py-2">
                          <span className="font-semibold text-slate-700">
                            {m.tipo_documento}
                          </span>
                          {m.numero_venta && (
                            <span className="block text-[10px] font-mono text-[#1F3673] font-bold">
                              {m.numero_venta}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-2 max-w-[240px]">
                          <p className="font-semibold text-[#152652] truncate">
                            {m.tercero_nombre || m.categoria_gasto || "—"}
                          </p>
                          {m.nota && (
                            <p className="text-[10px] text-slate-500 truncate">{m.nota}</p>
                          )}
                        </td>
                        <td className="px-3 py-2 font-mono text-[11px] text-slate-600">
                          {m.referencia || "—"}
                        </td>
                        <td
                          className={`px-3 py-2 text-right font-bold whitespace-nowrap ${
                            esEntrada ? "text-emerald-700" : "text-red-700"
                          }`}
                        >
                          {esEntrada ? "+" : "-"}
                          {formatearOrigen(m.moneda, m.monto_moneda_origen)}
                        </td>
                        <td
                          className={`px-3 py-2 text-right font-black whitespace-nowrap ${
                            esEntrada ? "text-emerald-800" : "text-red-800"
                          }`}
                        >
                          {esEntrada ? "+" : "-"}
                          {formatearUsd(m.usd_real)}
                        </td>
                        <td className="px-3 py-2 text-center">
                          <span
                            className={`inline-block w-2.5 h-2.5 rounded-full ${
                              m.conciliado ? "bg-emerald-500" : "bg-amber-400"
                            }`}
                            title={m.conciliado ? "Conciliado" : "Pendiente"}
                          />
                        </td>
                        <td className="px-3 py-2 text-right">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setDetalleMovimiento(m);
                            }}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-[#1F3673] text-[10px] font-bold cursor-pointer"
                          >
                            <Eye className="w-3 h-3" />
                            Detalle
                          </button>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modal de Detalle Completo del Movimiento */}
      {detalleMovimiento && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-[2px] flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 max-h-[90vh] overflow-y-auto border border-slate-200">
            <div className="flex items-start justify-between gap-3 border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-lg font-black text-[#152652]">
                  Detalle de Movimiento #{detalleMovimiento.id}
                </h3>
                <p className="text-xs text-slate-500">
                  {detalleMovimiento.instrumento} · {detalleMovimiento.fecha} ·{" "}
                  {detalleMovimiento.tipo_documento}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setDetalleMovimiento(null)}
                className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 cursor-pointer"
                aria-label="Cerrar"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Monto Origen ({detalleMovimiento.moneda})
                </p>
                <p
                  className={`text-base font-black tabular-nums mt-0.5 ${
                    detalleMovimiento.tipo_movimiento === "INGRESO"
                      ? "text-emerald-700"
                      : "text-red-700"
                  }`}
                >
                  {detalleMovimiento.tipo_movimiento === "INGRESO" ? "+" : "-"}
                  {formatearOrigen(
                    detalleMovimiento.moneda,
                    detalleMovimiento.monto_moneda_origen
                  )}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Equivalente USD Real
                </p>
                <p className="text-base font-black text-[#152652] tabular-nums mt-0.5">
                  {formatearUsd(detalleMovimiento.usd_real)}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Cliente / Proveedor
                </p>
                <p className="font-bold text-[#152652] mt-0.5">
                  {detalleMovimiento.tercero_nombre || "—"}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  N° Venta / Asesor / Sede
                </p>
                <p className="font-bold text-[#152652] mt-0.5">
                  {detalleMovimiento.numero_venta || "—"}
                  {detalleMovimiento.asesor ? ` · ${detalleMovimiento.asesor}` : ""}
                  {detalleMovimiento.sucursal ? ` (${detalleMovimiento.sucursal})` : ""}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Categoría
                </p>
                <p className="font-bold text-[#152652] mt-0.5">
                  {detalleMovimiento.categoria_gasto || "—"}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Referencia
                </p>
                <p className="font-bold text-[#152652] font-mono mt-0.5 break-all">
                  {detalleMovimiento.referencia || "—"}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Tasas del Día (BCV / USDT)
                </p>
                <p className="font-bold text-[#152652] tabular-nums mt-0.5">
                  BCV:{" "}
                  {detalleMovimiento.tasa_bcv_dia > 0
                    ? detalleMovimiento.tasa_bcv_dia.toFixed(2)
                    : "—"}{" "}
                  · USDT:{" "}
                  {detalleMovimiento.tasa_usdt_dia > 0
                    ? detalleMovimiento.tasa_usdt_dia.toFixed(2)
                    : "—"}
                </p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-[10px] font-bold uppercase text-slate-500">
                  Conciliación y Verificación
                </p>
                <p className="mt-0.5 flex flex-wrap items-center gap-1.5">
                  <span
                    className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold ${
                      detalleMovimiento.conciliado
                        ? "bg-emerald-50 text-emerald-700 border border-emerald-200"
                        : "bg-amber-50 text-amber-700 border border-amber-200"
                    }`}
                  >
                    {detalleMovimiento.conciliado ? "Conciliado" : "Pendiente"}
                  </span>
                  <span className="text-slate-600 font-semibold">
                    {detalleMovimiento.estado_verificacion || "—"}
                    {detalleMovimiento.verificado_por
                      ? ` · ${detalleMovimiento.verificado_por}`
                      : ""}
                  </span>
                </p>
              </div>
            </div>

            <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5">
              <p className="text-[10px] font-bold uppercase text-slate-500 mb-1">
                Nota / Concepto Completo
              </p>
              <p className="text-sm text-[#152652] whitespace-pre-wrap break-words">
                {detalleMovimiento.nota || "Sin nota registrada."}
              </p>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
              <div>
                {esDireccion &&
                  !detalleMovimiento.venta_id &&
                  detalleMovimiento.tipo_documento !== "VENTA" && (
                    <button
                      type="button"
                      onClick={() => void anularMovimiento(detalleMovimiento)}
                      className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-red-200 bg-red-50 hover:bg-red-100 text-red-700 text-xs font-bold cursor-pointer"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Anular Movimiento
                    </button>
                  )}
              </div>
              <button
                type="button"
                onClick={() => setDetalleMovimiento(null)}
                className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer"
              >
                Cerrar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
