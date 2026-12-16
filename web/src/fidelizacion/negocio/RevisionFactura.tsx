// Lo que recepción revisa en cada factura antes de aprobarla. El QR no trae al comprador ni dónde se compró:
// lo comprueba una persona mirando la factura. Si algo no coincide, recepción aplica su política y se lo
// explica al cliente; el sistema no decide por ella, pero no deja aprobar sin marcar fecha y tienda. El apellido
// es opcional (decisión del Paseo, 2026-12-15): se muestra como recordatorio y no frena la aprobación.
import { useEffect, useState } from "react";
import { ubicacionFactura, type UbicacionFactura } from "./api";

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
    opcional: true,
    texto: apellidos
      ? `Apellido (opcional): la factura está a nombre de alguien con apellido «${apellidos}».`
      : "Apellido (opcional): el de la factura coincide con el del cliente.",
  },
];

/** Tres casillas; avisa con `cambiar(true)` cuando están marcadas las obligatorias (fecha y tienda). */
export function RevisionFactura({ fecha, apellidos, nit, cuf, numero, cambiar }: {
  fecha: string;
  apellidos?: string;
  /** Para ver si la factura es de una tienda del Paseo (NIT y sucursal del CUF). */
  nit?: string;
  cuf?: string;
  numero?: string;
  cambiar: (lista: boolean) => void;
}) {
  const [marcadas, setMarcadas] = useState<Record<string, boolean>>({});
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
  const puntos = PUNTOS(fecha, apellidos);
  const todas = puntos.every((p) => ("opcional" in p && p.opcional) || marcadas[p.id]);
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
