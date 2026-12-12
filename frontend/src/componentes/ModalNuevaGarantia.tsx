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
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!abierto) return;
    setError(null);
    const activas = sucursales.filter((s) => s.estado === "ACTIVA");
    if (!sucursalId && activas.length > 0) {
      setSucursalId(String(activas[0].id));
    }
    solicitarApi<ClienteItem[]>("/api/terceros?tipo=CLIENTE")
      .then((res) => setClientes(Array.isArray(res) ? res : []))
      .catch(() => setClientes([]));
  }, [abierto, sucursales, sucursalId]);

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

      const creada = await solicitarApi<{ numero_caso: string }>("/api/garantias", {
        method: "POST",
        body: JSON.stringify(payload),
      });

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
      onCreada(`Garantía ${creada.numero_caso} registrada correctamente.`);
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
                ? "Registrando..."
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
