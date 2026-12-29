"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  Boxes,
  CheckCircle2,
  ClipboardList,
  Loader2,
  QrCode,
  RotateCcw,
} from "lucide-react";
import { descargarPdfApi, ErrorApi, formatearUsd, solicitarApi, URL_BASE_API } from "@/servicios/api";

const CLAVE_SESION_LOCAL = "MegaLaptop_escaner_sesion_codigo";

interface LookupCompResp {
  tipo: "comp";
  componente: {
    id: number;
    sku: string;
    descripcion: string;
    tipo: string;
    categoria: string;
    sub_almacen: string;
    precio_promo_usd: number;
    stock_total: number;
    stock_por_sede: { sucursal_id: number; sucursal: string; stock: number }[];
  };
  prestamos_activos: {
    prestamo_id: number;
    item_id: number;
    codigo: string;
    destinatario_nombre: string;
    cantidad_pendiente: number;
    fecha_estimada_devolucion: string;
  }[];
  alertas_activas: {
    id: number;
    modulo: string;
    severidad: "ROJO" | "AMARILLO";
    titulo: string;
    descripcion: string;
  }[];
}

export default function VistaQrComponenteMovil() {
  const params = useParams<{ sku: string }>();
  const sku = decodeURIComponent(params?.sku || "");

  const [datos, setDatos] = useState<LookupCompResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [procesando, setProcesando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [sesionPc, setSesionPc] = useState<string>("");
  const [enviadoPc, setEnviadoPc] = useState<boolean>(false);

  const enviarAPc = useCallback(async (codigoSes: string, codSku: string) => {
    if (!codigoSes || !codSku) return;
    try {
      const resp = await fetch(
        `${URL_BASE_API}/api/ventas/escaner-sesion/${encodeURIComponent(codigoSes)}/enviar`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ serial: codSku }),
        }
      );
      if (resp.ok) setEnviadoPc(true);
    } catch {
      // Silencioso
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || !sku) return;
    const guardada = (window.localStorage.getItem(CLAVE_SESION_LOCAL) || "").trim().toUpperCase();
    if (guardada) {
      setSesionPc(guardada);
      void enviarAPc(guardada, sku);
    }
  }, [sku, enviarAPc]);

  // Préstamo rápido
  const [sedeId, setSedeId] = useState<number>(1);
  const [destNombre, setDestNombre] = useState("");
  const [cantidad, setCantidad] = useState(1);
  const [fechaRetorno, setFechaRetorno] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 3);
    return d.toISOString().slice(0, 10);
  });

  const cargar = useCallback(async () => {
    if (!sku) return;
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<LookupCompResp>(
        `/api/qr/lookup/comp/${encodeURIComponent(sku)}`
      );
      setDatos(resp);
      const conStock = resp.componente.stock_por_sede.find((s) => s.stock > 0);
      if (conStock) setSedeId(conStock.sucursal_id);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo consultar el componente. Inicia sesión en MegaLaptop."
      );
    } finally {
      setCargando(false);
    }
  }, [sku]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const devolverItem = async (prestamoId: number, itemId: number, cant: number) => {
    setProcesando(true);
    setError(null);
    try {
      await solicitarApi(`/api/prestamos/${prestamoId}/devolver`, {
        method: "PATCH",
        body: JSON.stringify({
          items: [
            {
              item_id: itemId,
              cantidad_devolver: cant,
              nota_devolucion: "Devolución confirmada vía escaneo QR",
            },
          ],
        }),
      });
      await solicitarApi("/api/alertas/evaluar", { method: "POST" }).catch(() => null);
      setExito("Devolución de componente registrada y alertas actualizadas.");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo devolver.");
    } finally {
      setProcesando(false);
    }
  };

  const prestarComponente = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!datos || !destNombre.trim()) return;
    setProcesando(true);
    setError(null);
    try {
      const resp = await solicitarApi<{ codigo: string }>("/api/prestamos", {
        method: "POST",
        body: JSON.stringify({
          tipo_destinatario: "EMPLEADO_TECNICO",
          destinatario_nombre: destNombre.trim(),
          sede_origen_id: sedeId,
          fecha_estimada_devolucion: fechaRetorno,
          items: [
            {
              tipo_item: "COMPONENTE",
              componente_id: datos.componente.id,
              cantidad_prestada: cantidad,
            },
          ],
        }),
      });
      setDestNombre("");
      setCantidad(1);
      setExito(`Préstamo ${resp.codigo} creado correctamente.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar el préstamo.");
    } finally {
      setProcesando(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-100 py-5 px-4">
      <div className="max-w-md mx-auto space-y-4">
        <div className="flex items-center justify-between">
          <Link
            href="/dashboard/logistica/inventario"
            className="inline-flex items-center gap-1.5 text-xs font-bold text-[#1F3673]"
          >
            <ArrowLeft className="w-4 h-4" />
            Ir al Dashboard
          </Link>
          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-[#152652] text-white text-[10px] font-black">
            <QrCode className="w-3 h-3 text-[#0FA8E0]" />
            MEGALAPTOP QR
          </span>
        </div>

        {sesionPc && (
          <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-300 text-xs text-emerald-900 flex items-center justify-between gap-2">
            <span className="font-bold">
              {enviadoPc
                ? `✅ Enviado a tu PC Windows (${sesionPc})`
                : `Conectado a PC (${sesionPc})...`}
            </span>
            <button
              type="button"
              onClick={() => void enviarAPc(sesionPc, sku)}
              className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-bold cursor-pointer"
            >
              Reenviar
            </button>
          </div>
        )}

        {error && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-semibold text-rose-800">
            {error}
          </div>
        )}
        {exito && (
          <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-semibold text-emerald-800 flex items-center gap-1.5">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            {exito}
          </div>
        )}

        {cargando ? (
          <div className="bg-white rounded-2xl p-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-[#0FA8E0]" />
            Consultando SKU {sku}...
          </div>
        ) : datos ? (
          <>
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-5 space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="font-mono text-xs font-black px-2.5 py-1 rounded-full bg-indigo-600 text-white">
                    SKU: {datos.componente.sku}
                  </span>
                  <h1 className="text-base font-black text-[#152652] mt-2 flex items-center gap-1.5">
                    <Boxes className="w-5 h-5 text-indigo-600" />
                    {datos.componente.descripcion}
                  </h1>
                </div>
                <span className="px-2.5 py-1 rounded-full bg-emerald-50 text-emerald-800 text-xs font-black">
                  {datos.componente.stock_total} uds
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100 text-xs">
                <div>
                  <p className="text-[10px] uppercase font-bold text-slate-400">Sub-almacén</p>
                  <p className="font-bold text-slate-800">{datos.componente.sub_almacen}</p>
                </div>
                <div className="text-right">
                  <p className="text-[10px] uppercase font-bold text-slate-400">Precio Promo</p>
                  <p className="font-black text-emerald-700">
                    {formatearUsd(datos.componente.precio_promo_usd)}
                  </p>
                </div>
              </div>
              <div className="space-y-1 pt-2 border-t border-slate-100 text-xs">
                {datos.componente.stock_por_sede.map((s) => (
                  <div key={s.sucursal_id} className="flex justify-between">
                    <span className="text-slate-600">{s.sucursal}</span>
                    <span className="font-black text-[#1F3673]">{s.stock}</span>
                  </div>
                ))}
              </div>
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    `/api/qr/componente/${encodeURIComponent(datos.componente.sku)}/etiqueta-pdf`,
                    `QR_${datos.componente.sku}.pdf`
                  )
                }
                className="w-full py-2 rounded-xl border border-slate-300 text-xs font-bold text-[#1F3673] hover:bg-slate-50 cursor-pointer"
              >
                Imprimir Etiqueta QR (PDF)
              </button>
            </div>

            {datos.alertas_activas.length > 0 && (
              <div className="space-y-2">
                {datos.alertas_activas.map((a) => (
                  <div
                    key={a.id}
                    className={`rounded-2xl border p-3.5 text-xs ${
                      a.severidad === "ROJO"
                        ? "bg-rose-50 border-rose-300 text-rose-900"
                        : "bg-amber-50 border-amber-300 text-amber-900"
                    }`}
                  >
                    <p className="font-black flex items-center gap-1.5">
                      <AlertTriangle className="w-4 h-4 shrink-0" />
                      {a.titulo}
                    </p>
                    <p className="text-[11px] mt-0.5">{a.descripcion}</p>
                  </div>
                ))}
              </div>
            )}

            {datos.prestamos_activos.length > 0 && (
              <div className="bg-white rounded-2xl border border-sky-200 p-4 space-y-2.5 text-xs">
                <p className="font-black text-[#152652] flex items-center gap-1.5">
                  <ClipboardList className="w-4 h-4 text-[#0FA8E0]" />
                  Préstamos Activos ({datos.prestamos_activos.length})
                </p>
                {datos.prestamos_activos.map((p) => (
                  <div
                    key={p.item_id}
                    className="rounded-xl border border-slate-200 p-2.5 flex items-center justify-between gap-2"
                  >
                    <div>
                      <p className="font-mono font-bold text-[#1F3673]">{p.codigo}</p>
                      <p className="text-slate-600">
                        {p.destinatario_nombre} · Pend: <strong>{p.cantidad_pendiente}</strong>
                      </p>
                    </div>
                    <button
                      type="button"
                      disabled={procesando}
                      onClick={() =>
                        void devolverItem(p.prestamo_id, p.item_id, p.cantidad_pendiente)
                      }
                      className="px-2.5 py-1.5 rounded-lg bg-amber-500 text-white font-bold flex items-center gap-1 cursor-pointer"
                    >
                      <RotateCcw className="w-3 h-3" />
                      Devolver
                    </button>
                  </div>
                ))}
              </div>
            )}

            <form
              onSubmit={prestarComponente}
              className="bg-white rounded-2xl border border-slate-200 p-4 space-y-2.5 text-xs"
            >
              <p className="font-black text-[#152652]">Prestar Componente (1 Toque)</p>
              <select
                value={sedeId}
                onChange={(e) => setSedeId(Number(e.target.value))}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs font-semibold"
              >
                {datos.componente.stock_por_sede.map((s) => (
                  <option key={s.sucursal_id} value={s.sucursal_id}>
                    {s.sucursal} (disp: {s.stock})
                  </option>
                ))}
              </select>
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="text"
                  required
                  value={destNombre}
                  onChange={(e) => setDestNombre(e.target.value)}
                  placeholder="Destinatario"
                  className="col-span-2 rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <input
                  type="number"
                  min={1}
                  value={cantidad}
                  onChange={(e) => setCantidad(Math.max(1, Number(e.target.value) || 1))}
                  className="rounded-xl border border-slate-300 px-3 py-2 text-xs text-center font-bold"
                />
              </div>
              <input
                type="date"
                required
                value={fechaRetorno}
                onChange={(e) => setFechaRetorno(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
              />
              <button
                type="submit"
                disabled={procesando}
                className="w-full py-2.5 rounded-xl bg-[#0FA8E0] hover:bg-[#0b8fc0] text-white font-black cursor-pointer"
              >
                Registrar Préstamo
              </button>
            </form>
          </>
        ) : null}
      </div>
    </div>
  );
}
