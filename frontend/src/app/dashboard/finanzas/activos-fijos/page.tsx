"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRightLeft,
  Building2,
  CheckCircle2,
  Download,
  Edit3,
  FileSpreadsheet,
  FileText,
  Loader2,
  Package,
  Plus,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import {
  ErrorApi,
  esRolAdministrativo,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
} from "@/servicios/api";

import { usarAutoRefresco } from "@/lib/autoSync";
interface SucursalSimple {
  id: number;
  nombre: string;
}

interface ResumenSucursal {
  sucursal_id: number;
  sucursal: string;
  cantidad_registros: number;
  cantidad_unidades: number;
  valor_total_usd: number;
}

interface ActivoFijoItem {
  id: number;
  codigo_activo: string;
  sucursal_id: number | null;
  sucursal: string;
  ubicacion_interna: string;
  categoria: string;
  descripcion: string;
  marca: string;
  modelo: string;
  serial: string;
  cantidad: number;
  costo_unitario_usd: number;
  valor_total_usd: number;
  estado: "OPERATIVO" | "EN_MANTENIMIENTO" | "DANADO" | "DESINCORPORADO";
  fecha_adquisicion: string | null;
  responsable: string;
  es_apertura_inicial: boolean;
  observaciones: string;
}

interface RespuestaActivos {
  resumen: {
    total_registros: number;
    total_unidades: number;
    valor_total_usd: number;
    por_sucursal: ResumenSucursal[];
  };
  sucursales: SucursalSimple[];
  categorias: string[];
  estados: string[];
  items: ActivoFijoItem[];
}

interface FilaPreviewAF {
  fila: number;
  valida: boolean;
  errores: string[];
  sucursal_id: number | null;
  sucursal: string;
  ubicacion_interna: string;
  codigo_activo: string;
  categoria: string;
  descripcion: string;
  marca: string;
  modelo: string;
  serial: string;
  cantidad: number;
  costo_unitario_usd: number;
  valor_total_usd: number;
  estado: "OPERATIVO" | "EN_MANTENIMIENTO" | "DANADO" | "DESINCORPORADO";
  fecha_adquisicion: string;
  responsable: string;
  observaciones: string;
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

const URL_BASE_API =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/+$/, "") ||
  process.env.NEXT_PUBLIC_URL_API_PYTHON?.replace(/\/+$/, "") ||
  "http://localhost:8000";

const ETIQUETA_CAT: Record<string, string> = {
  MOBILIARIO_EQUIPO: "Mobiliario y Equipo",
  COMPUTACION_OFICINA: "Computación de Oficina",
  HERRAMIENTAS_TALLER: "Herramientas de Taller",
  AIRE_REFRIGERACION: "Aire y Refrigeración",
  SEGURIDAD_CAMARAS: "Seguridad y Cámaras",
  TV_SENALIZACION: "TV y Señalización",
  VEHICULOS: "Vehículos",
  OTROS: "Otros",
};

async function descargarAuth(ruta: string, nombre: string, abrirPestana = false) {
  const token = obtenerToken();
  const res = await fetch(`${URL_BASE_API}${ruta}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) throw new Error("No se pudo descargar el documento.");
  const blob = await res.blob();
  const url = window.URL.createObjectURL(blob);
  if (abrirPestana) {
    window.open(url, "_blank", "noopener,noreferrer");
    setTimeout(() => window.URL.revokeObjectURL(url), 60000);
    return;
  }
  const a = document.createElement("a");
  a.href = url;
  a.download = nombre;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.URL.revokeObjectURL(url);
}

export default function PaginaActivosFijos() {
  const { usuario } = usarSesion();
  const esAdmin = usuario ? esRolAdministrativo(usuario.rol) : false;

  const [data, setData] = useState<RespuestaActivos | null>(null);
  const [instrumentos, setInstrumentos] = useState<InstrumentoSimple[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Filtros
  const [fSucursal, setFSucursal] = useState("");
  const [fCategoria, setFCategoria] = useState("");
  const [fEstado, setFEstado] = useState("");
  const [busqueda, setBusqueda] = useState("");

  // Modal Alta / Edición
  const [modalForm, setModalForm] = useState(false);
  const [editando, setEditando] = useState<ActivoFijoItem | null>(null);
  const [esApertura, setEsApertura] = useState(true);
  const [sucursalId, setSucursalId] = useState("");
  const [ubicacionInterna, setUbicacionInterna] = useState("");
  const [codigoActivo, setCodigoActivo] = useState("");
  const [categoria, setCategoria] = useState("MOBILIARIO_EQUIPO");
  const [descripcion, setDescripcion] = useState("");
  const [marca, setMarca] = useState("");
  const [modelo, setModelo] = useState("");
  const [serial, setSerial] = useState("");
  const [cantidad, setCantidad] = useState("1");
  const [costoUnit, setCostoUnit] = useState("");
  const [estado, setEstado] = useState<ActivoFijoItem["estado"]>("OPERATIVO");
  const [fechaAdq, setFechaAdq] = useState(fechaHoyCaracas());
  const [responsable, setResponsable] = useState("");
  const [observaciones, setObservaciones] = useState("");
  const [instrumentoPagoId, setInstrumentoPagoId] = useState("");
  const [cxpProveedores, setCxpProveedores] = useState(false);
  const [guardando, setGuardando] = useState(false);

  // Modal Traslado
  const [trasladando, setTrasladando] = useState<ActivoFijoItem | null>(null);
  const [destSucId, setDestSucId] = useState("");
  const [destUbic, setDestUbic] = useState("");
  const [destResp, setDestResp] = useState("");
  const [motivoTras, setMotivoTras] = useState("");
  const [enviandoTras, setEnviandoTras] = useState(false);

  // Modal Baja
  const [dandoBaja, setDandoBaja] = useState<ActivoFijoItem | null>(null);
  const [motivoBaja, setMotivoBaja] = useState("");

  // Modal Carga Masiva Excel
  const [modalMasivo, setModalMasivo] = useState(false);
  const [archivoMasivo, setArchivoMasivo] = useState<File | null>(null);
  const [previewData, setPreviewData] = useState<{
    total_filas: number;
    validas: number;
    con_errores: number;
    valor_total_usd: number;
    filas: FilaPreviewAF[];
  } | null>(null);
  const [procesandoMasivo, setProcesandoMasivo] = useState(false);

  const cargar = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const p = new URLSearchParams();
      if (fSucursal) p.set("sucursal_id", fSucursal);
      if (fCategoria) p.set("categoria", fCategoria);
      if (fEstado) p.set("estado", fEstado);
      if (busqueda.trim()) p.set("q", busqueda.trim());
      const qs = p.toString() ? `?${p.toString()}` : "";
      const [rAct, rInst] = await Promise.all([
        solicitarApi<RespuestaActivos>(`/api/activos-fijos${qs}`),
        solicitarApi<InstrumentoSimple[]>(
          "/api/finanzas/instrumentos?solo_liquidos=true"
        ).catch(() => []),
      ]);
      setData(rAct);
      setInstrumentos(rInst);
      if (rAct.sucursales.length > 0 && !sucursalId) {
        setSucursalId(String(rAct.sucursales[0].id));
      }
      if (rInst.length > 0 && !instrumentoPagoId) {
        setInstrumentoPagoId(String(rInst[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el inventario de activos fijos."
      );
    } finally {
      setCargando(false);
    }
  }, [fSucursal, fCategoria, fEstado, busqueda, sucursalId, instrumentoPagoId]);

  useEffect(() => {
    if (esAdmin) void cargar();
  }, [esAdmin, cargar]);

  usarAutoRefresco(cargar);

  if (!esAdmin) {
    return (
      <div className="rounded-2xl border border-amber-200 bg-amber-50 p-6 text-xs font-bold text-amber-900">
        Acceso restringido: el Inventario de Activos Fijos es exclusivo de Dirección y Administración.
      </div>
    );
  }

  const abrirNuevo = () => {
    setEditando(null);
    setEsApertura(true);
    setCodigoActivo("");
    setUbicacionInterna("");
    setCategoria("MOBILIARIO_EQUIPO");
    setDescripcion("");
    setMarca("");
    setModelo("");
    setSerial("");
    setCantidad("1");
    setCostoUnit("");
    setEstado("OPERATIVO");
    setFechaAdq(fechaHoyCaracas());
    setResponsable("");
    setObservaciones("");
    setCxpProveedores(false);
    setModalForm(true);
  };

  const abrirEditar = (a: ActivoFijoItem) => {
    setEditando(a);
    setSucursalId(a.sucursal_id ? String(a.sucursal_id) : "");
    setUbicacionInterna(a.ubicacion_interna);
    setCodigoActivo(a.codigo_activo);
    setCategoria(a.categoria);
    setDescripcion(a.descripcion);
    setMarca(a.marca);
    setModelo(a.modelo);
    setSerial(a.serial);
    setCantidad(String(a.cantidad));
    setCostoUnit(String(a.costo_unitario_usd));
    setEstado(a.estado);
    setFechaAdq(a.fecha_adquisicion || fechaHoyCaracas());
    setResponsable(a.responsable);
    setObservaciones(a.observaciones);
    setModalForm(true);
  };

  const guardarActivo = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardando(true);
    setError(null);
    setExito(null);
    try {
      if (editando) {
        await solicitarApi(`/api/activos-fijos/${editando.id}`, {
          method: "PATCH",
          body: JSON.stringify({
            ubicacion_interna: ubicacionInterna.trim(),
            categoria,
            descripcion: descripcion.trim(),
            marca: marca.trim(),
            modelo: modelo.trim(),
            serial: serial.trim(),
            cantidad: Number(cantidad || 1),
            costo_unitario_usd: Number(costoUnit || 0),
            estado,
            responsable: responsable.trim(),
            observaciones: observaciones.trim(),
          }),
        });
        setExito(`Activo ${editando.codigo_activo} actualizado correctamente.`);
      } else {
        const res = await solicitarApi<{ codigo_activo: string }>(
          "/api/activos-fijos",
          {
            method: "POST",
            body: JSON.stringify({
              codigo_activo: codigoActivo.trim(),
              sucursal_id: Number(sucursalId),
              ubicacion_interna: ubicacionInterna.trim(),
              categoria,
              descripcion: descripcion.trim(),
              marca: marca.trim(),
              modelo: modelo.trim(),
              serial: serial.trim(),
              cantidad: Number(cantidad || 1),
              costo_unitario_usd: Number(costoUnit || 0),
              estado,
              fecha_adquisicion: fechaAdq || undefined,
              responsable: responsable.trim(),
              es_apertura_inicial: esApertura,
              instrumento_pago_id:
                !esApertura && !cxpProveedores && instrumentoPagoId
                  ? Number(instrumentoPagoId)
                  : null,
              cxp_proveedores: !esApertura && cxpProveedores,
              observaciones: observaciones.trim(),
            }),
          }
        );
        setExito(
          `Activo ${res.codigo_activo} registrado y contabilizado automáticamente en 1.2.01.`
        );
      }
      setModalForm(false);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error al guardar el activo fijo."
      );
    } finally {
      setGuardando(false);
    }
  };

  const ejecutarTraslado = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!trasladando) return;
    setEnviandoTras(true);
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/activos-fijos/${trasladando.id}/trasladar`, {
        method: "POST",
        body: JSON.stringify({
          sucursal_destino_id: Number(destSucId),
          ubicacion_interna: destUbic.trim() || undefined,
          responsable: destResp.trim() || undefined,
          motivo: motivoTras.trim(),
        }),
      });
      setExito(
        `Activo ${trasladando.codigo_activo} trasladado correctamente. Puedes imprimir el comprobante PDF.`
      );
      const idPdf = trasladando.id;
      setTrasladando(null);
      await cargar();
      void descargarAuth(
        `/api/activos-fijos/${idPdf}/traslado-pdf`,
        `traslado_activo_${idPdf}.pdf`,
        true
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo trasladar el activo."
      );
    } finally {
      setEnviandoTras(false);
    }
  };

  const confirmarBaja = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!dandoBaja) return;
    setGuardando(true);
    setError(null);
    try {
      await solicitarApi(`/api/activos-fijos/${dandoBaja.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          estado: "DESINCORPORADO",
          motivo: motivoBaja.trim(),
        }),
      });
      setExito(`Activo ${dandoBaja.codigo_activo} desincorporado y contabilizado.`);
      setDandoBaja(null);
      setMotivoBaja("");
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo dar de baja el activo."
      );
    } finally {
      setGuardando(false);
    }
  };

  const previsualizarExcel = async () => {
    if (!archivoMasivo) return;
    setProcesandoMasivo(true);
    setError(null);
    try {
      const fd = new FormData();
      fd.append("archivo", archivoMasivo);
      const token = obtenerToken();
      const res = await fetch(`${URL_BASE_API}/api/activos-fijos/importar/preview`, {
        method: "POST",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        body: fd,
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Error al validar archivo.");
      setPreviewData(json);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error al leer Excel.");
    } finally {
      setProcesandoMasivo(false);
    }
  };

  const confirmarCargaMasiva = async () => {
    if (!previewData) return;
    const validas = previewData.filas.filter((f) => f.valida);
    if (validas.length === 0) return;
    setProcesandoMasivo(true);
    setError(null);
    try {
      const res = await solicitarApi<{ insertados: number; valor_total_usd: number }>(
        "/api/activos-fijos/importar/confirmar",
        {
          method: "POST",
          body: JSON.stringify({ filas: validas }),
        }
      );
      setExito(
        `Carga masiva completada: ${res.insertados} activos registrados (${formatearUsd(
          res.valor_total_usd
        )}) con asiento de apertura cuadrado.`
      );
      setModalMasivo(false);
      setPreviewData(null);
      setArchivoMasivo(null);
      await cargar();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "Error al confirmar carga masiva."
      );
    } finally {
      setProcesandoMasivo(false);
    }
  };

  const resumen = data?.resumen;
  const sucursales = data?.sucursales || [];

  return (
    <div className="space-y-5">
      {/* Cabecera */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-black text-[#152652] flex items-center gap-2">
            <Building2 className="w-5 h-5 text-[#0FA8E0]" />
            Inventario de Activos Fijos por Tienda y Almacén
          </h1>
          <p className="text-xs text-slate-600 mt-0.5">
            Propiedad, Planta y Equipo (1.2.01) — Control patrimonial por sede, carga masiva Excel, traslados y Actas PDF.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={abrirNuevo}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer"
          >
            <Plus className="w-4 h-4" />
            Registrar Activo
          </button>
          <button
            type="button"
            onClick={() =>
              void descargarAuth(
                "/api/activos-fijos/plantilla-excel",
                "Plantilla_Activos_Fijos.xlsx"
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-bold cursor-pointer"
          >
            <Download className="w-4 h-4 text-[#1F3673]" />
            Plantilla Excel
          </button>
          <button
            type="button"
            onClick={() => {
              setPreviewData(null);
              setArchivoMasivo(null);
              setModalMasivo(true);
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-sky-50 border border-[#1F3673]/30 text-[#1F3673] hover:bg-sky-100 text-xs font-bold cursor-pointer"
          >
            <Upload className="w-4 h-4" />
            Carga Masiva Excel
          </button>
          <button
            type="button"
            onClick={() => {
              const qs = fSucursal ? `?sucursal_id=${fSucursal}` : "";
              void descargarAuth(
                `/api/activos-fijos/acta-pdf${qs}`,
                "Acta_Activos_Fijos.pdf",
                true
              );
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-[#1F3673] text-xs font-bold cursor-pointer"
          >
            <FileText className="w-4 h-4" />
            Imprimir Acta PDF
          </button>
          <button
            type="button"
            onClick={() => {
              const p = new URLSearchParams();
              if (fSucursal) p.set("sucursal_id", fSucursal);
              if (fCategoria) p.set("categoria", fCategoria);
              if (fEstado) p.set("estado", fEstado);
              const qs = p.toString() ? `?${p.toString()}` : "";
              void descargarAuth(
                `/api/activos-fijos/reporte-excel${qs}`,
                "MegaLaptop_Activos_Fijos.xlsx"
              );
            }}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100 text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" />
            Exportar Excel
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-semibold text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {/* KPIs Globales + Por Sede/Almacén */}
      {resumen && (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 border-t-2 border-t-[#1F3673]">
            <p className="text-[10px] font-bold uppercase text-slate-500">
              Total Activos Vigentes
            </p>
            <p className="text-2xl font-black text-[#152652] mt-1">
              {resumen.total_unidades}
            </p>
            <p className="text-[11px] text-slate-500">
              {resumen.total_registros} fichas registradas
            </p>
          </div>
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50/70 p-4 border-t-2 border-t-emerald-600">
            <p className="text-[10px] font-bold uppercase text-emerald-800">
              Valor Total Activos Fijos
            </p>
            <p className="text-2xl font-black text-emerald-900 mt-1 cifra-tabular">
              {formatearUsd(resumen.valor_total_usd)}
            </p>
            <p className="text-[11px] text-emerald-700">Cuenta 1.2.01 Balance</p>
          </div>
          {resumen.por_sucursal.map((s) => (
            <button
              key={s.sucursal_id}
              type="button"
              onClick={() =>
                setFSucursal(
                  fSucursal === String(s.sucursal_id) ? "" : String(s.sucursal_id)
                )
              }
              className={`text-left rounded-2xl border p-4 transition cursor-pointer ${
                fSucursal === String(s.sucursal_id)
                  ? "border-[#1F3673] bg-[#EDF3FA]"
                  : "border-slate-200 bg-white hover:bg-slate-50"
              }`}
            >
              <p className="text-[10px] font-bold uppercase text-[#1F3673] truncate">
                {s.sucursal}
              </p>
              <p className="text-xl font-black text-[#152652] mt-1 cifra-tabular">
                {formatearUsd(s.valor_total_usd)}
              </p>
              <p className="text-[11px] text-slate-500">
                {s.cantidad_unidades} und · {s.cantidad_registros} fichas
              </p>
            </button>
          ))}
        </div>
      )}

      {/* Filtros */}
      <div className="rounded-2xl border border-slate-200 bg-white p-3.5 grid grid-cols-1 sm:grid-cols-4 gap-2.5 text-xs">
        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={busqueda}
            onChange={(e) => setBusqueda(e.target.value)}
            placeholder="Buscar código, descripción, serial..."
            className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300"
          />
        </div>
        <select
          value={fSucursal}
          onChange={(e) => setFSucursal(e.target.value)}
          className="px-3 py-2 rounded-xl border border-slate-300 bg-white font-semibold"
        >
          <option value="">Todas las Tiendas y Almacenes</option>
          {sucursales.map((s) => (
            <option key={s.id} value={String(s.id)}>
              {s.nombre}
            </option>
          ))}
        </select>
        <select
          value={fCategoria}
          onChange={(e) => setFCategoria(e.target.value)}
          className="px-3 py-2 rounded-xl border border-slate-300 bg-white font-semibold"
        >
          <option value="">Todas las Categorías</option>
          {(data?.categorias || []).map((c) => (
            <option key={c} value={c}>
              {ETIQUETA_CAT[c] || c}
            </option>
          ))}
        </select>
        <select
          value={fEstado}
          onChange={(e) => setFEstado(e.target.value)}
          className="px-3 py-2 rounded-xl border border-slate-300 bg-white font-semibold"
        >
          <option value="">Todos los Estados</option>
          {(data?.estados || []).map((e) => (
            <option key={e} value={e}>
              {e}
            </option>
          ))}
        </select>
      </div>

      {/* Tabla */}
      <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden">
        {cargando ? (
          <div className="py-12 flex items-center justify-center gap-2 text-xs text-slate-500">
            <Loader2 className="w-4 h-4 animate-spin text-[#1F3673]" />
            Cargando activos fijos...
          </div>
        ) : !data || data.items.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-500">
            <Package className="w-8 h-8 text-slate-300 mx-auto mb-2" />
            No hay activos fijos registrados con los filtros actuales.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-[11px] uppercase text-slate-500 border-b border-slate-200">
                <tr>
                  <th className="px-4 py-3">Código / Sede</th>
                  <th className="px-4 py-3">Activo / Categoría</th>
                  <th className="px-4 py-3">Ubicación / Responsable</th>
                  <th className="px-4 py-3 text-right">Cant.</th>
                  <th className="px-4 py-3 text-right">Valor Total</th>
                  <th className="px-4 py-3">Estado</th>
                  <th className="px-4 py-3 text-right">Acciones</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.items.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5">
                      <p className="font-mono font-black text-[#1F3673]">
                        {a.codigo_activo}
                      </p>
                      <p className="text-[11px] text-slate-500">{a.sucursal}</p>
                    </td>
                    <td className="px-4 py-2.5">
                      <p className="font-bold text-slate-800">{a.descripcion}</p>
                      <p className="text-[10px] text-slate-500">
                        {ETIQUETA_CAT[a.categoria] || a.categoria}
                        {a.marca ? ` · ${a.marca}` : ""}
                        {a.modelo ? ` ${a.modelo}` : ""}
                        {a.serial ? ` · SN: ${a.serial}` : ""}
                      </p>
                    </td>
                    <td className="px-4 py-2.5">
                      <p className="font-semibold text-slate-700">
                        {a.ubicacion_interna || "—"}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        {a.responsable || "Sin responsable"}
                      </p>
                    </td>
                    <td className="px-4 py-2.5 text-right font-bold">
                      {a.cantidad}
                    </td>
                    <td className="px-4 py-2.5 text-right font-black text-[#152652] cifra-tabular">
                      {formatearUsd(a.valor_total_usd)}
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          a.estado === "OPERATIVO"
                            ? "bg-emerald-100 text-emerald-800"
                            : a.estado === "DESINCORPORADO"
                            ? "bg-slate-200 text-slate-600"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {a.estado}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-right space-x-1 whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => abrirEditar(a)}
                        className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 hover:bg-slate-100 text-slate-700 font-bold cursor-pointer"
                      >
                        <Edit3 className="w-3 h-3" />
                        Editar
                      </button>
                      {a.estado !== "DESINCORPORADO" && (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              setTrasladando(a);
                              const otra = sucursales.find(
                                (s) => s.id !== a.sucursal_id
                              );
                              setDestSucId(otra ? String(otra.id) : "");
                              setDestUbic(a.ubicacion_interna);
                              setDestResp(a.responsable);
                              setMotivoTras("");
                            }}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-[#EDF3FA] text-[#1F3673] hover:bg-sky-100 font-bold cursor-pointer"
                          >
                            <ArrowRightLeft className="w-3 h-3" />
                            Trasladar
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setDandoBaja(a);
                              setMotivoBaja("");
                            }}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-red-50 text-red-700 hover:bg-red-100 font-bold cursor-pointer"
                          >
                            <Trash2 className="w-3 h-3" />
                            Baja
                          </button>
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

      {/* Modal Alta / Edición */}
      {modalForm && (
        <div className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full shadow-2xl border border-slate-200 overflow-hidden max-h-[92vh] overflow-y-auto">
            <div className="bg-[#1F3673] text-white px-5 py-3.5 flex items-center justify-between">
              <span className="font-black text-sm">
                {editando
                  ? `Editar Activo ${editando.codigo_activo}`
                  : "Registrar Nuevo Activo Fijo"}
              </span>
              <button
                type="button"
                onClick={() => setModalForm(false)}
                className="text-white/80 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={guardarActivo} className="p-5 space-y-3 text-xs">
              {!editando && (
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setEsApertura(true)}
                    className={`py-2 rounded-xl font-bold border cursor-pointer ${
                      esApertura
                        ? "bg-[#1F3673] text-white border-[#1F3673]"
                        : "bg-white text-slate-700 border-slate-300"
                    }`}
                  >
                    Existente / Apertura (Capital Inicial)
                  </button>
                  <button
                    type="button"
                    onClick={() => setEsApertura(false)}
                    className={`py-2 rounded-xl font-bold border cursor-pointer ${
                      !esApertura
                        ? "bg-[#1F3673] text-white border-[#1F3673]"
                        : "bg-white text-slate-700 border-slate-300"
                    }`}
                  >
                    Compra Nueva (Caja / Banco / CxP)
                  </button>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Tienda / Almacén *
                  </label>
                  <select
                    required
                    disabled={!!editando}
                    value={sucursalId}
                    onChange={(e) => setSucursalId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
                  >
                    {sucursales.map((s) => (
                      <option key={s.id} value={String(s.id)}>
                        {s.nombre}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Ubicación Interna
                  </label>
                  <input
                    type="text"
                    value={ubicacionInterna}
                    onChange={(e) => setUbicacionInterna(e.target.value)}
                    placeholder="Ej. Caja, Vitrina, Mesón Taller..."
                    className="w-full px-3 py-2 rounded-xl border border-slate-300"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Categoría *
                  </label>
                  <select
                    value={categoria}
                    onChange={(e) => setCategoria(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
                  >
                    {(data?.categorias || []).map((c) => (
                      <option key={c} value={c}>
                        {ETIQUETA_CAT[c] || c}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Código Activo (vacío = auto AF-XXXX)
                  </label>
                  <input
                    type="text"
                    disabled={!!editando}
                    value={codigoActivo}
                    onChange={(e) => setCodigoActivo(e.target.value)}
                    placeholder="Auto (AF-0001)"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-mono"
                  />
                </div>
              </div>

              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  Descripción del Activo *
                </label>
                <input
                  type="text"
                  required
                  value={descripcion}
                  onChange={(e) => setDescripcion(e.target.value)}
                  placeholder="Ej. Aire Acondicionado Split 18.000 BTU"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
                />
              </div>

              <div className="grid grid-cols-3 gap-2">
                <input
                  type="text"
                  value={marca}
                  onChange={(e) => setMarca(e.target.value)}
                  placeholder="Marca"
                  className="px-3 py-2 rounded-xl border border-slate-300"
                />
                <input
                  type="text"
                  value={modelo}
                  onChange={(e) => setModelo(e.target.value)}
                  placeholder="Modelo"
                  className="px-3 py-2 rounded-xl border border-slate-300"
                />
                <input
                  type="text"
                  value={serial}
                  onChange={(e) => setSerial(e.target.value)}
                  placeholder="Serial (opcional)"
                  className="px-3 py-2 rounded-xl border border-slate-300 font-mono"
                />
              </div>

              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Cantidad *
                  </label>
                  <input
                    type="number"
                    min="1"
                    required
                    value={cantidad}
                    onChange={(e) => setCantidad(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Costo Unit. (USD) *
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    required
                    value={costoUnit}
                    onChange={(e) => setCostoUnit(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Estado
                  </label>
                  <select
                    value={estado}
                    onChange={(e) =>
                      setEstado(e.target.value as ActivoFijoItem["estado"])
                    }
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
                  >
                    <option value="OPERATIVO">OPERATIVO</option>
                    <option value="EN_MANTENIMIENTO">EN_MANTENIMIENTO</option>
                    <option value="DANADO">DANADO</option>
                  </select>
                </div>
              </div>

              {!editando && !esApertura && (
                <div className="rounded-xl bg-sky-50 border border-sky-200 p-3 space-y-2">
                  <label className="inline-flex items-center gap-2 font-bold text-[#152652]">
                    <input
                      type="checkbox"
                      checked={cxpProveedores}
                      onChange={(e) => setCxpProveedores(e.target.checked)}
                    />
                    Registrar a Crédito (CxP Proveedores 2.1.01)
                  </label>
                  {!cxpProveedores && (
                    <div>
                      <label className="block font-bold text-slate-700 mb-1">
                        Caja / Banco de Pago *
                      </label>
                      <select
                        required
                        value={instrumentoPagoId}
                        onChange={(e) => setInstrumentoPagoId(e.target.value)}
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
                      >
                        {instrumentos.map((i) => (
                          <option key={i.id} value={String(i.id)}>
                            {i.nombre} ({i.moneda})
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                </div>
              )}

              <div className="grid grid-cols-2 gap-2">
                <input
                  type="date"
                  value={fechaAdq}
                  onChange={(e) => setFechaAdq(e.target.value)}
                  className="px-3 py-2 rounded-xl border border-slate-300"
                />
                <input
                  type="text"
                  value={responsable}
                  onChange={(e) => setResponsable(e.target.value)}
                  placeholder="Responsable / Área asignada"
                  className="px-3 py-2 rounded-xl border border-slate-300"
                />
              </div>

              <input
                type="text"
                value={observaciones}
                onChange={(e) => setObservaciones(e.target.value)}
                placeholder="Observaciones (opcional)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalForm(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardando}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardando ? "Guardando..." : "Guardar Activo"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Traslado */}
      {trasladando && (
        <div className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-[#1F3673] text-white px-5 py-3.5 flex items-center justify-between">
              <span className="font-black text-sm">
                Trasladar {trasladando.codigo_activo}
              </span>
              <button
                type="button"
                onClick={() => setTrasladando(null)}
                className="text-white/80 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={ejecutarTraslado} className="p-5 space-y-3 text-xs">
              <p className="text-slate-600">
                Origen actual: <strong>{trasladando.sucursal}</strong>
              </p>
              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  Sede / Almacén Destino *
                </label>
                <select
                  required
                  value={destSucId}
                  onChange={(e) => setDestSucId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white font-bold"
                >
                  {sucursales
                    .filter((s) => s.id !== trasladando.sucursal_id)
                    .map((s) => (
                      <option key={s.id} value={String(s.id)}>
                        {s.nombre}
                      </option>
                    ))}
                </select>
              </div>
              <input
                type="text"
                value={destUbic}
                onChange={(e) => setDestUbic(e.target.value)}
                placeholder="Nueva ubicación interna"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
              <input
                type="text"
                value={destResp}
                onChange={(e) => setDestResp(e.target.value)}
                placeholder="Nuevo responsable"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
              <input
                type="text"
                required
                minLength={3}
                value={motivoTras}
                onChange={(e) => setMotivoTras(e.target.value)}
                placeholder="Motivo del traslado *"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
              />
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setTrasladando(null)}
                  className="px-3.5 py-2 rounded-xl border border-slate-300 font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={enviandoTras}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] text-white font-bold cursor-pointer"
                >
                  {enviandoTras ? "Trasladando..." : "Trasladar y Generar PDF"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Desincorporación */}
      {dandoBaja && (
        <div className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-red-700 text-white px-5 py-3.5 flex items-center justify-between">
              <span className="font-black text-sm">
                Dar de Baja · {dandoBaja.codigo_activo}
              </span>
              <button
                type="button"
                onClick={() => setDandoBaja(null)}
                className="text-white/80 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <form onSubmit={confirmarBaja} className="p-5 space-y-3 text-xs">
              <p className="text-slate-700">
                Se desincorporará <strong>{dandoBaja.descripcion}</strong> (
                {formatearUsd(dandoBaja.valor_total_usd)}) y se generará el asiento de baja contable.
              </p>
              <input
                type="text"
                required
                minLength={3}
                value={motivoBaja}
                onChange={(e) => setMotivoBaja(e.target.value)}
                placeholder="Motivo obligatorio de desincorporación *"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 font-bold"
              />
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setDandoBaja(null)}
                  className="px-3.5 py-2 rounded-xl border border-slate-300 font-bold text-slate-700 cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardando}
                  className="px-4 py-2 rounded-xl bg-red-700 text-white font-bold cursor-pointer"
                >
                  Confirmar Baja
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Modal Carga Masiva Excel */}
      {modalMasivo && (
        <div className="fixed inset-0 z-50 bg-slate-900/55 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-3xl w-full shadow-2xl border border-slate-200 overflow-hidden max-h-[90vh] flex flex-col">
            <div className="bg-[#1F3673] text-white px-5 py-3.5 flex items-center justify-between">
              <span className="font-black text-sm">
                Carga Masiva de Activos Fijos (Excel / CSV)
              </span>
              <button
                type="button"
                onClick={() => setModalMasivo(false)}
                className="text-white/80 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-4 text-xs overflow-y-auto">
              <div className="flex flex-wrap items-center gap-3">
                <input
                  type="file"
                  accept=".xlsx,.csv"
                  onChange={(e) => {
                    setArchivoMasivo(e.target.files?.[0] || null);
                    setPreviewData(null);
                  }}
                  className="text-xs"
                />
                <button
                  type="button"
                  disabled={!archivoMasivo || procesandoMasivo}
                  onClick={() => void previsualizarExcel()}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] text-white font-bold cursor-pointer disabled:opacity-50"
                >
                  {procesandoMasivo ? "Validando..." : "1. Validar Vista Previa"}
                </button>
              </div>

              {previewData && (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-3 text-xs font-bold">
                    <span className="px-2.5 py-1 rounded-lg bg-emerald-100 text-emerald-800">
                      Válidas: {previewData.validas}
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-red-100 text-red-800">
                      Con errores: {previewData.con_errores}
                    </span>
                    <span className="px-2.5 py-1 rounded-lg bg-[#EDF3FA] text-[#152652]">
                      Valor total a cargar:{" "}
                      {formatearUsd(previewData.valor_total_usd)}
                    </span>
                  </div>
                  <div className="max-h-64 overflow-y-auto border border-slate-200 rounded-xl">
                    <table className="w-full text-[11px] text-left">
                      <thead className="bg-slate-50 text-slate-500 uppercase">
                        <tr>
                          <th className="px-3 py-2">#</th>
                          <th className="px-3 py-2">Sede</th>
                          <th className="px-3 py-2">Descripción</th>
                          <th className="px-3 py-2 text-right">Valor USD</th>
                          <th className="px-3 py-2">Validación</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {previewData.filas.map((f) => (
                          <tr
                            key={f.fila}
                            className={f.valida ? "" : "bg-red-50/70"}
                          >
                            <td className="px-3 py-1.5 font-mono">{f.fila}</td>
                            <td className="px-3 py-1.5">{f.sucursal}</td>
                            <td className="px-3 py-1.5 font-semibold">
                              {f.descripcion}
                            </td>
                            <td className="px-3 py-1.5 text-right font-bold">
                              {formatearUsd(f.valor_total_usd)}
                            </td>
                            <td className="px-3 py-1.5">
                              {f.valida ? (
                                <span className="text-emerald-700 font-bold">
                                  OK
                                </span>
                              ) : (
                                <span className="text-red-700 font-bold">
                                  {f.errores.join(" · ")}
                                </span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="button"
                      disabled={previewData.validas === 0 || procesandoMasivo}
                      onClick={() => void confirmarCargaMasiva()}
                      className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white font-bold cursor-pointer disabled:opacity-50"
                    >
                      {procesandoMasivo
                        ? "Importando..."
                        : `2. Confirmar e Importar (${previewData.validas} activos)`}
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
