"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  Download,
  Eye,
  FileSpreadsheet,
  Globe2,
  Handshake,
  Loader2,
  Plus,
  ShoppingBag,
  Trash2,
  Wrench,
} from "lucide-react";
import ModalCargaMasiva, {
  descargarPlantillaLogistica,
  type TipoCargaMasiva,
} from "@/components/ModalCargaMasiva";
import ModalDetalleCompra from "@/components/ModalDetalleCompra";
import PanelImportacionInternacional from "@/components/PanelImportacionInternacional";
import PanelRequisicionesRepuestos from "@/components/PanelRequisicionesRepuestos";
import { usarSesion } from "@/contexto/SesionContexto";
import { ErrorApi, formatearUsd, solicitarApi } from "@/servicios/api";
import { generarSkuLocalDesdeDescripcion } from "@/utils/sku";
import type { ArticuloCatalogo, CatalogoPaginado, Sucursal } from "@/tipos/dominio";

import { usarAutoRefresco } from "@/lib/autoSync";
type TipoIngresoTab =
  | "COMPRA_NACIONAL"
  | "COMPRA_INTERNACIONAL"
  | "CONSIGNACION"
  | "REQUISICIONES";

interface IngresoResumen {
  id: number;
  codigo: string;
  tipo_ingreso: string;
  estado: string;
  fecha_compra?: string | null;
  factura_orden?: string;
  proveedor_nombre: string;
  tracking_guia: string;
  costo_flete_usd: number;
  total_compra_usd: number;
  equipos_cantidad: number;
  productos_cantidad: number;
  forma_pago?: "CONTADO" | "POR_PAGAR" | "MIXTO" | "CONSIGNACION" | "SIN_DEFINIR" | string;
  pagado_contado_usd?: number;
  saldo_por_pagar_usd?: number;
  acreedor_cxp?: string;
  metodo_pago_resumen?: string;
  registrado_por: string;
  fecha_recepcion?: string | null;
  recibido_por?: string;
  nota: string;
  creado_en: string | null;
}

function formatearFechaHoraCaracas(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return new Intl.DateTimeFormat("es-VE", {
    timeZone: "America/Caracas",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  }).format(d);
}

interface FilaItemIngreso {
  sku: string;
  descripcion: string;
  categoria: string;
  serial: string;
  cantidad: string;
  costo_unitario_usd: string;
  precio_venta_usd: string;
  estado_inicial: string;
  nota: string;
}

const ETIQUETAS_TAB: Record<
  TipoIngresoTab,
  { titulo: string; subtitulo: string; badge: string; labelProveedor: string }
> = {
  COMPRA_NACIONAL: {
    titulo: "Compras Nacionales",
    subtitulo: "Ingresos locales de equipos y productos con correlativo CN-XXXX.",
    badge: "Nacional",
    labelProveedor: "Proveedor Nacional *",
  },
  COMPRA_INTERNACIONAL: {
    titulo: "Compras Internacionales",
    subtitulo:
      "Importaciones con flete, aduana y prorrateo automático al costo unitario (CI-XXXX).",
    badge: "Importación",
    labelProveedor: "Proveedor Internacional *",
  },
  CONSIGNACION: {
    titulo: "Recepción de Consignación",
    subtitulo:
      "Equipos recibidos en consignación con costo acordado y etiqueta automática (CON-XXXX).",
    badge: "Consignación",
    labelProveedor: "Nombre del Consignante *",
  },
  REQUISICIONES: {
    titulo: "Requisiciones de Repuestos",
    subtitulo:
      "Repuestos faltantes detectados en taller casados por Serial, con vista agrupada para compras.",
    badge: "Requisiciones",
    labelProveedor: "",
  },
};

export default function PaginaComprasIngresos() {
  const { usuario } = usarSesion();
  const [tab, setTab] = useState<TipoIngresoTab>(
    usuario?.rol === "TECNICO" ? "REQUISICIONES" : "COMPRA_NACIONAL"
  );
  const [ingresos, setIngresos] = useState<IngresoResumen[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [catalogo, setCatalogo] = useState<ArticuloCatalogo[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Modal carga masiva
  const [modalMasivoAbierto, setModalMasivoAbierto] = useState(false);

  // Formulario nuevo ingreso manual
  const [mostrarForm, setMostrarForm] = useState(false);
  const [modoSoloComponentes, setModoSoloComponentes] = useState(false);
  const [compraDetalleId, setCompraDetalleId] = useState<number | null>(null);
  const [proveedorNombre, setProveedorNombre] = useState("");
  const [almacenDestinoId, setAlmacenDestinoId] = useState("");
  const [referenciaFactura, setReferenciaFactura] = useState("");
  const [observaciones, setObservaciones] = useState("");
  const [costoFleteUsd, setCostoFleteUsd] = useState("0");
  const [costoAduanaUsd, setCostoAduanaUsd] = useState("0");
  const [trackingGuia, setTrackingGuia] = useState("");
  const [compraRecibida, setCompraRecibida] = useState(true);
  const [instrumentos, setInstrumentos] = useState<{ id: number; nombre: string; moneda: string; activo?: boolean }[]>([]);
  const [pagosCompra, setPagosCompra] = useState<
    { tipo: "CONTADO" | "CREDITO" | "PRESTAMO"; monto_usd: string; instrumento_id: string; referencia: string; descripcion: string }[]
  >([]);
  const [recibiendoId, setRecibiendoId] = useState<number | null>(null);
  const [items, setItems] = useState<FilaItemIngreso[]>([
    {
      sku: "",
      descripcion: "",
      categoria: "General",
      serial: "",
      cantidad: "1",
      costo_unitario_usd: "",
      precio_venta_usd: "",
      estado_inicial: "PENDIENTE_REVISION",
      nota: "",
    },
  ]);
  const [guardando, setGuardando] = useState(false);

  const cargarDatos = useCallback(async () => {
    if (tab === "REQUISICIONES") {
      setCargando(false);
      return;
    }
    setCargando(true);
    setError(null);
    try {
      const [respIng, respSuc, respCat, respInst] = await Promise.all([
        solicitarApi<IngresoResumen[]>(`/api/logistica/ingresos?tipo_ingreso=${tab}`),
        solicitarApi<Sucursal[]>("/api/sucursales"),
        solicitarApi<CatalogoPaginado>("/api/catalogo?por_pagina=1000"),
        solicitarApi<{ id: number; nombre: string; moneda: string; activo?: boolean }[]>(
          "/api/finanzas/instrumentos?solo_liquidos=true"
        ).catch(() => []),
      ]);
      setIngresos(respIng);
      setSucursales(respSuc);
      setCatalogo(respCat.elementos);
      setInstrumentos(respInst.filter((i) => i.activo !== false));
      if (!almacenDestinoId && respSuc.length > 0) {
        setAlmacenDestinoId(String(respSuc[0].id));
      }
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudieron cargar los ingresos."
      );
    } finally {
      setCargando(false);
    }
  }, [tab, almacenDestinoId]);

  useEffect(() => {
    void cargarDatos();
  }, [cargarDatos]);

  usarAutoRefresco(cargarDatos);

  const mapaCatalogo = useMemo(() => {
    const m = new Map<string, ArticuloCatalogo>();
    catalogo.forEach((a) => m.set(a.sku.toUpperCase(), a));
    return m;
  }, [catalogo]);

  // Cálculo en vivo del prorrateo internacional
  const calculoProrrateo = useMemo(() => {
    const totalUnidades = items.reduce((acc, it) => {
      const cant = it.serial.trim() ? 1 : Math.max(0, parseInt(it.cantidad || "0", 10) || 0);
      return acc + cant;
    }, 0);
    const subtotalMercancia = items.reduce((acc, it) => {
      const cant = it.serial.trim() ? 1 : Math.max(0, parseInt(it.cantidad || "0", 10) || 0);
      const costo = parseFloat(it.costo_unitario_usd || "0") || 0;
      return acc + cant * costo;
    }, 0);
    const gastosImportacion =
      tab === "COMPRA_INTERNACIONAL"
        ? (parseFloat(costoFleteUsd || "0") || 0) +
          (parseFloat(costoAduanaUsd || "0") || 0)
        : 0;
    const prorrateoUnitario =
      totalUnidades > 0 ? gastosImportacion / totalUnidades : 0;
    return {
      totalUnidades,
      subtotalMercancia,
      gastosImportacion,
      prorrateoUnitario,
      totalGeneral: subtotalMercancia + gastosImportacion,
    };
  }, [items, tab, costoFleteUsd, costoAduanaUsd]);

  const agregarFila = () => {
    setItems((prev) => [
      ...prev,
      {
        sku: "",
        descripcion: "",
        categoria: "General",
        serial: "",
        cantidad: "1",
        costo_unitario_usd: "",
        precio_venta_usd: "",
        estado_inicial: "PENDIENTE_REVISION",
        nota: "",
      },
    ]);
  };

  const eliminarFila = (idx: number) => {
    setItems((prev) => (prev.length > 1 ? prev.filter((_, i) => i !== idx) : prev));
  };

  const actualizarFila = (idx: number, campo: keyof FilaItemIngreso, valor: string) => {
    setItems((prev) =>
      prev.map((fila, i) => {
        if (i !== idx) return fila;
        const nueva = { ...fila, [campo]: valor };
        if (campo === "sku") {
          const art = mapaCatalogo.get(valor.trim().toUpperCase());
          if (art && !nueva.precio_venta_usd && art.precio_promo_usd) {
            nueva.precio_venta_usd = String(art.precio_promo_usd);
          }
        }
        return nueva;
      })
    );
  };

  const manejarGuardarIngreso = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setExito(null);

    const almacenIdNum = Number(almacenDestinoId);
    if (!proveedorNombre.trim() || proveedorNombre.trim().length < 2) {
      setError("Ingresa el nombre del proveedor o consignante (mínimo 2 caracteres).");
      return;
    }
    if (!Number.isInteger(almacenIdNum) || almacenIdNum <= 0) {
      setError("Selecciona un almacén de destino válido.");
      return;
    }

    const parseNumero = (val: string): number => {
      const n = parseFloat((val || "").trim().replace(",", "."));
      return Number.isFinite(n) && n >= 0 ? n : 0;
    };

    const itemsLimpios = items
      .filter((it) => it.sku.trim() || it.descripcion.trim())
      .map((it) => {
        const precioRaw = (it.precio_venta_usd || "").trim().replace(",", ".");
        const precioNum = precioRaw ? parseFloat(precioRaw) : null;
        const serialFinal = modoSoloComponentes ? null : it.serial.trim() || null;
        return {
          sku: it.sku.trim() ? it.sku.trim().toUpperCase() : null,
          descripcion: it.descripcion.trim(),
          categoria: it.categoria.trim() || "General",
          tipo: modoSoloComponentes ? "COMPONENTE" : undefined,
          serial: serialFinal,
          cantidad: serialFinal
            ? 1
            : Math.max(1, parseInt(it.cantidad || "1", 10) || 1),
          costo_unitario_usd: parseNumero(it.costo_unitario_usd),
          precio_venta_usd:
            precioNum !== null && Number.isFinite(precioNum) && precioNum >= 0
              ? precioNum
              : null,
          estado_inicial: modoSoloComponentes ? "DISPONIBLE" : it.estado_inicial || "PENDIENTE_REVISION",
          nota: it.nota.trim(),
        };
      });

    if (itemsLimpios.length === 0) {
      setError("Agrega al menos un artículo con SKU o descripción.");
      return;
    }

    setGuardando(true);
    try {
      const resp = await solicitarApi<{ id: number; codigo: string; total_unidades: number }>(
        "/api/logistica/ingresos",
        {
          method: "POST",
          body: JSON.stringify({
            tipo_ingreso: tab,
            proveedor_nombre: proveedorNombre.trim(),
            almacen_destino_id: almacenIdNum,
            referencia_factura: referenciaFactura.trim(),
            observaciones: observaciones.trim(),
            costo_flete_usd:
              tab === "COMPRA_INTERNACIONAL" ? parseNumero(costoFleteUsd) : 0,
            costo_aduana_otros_usd:
              tab === "COMPRA_INTERNACIONAL" ? parseNumero(costoAduanaUsd) : 0,
            tracking_guia: tab === "COMPRA_INTERNACIONAL" ? trackingGuia.trim() : "",
            recibida: compraRecibida,
            pagos_compra: pagosCompra
              .filter((p) => Number(p.monto_usd) > 0)
              .map((p) => ({
                tipo: p.tipo,
                monto_usd: Number(p.monto_usd),
                instrumento_id:
                  p.tipo === "CONTADO" && p.instrumento_id ? Number(p.instrumento_id) : null,
                referencia: p.referencia.trim(),
                descripcion: p.descripcion.trim(),
              })),
            items: itemsLimpios,
          }),
        }
      );
      setExito(
        compraRecibida
          ? `Ingreso ${resp.codigo} registrado correctamente (${resp.total_unidades} unidades).`
          : `Compra ${resp.codigo} registrada en Inventario en Tránsito (${resp.total_unidades} unidades).`
      );
      if (resp.id) {
        setCompraDetalleId(resp.id);
      }
      setProveedorNombre("");
      setReferenciaFactura("");
      setObservaciones("");
      setCostoFleteUsd("0");
      setCostoAduanaUsd("0");
      setTrackingGuia("");
      setCompraRecibida(true);
      setPagosCompra([]);
      setItems([
        {
          sku: "",
          descripcion: "",
          categoria: "General",
          serial: "",
          cantidad: "1",
          costo_unitario_usd: "",
          precio_venta_usd: "",
          estado_inicial: "PENDIENTE_REVISION",
          nota: "",
        },
      ]);
      setMostrarForm(false);
      void cargarDatos();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo registrar el ingreso."
      );
    } finally {
      setGuardando(false);
    }
  };

  const infoTab = ETIQUETAS_TAB[tab];

  return (
    <div className="space-y-6">
      {/* Encabezado */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[#001D3D]">
            Ingresos de Inventario
          </h1>
          <p className="text-sm text-slate-600">{infoTab.subtitulo}</p>
        </div>
        {tab !== "REQUISICIONES" && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void descargarPlantillaLogistica(tab as TipoCargaMasiva)}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              <Download className="h-4 w-4 text-[#003566]" />
              Descargar Plantilla (.xlsx)
            </button>
            <button
              type="button"
              onClick={() => setModalMasivoAbierto(true)}
              className="inline-flex items-center gap-2 rounded-xl border border-[#003566]/30 bg-sky-50 px-3.5 py-2 text-xs font-semibold text-[#003566] hover:bg-sky-100"
            >
              <FileSpreadsheet className="h-4 w-4" />
              Carga Masiva
            </button>
            <button
              type="button"
              onClick={() => {
                setModoSoloComponentes(true);
                setMostrarForm(true);
                setItems((prev) => prev.map((it) => ({ ...it, serial: "", estado_inicial: "DISPONIBLE" })));
              }}
              className="inline-flex items-center gap-2 rounded-xl border border-[#0FA8E0] bg-sky-50 px-3.5 py-2 text-xs font-bold text-[#1F3673] hover:bg-[#0FA8E0] hover:text-white transition-colors cursor-pointer"
            >
              <Cpu className="h-4 w-4" />
              + Compra Solo Componentes
            </button>
            <button
              type="button"
              onClick={() => {
                setModoSoloComponentes(false);
                setMostrarForm((v) => !v);
              }}
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] px-4 py-2 text-xs font-semibold text-white hover:bg-[#001D3D] cursor-pointer"
            >
              <Plus className="h-4 w-4" />
              {mostrarForm && !modoSoloComponentes ? "Ocultar Formulario" : `Nuevo ${infoTab.badge}`}
            </button>
          </div>
        )}
      </div>

      {/* Pestañas de flujo */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {(
          [
            {
              id: "COMPRA_NACIONAL",
              label: "Compras Nacionales",
              icono: <ShoppingBag className="h-4 w-4" />,
            },
            {
              id: "COMPRA_INTERNACIONAL",
              label: "Compras Internacionales",
              icono: <Globe2 className="h-4 w-4" />,
            },
            {
              id: "CONSIGNACION",
              label: "Consignación",
              icono: <Handshake className="h-4 w-4" />,
            },
            {
              id: "REQUISICIONES",
              label: "Requisiciones de Repuestos",
              icono: <Wrench className="h-4 w-4" />,
            },
          ] as const
        ).map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => {
              setTab(t.id);
              setError(null);
              setExito(null);
            }}
            className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition ${
              tab === t.id
                ? "bg-[#003566] text-white shadow-xs"
                : "bg-white text-slate-700 border border-slate-200 hover:bg-slate-50"
            }`}
          >
            {t.icono}
            {t.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{exito}</span>
        </div>
      )}

      {tab === "REQUISICIONES" ? (
        <PanelRequisicionesRepuestos />
      ) : (
        <>
      {/* Formulario de Ingreso Manual */}
      {mostrarForm && (
        <form
          onSubmit={manejarGuardarIngreso}
          className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
        >
          <div className="flex items-center justify-between border-b border-slate-100 pb-3">
            <h2 className="text-base font-bold text-[#001D3D]">
              Registrar {infoTab.titulo}
            </h2>
            {tab === "CONSIGNACION" && (
              <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-800">
                Marcado automático como Consignación
              </span>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                {infoTab.labelProveedor}
              </label>
              <input
                type="text"
                required
                value={proveedorNombre}
                onChange={(e) => setProveedorNombre(e.target.value)}
                placeholder="Nombre del proveedor o consignante"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Almacén de Destino *
              </label>
              <select
                required
                value={almacenDestinoId}
                onChange={(e) => setAlmacenDestinoId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                {sucursales.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.nombre}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Referencia / Factura
              </label>
              <input
                type="text"
                value={referenciaFactura}
                onChange={(e) => setReferenciaFactura(e.target.value)}
                placeholder="Ej. FAC-00124"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
          </div>

          {tab === "COMPRA_INTERNACIONAL" && (
            <div className="grid grid-cols-1 gap-4 rounded-xl border border-sky-200 bg-sky-50/60 p-4 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#001D3D]">
                  Costo Flete Internacional (USD)
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={costoFleteUsd}
                  onChange={(e) => setCostoFleteUsd(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#001D3D]">
                  Aduana / Otros Gastos (USD)
                </label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={costoAduanaUsd}
                  onChange={(e) => setCostoAduanaUsd(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#001D3D]">
                  Tracking / Guía Casillero
                </label>
                <input
                  type="text"
                  value={trackingGuia}
                  onChange={(e) => setTrackingGuia(e.target.value)}
                  placeholder="Ej. 1Z999AA101234"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
              <div className="sm:col-span-3 flex flex-wrap items-center justify-between gap-2 border-t border-sky-200 pt-2 text-xs text-[#001D3D]">
                <span>
                  Gastos a prorratear:{" "}
                  <strong>{formatearUsd(calculoProrrateo.gastosImportacion)}</strong>{" "}
                  entre <strong>{calculoProrrateo.totalUnidades}</strong> unidad(es)
                </span>
                <span className="rounded-lg bg-[#003566] px-3 py-1 font-bold text-white">
                  Prorrateo automático: +{formatearUsd(calculoProrrateo.prorrateoUnitario)} / unidad
                </span>
              </div>
            </div>
          )}

          {/* Líneas de ítems */}
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                  {modoSoloComponentes ? "Componentes / Accesorios a Comprar" : "Equipos y Productos a Ingresar"}
                </h3>
                <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-[11px] font-bold">
                  <button
                    type="button"
                    onClick={() => setModoSoloComponentes(false)}
                    className={`rounded-md px-2.5 py-1 transition cursor-pointer ${
                      !modoSoloComponentes ? "bg-white text-[#1F3673] shadow-xs" : "text-slate-600"
                    }`}
                  >
                    Equipos / Mixto
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setModoSoloComponentes(true);
                      setItems((prev) => prev.map((it) => ({ ...it, serial: "", estado_inicial: "DISPONIBLE" })));
                    }}
                    className={`rounded-md px-2.5 py-1 transition cursor-pointer ${
                      modoSoloComponentes ? "bg-[#0FA8E0] text-white shadow-xs" : "text-slate-600"
                    }`}
                  >
                    Solo Componentes
                  </button>
                </div>
              </div>
              <button
                type="button"
                onClick={agregarFila}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                <Plus className="h-3.5 w-3.5" />
                Agregar Línea
              </button>
            </div>

            <datalist id="catalogo-skus-ingreso">
              {(modoSoloComponentes ? catalogo.filter((a) => a.tipo !== "EQUIPO") : catalogo).map((a) => (
                <option key={a.id} value={a.sku}>
                  {a.descripcion} ({a.tipo})
                </option>
              ))}
            </datalist>

            <div className="overflow-x-auto rounded-xl border border-slate-200">
              <table className="min-w-full divide-y divide-slate-200 text-xs">
                <thead className="bg-slate-50 text-left text-slate-600">
                  <tr>
                    <th className="px-3 py-2">SKU (Opcional)</th>
                    <th className="px-3 py-2">Descripción (si SKU vacío)</th>
                    {!modoSoloComponentes && <th className="px-3 py-2">Serial (equipos)</th>}
                    <th className="px-3 py-2 w-20">Cant.</th>
                    <th className="px-3 py-2 w-28">
                      {tab === "CONSIGNACION" ? "Costo Acordado $" : "Costo Unit. $"}
                    </th>
                    {tab === "COMPRA_INTERNACIONAL" && (
                      <th className="px-3 py-2 w-28">Costo Final $</th>
                    )}
                    <th className="px-3 py-2 w-28">Precio Promo $</th>
                    {!modoSoloComponentes && <th className="px-3 py-2 w-40">Estado Inicial</th>}
                    <th className="px-2 py-2"></th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 bg-white">
                  {items.map((it, idx) => {
                    const costoFinal =
                      (parseFloat(it.costo_unitario_usd || "0") || 0) +
                      calculoProrrateo.prorrateoUnitario;
                    return (
                      <tr key={idx}>
                        <td className="p-2">
                          <input
                            list="catalogo-skus-ingreso"
                            value={it.sku}
                            onChange={(e) => actualizarFila(idx, "sku", e.target.value)}
                            placeholder="Automático si vacío"
                            className="w-full min-w-[130px] rounded-md border border-slate-300 px-2 py-1.5 text-xs font-mono"
                          />
                          {!it.sku.trim() && it.descripcion.trim() && (
                            <span className="mt-1 inline-block rounded bg-sky-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-[#1F3673]">
                              Auto: {generarSkuLocalDesdeDescripcion(it.descripcion, it.categoria)}
                            </span>
                          )}
                        </td>
                        <td className="p-2">
                          <input
                            value={it.descripcion}
                            onChange={(e) => actualizarFila(idx, "descripcion", e.target.value)}
                            placeholder="Ej: Batería Dell 3190"
                            className="w-full min-w-[150px] rounded-md border border-slate-300 px-2 py-1.5 text-xs"
                          />
                        </td>
                        {!modoSoloComponentes && (
                          <td className="p-2">
                            <input
                              value={it.serial}
                              onChange={(e) => actualizarFila(idx, "serial", e.target.value)}
                              placeholder="Vacío si es por cantidad"
                              className="w-full min-w-[140px] rounded-md border border-slate-300 px-2 py-1.5 font-mono text-xs"
                            />
                          </td>
                        )}
                        <td className="p-2">
                          <input
                            type="number"
                            min="1"
                            disabled={!modoSoloComponentes && Boolean(it.serial.trim())}
                            value={!modoSoloComponentes && it.serial.trim() ? "1" : it.cantidad}
                            onChange={(e) => actualizarFila(idx, "cantidad", e.target.value)}
                            className="w-16 rounded-md border border-slate-300 px-2 py-1.5 text-xs disabled:bg-slate-100"
                          />
                        </td>
                        <td className="p-2">
                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            value={it.costo_unitario_usd}
                            onChange={(e) =>
                              actualizarFila(idx, "costo_unitario_usd", e.target.value)
                            }
                            placeholder="0.00"
                            className="w-24 rounded-md border border-slate-300 px-2 py-1.5 text-xs"
                          />
                        </td>
                        {tab === "COMPRA_INTERNACIONAL" && (
                          <td className="p-2 font-semibold text-[#003566]">
                            {formatearUsd(costoFinal)}
                          </td>
                        )}
                        <td className="p-2">
                          <input
                            type="number"
                            step="0.01"
                            min="0"
                            value={it.precio_venta_usd}
                            onChange={(e) =>
                              actualizarFila(idx, "precio_venta_usd", e.target.value)
                            }
                            placeholder="Catálogo"
                            className="w-24 rounded-md border border-slate-300 px-2 py-1.5 text-xs"
                          />
                        </td>
                        {!modoSoloComponentes && (
                          <td className="p-2">
                            <select
                              value={it.estado_inicial}
                              onChange={(e) =>
                                actualizarFila(idx, "estado_inicial", e.target.value)
                              }
                              className="w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs"
                            >
                              <option value="PENDIENTE_REVISION">Pendiente Revisión</option>
                              <option value="EN_PREPARACION">En Preparación</option>
                              <option value="DISPONIBLE">Disponible (POS)</option>
                            </select>
                          </td>
                        )}
                        <td className="p-2 text-center">
                          <button
                            type="button"
                            onClick={() => eliminarFila(idx)}
                            className="rounded-md p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {/* Estado de recepción + Financiamiento mixto */}
          {tab !== "CONSIGNACION" && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/80 p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-800 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={compraRecibida}
                    onChange={(e) => setCompraRecibida(e.target.checked)}
                  />
                  <span>
                    {compraRecibida
                      ? "Compra ya recibida físicamente (entra al almacén)"
                      : "Aún no recibida (entra en Inventario en Tránsito)"}
                  </span>
                </label>

                <button
                  type="button"
                  onClick={() => {
                    const suma = pagosCompra.reduce((a, p) => a + Number(p.monto_usd || 0), 0);
                    const rest = Math.max(0, calculoProrrateo.totalGeneral - suma);
                    setPagosCompra((prev) => [
                      ...prev,
                      {
                        tipo: "CONTADO",
                        monto_usd: rest > 0 ? rest.toFixed(2) : "",
                        instrumento_id: "",
                        referencia: "",
                        descripcion: "",
                      },
                    ]);
                  }}
                  className="px-3 py-1.5 rounded-lg bg-[#1F3673]/10 hover:bg-[#1F3673] text-[#1F3673] hover:text-white text-xs font-bold cursor-pointer transition-colors"
                >
                  + Agregar método de pago / crédito / préstamo
                </button>
              </div>

              {pagosCompra.length > 0 && (
                <div className="space-y-2">
                  {pagosCompra.map((pago, idx) => (
                    <div
                      key={idx}
                      className="grid grid-cols-1 sm:grid-cols-12 gap-2 p-2.5 rounded-lg bg-white border border-slate-200 items-center"
                    >
                      <select
                        value={pago.tipo}
                        onChange={(e) => {
                          const copia = [...pagosCompra];
                          copia[idx] = {
                            ...copia[idx],
                            tipo: e.target.value as "CONTADO" | "CREDITO" | "PRESTAMO",
                            instrumento_id: "",
                          };
                          setPagosCompra(copia);
                        }}
                        className="sm:col-span-3 px-2 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold bg-white"
                      >
                        <option value="CONTADO">Contado (Banco / Caja)</option>
                        <option value="PRESTAMO">Pagado con Préstamo</option>
                        <option value="CREDITO">A Crédito (CxP)</option>
                      </select>

                      {pago.tipo === "CONTADO" ? (
                        <select
                          value={pago.instrumento_id}
                          onChange={(e) => {
                            const copia = [...pagosCompra];
                            copia[idx] = { ...copia[idx], instrumento_id: e.target.value };
                            setPagosCompra(copia);
                          }}
                          className="sm:col-span-4 px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                        >
                          <option value="">Cuenta / Caja general</option>
                          {instrumentos.map((inst) => (
                            <option key={inst.id} value={inst.id}>
                              {inst.nombre} ({inst.moneda})
                            </option>
                          ))}
                        </select>
                      ) : (
                        <input
                          type="text"
                          placeholder={
                            pago.tipo === "PRESTAMO"
                              ? "Acreedor / Préstamo (ej. Préstamo socio)"
                              : "Concepto crédito (ej. Aduana / Proveedor)"
                          }
                          value={pago.descripcion}
                          onChange={(e) => {
                            const copia = [...pagosCompra];
                            copia[idx] = { ...copia[idx], descripcion: e.target.value };
                            setPagosCompra(copia);
                          }}
                          className="sm:col-span-4 px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                        />
                      )}

                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        placeholder="Monto USD *"
                        value={pago.monto_usd}
                        onChange={(e) => {
                          const copia = [...pagosCompra];
                          copia[idx] = { ...copia[idx], monto_usd: e.target.value };
                          setPagosCompra(copia);
                        }}
                        className="sm:col-span-2 px-2 py-1.5 rounded-lg border border-slate-300 text-xs font-bold bg-white"
                      />

                      <input
                        type="text"
                        placeholder="Referencia"
                        value={pago.referencia}
                        onChange={(e) => {
                          const copia = [...pagosCompra];
                          copia[idx] = { ...copia[idx], referencia: e.target.value };
                          setPagosCompra(copia);
                        }}
                        className="sm:col-span-2 px-2 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                      />

                      <button
                        type="button"
                        onClick={() =>
                          setPagosCompra((prev) => prev.filter((_, i) => i !== idx))
                        }
                        className="sm:col-span-1 inline-flex items-center justify-center p-1.5 rounded-lg text-red-600 hover:bg-red-50 cursor-pointer"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-slate-100 pt-4">
            <div className="text-sm text-slate-700">
              Total del Ingreso:{" "}
              <strong className="text-lg text-[#001D3D]">
                {formatearUsd(calculoProrrateo.totalGeneral)}
              </strong>{" "}
              <span className="text-xs text-slate-500">
                ({calculoProrrateo.totalUnidades} unidades)
              </span>
            </div>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-2 rounded-xl bg-[#003566] px-6 py-2.5 text-sm font-semibold text-white hover:bg-[#001D3D] disabled:opacity-50"
            >
              {guardando ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <CheckCircle2 className="h-4 w-4" />
              )}
              Confirmar Ingreso
            </button>
          </div>
        </form>
      )}

      {/* Historial de ingresos del tab activo */}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
        <div className="border-b border-slate-200 bg-slate-50/80 px-5 py-3.5">
          <h2 className="text-sm font-bold text-[#001D3D]">
            Historial de {infoTab.titulo}
          </h2>
        </div>
        {cargando ? (
          <div className="flex items-center justify-center gap-2 py-12 text-sm text-slate-500">
            <Loader2 className="h-4 w-4 animate-spin" /> Cargando registros...
          </div>
        ) : ingresos.length === 0 ? (
          <div className="py-12 text-center text-sm text-slate-500">
            No hay registros de {infoTab.titulo.toLowerCase()} todavía.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-sm">
              <thead className="bg-slate-50 text-left text-xs font-semibold uppercase text-slate-500">
                <tr>
                  <th className="px-4 py-3">Código</th>
                  <th className="px-4 py-3">Proveedor / Consignante</th>
                  {tab === "COMPRA_INTERNACIONAL" && (
                    <th className="px-4 py-3">Tracking / Flete</th>
                  )}
                  <th className="px-4 py-3 text-center">Equipos / Prod.</th>
                  <th className="px-4 py-3">Pago / Por Pagar</th>
                  <th className="px-4 py-3 text-right">Total USD</th>
                  <th className="px-4 py-3">Recepción y Responsable</th>
                  <th className="px-4 py-3 text-right">Detalle</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {ingresos.map((ing) => (
                  <tr key={ing.id} className="hover:bg-slate-50/70">
                    <td className="px-4 py-3 font-mono text-xs font-bold text-[#003566]">
                      <div>{ing.codigo}</div>
                      {ing.factura_orden && (
                        <div className="text-[11px] font-sans font-semibold text-slate-500">
                          Doc: {ing.factura_orden}
                        </div>
                      )}
                      <div className="mt-1 flex flex-wrap gap-1">
                        {ing.estado === "RECIBIDA" && (
                          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">
                            RECIBIDA
                          </span>
                        )}
                        {ing.estado === "EN_TRANSITO" && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-900">
                            EN TRÁNSITO
                          </span>
                        )}
                        {ing.tipo_ingreso === "PARTE_DE_PAGO" && (
                          <span className="rounded-full bg-sky-100 px-2 py-0.5 text-[10px] font-bold text-sky-800">
                            Parte de pago
                          </span>
                        )}
                        {ing.tipo_ingreso === "CONSIGNACION" && (
                          <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                            Consignación
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-slate-800">
                      <div className="font-medium">{ing.proveedor_nombre || "—"}</div>
                      {ing.fecha_compra && (
                        <div className="text-[11px] text-slate-400">
                          Fecha doc.: {ing.fecha_compra}
                        </div>
                      )}
                      {ing.nota && (
                        <div className="max-w-xs truncate text-xs text-slate-500" title={ing.nota}>
                          {ing.nota}
                        </div>
                      )}
                    </td>
                    {tab === "COMPRA_INTERNACIONAL" && (
                      <td className="px-4 py-3 text-xs text-slate-600">
                        <div>{ing.tracking_guia || "Sin tracking"}</div>
                        <div className="text-slate-500">
                          Flete/Aduana: {formatearUsd(ing.costo_flete_usd)}
                        </div>
                      </td>
                    )}
                    <td className="px-4 py-3 text-center text-xs text-slate-700 whitespace-nowrap">
                      <span className="font-semibold">{ing.equipos_cantidad}</span> eq ·{" "}
                      <span className="font-semibold">{ing.productos_cantidad}</span> comp
                    </td>
                    <td className="px-4 py-3 text-xs">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          ing.forma_pago === "CONTADO"
                            ? "bg-emerald-100 text-emerald-800"
                            : ing.forma_pago === "POR_PAGAR"
                            ? "bg-amber-100 text-amber-900"
                            : ing.forma_pago === "MIXTO"
                            ? "bg-sky-100 text-sky-800"
                            : "bg-slate-100 text-slate-600"
                        }`}
                      >
                        {ing.forma_pago === "POR_PAGAR"
                          ? "POR PAGAR (CxP)"
                          : ing.forma_pago || "SIN DEFINIR"}
                      </span>
                      <div className="mt-0.5 max-w-[210px] text-[11px] text-slate-600 leading-snug">
                        {ing.metodo_pago_resumen || "—"}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right font-bold text-[#001D3D] whitespace-nowrap">
                      {formatearUsd(ing.total_compra_usd)}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      {ing.estado === "RECIBIDA" ? (
                        <div className="space-y-0.5">
                          <div className="font-semibold text-emerald-800">
                            {formatearFechaHoraCaracas(ing.fecha_recepcion)}
                          </div>
                          <div className="text-[11px] text-slate-600">
                            Resp.: <strong>{ing.recibido_por || ing.registrado_por || "—"}</strong>
                          </div>
                        </div>
                      ) : ing.estado === "EN_TRANSITO" ? (
                        <button
                          type="button"
                          disabled={recibiendoId === ing.id}
                          onClick={async () => {
                            setRecibiendoId(ing.id);
                            setError(null);
                            try {
                              await solicitarApi(`/api/logistica/ingresos/${ing.id}/recibir`, {
                                method: "POST",
                              });
                              setExito(`Compra ${ing.codigo} marcada como RECIBIDA en almacén.`);
                              void cargarDatos();
                            } catch (err) {
                              setError(
                                err instanceof ErrorApi
                                  ? err.message
                                  : "No se pudo confirmar recepción."
                              );
                            } finally {
                              setRecibiendoId(null);
                            }
                          }}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-emerald-700 disabled:opacity-50 cursor-pointer"
                        >
                          <CheckCircle2 className="h-3 w-3" />
                          {recibiendoId === ing.id ? "Recibiendo..." : "Marcar Recibida"}
                        </button>
                      ) : (
                        <span className="text-slate-400">Pendiente</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => setCompraDetalleId(ing.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold text-slate-700 hover:bg-[#1F3673] hover:text-white transition cursor-pointer"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        Ver detalle
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {tab === "COMPRA_INTERNACIONAL" && (
        <PanelImportacionInternacional sucursales={sucursales} />
      )}

      {/* Modal de Detalle de Compra (componentes, equipos, método de pago y CxP) */}
      {compraDetalleId !== null && (
        <ModalDetalleCompra
          compraId={compraDetalleId}
          alCerrar={() => setCompraDetalleId(null)}
        />
      )}

      {/* Modal de Carga Masiva */}
      <ModalCargaMasiva
        abierto={modalMasivoAbierto}
        alCerrar={() => setModalMasivoAbierto(false)}
        tipo={tab as TipoCargaMasiva}
        titulo={`Carga Masiva — ${infoTab.titulo}`}
        sucursales={sucursales}
        alCompletar={() => {
          void cargarDatos();
        }}
      />
        </>
      )}
    </div>
  );
}
