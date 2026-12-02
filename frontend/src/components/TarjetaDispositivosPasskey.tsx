"use client";

import React, { useCallback, useEffect, useState } from "react";
import { startRegistration } from "@simplewebauthn/browser";
import type { PublicKeyCredentialCreationOptionsJSON } from "@simplewebauthn/browser";
import {
  AlertCircle,
  CheckCircle2,
  Fingerprint,
  Loader2,
  Plus,
  Smartphone,
  Trash2,
} from "lucide-react";
import { ErrorApi, solicitarApi } from "@/servicios/api";

interface DispositivoPasskey {
  id: number;
  nombre_dispositivo: string;
  sign_count: number;
  creado_en: string | null;
  ultimo_uso_en: string | null;
}

function sugerirNombreDispositivo(): string {
  if (typeof navigator === "undefined") return "Mi Dispositivo";
  const ua = navigator.userAgent || "";
  if (/iPhone/i.test(ua)) return "iPhone (FaceID)";
  if (/iPad/i.test(ua)) return "iPad (FaceID / TouchID)";
  if (/Android/i.test(ua)) return "Teléfono Android";
  if (/Macintosh|Mac OS/i.test(ua)) return "Mac (TouchID)";
  if (/Windows/i.test(ua)) return "PC Windows (Windows Hello)";
  return "Dispositivo Passkey";
}

function formatearFechaCorta(iso: string | null): string {
  if (!iso) return "Sin uso aún";
  try {
    return new Intl.DateTimeFormat("es-VE", {
      timeZone: "America/Caracas",
      dateStyle: "short",
      timeStyle: "short",
    }).format(new Date(iso));
  } catch {
    return iso.slice(0, 16).replace("T", " ");
  }
}

export default function TarjetaDispositivosPasskey() {
  const [dispositivos, setDispositivos] = useState<DispositivoPasskey[]>([]);
  const [cargando, setCargando] = useState(true);
  const [registrando, setRegistrando] = useState(false);
  const [eliminandoId, setEliminandoId] = useState<number | null>(null);
  const [nombreDispositivo, setNombreDispositivo] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [exito, setExito] = useState<string | null>(null);

  useEffect(() => {
    setNombreDispositivo(sugerirNombreDispositivo());
  }, []);

  const cargarDispositivos = useCallback(async () => {
    setCargando(true);
    try {
      const lista = await solicitarApi<DispositivoPasskey[]>(
        "/api/auth/passkey/dispositivos"
      );
      setDispositivos(lista);
    } catch {
      setDispositivos([]);
    } finally {
      setCargando(false);
    }
  }, []);

  useEffect(() => {
    void cargarDispositivos();
  }, [cargarDispositivos]);

  const registrarEsteDispositivo = async () => {
    setError(null);
    setExito(null);
    if (typeof window === "undefined" || !window.PublicKeyCredential) {
      setError(
        "Este navegador o dispositivo no soporta Passkeys biométricos (WebAuthn)."
      );
      return;
    }

    setRegistrando(true);
    try {
      const opciones = await solicitarApi<
        PublicKeyCredentialCreationOptionsJSON & { challenge_token?: string }
      >("/api/auth/passkey/register/options", {
        method: "POST",
        body: JSON.stringify({
          nombre_dispositivo: nombreDispositivo.trim() || sugerirNombreDispositivo(),
        }),
      });

      const { challenge_token, ...optionsJSON } = opciones;
      const credencial = await startRegistration({ optionsJSON });

      const creado = await solicitarApi<DispositivoPasskey>(
        "/api/auth/passkey/register/verify",
        {
          method: "POST",
          body: JSON.stringify({
            credential: credencial,
            nombre_dispositivo: nombreDispositivo.trim() || sugerirNombreDispositivo(),
            challenge_token,
          }),
        }
      );

      setExito(`Dispositivo "${creado.nombre_dispositivo}" registrado con éxito.`);
      await cargarDispositivos();
    } catch (err) {
      if (err instanceof ErrorApi) {
        setError(err.message);
      } else if (err instanceof Error && err.name === "NotAllowedError") {
        setError("Registro biométrico cancelado por el usuario.");
      } else {
        setError("No se pudo registrar este dispositivo Passkey.");
      }
    } finally {
      setRegistrando(false);
    }
  };

  const eliminarDispositivo = async (id: number) => {
    setError(null);
    setExito(null);
    setEliminandoId(id);
    try {
      const resp = await solicitarApi<{ mensaje: string }>(
        `/api/auth/passkey/dispositivos/${id}`,
        { method: "DELETE" }
      );
      setExito(resp.mensaje || "Dispositivo revocado.");
      await cargarDispositivos();
    } catch (err) {
      setError(
        err instanceof ErrorApi
          ? err.message
          : "No se pudo revocar el dispositivo."
      );
    } finally {
      setEliminandoId(null);
    }
  };

  return (
    <div className="rounded-2xl border border-slate-200 bg-slate-50/80 p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-xl bg-[#1F3673]/10 text-[#1F3673] flex items-center justify-center">
            <Fingerprint className="w-4 h-4" />
          </div>
          <div>
            <h4 className="text-xs font-black text-[#152652]">
              Mis Dispositivos Passkey
            </h4>
            <p className="text-[11px] text-slate-500">
              Entra con FaceID, Huella o Windows Hello sin contraseña.
            </p>
          </div>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-2 p-2.5 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}
      {exito && (
        <div className="flex items-start gap-2 p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-700">
          <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{exito}</span>
        </div>
      )}

      <div className="flex flex-col sm:flex-row gap-2">
        <input
          type="text"
          value={nombreDispositivo}
          onChange={(e) => setNombreDispositivo(e.target.value)}
          placeholder="Ej. iPhone Dirección, Laptop Oficina"
          className="flex-1 px-3 py-2 rounded-xl border border-slate-300 bg-white text-xs text-[#152652]"
        />
        <button
          type="button"
          onClick={() => void registrarEsteDispositivo()}
          disabled={registrando}
          className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#1F3673] hover:bg-[#152652] disabled:opacity-60 text-white text-xs font-bold cursor-pointer transition-colors shrink-0"
        >
          {registrando ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Plus className="w-3.5 h-3.5" />
          )}
          {registrando ? "Activando..." : "Registrar este dispositivo"}
        </button>
      </div>

      <div className="space-y-1.5">
        {cargando ? (
          <p className="text-[11px] text-slate-500 py-1">
            Cargando dispositivos registrados...
          </p>
        ) : dispositivos.length === 0 ? (
          <p className="text-[11px] text-slate-500 py-1">
            Aún no tienes dispositivos Passkey registrados.
          </p>
        ) : (
          dispositivos.map((d) => (
            <div
              key={d.id}
              className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-white border border-slate-200/80"
            >
              <div className="flex items-center gap-2.5 min-w-0">
                <Smartphone className="w-4 h-4 text-slate-500 shrink-0" />
                <div className="min-w-0">
                  <p className="text-xs font-bold text-[#152652] truncate">
                    {d.nombre_dispositivo}
                  </p>
                  <p className="text-[10px] text-slate-500">
                    Último uso: {formatearFechaCorta(d.ultimo_uso_en)}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void eliminarDispositivo(d.id)}
                disabled={eliminandoId === d.id}
                title="Revocar dispositivo"
                className="p-1.5 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50 transition-colors cursor-pointer disabled:opacity-50"
              >
                {eliminandoId === d.id ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Trash2 className="w-3.5 h-3.5" />
                )}
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
