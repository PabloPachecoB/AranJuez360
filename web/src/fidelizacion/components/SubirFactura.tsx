// El cliente sube sus facturas desde la tarjeta (llega con el QR del tótem). Recepción las revisa con la foto:
// hasta entonces no suman. Acepta fotos y el PDF de la factura electrónica, varias a la vez: cada una se lee
// (QR y, en los PDF, también el monto) y queda como borrador para revisar antes de enviarla.
import { useCallback, useEffect, useRef, useState } from "react";
import { misFacturas, retirarFactura, subirFactura, SorteoApiError, type FacturaEnviada } from "../api";
import { ACEPTA_FACTURA, avisoLectura, leerArchivoFactura } from "../negocio/facturaArchivo";
import { formatearBs } from "../formato";
import { Alerta, botonClase } from "./Marco";
import { CampoCuf } from "./CampoCuf";
import { nuevaClave } from "../clave";

const campo =
  "h-12 w-full rounded-lg border border-outline-variant bg-surface-container-lowest px-3 font-body-md text-body-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";
const etiqueta = "flex flex-col gap-1 font-label-md text-label-md text-on-surface";
const selector =
  "flex min-h-12 cursor-pointer items-center justify-center gap-2 rounded-lg border-2 border-dashed border-outline-variant px-3 text-center font-label-md text-label-md text-primary peer-focus-visible:ring-2 peer-focus-visible:ring-primary";

const ESTADO: Record<FacturaEnviada["estado"], { texto: string; clase: string }> = {
  PENDIENTE: { texto: "Por revisar", clase: "bg-secondary-container text-on-secondary-container" },
  APROBADA: { texto: "Aprobada", clase: "bg-tertiary-fixed text-on-tertiary-fixed" },
  RECHAZADA: { texto: "No aceptada", clase: "bg-error-container text-on-error-container" },
};

/** Una factura elegida y leída, todavía sin enviar. */
interface Borrador {
  id: string;
  nombre: string;
  foto: File;
  fotoUrl: string;
  nit: string;
  numero: string;
  cuf: string;
  monto: string;
  fecha: string;
  aviso: string;
  error: string | null;
  enviando: boolean;
  /** La misma clave en cada reintento: un corte de red no la sube dos veces. */
  clave: string;
}

const completo = (b: Borrador) => b.nit.length >= 5 && !!b.numero.trim() && !!b.monto.trim() && !!b.fecha;

export function SubirFactura({ montoMinimo }: { montoMinimo?: string | null }) {
  const [abierto, setAbierto] = useState(() => window.location.hash === "#subir-factura");
  const [borradores, setBorradores] = useState<Borrador[]>([]);
  const [leyendo, setLeyendo] = useState(0);
  // «Enviar las N facturas»: mientras dura, no se editan los borradores (se envía lo que se ve).
  const [enviandoLote, setEnviandoLote] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [lista, setLista] = useState<FacturaEnviada[]>([]);
  const urls = useRef(new Set<string>());

  const cargar = useCallback(() => {
    misFacturas()
      .then((r) => setLista(r.results))
      .catch(() => undefined); // la lista es informativa: sin ella se puede seguir subiendo
  }, []);
  useEffect(cargar, [cargar]);
  useEffect(() => () => urls.current.forEach((u) => URL.revokeObjectURL(u)), []);

  const cambiar = (id: string, cambios: Partial<Borrador>) =>
    setBorradores((bs) => bs.map((b) => (b.id === id ? { ...b, ...cambios } : b)));

  function quitar(id: string) {
    setBorradores((bs) => {
      const b = bs.find((x) => x.id === id);
      if (b) {
        URL.revokeObjectURL(b.fotoUrl);
        urls.current.delete(b.fotoUrl);
      }
      return bs.filter((x) => x.id !== id);
    });
  }

  async function elegir(archivos: FileList | null) {
    setError(null);
    setAviso(null);
    const elegidos = Array.from(archivos ?? []);
    if (!elegidos.length) return;
    setLeyendo((n) => n + elegidos.length);
    const fallas: string[] = [];
    // Una por una: leer un PDF o buscar el QR usa memoria y en celulares sencillos conviene no hacerlo en paralelo.
    for (const archivo of elegidos) {
      try {
        const leida = await leerArchivoFactura(archivo);
        if ("error" in leida) {
          fallas.push(`${archivo.name}: ${leida.error}`);
          continue;
        }
        const fotoUrl = URL.createObjectURL(leida.imagen);
        urls.current.add(fotoUrl);
        const monto = leida.qr?.monto?.replace(".", ",") ?? leida.monto ?? "";
        setBorradores((bs) => [...bs, {
          id: nuevaClave(),
          nombre: archivo.name,
          foto: leida.imagen,
          fotoUrl,
          nit: leida.qr?.nit ?? "",
          numero: leida.qr?.numero ?? "",
          cuf: leida.qr?.cuf ?? "",
          monto,
          fecha: leida.qr?.fecha ?? leida.fecha ?? "",
          aviso: avisoLectura(leida),
          error: null,
          enviando: false,
          clave: nuevaClave(),
        }]);
      } catch {
        fallas.push(`${archivo.name}: no pudimos leerlo. Prueba de nuevo o con una foto.`);
      } finally {
        setLeyendo((n) => n - 1);
      }
    }
    if (fallas.length) setError(fallas.join(" "));
  }

  /** Envía un borrador. Devuelve si salió bien (y lo quita de la lista). */
  async function enviarUno(b: Borrador): Promise<boolean> {
    cambiar(b.id, { enviando: true, error: null });
    try {
      await subirFactura({ nit: b.nit, numero: b.numero, cuf: b.cuf, monto: b.monto, fecha: b.fecha, foto: b.foto, clave: b.clave });
      quitar(b.id);
      return true;
    } catch (err) {
      cambiar(b.id, { enviando: false, error: err instanceof SorteoApiError ? err.message : "No se pudo enviar. Prueba de nuevo." });
      return false;
    }
  }

  async function enviar(ids: string[]) {
    setError(null);
    setAviso(null);
    let enviadas = 0;
    // Lo que se ve ahora es lo que se envía: los campos quedan bloqueados hasta terminar.
    const aEnviar = ids.map((id) => borradores.find((x) => x.id === id)).filter((b): b is Borrador => !!b && completo(b) && !b.enviando);
    setEnviandoLote(ids.length > 1);
    try {
      for (const b of aEnviar) {
        if (await enviarUno(b)) enviadas += 1;
      }
    } finally {
      setEnviandoLote(false);
    }
    if (enviadas) {
      setAviso(`¡Listo! ${enviadas === 1 ? "Recepción la revisará" : `Enviaste ${enviadas} facturas. Recepción las revisará`}. `
        + "Todavía no suma. Al aprobarla, tus tickets aparecerán en la tarjeta y se enviarán a tu correo verificado.");
      cargar();
    }
  }

  const listos = borradores.filter((b) => completo(b) && !b.enviando);
  const ocupado = leyendo > 0 || enviandoLote || borradores.some((b) => b.enviando);

  return (
    <section id="subir-factura" aria-label="Sube tus facturas" className="flex flex-col gap-3 rounded-2xl border border-outline-variant bg-surface-container-lowest p-5">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="font-headline-sm text-headline-sm text-on-surface">Sube tus facturas</h2>
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            Compraste en el Paseo{montoMinimo ? ` (desde Bs ${Number(montoMinimo).toLocaleString("es-BO")})` : ""}? Toma una foto de la
            factura o sube el PDF que te llegó al correo. Puedes subir varias.
          </p>
        </div>
        {!abierto && (
          <button type="button" onClick={() => setAbierto(true)} className="shrink-0 rounded-lg bg-primary px-4 py-2 font-label-md text-label-md text-on-primary">
            Subir
          </button>
        )}
      </div>

      {abierto && (
        <div className="flex flex-col gap-3">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <label className={etiqueta}>
              <span className="sr-only">Foto de la factura completa (que se lea y se vea el QR)</span>
              <input type="file" accept="image/jpeg,image/png" capture="environment" className="peer sr-only"
                onChange={(e) => {
                  void elegir(e.target.files);
                  e.target.value = "";
                }} />
              <span aria-hidden="true" className={selector}>
                <span className="material-symbols-outlined">photo_camera</span>
                {borradores.length ? "Tomar foto de otra factura" : "Tomar foto de la factura"}
              </span>
            </label>
            <label className={etiqueta}>
              <span className="sr-only">Elegir fotos o PDF de facturas (puedes elegir varias)</span>
              <input type="file" accept={ACEPTA_FACTURA} multiple className="peer sr-only"
                onChange={(e) => {
                  void elegir(e.target.files);
                  e.target.value = "";
                }} />
              <span aria-hidden="true" className={selector}>
                <span className="material-symbols-outlined">upload_file</span>
                Elegir fotos o PDF (varias)
              </span>
            </label>
          </div>
          {leyendo > 0 && (
            <p role="status" className="font-body-sm text-body-sm text-secondary">
              Leyendo {leyendo === 1 ? "la factura" : `${leyendo} facturas`}…
            </p>
          )}

          {borradores.map((b, i) => (
            <form
              key={b.id}
              noValidate
              aria-label={borradores.length > 1 ? `Factura ${i + 1} de ${borradores.length}` : "Factura por enviar"}
              onSubmit={(e) => {
                e.preventDefault();
                void enviar([b.id]);
              }}
              className="flex flex-col gap-3 rounded-xl border border-outline-variant p-3"
            >
              <fieldset disabled={b.enviando || enviandoLote} className="flex min-w-0 flex-col gap-3">
              <div className="flex items-start gap-3">
                <img src={b.fotoUrl} alt="Factura elegida" className="h-24 w-20 shrink-0 rounded-md bg-white object-contain" />
                <div className="min-w-0 flex-1">
                  <p className="truncate font-label-md text-label-md text-on-surface">
                    {borradores.length > 1 ? `Factura ${i + 1} · ` : ""}{b.nombre}
                  </p>
                  <p role="status" className="font-body-sm text-body-sm text-secondary">{b.aviso}</p>
                </div>
                <button type="button" onClick={() => quitar(b.id)} disabled={b.enviando}
                  className="shrink-0 font-label-md text-label-md text-primary underline">
                  Quitar
                </button>
              </div>
              <label className={etiqueta}>
                NIT de la tienda (arriba, en la factura)
                <input className={campo} inputMode="numeric" autoComplete="off" maxLength={20} value={b.nit}
                  onChange={(e) => cambiar(b.id, { nit: e.target.value.replace(/\D/g, "") })} />
              </label>
              <label className={etiqueta}>
                Número de factura
                <input className={campo} autoComplete="off" maxLength={30} value={b.numero}
                  onChange={(e) => cambiar(b.id, { numero: e.target.value })} />
              </label>
              <label className={etiqueta}>
                Fecha de la factura
                <input className={campo} type="date" max={new Date().toLocaleDateString("en-CA")} value={b.fecha}
                  onChange={(e) => cambiar(b.id, { fecha: e.target.value })} />
              </label>
              <CampoCuf valor={b.cuf} cambiar={(cuf) => cambiar(b.id, { cuf })} />
              <label className={etiqueta}>
                Monto total (Bs)
                <input className={campo} inputMode="decimal" autoComplete="off" placeholder="Ej.: 150,50" value={b.monto}
                  onChange={(e) => cambiar(b.id, { monto: e.target.value })} />
              </label>
              {b.error && <Alerta>{b.error}</Alerta>}
              <button type="submit" disabled={b.enviando || enviandoLote || !completo(b)} className={botonClase}>
                {b.enviando ? "Enviando…" : "Enviar factura"}
              </button>
              </fieldset>
            </form>
          ))}

          {listos.length > 1 && (
            <button type="button" onClick={() => void enviar(listos.map((b) => b.id))} disabled={ocupado} className={botonClase}>
              Enviar las {listos.length} facturas
            </button>
          )}
          {aviso && <p role="status" className="font-body-sm text-body-sm text-secondary">{aviso}</p>}
          {error && <Alerta>{error}</Alerta>}
        </div>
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
