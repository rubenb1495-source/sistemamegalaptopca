"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Boxes,
  CheckCircle2,
  Clock,
  FileSpreadsheet,
  MapPin,
  Pencil,
  Plus,
  Printer,
  QrCode,
  Search,
  ShieldCheck,
  Truck,
  XCircle,
} from "lucide-react";
import { usarSesion } from "@/contexto/SesionContexto";
import { puedeEditarModulo, usePermisos } from "@/lib/permisos";
import BarraListaPrecios from "@/components/BarraListaPrecios";
import PanelPreciosPorModelo from "@/components/PanelPreciosPorModelo";
import PanelReporteDiarioEquipos from "@/components/PanelReporteDiarioEquipos";
import PanelComponentesDanados from "@/components/PanelComponentesDanados";
import ModalEstantesCristal from "@/components/ModalEstantesCristal";
import ModalExportarInventario, {
  type TipoExportInventario,
} from "@/components/ModalExportarInventario";
import PanelMatrizMultisede from "@/components/PanelMatrizMultisede";
import ModalPrecioManualEquipo from "@/components/ModalPrecioManualEquipo";
import { suscribirEscaneoMovil } from "@/lib/escanerBus";
import {
  ErrorApi,
  abrirPdfEnPestanaApi,
  descargarExcelApi,
  formatearUsd,
  solicitarApi,
} from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";
import type {
  AjusteResumen,
  EquipoInventario,
  EstadoEquipo,
  KardexRespuesta,
  SaldoComponente,
  TipoAjuste,
  TrazabilidadEquipo,
} from "@/tipos/logistica";

import { usarAutoRefresco } from "@/lib/autoSync";
const ESTADOS_EQUIPO: EstadoEquipo[] = [
  "EN_TRANSITO",
  "PENDIENTE_REVISION",
  "POR_PREPARAR",
  "EN_PREPARACION",
  "LISTO",
  "DEFECTUOSO",
  "RESERVADO",
  "EN_GARANTIA",
  "HOSPITAL",
  "CEMENTERIO",
  "VENDIDO",
];

const OPCIONES_CAMBIO_ESTADO: { valor: string; etiqueta: string }[] = [
  { valor: "PENDIENTE_REVISION", etiqueta: "Pendiente Revisión" },
  { valor: "POR_PREPARAR", etiqueta: "Por Preparar" },
  { valor: "EN_PREPARACION", etiqueta: "En Preparación" },
  { valor: "DISPONIBLE", etiqueta: "Disponible (POS)" },
  { valor: "DEFECTUOSO", etiqueta: "Defectuoso" },
  { valor: "RESERVADO", etiqueta: "Reservado" },
  { valor: "EN_GARANTIA", etiqueta: "En Garantía" },
];

export default function PaginaInventario() {
  const { usuario } = usarSesion();
  const permisos = usePermisos();
  const verCostos = permisos.puedeVerCostos;
  const esDireccion = usuario?.rol === "DIRECCION";
  const esMultisede = Boolean(
    usuario &&
      (["DIRECCION", "ADMINISTRACION", "DIRECTOR", "LOGISTICA", "LIDER", "LIDER_VENTAS"].includes(
        usuario.rol
      ) ||
        !usuario.sucursal)
  );
  const [vistaInventario, setVistaInventario] = useState<"matriz" | "detallada">("matriz");
  const [tipoMatrizKardex, setTipoMatrizKardex] = useState<"componentes" | "accesorios">("componentes");
  const puedeExportarConCosto =
    usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION";
  const [modalExportarAbierto, setModalExportarAbierto] = useState(false);
  const [equipoPrecioManual, setEquipoPrecioManual] = useState<EquipoInventario | null>(null);
  const puedeVerAlertaMargen =
    usuario?.rol === "DIRECCION" || usuario?.rol === "ADMINISTRACION";
  const puedeEditarInventario = puedeEditarModulo(
    usuario?.permisos_efectivos,
    "inventario_equipos",
    usuario ? usuario.rol !== "ASESORA" : false
  );
  const puedeSolicitarAjuste = puedeEditarInventario;
  const puedeCambiarEstado = puedeEditarModulo(
    usuario?.permisos_efectivos,
    "inventario_equipos",
    usuario
      ? ["DIRECCION", "ADMINISTRACION", "LOGISTICA", "ENCARGADO_TIENDA", "LIDER", "TECNICO"].includes(
          usuario.rol
        )
      : false
  );

  const [pestana, setPestana] = useState<
    "equipos" | "precios_modelo" | "kardex" | "trazabilidad" | "reporte_diario" | "danados" | "ajustes"
  >("equipos");
  const [seleccionadosEstado, setSeleccionadosEstado] = useState<number[]>([]);
  const [estadoLote, setEstadoLote] = useState("DISPONIBLE");
  const [cambiandoEstado, setCambiandoEstado] = useState(false);

  const [equipos, setEquipos] = useState<EquipoInventario[]>([]);
  const [kardex, setKardex] = useState<KardexRespuesta | null>(null);
  const [ajustes, setAjustes] = useState<AjusteResumen[]>([]);
  const [sucursales, setSucursales] = useState<Sucursal[]>([]);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  // Filtros equipos
  const [busqueda, setBusqueda] = useState("");
  const [filtroSucursal, setFiltroSucursal] = useState("");
  const [filtroEstado, setFiltroEstado] = useState("");
  const [filtroEstante, setFiltroEstante] = useState("");
  const [ordenarPorEstante, setOrdenarPorEstante] = useState(false);
  const [modalEstantesCristal, setModalEstantesCristal] = useState(false);

  // Trazabilidad
  const [serialBuscar, setSerialBuscar] = useState("");
  const [trazabilidad, setTrazabilidad] = useState<TrazabilidadEquipo | null>(
    null
  );
  const [buscandoTraz, setBuscandoTraz] = useState(false);

  // Modal ajuste
  const [modalAjuste, setModalAjuste] = useState(false);
  const [tipoAjuste, setTipoAjuste] = useState<TipoAjuste>("BAJA_EQUIPO");
  const [sucursalAjuste, setSucursalAjuste] = useState("");
  const [equipoAjuste, setEquipoAjuste] = useState("");
  const [motivoAjuste, setMotivoAjuste] = useState("");

  // Filtros y modal edición de stock de Componentes / Accesorios
  const [busquedaComp, setBusquedaComp] = useState("");
  const [filtroSucursalComp, setFiltroSucursalComp] = useState("");
  const [filtroTipoComp, setFiltroTipoComp] = useState("");
  const [soloConStockComp, setSoloConStockComp] = useState(true);
  const [compEditar, setCompEditar] = useState<SaldoComponente | null>(null);
  const [editNombreComp, setEditNombreComp] = useState("");
  const [editSkuComp, setEditSkuComp] = useState("");
  const [nuevoStockComp, setNuevoStockComp] = useState("");
  const [equipoEditando, setEquipoEditando] = useState<EquipoInventario | null>(null);
  const [editEqModelo, setEditEqModelo] = useState("");
  const [editEqConfig, setEditEqConfig] = useState("");
  const [editEqPrecio, setEditEqPrecio] = useState("");
  const [editEqCosto, setEditEqCosto] = useState("");
  const [editEqNota, setEditEqNota] = useState("");
  const [guardandoEq, setGuardandoEq] = useState(false);
  const [motivoStockComp, setMotivoStockComp] = useState("");
  const [guardandoStockComp, setGuardandoStockComp] = useState(false);

  const cargarTodo = useCallback(async () => {
    setCargando(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      if (busqueda.trim()) params.set("busqueda", busqueda.trim());
      if (filtroSucursal) params.set("sucursal_id", filtroSucursal);
      if (filtroEstado) params.set("estado", filtroEstado);
      const qs = params.toString() ? `?${params.toString()}` : "";

      const [respEq, respKar, respAju, respSuc] = await Promise.all([
        solicitarApi<EquipoInventario[]>(
          `/api/logistica/inventario/equipos${qs}`
        ),
        solicitarApi<KardexRespuesta>("/api/logistica/inventario/kardex"),
        solicitarApi<AjusteResumen[]>("/api/logistica/ajustes"),
        solicitarApi<Sucursal[]>("/api/sucursales"),
      ]);
      setEquipos(respEq);
      setKardex(respKar);
      setAjustes(respAju);
      setSucursales(respSuc);
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cargar el inventario."
      );
    } finally {
      setCargando(false);
    }
  }, [busqueda, filtroSucursal, filtroEstado]);

  useEffect(() => {
    const t = setTimeout(() => {
      void cargarTodo();
    }, 200);
    return () => clearTimeout(t);
  }, [cargarTodo]);

  usarAutoRefresco(cargarTodo);

  const saldosCompRef = React.useRef(kardex?.saldos || []);
  useEffect(() => {
    saldosCompRef.current = kardex?.saldos || [];
  }, [kardex?.saldos]);

  // Leer ?serial=... o ?sku=... al abrir Inventario + Escáner QR Móvil -> Windows universal
  useEffect(() => {
    if (typeof window !== "undefined") {
      const qs = new URLSearchParams(window.location.search);
      const skuParam = qs.get("sku");
      const sn = qs.get("serial");
      if (skuParam && skuParam.trim()) {
        setPestana("kardex");
        setBusquedaComp(skuParam.trim().toUpperCase());
      } else if (sn && sn.trim()) {
        setPestana("equipos");
        setBusqueda(sn.trim().toUpperCase());
      }
    }
    return suscribirEscaneoMovil((codigo) => {
      const norm = codigo.trim().toUpperCase();
      if (pestana === "trazabilidad") {
        setSerialBuscar(norm);
        void buscarTrazabilidad(norm);
        return;
      }
      const esSkuComp = saldosCompRef.current.some(
        (s) => (s.sku || "").trim().toUpperCase() === norm
      );
      if (esSkuComp) {
        setPestana("kardex");
        setBusquedaComp(norm);
      } else {
        setPestana("equipos");
        setBusqueda(norm);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pestana]);

  const imprimirEtiquetaArticulo = async (
    articuloId: number,
    sku: string,
    formato: "termica" | "carta",
    stockSugerido?: number
  ) => {
    const respCopias = window.prompt(
      `¿Cuántas etiquetas QR deseas imprimir para ${sku}? (1 a 100)`,
      String(Math.min(100, Math.max(1, stockSugerido && stockSugerido > 1 ? 1 : 1)))
    );
    if (respCopias === null) return;
    const copias = Math.min(100, Math.max(1, parseInt(respCopias, 10) || 1));
    setError(null);
    try {
      const fmtQr = formato === "carta" ? "CARTA_GRID" : "TERMICA_50X25";
      await abrirPdfEnPestanaApi(
        `/api/qr/componente/${encodeURIComponent(sku)}/etiqueta-pdf?formato=${fmtQr}&copias=${copias}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar la etiqueta QR del componente."
      );
    }
  };

  const estantesUnicos = useMemo(() => {
    const set = new Set<string>();
    equipos.forEach((e) => {
      if (e.estante_ubicacion) set.add(e.estante_ubicacion);
    });
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [equipos]);

  const equiposVisibles = useMemo(() => {
    let lista = equipos;
    if (filtroEstante === "__SIN_ASIGNAR__") {
      lista = lista.filter((e) => !e.estante_ubicacion);
    } else if (filtroEstante) {
      lista = lista.filter((e) => (e.estante_ubicacion || "") === filtroEstante);
    }
    if (ordenarPorEstante) {
      lista = [...lista].sort((a, b) => {
        const ea = a.estante_ubicacion || "ZZZZ";
        const eb = b.estante_ubicacion || "ZZZZ";
        const cmp = ea.localeCompare(eb);
        return cmp !== 0 ? cmp : a.serial.localeCompare(b.serial);
      });
    }
    return lista;
  }, [equipos, filtroEstante, ordenarPorEstante]);

  const imprimirEtiquetaEquipo = async (
    serial: string,
    formato: "termica" | "carta" = "termica",
    tipo: "auto" | "recepcion" | "final" = "auto"
  ) => {
    setError(null);
    try {
      const fmtQr = formato === "carta" ? "CARTA_GRID" : "TERMICA_50X25";
      await abrirPdfEnPestanaApi(
        `/api/qr/equipo/${encodeURIComponent(serial)}/etiqueta-pdf?formato=${fmtQr}`
      );
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo generar la etiqueta PDF del equipo."
      );
    }
  };

  const imprimirEtiquetasLote = async (
    formato: "termica" | "carta" = "termica",
    idsEspecificos?: number[]
  ) => {
    setError(null);
    try {
      const serialesLote =
        idsEspecificos && idsEspecificos.length > 0
          ? equiposVisibles
              .filter((e) => idsEspecificos.includes(e.id))
              .map((e) => e.serial)
          : equiposVisibles.map((e) => e.serial);
      if (serialesLote.length === 0) {
        setError("No hay equipos visibles para imprimir etiquetas QR.");
        return;
      }
      const fmtQr = formato === "carta" ? "CARTA_GRID" : "TERMICA_50X25";
      const token =
        typeof window !== "undefined" ? localStorage.getItem("megalaptop_token") : null;
      const base =
        process.env.NEXT_PUBLIC_API_URL || "https://megalaptop-api.vercel.app";
      const resp = await fetch(`${base}/api/qr/etiquetas-masivas-pdf`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({ seriales: serialesLote, formato: fmtQr }),
      });
      if (!resp.ok) throw new Error("No se pudieron generar las etiquetas QR masivas.");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      window.open(url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudieron generar las etiquetas en serie."
      );
    }
  };

  const buscarTrazabilidad = async (serialParam?: string) => {
    const objetivo = (serialParam ?? serialBuscar).trim();
    if (!objetivo) return;
    setError(null);
    setBuscandoTraz(true);
    setPestana("trazabilidad");
    setSerialBuscar(objetivo.toUpperCase());
    try {
      const resp = await solicitarApi<TrazabilidadEquipo>(
        `/api/logistica/trazabilidad/${encodeURIComponent(objetivo)}`
      );
      setTrazabilidad(resp);
    } catch (err) {
      setTrazabilidad(null);
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se encontró el serial indicado."
      );
    } finally {
      setBuscandoTraz(false);
    }
  };

  const manejarCrearAjuste = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);
    setExito(null);
    try {
      await solicitarApi("/api/logistica/ajustes", {
        method: "POST",
        body: JSON.stringify({
          sucursal_id: Number(sucursalAjuste),
          tipo: tipoAjuste,
          equipo_id: equipoAjuste ? Number(equipoAjuste) : null,
          cantidad: 1,
          motivo: motivoAjuste.trim(),
        }),
      });
      setModalAjuste(false);
      setMotivoAjuste("");
      setExito("Solicitud de ajuste creada (PENDIENTE de aprobación por Dirección).");
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo solicitar el ajuste."
      );
    }
  };

  const revisarAjuste = async (
    id: number,
    decision: "APROBADO" | "RECHAZADO"
  ) => {
    setError(null);
    setExito(null);
    try {
      await solicitarApi(`/api/logistica/ajustes/${id}/revisar`, {
        method: "PATCH",
        body: JSON.stringify({ decision }),
      });
      setExito(`Ajuste marcado como ${decision}.`);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi ? err.message : "No se pudo revisar el ajuste."
      );
    }
  };

  const cambiarEstadoEquipos = async (ids: number[], nuevoEstado: string) => {
    if (ids.length === 0) return;
    setCambiandoEstado(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{ actualizados: number; estado_etiqueta: string }>(
        "/api/preparaciones/estado-masivo",
        {
          method: "PATCH",
          body: JSON.stringify({
            equipo_ids: ids,
            nuevo_estado: nuevoEstado,
            observacion: "Cambio de estado desde Inventario",
          }),
        }
      );
      setExito(
        `${resp.actualizados} equipo(s) actualizados a "${resp.estado_etiqueta}".`
      );
      setSeleccionadosEstado([]);
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo cambiar el estado del equipo."
      );
    } finally {
      setCambiandoEstado(false);
    }
  };

  const saldosComponentesFiltrados = useMemo(() => {
    const lista = kardex?.saldos ?? [];
    const q = busquedaComp.trim().toLowerCase();
    return lista.filter((s) => {
      if (soloConStockComp && s.stock_actual <= 0) return false;
      if (filtroSucursalComp && String(s.sucursal_id) !== filtroSucursalComp)
        return false;
      if (filtroTipoComp && (s.tipo || "").toUpperCase() !== filtroTipoComp)
        return false;
      if (q) {
        const txt = `${s.sku} ${s.descripcion} ${s.categoria || ""} ${s.tipo || ""} ${s.sucursal}`.toLowerCase();
        if (!txt.includes(q)) return false;
      }
      return true;
    });
  }, [
    kardex?.saldos,
    busquedaComp,
    filtroSucursalComp,
    filtroTipoComp,
    soloConStockComp,
  ]);

  const totalUnidadesComponentes = useMemo(
    () =>
      (kardex?.saldos ?? []).reduce(
        (acc, s) => acc + Math.max(0, s.stock_actual),
        0
      ),
    [kardex?.saldos]
  );

  const manejarGuardarStockComponente = async (
    e: React.FormEvent<HTMLFormElement>
  ) => {
    e.preventDefault();
    if (!compEditar) return;
    setError(null);
    setExito(null);
    setGuardandoStockComp(true);
    try {
      const mensajes: string[] = [];
      const nombreLimpio = editNombreComp.trim();
      const skuLimpio = editSkuComp.trim().toUpperCase();
      const cambioCatalogo =
        (nombreLimpio && nombreLimpio !== (compEditar.descripcion || "").trim()) ||
        (skuLimpio && skuLimpio !== (compEditar.sku || "").trim().toUpperCase());

      if (cambioCatalogo) {
        const respCat = await solicitarApi<{ mensaje?: string }>(
          `/api/catalogo/${compEditar.articulo_id}`,
          {
            method: "PATCH",
            body: JSON.stringify({
              descripcion: nombreLimpio || compEditar.descripcion,
              sku: skuLimpio || compEditar.sku,
            }),
          }
        );
        mensajes.push(respCat.mensaje || "Nombre/SKU actualizado.");
      }

      const nuevoStockNum = Math.max(0, Math.floor(Number(nuevoStockComp) || 0));
      if (nuevoStockNum !== compEditar.stock_actual || !cambioCatalogo) {
        const resp = await solicitarApi<{ mensaje: string }>(
          "/api/logistica/inventario/componentes/stock",
          {
            method: "PATCH",
            body: JSON.stringify({
              articulo_id: compEditar.articulo_id,
              sucursal_id: compEditar.sucursal_id,
              nuevo_stock: nuevoStockNum,
              motivo:
                motivoStockComp.trim() ||
                "Ajuste manual desde Inventario",
            }),
          }
        );
        mensajes.push(resp.mensaje);
      }

      setCompEditar(null);
      setMotivoStockComp("");
      setExito(mensajes.join(" · "));
      await cargarTodo();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo actualizar el stock del componente/accesorio."
      );
    } finally {
      setGuardandoStockComp(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-black text-slate-900">
            Inventario, Kardex, Trazabilidad y Ajustes
          </h2>
          <p className="text-sm text-slate-500">
            Stock por serial, Kardex de componentes y aprobaciones de Dirección.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setModalExportarAbierto(true)}
            className="inline-flex items-center gap-1.5 px-3.5 py-2.5 rounded-xl border border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-600 hover:text-white text-xs font-bold cursor-pointer"
          >
            <FileSpreadsheet className="w-4 h-4" />
            Exportar Inventario
          </button>
          {puedeSolicitarAjuste && (
            <button
              type="button"
              onClick={() => setModalAjuste(true)}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-sm font-bold cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              Solicitar ajuste
            </button>
          )}
        </div>
      </div>

      {/* Lista de precios exportable (solo LISTO, sin costos) */}
      <BarraListaPrecios sucursalInicialId={filtroSucursal} />

      {/* Pestañas */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {[
          { id: "equipos", label: `Equipos por Serial (${equipos.length})` },
          ...(puedeEditarInventario
            ? [{ id: "precios_modelo", label: "Precios por Modelo" }]
            : []),
          {
            id: "kardex",
            label: `Componentes y Accesorios (${totalUnidadesComponentes} uds.)`,
          },
          { id: "trazabilidad", label: "Trazabilidad" },
          { id: "reporte_diario", label: "Reporte Diario" },
          { id: "danados", label: "Componentes Dañados" },
          {
            id: "ajustes",
            label: `Ajustes (${ajustes.filter((a) => a.estado === "PENDIENTE").length} pendientes)`,
          },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() =>
              setPestana(
                tab.id as
                  | "equipos"
                  | "precios_modelo"
                  | "kardex"
                  | "trazabilidad"
                  | "reporte_diario"
                  | "danados"
                  | "ajustes"
              )
            }
            className={`px-4 py-2 rounded-xl text-sm font-bold cursor-pointer ${
              pestana === tab.id
                ? "bg-[#1F3673] text-white"
                : "bg-white border border-slate-200 text-slate-700"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {pestana === "precios_modelo" && puedeEditarInventario && (
        <PanelPreciosPorModelo
          sucursales={sucursales}
          verCostos={verCostos}
          alActualizar={() => void cargarTodo()}
        />
      )}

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

      {/* Pestaña: Reporte Diario de Equipos Recibidos y Preparados */}
      {pestana === "reporte_diario" && (
        <PanelReporteDiarioEquipos sucursales={sucursales} />
      )}

      {/* Pestaña: Cementerio / Cuarentena de Componentes Dañados */}
      {pestana === "danados" && (
        <PanelComponentesDanados
          sucursales={sucursales}
          verCostos={verCostos}
          puedeGestionarEstado={
            usuario
              ? ["DIRECCION", "ADMINISTRACION", "LOGISTICA"].includes(usuario.rol)
              : false
          }
          puedeEliminar={esDireccion}
          sucursalPorDefectoId={usuario?.sucursal?.id ?? null}
          origenPorDefecto="STOCK_DANADO"
          onCambioStock={() => void cargarTodo()}
        />
      )}

      {/* Pestaña 1: Equipos por serial / Matriz Multi-Sede */}
      {pestana === "equipos" && (
        <div className="space-y-4">
          {esMultisede && (
            <div className="flex flex-wrap items-center justify-between gap-2 bg-white px-4 py-2.5 rounded-2xl border border-slate-200">
              <span className="text-xs font-bold text-slate-600">
                Modo de visualización (Equipos):
              </span>
              <div className="inline-flex rounded-xl bg-slate-100 p-1">
                <button
                  type="button"
                  onClick={() => setVistaInventario("matriz")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition cursor-pointer ${
                    vistaInventario === "matriz"
                      ? "bg-[#1F3673] text-white shadow-xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  Vista Matriz (por Sede)
                </button>
                <button
                  type="button"
                  onClick={() => setVistaInventario("detallada")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition cursor-pointer ${
                    vistaInventario === "detallada"
                      ? "bg-[#1F3673] text-white shadow-xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  Vista Detallada (lista tradicional)
                </button>
              </div>
            </div>
          )}

          {esMultisede && vistaInventario === "matriz" ? (
            <PanelMatrizMultisede
              tipo="equipos"
              alCompletarTraslado={(msg) => {
                setExito(msg);
                void cargarTodo();
              }}
            />
          ) : (
          <>
          <div className="bg-white p-4 rounded-2xl border border-slate-200 space-y-3">
            <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
              <div className="md:col-span-2 relative">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={busqueda}
                  onChange={(e) => setBusqueda(e.target.value)}
                  placeholder="Buscar por serial, modelo o configuración..."
                  className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <select
                value={filtroSucursal}
                onChange={(e) => setFiltroSucursal(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">Todas las sucursales</option>
                {sucursales.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.nombre}
                  </option>
                ))}
              </select>
              <select
                value={filtroEstado}
                onChange={(e) => setFiltroEstado(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">Todos los estados</option>
                {ESTADOS_EQUIPO.map((e) => (
                  <option key={e} value={e}>
                    {e}
                  </option>
                ))}
              </select>
              <select
                value={filtroEstante}
                onChange={(e) => setFiltroEstante(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
              >
                <option value="">Todos los estantes</option>
                <option value="__SIN_ASIGNAR__">Sin asignar</option>
                {estantesUnicos.map((est) => (
                  <option key={est} value={est}>
                    Estante {est}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
              <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={ordenarPorEstante}
                  onChange={(e) => setOrdenarPorEstante(e.target.checked)}
                />
                Ordenar por ubicación física (Estante)
              </label>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    void descargarExcelApi(
                      "/api/inventario/almacen-cristal/plantilla-estantes",
                      "MegaLaptop_Plantilla_Estantes_Almacen_Cristal.xlsx"
                    )
                  }
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-bold cursor-pointer"
                >
                  <FileSpreadsheet className="w-3.5 h-3.5" />
                  Descargar Planilla de Estantes (.xlsx)
                </button>
                {puedeCambiarEstado && (
                  <button
                    type="button"
                    onClick={() => setModalEstantesCristal(true)}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-xs font-bold cursor-pointer"
                  >
                    <MapPin className="w-3.5 h-3.5" />
                    Reubicar Estantes — Almacén Cristal
                  </button>
                )}
              </div>
            </div>
          </div>

          {puedeCambiarEstado && seleccionadosEstado.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#1F3673]/30 bg-[#EDF3FA] px-4 py-3 text-xs">
              <span className="font-bold text-[#1F3673]">
                {seleccionadosEstado.length} equipo(s) seleccionado(s)
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => void imprimirEtiquetasLote("termica", seleccionadosEstado)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#1F3673] px-3 py-1.5 font-bold text-white hover:bg-[#152652] cursor-pointer"
                >
                  <QrCode className="w-3.5 h-3.5" />
                  Etiquetas 50×30mm ({seleccionadosEstado.length})
                </button>
                <button
                  type="button"
                  onClick={() => void imprimirEtiquetasLote("carta", seleccionadosEstado)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-[#1F3673]/40 bg-white px-3 py-1.5 font-bold text-[#1F3673] hover:bg-slate-50 cursor-pointer"
                >
                  <Printer className="w-3.5 h-3.5" />
                  Etiquetas Carta
                </button>
                <select
                  value={estadoLote}
                  onChange={(e) => setEstadoLote(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-semibold"
                >
                  {OPCIONES_CAMBIO_ESTADO.map((o) => (
                    <option key={o.valor} value={o.valor}>
                      Cambiar a: {o.etiqueta}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  disabled={cambiandoEstado}
                  onClick={() => void cambiarEstadoEquipos(seleccionadosEstado, estadoLote)}
                  className="rounded-lg bg-[#003566] px-3.5 py-1.5 font-bold text-white hover:bg-[#001D3D] disabled:opacity-50 cursor-pointer"
                >
                  {cambiandoEstado ? "Aplicando..." : "Aplicar Cambio Masivo"}
                </button>
              </div>
            </div>
          )}

          {equipos.length > 0 && seleccionadosEstado.length === 0 && (
            <div className="flex flex-wrap items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => void imprimirEtiquetasLote("termica")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#1F3673]/30 bg-white px-3.5 py-2 text-xs font-bold text-[#1F3673] hover:bg-[#EEF4FB] cursor-pointer"
              >
                <QrCode className="w-3.5 h-3.5" />
                Imprimir Etiquetas 50×30mm (filtrados)
              </button>
              <button
                type="button"
                onClick={() => void imprimirEtiquetasLote("carta")}
                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 cursor-pointer"
              >
                <Printer className="w-3.5 h-3.5" />
                Hoja Carta (filtrados)
              </button>
            </div>
          )}

          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            {cargando ? (
              <div className="p-6 space-y-3">
                {[1, 2, 3].map((i) => (
                  <div
                    key={i}
                    className="h-12 rounded-xl bg-slate-100 animate-pulse"
                  />
                ))}
              </div>
            ) : equipos.length === 0 ? (
              <div className="p-10 text-center space-y-2">
                <Boxes className="w-10 h-10 text-slate-300 mx-auto" />
                <p className="text-sm font-semibold text-slate-600">
                  No hay equipos registrados con los filtros seleccionados.
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      {puedeCambiarEstado && <th className="px-3 py-3 w-8"></th>}
                      <th className="px-4 py-3">Serial</th>
                      <th className="px-4 py-3">Modelo</th>
                      <th className="px-4 py-3">Ubicación</th>
                      <th className="px-4 py-3">Estante</th>
                      <th className="px-4 py-3">Estado</th>
                      <th className="px-4 py-3 text-right">Promo USD</th>
                      {verCostos && (
                        <>
                          <th className="px-4 py-3 text-right">Compra</th>
                          <th className="px-4 py-3 text-right">Flete</th>
                          <th className="px-4 py-3 text-right">Costo Total</th>
                        </>
                      )}
                      <th className="px-4 py-3 text-right">Vida</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {equiposVisibles.map((eq) => {
                      const bloqueadoEstado =
                        eq.estado === "VENDIDO" || eq.estado === "EN_TRANSITO";
                      const valorSelect =
                        eq.estado === "LISTO" ? "DISPONIBLE" : eq.estado;
                      return (
                      <tr key={eq.id} className="hover:bg-slate-50">
                        {puedeCambiarEstado && (
                          <td className="px-3 py-3">
                            <input
                              type="checkbox"
                              disabled={bloqueadoEstado}
                              checked={seleccionadosEstado.includes(eq.id)}
                              onChange={() =>
                                setSeleccionadosEstado((prev) =>
                                  prev.includes(eq.id)
                                    ? prev.filter((x) => x !== eq.id)
                                    : [...prev, eq.id]
                                )
                              }
                            />
                          </td>
                        )}
                        <td className="px-4 py-3 font-mono font-bold text-slate-900">
                          <div>{eq.serial}</div>
                          {eq.es_consignacion && (
                            <span className="mt-1 inline-block rounded-full bg-amber-100 px-2 py-0.5 font-sans text-[10px] font-bold text-amber-800">
                              Consignación{eq.consignante_nombre ? ` · ${eq.consignante_nombre}` : ""}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold">{eq.modelo || "—"}</p>
                          <p className="text-xs text-slate-500">
                            {eq.configuracion}
                          </p>
                        </td>
                        <td className="px-4 py-3">{eq.ubicacion}</td>
                        <td className="px-4 py-3 whitespace-nowrap">
                          {eq.estante_ubicacion ? (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-emerald-50 border border-emerald-200 font-mono text-xs font-bold text-emerald-800">
                              <MapPin className="w-3 h-3" />
                              {eq.estante_ubicacion}
                            </span>
                          ) : (
                            <span className="text-xs text-slate-400">Sin asignar</span>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          {puedeCambiarEstado && !bloqueadoEstado ? (
                            <select
                              disabled={cambiandoEstado}
                              value={valorSelect}
                              onChange={(e) =>
                                void cambiarEstadoEquipos([eq.id], e.target.value)
                              }
                              className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-bold text-[#001D3D]"
                            >
                              {OPCIONES_CAMBIO_ESTADO.map((o) => (
                                <option key={o.valor} value={o.valor}>
                                  {o.etiqueta}
                                </option>
                              ))}
                            </select>
                          ) : (
                            <span className="px-2 py-0.5 rounded-full text-xs font-bold bg-slate-100 text-slate-800">
                              {eq.estado === "LISTO" ? "Disponible (POS)" : eq.estado}
                            </span>
                          )}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="font-bold text-emerald-700">
                            {formatearUsd(eq.precio_promo_usd)}
                          </div>
                          <div className="flex flex-wrap justify-end gap-1 mt-0.5">
                            {eq.precio_personalizado && (
                              <span
                                title={eq.motivo_precio_personalizado || "Precio personalizado"}
                                className="px-1.5 py-0.5 rounded bg-indigo-100 text-indigo-800 text-[10px] font-bold"
                              >
                                Precio manual
                              </span>
                            )}
                            {puedeVerAlertaMargen && eq.alerta_margen_bajo && (
                              <span
                                title={
                                  eq.margen_bruto_pct != null
                                    ? `Margen: ${eq.margen_bruto_pct}%`
                                    : "Revisar margen vs costo"
                                }
                                className={`px-1.5 py-0.5 rounded text-[10px] font-black ${
                                  eq.tipo_alerta_margen === "BAJO_COSTO"
                                    ? "bg-red-100 text-red-800 border border-red-200"
                                    : "bg-amber-100 text-amber-900 border border-amber-200"
                                }`}
                              >
                                {eq.tipo_alerta_margen === "BAJO_COSTO"
                                  ? "Bajo costo"
                                  : "Margen bajo"}
                              </span>
                            )}
                          </div>
                        </td>
                        {verCostos && (
                          <>
                            <td className="px-4 py-3 text-right text-slate-600">
                              {formatearUsd(eq.costo_compra_usd)}
                            </td>
                            <td className="px-4 py-3 text-right text-slate-600">
                              {formatearUsd(eq.costo_flete_usd)}
                            </td>
                            <td className="px-4 py-3 text-right font-bold text-slate-900">
                              {formatearUsd(eq.costo_total_usd)}
                            </td>
                          </>
                        )}
                        <td className="px-4 py-3 text-right space-x-2 whitespace-nowrap">
                          <button
                            type="button"
                            onClick={() => void imprimirEtiquetaEquipo(eq.serial, "termica", "recepcion")}
                            title="Imprimir etiqueta de Recepción 50×30mm (QR + Code128)"
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-600 hover:text-white text-xs font-bold cursor-pointer"
                          >
                            <QrCode className="w-3 h-3" />
                            Recep.
                          </button>
                          <button
                            type="button"
                            onClick={() => void imprimirEtiquetaEquipo(eq.serial, "termica", "final")}
                            title="Imprimir etiqueta Final 50×30mm con CPU | RAM | Disco (QR + Code128)"
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 bg-white text-slate-700 hover:bg-[#1F3673] hover:text-white hover:border-[#1F3673] text-xs font-bold cursor-pointer"
                          >
                            <QrCode className="w-3 h-3" />
                            Final
                          </button>
                          {(esDireccion || usuario?.rol === "ADMINISTRACION") &&
                            eq.es_consignacion &&
                            eq.estado !== "VENDIDO" &&
                            eq.estado !== "DEVUELTO_CONSIGNANTE" && (
                              <button
                                type="button"
                                onClick={async () => {
                                  const motivo = window.prompt(
                                    `Devolver equipo en consignación ${eq.serial} (${eq.modelo}) a ${eq.consignante_nombre || "consignante"}.\nIndica el motivo:`,
                                    "Devolución de equipo en consignación"
                                  );
                                  if (motivo === null) return;
                                  try {
                                    setError(null);
                                    const res = await solicitarApi<{
                                      codigo_acta: string;
                                      acta_pdf_url: string;
                                      mensaje: string;
                                    }>("/api/admin/cxp/consignaciones/devolver", {
                                      method: "POST",
                                      body: JSON.stringify({
                                        equipo_ids: [eq.id],
                                        motivo: motivo.trim() || "Devolución de equipo en consignación",
                                        recibido_por: eq.consignante_nombre || "",
                                      }),
                                    });
                                    setExito(res.mensaje);
                                    await cargarTodo();
                                    await abrirPdfEnPestanaApi(res.acta_pdf_url);
                                  } catch (err) {
                                    setError(
                                      err instanceof ErrorApi
                                        ? err.message
                                        : "No se pudo devolver el equipo en consignación."
                                    );
                                  }
                                }}
                                title="Devolver este equipo al consignante y emitir Acta PDF"
                                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-amber-300 bg-amber-50 text-amber-900 hover:bg-amber-600 hover:text-white text-xs font-bold cursor-pointer"
                              >
                                Devolver Consig.
                              </button>
                            )}
                          {esDireccion && (
                            <button
                              type="button"
                              onClick={() => setEquipoPrecioManual(eq)}
                              title="Editar precio manual o restaurar al Tabulador 2026 (solo Dirección)"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-600 hover:text-white text-xs font-bold cursor-pointer"
                            >
                              Precio
                            </button>
                          )}
                          {puedeCambiarEstado && (
                            <button
                              type="button"
                              onClick={() => {
                                setEquipoEditando(eq);
                                setEditEqModelo(eq.modelo || "");
                                setEditEqConfig(eq.configuracion || "");
                                setEditEqPrecio(String(eq.precio_promo_usd ?? 0));
                                setEditEqCosto(String(eq.costo_compra_usd ?? 0));
                                setEditEqNota("");
                              }}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-[#1F3673]/30 bg-[#EEF4FB] text-[#1F3673] hover:bg-[#1F3673] hover:text-white text-xs font-bold cursor-pointer"
                            >
                              <Pencil className="w-3 h-3" />
                              Editar
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void buscarTrazabilidad(eq.serial)}
                            className="text-xs font-bold text-[#1F3673] hover:underline cursor-pointer"
                          >
                            Ver línea de tiempo
                          </button>
                        </td>
                      </tr>
                    );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          </>
          )}
        </div>
      )}

      <ModalEstantesCristal
        abierto={modalEstantesCristal}
        alCerrar={() => setModalEstantesCristal(false)}
        alCompletar={(msg) => {
          setExito(msg);
          void cargarTodo();
        }}
      />

      <ModalPrecioManualEquipo
        equipo={equipoPrecioManual}
        onCerrar={() => setEquipoPrecioManual(null)}
        onActualizado={(msg) => {
          setExito(msg);
          void cargarTodo();
        }}
      />

      {equipoEditando && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-[#0F172A]">
              Editar equipo {equipoEditando.serial}
            </h3>
            <form
              onSubmit={async (e) => {
                e.preventDefault();
                setGuardandoEq(true);
                setError(null);
                setExito(null);
                try {
                  await solicitarApi(`/api/inventario/equipos/${equipoEditando.id}`, {
                    method: "PATCH",
                    body: JSON.stringify({
                      modelo: editEqModelo.trim(),
                      configuracion: editEqConfig.trim(),
                      precio_promo_usd: Number(editEqPrecio || 0),
                      costo_compra_usd: verCostos ? Number(editEqCosto || 0) : undefined,
                      nota: editEqNota.trim() || undefined,
                    }),
                  });
                  setEquipoEditando(null);
                  setExito(`Equipo ${equipoEditando.serial} actualizado.`);
                  await cargarTodo();
                } catch (err) {
                  setError(
                    err instanceof ErrorApi
                      ? err.message
                      : "No se pudo actualizar el equipo."
                  );
                } finally {
                  setGuardandoEq(false);
                }
              }}
              className="space-y-3"
            >
              <input
                type="text"
                required
                value={editEqModelo}
                onChange={(e) => setEditEqModelo(e.target.value)}
                placeholder="Modelo"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <input
                type="text"
                value={editEqConfig}
                onChange={(e) => setEditEqConfig(e.target.value)}
                placeholder="Configuración (CPU / RAM / SSD)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <div className="grid grid-cols-2 gap-2">
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  required
                  value={editEqPrecio}
                  onChange={(e) => setEditEqPrecio(e.target.value)}
                  placeholder="Precio Promo USD"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
                {verCostos && (
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={editEqCosto}
                    onChange={(e) => setEditEqCosto(e.target.value)}
                    placeholder="Costo Compra USD"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                  />
                )}
              </div>
              <input
                type="text"
                value={editEqNota}
                onChange={(e) => setEditEqNota(e.target.value)}
                placeholder="Nota (opcional)"
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setEquipoEditando(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={guardandoEq}
                  className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-sm font-bold cursor-pointer disabled:opacity-50"
                >
                  {guardandoEq ? "Guardando..." : "Guardar cambios"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Pestaña 2: Componentes y Accesorios (Stock por SKU y Sucursal / Matriz Multi-Sede) */}
      {pestana === "kardex" && (
        <div className="space-y-4">
          {esMultisede && (
            <div className="flex flex-wrap items-center justify-between gap-2 bg-white px-4 py-2.5 rounded-2xl border border-slate-200">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-bold text-slate-600">
                  Modo de visualización:
                </span>
                {vistaInventario === "matriz" && (
                  <div className="inline-flex rounded-xl bg-amber-50 border border-amber-200 p-0.5">
                    <button
                      type="button"
                      onClick={() => setTipoMatrizKardex("componentes")}
                      className={`px-3 py-1 rounded-lg text-xs font-bold cursor-pointer ${
                        tipoMatrizKardex === "componentes"
                          ? "bg-amber-600 text-white"
                          : "text-amber-900"
                      }`}
                    >
                      Componentes
                    </button>
                    <button
                      type="button"
                      onClick={() => setTipoMatrizKardex("accesorios")}
                      className={`px-3 py-1 rounded-lg text-xs font-bold cursor-pointer ${
                        tipoMatrizKardex === "accesorios"
                          ? "bg-amber-600 text-white"
                          : "text-amber-900"
                      }`}
                    >
                      Accesorios
                    </button>
                  </div>
                )}
              </div>
              <div className="inline-flex rounded-xl bg-slate-100 p-1">
                <button
                  type="button"
                  onClick={() => setVistaInventario("matriz")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition cursor-pointer ${
                    vistaInventario === "matriz"
                      ? "bg-[#1F3673] text-white shadow-xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  Vista Matriz (por Sede)
                </button>
                <button
                  type="button"
                  onClick={() => setVistaInventario("detallada")}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold transition cursor-pointer ${
                    vistaInventario === "detallada"
                      ? "bg-[#1F3673] text-white shadow-xs"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  Vista Detallada (lista tradicional)
                </button>
              </div>
            </div>
          )}

          {esMultisede && vistaInventario === "matriz" ? (
            <PanelMatrizMultisede
              tipo={tipoMatrizKardex}
              alCompletarTraslado={(msg) => {
                setExito(msg);
                void cargarTodo();
              }}
            />
          ) : (
          <>
          <div className="bg-white p-4 rounded-2xl border border-slate-200 grid grid-cols-1 md:grid-cols-5 gap-3 items-center">
            <div className="md:col-span-2 relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={busquedaComp}
                onChange={(e) => setBusquedaComp(e.target.value)}
                placeholder="Buscar SKU, componente, cargador, RAM, SSD..."
                className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <select
              value={filtroSucursalComp}
              onChange={(e) => setFiltroSucursalComp(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Todas las sucursales</option>
              {sucursales.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.nombre}
                </option>
              ))}
            </select>
            <select
              value={filtroTipoComp}
              onChange={(e) => setFiltroTipoComp(e.target.value)}
              className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
            >
              <option value="">Todos los tipos</option>
              <option value="COMPONENTE">Componentes</option>
              <option value="ACCESORIO">Accesorios</option>
              <option value="SERVICIO">Servicios</option>
            </select>
            <label className="flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={soloConStockComp}
                onChange={(e) => setSoloConStockComp(e.target.checked)}
              />
              Solo con stock &gt; 0
            </label>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
            {saldosComponentesFiltrados.length === 0 ? (
              <div className="p-10 text-center text-sm text-slate-500">
                No hay componentes ni accesorios que coincidan con los filtros actuales.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                    <tr>
                      <th className="px-4 py-3">SKU</th>
                      <th className="px-4 py-3">Descripción</th>
                      <th className="px-4 py-3">Tipo</th>
                      <th className="px-4 py-3">Sucursal</th>
                      <th className="px-4 py-3 text-right">Precio Promo</th>
                      {verCostos && (
                        <th className="px-4 py-3 text-right">Costo Ref.</th>
                      )}
                      <th className="px-4 py-3 text-right">Stock</th>
                      <th className="px-4 py-3 text-right">Acciones</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {saldosComponentesFiltrados.map((s) => (
                      <tr
                        key={`${s.articulo_id}-${s.sucursal_id}`}
                        className="hover:bg-slate-50"
                      >
                        <td className="px-4 py-3 font-mono font-bold text-slate-900">
                          {s.sku}
                        </td>
                        <td className="px-4 py-3">
                          <p className="font-semibold text-slate-900">
                            {s.descripcion}
                          </p>
                          {s.categoria && (
                            <p className="text-[11px] text-slate-500">
                              {s.categoria}
                            </p>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-bold bg-sky-50 text-[#1F3673]">
                            {s.tipo || "COMPONENTE"}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-slate-700">
                          {s.sucursal}
                        </td>
                        <td className="px-4 py-3 text-right font-bold tabular-nums text-emerald-700">
                          {formatearUsd(s.precio_promo_usd ?? 0)}
                        </td>
                        {verCostos && (
                          <td className="px-4 py-3 text-right font-semibold tabular-nums text-slate-600">
                            {formatearUsd(s.costo_referencia_usd ?? 0)}
                          </td>
                        )}
                        <td className="px-4 py-3 text-right font-black tabular-nums text-slate-900">
                          {s.stock_actual}
                        </td>
                        <td className="px-4 py-3 text-right whitespace-nowrap space-x-2">
                          <button
                            type="button"
                            onClick={() =>
                              void imprimirEtiquetaArticulo(
                                s.articulo_id,
                                s.sku,
                                "termica",
                                s.stock_actual
                              )
                            }
                            title="Imprimir etiqueta térmica 50×30mm con QR y código de barras del SKU"
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-300 bg-white hover:bg-[#152652] hover:text-white text-xs font-bold text-[#152652] transition-colors cursor-pointer"
                          >
                            <Printer className="w-3.5 h-3.5 text-[#1F3673]" />
                            QR 50×30
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              void imprimirEtiquetaArticulo(
                                s.articulo_id,
                                s.sku,
                                "carta",
                                s.stock_actual
                              )
                            }
                            title="Imprimir etiqueta en hoja Carta (2×4) con QR del SKU"
                            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg border border-slate-200 bg-slate-50 hover:bg-slate-200 text-xs font-semibold text-slate-700 cursor-pointer"
                          >
                            Carta
                          </button>
                          {puedeEditarInventario && (
                            <button
                              type="button"
                              onClick={() => {
                                setCompEditar(s);
                                setEditNombreComp(s.descripcion || "");
                                setEditSkuComp(s.sku || "");
                                setNuevoStockComp(String(s.stock_actual));
                                setMotivoStockComp("");
                              }}
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg border border-slate-300 hover:border-[#0FA8E0] text-xs font-bold text-slate-700 cursor-pointer"
                            >
                              <Pencil className="w-3.5 h-3.5 text-[#0FA8E0]" />
                              Editar
                            </button>
                          )}
                          {permisos.puedeRegistrarTraslados && s.stock_actual > 0 && (
                            <Link
                              href="/dashboard/logistica/traslados"
                              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[#0FA8E0]/10 hover:bg-[#0FA8E0]/20 text-xs font-bold text-[#1F3673]"
                            >
                              <Truck className="w-3.5 h-3.5 text-[#0FA8E0]" />
                              Trasladar
                            </Link>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
          </>
          )}

          {compEditar && (
            <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
              <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
                <div>
                  <h3 className="text-lg font-black text-slate-900">
                    Editar Componente / Accesorio
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    <strong>{compEditar.sku}</strong> · {compEditar.sucursal}
                  </p>
                </div>
                <form
                  onSubmit={manejarGuardarStockComponente}
                  className="space-y-3"
                >
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Nombre / Descripción del producto
                    </label>
                    <input
                      type="text"
                      required
                      value={editNombreComp}
                      onChange={(e) => setEditNombreComp(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-semibold text-slate-900"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      SKU (código único)
                    </label>
                    <input
                      type="text"
                      required
                      value={editSkuComp}
                      onChange={(e) => setEditSkuComp(e.target.value.toUpperCase())}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono font-bold uppercase text-slate-800"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div className="p-3 rounded-xl bg-slate-50 border border-slate-200">
                      <p className="text-[11px] font-bold text-slate-500">
                        Stock actual
                      </p>
                      <p className="text-xl font-black text-slate-900 tabular-nums">
                        {compEditar.stock_actual}
                      </p>
                    </div>
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Nuevo stock exacto
                      </label>
                      <input
                        type="number"
                        min={0}
                        required
                        value={nuevoStockComp}
                        onChange={(e) => setNuevoStockComp(e.target.value)}
                        className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-base font-black tabular-nums"
                      />
                    </div>
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Motivo del ajuste (obligatorio si cambias el stock)
                    </label>
                    <input
                      type="text"
                      required={Number(nuevoStockComp) !== compEditar.stock_actual}
                      value={motivoStockComp}
                      onChange={(e) => setMotivoStockComp(e.target.value)}
                      placeholder="Ej. Corrección de nombre, conteo físico..."
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                    />
                  </div>
                  <div className="flex justify-end gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => setCompEditar(null)}
                      className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                    >
                      Cancelar
                    </button>
                    <button
                      type="submit"
                      disabled={guardandoStockComp}
                      className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-sm font-bold disabled:opacity-60 cursor-pointer"
                    >
                      {guardandoStockComp ? "Guardando..." : "Guardar cambios"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Pestaña 3: Trazabilidad por Serial */}
      {pestana === "trazabilidad" && (
        <div className="space-y-4">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void buscarTrazabilidad();
            }}
            className="bg-white p-4 rounded-2xl border border-slate-200 flex gap-2"
          >
            <input
              type="text"
              value={serialBuscar}
              onChange={(e) => setSerialBuscar(e.target.value)}
              placeholder="Ingresa el número de serial exacto..."
              className="flex-1 px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono"
            />
            <button
              type="submit"
              disabled={buscandoTraz}
              className="px-5 py-2 rounded-xl bg-[#003566] text-white text-sm font-bold cursor-pointer"
            >
              {buscandoTraz ? "Buscando..." : "Rastrear"}
            </button>
          </form>

          {trazabilidad && (
            <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
                <div>
                  <p className="text-xs font-mono font-bold text-[#003566]">
                    {trazabilidad.equipo.serial}
                  </p>
                  <h3 className="text-lg font-black text-slate-900">
                    {trazabilidad.equipo.modelo || "Equipo"} ·{" "}
                    {trazabilidad.equipo.ubicacion}
                  </h3>
                </div>
                <span className="px-3 py-1 rounded-full bg-orange-100 text-[#001D3D] text-xs font-black">
                  {trazabilidad.equipo.estado}
                </span>
              </div>

              <div className="space-y-3">
                {trazabilidad.linea_tiempo.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    Sin movimientos registrados aún.
                  </p>
                ) : (
                  trazabilidad.linea_tiempo.map((ev, i) => (
                    <div
                      key={i}
                      className="flex items-start gap-3 p-3 rounded-xl bg-slate-50 border border-slate-200"
                    >
                      <Clock className="w-4 h-4 text-[#003566] mt-0.5 shrink-0" />
                      <div className="text-xs space-y-0.5">
                        <p className="font-bold text-slate-900">
                          {ev.tipo} · {ev.sucursal}{" "}
                          {ev.documento_ref ? `(${ev.documento_ref})` : ""}
                        </p>
                        <p className="text-slate-600">{ev.motivo}</p>
                        <p className="text-[11px] text-slate-400">
                          {ev.fecha.slice(0, 19).replace("T", " ")} ·{" "}
                          {ev.usuario || "Sistema"}
                        </p>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Pestaña 4: Ajustes */}
      {pestana === "ajustes" && (
        <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
          {ajustes.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">
              No hay solicitudes de ajuste registradas.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-xs uppercase text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Ajuste</th>
                    <th className="px-4 py-3">Tipo / Ítem</th>
                    <th className="px-4 py-3">Motivo</th>
                    <th className="px-4 py-3">Estado</th>
                    <th className="px-4 py-3 text-right">Revisión Dirección</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {ajustes.map((a) => (
                    <tr key={a.id}>
                      <td className="px-4 py-3">
                        <p className="font-mono font-bold">{a.numero_ajuste}</p>
                        <p className="text-xs text-slate-500">
                          Por: {a.solicitado_por}
                        </p>
                      </td>
                      <td className="px-4 py-3 text-xs">
                        <span className="font-bold">{a.tipo}</span> ·{" "}
                        {a.serial || a.sku}
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-600">
                        {a.motivo}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-xs font-bold ${
                            a.estado === "APROBADO"
                              ? "bg-emerald-50 text-emerald-700"
                              : a.estado === "RECHAZADO"
                              ? "bg-red-50 text-red-700"
                              : "bg-amber-50 text-amber-800"
                          }`}
                        >
                          {a.estado}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right space-x-2">
                        {esDireccion && a.estado === "PENDIENTE" ? (
                          <>
                            <button
                              type="button"
                              onClick={() =>
                                void revisarAjuste(a.id, "APROBADO")
                              }
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-bold cursor-pointer"
                            >
                              <ShieldCheck className="w-3.5 h-3.5" />
                              Aprobar
                            </button>
                            <button
                              type="button"
                              onClick={() =>
                                void revisarAjuste(a.id, "RECHAZADO")
                              }
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-red-300 text-red-700 text-xs font-bold cursor-pointer"
                            >
                              <XCircle className="w-3.5 h-3.5" />
                              Rechazar
                            </button>
                          </>
                        ) : (
                          <span className="text-xs text-slate-400">
                            {a.revisado_por || "Esperando Dirección"}
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Modal solicitar ajuste */}
      {modalAjuste && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-xl space-y-4">
            <h3 className="text-lg font-black text-slate-900">
              Solicitar ajuste de inventario
            </h3>
            <form onSubmit={manejarCrearAjuste} className="space-y-3">
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Sucursal
                </label>
                <select
                  required
                  value={sucursalAjuste}
                  onChange={(e) => setSucursalAjuste(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">Seleccionar...</option>
                  {sucursales.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nombre}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Tipo de ajuste
                </label>
                <select
                  value={tipoAjuste}
                  onChange={(e) => setTipoAjuste(e.target.value as TipoAjuste)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="BAJA_EQUIPO">BAJA_EQUIPO (Cementerio)</option>
                  <option value="CORRECCION_MAS">CORRECCION_MAS</option>
                  <option value="CORRECCION_MENOS">CORRECCION_MENOS</option>
                </select>
              </div>
              {tipoAjuste === "BAJA_EQUIPO" && (
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Equipo
                  </label>
                  <select
                    required
                    value={equipoAjuste}
                    onChange={(e) => setEquipoAjuste(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar serial...</option>
                    {equipos
                      .filter((e) => e.estado !== "CEMENTERIO")
                      .map((e) => (
                        <option key={e.id} value={e.id}>
                          {e.serial} — {e.modelo}
                        </option>
                      ))}
                  </select>
                </div>
              )}
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  Motivo obligatorio
                </label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={motivoAjuste}
                  onChange={(e) => setMotivoAjuste(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setModalAjuste(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold cursor-pointer"
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-xl bg-[#003566] text-white text-sm font-bold cursor-pointer"
                >
                  Enviar a Dirección
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ModalExportarInventario
        abierto={modalExportarAbierto}
        alCerrar={() => setModalExportarAbierto(false)}
        tipoInicial={((): TipoExportInventario => {
          if (pestana === "equipos" || pestana === "precios_modelo") return "equipos";
          if (pestana === "kardex") {
            if (filtroTipoComp === "COMPONENTE") return "componentes";
            if (filtroTipoComp === "ACCESORIO") return "accesorios";
            return "todos";
          }
          return "todos";
        })()}
        puedeVerCostos={puedeExportarConCosto}
        filtros={{
          ubicacion_id: pestana === "kardex" ? filtroSucursalComp || null : filtroSucursal || null,
          estado: pestana === "equipos" ? filtroEstado || null : null,
          estante: pestana === "equipos" ? filtroEstante || null : null,
          busqueda: pestana === "kardex" ? busquedaComp || null : busqueda || null,
        }}
        resumenFiltros={
          [
            (pestana === "kardex" ? filtroSucursalComp : filtroSucursal)
              ? `Sede: ${
                  sucursales.find(
                    (s) => String(s.id) === String(pestana === "kardex" ? filtroSucursalComp : filtroSucursal)
                  )?.nombre || "Seleccionada"
                }`
              : null,
            pestana === "equipos" && filtroEstado ? `Estado: ${filtroEstado}` : null,
            pestana === "equipos" && filtroEstante
              ? `Estante: ${filtroEstante === "__SIN_ASIGNAR__" ? "Sin asignar" : filtroEstante}`
              : null,
            (pestana === "kardex" ? busquedaComp : busqueda).trim()
              ? `Búsqueda: "${(pestana === "kardex" ? busquedaComp : busqueda).trim()}"`
              : null,
          ]
            .filter(Boolean)
            .join(" · ") || "Sin filtros (todo el inventario activo)"
        }
      />
    </div>
  );
}
