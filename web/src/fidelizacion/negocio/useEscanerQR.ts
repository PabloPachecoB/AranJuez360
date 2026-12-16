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
type FnJsQR = typeof import("jsqr").default;

/** Cada cuántos milisegundos se intenta leer un QR del video. */
const INTERVALO_LECTURA_MS = 150;
/** Sin leer nada durante este tiempo, se muestra el consejo para acomodar la factura. */
const AVISO_LENTO_MS = 6000;

/**
 * Recortes que se prueban, uno por ciclo, cuando el navegador no tiene lector nativo (iPhone, Windows).
 * Los QR de las facturas SIAT son muy densos (~57 cuadritos por lado): achicar el cuadro entero a 640 px
 * los borra. Por eso se prueba sobre todo el centro, donde está el cuadro guía, con la resolución de la cámara.
 * [lado del recorte respecto del lado menor del video, lado máximo con el que se analiza, probar invertido]
 */
const RECORTES_JSQR: [number, number, boolean][] = [
  [0.7, 1000, false], // el cuadro guía, casi sin achicar
  // El cuadro guía achicado: con facturas térmicas reales (puntos y rayas de la impresión) es lo que mejor lee,
  // porque achicar suaviza la impresión. Medido con fotos reales de locales del Paseo.
  [0.7, 450, false],
  [1, 1100, false], // todo el cuadro
  [0.5, 400, false], // QR más chico, también achicado
  [0.45, 800, false], // QR chico (factura lejos)
  [0.7, 1000, true], // QR claro sobre fondo oscuro
];

/** Lee un recorte centrado del video con jsQR. Exportada para las pruebas. */
export function leerRecorte(
  jsQR: FnJsQR,
  ctx: CanvasRenderingContext2D,
  lienzo: HTMLCanvasElement,
  fuente: CanvasImageSource,
  ancho: number,
  alto: number,
  [proporcion, ladoMaximo, invertido]: [number, number, boolean],
): string | null {
  const menor = Math.min(ancho, alto);
  const lado = proporcion >= 1 ? Math.max(ancho, alto) : menor * proporcion;
  const w = proporcion >= 1 ? ancho : lado;
  const h = proporcion >= 1 ? alto : lado;
  const x = (ancho - w) / 2;
  const y = (alto - h) / 2;
  const escala = Math.min(1, ladoMaximo / Math.max(w, h));
  lienzo.width = Math.max(1, Math.round(w * escala));
  lienzo.height = Math.max(1, Math.round(h * escala));
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(fuente, x, y, w, h, 0, 0, lienzo.width, lienzo.height);
  const cuadro = ctx.getImageData(0, 0, lienzo.width, lienzo.height);
  try {
    return jsQR(cuadro.data, cuadro.width, cuadro.height, {
      inversionAttempts: invertido ? "onlyInvert" : "dontInvert",
    })?.data ?? null;
  } catch {
    return null; // jsqr a veces falla con cuadros borrosos: se prueba el siguiente
  }
}

/**
 * Escanea QR con la cámara. Usa BarcodeDetector nativo (Chrome en Android y Mac) y, si el navegador
 * no lo tiene (iPhone, Windows), lee los cuadros con jsqr. Si no hay cámara, el permiso se niega o la
 * página no es segura (http://192.168…), el caller debe ofrecer la entrada manual.
 *
 * Devuelve también `lento` (lleva un rato sin leer: mostrar consejo) y la linterna si la cámara la tiene.
 */
export function useEscanerQR(activo: boolean, onDetectado: (valor: string) => void) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [estado, setEstado] = useState<EstadoCamara>("inactiva");
  const [intento, setIntento] = useState(0);
  const [lento, setLento] = useState(false);
  const [linterna, setLinterna] = useState<{ disponible: boolean; encendida: boolean }>({
    disponible: false,
    encendida: false,
  });
  const pistaRef = useRef<MediaStreamTrack | null>(null);
  const ultimaLectura = useRef(0);
  const onDetectadoRef = useRef(onDetectado);
  useEffect(() => {
    onDetectadoRef.current = onDetectado;
  });

  useEffect(() => {
    setLento(false);
    setLinterna({ disponible: false, encendida: false });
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

    // Sin pedir resolución, muchos celulares y laptops entregan 640×480: poco para un QR de factura.
    const pedir = (video: MediaTrackConstraints) => navigator.mediaDevices.getUserMedia({ video, audio: false });
    pedir({ facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } })
      .catch((err) => (err?.name === "OverconstrainedError" ? pedir({ facingMode: "environment" }) : Promise.reject(err)))
      .then(async (s) => {
        if (detenido) {
          s.getTracks().forEach((t) => t.stop());
          return;
        }
        stream = s;
        const pista = s.getVideoTracks()[0] ?? null;
        pistaRef.current = pista;
        const capacidades = (pista?.getCapabilities?.() ?? {}) as MediaTrackCapabilities & {
          torch?: boolean;
          focusMode?: string[];
        };
        if (capacidades.focusMode?.includes("continuous")) {
          pista?.applyConstraints({ advanced: [{ focusMode: "continuous" } as MediaTrackConstraintSet] }).catch(() => {});
        }
        setLinterna({ disponible: !!capacidades.torch, encendida: false });
        if (videoRef.current) {
          videoRef.current.srcObject = s;
          videoRef.current.play().catch(() => {});
        }
        setEstado("activa");
        ultimaLectura.current = Date.now();

        const Nativo = (window as unknown as { BarcodeDetector?: new (opts: { formats: string[] }) => DetectorNativo })
          .BarcodeDetector;
        let nativo: DetectorNativo | null = null;
        try {
          nativo = Nativo ? new Nativo({ formats: ["qr_code"] }) : null;
        } catch {
          nativo = null; // existe pero no soporta QR en este equipo
        }
        // jsqr se descarga solo cuando hace falta.
        const jsQR = nativo ? null : (await import("jsqr")).default;
        if (detenido) return;

        const lienzo = document.createElement("canvas");
        const ctx = lienzo.getContext("2d", { willReadFrequently: true });
        let turno = 0;

        const leer = async (): Promise<string | null> => {
          const video = videoRef.current;
          if (!video || video.readyState < 2 || !video.videoWidth) return null;
          if (nativo) return (await nativo.detect(video))[0]?.rawValue ?? null;
          if (!ctx || !jsQR) return null;
          const recorte = RECORTES_JSQR[turno++ % RECORTES_JSQR.length];
          return leerRecorte(jsQR, ctx, lienzo, video, video.videoWidth, video.videoHeight, recorte);
        };

        const ciclo = async () => {
          if (detenido) return;
          try {
            const valor = await leer();
            // Seguimos escaneando: si el código resulta inválido, el caller vuelve a poner
            // su bandera de "ya detectado" en false y debe poder reintentar.
            if (valor) {
              ultimaLectura.current = Date.now();
              setLento(false);
              onDetectadoRef.current(valor);
            } else if (Date.now() - ultimaLectura.current > AVISO_LENTO_MS) {
              setLento(true);
            }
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
      pistaRef.current = null;
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, [activo, intento]);

  const alternarLinterna = () => {
    const pista = pistaRef.current;
    if (!pista) return;
    const encender = !linterna.encendida;
    pista
      .applyConstraints({ advanced: [{ torch: encender } as MediaTrackConstraintSet] })
      .then(() => setLinterna({ disponible: true, encendida: encender }))
      .catch(() => setLinterna({ disponible: false, encendida: false }));
  };

  return {
    videoRef,
    estado,
    lento,
    linterna,
    alternarLinterna,
    reintentar: () => setIntento((n) => n + 1),
  };
}
