"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Ban,
  CheckCircle2,
  Copy,
  FileDown,
  FileSpreadsheet,
  Pencil,
  Plus,
  Receipt,
  RotateCcw,
} from "lucide-react";
import BuscadorTabla from "@/componentes/BuscadorTabla";
import PanelApartadosCobros from "@/componentes/PanelApartadosCobros";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  copiarTextoPortapapeles,
  formatearWhatsAppVenta,
} from "@/lib/whatsapp";
import {
  ErrorApi,
  descargarExcelApi,
  descargarPdfApi,
  esRolAdministrativo,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { InstrumentoFinanciero, VentaResumen } from "@/tipos/finanzas";

import { usarAutoRefresco } from "@/lib/autoSync";
export default function PaginaHistorialVentas() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;
  const esDireccion = usuario?.rol === "DIRECCION";
  const [tabActiva, setTabActiva] = useState<"historial" | "apartados">("historial");
  const [conteoApartados, setConteoApartados] = useState<number>(0);
  const [ventas, setVentas] = useState<VentaResumen[]>([]);
  const [busqueda, setBusqueda] = useState("");
  const [copiadoId, setCopiadoId] = useState<number | null>(null);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const [ventaAnular, setVentaAnular] = useState<VentaResumen | null>(null);
  const [motivo, setMotivo] = useState("");
  const [procesando, setProcesando] = useState(false);

  // Modal Corregir Venta (solo Dirección)
  const [ventaCorregir, setVentaCorregir] = useState<VentaResumen | null>(null);
  const [corrFecha, setCorrFecha] = useState("");
  const [corrAsesorId, setCorrAsesorId] = useState("");
  const [corrPagos, setCorrPagos] = useState<
    { pago_id: number; instrumento_id: string; referencia: string; monto: number; moneda: string }[]
  >([]);
  const [operativos, setOperativos] = useState<{ id: number; nombre: string; rol: string }[]>([]);
  const [instrumentos, setInstrumentos] = useState<InstrumentoFinanciero[]>([]);
  const [guardandoCorr, setGuardandoCorr] = useState(false);

  const cargarVentas = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const [lista, cxcPend] = await Promise.all([
        solicitarApi<VentaResumen[]>("/api/ventas"),
        solicitarApi<unknown[]>(
          "/api/finanzas/cuentas-por-cobrar?tipo=CLIENTE&estado=PENDIENTE"
        ).catch(() => []),
      ]);
      setVentas(lista);
      setConteoApartados(Array.isArray(cxcPend) ? cxcPend.length : 0);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el historial de ventas."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarVentas();
  }, [cargarVentas]);

  usarAutoRefresco(cargarVentas);

  const manejarAnular = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!ventaAnular) return;
    setError(null);
    setExito(null);
    setProcesando(true);
    try {
      await solicitarApi(`/api/ventas/${ventaAnular.id}/anular`, {
        method: "POST",
        body: JSON.stringify({ motivo: motivo.trim() }),
      });
      setVentaAnular(null);
      setMotivo("");
      setExito("Venta anulada correctamente. Seriales y stock revertidos.");
      await cargarVentas();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo anular la venta."
      );
    } finally {
      setProcesando(false);
    }
  };

  const abrirCorregirVenta = async (v: VentaResumen) => {
    setError(null);
    setExito(null);
    setVentaCorregir(v);
    setCorrFecha(v.fecha || "");
    setCorrAsesorId("");
    setCorrPagos(
      (v.pagos || []).map((p) => ({
        pago_id: p.id,
        instrumento_id: "",
        referencia: p.referencia || "",
        monto: p.monto_moneda_origen,
        moneda: p.moneda,
      }))
    );
    try {
      const [ops, insts] = await Promise.all([
        solicitarApi<{ id: number; nombre: string; rol: string }[]>("/api/usuarios/operativos").catch(() => []),
        solicitarApi<InstrumentoFinanciero[]>("/api/finanzas/instrumentos").catch(() => []),
      ]);
      setOperativos(ops);
      setInstrumentos(insts);
      const matchAsesor = ops.find((u) => u.nombre === v.asesor);
      if (matchAsesor) setCorrAsesorId(String(matchAsesor.id));
      setCorrPagos(
        (v.pagos || []).map((p) => {
          const matchInst = insts.find((i) => i.nombre === p.instrumento);
          return {
            pago_id: p.id,
            instrumento_id: matchInst ? String(matchInst.id) : "",
            referencia: p.referencia || "",
            monto: p.monto_moneda_origen,
            moneda: p.moneda,
          };
        })
      );
    } catch {
      // Silencioso
    }
  };

  const manejarCorregirVenta = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!ventaCorregir) return;
    setGuardandoCorr(true);
    setError(null);
    setExito(null);
    try {
      const payload: Record<string, unknown> = {
        fecha: corrFecha || undefined,
        asesor_id: corrAsesorId ? Number(corrAsesorId) : undefined,
        pagos: corrPagos.map((cp) => ({
          pago_id: cp.pago_id,
          instrumento_id: cp.instrumento_id ? Number(cp.instrumento_id) : undefined,
          referencia: cp.referencia,
        })),
      };
      await solicitarApi(`/api/ventas/${ventaCorregir.id}/corregir`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      setVentaCorregir(null);
      setExito(`Venta ${ventaCorregir.numero_venta} corregida correctamente.`);
      await cargarVentas();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo corregir la venta."
      );
    } finally {
      setGuardandoCorr(false);
    }
  };

  const ventasFiltradas = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return ventas;
    return ventas.filter((v) => {
      const seriales = (v.detalles || [])
        .map((d) => `${d.serial || ""} ${d.descripcion} ${d.descripcion_servicio || ""}`)
        .join(" ");
      const refs = (v.pagos || [])
        .map((p) => `${p.referencia || ""} ${p.instrumento || ""}`)
        .join(" ");
      const texto = [
        v.numero_venta,
        v.cliente,
        v.asesor,
        v.tecnico || "",
        v.sucursal || "",
        v.estado,
        v.fecha,
        seriales,
        refs,
      ]
        .join(" ")
        .toLowerCase();
      return texto.includes(q);
    });
  }, [ventas, busqueda]);

  const copiarWhatsApp = async (v: VentaResumen) => {
    const txt = formatearWhatsAppVenta(v);
    await copiarTextoPortapapeles(txt);
    setCopiadoId(v.id);
    setExito(`Reporte completo de ${v.numero_venta} copiado para WhatsApp.`);
    setTimeout(() => setCopiadoId((prev) => (prev === v.id ? null : prev)), 2500);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Historial de Ventas
          </h2>
          <p className="text-sm text-slate-500">
            Descarga Notas de Entrega en PDF, copia reportes WhatsApp o anula
            con motivo obligatorio.
          </p>
        </div>

        <Link
          href="/dashboard/ventas/nueva"
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#003566] hover:bg-[#001D3D] text-white text-sm font-bold"
        >
          <Plus className="w-4 h-4" />
          Nueva venta POS
        </Link>
      </div>

      {/* Pestañas: Historial vs Apartados y Cobros Pendientes */}
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 pb-2">
        <button
          type="button"
          onClick={() => setTabActiva("historial")}
          className={`px-4 py-2 rounded-xl text-sm font-bold transition ${
            tabActiva === "historial"
              ? "bg-[#1F3673] text-white shadow-xs"
              : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
          }`}
        >
          Historial de Ventas
        </button>
        <button
          type="button"
          onClick={() => setTabActiva("apartados")}
          className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-bold transition ${
            tabActiva === "apartados"
              ? "bg-[#1F3673] text-white shadow-xs"
              : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
          }`}
        >
          <span>Apartados y Cobros Pendientes</span>
          {conteoApartados > 0 && (
            <span
              className={`px-2 py-0.5 rounded-full text-xs font-black ${
                tabActiva === "apartados"
                  ? "bg-white text-[#1F3673]"
                  : "bg-blue-100 text-[#1F3673]"
              }`}
            >
              {conteoApartados}
            </span>
          )}
        </button>
        <button
          type="button"
          onClick={() => {
            const params = new URLSearchParams();
            if (busqueda.trim()) params.set("busqueda", busqueda.trim());
            const qs = params.toString() ? `?${params.toString()}` : "";
            void descargarExcelApi(
              `/api/ventas/reporte-excel${qs}`,
              "Ventas_Detallado_MegaLaptop.xlsx"
            );
          }}
          className="ml-auto inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-600 hover:text-white text-xs font-bold transition cursor-pointer"
        >
          <FileSpreadsheet className="w-3.5 h-3.5" />
          Exportar Excel Detallado
        </button>
        <Link
          href="/dashboard/lider/demanda"
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-[#1F3673]/30 bg-[#EEF4FB] text-[#1F3673] hover:bg-[#1F3673] hover:text-white text-xs font-bold transition"
        >
          <Plus className="w-3.5 h-3.5" />
          Pedido sin Stock
        </Link>
      </div>

      {tabActiva === "apartados" ? (
        <PanelApartadosCobros
          alActualizarConteo={setConteoApartados}
          alRegistrarCobro={cargarVentas}
        />
      ) : (
        <>

      {error && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-red-50 border border-red-200 text-sm text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2.5 p-4 rounded-xl bg-emerald-50 border border-emerald-200 text-sm text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-4">
        <BuscadorTabla
          valor={busqueda}
          alCambiar={setBusqueda}
          placeholder="Buscar por nro. de venta, cliente, serial, asesor, sucursal, estado o referencia..."
          totalRegistros={ventas.length}
          totalFiltrados={ventasFiltradas.length}
        />
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        {cargando ? (
          <div className="p-6 space-y-3">
            {[1, 2, 3].map((i) => (
              <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
            ))}
          </div>
        ) : ventasFiltradas.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Receipt className="w-10 h-10 text-slate-300 mx-auto" />
            <p className="text-sm font-semibold text-slate-600">
              {busqueda
                ? "No hay ventas que coincidan con la búsqueda."
                : "No hay ventas registradas todavía."}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Nota</th>
                  <th className="px-4 py-3">Fecha / Sucursal</th>
                  <th className="px-4 py-3">Cliente / Asesor</th>
                  <th className="px-4 py-3 text-right">Promo USD</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {ventasFiltradas.map((v) => (
                  <tr key={v.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono font-bold text-slate-900">
                      {v.numero_venta}
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <p className="font-semibold">{v.fecha}</p>
                      <p className="text-slate-500">{v.sucursal}</p>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <p className="font-semibold text-slate-800">{v.cliente}</p>
                      <div className="flex flex-wrap items-center gap-1.5 mt-0.5 text-slate-500">
                        <span>
                          {v.asesor}
                          {v.tecnico ? ` · Téc: ${v.tecnico}` : ""}
                        </span>
                        <span
                          className={`px-1.5 py-0.5 rounded-md text-[10px] font-bold ${
                            v.origen_venta === "LEAD"
                              ? "bg-[#EDF3FA] text-[#003566]"
                              : "bg-slate-100 text-slate-600"
                          }`}
                        >
                          {v.origen_venta === "LEAD"
                            ? "Lead"
                            : "Pasillo"}
                        </span>
                        {v.sin_cargador && (
                          <span
                            title={
                              v.motivo_sin_cargador ||
                              "Observación: Equipo entregado SIN cargador"
                            }
                            className="px-1.5 py-0.5 rounded-md text-[10px] font-bold bg-amber-100 text-amber-900 border border-amber-300"
                          >
                            Sin cargador
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right font-bold text-emerald-700">
                      {formatearUsd(v.total_promo_usd)}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                          v.estado === "CUADRADA"
                            ? "bg-emerald-50 text-emerald-700"
                            : v.estado === "ANULADA"
                            ? "bg-red-50 text-red-700"
                            : "bg-amber-50 text-amber-800"
                        }`}
                      >
                        {v.estado}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right space-x-1.5 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() =>
                          void descargarPdfApi(
                            `/api/ventas/${v.id}/nota-pdf`,
                            `Nota_${v.numero_venta}.pdf`
                          )
                        }
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#003566] text-white text-xs font-bold cursor-pointer"
                      >
                        <FileDown className="w-3.5 h-3.5" />
                        PDF
                      </button>
                      {(v.tipo_entrega?.toLowerCase().includes("deliv") ||
                        v.tipo_entrega?.toLowerCase().includes("env")) && (
                        <button
                          type="button"
                          onClick={() =>
                            void descargarPdfApi(
                              `/api/ventas/${v.id}/etiqueta-envio`,
                              `Etiqueta_Envio_${v.numero_venta}.pdf`
                            )
                          }
                          title="Descargar Etiqueta de Envío FRÁGIL (Carta PDF)"
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold cursor-pointer"
                        >
                          <FileDown className="w-3.5 h-3.5" />
                          FRÁGIL
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => void copiarWhatsApp(v)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-800 text-xs font-bold cursor-pointer"
                      >
                        <Copy className="w-3.5 h-3.5" />
                        {copiadoId === v.id ? "¡Copiado!" : "WhatsApp"}
                      </button>
                      {v.estado !== "ANULADA" && v.estado !== "DEVUELTA" && (
                        <>
                          <Link
                            href={`/dashboard/ventas/devoluciones?venta_id=${v.id}`}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 text-xs font-bold"
                          >
                            <RotateCcw className="w-3.5 h-3.5" />
                            Garantía / Cambio
                          </Link>
                          {esDireccion && (
                            <button
                              type="button"
                              onClick={() => void abrirCorregirVenta(v)}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-[#1F3673]/30 bg-[#EEF4FB] text-[#1F3673] hover:bg-[#1F3673] hover:text-white text-xs font-bold cursor-pointer"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                              Corregir
                            </button>
                          )}
                          {esAdmin && (
                            <button
                              type="button"
                              onClick={() => {
                                setMotivo("");
                                setVentaAnular(v);
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-red-300 text-red-700 text-xs font-bold cursor-pointer"
                            >
                              <Ban className="w-3.5 h-3.5" />
                              Anular
                            </button>
                          )}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {ventaCorregir && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-xl space-y-4 max-h-[88vh] overflow-y-auto">
            <h3 className="text-lg font-black text-[#0F172A]">
              Corregir venta {ventaCorregir.numero_venta}
            </h3>
            <form onSubmit={manejarCorregirVenta} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Fecha
                  </label>
                  <input
                    type="date"
                    value={corrFecha}
                    onChange={(e) => setCorrFecha(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Asesor
                  </label>
                  <select
                    value={corrAsesorId}
                    onChange={(e) => setCorrAsesorId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Sin cambio ({ventaCorregir.asesor})</option>
                    {operativos.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.nombre} ({u.rol})
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              {corrPagos.length > 0 && (
                <div className="space-y-2 pt-2 border-t border-slate-100">
                  <p className="text-xs font-black uppercase text-slate-500">
                    Pagos de la nota
                  </p>
                  {corrPagos.map((cp, idx) => (
                    <div
                      key={cp.pago_id}
                      className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-2"
                    >
                      <p className="text-xs font-bold text-slate-700">
                        Pago #{cp.pago_id} · {cp.monto} {cp.moneda}
                      </p>
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <select
                          value={cp.instrumento_id}
                          onChange={(e) => {
                            const val = e.target.value;
                            setCorrPagos((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, instrumento_id: val } : item
                              )
                            );
                          }}
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                        >
                          <option value="">Mantener instrumento</option>
                          {instrumentos.map((inst) => (
                            <option key={inst.id} value={inst.id}>
                              {inst.nombre} ({inst.moneda})
                            </option>
                          ))}
                        </select>
                        <input
                          type="text"
                          value={cp.referencia}
                          onChange={(e) => {
                            const val = e.target.value;
                            setCorrPagos((prev) =>
                              prev.map((item, i) =>
                                i === idx ? { ...item, referencia: val } : item
                              )
                            );
                          }}
                          placeholder="Referencia"
                          className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs"
                        />
                      </div>
                    </div>
                  ))}
                </div>
              )}
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setVentaCorregir(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoCorr}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardandoCorr ? "Guardando..." : "Guardar corrección"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {ventaAnular && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Anular venta {ventaAnular.numero_venta}
            </h3>
            <form onSubmit={manejarAnular} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Motivo obligatorio
                </label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={motivo}
                  onChange={(e) => setMotivo(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setVentaAnular(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={procesando}
                  className="px-4 py-2 rounded-xl bg-red-600 text-white text-sm font-bold cursor-pointer"
                >
                  Confirmar anulación
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
