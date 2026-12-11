import { useState, type FormEvent } from "react";
import { api, SorteoApiError } from "../api";
import type { DatoCupon } from "../tipos";
import { errorCedula, errorFechaNacimiento, fechaLocalHoy } from "../validacion";
import { Alerta, botonClase, inputClase, labelClase } from "./Marco";

// Tarjetas creadas antes de pedir la cédula y la fecha de nacimiento: su cupón dice «Sin registrar».
// El titular las completa una sola vez; si ya estaban y hay que corregirlas, lo hace recepción.
export function CompletarDatosCupon({ faltan, edadMinima = 0, alCompletar }: {
  faltan: DatoCupon[];
  edadMinima?: number;
  alCompletar: () => void;
}) {
  const [cedula, setCedula] = useState("");
  const [fecha, setFecha] = useState("");
  const [errores, setErrores] = useState<{ cedula?: string | null; fecha?: string | null }>({});
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  async function guardar(e: FormEvent) {
    e.preventDefault();
    if (enviando) return;
    const nuevos = { cedula: errorCedula(cedula), fecha: errorFechaNacimiento(fecha, edadMinima) };
    setErrores(nuevos);
    if (nuevos.cedula || nuevos.fecha) return;
    setEnviando(true);
    setError(null);
    try {
      await api.completarDatosCupon({ cedula: cedula.trim().toUpperCase(), fecha_nacimiento: fecha });
      alCompletar();
    } catch (err) {
      setError(err instanceof SorteoApiError ? err.message : "No se pudo guardar. Inténtalo de nuevo.");
    } finally {
      setEnviando(false);
    }
  }

  const texto = faltan.length === 2 ? "tu cédula y tu fecha de nacimiento" : faltan[0] === "cedula" ? "tu cédula" : "tu fecha de nacimiento";
  return (
    <section aria-label="Completa tus datos del cupón" className="rounded-2xl border border-primary/40 bg-primary/5 p-5">
      <h2 className="font-headline-sm text-headline-sm text-on-surface">Completa tus datos del cupón</h2>
      <p className="mt-1 font-body-sm text-body-sm text-on-surface-variant">
        Falta {texto}. Van impresos en tus cupones y sirven para comprobar que eres tú si ganas. Escríbelos como en tu
        documento: después solo se pueden corregir en recepción.
      </p>
      <form onSubmit={guardar} noValidate className="mt-4 flex flex-col gap-3">
        <label className={labelClase}>
          Cédula de identidad
          <input className={inputClase} value={cedula} onChange={(e) => setCedula(e.target.value)} maxLength={24}
            autoCapitalize="characters" aria-invalid={!!errores.cedula} />
          {errores.cedula && <span role="alert" className="font-body-sm text-body-sm text-error">{errores.cedula}</span>}
        </label>
        <label className={labelClase}>
          Fecha de nacimiento
          <input className={inputClase} type="date" value={fecha} onChange={(e) => setFecha(e.target.value)}
            max={fechaLocalHoy()} autoComplete="bday" aria-invalid={!!errores.fecha} />
          {errores.fecha && <span role="alert" className="font-body-sm text-body-sm text-error">{errores.fecha}</span>}
        </label>
        {error && <Alerta>{error}</Alerta>}
        <button type="submit" className={botonClase} disabled={enviando}>
          {enviando ? "Guardando…" : "Guardar mis datos"}
        </button>
      </form>
    </section>
  );
}
