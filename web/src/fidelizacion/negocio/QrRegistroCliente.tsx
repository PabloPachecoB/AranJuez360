import { QRCodeSVG } from "qrcode.react";

/** Página pública donde el cliente crea su tarjeta del sorteo. VITE_URL_PUBLICA (opcional) fija el dominio real;
 *  si no, se usa la dirección con la que se abrió el panel. El QR no lleva datos del negocio ni del cliente. */
function urlRegistroTarjeta() {
  const base = (import.meta.env.VITE_URL_PUBLICA as string | undefined) || window.location.origin;
  return `${base.replace(/\/$/, "")}/tarjeta`;
}

const SOLO_ESTE_EQUIPO = /^(localhost|127\.0\.0\.1|\[::1\])$/;

export function QrRegistroCliente({ tamano = 220 }: { tamano?: number }) {
  const url = urlRegistroTarjeta();
  const local = SOLO_ESTE_EQUIPO.test(new URL(url).hostname);
  return (
    <div className="flex flex-col items-center gap-space-sm text-center">
      <div className="rounded-xl bg-white p-4">
        <QRCodeSVG value={url} size={tamano} level="M" title="Crea tu tarjeta del Sorteo Paseo" />
      </div>
      <p className="font-headline-sm text-headline-sm text-on-surface">Escanea con tu celular</p>
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        Crea tu tarjeta en 1 minuto, guárdala en tu Google Wallet o Apple Wallet y muéstrala en caja.
      </p>
      <p className="font-label-sm text-label-sm text-on-surface-variant break-all">{url}</p>
      {local && (
        <p role="note" className="print:hidden font-body-sm text-body-sm text-error">
          Este panel está abierto como «{new URL(url).hostname}»: un celular no puede abrir esa dirección. Abre el panel
          con la dirección de la red (por ejemplo http://192.168.0.6:3000) para que el QR sirva.
        </p>
      )}
    </div>
  );
}
