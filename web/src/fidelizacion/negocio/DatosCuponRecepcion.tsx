import { useState, type FormEvent } from "react";
import { errorCedula, errorFechaNacimiento, fechaLocalHoy } from "../validacion";
import { guardarDatosCupon } from "./api";

const inputClase =
  "h-12 px-4 bg-surface-container-lowest rounded-lg font-body-md text-body-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";

// Recepción, con el cliente y su cédula delante: completa los datos que le faltan al cupón.
// Lo que se guarda queda auditado con el usuario de recepción.
export function DatosCuponRecepcion({ codigo, faltan, alGuardar }: {
  codigo: string;
  faltan: ("cedula" | "fecha_nacimiento")[];
  alGuardar: () => void;
}) {
  const [cedula, setCedula] = useState("");
  const [fecha, setFecha] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  async function guardar(e: FormEvent) {
    e.preventDefault();
    if (enviando) return;
    const problema = errorCedula(cedula) ?? errorFechaNacimiento(fecha);
    if (problema) {
      setError(problema);
      return;
    }
    setEnviando(true);
    setError(null);
    try {
      await guardarDatosCupon(codigo, cedula.trim().toUpperCase(), fecha);
      alGuardar();
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo guardar.");
    } finally {
      setEnviando(false);
    }
  }

  const falta = faltan.length === 2 ? "la cédula y la fecha de nacimiento" : faltan[0] === "cedula" ? "la cédula" : "la fecha de nacimiento";
  return (
    <form onSubmit={guardar} noValidate aria-label="Datos del cupón" className="flex flex-col gap-space-sm rounded-lg border border-tertiary/50 bg-tertiary-fixed/20 p-space-sm">
      <p className="font-label-md text-label-md text-on-surface">
        A su cupón le falta {falta}. Pídele su documento y cópialos tal cual.
      </p>
      <div className="flex flex-col gap-space-sm sm:flex-row">
        <input className={`${inputClase} flex-1`} placeholder="Cédula (con complemento)" aria-label="Cédula"
          value={cedula} onChange={(e) => setCedula(e.target.value)} maxLength={24} autoCapitalize="characters" />
        <input className={`${inputClase} flex-1`} type="date" aria-label="Fecha de nacimiento" max={fechaLocalHoy()}
          value={fecha} onChange={(e) => setFecha(e.target.value)} />
      </div>
      {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
      <button type="submit" disabled={enviando}
        className="h-11 rounded-lg bg-primary text-on-primary font-label-md text-label-md disabled:opacity-60">
        {enviando ? "Guardando…" : "Guardar datos del cupón"}
      </button>
    </form>
  );
}
