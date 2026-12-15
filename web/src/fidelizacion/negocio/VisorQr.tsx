import type { ReactNode, RefObject } from "react";
import type { EstadoCamara } from "./useEscanerQR";

interface Props {
  videoRef: RefObject<HTMLVideoElement | null>;
  estado: EstadoCamara;
  lento: boolean;
  linterna: { disponible: boolean; encendida: boolean };
  alternarLinterna: () => void;
  /** Qué se está buscando: se muestra sobre el cuadro guía. */
  indicacion: string;
  /** Consejo cuando lleva un rato sin leer. */
  consejo: string;
  /** Mensaje cuando la cámara no está activa (permiso, sin cámara…). */
  mensaje?: string;
  /** Botones para cuando la cámara no está activa. */
  children?: ReactNode;
}

const botonSobreVideo =
  "h-11 px-space-md rounded-lg border-2 border-white bg-black/40 text-white font-label-md text-label-md";

/** Video de la cámara con un cuadro guía, qué hacer mientras busca y la linterna si el equipo la tiene. */
export function VisorQr({ videoRef, estado, lento, linterna, alternarLinterna, indicacion, consejo, mensaje, children }: Props) {
  const activa = estado === "activa";
  return (
    <div className="relative rounded-xl overflow-hidden bg-black aspect-square flex flex-col items-center justify-center gap-space-sm">
      {/* El video siempre está en la página para que la cámara pueda conectarse a él;
          solo se muestra cuando está activa. */}
      {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
      <video ref={videoRef} className={activa ? "absolute inset-0 w-full h-full object-cover" : "hidden"} muted playsInline />
      {activa && (
        <>
          {/* El lector mira sobre todo este cuadro: el QR debe quedar adentro. */}
          <div aria-hidden="true"
            className="pointer-events-none absolute left-1/2 top-1/2 -translate-x-1/2 -translate-y-1/2 w-[70%] aspect-square rounded-2xl border-4 border-white/90 shadow-[0_0_0_9999px_rgba(0,0,0,0.35)]" />
          <p role="status" aria-live="polite"
            className="absolute top-0 inset-x-0 bg-black/55 px-space-md py-space-sm text-center font-label-md text-label-md text-white">
            {lento ? consejo : indicacion}
          </p>
          {linterna.disponible && (
            <button type="button" onClick={alternarLinterna} aria-pressed={linterna.encendida}
              className={`${botonSobreVideo} absolute bottom-space-md left-1/2 -translate-x-1/2`}>
              {linterna.encendida ? "Apagar linterna" : "Encender linterna"}
            </button>
          )}
        </>
      )}
      {!activa && mensaje && (
        <p role="status" className="font-body-sm text-body-sm text-white text-center px-space-md">
          {mensaje}
        </p>
      )}
      {!activa && children}
    </div>
  );
}
