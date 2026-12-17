// Recepción revisa las facturas que los clientes subieron desde su tarjeta: mira la foto, corrige lo que el
// cliente escribió mal y aprueba (suma y entrega tickets) o no acepta (con motivo: le llega por correo).
import { useCallback, useEffect, useState } from "react";
import { CampoCuf } from "../components/CampoCuf";
import {
  aprobarFacturaEnviada,
  bandejaRecepcion,
  fotoFacturaEnviada,
  rechazarFacturaEnviada,
  type FacturaPorRevisar,
} from "./api";
import { RevisionFactura } from "./RevisionFactura";

const inputClase =
  "h-12 px-4 bg-surface-container-low rounded-lg font-body-md text-body-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";
const labelClase = "flex flex-col gap-1.5 font-label-md text-label-md text-on-surface font-semibold";
const botonPrimario = "h-12 px-space-lg rounded-lg bg-primary text-on-primary font-label-md text-label-md disabled:opacity-60";
const botonSecundario =
  "h-12 px-space-lg rounded-lg border-2 border-outline-variant text-on-surface font-label-md text-label-md disabled:opacity-60";

const MOTIVOS = [
  "La foto no se lee bien",
  "La factura es de antes del inicio de la campaña",
  "La factura no es de un local del Paseo",
  "El monto no coincide con la factura",
  "La factura no está a tu nombre (el apellido no coincide)",
  "La factura no tiene nombre (S/N)",
  "Los datos no coinciden con la factura",
];

function Revision({ factura, alTerminar }: { factura: FacturaPorRevisar; alTerminar: (mensaje: string) => void }) {
  const [fotoUrl, setFotoUrl] = useState<string | null>(null);
  const [errorFoto, setErrorFoto] = useState<string | null>(null);
  const [nit, setNit] = useState(factura.nit_emisor);
  const [numero, setNumero] = useState(factura.comprobante);
  const [cuf, setCuf] = useState(factura.cuf ?? "");
  const monto = factura.monto.replace(".", ","); // el que escribió el cliente: si no coincide, se rechaza
  const [fecha, setFecha] = useState(factura.fecha_factura);
  const [rechazando, setRechazando] = useState(false);
  const [confirmando, setConfirmando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [revisada, setRevisada] = useState(false);

  const sinFoto = factura.tiene_foto === false;
  // Sin foto, lo único que prueba que la factura existe es la consulta del SIN: el servidor exige esta casilla.
  const [verificadaSin, setVerificadaSin] = useState(false);

  useEffect(() => {
    let url: string | null = null;
    let vigente = true;
    if (sinFoto) return;
    fotoFacturaEnviada(factura.id)
      .then((blob) => {
        if (!vigente) return;
        url = URL.createObjectURL(blob);
        setFotoUrl(url);
      })
      .catch((e: Error) => vigente && setErrorFoto(e.message));
    return () => {
      vigente = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [factura.id, sinFoto]);

  async function aprobar() {
    setGuardando(true);
    setError(null);
    try {
      const r = await aprobarFacturaEnviada(factura.id, { nit_emisor: nit, comprobante: numero, cuf, monto, fecha_factura: fecha, factura_revisada: revisada,
        verificada_en_sin: sinFoto ? verificadaSin : undefined });
      alTerminar(
        r.tickets_nuevos.length
          ? `Aprobada. ${factura.cliente} recibió: ${r.tickets_nuevos.join(", ")}.`
          : `Aprobada. ${factura.cliente} todavía no completa un ticket nuevo.`,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setGuardando(false);
    }
  }

  async function rechazar() {
    setGuardando(true);
    setError(null);
    try {
      await rechazarFacturaEnviada(factura.id, motivo);
      alTerminar(`No aceptada. Le avisamos a ${factura.cliente} por correo.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setGuardando(false);
    }
  }

  return (
    <div className="flex flex-col gap-space-md">
      <div className="p-space-sm bg-primary-fixed/20 rounded-lg">
        <p className="font-label-md text-label-md text-on-surface-variant">Cliente</p>
        <p className="font-headline-sm text-headline-sm text-on-surface">{factura.cliente}</p>
        <p className="font-body-sm text-body-sm text-on-surface-variant">
          Enviada el {new Date(factura.enviada_en).toLocaleString("es-BO")}
        </p>
      </div>
      {factura.aviso && (
        <p role="alert" className="rounded-lg bg-error-container p-space-sm font-body-sm text-body-sm text-on-error-container">
          {factura.aviso}
        </p>
      )}
      {factura.enlace_sin && (
        <a href={factura.enlace_sin} target="_blank" rel="noreferrer noopener" className={`${botonSecundario} flex items-center justify-center`}>
          Ver factura en Impuestos (SIN)
        </a>
      )}
      {sinFoto ? (
        <p role="status" className="rounded-lg bg-surface-container-low p-space-sm font-body-sm text-body-sm text-on-surface">
          El cliente escaneó el QR y no subió foto. Abre «Ver factura en Impuestos»: ahí revisa el nombre del cliente, la fecha,
          la tienda y el monto.
        </p>
      ) : fotoUrl ? (
        <a href={fotoUrl} target="_blank" rel="noreferrer" title="Abrir la foto en grande">
          <img src={fotoUrl} alt={`Factura ${factura.comprobante}`} className="w-full max-h-[28rem] rounded-lg object-contain bg-black" />
        </a>
      ) : (
        <p className="font-body-sm text-body-sm text-on-surface-variant" role="status">
          {errorFoto ?? "Cargando la foto…"}
        </p>
      )}
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        {sinFoto ? "Compara con la factura en Impuestos." : "Revisa la foto."} Si el NIT, el número o la fecha están mal escritos, corrígelos; si el monto no coincide, recházala.
      </p>
      <fieldset disabled={guardando || confirmando} className="flex min-w-0 flex-col gap-space-md">
      <legend className="sr-only">Datos de la factura</legend>
      <label className={labelClase}>
        NIT de quien emitió la factura
        <input className={inputClase} inputMode="numeric" value={nit} onChange={(e) => setNit(e.target.value.replace(/\D/g, ""))} />
      </label>
      <label className={labelClase}>
        Número de factura
        <input className={inputClase} value={numero} onChange={(e) => setNumero(e.target.value)} />
      </label>
      <label className={labelClase}>
        Fecha de la factura
        <input className={inputClase} type="date" value={fecha} onChange={(e) => setFecha(e.target.value)} />
      </label>
      <label className={labelClase}>
        Monto total (Bs), el que escribió el cliente
        <input className={`${inputClase} bg-surface-container-low`} value={monto} readOnly aria-readonly="true" />
        <span className="font-body-sm text-body-sm text-on-surface-variant">No se puede cambiar: si no coincide con la factura, recházala.</span>
      </label>
      </fieldset>
      <fieldset disabled={guardando || confirmando}><CampoCuf valor={cuf} cambiar={setCuf} /></fieldset>
      {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}

      {confirmando ? (
        <section aria-label="Confirmar aprobación de factura" className="rounded-xl bg-primary-fixed/30 p-space-md">
          <h2 className="font-headline-sm text-headline-sm">Confirmar aprobación</h2>
          <p className="mt-2 font-body-md text-body-md">{factura.cliente} · Factura {numero} · Bs {monto}</p>
          {factura.apellidos && (
            <p className="mt-1 font-body-md text-body-md">Apellidos del cliente: <strong>{factura.apellidos}</strong></p>
          )}
          <p className="mt-1 mb-space-sm font-body-sm text-body-sm text-on-surface-variant">Al aprobarla se acredita el monto y se emiten los tickets que correspondan.</p>
          <div className="mb-space-md"><RevisionFactura fecha={fecha} monto={`Bs ${monto}`} nit={nit} cuf={cuf} numero={numero} cambiar={setRevisada} /></div>
          {sinFoto && (
            <label className="mb-space-md flex items-start gap-2 font-body-sm text-body-sm text-on-surface">
              <input type="checkbox" className="mt-0.5 h-5 w-5 shrink-0" checked={verificadaSin}
                onChange={(e) => setVerificadaSin(e.target.checked)} />
              <span>Sin foto: abrí la factura en Impuestos (SIN) y el número, la fecha y el monto coinciden.</span>
            </label>
          )}
          <div className="flex flex-wrap gap-space-sm">
            <button type="button" onClick={() => setConfirmando(false)} disabled={guardando} className={botonSecundario}>Corregir datos</button>
            <button type="button" onClick={aprobar} disabled={guardando || !revisada || (sinFoto && !verificadaSin)} className={botonPrimario}>{guardando ? 'Aprobando…' : 'Confirmar aprobación'}</button>
          </div>
        </section>
      ) : !rechazando ? (
        <div className="flex gap-space-sm">
          <button type="button" onClick={() => setRechazando(true)} disabled={guardando} className={botonSecundario}>
            No aceptar
          </button>
          <button type="button" onClick={() => setConfirmando(true)} disabled={guardando || (!fotoUrl && !sinFoto) || nit.length < 5 || !numero.trim() || !monto.trim() || !fecha} className={`${botonPrimario} flex-1`}>
            {guardando ? "Aprobando…" : "Aprobar factura"}
          </button>
        </div>
      ) : (
        <form
          className="flex flex-col gap-space-sm"
          onSubmit={(e) => {
            e.preventDefault();
            void rechazar();
          }}
        >
          <fieldset className="flex flex-wrap gap-2">
            <legend className="sr-only">Motivos frecuentes</legend>
            {MOTIVOS.map((m) => (
              <button key={m} type="button" onClick={() => setMotivo(m)}
                className={`rounded-full border px-3 py-1.5 font-body-sm text-body-sm ${motivo === m ? "border-primary bg-primary-fixed/30" : "border-outline-variant"}`}>
                {m}
              </button>
            ))}
          </fieldset>
          <label className={labelClase}>
            Motivo (le llega al cliente por correo)
            <input className={inputClase} required minLength={5} maxLength={250} value={motivo} onChange={(e) => setMotivo(e.target.value)} />
          </label>
          <div className="flex gap-space-sm">
            <button type="button" onClick={() => setRechazando(false)} disabled={guardando} className={botonSecundario}>
              Volver
            </button>
            <button type="submit" disabled={guardando || motivo.trim().length < 5} className={`${botonPrimario} flex-1`}>
              {guardando ? "Guardando…" : "Confirmar: no aceptar"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export function BandejaFacturas({ alCambiarTotal }: { alCambiarTotal?: (total: number) => void }) {
  const [facturas, setFacturas] = useState<FacturaPorRevisar[]>([]);
  const [total, setTotal] = useState(0);
  const [cargando, setCargando] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [abierta, setAbierta] = useState<FacturaPorRevisar | null>(null);
  const [mensaje, setMensaje] = useState<string | null>(null);

  const cargar = useCallback(async () => {
    setCargando(true);
    try {
      const r = await bandejaRecepcion();
      setFacturas(r.results);
      setTotal(r.total);
      alCambiarTotal?.(r.total);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setCargando(false);
    }
  }, [alCambiarTotal]);

  useEffect(() => {
    void cargar();
    const cada = window.setInterval(() => void cargar(), 60_000); // llegan facturas nuevas mientras atienden
    return () => window.clearInterval(cada);
  }, [cargar]);

  if (abierta) {
    return (
      <div className="flex flex-col gap-space-md">
        <button type="button" onClick={() => setAbierta(null)} className="self-start font-label-md text-label-md text-primary underline">
          ← Volver a la lista
        </button>
        <Revision
          factura={abierta}
          alTerminar={(texto) => {
            setMensaje(texto);
            setAbierta(null);
            void cargar();
          }}
        />
      </div>
    );
  }

  return (
    <section aria-label="Facturas por revisar" className="flex flex-col gap-space-sm">
      <div className="flex items-center justify-between">
        <h2 className="font-label-md text-label-md text-on-surface-variant uppercase">
          Por revisar{total ? ` (${total})` : ""}
        </h2>
        <button type="button" onClick={() => void cargar()} disabled={cargando} className="font-label-md text-label-md text-primary underline">
          {cargando ? "Actualizando…" : "Actualizar"}
        </button>
      </div>
      {mensaje && <p role="status" className="rounded-lg bg-tertiary-fixed px-3 py-2 font-body-sm text-body-sm text-on-tertiary-fixed">{mensaje}</p>}
      {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
      {!cargando && !error && facturas.length === 0 && (
        <p className="font-body-md text-body-md text-on-surface-variant">No hay facturas por revisar.</p>
      )}
      {facturas.map((f) => (
        <button key={f.id} type="button" onClick={() => { setMensaje(null); setAbierta(f); }}
          className="flex items-center justify-between gap-space-sm rounded-lg bg-surface-container-low p-space-sm text-left">
          <span className="min-w-0">
            <span className="block font-body-md text-body-md text-on-surface">{f.cliente}</span>
            <span className="block font-body-sm text-body-sm text-on-surface-variant break-all">
              NIT {f.nit_emisor} · Factura {f.comprobante}
            </span>
          </span>
          <span className="font-label-md text-label-md text-on-surface">Bs {Number(f.monto).toLocaleString("es-BO")}</span>
        </button>
      ))}
      {total > facturas.length && (
        <p className="font-body-sm text-body-sm text-on-surface-variant">
          Se muestran las {facturas.length} más antiguas de {total}.
        </p>
      )}
    </section>
  );
}
