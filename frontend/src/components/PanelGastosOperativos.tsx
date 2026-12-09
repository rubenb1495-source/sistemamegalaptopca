"use client";

import React, { useMemo, useState } from "react";
import {
  Download,
  FileSpreadsheet,
  Pencil,
  Plus,
  Search,
  Trash2,
  X,
} from "lucide-react";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearBs,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

export interface GastoAdminItem {
  id: number;
  codigo?: string;
  rif_proveedor: string;
  razon_social: string;
  numero_factura: string;
  fecha_emision: string;
  fecha_vencimiento: string | null;
  categoria: string;
  subcategoria_servicio?: string;
  referencia_pago?: string;
  es_deducible: boolean;
  monto_total_bs: number;
  monto_total_usd: number;
  saldo_pendiente_usd: number;
  estado: string;
  observaciones?: string;
  instrumento_id?: number | null;
  instrumento?: string;
  moneda_pago?: string;
  monto_origen_pago?: number;
}

export interface InstrumentoLiquidoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

const CATEGORIAS_GASTO = [
  "ALQUILER_TIENDA",
  "ALQUILER_ALMACEN",
  "CONDOMINIO",
  "COMISIONES_BANCARIAS",
  "SERVICIOS",
  "NOMINA",
  "PUBLICIDAD",
  "MANTENIMIENTO",
  "IMPUESTOS",
  "LOGISTICA_ENVIOS",
  "OTROS",
];

const SUBCATEGORIAS_SERVICIOS = [
  "Internet / Fibra",
  "Electricidad (Corpoelec)",
  "Agua",
  "Telefonía / Líneas WhatsApp",
  "Condominio / Aseo Urbano",
  "Alquiler / Local",
  "Software / Hosting / Dominios",
  "Mantenimiento / Otros Servicios",
];

interface Props {
  gastos: GastoAdminItem[];
  instrumentos: InstrumentoLiquidoSimple[];
  sucursales: Sucursal[];
  esAdmin: boolean;
  esDireccion: boolean;
  alRecargar: () => Promise<void>;
  alPagarGasto: (g: GastoAdminItem) => Promise<void>;
  alDescargarPlantilla: () => void;
  alAbrirMasivo: () => void;
  alError: (msg: string | null) => void;
  alExito: (msg: string | null) => void;
}

export default function PanelGastosOperativos({
  gastos,
  instrumentos,
  sucursales,
  esAdmin,
  esDireccion,
  alRecargar,
  alPagarGasto,
  alDescargarPlantilla,
  alAbrirMasivo,
  alError,
  alExito,
}: Props) {
  const hoy = fechaHoyCaracas();

  // Formulario Registrar Gasto Operativo (paridad Tekio)
  const [fechaGasto, setFechaGasto] = useState(hoy);
  const [categoria, setCategoria] = useState("ALQUILER_TIENDA");
  const [subcategoriaServicio, setSubcategoriaServicio] = useState("Internet / Fibra");
  const [otroServicioDetalle, setOtroServicioDetalle] = useState("");
  const [sucursalGasto, setSucursalGasto] = useState("");
  const [instrumentoId, setInstrumentoId] = useState("");
  const [moneda, setMoneda] = useState<"USD" | "USDT" | "BS">("USD");
  const [montoOrigen, setMontoOrigen] = useState("");
  const [proveedor, setProveedor] = useState("");
  const [factura, setFactura] = useState("");
  const [referenciaPago, setReferenciaPago] = useState("");
  const [descripcion, setDescripcion] = useState("");
  const [pagarInmediato, setPagarInmediato] = useState(true);
  const [guardando, setGuardando] = useState(false);

  // Filtros de tabla
  const [busqueda, setBusqueda] = useState("");
  const [filtroSubServicio, setFiltroSubServicio] = useState("");
  const [filtroEstado, setFiltroEstado] = useState("");

  // Modal Editar Gasto
  const [gastoEditar, setGastoEditar] = useState<GastoAdminItem | null>(null);
  const [editFecha, setEditFecha] = useState("");
  const [editCategoria, setEditCategoria] = useState("OTROS");
  const [editProveedor, setEditProveedor] = useState("");
  const [editFactura, setEditFactura] = useState("");
  const [editReferenciaPago, setEditReferenciaPago] = useState("");
  const [editMontoUsd, setEditMontoUsd] = useState("");
  const [editEstado, setEditEstado] = useState("PAGADA");
  const [editObservaciones, setEditObservaciones] = useState("");
  const [guardandoEdicion, setGuardandoEdicion] = useState(false);

  const registrarGasto = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    alError(null);
    alExito(null);
    if (pagarInmediato && !instrumentoId) {
      alError("Debes seleccionar la cuenta / banco / caja desde donde sale el pago.");
      return;
    }
    setGuardando(true);
    try {
      const subcatFinal =
        categoria === "SERVICIOS"
          ? subcategoriaServicio === "Mantenimiento / Otros Servicios" && otroServicioDetalle.trim()
            ? `Mantenimiento / Otros: ${otroServicioDetalle.trim()}`
            : subcategoriaServicio
          : null;

      const res = await solicitarApi<{ codigo: string; estado: string }>(
        "/api/admin/gastos/operativo",
        {
          method: "POST",
          body: JSON.stringify({
            fecha: fechaGasto,
            categoria,
            subcategoria_servicio: subcatFinal,
            sucursal_id: sucursalGasto ? Number(sucursalGasto) : null,
            proveedor: proveedor.trim(),
            factura_comprobante: factura.trim(),
            referencia_pago: referenciaPago.trim() || null,
            descripcion: descripcion.trim(),
            moneda,
            monto_origen: Number(montoOrigen),
            instrumento_id: pagarInmediato && instrumentoId ? Number(instrumentoId) : null,
            pagar_inmediato: pagarInmediato,
          }),
        }
      );

      alExito(
        pagarInmediato
          ? `Gasto ${res.codigo} registrado, contabilizado y descontado de la cuenta seleccionada.`
          : `Gasto ${res.codigo} registrado como Cuenta por Pagar (PENDIENTE).`
      );
      setMontoOrigen("");
      setProveedor("");
      setFactura("");
      setReferenciaPago("");
      setOtroServicioDetalle("");
      setDescripcion("");
      await alRecargar();
    } catch (err) {
      alError(err instanceof ErrorApi ? err.message : "No se pudo registrar el gasto.");
    } finally {
      setGuardando(false);
    }
  };

  const abrirEditar = (g: GastoAdminItem) => {
    alError(null);
    alExito(null);
    setGastoEditar(g);
    setEditFecha(g.fecha_emision || hoy);
    setEditCategoria(g.categoria || "OTROS");
    setEditProveedor(g.razon_social || "");
    setEditFactura(g.numero_factura || "");
    setEditReferenciaPago(g.referencia_pago || "");
    setEditMontoUsd(String(g.monto_total_usd));
    setEditEstado(g.estado || "PAGADA");
    setEditObservaciones(g.observaciones || "");
  };

  const guardarEdicion = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!gastoEditar) return;
    alError(null);
    alExito(null);
    setGuardandoEdicion(true);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(
        `/api/admin/gastos/${gastoEditar.id}`,
        {
          method: "PATCH",
          body: JSON.stringify({
            fecha_emision: editFecha,
            categoria: editCategoria,
            razon_social: editProveedor.trim(),
            numero_factura: editFactura.trim(),
            referencia_pago: editReferenciaPago.trim(),
            monto_total_usd: Number(editMontoUsd),
            estado: editEstado,
            observaciones: editObservaciones.trim(),
          }),
        }
      );
      setGastoEditar(null);
      alExito(res.mensaje || `Gasto ${gastoEditar.codigo || `#${gastoEditar.id}`} actualizado.`);
      await alRecargar();
    } catch (err) {
      alError(err instanceof ErrorApi ? err.message : "No se pudo actualizar el gasto.");
    } finally {
      setGuardandoEdicion(false);
    }
  };

  const eliminarGasto = async (g: GastoAdminItem) => {
    const ok = window.confirm(
      `¿Seguro que deseas eliminar permanentemente el gasto ${g.codigo || `#${g.id}`} (${g.razon_social} · ${formatearUsd(g.monto_total_usd)})? Se revertirá el saldo en Tesorería y Contabilidad.`
    );
    if (!ok) return;
    alError(null);
    alExito(null);
    try {
      const res = await solicitarApi<{ mensaje?: string }>(`/api/admin/gastos/${g.id}`, {
        method: "DELETE",
      });
      alExito(
        res.mensaje ||
          `Gasto ${g.codigo || `#${g.id}`} eliminado y saldo de Tesorería revertido.`
      );
      await alRecargar();
    } catch (err) {
      alError(err instanceof ErrorApi ? err.message : "No se pudo eliminar el gasto.");
    }
  };

  const gastosFiltrados = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    return gastos.filter((g) => {
      if (filtroEstado && g.estado !== filtroEstado) return false;
      if (
        filtroSubServicio &&
        !(g.subcategoria_servicio || "").toLowerCase().includes(filtroSubServicio.toLowerCase())
      ) {
        return false;
      }
      if (!q) return true;
      const texto = [
        g.codigo,
        g.razon_social,
        g.rif_proveedor,
        g.numero_factura,
        g.categoria,
        g.subcategoria_servicio,
        g.referencia_pago,
        g.instrumento,
        g.observaciones,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return texto.includes(q);
    });
  }, [gastos, busqueda, filtroSubServicio, filtroEstado]);

  const totalFiltradoUsd = useMemo(
    () => gastosFiltrados.reduce((acc, g) => acc + (Number(g.monto_total_usd) || 0), 0),
    [gastosFiltrados]
  );
  const pendienteFiltradoUsd = useMemo(
    () => gastosFiltrados.reduce((acc, g) => acc + (Number(g.saldo_pendiente_usd) || 0), 0),
    [gastosFiltrados]
  );

  return (
    <div className="space-y-4">
      {/* Formulario Registrar Gasto Operativo (Paridad Tekio) */}
      {esAdmin && (
        <form
          onSubmit={registrarGasto}
          className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs space-y-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-black text-[#152652] flex items-center gap-1.5">
              <Plus className="w-4 h-4 text-[#1F3673]" />
              Registrar Gasto Operativo{" "}
              <span className="text-xs font-semibold text-slate-500">
                (descuenta automáticamente del banco/caja)
              </span>
            </h3>
            <label className="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={pagarInmediato}
                onChange={(e) => setPagarInmediato(e.target.checked)}
                className="rounded border-slate-300 text-[#1F3673] focus:ring-[#1F3673]"
              />
              Descontar de caja/banco de inmediato
            </label>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
            <input
              type="date"
              required
              value={fechaGasto}
              onChange={(e) => setFechaGasto(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-slate-800"
            />
            <select
              value={categoria}
              onChange={(e) => setCategoria(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white font-bold text-[#152652]"
            >
              {CATEGORIAS_GASTO.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <select
              value={sucursalGasto}
              onChange={(e) => setSucursalGasto(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-slate-800"
            >
              <option value="">General (Todas las sedes)</option>
              {sucursales.map((s) => (
                <option key={s.id} value={String(s.id)}>
                  {s.nombre}
                </option>
              ))}
            </select>
            <select
              required={pagarInmediato}
              disabled={!pagarInmediato}
              value={instrumentoId}
              onChange={(e) => {
                setInstrumentoId(e.target.value);
                const found = instrumentos.find((i) => String(i.id) === e.target.value);
                if (found) {
                  setMoneda(
                    found.moneda === "BS"
                      ? "BS"
                      : found.moneda === "USDT"
                      ? "USDT"
                      : "USD"
                  );
                }
              }}
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-slate-800 disabled:bg-slate-50 disabled:text-slate-400"
            >
              <option value="">
                {pagarInmediato ? "Cuenta / Banco / Caja..." : "Pendiente por pagar (CxP)"}
              </option>
              {instrumentos.map((i) => (
                <option key={i.id} value={String(i.id)}>
                  {i.nombre} ({i.moneda})
                </option>
              ))}
            </select>

            <div className="flex gap-1.5">
              {!pagarInmediato && (
                <select
                  value={moneda}
                  onChange={(e) => setMoneda(e.target.value as "USD" | "USDT" | "BS")}
                  className="px-2 py-2 rounded-xl border border-slate-200 bg-white font-bold text-[#152652]"
                >
                  <option value="USD">USD</option>
                  <option value="USDT">USDT</option>
                  <option value="BS">BS</option>
                </select>
              )}
              <input
                type="number"
                step="0.01"
                min="0.01"
                required
                value={montoOrigen}
                onChange={(e) => setMontoOrigen(e.target.value)}
                placeholder={`Monto (${moneda})`}
                className="flex-1 px-3 py-2 rounded-xl border border-slate-200 bg-white tabular-nums font-bold"
              />
            </div>

            <input
              type="text"
              value={proveedor}
              onChange={(e) => setProveedor(e.target.value)}
              placeholder="Proveedor / Beneficiario"
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white"
            />
            <input
              type="text"
              value={factura}
              onChange={(e) => setFactura(e.target.value)}
              placeholder="Nro. Factura / Comprobante"
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white"
            />
            <input
              type="text"
              value={referenciaPago}
              onChange={(e) => setReferenciaPago(e.target.value)}
              placeholder="Ref. Salida (Transf. / PM / Zelle / Caja)"
              className="px-3 py-2 rounded-xl border border-[#1F3673]/35 bg-white font-semibold"
            />

            {categoria === "SERVICIOS" && (
              <>
                <select
                  value={subcategoriaServicio}
                  onChange={(e) => setSubcategoriaServicio(e.target.value)}
                  className="px-3 py-2 rounded-xl border-2 border-[#1F3673]/40 bg-[#EDF3FA]/60 font-bold text-[#152652]"
                >
                  {SUBCATEGORIAS_SERVICIOS.map((sub) => (
                    <option key={sub} value={sub}>
                      Servicio: {sub}
                    </option>
                  ))}
                </select>
                {subcategoriaServicio === "Mantenimiento / Otros Servicios" && (
                  <input
                    type="text"
                    value={otroServicioDetalle}
                    onChange={(e) => setOtroServicioDetalle(e.target.value)}
                    placeholder="Especifica el servicio..."
                    className="px-3 py-2 rounded-xl border border-[#1F3673]/40 bg-white"
                  />
                )}
              </>
            )}

            <div className="flex gap-2 md:col-span-2">
              <input
                type="text"
                value={descripcion}
                onChange={(e) => setDescripcion(e.target.value)}
                placeholder="Descripción o detalle del gasto..."
                className="flex-1 px-3 py-2 rounded-xl border border-slate-200 bg-white"
              />
              <button
                type="submit"
                disabled={guardando}
                className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer disabled:opacity-50 whitespace-nowrap"
              >
                {guardando ? "Guardando..." : "Guardar Gasto"}
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Acciones Carga Masiva + Resumen */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        {esAdmin ? (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={alDescargarPlantilla}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
            >
              <Download className="h-4 w-4 text-[#003566]" />
              Descargar Plantilla (.xlsx)
            </button>
            <button
              type="button"
              onClick={alAbrirMasivo}
              className="inline-flex items-center gap-1.5 rounded-xl bg-sky-50 border border-[#003566]/30 px-3.5 py-2 text-xs font-bold text-[#003566] hover:bg-sky-100 cursor-pointer"
            >
              <FileSpreadsheet className="h-4 w-4" />
              Carga Masiva Facturas
            </button>
          </div>
        ) : (
          <div />
        )}
        <div className="flex flex-wrap items-center gap-3 text-xs tabular-nums">
          <span className="px-3 py-1.5 rounded-xl bg-slate-100 text-slate-700 font-bold">
            Total listado ({gastosFiltrados.length}):{" "}
            <strong className="text-[#152652]">{formatearUsd(totalFiltradoUsd)}</strong>
          </span>
          {pendienteFiltradoUsd > 0 && (
            <span className="px-3 py-1.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 font-bold">
              CxP Pendiente: {formatearUsd(pendienteFiltradoUsd)}
            </span>
          )}
        </div>
      </div>

      {/* Tabla de Gastos con Filtros */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-xs">
        <div className="p-4 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-sm font-black text-[#152652]">
            Gastos y Cuentas por Pagar ({gastosFiltrados.length})
          </h3>
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <select
              value={filtroEstado}
              onChange={(e) => setFiltroEstado(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs text-slate-700 font-semibold"
            >
              <option value="">Todos los estados</option>
              <option value="PAGADA">PAGADA</option>
              <option value="PENDIENTE">PENDIENTE (CxP)</option>
              <option value="PARCIAL">PARCIAL</option>
            </select>
            <select
              value={filtroSubServicio}
              onChange={(e) => setFiltroSubServicio(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-200 bg-white text-xs text-slate-700 font-semibold"
            >
              <option value="">Todos los sub-servicios</option>
              {SUBCATEGORIAS_SERVICIOS.map((sub) => (
                <option key={sub} value={sub}>
                  {sub}
                </option>
              ))}
            </select>
            <div className="relative w-full sm:w-64">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busqueda}
                onChange={(e) => setBusqueda(e.target.value)}
                placeholder="Buscar proveedor, categoría, ref..."
                className="w-full pl-8 pr-3 py-2 rounded-xl border border-slate-200 bg-white text-xs text-slate-800"
              />
            </div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
              <tr>
                <th className="px-4 py-3">Código / Fecha</th>
                <th className="px-4 py-3">Categoría / Servicio</th>
                <th className="px-4 py-3">Proveedor / Comprobante</th>
                <th className="px-4 py-3">Cuenta / Pago</th>
                <th className="px-4 py-3 text-right">Total USD</th>
                <th className="px-4 py-3 text-right">Pendiente</th>
                <th className="px-4 py-3">Estado</th>
                {esAdmin && <th className="px-4 py-3 text-right">Acción</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 tabular-nums">
              {gastosFiltrados.length === 0 ? (
                <tr>
                  <td
                    colSpan={esAdmin ? 8 : 7}
                    className="px-4 py-10 text-center text-slate-400 text-xs"
                  >
                    No hay gastos registrados con los filtros seleccionados.
                  </td>
                </tr>
              ) : (
                gastosFiltrados.map((g) => (
                  <tr key={g.id} className="hover:bg-slate-50/60">
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      <div className="font-mono font-bold text-[#152652]">
                        {g.codigo || `GAS-${String(g.id).padStart(5, "0")}`}
                      </div>
                      <div className="text-[11px] text-slate-500">{g.fecha_emision}</div>
                    </td>
                    <td className="px-4 py-2.5">
                      <span className="inline-block rounded-full bg-[#EDF3FA] text-[#1F3673] px-2 py-0.5 text-[10px] font-bold">
                        {g.categoria}
                      </span>
                      {g.subcategoria_servicio && (
                        <div className="mt-0.5">
                          <span className="inline-block rounded-full bg-sky-50 text-[#003566] border border-[#003566]/20 px-2 py-0.5 text-[10px] font-semibold">
                            {g.subcategoria_servicio}
                          </span>
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="font-bold text-slate-800">{g.razon_social}</div>
                      <div className="text-[11px] text-slate-500">
                        {[g.rif_proveedor, g.numero_factura, g.observaciones]
                          .filter(Boolean)
                          .join(" · ") || "—"}
                      </div>
                    </td>
                    <td className="px-4 py-2.5">
                      <div className="font-semibold text-slate-700">
                        {g.instrumento || (g.estado === "PAGADA" ? "Caja / Banco" : "Por pagar")}
                      </div>
                      <div className="text-[11px] text-slate-500">
                        {g.moneda_pago === "BS" && g.monto_origen_pago
                          ? formatearBs(g.monto_origen_pago)
                          : g.monto_total_bs > 0 && g.moneda_pago === "BS"
                          ? formatearBs(g.monto_total_bs)
                          : formatearUsd(g.monto_total_usd)}
                        {g.referencia_pago ? ` · Ref: ${g.referencia_pago}` : ""}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-right font-black text-red-700 whitespace-nowrap">
                      -{formatearUsd(g.monto_total_usd)}
                    </td>
                    <td className="px-4 py-2.5 text-right font-bold text-amber-700 whitespace-nowrap">
                      {g.saldo_pendiente_usd > 0 ? formatearUsd(g.saldo_pendiente_usd) : "—"}
                    </td>
                    <td className="px-4 py-2.5 whitespace-nowrap">
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          g.estado === "PAGADA"
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {g.estado}
                      </span>
                    </td>
                    {esAdmin && (
                      <td className="px-4 py-2.5 text-right space-x-1.5 whitespace-nowrap">
                        {g.estado !== "PAGADA" && (
                          <button
                            type="button"
                            onClick={() => void alPagarGasto(g)}
                            className="rounded-lg bg-[#1F3673] hover:bg-[#152652] px-2.5 py-1 text-[11px] font-bold text-white cursor-pointer"
                          >
                            Pagar
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => abrirEditar(g)}
                          className="inline-flex items-center gap-1 rounded-lg border border-[#1F3673]/30 bg-[#EEF4FB] px-2 py-1 text-[11px] font-bold text-[#1F3673] hover:bg-[#1F3673] hover:text-white cursor-pointer"
                        >
                          <Pencil className="w-3 h-3" />
                          Editar
                        </button>
                        {esDireccion && (
                          <button
                            type="button"
                            onClick={() => void eliminarGasto(g)}
                            className="inline-flex items-center gap-1 rounded-lg border border-red-200 bg-red-50 px-2 py-1 text-[11px] font-bold text-red-700 hover:bg-red-100 cursor-pointer"
                          >
                            <Trash2 className="w-3 h-3" />
                            Eliminar
                          </button>
                        )}
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Modal Completo Editar Gasto */}
      {gastoEditar && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full max-h-[90vh] overflow-y-auto p-6 shadow-xl space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-black text-[#152652]">
                  Editar Gasto {gastoEditar.codigo || `#${gastoEditar.id}`}
                </h3>
                <p className="text-xs text-slate-500">
                  Si el gasto está pagado, los cambios de monto se sincronizan con Tesorería.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setGastoEditar(null)}
                className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardarEdicion} className="space-y-3 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Fecha</label>
                  <input
                    type="date"
                    required
                    value={editFecha}
                    onChange={(e) => setEditFecha(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Categoría</label>
                  <select
                    value={editCategoria}
                    onChange={(e) => setEditCategoria(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 font-bold"
                  >
                    {!CATEGORIAS_GASTO.includes(editCategoria) && (
                      <option value={editCategoria}>{editCategoria}</option>
                    )}
                    {CATEGORIAS_GASTO.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Proveedor / Beneficiario
                  </label>
                  <input
                    type="text"
                    required
                    value={editProveedor}
                    onChange={(e) => setEditProveedor(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Monto USD</label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={editMontoUsd}
                    onChange={(e) => setEditMontoUsd(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 font-bold tabular-nums"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Nro. Factura / Comprobante
                  </label>
                  <input
                    type="text"
                    value={editFactura}
                    onChange={(e) => setEditFactura(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Referencia de Pago
                  </label>
                  <input
                    type="text"
                    value={editReferenciaPago}
                    onChange={(e) => setEditReferenciaPago(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">Estado</label>
                  <select
                    value={editEstado}
                    onChange={(e) => setEditEstado(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 font-bold"
                  >
                    <option value="PAGADA">PAGADA</option>
                    <option value="PENDIENTE">PENDIENTE</option>
                    <option value="PARCIAL">PARCIAL</option>
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label className="block font-bold text-slate-700 mb-1">
                    Descripción / Observaciones
                  </label>
                  <input
                    type="text"
                    value={editObservaciones}
                    onChange={(e) => setEditObservaciones(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200"
                  />
                </div>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setGastoEditar(null)}
                  className="px-4 py-2 rounded-xl border border-slate-200 text-slate-600 font-bold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoEdicion}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardandoEdicion ? "Guardando..." : "Guardar Cambios"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
