"use client";

import React, { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  History,
  Laptop,
  Package,
  ShieldCheck,
  UserPlus,
  X,
} from "lucide-react";
import { ErrorApi, fechaHoyCaracas, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface ClienteItem {
  id: number;
  nombre: string;
  documento?: string;
  telefono?: string;
}

interface EquipoSustitutoItem {
  id: number;
  serial: string;
  modelo: string;
  estado: string;
  ubicacion?: string | null;
  ubicacion_nombre?: string | null;
}

interface ArticuloSustitutoItem {
  id: number;
  sku: string;
  descripcion: string;
  nombre?: string;
  tipo?: string;
  categoria?: string;
}

interface CatalogoResp {
  elementos?: ArticuloSustitutoItem[];
}

type ResolucionInmediata = "SOLO_RECIBIR" | "CAMBIO_EQUIPO" | "CAMBIO_COMPONENTE";

interface Props {
  abierto: boolean;
  onCerrar: () => void;
  onCreada: (mensaje: string) => void;
  sucursales: Sucursal[];
  rolUsuario?: string;
}

export default function ModalNuevaGarantia({
  abierto,
  onCerrar,
  onCreada,
  sucursales,
  rolUsuario,
}: Props) {
  const puedeExcepcion = rolUsuario === "DIRECCION" || rolUsuario === "ADMINISTRACION";
  const [modo, setModo] = useState<"SISTEMA" | "HISTORICA">("HISTORICA");
  const [sucursalId, setSucursalId] = useState("");
  const [clientes, setClientes] = useState<ClienteItem[]>([]);
  const [busquedaCliente, setBusquedaCliente] = useState("");
  const [clienteId, setClienteId] = useState<string>("");
  const [crearClienteRapido, setCrearClienteRapido] = useState(false);
  const [clienteNombre, setClienteNombre] = useState("");
  const [clienteCedula, setClienteCedula] = useState("");
  const [clienteTelefono, setClienteTelefono] = useState("");

  // Flujo sistema
  const [serialSistema, setSerialSistema] = useState("");
  const [notaSistema, setNotaSistema] = useState("");

  // Flujo histórico
  const [fechaCompraOriginal, setFechaCompraOriginal] = useState("");
  const [nroNotaHistorica, setNroNotaHistorica] = useState("");
  const [sucursalVentaOriginal, setSucursalVentaOriginal] = useState("");
  const [tipoItem, setTipoItem] = useState<"EQUIPO" | "COMPONENTE">("EQUIPO");
  const [serialHistorico, setSerialHistorico] = useState("");
  const [marcaModelo, setMarcaModelo] = useState("");
  const [descComponente, setDescComponente] = useState("");
  const [traeCargador, setTraeCargador] = useState(false);
  const [excepcionFueraPlazo, setExcepcionFueraPlazo] = useState(false);

  // Comunes
  const [fallaReportada, setFallaReportada] = useState("");
  const [estadoFisico, setEstadoFisico] = useState("");

  // Cambio directo inmediato (opcional)
  const [resolucionInmediata, setResolucionInmediata] =
    useState<ResolucionInmediata>("SOLO_RECIBIR");
  const [equiposListos, setEquiposListos] = useState<EquipoSustitutoItem[]>([]);
  const [articulosCatalogo, setArticulosCatalogo] = useState<ArticuloSustitutoItem[]>([]);
  const [busquedaSustituto, setBusquedaSustituto] = useState("");
  const [equipoSustitutoId, setEquipoSustitutoId] = useState("");
  const [cambiarCargador, setCambiarCargador] = useState(false);
  const [busquedaCargador, setBusquedaCargador] = useState("");
  const [cargadorEntregadoId, setCargadorEntregadoId] = useState("");
  const [cargadorDevueltoId, setCargadorDevueltoId] = useState("");
  const [cargadorDevueltoDanado, setCargadorDevueltoDanado] = useState(false);
  const [componenteSustitutoId, setComponenteSustitutoId] = useState("");
  const [cantidadSustituto, setCantidadSustituto] = useState("1");
  const [notaResolucion, setNotaResolucion] = useState("");

  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    setError(null);
    const activas = sucursales.filter((s) => s.estado === "ACTIVA");
    if (!sucursalId && activas.length > 0) {
      setSucursalId(String(activas[0].id));
    }
    Promise.all([
      solicitarApi<ClienteItem[]>("/api/terceros?tipo=CLIENTE").catch(() => []),
      solicitarApi<EquipoSustitutoItem[]>(
        "/api/logistica/inventario/equipos?estado=LISTO&por_pagina=500"
      ).catch(() => []),
      solicitarApi<CatalogoResp | ArticuloSustitutoItem[]>(
        "/api/catalogo?por_pagina=1000"
      ).catch(() => []),
    ]).then(([cliRes, eqRes, catRes]) => {
      setClientes(Array.isArray(cliRes) ? cliRes : []);
      setEquiposListos(Array.isArray(eqRes) ? eqRes : []);
      const listaArts = Array.isArray(catRes)
        ? catRes
        : Array.isArray(catRes?.elementos)
        ? catRes.elementos
        : [];
      setArticulosCatalogo(
        listaArts.filter((a) => (a.tipo || "").toUpperCase() !== "SERVICIO")
      );
    });
  }, [abierto, sucursales, sucursalId]);

  const equiposSustitutosFiltrados = useMemo(() => {
    const q = busquedaSustituto.trim().toLowerCase();
    if (!q) return equiposListos;
    return equiposListos.filter(
      (eq) =>
        (eq.serial || "").toLowerCase().includes(q) ||
        (eq.modelo || "").toLowerCase().includes(q) ||
        (eq.ubicacion || eq.ubicacion_nombre || "").toLowerCase().includes(q)
    );
  }, [equiposListos, busquedaSustituto]);

  const articulosSustitutosFiltrados = useMemo(() => {
    const q = busquedaSustituto.trim().toLowerCase();
    if (!q) return articulosCatalogo;
    return articulosCatalogo.filter(
      (a) =>
        (a.sku || "").toLowerCase().includes(q) ||
        (a.descripcion || a.nombre || "").toLowerCase().includes(q) ||
        (a.categoria || "").toLowerCase().includes(q)
    );
  }, [articulosCatalogo, busquedaSustituto]);

  const cargadoresFiltrados = useMemo(() => {
    const q = busquedaCargador.trim().toLowerCase();
    const soloCarg = articulosCatalogo.filter(
      (a) =>
        (a.sku || "").toLowerCase().includes("carg") ||
        (a.descripcion || a.nombre || "").toLowerCase().includes("cargador") ||
        (a.categoria || "").toLowerCase().includes("cargador")
    );
    const base = soloCarg.length > 0 ? soloCarg : articulosCatalogo;
    if (!q) return base;
    return articulosCatalogo.filter(
      (a) =>
        (a.sku || "").toLowerCase().includes(q) ||
        (a.descripcion || a.nombre || "").toLowerCase().includes(q)
    );
  }, [articulosCatalogo, busquedaCargador]);

  const clientesFiltrados = useMemo(() => {
    const q = busquedaCliente.trim().toLowerCase();
    if (!q) return clientes.slice(0, 40);
    return clientes
      .filter((c) =>
        `${c.nombre || ""} ${c.documento || ""} ${c.telefono || ""}`
          .toLowerCase()
          .includes(q)
      )
      .slice(0, 40);
  }, [clientes, busquedaCliente]);

  const calculoVigencia = useMemo(() => {
    if (!fechaCompraOriginal) return null;
    const hoyStr = fechaHoyCaracas();
    const hoyMs = Date.parse(`${hoyStr}T00:00:00Z`);
    const compraMs = Date.parse(`${fechaCompraOriginal}T00:00:00Z`);
    if (Number.isNaN(hoyMs) || Number.isNaN(compraMs)) return null;
    const dias = Math.max(0, Math.floor((hoyMs - compraMs) / (1000 * 60 * 60 * 24)));
    return { dias, vigente: dias <= 180 };
  }, [fechaCompraOriginal]);

  if (!abierto) return null;

  const limpiarYcerrar = () => {
    setError(null);
    onCerrar();
  };

  const manejarGuardar = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setError(null);

    if (modo === "HISTORICA") {
      if (!fechaCompraOriginal) {
        setError("Debes indicar la fecha de compra original.");
        return;
      }
      if (calculoVigencia && !calculoVigencia.vigente && !excepcionFueraPlazo) {
        setError(
          puedeExcepcion
            ? "La compra supera los 180 días. Marca 'Autorizar excepción fuera de plazo' para continuar."
            : "Garantía fuera de 6 meses (180 días). Requiere autorización de Dirección o Administración."
        );
        return;
      }
      if (tipoItem === "EQUIPO" && !serialHistorico.trim()) {
        setError("Para garantía histórica de equipo, el serial es obligatorio.");
        return;
      }
      if (tipoItem === "COMPONENTE" && !descComponente.trim()) {
        setError("Para garantía histórica de componente, la descripción es obligatoria.");
        return;
      }
      if (!crearClienteRapido && !clienteId) {
        setError("Selecciona un cliente existente o activa 'Crear cliente rápido'.");
        return;
      }
      if (crearClienteRapido && !clienteNombre.trim()) {
        setError("Indica el nombre del cliente.");
        return;
      }
    } else if (!serialSistema.trim() && !notaSistema.trim()) {
      setError("Indica el Serial o el N° de Nota de la venta en el sistema.");
      return;
    }

    if (resolucionInmediata === "CAMBIO_EQUIPO" && !equipoSustitutoId) {
      setError("Selecciona el equipo sustituto LISTO a entregar en el cambio directo.");
      return;
    }
    if (resolucionInmediata === "CAMBIO_COMPONENTE" && !componenteSustitutoId) {
      setError("Selecciona el componente/accesorio sustituto a entregar en el cambio directo.");
      return;
    }

    setGuardando(true);
    try {
      const payload: Record<string, unknown> = {
        es_venta_historica: modo === "HISTORICA",
        sucursal_id: sucursalId ? Number(sucursalId) : null,
        tipo_item: modo === "HISTORICA" ? tipoItem : "EQUIPO",
        trae_cargador: traeCargador,
        falla_reportada: fallaReportada.trim(),
        estado_fisico: estadoFisico.trim(),
      };

      if (modo === "HISTORICA") {
        payload.fecha_compra_original = fechaCompraOriginal;
        payload.nro_nota_historica = nroNotaHistorica.trim() || null;
        payload.sucursal_venta_original = sucursalVentaOriginal.trim() || null;
        payload.serial_historico = serialHistorico.trim().toUpperCase() || null;
        payload.marca_modelo_historico = marcaModelo.trim() || null;
        payload.descripcion_componente_historico = descComponente.trim() || null;
        payload.excepcion_fuera_plazo = Boolean(excepcionFueraPlazo && puedeExcepcion);

        if (crearClienteRapido) {
          payload.cliente_nombre = clienteNombre.trim();
          payload.cliente_cedula = clienteCedula.trim();
          payload.cliente_telefono = clienteTelefono.trim();
        } else {
          payload.cliente_id = Number(clienteId);
        }
      } else {
        payload.serial_historico = serialSistema.trim().toUpperCase() || null;
        payload.nro_nota_historica = notaSistema.trim() || null;
      }

      const creada = await solicitarApi<{ id: number; numero_caso: string }>("/api/garantias", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      let mensajeFinal = `Garantía ${creada.numero_caso} registrada correctamente.`;
      if (resolucionInmediata !== "SOLO_RECIBIR") {
        const resPayload: Record<string, unknown> = {
          resolucion: resolucionInmediata,
          trabajo_realizado:
            notaResolucion.trim() ||
            (resolucionInmediata === "CAMBIO_EQUIPO"
              ? "Cambio directo por equipo sustituto"
              : "Cambio directo por componente sustituto"),
        };
        if (resolucionInmediata === "CAMBIO_EQUIPO") {
          resPayload.equipo_sustituto_id = Number(equipoSustitutoId);
          if (cambiarCargador) {
            if (cargadorEntregadoId) {
              resPayload.cargador_entregado_id = Number(cargadorEntregadoId);
            }
            if (cargadorDevueltoId) {
              resPayload.cargador_devuelto_id = Number(cargadorDevueltoId);
              resPayload.cargador_devuelto_danado = cargadorDevueltoDanado;
            }
          }
        } else if (resolucionInmediata === "CAMBIO_COMPONENTE") {
          resPayload.componente_sustituto_id = Number(componenteSustitutoId);
          resPayload.componente_sustituto_cantidad = Math.max(1, Number(cantidadSustituto) || 1);
        }
        await solicitarApi(`/api/garantias/${creada.id}/resolver`, {
          method: "PATCH",
          body: JSON.stringify(resPayload),
        });
        mensajeFinal = `Garantía ${creada.numero_caso} registrada y resuelta por ${
          resolucionInmediata === "CAMBIO_EQUIPO" ? "Cambio de Equipo" : "Cambio de Componente"
        } correctamente.`;
      }

      // Reset fields
      setSerialHistorico("");
      setMarcaModelo("");
      setDescComponente("");
      setFallaReportada("");
      setEstadoFisico("");
      setNroNotaHistorica("");
      setFechaCompraOriginal("");
      setExcepcionFueraPlazo(false);
      setSerialSistema("");
      setNotaSistema("");
      setResolucionInmediata("SOLO_RECIBIR");
      setBusquedaSustituto("");
      setEquipoSustitutoId("");
      setCambiarCargador(false);
      setBusquedaCargador("");
      setCargadorEntregadoId("");
      setCargadorDevueltoId("");
      setCargadorDevueltoDanado(false);
      setComponenteSustitutoId("");
      setCantidadSustituto("1");
      setNotaResolucion("");
      onCreada(mensajeFinal);
      onCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar la garantía."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
      <div className="bg-white rounded-2xl max-w-2xl w-full p-6 shadow-xl space-y-4 my-8 max-h-[92vh] overflow-y-auto">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-lg font-black text-[#1F3673] flex items-center gap-2">
              <ShieldCheck className="w-5 h-5" />
              Nueva Garantía
            </h3>
            <p className="text-xs text-slate-500">
              Registra una garantía de venta actual o de una venta anterior al sistema (sin alterar ventas ni comisiones).
            </p>
          </div>
          <button
            type="button"
            onClick={limpiarYcerrar}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Selector superior 2 opciones */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 p-1.5 rounded-xl bg-slate-100">
          <button
            type="button"
            onClick={() => {
              setModo("SISTEMA");
              setError(null);
            }}
            className={`flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg text-xs font-bold transition cursor-pointer ${
              modo === "SISTEMA"
                ? "bg-[#1F3673] text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <ShieldCheck className="w-4 h-4" />
            Venta registrada en el sistema
          </button>
          <button
            type="button"
            onClick={() => {
              setModo("HISTORICA");
              setError(null);
            }}
            className={`flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg text-xs font-bold transition cursor-pointer ${
              modo === "HISTORICA"
                ? "bg-amber-600 text-white shadow-xs"
                : "text-slate-600 hover:text-slate-900"
            }`}
          >
            <History className="w-4 h-4" />
            Venta anterior al sistema (Garantía Histórica)
          </button>
        </div>

        {error && (
          <div className="flex items-start gap-2 p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700 font-semibold">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={manejarGuardar} className="space-y-4">
          {modo === "SISTEMA" ? (
            <div className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Sucursal que recibe
                  </label>
                  <select
                    required
                    value={sucursalId}
                    onChange={(e) => setSucursalId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                  >
                    <option value="">Seleccionar...</option>
                    {sucursales
                      .filter((s) => s.estado === "ACTIVA")
                      .map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.nombre}
                        </option>
                      ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 mb-1">
                    Serial del equipo
                  </label>
                  <input
                    type="text"
                    value={serialSistema}
                    onChange={(e) => setSerialSistema(e.target.value.toUpperCase())}
                    placeholder="Ej. FFW7LC1"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono uppercase"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 mb-1">
                  N° de Nota de Venta (alternativa al serial)
                </label>
                <input
                  type="text"
                  value={notaSistema}
                  onChange={(e) => setNotaSistema(e.target.value)}
                  placeholder="Ej. NV-00045"
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
                />
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              {/* 1. Cliente */}
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-black uppercase tracking-wide text-[#1F3673]">
                    1. Cliente
                  </span>
                  <button
                    type="button"
                    onClick={() => setCrearClienteRapido((v) => !v)}
                    className="inline-flex items-center gap-1 text-xs font-bold text-[#1F3673] hover:underline cursor-pointer"
                  >
                    <UserPlus className="w-3.5 h-3.5" />
                    {crearClienteRapido ? "Seleccionar existente" : "Crear cliente rápido"}
                  </button>
                </div>

                {crearClienteRapido ? (
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                    <input
                      type="text"
                      required
                      placeholder="Nombre completo *"
                      value={clienteNombre}
                      onChange={(e) => setClienteNombre(e.target.value)}
                      className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    />
                    <input
                      type="text"
                      placeholder="Cédula / RIF"
                      value={clienteCedula}
                      onChange={(e) => setClienteCedula(e.target.value)}
                      className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    />
                    <input
                      type="text"
                      placeholder="Teléfono"
                      value={clienteTelefono}
                      onChange={(e) => setClienteTelefono(e.target.value)}
                      className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    />
                  </div>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                    <input
                      type="text"
                      placeholder="Buscar cliente por nombre, cédula o teléfono..."
                      value={busquedaCliente}
                      onChange={(e) => setBusquedaCliente(e.target.value)}
                      className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    />
                    <select
                      required
                      value={clienteId}
                      onChange={(e) => setClienteId(e.target.value)}
                      className="px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    >
                      <option value="">Seleccionar cliente...</option>
                      {clientesFiltrados.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.nombre}
                          {c.documento ? ` (${c.documento})` : ""}
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              {/* 2. Datos de compra previa */}
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-black uppercase tracking-wide text-[#1F3673]">
                    2. Datos de compra previa
                  </span>
                  {calculoVigencia && (
                    <span
                      className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-bold ${
                        calculoVigencia.vigente
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-red-100 text-red-700"
                      }`}
                    >
                      {calculoVigencia.vigente ? (
                        <>
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          Dentro de garantía — {calculoVigencia.dias} días
                        </>
                      ) : (
                        <>
                          <AlertTriangle className="w-3.5 h-3.5" />
                          Fuera de 6 meses ({calculoVigencia.dias} días)
                        </>
                      )}
                    </span>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Fecha de compra original *
                    </label>
                    <input
                      type="date"
                      required
                      value={fechaCompraOriginal}
                      onChange={(e) => setFechaCompraOriginal(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      N° de Nota / Factura anterior
                    </label>
                    <input
                      type="text"
                      value={nroNotaHistorica}
                      onChange={(e) => setNroNotaHistorica(e.target.value)}
                      placeholder="Ej. Nota física #1045"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Sede donde compró
                    </label>
                    <input
                      type="text"
                      value={sucursalVentaOriginal}
                      onChange={(e) => setSucursalVentaOriginal(e.target.value)}
                      placeholder="Ej. Free Market / San Diego"
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    />
                  </div>
                  <div>
                    <label className="block text-xs font-bold text-slate-700 mb-1">
                      Sede que recibe hoy *
                    </label>
                    <select
                      required
                      value={sucursalId}
                      onChange={(e) => setSucursalId(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    >
                      <option value="">Seleccionar...</option>
                      {sucursales
                        .filter((s) => s.estado === "ACTIVA")
                        .map((s) => (
                          <option key={s.id} value={s.id}>
                            {s.nombre}
                          </option>
                        ))}
                    </select>
                  </div>
                </div>

                {calculoVigencia && !calculoVigencia.vigente && (
                  <div className="p-3 rounded-xl bg-red-50 border border-red-200 text-xs text-red-800 space-y-2">
                    <p className="font-semibold">
                      Esta compra supera los 180 días (6 meses) de garantía estándar.
                    </p>
                    {puedeExcepcion ? (
                      <label className="flex items-center gap-2 font-bold cursor-pointer">
                        <input
                          type="checkbox"
                          checked={excepcionFueraPlazo}
                          onChange={(e) => setExcepcionFueraPlazo(e.target.checked)}
                          className="rounded border-red-400"
                        />
                        Autorizar excepción fuera de plazo (quedará registrado en auditoría)
                      </label>
                    ) : (
                      <p className="text-[11px]">
                        Solicita a Dirección o Administración que autorice esta excepción.
                      </p>
                    )}
                  </div>
                )}
              </div>

              {/* 3. Ítem */}
              <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                <span className="text-xs font-black uppercase tracking-wide text-[#1F3673] block">
                  3. Ítem en garantía
                </span>
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setTipoItem("EQUIPO")}
                    className={`flex items-center justify-center gap-2 px-3 py-2 rounded-xl border text-xs font-bold cursor-pointer ${
                      tipoItem === "EQUIPO"
                        ? "border-[#1F3673] bg-[#EDF3FA] text-[#1F3673]"
                        : "border-slate-300 bg-white text-slate-600"
                    }`}
                  >
                    <Laptop className="w-4 h-4" />
                    Equipo (Laptop)
                  </button>
                  <button
                    type="button"
                    onClick={() => setTipoItem("COMPONENTE")}
                    className={`flex items-center justify-center gap-2 px-3 py-2 rounded-xl border text-xs font-bold cursor-pointer ${
                      tipoItem === "COMPONENTE"
                        ? "border-[#1F3673] bg-[#EDF3FA] text-[#1F3673]"
                        : "border-slate-300 bg-white text-slate-600"
                    }`}
                  >
                    <Package className="w-4 h-4" />
                    Componente / Accesorio
                  </button>
                </div>

                {tipoItem === "EQUIPO" ? (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Serial del equipo *
                      </label>
                      <input
                        type="text"
                        required
                        value={serialHistorico}
                        onChange={(e) => setSerialHistorico(e.target.value.toUpperCase())}
                        placeholder="Ej. 5CG1234ABC"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono uppercase bg-white"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Marca y Modelo *
                      </label>
                      <input
                        type="text"
                        required
                        value={marcaModelo}
                        onChange={(e) => setMarcaModelo(e.target.value)}
                        placeholder="Ej. Dell Latitude 5420 i5 8GB 256GB"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                      />
                    </div>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div className="sm:col-span-2">
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Descripción del componente / accesorio *
                      </label>
                      <input
                        type="text"
                        required
                        value={descComponente}
                        onChange={(e) => setDescComponente(e.target.value)}
                        placeholder="Ej. Batería Dell GJKNX / SSD NVMe 512GB / Cargador 65W"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="block text-xs font-bold text-slate-700 mb-1">
                        Serial o código de lote (opcional)
                      </label>
                      <input
                        type="text"
                        value={serialHistorico}
                        onChange={(e) => setSerialHistorico(e.target.value.toUpperCase())}
                        placeholder="Opcional"
                        className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm font-mono uppercase bg-white"
                      />
                    </div>
                  </div>
                )}

                <label className="inline-flex items-center gap-2 text-xs font-bold text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={traeCargador}
                    onChange={(e) => setTraeCargador(e.target.checked)}
                    className="rounded border-slate-400"
                  />
                  ¿Trae cargador?
                </label>
              </div>
            </div>
          )}

          {/* 4. Falla y observaciones físicas */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Falla reportada *
              </label>
              <textarea
                required
                rows={2}
                value={fallaReportada}
                onChange={(e) => setFallaReportada(e.target.value)}
                placeholder="Describe el problema reportado por el cliente..."
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1">
                Observaciones físicas
              </label>
              <textarea
                rows={2}
                value={estadoFisico}
                onChange={(e) => setEstadoFisico(e.target.value)}
                placeholder="Detalles de carcasa, pantalla, golpes, tornillos..."
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm"
              />
            </div>
          </div>

          {/* 5. Cambio directo inmediato (opcional) */}
          <div className="p-3.5 rounded-xl bg-emerald-50/70 border border-emerald-200 space-y-3">
            <div>
              <p className="text-xs font-black text-emerald-900">
                5. Acción inmediata (Cambio Directo opcional)
              </p>
              <p className="text-[11px] text-emerald-800/80">
                Puedes recibir el caso para Taller o realizar de una vez el cambio directo por otro equipo o componente del inventario.
              </p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <button
                type="button"
                onClick={() => {
                  setResolucionInmediata("SOLO_RECIBIR");
                  setBusquedaSustituto("");
                }}
                className={`px-3 py-2 rounded-xl border text-xs font-bold text-left cursor-pointer transition ${
                  resolucionInmediata === "SOLO_RECIBIR"
                    ? "bg-[#1F3673] text-white border-[#1F3673]"
                    : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
                }`}
              >
                Solo Recibir (Taller)
              </button>
              <button
                type="button"
                onClick={() => {
                  setResolucionInmediata("CAMBIO_EQUIPO");
                  setBusquedaSustituto("");
                }}
                className={`px-3 py-2 rounded-xl border text-xs font-bold text-left cursor-pointer transition ${
                  resolucionInmediata === "CAMBIO_EQUIPO"
                    ? "bg-emerald-700 text-white border-emerald-700"
                    : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
                }`}
              >
                Cambio Directo por Equipo
              </button>
              <button
                type="button"
                onClick={() => {
                  setResolucionInmediata("CAMBIO_COMPONENTE");
                  setBusquedaSustituto("");
                }}
                className={`px-3 py-2 rounded-xl border text-xs font-bold text-left cursor-pointer transition ${
                  resolucionInmediata === "CAMBIO_COMPONENTE"
                    ? "bg-amber-600 text-white border-amber-600"
                    : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
                }`}
              >
                Cambio Directo por Componente
              </button>
            </div>

            {resolucionInmediata === "CAMBIO_EQUIPO" && (
              <div className="space-y-2 pt-1">
                <input
                  type="text"
                  value={busquedaSustituto}
                  onChange={(e) => setBusquedaSustituto(e.target.value)}
                  placeholder="Buscar equipo sustituto LISTO por serial, modelo o sede..."
                  className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
                />
                <select
                  required
                  value={equipoSustitutoId}
                  onChange={(e) => setEquipoSustitutoId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                >
                  <option value="">
                    Seleccionar equipo LISTO ({equiposSustitutosFiltrados.length})...
                  </option>
                  {equiposSustitutosFiltrados.map((eq) => (
                    <option key={eq.id} value={eq.id}>
                      {eq.serial} — {eq.modelo}
                      {eq.ubicacion || eq.ubicacion_nombre
                        ? ` · ${eq.ubicacion || eq.ubicacion_nombre}`
                        : ""}
                    </option>
                  ))}
                </select>
                <input
                  type="text"
                  value={notaResolucion}
                  onChange={(e) => setNotaResolucion(e.target.value)}
                  placeholder="Detalle del cambio directo (opcional)..."
                  className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
                />

                {/* Cambio opcional de cargador */}
                <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-2.5 space-y-2">
                  <label className="inline-flex items-center gap-2 text-xs font-bold text-sky-900 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={cambiarCargador}
                      onChange={(e) => setCambiarCargador(e.target.checked)}
                      className="rounded border-sky-400"
                    />
                    ¿Cambiar también el cargador? (si el equipo sustituto usa otro modelo)
                  </label>
                  {cambiarCargador && (
                    <div className="space-y-2 pt-1">
                      <input
                        type="text"
                        value={busquedaCargador}
                        onChange={(e) => setBusquedaCargador(e.target.value)}
                        placeholder="Filtrar cargador por marca, punta o SKU (ej. Dell, Tipo C, HP)..."
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                      />
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                        <div>
                          <label className="block text-[11px] font-bold text-slate-700 mb-0.5">
                            Cargador entregado al cliente (-1 stock)
                          </label>
                          <select
                            value={cargadorEntregadoId}
                            onChange={(e) => setCargadorEntregadoId(e.target.value)}
                            className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                          >
                            <option value="">Ninguno...</option>
                            {cargadoresFiltrados.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.sku} — {c.descripcion || c.nombre}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <label className="block text-[11px] font-bold text-slate-700 mb-0.5">
                            Cargador devuelto por cliente (+1 stock)
                          </label>
                          <select
                            value={cargadorDevueltoId}
                            onChange={(e) => setCargadorDevueltoId(e.target.value)}
                            className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                          >
                            <option value="">Ninguno / No devuelve cargador...</option>
                            {cargadoresFiltrados.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.sku} — {c.descripcion || c.nombre}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>
                      {cargadorDevueltoId && (
                        <label className="inline-flex items-center gap-2 text-[11px] font-semibold text-amber-900 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={cargadorDevueltoDanado}
                            onChange={(e) => setCargadorDevueltoDanado(e.target.checked)}
                            className="rounded border-amber-400"
                          />
                          El cargador devuelto está dañado (enviar al Almacén de Componentes Dañados en vez de stock vendible)
                        </label>
                      )}
                    </div>
                  )}
                </div>

                <p className="text-[11px] text-emerald-900">
                  El equipo defectuoso entrará automáticamente a <strong>HOSPITAL</strong> y el sustituto se descontará del stock contra <strong>Gasto por Garantías (6.1.03)</strong>.
                </p>
              </div>
            )}

            {resolucionInmediata === "CAMBIO_COMPONENTE" && (
              <div className="space-y-2 pt-1">
                <input
                  type="text"
                  value={busquedaSustituto}
                  onChange={(e) => setBusquedaSustituto(e.target.value)}
                  placeholder="Buscar componente/accesorio por SKU, modelo o descripción..."
                  className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
                />
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                  <div className="sm:col-span-3">
                    <select
                      required
                      value={componenteSustitutoId}
                      onChange={(e) => setComponenteSustitutoId(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                    >
                      <option value="">
                        Seleccionar componente/accesorio ({articulosSustitutosFiltrados.length})...
                      </option>
                      {articulosSustitutosFiltrados.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.sku} — {a.descripcion || a.nombre}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <input
                      type="number"
                      min={1}
                      value={cantidadSustituto}
                      onChange={(e) => setCantidadSustituto(e.target.value)}
                      className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white"
                      title="Cantidad"
                    />
                  </div>
                </div>
                <input
                  type="text"
                  value={notaResolucion}
                  onChange={(e) => setNotaResolucion(e.target.value)}
                  placeholder="Detalle del cambio directo (opcional)..."
                  className="w-full px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
                />
                <p className="text-[11px] text-amber-900">
                  Se descontará el componente sustituto del stock y la pieza dañada ingresará automáticamente al <strong>Almacén de Componentes Dañados</strong>.
                </p>
              </div>
            )}
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={limpiarYcerrar}
              className="px-4 py-2 rounded-xl border border-slate-300 text-sm font-semibold text-slate-700 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white text-sm font-bold disabled:opacity-50 cursor-pointer"
            >
              {guardando
                ? "Procesando..."
                : resolucionInmediata === "CAMBIO_EQUIPO"
                ? "Registrar y Cambiar Equipo"
                : resolucionInmediata === "CAMBIO_COMPONENTE"
                ? "Registrar y Cambiar Componente"
                : modo === "HISTORICA"
                ? "Registrar Garantía Histórica"
                : "Registrar Garantía"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
