"use client";

import React, { useState } from "react";
import { Loader2, UserPlus, X } from "lucide-react";
import { ErrorApi, fechaHoyCaracas, solicitarApi } from "@/servicios/api";
import type { Sucursal } from "@/tipos/dominio";

interface Props {
  abierto: boolean;
  sucursales: Sucursal[];
  alCerrar: () => void;
  alGuardar: () => Promise<void> | void;
}

const ROLES = [
  "ASESORA",
  "TECNICO",
  "ENCARGADO_TIENDA",
  "LIDER_VENTAS",
  "LIDER",
  "LOGISTICA",
  "ADMINISTRACION",
  "DIRECCION",
  "OTRO",
] as const;

export default function ModalNuevoIngresoPersonal({
  abierto,
  sucursales,
  alCerrar,
  alGuardar,
}: Props) {
  const [nombre, setNombre] = useState("");
  const [cedula, setCedula] = useState("");
  const [telefono, setTelefono] = useState("");
  const [rol, setRol] = useState<string>("ASESORA");
  const [modalidad, setModalidad] = useState<"PRESENCIAL" | "ONLINE">("PRESENCIAL");
  const [sucursalId, setSucursalId] = useState("");
  const [cargo, setCargo] = useState("");
  const [fechaIngreso, setFechaIngreso] = useState(fechaHoyCaracas());
  const [horasJornada, setHorasJornada] = useState("8");
  const [salarioBase, setSalarioBase] = useState("0");
  const [comisionPasilloPct, setComisionPasilloPct] = useState("1");
  const [comisionLeadsPct, setComisionLeadsPct] = useState("8");
  const [bonoAlimentacion, setBonoAlimentacion] = useState("0");
  const [bonosFijos, setBonosFijos] = useState("0");
  const [cuentaBancaria, setCuentaBancaria] = useState("");
  const [tieneAcceso, setTieneAcceso] = useState(false);
  const [usuarioAcceso, setUsuarioAcceso] = useState("");
  const [correo, setCorreo] = useState("");
  const [clave, setClave] = useState("");

  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!abierto) return null;

  const enviar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (nombre.trim().length < 2) {
      setError("Indica el nombre completo del colaborador.");
      return;
    }
    if (tieneAcceso && clave.trim().length < 6) {
      setError("La contraseña inicial debe tener al menos 6 caracteres.");
      return;
    }
    setGuardando(true);
    try {
      await solicitarApi("/api/nomina/nuevo-ingreso", {
        method: "POST",
        body: JSON.stringify({
          nombre: nombre.trim(),
          cedula: cedula.trim(),
          telefono: telefono.trim(),
          rol,
          modalidad,
          sucursal_id: sucursalId ? Number(sucursalId) : null,
          cargo: cargo.trim() || rol,
          fecha_ingreso: fechaIngreso || null,
          horas_jornada_diaria: Math.max(1, Number(horasJornada) || 8),
          salario_base_usd: Math.max(0, Number(salarioBase) || 0),
          sueldo_base_usd: Math.max(0, Number(salarioBase) || 0),
          comision_pasillo_pct: Math.max(0, Math.min(100, Number(comisionPasilloPct) || 0)),
          comision_leads_pct: Math.max(0, Math.min(100, Number(comisionLeadsPct) || 0)),
          bono_alimentacion_usd: Math.max(0, Number(bonoAlimentacion) || 0),
          bonos_fijos_usd: Math.max(0, Number(bonosFijos) || 0),
          cuenta_bancaria_pago: cuentaBancaria.trim(),
          tiene_acceso: tieneAcceso,
          usuario: tieneAcceso ? (usuarioAcceso.trim() || nombre.trim()) : "",
          correo: correo.trim(),
          clave: tieneAcceso ? clave.trim() : "",
        }),
      });
      await alGuardar();
      alCerrar();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo registrar el nuevo ingreso."
      );
    } finally {
      setGuardando(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/45 backdrop-blur-xs flex items-center justify-center p-4">
      <div className="w-full max-w-2xl max-h-[90vh] flex flex-col rounded-2xl bg-white border border-slate-200 shadow-2xl overflow-hidden">
        <div className="px-5 py-4 bg-[#1F3673] text-white flex items-center justify-between">
          <div className="flex items-center gap-2">
            <UserPlus className="w-5 h-5" />
            <div>
              <h3 className="text-sm font-black">Nuevo Ingreso Unificado de Personal</h3>
              <p className="text-[11px] text-white/80">
                Registra perfil, paquete salarial, cuenta bancaria y acceso al sistema en un solo paso.
              </p>
            </div>
          </div>
          <button type="button" onClick={alCerrar} className="p-1.5 rounded-lg hover:bg-white/15 cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={(e) => void enviar(e)} className="p-5 overflow-y-auto space-y-4 text-xs">
          {error && (
            <div className="rounded-xl bg-red-50 border border-red-200 px-3.5 py-2.5 text-red-700 font-semibold">
              {error}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div className="sm:col-span-2">
              <label className="block font-bold text-slate-700 mb-1">Nombre Completo *</label>
              <input
                type="text"
                required
                value={nombre}
                onChange={(e) => setNombre(e.target.value)}
                placeholder="Ej. María González"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-bold text-slate-700 mb-1">Cédula</label>
              <input
                type="text"
                value={cedula}
                onChange={(e) => setCedula(e.target.value)}
                placeholder="V-26123456"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-bold text-slate-700 mb-1">Teléfono</label>
              <input
                type="text"
                value={telefono}
                onChange={(e) => setTelefono(e.target.value)}
                placeholder="0414-XXXXXXX"
                className="w-full px-3 py-2 rounded-xl border border-slate-300"
              />
            </div>
            <div>
              <label className="block font-bold text-slate-700 mb-1">Rol</label>
              <select
                value={rol}
                onChange={(e) => setRol(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                {ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block font-bold text-slate-700 mb-1">Sucursal</label>
              <select
                value={sucursalId}
                onChange={(e) => setSucursalId(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 bg-white"
              >
                <option value="">General / Multi-sede</option>
                {sucursales.map((s) => (
                  <option key={s.id} value={String(s.id)}>
                    {s.nombre}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 space-y-3">
            <p className="font-black uppercase text-[11px] text-[#152652]">
              Paquete Salarial, Fechas y Pago
            </p>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div>
                <label className="block font-bold text-slate-600 mb-1">Fecha Ingreso</label>
                <input
                  type="date"
                  value={fechaIngreso}
                  onChange={(e) => setFechaIngreso(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-600 mb-1">Sueldo Mensual $</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={salarioBase}
                  onChange={(e) => setSalarioBase(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white font-bold"
                />
              </div>
              <div>
                <label className="block font-bold text-[#1F3673] mb-1">% Com. Pasillo</label>
                <input
                  type="number"
                  step="0.25"
                  min="0"
                  max="100"
                  value={comisionPasilloPct}
                  onChange={(e) => setComisionPasilloPct(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-[#1F3673]/30 bg-white font-bold text-[#1F3673]"
                />
              </div>
              <div>
                <label className="block font-bold text-[#0FA8E0] mb-1">% Com. Leads</label>
                <input
                  type="number"
                  step="0.25"
                  min="0"
                  max="100"
                  value={comisionLeadsPct}
                  onChange={(e) => setComisionLeadsPct(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-[#0FA8E0]/40 bg-white font-bold text-[#152652]"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-600 mb-1">Bono Alim. $</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={bonoAlimentacion}
                  onChange={(e) => setBonoAlimentacion(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-600 mb-1">Bonos Fijos $</label>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  value={bonosFijos}
                  onChange={(e) => setBonosFijos(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-600 mb-1">Cargo</label>
                <input
                  type="text"
                  value={cargo}
                  onChange={(e) => setCargo(e.target.value)}
                  placeholder="Ej. Asesora Ventas"
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-600 mb-1">Horas / Día</label>
                <input
                  type="number"
                  step="0.5"
                  min="1"
                  max="24"
                  value={horasJornada}
                  onChange={(e) => setHorasJornada(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
              </div>
              <div className="col-span-2">
                <label className="block font-bold text-slate-600 mb-1">Cuenta Bancaria / Pago Móvil</label>
                <input
                  type="text"
                  value={cuentaBancaria}
                  onChange={(e) => setCuentaBancaria(e.target.value)}
                  placeholder="Banco / Teléfono / Cédula"
                  className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                />
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-[#1F3673]/20 bg-[#EDF3FA]/60 p-3.5 space-y-3">
            <label className="flex items-center justify-between cursor-pointer">
              <span className="font-black uppercase text-[11px] text-[#152652]">
                Habilitar acceso al sistema (opcional)
              </span>
              <input
                type="checkbox"
                checked={tieneAcceso}
                onChange={(e) => setTieneAcceso(e.target.checked)}
                className="h-4 w-4 accent-[#1F3673]"
              />
            </label>
            {tieneAcceso && (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Usuario de Acceso</label>
                  <input
                    type="text"
                    value={usuarioAcceso}
                    onChange={(e) => setUsuarioAcceso(e.target.value)}
                    placeholder={nombre || "Nombre usuario"}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Correo (opcional)</label>
                  <input
                    type="email"
                    value={correo}
                    onChange={(e) => setCorreo(e.target.value)}
                    placeholder="correo@megalaptop.ve"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                  />
                </div>
                <div>
                  <label className="block font-bold text-slate-600 mb-1">Clave Inicial *</label>
                  <input
                    type="password"
                    value={clave}
                    onChange={(e) => setClave(e.target.value)}
                    placeholder="Mín. 6 caracteres"
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white"
                  />
                </div>
              </div>
            )}
          </div>

          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={alCerrar}
              className="px-4 py-2 rounded-xl border border-slate-200 font-bold text-slate-600 cursor-pointer"
            >
              Cancelar
            </button>
            <button
              type="submit"
              disabled={guardando}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] text-white font-bold cursor-pointer disabled:opacity-60"
            >
              {guardando && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              Registrar Nuevo Ingreso
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
