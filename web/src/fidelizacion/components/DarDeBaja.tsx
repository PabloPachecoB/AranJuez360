import { useState, type FormEvent } from "react";
import { api, SorteoApiError } from "../api";
import { Alerta, inputClase, labelClase } from "./Marco";

const FRASE = "DAR DE BAJA";

// Al fondo de «Mi tarjeta», cerrado por defecto: dar de baja borra los datos y no se puede deshacer.
export function DarDeBaja({ alTerminar }: { alTerminar: () => void }) {
  const [frase, setFrase] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function confirmar(e: FormEvent) {
    e.preventDefault();
    setEnviando(true);
    setError(null);
    try {
      await api.darDeBaja(frase);
      alTerminar();
    } catch (err) {
      setError(err instanceof SorteoApiError ? err.message : "No se pudo dar de baja. Inténtalo de nuevo.");
      setEnviando(false);
    }
  }

  return (
    <details className="rounded-xl border border-outline-variant/60 px-4 py-3">
      <summary className="cursor-pointer font-label-md text-label-md text-on-surface-variant">Dar de baja mi tarjeta</summary>
      <form onSubmit={confirmar} className="mt-3 flex flex-col gap-3" aria-label="Dar de baja mi tarjeta">
        <p className="font-body-sm text-body-sm text-on-surface-variant">
          Se borran tu nombre, correo y celular, tu código deja de funcionar y la tarjeta de tu Wallet queda
          anulada. <strong>Pierdes tus puntos y tu participación en el sorteo.</strong> Tus compras quedan registradas
          sin tus datos. Esto no se puede deshacer; si quieres volver, puedes crear una tarjeta nueva.
        </p>
        <label className={labelClase}>
          Escribe {FRASE} para confirmar
          <input className={inputClase} value={frase} onChange={(e) => setFrase(e.target.value)} autoComplete="off" />
        </label>
        {error && <Alerta>{error}</Alerta>}
        <button
          type="submit"
          disabled={enviando || frase.trim().toUpperCase() !== FRASE}
          className="h-12 w-full rounded-lg bg-error px-4 font-label-md text-label-md font-semibold text-on-error disabled:opacity-50"
        >
          {enviando ? "Dando de baja…" : "Dar de baja definitivamente"}
        </button>
      </form>
    </details>
  );
}
