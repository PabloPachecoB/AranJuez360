// El cliente sube sus facturas desde la tarjeta (llega con el QR del tótem o el botón del Wallet). Lo más rápido:
// escanear el QR de la factura con la cámara (como recepción); la foto es opcional y recepción la revisa en
// Impuestos. También acepta fotos y el PDF de la factura electrónica, varias a la vez, que se leen y quedan como
// borrador para revisar antes de enviar. Hasta que recepción las aprueba no suman.
import { useCallback, useEffect, useRef, useState } from "react";
import { misFacturas, retirarFactura, subirFactura, SorteoApiError, type FacturaEnviada } from "../api";
import { ACEPTA_FACTURA, avisoLectura, leerArchivoFactura } from "../negocio/facturaArchivo";
import { leerQrDeFoto, leerQrFactura } from "../negocio/facturaQr";
import { useEscanerQR, type EstadoCamara } from "../negocio/useEscanerQR";
import { VisorQr } from "../negocio/VisorQr";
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

const MENSAJES_CAMARA: Partial<Record<EstadoCamara, string>> = {
  "pidiendo-permiso": "Pidiendo permiso de cámara…",
  "permiso-denegado": "No diste permiso de cámara. Dale permiso desde el candado junto a la dirección, o toma una foto de la factura.",
  "sin-https": "La cámara solo funciona en una página segura (https). Toma una foto de la factura.",
  "sin-soporte": "Este navegador no permite usar la cámara en vivo. Toma una foto de la factura.",
  "sin-camara": "No encontramos una cámara. Elige una foto o el PDF de la factura.",
  ocupada: "La cámara está en uso por otra aplicación. Ciérrala y reintenta.",
  error: "No se pudo abrir la cámara. Reintenta o toma una foto de la factura.",
};
const CAMARA_REINTENTABLE: EstadoCamara[] = ["sin-camara", "ocupada", "error"];

/** Una factura elegida y leída, todavía sin enviar. */
interface Borrador {
  id: string;
  nombre: string;
  /** Null si se escaneó el QR en vivo y el cliente no agregó foto (opcional en ese caso). */
  foto: File | null;
  fotoUrl: string;
  escaneada: boolean;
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

const completo = (b: Borrador) =>
  b.nit.length >= 5 && !!b.numero.trim() && !!b.monto.trim() && !!b.fecha && (!!b.foto || (b.escaneada && !!b.cuf));

const hoy = () => new Date().toLocaleDateString("en-CA");

export function SubirFactura({ montoMinimo, escanearAlAbrir = false }: { montoMinimo?: string | null; escanearAlAbrir?: boolean }) {
  const [abierto, setAbierto] = useState(() => escanearAlAbrir || window.location.hash === "#subir-factura");
  const [escaneando, setEscaneando] = useState(escanearAlAbrir);
  const [avisoEscaner, setAvisoEscaner] = useState<{ texto: string; error: boolean } | null>(null);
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

  const camara = useEscanerQR(abierto && escaneando, (valor) => {
    const datos = leerQrFactura(valor);
    if (!datos) {
      setAvisoEscaner({ texto: "Ese QR no es de una factura. Apunta al QR impreso en la factura.", error: true });
      return;
    }
    setEscaneando(false);
    navigator.vibrate?.(80);
    setBorradores((bs) => {
      if (bs.some((b) => b.nit === datos.nit && b.numero === datos.numero)) {
        setAvisoEscaner({ texto: `La factura ${datos.numero} ya está en la lista.`, error: false });
        return bs;
      }
      const falta = [datos.monto ? "" : "el monto total", datos.fecha ? "" : "la fecha"].filter(Boolean).join(" y ");
      setAvisoEscaner({ texto: falta ? `Factura ${datos.numero} leída. Completa ${falta} y envíala.` : `Factura ${datos.numero} leída. Revisa y envíala.`, error: false });
      return [...bs, {
        id: nuevaClave(),
        nombre: `Factura ${datos.numero} (QR escaneado)`,
        foto: null,
        fotoUrl: "",
        escaneada: true,
        nit: datos.nit,
        numero: datos.numero,
        cuf: datos.cuf ?? "",
        monto: datos.monto?.replace(".", ",") ?? "",
        // Las electrónicas no traen la fecha en el QR: se propone hoy (lo más común) y se puede cambiar.
        fecha: datos.fecha ?? hoy(),
        aviso: datos.fecha ? "QR leído." : "QR leído. Revisa la fecha (pusimos la de hoy).",
        error: null,
        enviando: false,
        clave: nuevaClave(),
      }];
    });
  });

  function agregarFoto(id: string, archivo: File | undefined) {
    if (!archivo) return;
    const fotoUrl = URL.createObjectURL(archivo);
    urls.current.add(fotoUrl);
    cambiar(id, { foto: archivo, fotoUrl });
  }

  const cambiar = (id: string, cambios: Partial<Borrador>) =>
    setBorradores((bs) => bs.map((b) => (b.id === id ? { ...b, ...cambios } : b)));

  function quitar(id: string) {
    setBorradores((bs) => {
      const b = bs.find((x) => x.id === id);
      if (b?.fotoUrl) {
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
        const id = nuevaClave();
        const buscarAFondo = !leida.qr && !leida.esPdf;
        setBorradores((bs) => [...bs, {
          id,
          nombre: archivo.name,
          foto: leida.imagen,
          fotoUrl,
          escaneada: false,
          nit: leida.qr?.nit ?? "",
          numero: leida.qr?.numero ?? "",
          cuf: leida.qr?.cuf ?? "",
          monto,
          fecha: leida.qr?.fecha ?? leida.fecha ?? "",
          aviso: buscarAFondo ? "Buscando el QR en la foto… mientras, puedes escribir los datos." : avisoLectura(leida),
          error: null,
          enviando: false,
          clave: nuevaClave(),
        }]);
        // La foto ya se ve; si la lectura rápida no halló el QR (chico, torcido o borroso) se sigue buscando a
        // fondo sin hacer esperar. Lo que encuentre llena solo los campos que el cliente todavía no escribió.
        if (buscarAFondo) {
          void leerQrDeFoto(archivo, { aFondo: true }).catch(() => null).then((qr) => {
            setBorradores((bs) => bs.map((b) => {
              if (b.id !== id) return b;
              if (!qr) return { ...b, aviso: avisoLectura(leida) };
              return {
                ...b,
                nit: b.nit || qr.nit,
                numero: b.numero || qr.numero,
                cuf: b.cuf || (qr.cuf ?? ""),
                monto: b.monto || (qr.monto?.replace(".", ",") ?? ""),
                fecha: b.fecha || (qr.fecha ?? ""),
                aviso: qr.monto ? "Leímos la factura. Revisa que los datos coincidan." : "Leímos el QR de la factura. Escribe el monto total.",
              };
            }));
          });
        }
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
            Compraste en el Paseo{montoMinimo ? ` (desde Bs ${Number(montoMinimo).toLocaleString("es-BO")})` : ""}? Escanea el QR de
            la factura, o sube una foto o el PDF que te llegó al correo. Puedes subir varias.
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
          <button type="button" onClick={() => { setAvisoEscaner(null); setEscaneando((v) => !v); }}
            className={escaneando ? "h-12 w-full rounded-lg border border-outline-variant px-4 font-label-md text-label-md text-primary" : botonClase}>
            {escaneando ? "Cerrar cámara" : borradores.length ? "Escanear otra factura" : "Escanear QR de la factura"}
          </button>
          {!escaneando && (
            <p className="-mt-1 font-body-sm text-body-sm text-on-surface-variant">
              ¿Tienes la factura de papel? Es lo más rápido: apunta la cámara al QR.
            </p>
          )}
          {escaneando && (
            <VisorQr
              videoRef={camara.videoRef}
              estado={camara.estado}
              lento={camara.lento}
              linterna={camara.linterna}
              alternarLinterna={camara.alternarLinterna}
              indicacion="Pon el QR de la factura dentro del cuadro"
              consejo="¿No lo lee? Acerca la factura hasta que el QR llene el cuadro, estírala y evita el reflejo. Si no, toma una foto."
              mensaje={MENSAJES_CAMARA[camara.estado]}
            >
              {CAMARA_REINTENTABLE.includes(camara.estado) && (
                <button type="button" onClick={camara.reintentar}
                  className="h-11 rounded-lg border-2 border-white bg-black/40 px-4 font-label-md text-label-md text-white">
                  Reintentar cámara
                </button>
              )}
            </VisorQr>
          )}
          {avisoEscaner && (
            <p role={avisoEscaner.error ? "alert" : "status"}
              className={avisoEscaner.error ? "font-body-sm text-body-sm text-error" : "font-body-sm text-body-sm text-secondary"}>
              {avisoEscaner.texto}
            </p>
          )}
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            ¿La factura te llegó al celular? Sube el PDF o una captura de pantalla donde se vea el QR. También puedes
            subir una foto de la factura de papel (sin dedos encima del QR):
          </p>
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
                {b.fotoUrl ? (
                  <img src={b.fotoUrl} alt="Factura elegida" className="h-24 w-20 shrink-0 rounded-md bg-white object-contain" />
                ) : (
                  <span aria-hidden="true" className="flex h-24 w-20 shrink-0 items-center justify-center rounded-md bg-surface-container-high">
                    <span className="material-symbols-outlined text-primary">qr_code_scanner</span>
                  </span>
                )}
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
              {!b.escaneada && <CampoCuf valor={b.cuf} cambiar={(cuf) => cambiar(b.id, { cuf })} />}
              <label className={etiqueta}>
                Monto total (Bs)
                <input className={campo} inputMode="decimal" autoComplete="off" placeholder="Ej.: 150,50" value={b.monto}
                  onChange={(e) => cambiar(b.id, { monto: e.target.value })} />
              </label>
              {b.escaneada && (
                <label className={etiqueta}>
                  <span className="sr-only">Agregar foto de la factura (opcional)</span>
                  <input type="file" accept="image/jpeg,image/png" capture="environment" className="peer sr-only"
                    onChange={(e) => {
                      agregarFoto(b.id, e.target.files?.[0]);
                      e.target.value = "";
                    }} />
                  <span aria-hidden="true" className={selector}>
                    <span className="material-symbols-outlined">add_a_photo</span>
                    {b.foto ? "Cambiar la foto (opcional)" : "Agregar foto (opcional)"}
                  </span>
                </label>
              )}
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
