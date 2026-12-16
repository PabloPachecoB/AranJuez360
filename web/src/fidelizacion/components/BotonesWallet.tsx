import { useRef, useState } from "react";
import { api, SIMULADO, SorteoApiError } from "../api";
import type { EstadoPase } from "../tipos";

interface Props {
  /** Ya no cambia el texto (ver el comentario de abajo); se deja para no tocar a quien lo pasa. */
  estadoGoogle: EstadoPase;
  /** «NO_DISPONIBLE» mientras el servidor no tenga los certificados de Apple. */
  estadoApple: EstadoPase | "NO_DISPONIBLE";
  /** Se llama tras publicar el pase para refrescar el estado de la tarjeta. */
  onPublicado?: () => void;
  /** Sin campaña activa no se puede emitir el pase: el texto explica por qué (vacío = se puede). */
  motivoDeshabilitado?: string;
}

type Plataforma = "google" | "apple";

export function BotonesWallet({ estadoApple, onPublicado, motivoDeshabilitado }: Props) {
  const deshabilitado = !!motivoDeshabilitado;
  const [cargando, setCargando] = useState<Plataforma | null>(null);
  const [error, setError] = useState<string | null>(null);
  const enCurso = useRef(false); // el estado no alcanza para frenar dos toques en el mismo instante

  async function guardar(plataforma: Plataforma) {
    if (enCurso.current) return;
    enCurso.current = true;
    setError(null);
    setCargando(plataforma);
    try {
      const { url } = plataforma === "google" ? await api.googleWallet() : await api.appleWallet();
      onPublicado?.();
      if (SIMULADO) return; // en simulación no hay a dónde ir
      // Google: abre su página para guardar (si ya está guardada, muestra la misma tarjeta, sin duplicarla).
      // Apple: Safari descarga el .pkpass y ofrece agregarlo o abrir el que ya está.
      window.location.assign(url);
    } catch (err) {
      setError(err instanceof SorteoApiError ? err.message : "No pudimos preparar tu tarjeta. Prueba de nuevo.");
    } finally {
      enCurso.current = false;
      setCargando(null);
    }
  }

  const appleDisponible = estadoApple !== "NO_DISPONIBLE";
  const ocupado = cargando !== null || deshabilitado;
  return (
    <div className="flex flex-col gap-3">
      <button
        type="button"
        onClick={() => guardar("google")}
        disabled={ocupado}
        aria-describedby={deshabilitado ? "wallet-ayuda" : undefined}
        className="flex h-12 items-center justify-center gap-2 rounded-lg bg-primary px-4 font-label-md text-label-md font-semibold text-on-primary transition-opacity hover:opacity-90 disabled:opacity-60"
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          wallet
        </span>
        {cargando === "google"
          ? "Preparando…"
          : "Agregar o abrir en Google Wallet"}
      </button>
      {appleDisponible ? (
        <button
          type="button"
          onClick={() => guardar("apple")}
          disabled={ocupado}
          aria-describedby={deshabilitado ? "wallet-ayuda" : undefined}
          className="flex h-12 items-center justify-center gap-2 rounded-lg bg-on-surface px-4 font-label-md text-label-md font-semibold text-surface transition-opacity hover:opacity-90 disabled:opacity-60"
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            phone_iphone
          </span>
          {cargando === "apple"
            ? "Preparando…"
            : "Agregar o abrir en Apple Wallet"}
        </button>
      ) : (
        <button
          type="button"
          disabled
          className="flex h-12 items-center justify-center gap-2 rounded-lg border border-outline-variant bg-surface-container-low px-4 font-label-md text-label-md font-semibold text-on-surface-variant opacity-70"
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            phone_iphone
          </span>
          Apple Wallet · pronto
        </button>
      )}
      {/* Texto neutro: «SINCRONIZADO» solo dice que el servidor publicó el pase, no que el cliente lo guardó
          (puede haber cancelado en Google) y vuelve a PENDIENTE tras cada compra. */}
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        Si ya la guardaste, también la abres directo desde la app Wallet de tu celular.
      </p>
      {/* Siempre visible: hay celulares sin Wallet (Huawei sin Google, iPhone sin Apple Wallet activo). */}
      <div className="rounded-lg bg-surface-container-low px-3 py-2 font-body-sm text-body-sm text-on-surface-variant">
        <p className="font-semibold text-on-surface">¿Sin Wallet? Tu tarjeta funciona igual:</p>
        <ul className="mt-1 list-disc pl-5">
          <li>
            <strong>iPhone:</strong> abre esta página en Safari, toca Compartir y luego «Agregar a inicio». Te queda
            un ícono con tu tarjeta.
          </li>
          <li>
            <strong>Huawei u otro Android sin Google:</strong> en el navegador, abre el menú y toca «Añadir a
            pantalla de inicio».
          </li>
          <li>
            <strong>Cualquier celular:</strong> toca «Guardar mi tarjeta en el celular» (abajo) o saca una captura de
            pantalla de tu QR, y muéstrala en recepción.
          </li>
          <li>
            <strong>Si no puedes mostrar el QR:</strong> en recepción pueden escribir tu código (el PA-… que está
            debajo del QR). Anótalo por si acaso.
          </li>
        </ul>
      </div>
      {deshabilitado && (
        <p id="wallet-ayuda" className="text-center text-on-surface-variant">
          {motivoDeshabilitado}
        </p>
      )}
      {error && (
        <p role="alert" className="rounded-lg bg-error-container px-3 py-2 font-body-md text-body-md text-on-error-container">
          {error}
        </p>
      )}
    </div>
  );
}
