import { QRCodeCanvas } from "qrcode.react";
import { useRef, useState } from "react";

interface Props {
  codigo: string;
}

const AZUL_PASEO = "#0B1F3A";
const ANCHO = 1080;
const ALTO = 1350;

/** Dibuja la tarjeta (QR + código) en una imagen. Sin nombre ni datos personales: solo lo que se muestra en caja. */
function dibujar(qr: HTMLCanvasElement, codigo: string): HTMLCanvasElement {
  const lienzo = document.createElement("canvas");
  lienzo.width = ANCHO;
  lienzo.height = ALTO;
  const ctx = lienzo.getContext("2d")!;
  ctx.fillStyle = AZUL_PASEO;
  ctx.fillRect(0, 0, ANCHO, ALTO);
  ctx.fillStyle = "#ffffff";
  ctx.textAlign = "center";
  ctx.font = "800 64px system-ui, sans-serif";
  ctx.fillText("Paseo Aranjuez 360", ANCHO / 2, 140);
  ctx.font = "500 40px system-ui, sans-serif";
  ctx.fillText("Mi tarjeta del sorteo", ANCHO / 2, 205);
  // Recuadro blanco con el QR: margen claro alrededor para que la cámara lo lea bien.
  ctx.beginPath();
  ctx.roundRect(160, 270, 760, 760, 40);
  ctx.fill();
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(qr, 200, 310, 680, 680);
  ctx.fillStyle = "#ffffff";
  ctx.font = "800 72px system-ui, sans-serif";
  ctx.fillText(codigo, ANCHO / 2, 1130);
  ctx.font = "500 36px system-ui, sans-serif";
  ctx.fillText("Muéstrala en recepción con tu factura", ANCHO / 2, 1210);
  return lienzo;
}

/**
 * Botón para quien no tiene Wallet (iPhone mientras no esté Apple Wallet, Huawei sin Google): guarda la
 * tarjeta como imagen. En iPhone abre «Compartir» (con «Guardar imagen»); donde no se puede, la descarga.
 */
export function GuardarTarjetaImagen({ codigo }: Props) {
  const qrRef = useRef<HTMLCanvasElement | null>(null);
  const [aviso, setAviso] = useState<{ texto: string; error: boolean } | null>(null);
  const [ocupado, setOcupado] = useState(false);

  async function guardar() {
    if (!qrRef.current || ocupado) return;
    setOcupado(true);
    setAviso(null);
    try {
      const lienzo = dibujar(qrRef.current, codigo);
      const blob = await new Promise<Blob | null>((ok) => lienzo.toBlob(ok, "image/png"));
      if (!blob) throw new Error("sin imagen");
      const archivo = new File([blob], `tarjeta-paseo-${codigo}.png`, { type: "image/png" });
      if (navigator.canShare?.({ files: [archivo] })) {
        try {
          await navigator.share({ files: [archivo], title: "Mi tarjeta Paseo Aranjuez 360" });
          setAviso({ texto: "Listo. Si elegiste «Guardar imagen», está en tus fotos.", error: false });
          return;
        } catch (err) {
          if ((err as Error)?.name === "AbortError") return; // la persona cerró el menú
          // si compartir falla, se intenta descargar
        }
      }
      const url = URL.createObjectURL(blob);
      const enlace = document.createElement("a");
      enlace.href = url;
      enlace.download = archivo.name;
      document.body.appendChild(enlace);
      enlace.click();
      enlace.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
      setAviso({ texto: "Listo: la imagen se descargó. Búscala en tu galería o en Descargas.", error: false });
    } catch {
      setAviso({ texto: "No se pudo guardar la imagen. Saca una captura de pantalla de tu QR.", error: true });
    } finally {
      setOcupado(false);
    }
  }

  return (
    <div className="flex flex-col gap-2">
      {/* QR en alta resolución para la imagen; no se muestra. */}
      <QRCodeCanvas ref={qrRef} value={codigo} size={680} level="M" marginSize={0} className="hidden" aria-hidden="true" />
      <button
        type="button"
        onClick={guardar}
        disabled={ocupado}
        className="flex h-12 items-center justify-center gap-2 rounded-lg border-2 border-primary px-4 font-label-md text-label-md font-semibold text-primary transition-opacity hover:opacity-90 disabled:opacity-60"
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          download
        </span>
        {ocupado ? "Preparando…" : "Guardar mi tarjeta en el celular (iPhone, Huawei y otros)"}
      </button>
      {aviso && (
        <p role={aviso.error ? "alert" : "status"}
          className={aviso.error ? "text-center text-error" : "text-center text-on-surface-variant"}>
          {aviso.texto}
        </p>
      )}
    </div>
  );
}
