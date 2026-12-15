import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { misTicketsPapel, registrarTicketPapel, SorteoApiError } from "../api";
import { ListaTicketsPapel } from "../components/TicketsPapel";
import { Alerta, Aviso, Ayuda, Marco, botonClase, inputClase, labelClase } from "../components/Marco";
import { sesionTarjeta, volverAPapel } from "../sesion";
import type { TicketPapel } from "../tipos";

/**
 * Enlace que llega por WhatsApp a quien llenó un ticket de papel: crea (o abre) su tarjeta y registra el número.
 * El Paseo lo compara con el papel y le avisa por correo cuando queda confirmado.
 */
export function PapelPage() {
  const [conSesion, setConSesion] = useState(() => !!sesionTarjeta.obtener());
  const [tickets, setTickets] = useState<TicketPapel[] | null>(null);
  const [numero, setNumero] = useState("");
  const [noRecuerdo, setNoRecuerdo] = useState(false);
  const [mensaje, setMensaje] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [listo, setListo] = useState<TicketPapel | null>(null);
  const [enviando, setEnviando] = useState(false);
  const enCurso = useRef(false);

  useEffect(() => {
    if (!conSesion) {
      volverAPapel.marcar(); // después de crear o abrir su tarjeta vuelve aquí
      return;
    }
    volverAPapel.borrar();
    let vigente = true;
    misTicketsPapel()
      .then((r) => {
        if (vigente) setTickets(r.results);
      })
      .catch((err) => {
        if (!vigente) return;
        if (err instanceof SorteoApiError && err.status === 401) setConSesion(false);
        else setError(err instanceof SorteoApiError ? err.message : "No pudimos cargar tus tickets de papel.");
      });
    return () => {
      vigente = false;
    };
  }, [conSesion]);

  if (!conSesion) {
    return (
      <Marco titulo="Tu ticket de papel" subtitulo="Sorteo del Paseo Aranjuez">
        <div className="flex flex-col gap-4">
          <p className="text-on-surface-variant">
            Para registrar tu ticket de papel a tu nombre, primero crea tu tarjeta del Paseo o entra si ya la tienes.
            Es gratis y toma un minuto.
          </p>
          <Link to="/tarjeta" className={`${botonClase} flex items-center justify-center`}>
            Crear mi tarjeta
          </Link>
          <Link to="/tarjeta/recuperar" className="text-center text-primary underline">
            Ya tengo tarjeta: entrar
          </Link>
        </div>
      </Marco>
    );
  }

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (enCurso.current) return;
    const limpio = noRecuerdo ? "" : numero.trim();
    if (!limpio && !mensaje.trim()) {
      setError(noRecuerdo ? "Cuéntanos tu duda para poder ayudarte." : "Escribe el número de tu ticket de papel.");
      return;
    }
    enCurso.current = true;
    setEnviando(true);
    setError(null);
    try {
      const t = await registrarTicketPapel({ numero: limpio, mensaje: mensaje.trim() });
      setListo(t);
      setTickets((previos) => [...(previos ?? []).filter((p) => p.id !== t.id), t]);
      setNumero("");
      setMensaje("");
      setNoRecuerdo(false);
    } catch (err) {
      if (err instanceof SorteoApiError && err.status === 401) setConSesion(false);
      else setError(err instanceof SorteoApiError ? err.message : "No pudimos registrarlo. Prueba de nuevo.");
    } finally {
      enCurso.current = false;
      setEnviando(false);
    }
  }

  return (
    <Marco titulo="Tu ticket de papel" subtitulo="Sorteo del Paseo Aranjuez">
      <div className="flex flex-col gap-5">
        {listo && (
          <Aviso>
            {listo.estado === "CONFIRMADO"
              ? `¡Listo! Tu ticket de papel N° ${listo.numero} ya está confirmado a tu nombre.`
              : listo.numero
                ? `Recibimos tu ticket N° ${listo.numero}. Lo comparamos con tu papel y te avisamos por correo.`
                : "Recibimos tu mensaje. Te ayudamos a encontrar tu ticket y te avisamos por correo."}
          </Aviso>
        )}

        <form onSubmit={enviar} noValidate className="flex flex-col gap-4" aria-label="Registrar ticket de papel">
          <label className={labelClase}>
            Número de tu ticket de papel
            <input
              className={inputClase}
              value={numero}
              onChange={(e) => setNumero(e.target.value)}
              disabled={noRecuerdo || enviando}
              autoComplete="off"
              inputMode="text"
              maxLength={30}
              aria-describedby="papel-numero-ayuda"
            />
            <Ayuda id="papel-numero-ayuda">Está impreso en tu ticket. Si tienes varios, regístralos de a uno.</Ayuda>
          </label>
          <label className="flex items-center gap-2 text-on-surface">
            <input type="checkbox" checked={noRecuerdo} onChange={(e) => setNoRecuerdo(e.target.checked)} disabled={enviando} />
            No recuerdo mi número
          </label>
          <label className={labelClase}>
            {noRecuerdo ? "Cuéntanos cuándo y dónde lo llenaste" : "¿Alguna duda? Escríbenos (opcional)"}
            <textarea
              className={`${inputClase} h-24 py-2`}
              value={mensaje}
              onChange={(e) => setMensaje(e.target.value)}
              disabled={enviando}
              maxLength={500}
            />
          </label>
          {error && <Alerta>{error}</Alerta>}
          <button type="submit" className={botonClase} disabled={enviando}>
            {enviando ? "Enviando…" : noRecuerdo ? "Pedir ayuda" : "Registrar mi ticket"}
          </button>
        </form>

        {tickets && tickets.length > 0 && (
          <section aria-label="Registrados" className="flex flex-col gap-2">
            <h2 className="font-label-md text-label-md font-semibold text-on-surface">Tus tickets de papel</h2>
            <ListaTicketsPapel tickets={tickets} />
          </section>
        )}

        <Link to="/tarjeta/mi" className={`${botonClase} flex items-center justify-center`}>
          Ver mi tarjeta y guardarla en Wallet
        </Link>
        <p className="text-center font-body-sm text-body-sm text-on-surface-variant">
          Con tu tarjeta sumas más tickets subiendo tus facturas de compras en el Paseo.
        </p>
      </div>
    </Marco>
  );
}
