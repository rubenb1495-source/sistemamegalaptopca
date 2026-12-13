"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  Calculator,
  CheckCircle2,
  Cpu,
  Percent,
  RefreshCw,
  Save,
  ShieldAlert,
  SlidersHorizontal,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";

interface FilaCpu {
  id: number;
  marca_cpu: "INTEL" | "AMD";
  familia: string;
  generacion_serie: string;
  pantalla_base: string;
  equivalente_intel: string | null;
  ejemplos: string | null;
  precio_base_usd: number;
  activo: boolean;
}

interface AdicionalesTabulador {
  id: number;
  ssd_128: number;
  ssd_256: number;
  ssd_480_512: number;
  ssd_1tb: number;
  ram_bloque_8gb_ddr3: number;
  ram_bloque_8gb_ddr4: number;
  pantalla_12_5: number;
  pantalla_13: number;
  pantalla_14: number;
  pantalla_15_6: number;
  pantalla_17_3: number;
  pantalla_tactil: number;
  grafica_dedicada: number;
  procesador_serie_h: number;
  umbral_alerta_margen_pct: number;
}

const NOMBRES_FAMILIA: Record<string, string> = {
  CELERON_PENTIUM: "Intel Celeron / Pentium",
  CORE_I3: "Intel Core i3",
  CORE_I5: "Intel Core i5",
  CORE_I7: "Intel Core i7",
  ATHLON_A_SERIES: "AMD Athlon / A-Series",
  RYZEN_3: "AMD Ryzen 3",
  RYZEN_5: "AMD Ryzen 5",
  RYZEN_7: "AMD Ryzen 7",
};

export default function PaginaTabuladorPrecios() {
  const { usuario } = usarSesion();
  const esDireccion = usuario?.rol === "DIRECCION";

  const [filasCpu, setFilasCpu] = useState<FilaCpu[]>([]);
  const [adicionales, setAdicionales] = useState<AdicionalesTabulador | null>(null);
  const [marcaTab, setMarcaTab] = useState<"INTEL" | "AMD">("INTEL");
  const [preciosEdit, setPreciosEdit] = useState<Record<number, string>>({});
  const [guardandoCpuId, setGuardandoCpuId] = useState<number | null>(null);
  const [guardandoAdic, setGuardandoAdic] = useState(false);

  const [tipoAjuste, setTipoAjuste] = useState<"PORCENTAJE" | "MONTO_USD">("MONTO_USD");
  const [valorAjuste, setValorAjuste] = useState("10");
  const [marcaAjuste, setMarcaAjuste] = useState<"TODAS" | "INTEL" | "AMD">("TODAS");
  const [incluirAdicAjuste, setIncluirAdicAjuste] = useState(false);
  const [motivoAjuste, setMotivoAjuste] = useState("Actualización de mercado 2026");
  const [aplicandoAjuste, setAplicandoAjuste] = useState(false);

  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  const cargarTabulador = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const res = await solicitarApi<{
        cpu: FilaCpu[];
        adicionales: AdicionalesTabulador;
      }>("/api/tabulador-precios");
      setFilasCpu(res.cpu || []);
      setAdicionales(res.adicionales || null);
      const mapa: Record<number, string> = {};
      for (const f of res.cpu || []) {
        mapa[f.id] = String(f.precio_base_usd);
      }
      setPreciosEdit(mapa);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el tabulador de precios."
      );
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarTabulador();
  }, [cargarTabulador]);

  if (!esDireccion) {
    return (
      <div className="p-8 max-w-xl mx-auto mt-10 bg-white rounded-2xl border border-red-200 text-center space-y-3">
        <ShieldAlert className="w-10 h-10 text-red-600 mx-auto" />
        <h2 className="text-lg font-black text-[#152652]">Acceso Restringido</h2>
        <p className="text-sm text-slate-600">
          El panel del <strong>Tabulador de Precios 2026</strong> es exclusivo para{" "}
          <strong>DIRECCIÓN</strong>.
        </p>
      </div>
    );
  }

  const guardarFilaCpu = async (fila: FilaCpu) => {
    const val = Number(preciosEdit[fila.id]);
    if (!Number.isFinite(val) || val < 0) {
      setError("Ingresa un precio base válido.");
      return;
    }
    setGuardandoCpuId(fila.id);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{
        equipos_recalculados: number;
        equipos_manuales_preservados: number;
      }>(`/api/tabulador-precios/cpu/${fila.id}`, {
        method: "PUT",
        body: JSON.stringify({
          precio_base_usd: val,
          recalcular_inventario: true,
        }),
      });
      setExito(
        `Tarifa ${NOMBRES_FAMILIA[fila.familia] || fila.familia} (${fila.generacion_serie}) actualizada a ${formatearUsd(val)}. Recalculados ${res.equipos_recalculados} equipo(s); ${res.equipos_manuales_preservados} manual(es) preservados.`
      );
      await cargarTabulador();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo guardar la tarifa base."
      );
    } finally {
      setGuardandoCpuId(null);
    }
  };

  const guardarAdicionales = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!adicionales) return;
    setGuardandoAdic(true);
    setError(null);
    setExito(null);
    try {
      const res = await solicitarApi<{
        equipos_recalculados: number;
        equipos_manuales_preservados: number;
      }>("/api/tabulador-precios/adicionales", {
        method: "PUT",
        body: JSON.stringify({
          ...adicionales,
          recalcular_inventario: true,
        }),
      });
      setExito(
        `Reglas de adicionales y umbral de margen actualizados. Recalculados ${res.equipos_recalculados} equipo(s); ${res.equipos_manuales_preservados} manual(es) preservados.`
      );
      await cargarTabulador();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron guardar los adicionales."
      );
    } finally {
      setGuardandoAdic(false);
    }
  };

  const aplicarAjusteMasivo = async (e: React.FormEvent) => {
    e.preventDefault();
    const num = Number(valorAjuste);
    if (!Number.isFinite(num) || num === 0) {
      setError(
        tipoAjuste === "MONTO_USD"
          ? "Indica un monto en USD distinto de 0 (ej. 10 o -10)."
          : "Indica un porcentaje distinto de 0 (ej. 5 o -5)."
      );
      return;
    }
    setAplicandoAjuste(true);
    setError(null);
    setExito(null);
    try {
      const payload =
        tipoAjuste === "MONTO_USD"
          ? {
              tipo_ajuste: "MONTO_USD",
              monto_usd: num,
              marca_cpu: marcaAjuste,
              incluir_adicionales: incluirAdicAjuste,
              redondear_entero: false,
              motivo: motivoAjuste.trim() || "Ajuste global en USD de tabulador",
            }
          : {
              tipo_ajuste: "PORCENTAJE",
              porcentaje: num,
              marca_cpu: marcaAjuste,
              incluir_adicionales: incluirAdicAjuste,
              redondear_entero: true,
              motivo: motivoAjuste.trim() || "Ajuste global porcentual de tabulador",
            };
      const res = await solicitarApi<{ mensaje?: string }>(
        "/api/tabulador-precios/ajuste-porcentual",
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      );
      setExito(res.mensaje || "Ajuste global aplicado.");
      await cargarTabulador();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo aplicar el ajuste masivo."
      );
    } finally {
      setAplicandoAjuste(false);
    }
  };

  const filasVisibles = filasCpu.filter((f) => f.marca_cpu === marcaTab);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-black text-[#152652] flex items-center gap-2">
            <Calculator className="w-6 h-6 text-[#1F3673]" />
            Tabulador de Precios 2026 (Motor Automático)
          </h1>
          <p className="text-sm text-slate-500">
            Precio base para configuración <strong>8 GB RAM · 128 GB SSD · Pantalla 14&quot;</strong>.
            Los cambios recalculan automáticamente equipos sin candado manual.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void cargarTabulador()}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-bold text-[#152652] cursor-pointer"
        >
          <RefreshCw className={`w-4 h-4 ${cargando ? "animate-spin" : ""}`} />
          Refrescar
        </button>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-sm font-semibold text-red-700 flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-sm font-semibold text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* Ajuste Masivo */}
      <form
        onSubmit={aplicarAjusteMasivo}
        className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Percent className="w-4 h-4 text-[#0FA8E0]" />
            <h2 className="text-sm font-black uppercase tracking-wide text-[#152652]">
              Ajuste Masivo (% o Monto Fijo USD) + Recálculo Automático
            </h2>
          </div>
          <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-xl">
            <button
              type="button"
              onClick={() => {
                setTipoAjuste("MONTO_USD");
                setValorAjuste("10");
              }}
              className={`px-3 py-1 rounded-lg text-xs font-black cursor-pointer transition-colors ${
                tipoAjuste === "MONTO_USD"
                  ? "bg-[#1F3673] text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Monto Fijo ($ USD)
            </button>
            <button
              type="button"
              onClick={() => {
                setTipoAjuste("PORCENTAJE");
                setValorAjuste("5");
              }}
              className={`px-3 py-1 rounded-lg text-xs font-black cursor-pointer transition-colors ${
                tipoAjuste === "PORCENTAJE"
                  ? "bg-[#1F3673] text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Porcentaje (%)
            </button>
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-5 gap-3 items-end">
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              {tipoAjuste === "MONTO_USD" ? "Monto Fijo ($ USD)" : "Ajuste (%)"}
            </label>
            <input
              type="number"
              step={tipoAjuste === "MONTO_USD" ? "1" : "0.5"}
              value={valorAjuste}
              onChange={(e) => setValorAjuste(e.target.value)}
              placeholder={tipoAjuste === "MONTO_USD" ? "+10 o -10" : "+5 o -5"}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-bold"
            />
          </div>
          <div>
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Alcance Marca
            </label>
            <select
              value={marcaAjuste}
              onChange={(e) => setMarcaAjuste(e.target.value as "TODAS" | "INTEL" | "AMD")}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="TODAS">Intel + AMD</option>
              <option value="INTEL">Solo Intel</option>
              <option value="AMD">Solo AMD</option>
            </select>
          </div>
          <div className="sm:col-span-2">
            <label className="block text-xs font-bold text-slate-700 mb-1">
              Motivo (auditoría)
            </label>
            <input
              type="text"
              value={motivoAjuste}
              onChange={(e) => setMotivoAjuste(e.target.value)}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={aplicandoAjuste}
            className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-black cursor-pointer disabled:opacity-50"
          >
            {aplicandoAjuste ? "Aplicando..." : "Aplicar Ajuste Global"}
          </button>
        </div>
        <label className="inline-flex items-center gap-2 text-xs text-slate-600 cursor-pointer">
          <input
            type="checkbox"
            checked={incluirAdicAjuste}
            onChange={(e) => setIncluirAdicAjuste(e.target.checked)}
          />
          Aplicar también a los montos adicionales (SSD, RAM, pantalla, táctil, gráfica, Serie H)
        </label>
      </form>

      {/* Tabla Precios Base CPU */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="p-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Cpu className="w-4 h-4 text-[#1F3673]" />
            <h2 className="text-sm font-black uppercase text-[#152652]">
              Precios Base por Procesador (8 GB RAM · 128 GB SSD · 14&quot;)
            </h2>
          </div>
          <div className="flex items-center gap-1.5 bg-slate-100 p-1 rounded-xl">
            <button
              type="button"
              onClick={() => setMarcaTab("INTEL")}
              className={`px-3 py-1.5 rounded-lg text-xs font-black cursor-pointer transition-colors ${
                marcaTab === "INTEL"
                  ? "bg-[#1F3673] text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Intel ({filasCpu.filter((f) => f.marca_cpu === "INTEL").length})
            </button>
            <button
              type="button"
              onClick={() => setMarcaTab("AMD")}
              className={`px-3 py-1.5 rounded-lg text-xs font-black cursor-pointer transition-colors ${
                marcaTab === "AMD"
                  ? "bg-[#0FA8E0] text-white"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              AMD Ryzen / Athlon ({filasCpu.filter((f) => f.marca_cpu === "AMD").length})
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500">
              <tr>
                <th className="px-4 py-3 text-left">Familia</th>
                <th className="px-4 py-3 text-left">Generación / Serie</th>
                <th className="px-4 py-3 text-left">Pantalla Base</th>
                {marcaTab === "AMD" && (
                  <th className="px-4 py-3 text-left">Equiv. Intel</th>
                )}
                <th className="px-4 py-3 text-left">Ejemplos</th>
                <th className="px-4 py-3 text-right">Precio Base (USD)</th>
                <th className="px-4 py-3 text-right">Acción</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filasVisibles.map((f) => (
                <tr key={f.id} className="hover:bg-slate-50/70">
                  <td className="px-4 py-2.5 font-bold text-[#152652]">
                    {NOMBRES_FAMILIA[f.familia] || f.familia}
                  </td>
                  <td className="px-4 py-2.5 font-mono font-bold text-[#1F3673]">
                    {f.generacion_serie}
                  </td>
                  <td className="px-4 py-2.5 text-slate-600">{f.pantalla_base}</td>
                  {marcaTab === "AMD" && (
                    <td className="px-4 py-2.5 text-xs text-slate-500">
                      {f.equivalente_intel || "—"}
                    </td>
                  )}
                  <td className="px-4 py-2.5 text-xs text-slate-500">
                    {f.ejemplos || "—"}
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <input
                      type="number"
                      step="1"
                      min="0"
                      value={preciosEdit[f.id] ?? String(f.precio_base_usd)}
                      onChange={(e) =>
                        setPreciosEdit((prev) => ({ ...prev, [f.id]: e.target.value }))
                      }
                      className="w-24 px-2.5 py-1 rounded-lg border border-slate-300 text-right font-bold text-[#152652]"
                    />
                  </td>
                  <td className="px-4 py-2.5 text-right">
                    <button
                      type="button"
                      disabled={guardandoCpuId === f.id}
                      onClick={() => void guardarFilaCpu(f)}
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer disabled:opacity-40 transition-colors"
                    >
                      <Save className="w-3.5 h-3.5" />
                      {guardandoCpuId === f.id ? "..." : "Guardar"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Tabla Adicionales */}
      {adicionales && (
        <form
          onSubmit={guardarAdicionales}
          className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <SlidersHorizontal className="w-4 h-4 text-[#0FA8E0]" />
              <h2 className="text-sm font-black uppercase text-[#152652]">
                Adicionales Acumulables y Alerta Pasiva de Margen
              </h2>
            </div>
            <button
              type="submit"
              disabled={guardandoAdic}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-black cursor-pointer disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" />
              {guardandoAdic ? "Guardando..." : "Guardar Adicionales"}
            </button>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-5 gap-3">
            {(
              [
                ["ssd_128", "SSD 128 GB ($)"],
                ["ssd_256", "SSD 256 GB (+$)"],
                ["ssd_480_512", "SSD 480/512 GB (+$)"],
                ["ssd_1tb", "SSD 1 TB (+$)"],
                ["ram_bloque_8gb_ddr3", "+8 GB DDR3 (+$)"],
                ["ram_bloque_8gb_ddr4", "+8 GB DDR4 (+$)"],
                ["pantalla_12_5", 'Pantalla 12.5" (+$)'],
                ["pantalla_13", 'Pantalla 13" (+$)'],
                ["pantalla_14", 'Pantalla 14" (+$)'],
                ["pantalla_15_6", 'Pantalla 15.6" (+$)'],
                ["pantalla_17_3", 'Pantalla 17.3" (+$)'],
                ["pantalla_tactil", "Pantalla Táctil (+$)"],
                ["grafica_dedicada", "Gráfica Dedicada (+$)"],
                ["procesador_serie_h", "Serie H / HQ / HK (+$)"],
                ["umbral_alerta_margen_pct", "Umbral Alerta Margen (%)"],
              ] as const
            ).map(([campo, etiqueta]) => (
              <div key={campo}>
                <label className="block text-[11px] font-bold text-slate-600 mb-1">
                  {etiqueta}
                </label>
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  value={adicionales[campo]}
                  onChange={(e) =>
                    setAdicionales((prev) =>
                      prev ? { ...prev, [campo]: Number(e.target.value) } : prev
                    )
                  }
                  className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-sm font-bold text-[#152652]"
                />
              </div>
            ))}
          </div>
        </form>
      )}
    </div>
  );
}
