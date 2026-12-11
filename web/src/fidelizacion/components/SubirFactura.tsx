// El cliente sube sus facturas desde la tarjeta (llega con el QR del tótem). Recepción las revisa con la foto:
// hasta entonces no suman. Si la foto trae el QR de Impuestos, el NIT y el número se llenan solos.
import { useCallback, useEffect, useRef, useState } from "react";
import { misFacturas, retirarFactura, subirFactura, SorteoApiError, type FacturaEnviada } from "../api";
import { leerQrDeFoto } from "../negocio/facturaQr";
import { prepararFotoTicket, TIPOS_FOTO } from "../negocio/fotoTicket";
import { formatearBs } from "../formato";
import { Alerta, botonClase } from "./Marco";
import { CampoCuf } from "./CampoCuf";

const campo =
  "h-12 w-full rounded-lg border border-outline-variant bg-surface-container-lowest px-3 font-body-md text-body-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";
const etiqueta = "flex flex-col gap-1 font-label-md text-label-md text-on-surface";

const ESTADO: Record<FacturaEnviada["estado"], { texto: string; clase: string }> = {
  PENDIENTE: { texto: "Por revisar", clase: "bg-secondary-container text-on-secondary-container" },
  APROBADA: { texto: "Aprobada", clase: "bg-tertiary-fixed text-on-tertiary-fixed" },
  RECHAZADA: { texto: "No aceptada", clase: "bg-error-container text-on-error-container" },
};

// Identifica el envío (el servidor no lo registra dos veces). randomUUID no existe en http:// (LAN) ni en
// navegadores viejos: sin él se usa getRandomValues; el servidor acepta el UUID en 32 caracteres hex.
function nuevaClave(): string {
  const c = globalThis.crypto as Crypto | undefined;
  if (c?.randomUUID) return c.randomUUID();
  const bytes = c?.getRandomValues
    ? c.getRandomValues(new Uint8Array(16))
    : Uint8Array.from({ length: 16 }, () => Math.floor(Math.random() * 256));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

export function SubirFactura({ montoMinimo }: { montoMinimo?: string | null }) {
  const [abierto, setAbierto] = useState(() => window.location.hash === "#subir-factura");
  const [foto, setFoto] = useState<File | null>(null);
  const [fotoUrl, setFotoUrl] = useState<string | null>(null);
  const [nit, setNit] = useState("");
  const [numero, setNumero] = useState("");
  const [cuf, setCuf] = useState("");
  const [monto, setMonto] = useState("");
  const [fecha, setFecha] = useState("");
  const [aviso, setAviso] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preparando, setPreparando] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [lista, setLista] = useState<FacturaEnviada[]>([]);
  const clave = useRef(nuevaClave());

  const cargar = useCallback(() => {
    misFacturas()
      .then((r) => setLista(r.results))
      .catch(() => undefined); // la lista es informativa: sin ella se puede seguir subiendo
  }, []);
  useEffect(cargar, [cargar]);
  useEffect(() => () => {
    if (fotoUrl) URL.revokeObjectURL(fotoUrl);
  }, [fotoUrl]);

  async function elegirFoto(archivo: File | undefined) {
    setError(null);
    setAviso(null);
    if (!archivo) return;
    if (!TIPOS_FOTO.includes(archivo.type)) {
      setError("La foto debe ser JPG o PNG.");
      return;
    }
    setPreparando(true);
    try {
      const [lista, qr] = await Promise.all([prepararFotoTicket(archivo), leerQrDeFoto(archivo).catch(() => null)]);
      if ("error" in lista) {
        setError(lista.error);
        return;
      }
      setFoto(lista.archivo);
      setFotoUrl(URL.createObjectURL(lista.archivo));
      clave.current = nuevaClave();
      setCuf(qr?.cuf ?? "");
      if (qr) {
        setNit(qr.nit);
        setNumero(qr.numero);
        if (qr.monto) setMonto(qr.monto.replace(".", ","));
        if (qr.fecha) setFecha(qr.fecha);
        setAviso(qr.monto ? "Leímos la factura. Revisa que los datos coincidan." : "Leímos el QR de la factura. Escribe el monto total.");
      } else {
        setAviso("No encontramos el QR en la foto: escribe los datos mirando la factura.");
      }
    } finally {
      setPreparando(false);
    }
  }

  async function enviar(e: React.FormEvent) {
    e.preventDefault();
    if (!foto) {
      setError("Toma una foto de la factura.");
      return;
    }
    setError(null);
    setEnviando(true);
    try {
      await subirFactura({ nit, numero, cuf, monto, fecha, foto, clave: clave.current });
      setFoto(null);
      setFotoUrl(null);
      setNit("");
      setNumero("");
      setCuf("");
      setMonto("");
      setFecha("");
      clave.current = nuevaClave();
      setAviso("¡Listo! Recepción la revisará. Todavía no suma. Al aprobarla, tus tickets aparecerán en la tarjeta y se enviarán a tu correo verificado.");
      cargar();
    } catch (err) {
      // Con un corte de red se reintenta con la misma clave: no se sube dos veces.
      setError(err instanceof SorteoApiError ? err.message : "No se pudo enviar. Prueba de nuevo.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <section id="subir-factura" aria-label="Sube tus facturas" className="flex flex-col gap-3 rounded-2xl border border-outline-variant bg-surface-container-lowest p-5">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="font-headline-sm text-headline-sm text-on-surface">Sube tus facturas</h2>
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            Compraste en el Paseo{montoMinimo ? ` (desde Bs ${Number(montoMinimo).toLocaleString("es-BO")})` : ""}? Toma una foto de la factura.
          </p>
        </div>
        {!abierto && (
          <button type="button" onClick={() => setAbierto(true)} className="shrink-0 rounded-lg bg-primary px-4 py-2 font-label-md text-label-md text-on-primary">
            Subir
          </button>
        )}
      </div>

      {abierto && (
        <form noValidate onSubmit={enviar} className="flex flex-col gap-3">
          <label className={etiqueta}>
            Foto de la factura completa (que se lea y se vea el QR)
            <input
              type="file"
              accept="image/jpeg,image/png"
              capture="environment"
              className="peer sr-only"
              onChange={(e) => {
                void elegirFoto(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <span aria-hidden="true" className="flex h-12 cursor-pointer items-center justify-center gap-2 rounded-lg border-2 border-dashed border-outline-variant font-label-md text-label-md text-primary peer-focus-visible:ring-2 peer-focus-visible:ring-primary">
              <span className="material-symbols-outlined">photo_camera</span>
              {preparando ? "Leyendo la foto…" : foto ? "Tomar otra foto" : "Tomar foto de la factura"}
            </span>
          </label>
          {fotoUrl && <img src={fotoUrl} alt="Factura elegida" className="max-h-48 self-center rounded-lg object-contain" />}
          {aviso && <p role="status" className="font-body-sm text-body-sm text-secondary">{aviso}</p>}

          <label className={etiqueta}>
            NIT de la tienda (arriba, en la factura)
            <input className={campo} inputMode="numeric" autoComplete="off" maxLength={20} value={nit}
              onChange={(e) => setNit(e.target.value.replace(/\D/g, ""))} />
          </label>
          <label className={etiqueta}>
            Número de factura
            <input className={campo} autoComplete="off" maxLength={30} value={numero}
              onChange={(e) => setNumero(e.target.value)} />
          </label>
          <label className={etiqueta}>
            Fecha de la factura
            <input className={campo} type="date" max={new Date().toLocaleDateString("en-CA")} value={fecha}
              onChange={(e) => setFecha(e.target.value)} />
          </label>
          <CampoCuf valor={cuf} cambiar={setCuf} />
          <label className={etiqueta}>
            Monto total (Bs)
            <input className={campo} inputMode="decimal" autoComplete="off" placeholder="Ej.: 150,50" value={monto}
              onChange={(e) => setMonto(e.target.value)} />
          </label>
          {error && <Alerta>{error}</Alerta>}
          <button type="submit" disabled={enviando || preparando || !foto || nit.length < 5 || !numero.trim() || !monto.trim() || !fecha} className={botonClase}>
            {enviando ? "Enviando…" : "Enviar factura"}
          </button>
        </form>
      )}

      {lista.length > 0 && (
        <ul aria-label="Facturas que enviaste" className="flex flex-col gap-2">
          {lista.map((f) => (
            <li key={f.id} className="flex flex-col gap-1 rounded-lg bg-surface-container-low px-3 py-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-body-sm text-body-sm text-on-surface">
                  Factura {f.comprobante} · {formatearBs(f.monto)}
                </span>
                <span className={`rounded-full px-2 py-0.5 font-label-sm text-label-sm ${ESTADO[f.estado].clase}`}>
                  {ESTADO[f.estado].texto}
                </span>
              </div>
              {f.estado === "PENDIENTE" && (
                <button
                  type="button"
                  onClick={() => {
                    retirarFactura(f.id)
                      .then(cargar)
                      .catch((err) => setError(err instanceof SorteoApiError ? err.message : "No se pudo retirar."));
                  }}
                  className="self-start font-label-md text-label-md text-primary underline"
                >
                  Retirar (la subí mal)
                </button>
              )}
              {f.estado === "RECHAZADA" && f.motivo_rechazo && (
                <span className="font-body-sm text-body-sm text-on-surface-variant">Motivo: {f.motivo_rechazo}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
