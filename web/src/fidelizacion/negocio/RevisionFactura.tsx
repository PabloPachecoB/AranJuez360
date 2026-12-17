// Lo que recepción revisa en cada factura antes de aprobarla. El QR no trae al comprador ni dónde se compró:
// lo comprueba una persona mirando la factura. Si algo no coincide, recepción aplica su política y se lo
// explica al cliente; el sistema no decide por ella, pero no deja aprobar sin marcar fecha, tienda y monto.
// El monto reemplazó a la casilla opcional del apellido: si el de la factura no coincide, la factura se rechaza.
import { useEffect, useState } from "react";
import { ubicacionFactura, type UbicacionFactura } from "./api";

const PUNTOS = (fecha: string, monto: string) => [
  {
    id: "fecha",
    texto: `Fecha: ${fecha ? fecha.split("-").reverse().join("/") : "la de la factura"}, dentro de la campaña.`,
  },
  {
    id: "tienda",
    texto: "Tienda: la emitió un local del Paseo Aranjuez (nombre y dirección impresos en la factura).",
  },
  {
    id: "monto",
    texto: `Monto: ${monto || "el escrito"}, igual al total impreso en la factura. Si no coincide, recházala.`,
  },
];

/** Tres casillas obligatorias (fecha, tienda y monto); avisa con `cambiar(true)` cuando están todas marcadas. */
export function RevisionFactura({ fecha, monto, nit, cuf, numero, cambiar }: {
  fecha: string;
  /** El monto que se acreditará, ya con «Bs» (p. ej. «Bs 56,00»). */
  monto: string;
  /** Para ver si la factura es de una tienda del Paseo (NIT y sucursal del CUF). */
  nit?: string;
  cuf?: string;
  numero?: string;
  cambiar: (lista: boolean) => void;
}) {
  // Cada casilla guarda lo que se confirmó al marcarla. La del monto guarda el monto: si después cambia, queda
  // desmarcada sola y hay que volver a compararlo con la factura.
  const [marcadas, setMarcadas] = useState<Record<string, string>>({});
  const [ubicacion, setUbicacion] = useState<UbicacionFactura | null>(null);
  useEffect(() => {
    if (!nit) return;
    let vigente = true;
    ubicacionFactura(nit, cuf ?? "", numero ?? "")
      .then((u) => vigente && setUbicacion(u))
      .catch(() => undefined); // es solo una ayuda: sin ella se revisa mirando la factura
    return () => {
      vigente = false;
    };
  }, [nit, cuf, numero]);
  const puntos = PUNTOS(fecha, monto);
  const valor = (id: string) => (id === "monto" ? monto : "si");
  const marcada = (id: string) => !!marcadas[id] && marcadas[id] === valor(id);
  const todas = puntos.every((p) => marcada(p.id));
  useEffect(() => cambiar(todas), [todas, cambiar]);

  return (
    <fieldset className="flex flex-col gap-2 rounded-lg border border-outline-variant p-space-sm">
      <legend className="px-1 font-label-md text-label-md text-on-surface font-semibold">Revisa la factura</legend>
      {ubicacion && ubicacion.estado !== "sin_lista" && ubicacion.texto && (
        <p
          role="note"
          aria-label="Tienda de la factura"
          className={`flex items-start gap-2 rounded-md px-2 py-1.5 font-body-sm text-body-sm ${
            ubicacion.estado === "paseo"
              ? "bg-tertiary-fixed text-on-tertiary-fixed"
              : "bg-error-container text-on-error-container"
          }`}
        >
          <span aria-hidden="true" className="material-symbols-outlined text-[18px]">
            {ubicacion.estado === "paseo" ? "check_circle" : "warning"}
          </span>
          {ubicacion.texto}
        </p>
      )}
      {puntos.map((p) => (
        <label key={p.id} className="flex items-start gap-2 font-body-sm text-body-sm text-on-surface">
          <input
            type="checkbox"
            className="mt-0.5 h-5 w-5 shrink-0"
            checked={marcada(p.id)}
            onChange={(e) => setMarcadas((m) => ({ ...m, [p.id]: e.target.checked ? valor(p.id) : "" }))}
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
