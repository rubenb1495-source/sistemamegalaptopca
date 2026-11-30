"use client";

import React, { useEffect, useState } from "react";
import { Check, Copy, FileDown, FileSpreadsheet, Loader2 } from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  copiarTextoPortapapeles,
  formatearWhatsAppListaPrecios,
} from "@/lib/whatsapp";
import {
  descargarPdfApi,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";
import type {
  AsesoraContactoOpcion,
  ListaPreciosRespuesta,
  TipoPrecioLista,
} from "@/tipos/operaciones";

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

interface BarraListaPreciosProps {
  sucursalInicialId?: string;
  categoria?: string;
}

export default function BarraListaPrecios({
  sucursalInicialId = "",
  categoria = "",
}: BarraListaPreciosProps) {
  const { usuario } = usarSesion();
  const puedeElegirAsesora =
    usuario?.rol === "DIRECCION" ||
    usuario?.rol === "ADMINISTRACION" ||
    usuario?.rol === "DIRECTOR";

  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [asesoras, setAsesoras] = useState<AsesoraContactoOpcion[]>([]);
  const [sucursalId, setSucursalId] = useState(sucursalInicialId);
  const [asesoraId, setAsesoraId] = useState("");
  const [tipoPrecio, setTipoPrecio] = useState<TipoPrecioLista>("PROMO");
  const [descargandoPdf, setDescargandoPdf] = useState(false);
  const [descargandoExcel, setDescargandoExcel] = useState(false);
  const [copiandoWa, setCopiandoWa] = useState(false);
  const [copiadoOk, setCopiadoOk] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    solicitarApi<Sucursal[]>("/api/sucursales")
      .then((res) => setSucursales(res))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!puedeElegirAsesora) return;
    solicitarApi<ListaPreciosRespuesta>("/api/catalogo/lista-precios?tipo_precio=PROMO")
      .then((res) => setAsesoras(res.asesoras_disponibles || []))
      .catch(() => {});
  }, [puedeElegirAsesora]);

  useEffect(() => {
    setSucursalId(sucursalInicialId);
  }, [sucursalInicialId]);

  const construirQuery = () => {
    const params = new URLSearchParams();
    params.set("tipo_precio", tipoPrecio);
    if (sucursalId) params.set("sucursal_id", sucursalId);
    if (categoria.trim()) params.set("categoria", categoria.trim());
    if (puedeElegirAsesora && asesoraId) params.set("asesora_id", asesoraId);
    return `?${params.toString()}`;
  };

  const descargarPdf = async () => {
    setDescargandoPdf(true);
    setErrorMsg(null);
    try {
      const sufijo = tipoPrecio === "REGULAR" ? "Regular" : "Promo";
      await descargarPdfApi(
        `/api/catalogo/lista-precios-pdf${construirQuery()}`,
        `Lista_Precios_MegaLaptop_${sufijo}.pdf`
      );
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Error al descargar el PDF."
      );
    } finally {
      setDescargandoPdf(false);
    }
  };

  const descargarExcel = async () => {
    setDescargandoExcel(true);
    setErrorMsg(null);
    try {
      const token = obtenerToken();
      const sufijo = tipoPrecio === "REGULAR" ? "Regular" : "Promo";
      const resp = await fetch(
        `${URL_BASE_API}/api/catalogo/lista-precios-excel${construirQuery()}`,
        {
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        }
      );
      if (!resp.ok) throw new Error("No se pudo descargar la lista en Excel.");
      const blob = await resp.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `Lista_Precios_MegaLaptop_${sufijo}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Error al descargar el Excel."
      );
    } finally {
      setDescargandoExcel(false);
    }
  };

  const copiarWhatsApp = async () => {
    setCopiandoWa(true);
    setErrorMsg(null);
    try {
      const lista = await solicitarApi<ListaPreciosRespuesta>(
        `/api/catalogo/lista-precios${construirQuery()}`
      );
      const texto = formatearWhatsAppListaPrecios(lista);
      const ok = await copiarTextoPortapapeles(texto);
      if (ok) {
        setCopiadoOk(true);
        setTimeout(() => setCopiadoOk(false), 2500);
      }
    } catch {
      setErrorMsg("No se pudo obtener la lista de precios para WhatsApp.");
    } finally {
      setCopiandoWa(false);
    }
  };

  return (
    <div className="bg-white/75 backdrop-blur-md border border-white/60 shadow-[0_8px_30px_rgb(0,0,0,0.04)] rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-wide text-brand-primary">
          Lista de Precios · Equipos Disponibles (LISTO)
        </p>
        <p className="text-xs text-neutral-500">
          Agrupada por Modelo y Características (sin seriales ni costos internos). Elige el tipo de precio:
        </p>
        {errorMsg && (
          <p className="text-xs text-red-600 mt-1 font-medium">{errorMsg}</p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {/* Selector de Tipo de Precio (Promo o Regular) */}
        <div
          className="inline-flex rounded-xl border border-neutral-200 bg-neutral-100/80 p-0.5"
          role="group"
          aria-label="Tipo de precio de la lista"
        >
          <button
            type="button"
            onClick={() => setTipoPrecio("PROMO")}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
              tipoPrecio === "PROMO"
                ? "bg-brand-primary text-white shadow-xs"
                : "text-neutral-600 hover:text-brand-ink"
            }`}
          >
            Precio Promo (USD)
          </button>
          <button
            type="button"
            onClick={() => setTipoPrecio("REGULAR")}
            className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors cursor-pointer ${
              tipoPrecio === "REGULAR"
                ? "bg-brand-ink text-white shadow-xs"
                : "text-neutral-600 hover:text-brand-ink"
            }`}
          >
            Precio Regular (USD / Bs)
          </button>
        </div>

        <select
          value={sucursalId}
          onChange={(e) => setSucursalId(e.target.value)}
          className="rounded-xl border border-neutral-200 bg-white/90 px-3 py-2 text-xs font-medium text-brand-ink focus:outline-none focus:ring-2 focus:ring-brand-primary/40"
          aria-label="Sucursal para lista de precios"
        >
          <option value="">Todas las sucursales</option>
          {sucursales.map((s) => (
            <option key={s.id} value={String(s.id)}>
              {s.nombre}
            </option>
          ))}
        </select>

        {puedeElegirAsesora && (
          <select
            value={asesoraId}
            onChange={(e) => setAsesoraId(e.target.value)}
            className="rounded-xl border border-neutral-200 bg-white/90 px-3 py-2 text-xs font-medium text-brand-ink focus:outline-none focus:ring-2 focus:ring-brand-primary/40"
            aria-label="Asesora de contacto"
          >
            <option value="">Asesora: Todas / Sede</option>
            {asesoras.map((a) => (
              <option key={a.id} value={String(a.id)}>
                {a.nombre}
                {a.telefono ? ` (${a.telefono})` : ""}
              </option>
            ))}
          </select>
        )}

        <button
          type="button"
          onClick={descargarPdf}
          disabled={descargandoPdf}
          className="inline-flex items-center gap-1.5 rounded-xl bg-brand-primary hover:bg-brand-secondary text-white px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-60"
        >
          {descargandoPdf ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <FileDown className="w-3.5 h-3.5" />
          )}
          PDF
        </button>

        <button
          type="button"
          onClick={() => void descargarExcel()}
          disabled={descargandoExcel}
          className="inline-flex items-center gap-1.5 rounded-xl border border-brand-primary/30 bg-sky-50 hover:bg-sky-100 text-brand-primary px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-60"
        >
          {descargandoExcel ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <FileSpreadsheet className="w-3.5 h-3.5" />
          )}
          Excel (.xlsx)
        </button>

        <button
          type="button"
          onClick={copiarWhatsApp}
          disabled={copiandoWa}
          className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 px-3.5 py-2 text-xs font-semibold transition-colors disabled:opacity-60"
        >
          {copiadoOk ? (
            <Check className="w-3.5 h-3.5 text-emerald-600" />
          ) : copiandoWa ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Copy className="w-3.5 h-3.5" />
          )}
          {copiadoOk ? "Lista copiada" : "Copiar Lista WhatsApp"}
        </button>
      </div>
    </div>
  );
}
