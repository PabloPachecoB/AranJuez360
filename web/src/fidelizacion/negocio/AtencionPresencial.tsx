import { useState, type FormEvent } from "react";
import { errorCedula, errorFechaNacimiento, fechaLocalHoy } from "../validacion";
import { altaPresencial, buscarPorCedula, type TarjetaPresencial } from "./api";
import { QrRegistroCliente } from "./QrRegistroCliente";

const inputClase =
  "h-12 px-4 bg-surface-container-lowest border border-outline-variant rounded-lg font-body-md text-body-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";
const labelClase = "flex flex-col gap-1.5 font-label-md text-label-md text-on-surface font-semibold";
const botonPrimario =
  "h-12 px-space-lg rounded-lg bg-primary text-on-primary font-label-md text-label-md disabled:opacity-60";
const pestanaClase = (activa: boolean) =>
  `flex-1 min-h-10 rounded-lg px-2 font-label-md text-label-md ${activa ? "bg-primary text-on-primary" : "bg-surface-container-lowest text-on-surface-variant"}`;

type Opcion = "carnet" | "registrar" | "celular";

/**
 * Recepción atiende en persona a quien no tiene su tarjeta a mano o no maneja el celular (personas mayores, sin
 * correo): la busca por el carnet o la crea con el carnet delante. Si el cliente sí usa celular, puede registrarse
 * solo con el QR. Al encontrar o crear la tarjeta sigue el registro de la factura como si se hubiera escaneado.
 */
export function AtencionPresencial({ alEncontrar }: { alEncontrar: (tarjeta: TarjetaPresencial) => void }) {
  const [opcion, setOpcion] = useState<Opcion>("carnet");
  return (
    <div className="flex flex-col gap-space-md rounded-xl bg-surface-container-low p-space-md">
      <div role="tablist" aria-label="Cliente sin tarjeta" className="flex gap-2">
        <button type="button" role="tab" aria-selected={opcion === "carnet"} onClick={() => setOpcion("carnet")}
          className={pestanaClase(opcion === "carnet")}>Buscar por carnet</button>
        <button type="button" role="tab" aria-selected={opcion === "registrar"} onClick={() => setOpcion("registrar")}
          className={pestanaClase(opcion === "registrar")}>Registrar aquí</button>
        <button type="button" role="tab" aria-selected={opcion === "celular"} onClick={() => setOpcion("celular")}
          className={pestanaClase(opcion === "celular")}>Con su celular</button>
      </div>
      {opcion === "carnet" && <BuscarPorCarnet alEncontrar={alEncontrar} />}
      {opcion === "registrar" && <RegistrarEnMostrador alEncontrar={alEncontrar} />}
      {opcion === "celular" && (
        <>
          <QrRegistroCliente />
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            Cuando el cliente ya tenga su tarjeta, escanea su QR y registra la compra como siempre: esta compra
            también le suma.
          </p>
        </>
      )}
    </div>
  );
}

function BuscarPorCarnet({ alEncontrar }: { alEncontrar: (tarjeta: TarjetaPresencial) => void }) {
  const [cedula, setCedula] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [buscando, setBuscando] = useState(false);

  async function buscar(e: FormEvent) {
    e.preventDefault();
    if (buscando) return;
    const problema = errorCedula(cedula);
    if (problema) {
      setError(problema);
      return;
    }
    setBuscando(true);
    setError(null);
    try {
      alEncontrar(await buscarPorCedula(cedula.trim().toUpperCase()));
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo buscar.");
    } finally {
      setBuscando(false);
    }
  }

  return (
    <form onSubmit={buscar} noValidate aria-label="Buscar tarjeta por carnet" className="flex flex-col gap-space-sm">
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        ¿Olvidó su tarjeta? Pídele el carnet y escribe el número tal cual (con el complemento si tiene).
      </p>
      <label className={labelClase}>
        Cédula de identidad
        <input className={inputClase} value={cedula} onChange={(e) => setCedula(e.target.value)} maxLength={24}
          autoCapitalize="characters" placeholder="Ej.: 1234567 o 1234567-1B" />
      </label>
      {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
      <button type="submit" disabled={buscando} className={botonPrimario}>
        {buscando ? "Buscando…" : "Buscar tarjeta"}
      </button>
    </form>
  );
}

function RegistrarEnMostrador({ alEncontrar }: { alEncontrar: (tarjeta: TarjetaPresencial) => void }) {
  const [nombres, setNombres] = useState("");
  const [apellidos, setApellidos] = useState("");
  const [cedula, setCedula] = useState("");
  const [fecha, setFecha] = useState("");
  const [explico, setExplico] = useState(false);
  const [firmo, setFirmo] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  async function registrar(e: FormEvent) {
    e.preventDefault();
    if (enviando) return;
    const problema =
      (nombres.trim().length < 2 ? "Escribe los nombres como están en el carnet." : null) ??
      (apellidos.trim().length < 2 ? "Escribe los apellidos como están en el carnet." : null) ??
      errorCedula(cedula) ??
      errorFechaNacimiento(fecha) ??
      (!explico ? "Explícale los términos del sorteo y marca que los aceptó." : null) ??
      (!firmo ? "El cliente debe firmar el papel de los términos." : null);
    if (problema) {
      setError(problema);
      return;
    }
    setEnviando(true);
    setError(null);
    try {
      alEncontrar(await altaPresencial({
        nombres, apellidos, cedula: cedula.trim().toUpperCase(), fechaNacimiento: fecha,
        explicoTerminos: explico, firmoTerminos: firmo,
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo registrar.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <form onSubmit={registrar} noValidate aria-label="Registrar cliente en el mostrador" className="flex flex-col gap-space-sm">
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        Para quien no tiene correo o no maneja el celular. Copia los datos de su carnet: no hace falta correo ni
        código. Si el carnet ya tiene tarjeta, se usa esa.
      </p>
      <label className={labelClase}>
        Nombres
        <input className={inputClase} value={nombres} onChange={(e) => setNombres(e.target.value)} maxLength={80}
          autoComplete="off" />
      </label>
      <label className={labelClase}>
        Apellidos
        <input className={inputClase} value={apellidos} onChange={(e) => setApellidos(e.target.value)} maxLength={80}
          autoComplete="off" />
      </label>
      <label className={labelClase}>
        Cédula de identidad
        <input className={inputClase} value={cedula} onChange={(e) => setCedula(e.target.value)} maxLength={24}
          autoCapitalize="characters" placeholder="Ej.: 1234567 o 1234567-1B" />
      </label>
      <label className={labelClase}>
        Fecha de nacimiento
        <input className={inputClase} type="date" max={fechaLocalHoy()} value={fecha}
          onChange={(e) => setFecha(e.target.value)} />
      </label>
      <label className="flex items-start gap-2 font-body-sm text-body-sm text-on-surface">
        <input type="checkbox" className="mt-0.5 h-5 w-5 shrink-0" checked={explico}
          onChange={(e) => setExplico(e.target.checked)} />
        <span>Le expliqué los términos del sorteo y el uso de sus datos, y los aceptó.</span>
      </label>
      <label className="flex items-start gap-2 font-body-sm text-body-sm text-on-surface">
        <input type="checkbox" className="mt-0.5 h-5 w-5 shrink-0" checked={firmo}
          onChange={(e) => setFirmo(e.target.checked)} />
        <span>Firmó el papel de los términos (guárdalo en recepción).</span>
      </label>
      {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
      <button type="submit" disabled={enviando} className={botonPrimario}>
        {enviando ? "Registrando…" : "Registrar y seguir con la factura"}
      </button>
    </form>
  );
}
