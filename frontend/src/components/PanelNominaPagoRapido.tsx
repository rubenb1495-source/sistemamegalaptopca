"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  Banknote,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  FileDown,
  HandCoins,
  Loader2,
  Lock,
  Search,
  UserCheck,
  Wallet,
  Wrench,
} from "lucide-react";
import ModalFichaEmpleado from "@/components/ModalFichaEmpleado";
import {
  ErrorApi,
  fechaHoyCaracas,
  formatearUsd,
  obtenerToken,
  solicitarApi,
  URL_BASE_API,
} from "@/servicios/api";

interface DeudaPersonalItem {
  id: number;
  tipo: string;
  fecha: string;
  monto_original_usd: number;
  saldo_pendiente_usd: number;
  nota: string;
}

interface PersonalPagoRapidoItem {
  usuario_id: number;
  nombre: string;
  cedula: string;
  rol: string;
  cargo: string;
  sucursal: string;
  salario_base_usd: number;
  bonos_mensuales_usd: number;
  quincena_sugerida_usd: number;
  saldo_prestamos_adelantos_usd: number;
  deudas_pendientes: DeudaPersonalItem[];
}

interface InstrumentoSimple {
  id: number;
  nombre: string;
  moneda: string;
}

interface Props {
  instrumentos: InstrumentoSimple[];
  esAdmin: boolean;
  onPagoRegistrado: () => Promise<void> | void;
  tipoPagoInicial?: TipoPagoRapido;
}

type TipoPagoRapido = "QUINCENA" | "ADELANTO" | "PRESTAMO";

interface CalculoQuincenaResp {
  sueldo_base_mensual: number;
  bono_mensual: number;
  base_total_mensual: number;
  horas_jornada_diaria: number;
  salario_diario_usd: number;
  salario_hora_usd: number;
  dias_base_quincena: number;
  dias_laborados_auto: number;
  dias_laborados_prorrateo: number;
  prorrateo_automatico: boolean;
  prorrateo_motivo: string;
  monto_prorrateado_usd: number;
  monto_dias_extras_usd: number;
  monto_horas_extras_usd: number;
  monto_descuento_faltas_usd: number;
  sueldo_bruto_quincena_usd: number;
  sueldo_neto_quincena_usd: number;
  total_pagado_quincena_usd: number;
  faltante_sueldo: number;
  quincena_pagada_completa: boolean;
}

interface EstadoQuincenaResp {
  usuario_id: number;
  rol?: string;
  quincena: string;
  etiqueta_quincena: string;
  fecha_ingreso?: string | null;
  fecha_egreso?: string | null;
  horas_jornada_diaria?: number;
  salario_diario_usd?: number;
  salario_hora_usd?: number;
  sueldo_quincenal_asignado: number;
  total_pagado_quincena: number;
  faltante_sueldo: number;
  adelantos_pendientes: number;
  quincena_pagada_completa: boolean;
  calculo?: CalculoQuincenaResp;
  pagos_previos: Array<{
    nomina_id: number;
    detalle_id: number;
    codigo: string;
    monto_bruto_usd: number;
    neto_pagar_usd: number;
    comprobante_pdf_url: string;
  }>;
  ingresos_adicionales?: {
    cantidad_preparaciones: number;
    pago_preparaciones_usd: number;
    cantidad_servicios_tecnicos: number;
    comision_servicios_tecnicos_usd: number;
    cantidad_ventas: number;
    comision_ventas_usd: number;
    total_generado_adicional_usd: number;
    total_sueldo_mas_generado_usd: number;
    detalle_preparaciones: Array<{
      id: number;
      fecha: string;
      serial: string | null;
      modelo: string;
      resultado: string;
      pago_tecnico_usd: number;
      nota: string;
      componentes: Array<{ nombre: string; cantidad: number }>;
    }>;
  };
}

interface DeudaEmpleadoResumen {
  usuario_id: number;
  nombre: string;
  cedula: string;
  cargo: string;
  sucursal: string;
  total_adelantos_otorgados_usd: number;
  total_descontado_usd: number;
  saldo_pendiente_usd: number;
}

function quincenaActualPorDefecto(): string {
  const hoy = fechaHoyCaracas();
  const [anio, mes, dia] = hoy.split("-");
  return `${anio}-${mes}-${Number(dia) <= 15 ? "Q1" : "Q2"}`;
}

export default function PanelNominaPagoRapido({
  instrumentos,
  esAdmin,
  onPagoRegistrado,
  tipoPagoInicial = "QUINCENA",
}: Props) {
  const [personal, setPersonal] = useState<PersonalPagoRapidoItem[]>([]);
  const [cargandoPersonal, setCargandoPersonal] = useState(true);
  const [busqueda, setBusqueda] = useState("");
  const [seleccionadoId, setSeleccionadoId] = useState<number | null>(null);

  const [tipoPago, setTipoPago] = useState<TipoPagoRapido>(tipoPagoInicial);
  const [quincena, setQuincena] = useState(quincenaActualPorDefecto());
  const [estadoQuincena, setEstadoQuincena] = useState<EstadoQuincenaResp | null>(null);
  const [deudasResumen, setDeudasResumen] = useState<DeudaEmpleadoResumen[]>([]);
  const [ultimoPdfUrl, setUltimoPdfUrl] = useState<string | null>(null);
  const [fichaUsuarioId, setFichaUsuarioId] = useState<number | null>(null);
  const [montoUsd, setMontoUsd] = useState("");
  const [descuentoDeudaUsd, setDescuentoDeudaUsd] = useState("0");
  const [diasLaborados, setDiasLaborados] = useState("15");
  const [diasExtras, setDiasExtras] = useState("0");
  const [factorDiaExtra, setFactorDiaExtra] = useState("1.0");
  const [horasExtras, setHorasExtras] = useState("0");
  const [factorHoraExtra, setFactorHoraExtra] = useState("1.5");
  const [diasNoTrabajados, setDiasNoTrabajados] = useState("0");
  const [detalleNovedades, setDetalleNovedades] = useState("");
  const [instrumentoId, setInstrumentoId] = useState<string>("");
  const [referencia, setReferencia] = useState("");
  const [fechaPago, setFechaPago] = useState(fechaHoyCaracas());
  const [notas, setNotas] = useState("");

  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);
  const [verDetallePreps, setVerDetallePreps] = useState(false);

  const cargarPersonal = useCallback(async () => {
    setCargandoPersonal(true);
    try {
      const [lista, deudas] = await Promise.all([
        solicitarApi<PersonalPagoRapidoItem[]>("/api/admin/nominas/personal-rapido"),
        solicitarApi<DeudaEmpleadoResumen[]>("/api/admin/nominas/deudas-empleados").catch(() => []),
      ]);
      setPersonal(lista);
      setDeudasResumen(deudas.filter((d) => d.total_adelantos_otorgados_usd > 0 || d.saldo_pendiente_usd > 0));
    } catch {
      setPersonal([]);
    } finally {
      setCargandoPersonal(false);
    }
  }, []);

  useEffect(() => {
    if (!seleccionadoId) {
      setEstadoQuincena(null);
      return;
    }
    let cancelado = false;
    const cargarEstado = async () => {
      try {
        const est = await solicitarApi<EstadoQuincenaResp>(
          `/api/admin/nominas/estado-quincena?usuario_id=${seleccionadoId}&quincena=${encodeURIComponent(quincena)}`
        );
        if (!cancelado) {
          setEstadoQuincena(est);
          if (est.calculo) {
            setDiasLaborados(String(est.calculo.dias_laborados_auto));
          }
          if (tipoPago === "QUINCENA" && est.faltante_sueldo > 0) {
            setMontoUsd(est.faltante_sueldo.toFixed(2));
          }
        }
      } catch {
        if (!cancelado) setEstadoQuincena(null);
      }
    };
    void cargarEstado();
    return () => {
      cancelado = true;
    };
  }, [seleccionadoId, quincena, tipoPago]);

  useEffect(() => {
    void cargarPersonal();
  }, [cargarPersonal]);

  useEffect(() => {
    if (!instrumentoId && instrumentos.length > 0) {
      setInstrumentoId(String(instrumentos[0].id));
    }
  }, [instrumentos, instrumentoId]);

  const personalFiltrado = useMemo(() => {
    const q = busqueda.trim().toLowerCase();
    if (!q) return personal;
    return personal.filter(
      (p) =>
        p.nombre.toLowerCase().includes(q) ||
        (p.cedula || "").toLowerCase().includes(q) ||
        (p.cargo || "").toLowerCase().includes(q)
    );
  }, [personal, busqueda]);

  const seleccionado = useMemo(
    () => personal.find((p) => p.usuario_id === seleccionadoId) || null,
    [personal, seleccionadoId]
  );

  const seleccionarColaborador = (emp: PersonalPagoRapidoItem) => {
    setSeleccionadoId(emp.usuario_id);
    setError(null);
    setExito(null);
    if (tipoPago === "QUINCENA") {
      setMontoUsd(
        emp.quincena_sugerida_usd > 0 ? emp.quincena_sugerida_usd.toFixed(2) : ""
      );
      setDescuentoDeudaUsd("0");
    } else {
      setMontoUsd("");
      setDescuentoDeudaUsd("0");
    }
  };

  const cambiarTipoPago = (nuevoTipo: TipoPagoRapido) => {
    setTipoPago(nuevoTipo);
    setError(null);
    setExito(null);
    setDescuentoDeudaUsd("0");
    if (nuevoTipo === "QUINCENA" && seleccionado) {
      setMontoUsd(
        seleccionado.quincena_sugerida_usd > 0
          ? seleccionado.quincena_sugerida_usd.toFixed(2)
          : ""
      );
    } else {
      setMontoUsd("");
    }
  };

  const salarioDiarioVivo = useMemo(() => {
    if (!seleccionado) return 0;
    const baseMens = (seleccionado.salario_base_usd || 0) + (seleccionado.bonos_mensuales_usd || 0);
    return baseMens / 30;
  }, [seleccionado]);

  const salarioHoraVivo = useMemo(() => {
    const hrs = estadoQuincena?.horas_jornada_diaria || 8;
    return hrs > 0 ? salarioDiarioVivo / hrs : 0;
  }, [salarioDiarioVivo, estadoQuincena]);

  const calcVivo = useMemo(() => {
    const dLab = Math.max(0, Number(diasLaborados) || 0);
    const dExt = Math.max(0, Number(diasExtras) || 0);
    const fDExt = Math.max(0, Number(factorDiaExtra) || 1);
    const hExt = Math.max(0, Number(horasExtras) || 0);
    const fHExt = Math.max(0, Number(factorHoraExtra) || 1.5);
    const dFaltas = Math.max(0, Number(diasNoTrabajados) || 0);
    const mBase = Math.round(salarioDiarioVivo * dLab * 100) / 100;
    const mDExt = Math.round(dExt * salarioDiarioVivo * fDExt * 100) / 100;
    const mHExt = Math.round(hExt * salarioHoraVivo * fHExt * 100) / 100;
    const mFaltas = Math.round(dFaltas * salarioDiarioVivo * 100) / 100;
    const bruto = Math.max(0, Math.round((mBase + mDExt + mHExt - mFaltas) * 100) / 100);
    const yaPagado = estadoQuincena?.total_pagado_quincena || 0;
    const faltante = Math.max(0, Math.round((bruto - yaPagado) * 100) / 100);
    return { mBase, mDExt, mHExt, mFaltas, bruto, yaPagado, faltante };
  }, [salarioDiarioVivo, salarioHoraVivo, diasLaborados, diasExtras, factorDiaExtra, horasExtras, factorHoraExtra, diasNoTrabajados, estadoQuincena]);

  useEffect(() => {
    if (tipoPago === "QUINCENA" && seleccionado && calcVivo.faltante > 0) {
      setMontoUsd(calcVivo.faltante.toFixed(2));
    }
  }, [tipoPago, seleccionado, calcVivo.faltante]);

  const montoBrutoNum = Math.max(0, Number(montoUsd) || 0);
  const descuentoNum =
    tipoPago === "QUINCENA" ? Math.max(0, Number(descuentoDeudaUsd) || 0) : 0;
  const netoDesembolsar = Math.max(0, montoBrutoNum - descuentoNum);

  const manejarEnvio = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!seleccionado) {
      setError("Selecciona un colaborador de la lista.");
      return;
    }
    if (!instrumentoId) {
      setError("Selecciona la caja o banco de salida.");
      return;
    }
    if (montoBrutoNum <= 0) {
      setError("Indica un monto en USD mayor a 0.");
      return;
    }
    if (
      tipoPago === "QUINCENA" &&
      descuentoNum > seleccionado.saldo_prestamos_adelantos_usd + 0.001
    ) {
      setError("El descuento excede la deuda pendiente del colaborador.");
      return;
    }
    if (tipoPago === "QUINCENA" && descuentoNum > montoBrutoNum + 0.001) {
      setError("El descuento no puede superar el monto de la quincena.");
      return;
    }

    setEnviando(true);
    setError(null);
    setExito(null);
    try {
      const resp = await solicitarApi<{
        mensaje?: string;
        codigo?: string;
        neto_desembolsado_usd?: number;
        comprobante_pdf_url?: string | null;
      }>("/api/admin/nominas/pago-rapido", {
        method: "POST",
        body: JSON.stringify({
          usuario_id: seleccionado.usuario_id,
          tipo_pago: tipoPago,
          quincena: quincena.trim() || undefined,
          monto_usd: montoBrutoNum,
          descuento_deuda_usd: tipoPago === "QUINCENA" ? descuentoNum : 0,
          dias_laborados_prorrateo: tipoPago === "QUINCENA" ? Math.max(0, Number(diasLaborados) || 0) : undefined,
          dias_extras: tipoPago === "QUINCENA" ? Math.max(0, Number(diasExtras) || 0) : 0,
          factor_dia_extra: tipoPago === "QUINCENA" ? Math.max(0, Number(factorDiaExtra) || 1) : 1,
          horas_extras: tipoPago === "QUINCENA" ? Math.max(0, Number(horasExtras) || 0) : 0,
          factor_hora_extra: tipoPago === "QUINCENA" ? Math.max(0, Number(factorHoraExtra) || 1.5) : 1.5,
          dias_no_trabajados: tipoPago === "QUINCENA" ? Math.max(0, Number(diasNoTrabajados) || 0) : 0,
          detalle_novedades: detalleNovedades.trim(),
          instrumento_id: Number(instrumentoId),
          referencia_pago: referencia.trim(),
          fecha_pago: fechaPago || undefined,
          notas: notas.trim(),
        }),
      });
      setExito(
        resp.mensaje ||
          `Operación registrada (${tipoPago}) para ${seleccionado.nombre}.`
      );
      setUltimoPdfUrl(resp.comprobante_pdf_url || null);
      setReferencia("");
      setNotas("");
      setDescuentoDeudaUsd("0");
      await cargarPersonal();
      await onPagoRegistrado();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el pago rápido de nómina."
      );
    } finally {
      setEnviando(false);
    }
  };

  if (!esAdmin) return null;

  return (
    <div className="rounded-2xl border border-slate-200 bg-white overflow-hidden shadow-xs">
      <div className="px-5 py-3.5 bg-[#EDF3FA] border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-black text-[#152652] flex items-center gap-2">
            <Banknote className="h-4 w-4 text-[#1F3673]" />
            Pago Rápido Quincenal, Adelanto de Sueldo y Préstamos al Personal
          </h3>
          <p className="text-[11px] text-slate-600">
            Busca por nombre o cédula, registra pagos quincenales con descuento total o parcial de préstamos/adelantos y genera asiento contable automático.
          </p>
        </div>
      </div>

      {error && (
        <div className="mx-5 mt-4 flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-semibold text-red-700">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="mx-5 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-semibold text-emerald-700">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{exito}</span>
          </div>
          {ultimoPdfUrl && (
            <button
              type="button"
              onClick={async () => {
                try {
                  const res = await fetch(`${URL_BASE_API}${ultimoPdfUrl}`, {
                    headers: { Authorization: `Bearer ${obtenerToken() || ""}` },
                  });
                  if (!res.ok) return;
                  const blob = await res.blob();
                  const href = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = href;
                  const prefPdf =
                    tipoPago === "ADELANTO"
                      ? "Comprobante_Adelanto"
                      : tipoPago === "PRESTAMO"
                      ? "Comprobante_Prestamo"
                      : "Comprobante_Nomina";
                  a.download = `${prefPdf}_${quincena}.pdf`;
                  document.body.appendChild(a);
                  a.click();
                  a.remove();
                  URL.revokeObjectURL(href);
                } catch {}
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#1F3673] px-3 py-1 text-[11px] font-bold text-white cursor-pointer"
            >
              <FileDown className="h-3.5 w-3.5" />
              Descargar Recibo PDF
            </button>
          )}
        </div>
      )}

      <div className="p-5 grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Columna izquierda: Buscador y lista de personal */}
        <div className="lg:col-span-5 space-y-3">
          <div className="relative">
            <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={busqueda}
              onChange={(e) => setBusqueda(e.target.value)}
              placeholder="Buscar colaborador por nombre o cédula..."
              className="w-full pl-9 pr-3 py-2 rounded-xl border border-slate-300 text-xs focus:outline-none focus:border-[#1F3673]"
            />
          </div>

          <div className="max-h-80 overflow-y-auto divide-y divide-slate-100 rounded-xl border border-slate-200">
            {cargandoPersonal ? (
              <div className="p-6 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
                <Loader2 className="h-4 w-4 animate-spin text-[#1F3673]" />
                Cargando personal...
              </div>
            ) : personalFiltrado.length === 0 ? (
              <p className="p-6 text-center text-xs text-slate-500">
                No se encontraron colaboradores con ese filtro.
              </p>
            ) : (
              personalFiltrado.map((emp) => {
                const activo = emp.usuario_id === seleccionadoId;
                return (
                  <button
                    key={emp.usuario_id}
                    type="button"
                    onClick={() => seleccionarColaborador(emp)}
                    className={`w-full text-left px-3.5 py-2.5 transition cursor-pointer ${
                      activo
                        ? "bg-[#EDF3FA] border-l-4 border-l-[#1F3673]"
                        : "hover:bg-slate-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-[#152652] truncate">
                        {emp.nombre}
                      </span>
                      <span className="text-[11px] font-black text-[#1F3673] cifra-tabular shrink-0">
                        Qnc: {formatearUsd(emp.quincena_sugerida_usd)}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2 mt-0.5 text-[10px] text-slate-500">
                      <span className="truncate">
                        {emp.cedula || "Sin cédula"} · {emp.cargo} ({emp.sucursal})
                      </span>
                      {emp.saldo_prestamos_adelantos_usd > 0 && (
                        <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 font-bold shrink-0">
                          Deuda: {formatearUsd(emp.saldo_prestamos_adelantos_usd)}
                        </span>
                      )}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        {/* Columna derecha: Formulario de pago rápido */}
        <form onSubmit={manejarEnvio} className="lg:col-span-7 space-y-4">
          {!seleccionado ? (
            <div className="h-full min-h-[220px] rounded-xl border border-dashed border-slate-300 bg-slate-50/60 flex flex-col items-center justify-center p-6 text-center">
              <UserCheck className="h-8 w-8 text-slate-400 mb-2" />
              <p className="text-xs font-bold text-slate-600">
                Selecciona un colaborador de la lista izquierda
              </p>
              <p className="text-[11px] text-slate-500 mt-1">
                Podrás emitir su pago quincenal, adelanto de sueldo o préstamo personal al instante.
              </p>
            </div>
          ) : (
            <>
              {/* Cabecera del empleado seleccionado */}
              <div className="rounded-xl bg-[#EDF3FA]/60 border border-[#1F3673]/20 p-3.5 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-black text-[#152652]">
                    {seleccionado.nombre}
                  </p>
                  <p className="text-[11px] text-slate-600">
                    C.I.: {seleccionado.cedula || "No registrada"} · {seleccionado.cargo} · {seleccionado.sucursal}
                  </p>
                </div>
                <div className="text-right text-[11px] cifra-tabular flex flex-col items-end gap-1">
                  <button
                    type="button"
                    onClick={() => setFichaUsuarioId(seleccionado.usuario_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-[#1F3673]/30 bg-white hover:bg-[#1F3673] hover:text-white text-[#1F3673] px-2.5 py-1 text-[10px] font-bold cursor-pointer transition-colors"
                  >
                    <Eye className="h-3 w-3" />
                    Ver Ficha 360°
                  </button>
                  <p className="font-bold text-[#1F3673]">
                    Quincena sugerida: {formatearUsd(seleccionado.quincena_sugerida_usd)}
                  </p>
                  {seleccionado.saldo_prestamos_adelantos_usd > 0 && (
                    <p className="font-bold text-amber-700">
                      Préstamos/Adelantos abiertos:{" "}
                      {formatearUsd(seleccionado.saldo_prestamos_adelantos_usd)}
                    </p>
                  )}
                </div>
              </div>

              {/* Bloque de Ingresos Generados en la Quincena (Preparaciones, Servicios 50% y Comisiones) */}
              {estadoQuincena?.ingresos_adicionales &&
                (estadoQuincena.rol === "TECNICO" ||
                  estadoQuincena.ingresos_adicionales
                    .total_generado_adicional_usd > 0) && (
                  <div className="rounded-xl border border-sky-200 bg-sky-50/70 p-3.5 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <Wrench className="h-4 w-4 text-[#1F3673]" />
                        <p className="text-xs font-black text-[#152652]">
                          Generado en esta Quincena ({estadoQuincena.etiqueta_quincena})
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center gap-1.5">
                        {estadoQuincena.ingresos_adicionales
                          .cantidad_preparaciones > 0 && (
                          <button
                            type="button"
                            onClick={() => setVerDetallePreps((v) => !v)}
                            className="inline-flex items-center gap-1 rounded-lg border border-sky-300 bg-white px-2.5 py-1 text-[11px] font-bold text-[#1F3673] hover:bg-sky-100 cursor-pointer"
                          >
                            {verDetallePreps ? (
                              <ChevronUp className="h-3.5 w-3.5" />
                            ) : (
                              <ChevronDown className="h-3.5 w-3.5" />
                            )}
                            Detalle Preparaciones (
                            {
                              estadoQuincena.ingresos_adicionales
                                .cantidad_preparaciones
                            }
                            )
                          </button>
                        )}
                        {tipoPago === "QUINCENA" &&
                          estadoQuincena.ingresos_adicionales
                            .total_generado_adicional_usd > 0 && (
                            <button
                              type="button"
                              onClick={() => {
                                const ing =
                                  estadoQuincena.ingresos_adicionales!;
                                const totalConSueldo =
                                  Math.round(
                                    (calcVivo.faltante +
                                      ing.total_generado_adicional_usd) *
                                      100
                                  ) / 100;
                                setMontoUsd(totalConSueldo.toFixed(2));
                                const partes: string[] = [
                                  `Sueldo: $${calcVivo.faltante.toFixed(2)}`,
                                ];
                                if (ing.pago_preparaciones_usd > 0) {
                                  partes.push(
                                    `Preparaciones (${ing.cantidad_preparaciones}): $${ing.pago_preparaciones_usd.toFixed(2)}`
                                  );
                                }
                                if (ing.comision_servicios_tecnicos_usd > 0) {
                                  partes.push(
                                    `Servicios 50% (${ing.cantidad_servicios_tecnicos}): $${ing.comision_servicios_tecnicos_usd.toFixed(2)}`
                                  );
                                }
                                if (ing.comision_ventas_usd > 0) {
                                  partes.push(
                                    `Comisiones ventas (${ing.cantidad_ventas}): $${ing.comision_ventas_usd.toFixed(2)}`
                                  );
                                }
                                setNotas(partes.join(" + "));
                              }}
                              className="inline-flex items-center gap-1 rounded-lg bg-[#1F3673] hover:bg-[#152652] px-2.5 py-1 text-[11px] font-bold text-white cursor-pointer"
                            >
                              <Wallet className="h-3.5 w-3.5 text-[#0FA8E0]" />
                              Cargar Sueldo + Generado (
                              {formatearUsd(
                                calcVivo.faltante +
                                  estadoQuincena.ingresos_adicionales
                                    .total_generado_adicional_usd
                              )}
                              )
                            </button>
                          )}
                      </div>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px] cifra-tabular">
                      <div className="rounded-lg bg-white border border-slate-200 px-2.5 py-1.5">
                        <p className="text-[10px] font-bold text-slate-500 uppercase">
                          Preparaciones (
                          {
                            estadoQuincena.ingresos_adicionales
                              .cantidad_preparaciones
                          }
                          )
                        </p>
                        <p className="font-black text-sky-700">
                          {formatearUsd(
                            estadoQuincena.ingresos_adicionales
                              .pago_preparaciones_usd
                          )}
                        </p>
                      </div>
                      <div className="rounded-lg bg-white border border-slate-200 px-2.5 py-1.5">
                        <p className="text-[10px] font-bold text-slate-500 uppercase">
                          Servicios 50% (
                          {
                            estadoQuincena.ingresos_adicionales
                              .cantidad_servicios_tecnicos
                          }
                          )
                        </p>
                        <p className="font-black text-indigo-700">
                          {formatearUsd(
                            estadoQuincena.ingresos_adicionales
                              .comision_servicios_tecnicos_usd
                          )}
                        </p>
                      </div>
                      <div className="rounded-lg bg-white border border-slate-200 px-2.5 py-1.5">
                        <p className="text-[10px] font-bold text-slate-500 uppercase">
                          Comis. Ventas (
                          {estadoQuincena.ingresos_adicionales.cantidad_ventas})
                        </p>
                        <p className="font-black text-emerald-700">
                          {formatearUsd(
                            estadoQuincena.ingresos_adicionales
                              .comision_ventas_usd
                          )}
                        </p>
                      </div>
                      <div className="rounded-lg bg-[#152652] px-2.5 py-1.5 text-white">
                        <p className="text-[10px] font-bold text-sky-200 uppercase">
                          Sueldo + Generado
                        </p>
                        <p className="font-black">
                          {formatearUsd(
                            calcVivo.faltante +
                              estadoQuincena.ingresos_adicionales
                                .total_generado_adicional_usd
                          )}
                        </p>
                      </div>
                    </div>

                    {verDetallePreps &&
                      estadoQuincena.ingresos_adicionales.detalle_preparaciones
                        .length > 0 && (
                        <div className="rounded-lg border border-sky-200 bg-white overflow-hidden max-h-48 overflow-y-auto">
                          <table className="w-full text-[11px] text-left">
                            <thead className="bg-slate-50 border-b border-slate-200 text-[10px] uppercase text-slate-500 sticky top-0">
                              <tr>
                                <th className="px-2.5 py-1.5">Fecha</th>
                                <th className="px-2.5 py-1.5">Serial</th>
                                <th className="px-2.5 py-1.5">Modelo</th>
                                <th className="px-2.5 py-1.5 text-right">Pago</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                              {estadoQuincena.ingresos_adicionales.detalle_preparaciones.map(
                                (pr) => (
                                  <tr key={pr.id}>
                                    <td className="px-2.5 py-1 whitespace-nowrap text-slate-600">
                                      {pr.fecha}
                                    </td>
                                    <td className="px-2.5 py-1 whitespace-nowrap font-mono font-bold">
                                      {pr.serial ? (
                                        <Link
                                          href={`/dashboard/logistica/trazabilidad?serial=${encodeURIComponent(pr.serial)}`}
                                          className="text-[#1F3673] hover:underline"
                                        >
                                          {pr.serial}
                                        </Link>
                                      ) : (
                                        "—"
                                      )}
                                    </td>
                                    <td className="px-2.5 py-1 text-slate-700 truncate max-w-[160px]">
                                      {pr.modelo || "Sin modelo"}
                                    </td>
                                    <td className="px-2.5 py-1 whitespace-nowrap text-right font-bold text-emerald-700 cifra-tabular">
                                      {formatearUsd(pr.pago_tecnico_usd)}
                                    </td>
                                  </tr>
                                )
                              )}
                            </tbody>
                          </table>
                        </div>
                      )}
                  </div>
                )}

              {/* Selector de Tipo de Pago */}
              <div className="grid grid-cols-3 gap-2">
                {(
                  [
                    { id: "QUINCENA", label: "Pago Quincenal", icon: Wallet },
                    { id: "ADELANTO", label: "Adelanto Sueldo", icon: HandCoins },
                    { id: "PRESTAMO", label: "Préstamo Personal", icon: Banknote },
                  ] as const
                ).map((op) => {
                  const Icon = op.icon;
                  const activo = tipoPago === op.id;
                  return (
                    <button
                      key={op.id}
                      type="button"
                      onClick={() => cambiarTipoPago(op.id)}
                      className={`flex items-center justify-center gap-1.5 rounded-xl px-3 py-2 text-xs font-bold border transition cursor-pointer ${
                        activo
                          ? "bg-[#1F3673] text-white border-[#1F3673] shadow-xs"
                          : "bg-white text-slate-700 border-slate-200 hover:border-[#1F3673]/50"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {op.label}
                    </button>
                  );
                })}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    {tipoPago === "QUINCENA"
                      ? "Monto Bruto Quincena (USD) *"
                      : tipoPago === "ADELANTO"
                      ? "Monto Adelanto (USD) *"
                      : "Monto Préstamo (USD) *"}
                  </label>
                  <input
                    type="number"
                    step="0.01"
                    min="0.01"
                    required
                    value={montoUsd}
                    onChange={(e) => setMontoUsd(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold"
                  />
                </div>

                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    Caja / Banco de Salida *
                  </label>
                  <select
                    required
                    value={instrumentoId}
                    onChange={(e) => setInstrumentoId(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-bold bg-white"
                  >
                    {instrumentos.map((inst) => (
                      <option key={inst.id} value={String(inst.id)}>
                        {inst.nombre} ({inst.moneda})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {/* Control de descuento total o parcial de préstamos/adelantos en QUINCENA */}
              {tipoPago === "QUINCENA" &&
                seleccionado.saldo_prestamos_adelantos_usd > 0 && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] font-bold text-amber-900">
                        Descuento de Préstamo / Adelanto (Saldo:{" "}
                        {formatearUsd(seleccionado.saldo_prestamos_adelantos_usd)})
                      </span>
                      <div className="flex flex-wrap gap-1.5">
                        <button
                          type="button"
                          onClick={() => setDescuentoDeudaUsd("0")}
                          className="px-2 py-0.5 rounded bg-white border border-amber-300 text-[10px] font-bold text-amber-900 cursor-pointer"
                        >
                          $0
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const mitad = Math.min(
                              seleccionado.saldo_prestamos_adelantos_usd / 2,
                              montoBrutoNum
                            );
                            setDescuentoDeudaUsd(mitad.toFixed(2));
                          }}
                          className="px-2 py-0.5 rounded bg-white border border-amber-300 text-[10px] font-bold text-amber-900 cursor-pointer"
                        >
                          50% Parcial
                        </button>
                        <button
                          type="button"
                          onClick={() => {
                            const total = Math.min(
                              seleccionado.saldo_prestamos_adelantos_usd,
                              montoBrutoNum
                            );
                            setDescuentoDeudaUsd(total.toFixed(2));
                          }}
                          className="px-2 py-0.5 rounded bg-amber-600 text-[10px] font-bold text-white cursor-pointer"
                        >
                          Descuento Total
                        </button>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 gap-3 items-center">
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        max={Math.min(
                          seleccionado.saldo_prestamos_adelantos_usd,
                          montoBrutoNum || seleccionado.saldo_prestamos_adelantos_usd
                        )}
                        value={descuentoDeudaUsd}
                        onChange={(e) => setDescuentoDeudaUsd(e.target.value)}
                        className="w-full px-3 py-1.5 rounded-lg border border-amber-300 bg-white text-xs font-bold"
                      />
                      <div className="text-right text-xs cifra-tabular">
                        <span className="text-slate-600">Neto a desembolsar: </span>
                        <span className="font-black text-emerald-700">
                          {formatearUsd(netoDesembolsar)}
                        </span>
                      </div>
                    </div>
                  </div>
                )}

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    Fecha
                  </label>
                  <input
                    type="date"
                    value={fechaPago}
                    onChange={(e) => setFechaPago(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    Referencia
                  </label>
                  <input
                    type="text"
                    value={referencia}
                    onChange={(e) => setReferencia(e.target.value)}
                    placeholder="Opcional (auto)"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-bold uppercase text-slate-600 mb-1">
                    Nota / Concepto
                  </label>
                  <input
                    type="text"
                    value={notas}
                    onChange={(e) => setNotas(e.target.value)}
                    placeholder="Ej. 1ra quincena"
                    className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
                  />
                </div>
              </div>

              <div className="rounded-xl bg-slate-50 border border-slate-200 p-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Calendar className="h-4 w-4 text-[#1F3673]" />
                  <label className="text-[11px] font-bold uppercase text-slate-600">
                    Quincena:
                  </label>
                  <input
                    type="text"
                    value={quincena}
                    onChange={(e) => setQuincena(e.target.value.toUpperCase())}
                    placeholder="2026-12-Q1"
                    className="w-28 px-2.5 py-1 rounded-lg border border-slate-300 bg-white text-xs font-mono font-bold text-[#152652]"
                  />
                </div>
                {estadoQuincena && (
                  <div className="flex flex-wrap items-center gap-2 text-[11px] tabular-nums">
                    <span className="font-semibold text-slate-600">
                      Diario: <strong>{formatearUsd(salarioDiarioVivo)}</strong> · Hora:{" "}
                      <strong>${salarioHoraVivo.toFixed(2)}</strong>
                    </span>
                    {estadoQuincena.calculo?.prorrateo_automatico && (
                      <span className="rounded-full bg-sky-100 text-[#1F3673] px-2 py-0.5 font-bold">
                        Prorrateado ({estadoQuincena.calculo.prorrateo_motivo})
                      </span>
                    )}
                    {estadoQuincena.quincena_pagada_completa ? (
                      <div className="inline-flex flex-wrap items-center gap-1.5">
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 text-emerald-800 px-2.5 py-0.5 font-bold">
                          <Lock className="h-3 w-3" />
                          Quincena pagada 100%
                        </span>
                        {tipoPago === "QUINCENA" && (
                          <button
                            type="button"
                            onClick={() => cambiarTipoPago("ADELANTO")}
                            className="inline-flex items-center gap-1 rounded-full bg-[#1F3673] hover:bg-[#152652] text-white px-2.5 py-0.5 text-[10px] font-bold cursor-pointer"
                          >
                            <HandCoins className="h-3 w-3" />
                            Cambiar a Adelanto
                          </button>
                        )}
                      </div>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 text-amber-800 px-2.5 py-0.5 font-bold">
                        Faltante: {formatearUsd(calcVivo.faltante)}
                      </span>
                    )}
                  </div>
                )}
              </div>

              {tipoPago === "QUINCENA" && (
                <div className="rounded-xl border border-[#1F3673]/20 bg-[#EDF3FA]/50 p-3.5 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-black uppercase text-[#152652]">
                      Calculadora en Vivo (Prorrateo, Extras y Faltas)
                    </span>
                    <span className="text-[11px] text-slate-500 tabular-nums">
                      Ingreso: {estadoQuincena?.fecha_ingreso || "—"} · Egreso: {estadoQuincena?.fecha_egreso || "Activo"}
                    </span>
                  </div>
                  <div className="grid grid-cols-2 sm:grid-cols-6 gap-2.5">
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-600 mb-1">Días Laborados</label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        max="15"
                        value={diasLaborados}
                        onChange={(e) => setDiasLaborados(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-bold tabular-nums"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-600 mb-1">Días Extras</label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        value={diasExtras}
                        onChange={(e) => setDiasExtras(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs tabular-nums"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-600 mb-1">Mult. Día</label>
                      <select
                        value={factorDiaExtra}
                        onChange={(e) => setFactorDiaExtra(e.target.value)}
                        className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-bold"
                      >
                        <option value="1.0">1.0x</option>
                        <option value="1.5">1.5x</option>
                        <option value="2.0">2.0x</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-600 mb-1">Horas Extras</label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        value={horasExtras}
                        onChange={(e) => setHorasExtras(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-xs tabular-nums"
                      />
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-slate-600 mb-1">Mult. Hora</label>
                      <select
                        value={factorHoraExtra}
                        onChange={(e) => setFactorHoraExtra(e.target.value)}
                        className="w-full px-2 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-bold"
                      >
                        <option value="1.5">1.5x</option>
                        <option value="2.0">2.0x</option>
                      </select>
                    </div>
                    <div>
                      <label className="block text-[10px] font-bold uppercase text-red-600 mb-1">Días No Trab.</label>
                      <input
                        type="number"
                        step="0.5"
                        min="0"
                        value={diasNoTrabajados}
                        onChange={(e) => setDiasNoTrabajados(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-lg border border-red-300 bg-white text-xs font-bold text-red-700 tabular-nums"
                      />
                    </div>
                  </div>
                  <input
                    type="text"
                    value={detalleNovedades}
                    onChange={(e) => setDetalleNovedades(e.target.value)}
                    placeholder="Detalle de novedades (ej. Faltó 04/12, hizo 3 horas extras el 06/12)"
                    className="w-full px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-xs"
                  />
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] tabular-nums bg-white rounded-lg border border-slate-200 px-3 py-2">
                    <span>Base: <strong>{formatearUsd(calcVivo.mBase)}</strong></span>
                    <span className="text-emerald-700">(+) D.Ext: <strong>{formatearUsd(calcVivo.mDExt)}</strong></span>
                    <span className="text-emerald-700">(+) H.Ext: <strong>{formatearUsd(calcVivo.mHExt)}</strong></span>
                    <span className="text-red-700">(-) Faltas: <strong>{formatearUsd(calcVivo.mFaltas)}</strong></span>
                    <span className="text-amber-700">(-) Adelantos: <strong>{formatearUsd(descuentoNum)}</strong></span>
                    <span className="ml-auto font-black text-[#152652]">
                      Neto: {formatearUsd(Math.max(0, calcVivo.bruto - descuentoNum))}
                    </span>
                  </div>
                </div>
              )}

              <div className="flex items-center justify-between pt-2 border-t border-slate-100">
                <div className="text-xs cifra-tabular">
                  <span className="text-slate-500">Desembolso caja: </span>
                  <span className="font-black text-[#152652]">
                    {formatearUsd(netoDesembolsar)}
                  </span>
                </div>
                <button
                  type="submit"
                  disabled={
                    enviando ||
                    (tipoPago === "QUINCENA" && Boolean(estadoQuincena?.quincena_pagada_completa))
                  }
                  className="inline-flex items-center gap-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] disabled:opacity-60 px-4 py-2 text-xs font-bold text-white cursor-pointer"
                >
                  {enviando && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  {tipoPago === "QUINCENA" && estadoQuincena?.quincena_pagada_completa
                    ? "Quincena ya pagada (usa Adelanto)"
                    : tipoPago === "QUINCENA"
                    ? "Registrar Pago Quincenal"
                    : tipoPago === "ADELANTO"
                    ? "Registrar Adelanto de Sueldo"
                    : "Registrar Préstamo Personal"}
                </button>
              </div>
            </>
          )}
        </form>
      </div>

      {deudasResumen.length > 0 && (
        <div className="border-t border-slate-200 px-5 py-4 bg-slate-50/60 space-y-2">
          <h4 className="text-xs font-black uppercase text-[#152652]">
            Relación de Adelantos y Préstamos del Personal
          </h4>
          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                <tr>
                  <th className="px-3 py-2">Colaborador</th>
                  <th className="px-3 py-2">Sede</th>
                  <th className="px-3 py-2 text-right">Otorgado</th>
                  <th className="px-3 py-2 text-right">Descontado</th>
                  <th className="px-3 py-2 text-right">Saldo Pendiente</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {deudasResumen.map((d) => (
                  <tr key={d.usuario_id}>
                    <td className="px-3 py-2 font-bold text-slate-800">{d.nombre}</td>
                    <td className="px-3 py-2 text-slate-600">{d.sucursal}</td>
                    <td className="px-3 py-2 text-right">{formatearUsd(d.total_adelantos_otorgados_usd)}</td>
                    <td className="px-3 py-2 text-right text-emerald-700 font-semibold">{formatearUsd(d.total_descontado_usd)}</td>
                    <td className="px-3 py-2 text-right text-amber-700 font-black">{formatearUsd(d.saldo_pendiente_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <ModalFichaEmpleado
        usuarioId={fichaUsuarioId}
        alCerrar={() => setFichaUsuarioId(null)}
      />
    </div>
  );
}
