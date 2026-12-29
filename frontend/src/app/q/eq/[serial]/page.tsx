"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  ClipboardList,
  Laptop,
  Loader2,
  QrCode,
  RotateCcw,
  Truck,
  Wrench,
} from "lucide-react";
import { descargarPdfApi, ErrorApi, formatearUsd, solicitarApi, URL_BASE_API } from "@/servicios/api";

const CLAVE_SESION_LOCAL = "MegaLaptop_escaner_sesion_codigo";

interface LookupEquipoResp {
  tipo: "eq";
  equipo: {
    id: number;
    serial: string;
    marca: string;
    modelo: string;
    configuracion: string;
    estado: string;
    ubicacion_id: number;
    ubicacion: string;
    precio_promo_usd: number;
  };
  prestamo_activo: {
    prestamo_id: number;
    item_id: number;
    codigo: string;
    destinatario_nombre: string;
    fecha_estimada_devolucion: string;
    estado: string;
  } | null;
  caso_activo: {
    caso_id: number;
    numero_caso: string;
    tipo: string;
    estado: string;
    falla_reportada: string;
    diagnostico: string;
  } | null;
  traslado_en_transito: {
    traslado_id: number;
    numero_traslado: string;
    origen: string;
    destino: string;
    estado: string;
  } | null;
  alertas_activas: {
    id: number;
    modulo: string;
    severidad: "ROJO" | "AMARILLO";
    titulo: string;
    descripcion: string;
  }[];
}

export default function VistaQrEquipoMovil() {
  const params = useParams<{ serial: string }>();
  const serial = decodeURIComponent(params?.serial || "");

  const [datos, setDatos] = useState<LookupEquipoResp | null>(null);
  const [cargando, setCargando] = useState(true);
  const [procesando, setProcesando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [sesionPc, setSesionPc] = useState<string>("");
  const [enviadoPc, setEnviadoPc] = useState<boolean>(false);

  const enviarAPc = useCallback(async (codigoSes: string, sn: string) => {
    if (!codigoSes || !sn) return;
    try {
      const resp = await fetch(
        `${URL_BASE_API}/api/ventas/escaner-sesion/${encodeURIComponent(codigoSes)}/enviar`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ serial: sn }),
        }
      );
      if (resp.ok) setEnviadoPc(true);
    } catch {
      // Silencioso
    }
  }, []);

  useEffect(() => {
    if (typeof window === "undefined" || !serial) return;
    const guardada = (window.localStorage.getItem(CLAVE_SESION_LOCAL) || "").trim().toUpperCase();
    if (guardada) {
      setSesionPc(guardada);
      void enviarAPc(guardada, serial);
    }
  }, [serial, enviarAPc]);

  // Form rápido de préstamo
  const [destNombre, setDestNombre] = useState("");
  const [fechaRetorno, setFechaRetorno] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 3);
    return d.toISOString().slice(0, 10);
  });

  // Form rápido de seguimiento técnico
  const [notaCaso, setNotaCaso] = useState("");

  const cargar = useCallback(async () => {
    if (!serial) return;
    setCargando(true);
    setError(null);
    try {
      const resp = await solicitarApi<LookupEquipoResp>(
        `/api/qr/lookup/eq/${encodeURIComponent(serial)}`
      );
      setDatos(resp);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo consultar el equipo. Inicia sesión en MegaLaptop."
      );
    } finally {
      setCargando(false);
    }
  }, [serial]);

  useEffect(() => {
    void cargar();
  }, [cargar]);

  const devolverPrestamo = async () => {
    if (!datos?.prestamo_activo) return;
    setProcesando(true);
    setError(null);
    try {
      await solicitarApi(`/api/prestamos/${datos.prestamo_activo.prestamo_id}/devolver`, {
        method: "PATCH",
        body: JSON.stringify({
          items: [
            {
              item_id: datos.prestamo_activo.item_id,
              cantidad_devolver: 1,
              estado_devolucion: "OPERATIVO",
              nota_devolucion: "Devolución confirmada vía escaneo QR",
            },
          ],
        }),
      });
      await solicitarApi("/api/alertas/evaluar", { method: "POST" }).catch(() => null);
      setExito("Devolución confirmada y alerta actualizada.");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "Error al devolver.");
    } finally {
      setProcesando(false);
    }
  };

  const prestarRapido = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!datos || !destNombre.trim()) return;
    setProcesando(true);
    setError(null);
    try {
      const resp = await solicitarApi<{ codigo: string }>("/api/prestamos", {
        method: "POST",
        body: JSON.stringify({
          tipo_destinatario: "CLIENTE",
          destinatario_nombre: destNombre.trim(),
          sede_origen_id: datos.equipo.ubicacion_id,
          fecha_estimada_devolucion: fechaRetorno,
          items: [{ tipo_item: "EQUIPO", equipo_id: datos.equipo.id }],
        }),
      });
      setDestNombre("");
      setExito(`Préstamo ${resp.codigo} registrado correctamente.`);
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar el préstamo.");
    } finally {
      setProcesando(false);
    }
  };

  const agregarSeguimientoCaso = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!datos?.caso_activo || !notaCaso.trim()) return;
    setProcesando(true);
    setError(null);
    try {
      await solicitarApi(`/api/qr/caso/${datos.caso_activo.caso_id}/seguimiento`, {
        method: "POST",
        body: JSON.stringify({ nota: notaCaso.trim() }),
      });
      setNotaCaso("");
      setExito("Seguimiento técnico registrado.");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo registrar seguimiento.");
    } finally {
      setProcesando(false);
    }
  };

  const confirmarTraslado = async () => {
    if (!datos?.traslado_en_transito) return;
    setProcesando(true);
    setError(null);
    try {
      await solicitarApi(
        `/api/logistica/traslados/${datos.traslado_en_transito.traslado_id}/confirmar`,
        {
          method: "POST",
          body: JSON.stringify({ nota_recepcion: "Recepción confirmada vía escaneo QR" }),
        }
      );
      await solicitarApi("/api/alertas/evaluar", { method: "POST" }).catch(() => null);
      setExito("Recepción de traslado confirmada y alerta apagada.");
      await cargar();
    } catch (err) {
      setError(err instanceof ErrorApi ? err.message : "No se pudo confirmar traslado.");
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
              onClick={() => void enviarAPc(sesionPc, serial)}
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
            Consultando serial {serial}...
          </div>
        ) : datos ? (
          <>
            {/* Ficha del equipo */}
            <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-5 space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <span className="font-mono text-xs font-black px-2.5 py-1 rounded-full bg-[#0FA8E0] text-white">
                    SN: {datos.equipo.serial}
                  </span>
                  <h1 className="text-lg font-black text-[#152652] mt-2 flex items-center gap-1.5">
                    <Laptop className="w-5 h-5 text-[#1F3673]" />
                    {datos.equipo.marca} {datos.equipo.modelo}
                  </h1>
                </div>
                <span className="px-2.5 py-1 rounded-full bg-slate-100 text-slate-800 text-[11px] font-black">
                  {datos.equipo.estado}
                </span>
              </div>
              {datos.equipo.configuracion && (
                <p className="text-xs text-slate-600">{datos.equipo.configuracion}</p>
              )}
              <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100 text-xs">
                <div>
                  <p className="text-[10px] uppercase font-bold text-slate-400">Ubicación</p>
                  <p className="font-bold text-slate-800">{datos.equipo.ubicacion || "—"}</p>
                </div>
                <div className="text-right">
                  <p className="text-[10px] uppercase font-bold text-slate-400">Precio Promo</p>
                  <p className="font-black text-emerald-700">
                    {formatearUsd(datos.equipo.precio_promo_usd)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() =>
                  void descargarPdfApi(
                    `/api/qr/equipo/${encodeURIComponent(datos.equipo.serial)}/etiqueta-pdf`,
                    `QR_${datos.equipo.serial}.pdf`
                  )
                }
                className="w-full py-2 rounded-xl border border-slate-300 text-xs font-bold text-[#1F3673] hover:bg-slate-50 cursor-pointer"
              >
                Imprimir Etiqueta QR (PDF)
              </button>
            </div>

            {/* Alertas activas */}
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

            {/* Acción 1 toque: Devolución de préstamo activo */}
            {datos.prestamo_activo && (
              <div className="bg-white rounded-2xl border border-sky-200 p-4 space-y-2.5 text-xs">
                <p className="font-black text-[#152652] flex items-center gap-1.5">
                  <ClipboardList className="w-4 h-4 text-[#0FA8E0]" />
                  En Préstamo ({datos.prestamo_activo.codigo})
                </p>
                <p className="text-slate-600">
                  Destinatario: <strong>{datos.prestamo_activo.destinatario_nombre}</strong> · Retorno:{" "}
                  <span className="font-mono">{datos.prestamo_activo.fecha_estimada_devolucion}</span>
                </p>
                <button
                  type="button"
                  disabled={procesando}
                  onClick={() => void devolverPrestamo()}
                  className="w-full py-2.5 rounded-xl bg-amber-500 hover:bg-amber-600 text-white font-black flex items-center justify-center gap-1.5 cursor-pointer"
                >
                  <RotateCcw className="w-4 h-4" />
                  Confirmar Devolución en 1 Toque
                </button>
              </div>
            )}

            {/* Acción 1 toque: Confirmar Traslado */}
            {datos.traslado_en_transito && (
              <div className="bg-white rounded-2xl border border-indigo-200 p-4 space-y-2.5 text-xs">
                <p className="font-black text-[#152652] flex items-center gap-1.5">
                  <Truck className="w-4 h-4 text-indigo-600" />
                  Traslado en Tránsito ({datos.traslado_en_transito.numero_traslado})
                </p>
                <p className="text-slate-600">
                  {datos.traslado_en_transito.origen} →{" "}
                  <strong>{datos.traslado_en_transito.destino}</strong>
                </p>
                <button
                  type="button"
                  disabled={procesando}
                  onClick={() => void confirmarTraslado()}
                  className="w-full py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-black cursor-pointer"
                >
                  Confirmar Recepción de Traslado
                </button>
              </div>
            )}

            {/* Acción 1 toque: Seguimiento de Garantía / Taller */}
            {datos.caso_activo && (
              <form
                onSubmit={agregarSeguimientoCaso}
                className="bg-white rounded-2xl border border-slate-200 p-4 space-y-2.5 text-xs"
              >
                <p className="font-black text-[#152652] flex items-center gap-1.5">
                  <Wrench className="w-4 h-4 text-[#0FA8E0]" />
                  {datos.caso_activo.tipo} {datos.caso_activo.numero_caso} ({datos.caso_activo.estado})
                </p>
                <p className="text-slate-600">{datos.caso_activo.falla_reportada}</p>
                <input
                  type="text"
                  required
                  value={notaCaso}
                  onChange={(e) => setNotaCaso(e.target.value)}
                  placeholder="Agregar nota de avance técnico..."
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
                <button
                  type="submit"
                  disabled={procesando}
                  className="w-full py-2 rounded-xl bg-[#1F3673] text-white font-black cursor-pointer"
                >
                  Registrar Seguimiento
                </button>
              </form>
            )}

            {/* Acción 1 toque: Prestar si está LISTO */}
            {datos.equipo.estado === "LISTO" && !datos.prestamo_activo && (
              <form
                onSubmit={prestarRapido}
                className="bg-white rounded-2xl border border-slate-200 p-4 space-y-2.5 text-xs"
              >
                <p className="font-black text-[#152652]">Registrar Préstamo Rápido</p>
                <input
                  type="text"
                  required
                  value={destNombre}
                  onChange={(e) => setDestNombre(e.target.value)}
                  placeholder="Nombre del destinatario"
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                />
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
                  Prestar Equipo
                </button>
              </form>
            )}
          </>
        ) : null}
      </div>
    </div>
  );
}
