import { useEffect, useRef, useState } from "react";

export type EstadoCamara =
  | "inactiva"
  | "pidiendo-permiso"
  | "activa"
  | "sin-soporte"
  | "sin-https"
  | "permiso-denegado"
  | "sin-camara"
  | "ocupada"
  | "error";

type DetectorNativo = { detect: (fuente: HTMLVideoElement) => Promise<{ rawValue: string }[]> };

/** Cada cuántos milisegundos se intenta leer un QR del video. */
const INTERVALO_LECTURA_MS = 200;

/**
 * Escanea QR con la cámara. Usa BarcodeDetector nativo (Chrome/Android) y, si el navegador
 * no lo tiene, lee los cuadros con jsqr (ya incluido en el proyecto). Si no hay cámara, el
 * permiso se niega o la página no es segura (http://192.168…), el caller debe ofrecer la
 * entrada manual — por eso esta issue (#45) pide ambas, no solo la cámara.
 */
export function useEscanerQR(activo: boolean, onDetectado: (valor: string) => void) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [estado, setEstado] = useState<EstadoCamara>("inactiva");
  const [intento, setIntento] = useState(0);
  const onDetectadoRef = useRef(onDetectado);
  useEffect(() => {
    onDetectadoRef.current = onDetectado;
  });

  useEffect(() => {
    if (!activo) {
      setEstado("inactiva");
      return;
    }

    // Los navegadores solo exponen la cámara en páginas seguras (https o localhost).
    if (!navigator.mediaDevices?.getUserMedia) {
      setEstado(window.isSecureContext ? "sin-soporte" : "sin-https");
      return;
    }

    let detenido = false;
    let stream: MediaStream | null = null;
    let temporizador: number | undefined;

    setEstado("pidiendo-permiso");

    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment" } })
      .then(async (s) => {
        if (detenido) {
          s.getTracks().forEach((t) => t.stop());
          return;
        }
        stream = s;
        if (videoRef.current) {
          videoRef.current.srcObject = s;
          videoRef.current.play().catch(() => {});
        }
        setEstado("activa");

        const Nativo = (window as unknown as { BarcodeDetector?: new (opts: { formats: string[] }) => DetectorNativo })
          .BarcodeDetector;
        const nativo = Nativo ? new Nativo({ formats: ["qr_code"] }) : null;
        // jsqr se descarga solo cuando hace falta.
        const jsQR = nativo ? null : (await import("jsqr")).default;
        if (detenido) return;

        const lienzo = document.createElement("canvas");
        const ctx = lienzo.getContext("2d", { willReadFrequently: true });

        const leer = async (): Promise<string | null> => {
          const video = videoRef.current;
          if (!video || video.readyState < 2 || !video.videoWidth) return null;
          if (nativo) return (await nativo.detect(video))[0]?.rawValue ?? null;
          if (!ctx || !jsQR) return null;
          lienzo.width = 640;
          lienzo.height = Math.round((640 * video.videoHeight) / video.videoWidth);
          ctx.drawImage(video, 0, 0, lienzo.width, lienzo.height);
          const cuadro = ctx.getImageData(0, 0, lienzo.width, lienzo.height);
          return jsQR(cuadro.data, cuadro.width, cuadro.height, { inversionAttempts: "dontInvert" })?.data ?? null;
        };

        const ciclo = async () => {
          if (detenido) return;
          try {
            const valor = await leer();
            // Seguimos escaneando: si el código resulta inválido, el caller vuelve a poner
            // su bandera de "ya detectado" en false y debe poder reintentar.
            if (valor) onDetectadoRef.current(valor);
          } catch {
            // cuadro no decodificable; seguimos intentando
          }
          if (!detenido) temporizador = window.setTimeout(ciclo, INTERVALO_LECTURA_MS);
        };
        ciclo();
      })
      .catch((err) => {
        if (detenido) return;
        const nombre = err?.name;
        if (nombre === "NotAllowedError" || nombre === "SecurityError") setEstado("permiso-denegado");
        else if (nombre === "NotFoundError" || nombre === "OverconstrainedError") setEstado("sin-camara");
        else if (nombre === "NotReadableError" || nombre === "AbortError") setEstado("ocupada");
        else setEstado("error");
      });

    return () => {
      detenido = true;
      window.clearTimeout(temporizador);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [activo, intento]);

  return { videoRef, estado, reintentar: () => setIntento((n) => n + 1) };
}
