"use client";

import React, { useEffect, useState } from "react";
import { AlertCircle, Calculator, CheckCircle2, Cpu, X } from "lucide-react";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface Props {
  abierto: boolean;
  serial: string;
  modeloActual: string;
  onCerrar: () => void;
  onGuardado: (mensaje: string) => void;
}

const FAMILIAS_POR_MARCA: Record<string, { valor: string; etiqueta: string }[]> = {
  INTEL: [
    { valor: "CELERON_PENTIUM", etiqueta: "Celeron / Pentium" },
    { valor: "CORE_I3", etiqueta: "Core i3" },
    { valor: "CORE_I5", etiqueta: "Core i5" },
    { valor: "CORE_I7", etiqueta: "Core i7" },
  ],
  AMD: [
    { valor: "ATHLON_A_SERIES", etiqueta: "Athlon / A-Series" },
    { valor: "RYZEN_3", etiqueta: "Ryzen 3" },
    { valor: "RYZEN_5", etiqueta: "Ryzen 5" },
    { valor: "RYZEN_7", etiqueta: "Ryzen 7" },
  ],
};

const GENERACIONES_POR_FAMILIA: Record<string, string[]> = {
  CELERON_PENTIUM: ['13"', '14"', '15.6"'],
  CORE_I3: ["3ra", "4ta", "5ta", "6ta", "7ma", "8va", "9na", "10ma", "11va", "12va", "13va"],
  CORE_I5: ["3ra", "4ta", "5ta", "6ta", "7ma", "8va", "9na", "10ma", "11va", "12va", "13va"],
  CORE_I7: ["3ra", "4ta", "5ta", "6ta", "7ma", "8va", "9na", "10ma", "11va", "12va", "13va"],
  ATHLON_A_SERIES: ['13"', '14"', '15.6"'],
  RYZEN_3: ["2000", "3000", "4000", "5000", "6000/7020", "7000"],
  RYZEN_5: ["2000", "3000", "4000", "5000", "6000", "7000"],
  RYZEN_7: ["2000", "3000", "4000", "5000", "6000", "7000"],
};

interface PreviewTabulador {
  encontrado: boolean;
  precio_tabulador_usd: number | null;
  desglose?: {
    precio_base_cpu?: number;
    adicional_ssd?: number;
    adicional_ram?: number;
    adicional_pantalla?: number;
    adicional_serie_h?: number;
    adicional_tactil?: number;
    adicional_grafica?: number;
  };
}

export default function ModalFichaTecnicaTabulador({
  abierto,
  serial,
  modeloActual,
  onCerrar,
  onGuardado,
}: Props) {
  const [marcaCpu, setMarcaCpu] = useState<"INTEL" | "AMD">("INTEL");
  const [familiaCpu, setFamiliaCpu] = useState("CORE_I5");
  const [generacionCpu, setGeneracionCpu] = useState("8va");
  const [esSerieH, setEsSerieH] = useState(false);
  const [ramGb, setRamGb] = useState(8);
  const [tipoRam, setTipoRam] = useState<"DDR3" | "DDR4">("DDR4");
  const [ssdGb, setSsdGb] = useState(256);
  const [pantalla, setPantalla] = useState('14"');
  const [esTactil, setEsTactil] = useState(false);
  const [tieneGrafica, setTieneGrafica] = useState(false);
  const [preview, setPreview] = useState<PreviewTabulador | null>(null);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    const t = setTimeout(() => {
      solicitarApi<PreviewTabulador>("/api/tabulador-precios/calcular", {
        method: "POST",
        body: JSON.stringify({
          marca_cpu: marcaCpu,
          familia_cpu: familiaCpu,
          generacion_cpu: generacionCpu,
          es_serie_h: esSerieH,
          ram_gb: ramGb,
          tipo_ram: tipoRam,
          ssd_gb: ssdGb,
          pantalla_pulgadas: pantalla,
          es_tactil: esTactil,
          tiene_grafica_dedicada: tieneGrafica,
        }),
      })
        .then(setPreview)
        .catch(() => setPreview(null));
    }, 120);
    return () => clearTimeout(t);
  }, [
    abierto,
    marcaCpu,
    familiaCpu,
    generacionCpu,
    esSerieH,
    ramGb,
    tipoRam,
    ssdGb,
    pantalla,
    esTactil,
    tieneGrafica,
  ]);

  if (!abierto) return null;

  const cambiarMarca = (nueva: "INTEL" | "AMD") => {
    setMarcaCpu(nueva);
    const fam = nueva === "INTEL" ? "CORE_I5" : "RYZEN_5";
    setFamiliaCpu(fam);
    setGeneracionCpu(GENERACIONES_POR_FAMILIA[fam][0]);
    if (nueva === "AMD") setTipoRam("DDR4");
  };

  const cambiarFamilia = (nuevaFam: string) => {
    setFamiliaCpu(nuevaFam);
    const gens = GENERACIONES_POR_FAMILIA[nuevaFam] || [];
    if (gens.length > 0) setGeneracionCpu(gens[0]);
  };

  const manejarGuardar = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    try {
      const res = await solicitarApi<{
        serial: string;
        precio_venta_usd: number;
      }>(`/api/inventario/equipos/${encodeURIComponent(serial)}/ficha-tecnica`, {
        method: "PATCH",
        body: JSON.stringify({
          marca_cpu: marcaCpu,
          familia_cpu: familiaCpu,
          generacion_cpu: generacionCpu,
          es_serie_h: esSerieH,
          ram_gb: ramGb,
          tipo_ram: tipoRam,
          ssd_gb: ssdGb,
          pantalla_pulgadas: pantalla,
          es_tactil: esTactil,
          tiene_grafica_dedicada: tieneGrafica,
          ram: `${ramGb}GB ${tipoRam}`,
          almacenamiento: ssdGb >= 1000 ? "1TB SSD" : `${ssdGb}GB SSD`,
        }),
      });
      onGuardado(
        `Ficha técnica y Tabulador aplicados a ${res.serial} · Precio automático: ${formatearUsd(res.precio_venta_usd)}.`
      );
      onCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo guardar la ficha técnica."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-xl w-full p-6 shadow-xl space-y-4">
        <div className="flex items-start justify-between gap-2">
          <div>
            <h3 className="text-lg font-black text-[#152652] flex items-center gap-2">
              <Cpu className="w-5 h-5 text-[#1F3673]" />
              Ficha Técnica y Tabulador 2026 · {serial}
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">{modeloActual}</p>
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

        <form onSubmit={manejarGuardar} className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Marca CPU</label>
              <select
                value={marcaCpu}
                onChange={(e) => cambiarMarca(e.target.value as "INTEL" | "AMD")}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="INTEL">Intel</option>
                <option value="AMD">AMD</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Familia</label>
              <select
                value={familiaCpu}
                onChange={(e) => cambiarFamilia(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                {FAMILIAS_POR_MARCA[marcaCpu].map((f) => (
                  <option key={f.valor} value={f.valor}>
                    {f.etiqueta}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Generación / Serie
              </label>
              <select
                value={generacionCpu}
                onChange={(e) => setGeneracionCpu(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                {(GENERACIONES_POR_FAMILIA[familiaCpu] || []).map((g) => (
                  <option key={g} value={g}>
                    {g}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">RAM (GB)</label>
              <select
                value={ramGb}
                onChange={(e) => setRamGb(Number(e.target.value))}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                {[4, 8, 12, 16, 24, 32, 64].map((v) => (
                  <option key={v} value={v}>
                    {v} GB
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Tipo RAM</label>
              <select
                value={tipoRam}
                onChange={(e) => setTipoRam(e.target.value as "DDR3" | "DDR4")}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="DDR4">DDR4</option>
                <option value="DDR3">DDR3 / PC3L</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">SSD</label>
              <select
                value={ssdGb}
                onChange={(e) => setSsdGb(Number(e.target.value))}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value={128}>128 GB</option>
                <option value={256}>256 GB</option>
                <option value={512}>480 / 512 GB</option>
                <option value={1000}>1 TB</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">Pantalla</label>
              <select
                value={pantalla}
                onChange={(e) => setPantalla(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value='12.5"'>12.5&quot;</option>
                <option value='13"'>13&quot;</option>
                <option value='14"'>14&quot;</option>
                <option value='15.6"'>15.6&quot;</option>
                <option value='17.3"'>17.3&quot;</option>
              </select>
            </div>
          </div>

          <div className="flex flex-wrap gap-4 pt-1">
            <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={esSerieH}
                onChange={(e) => setEsSerieH(e.target.checked)}
              />
              Serie H / HQ / HK (+$10)
            </label>
            <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={esTactil}
                onChange={(e) => setEsTactil(e.target.checked)}
              />
              Pantalla Táctil (+$10)
            </label>
            <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={tieneGrafica}
                onChange={(e) => setTieneGrafica(e.target.checked)}
              />
              Gráfica Dedicada (+$20)
            </label>
          </div>

          {preview?.encontrado && preview.precio_tabulador_usd != null && (
            <div className="p-3.5 rounded-xl bg-[#EDF3FA] border border-[#1F3673]/25 space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-black uppercase text-[#1F3673] flex items-center gap-1.5">
                  <Calculator className="w-4 h-4" />
                  Precio Automático Tabulador 2026
                </span>
                <span className="text-xl font-black text-[#152652] tabular-nums">
                  {formatearUsd(preview.precio_tabulador_usd)}
                </span>
              </div>
              {preview.desglose && (
                <div className="flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-600">
                  <span>Base CPU: {formatearUsd(preview.desglose.precio_base_cpu || 0)}</span>
                  {(preview.desglose.adicional_ram || 0) > 0 && (
                    <span>RAM: +{formatearUsd(preview.desglose.adicional_ram || 0)}</span>
                  )}
                  {(preview.desglose.adicional_ssd || 0) > 0 && (
                    <span>SSD: +{formatearUsd(preview.desglose.adicional_ssd || 0)}</span>
                  )}
                  {(preview.desglose.adicional_pantalla || 0) > 0 && (
                    <span>Pantalla: +{formatearUsd(preview.desglose.adicional_pantalla || 0)}</span>
                  )}
                  {(preview.desglose.adicional_serie_h || 0) > 0 && (
                    <span>Serie H: +{formatearUsd(preview.desglose.adicional_serie_h || 0)}</span>
                  )}
                  {(preview.desglose.adicional_tactil || 0) > 0 && (
                    <span>Táctil: +{formatearUsd(preview.desglose.adicional_tactil || 0)}</span>
                  )}
                  {(preview.desglose.adicional_grafica || 0) > 0 && (
                    <span>GPU: +{formatearUsd(preview.desglose.adicional_grafica || 0)}</span>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onCerrar}
              className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-semibold cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold disabled:opacity-50 cursor-pointer"
            >
              <CheckCircle2 className="w-4 h-4" />
              {guardando ? "Guardando..." : "Guardar Ficha y Calcular Precio"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
