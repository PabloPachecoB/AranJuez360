import { useEffect } from "react";
import { QRCodeSVG } from "qrcode.react";

/**
 * Lo que recepción imprime para quien no usa el celular: la tarjeta física (el mismo QR de su tarjeta digital) y los
 * tickets de cada factura. Se imprime desde el navegador, así sirve con cualquier impresora (de hojas o térmica).
 * Solo lleva el nombre reducido (como el pase de Wallet): nada de cédula, correo ni celular.
 */
export type ParaImprimir =
  | { tipo: "tarjeta"; codigo: string; nombre: string }
  | { tipo: "tickets"; nombre: string; tickets: string[]; total?: number; comprobante: string; monto: string; fecha: string };

/** Muestra el contenido solo al imprimir, abre el diálogo de impresión y avisa al terminar. */
export function ImpresionRecepcion({ que, alTerminar }: { que: ParaImprimir; alTerminar: () => void }) {
  useEffect(() => {
    window.addEventListener("afterprint", alTerminar);
    // Un ciclo de espera: el contenido ya está en la página cuando se abre el diálogo.
    const espera = window.setTimeout(() => window.print(), 50);
    return () => {
      window.clearTimeout(espera);
      window.removeEventListener("afterprint", alTerminar);
    };
  }, [que, alTerminar]);

  return (
    <div className="impresion-recepcion hidden print:block" aria-hidden="true">
      {que.tipo === "tarjeta" ? <TarjetaFisica codigo={que.codigo} nombre={que.nombre} /> : <TicketsImpresos {...que} />}
    </div>
  );
}

function TarjetaFisica({ codigo, nombre }: { codigo: string; nombre: string }) {
  return (
    <div style={{ width: "8.6cm", border: "1px dashed #555", borderRadius: 8, padding: "0.4cm", fontFamily: "Arial, sans-serif", color: "#000" }}>
      <p style={{ margin: 0, fontWeight: 800, fontSize: 14 }}>Sorteo Paseo Aranjuez</p>
      <p style={{ margin: "2px 0 8px", fontSize: 12 }}>Tarjeta de {nombre}</p>
      <div style={{ display: "flex", gap: "0.3cm", alignItems: "center" }}>
        <QRCodeSVG value={codigo} size={110} level="M" />
        <div style={{ fontSize: 11, lineHeight: 1.35 }}>
          <p style={{ margin: 0, fontFamily: "monospace", fontSize: 14, fontWeight: 700 }}>{codigo}</p>
          <p style={{ margin: "6px 0 0" }}>Muéstrala en recepción del Paseo junto con tu carnet cada vez que traigas una factura.</p>
          <p style={{ margin: "6px 0 0" }}>Si la pierdes, avisa en recepción.</p>
        </div>
      </div>
    </div>
  );
}

function TicketsImpresos({ nombre, tickets, total, comprobante, monto, fecha }: {
  nombre: string; tickets: string[]; total?: number; comprobante: string; monto: string; fecha: string;
}) {
  return (
    <div style={{ maxWidth: "8cm", fontFamily: "Arial, sans-serif", color: "#000", fontSize: 12, lineHeight: 1.4 }}>
      <p style={{ margin: 0, fontWeight: 800, fontSize: 14 }}>Sorteo Paseo Aranjuez</p>
      <p style={{ margin: "2px 0" }}>{nombre}</p>
      <p style={{ margin: "2px 0" }}>{fecha}</p>
      <p style={{ margin: "2px 0" }}>Factura {comprobante} · {monto}</p>
      <p style={{ margin: "8px 0 2px", fontWeight: 700 }}>
        {tickets.length === 1 ? "Tu ticket nuevo:" : `Tus ${tickets.length} tickets nuevos:`}
      </p>
      {tickets.map((t) => (
        <p key={t} style={{ margin: "2px 0", fontFamily: "monospace", fontSize: 16, fontWeight: 700 }}>{t}</p>
      ))}
      {total !== undefined && <p style={{ margin: "8px 0 0" }}>Tickets en total en este sorteo: {total}</p>}
      <p style={{ margin: "8px 0 0" }}>Guarda este papel. Tus tickets también quedan registrados en el sistema.</p>
    </div>
  );
}
