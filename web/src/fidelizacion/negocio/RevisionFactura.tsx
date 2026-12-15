// Lo que recepción revisa en cada factura antes de aprobarla. El QR no trae al comprador ni dónde se compró:
// lo comprueba una persona mirando la factura. Si algo no coincide, recepción aplica su política y se lo
// explica al cliente; el sistema no decide por ella, pero no deja aprobar sin marcar la revisión.
import { useEffect, useState } from "react";

const PUNTOS = (fecha: string, apellidos?: string) => [
  {
    id: "fecha",
    texto: `Fecha: ${fecha ? fecha.split("-").reverse().join("/") : "la de la factura"}, dentro de la campaña.`,
  },
  {
    id: "tienda",
    texto: "Tienda: la emitió un local del Paseo Aranjuez (nombre y dirección impresos en la factura).",
  },
  {
    id: "apellido",
    texto: apellidos
      ? `Apellido: la factura está a nombre de alguien con apellido «${apellidos}» (no «S/N», 0 ni 99001).`
      : "Apellido: el de la factura coincide con el del cliente (no «S/N», 0 ni 99001).",
  },
];

/** Tres casillas; avisa con `cambiar(true)` cuando están todas marcadas. */
export function RevisionFactura({ fecha, apellidos, cambiar }: {
  fecha: string;
  apellidos?: string;
  cambiar: (lista: boolean) => void;
}) {
  const [marcadas, setMarcadas] = useState<Record<string, boolean>>({});
  const puntos = PUNTOS(fecha, apellidos);
  const todas = puntos.every((p) => marcadas[p.id]);
  useEffect(() => cambiar(todas), [todas, cambiar]);

  return (
    <fieldset className="flex flex-col gap-2 rounded-lg border border-outline-variant p-space-sm">
      <legend className="px-1 font-label-md text-label-md text-on-surface font-semibold">Revisa la factura</legend>
      {puntos.map((p) => (
        <label key={p.id} className="flex items-start gap-2 font-body-sm text-body-sm text-on-surface">
          <input
            type="checkbox"
            className="mt-0.5 h-5 w-5 shrink-0"
            checked={!!marcadas[p.id]}
            onChange={(e) => setMarcadas((m) => ({ ...m, [p.id]: e.target.checked }))}
          />
          <span>{p.texto}</span>
        </label>
      ))}
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        Si algo no coincide, aplica la política de recepción y explícale al cliente.
      </p>
    </fieldset>
  );
}
