import { useEffect, useState, type FormEvent } from 'react'
import { api, ApiError } from '../../../api/client'
import { boton, campo, Encabezado, Icono, Mensaje, panel, principal, td, th } from '../components/elementosPresentacion'

// «Mensajes a clientes» (backend/sorteo/mensajes.py): un aviso del Paseo a todas las tarjetas guardadas en Wallet.
// La petición solo lo deja en cola; lo envía el trabajador de Wallet por tandas. Uno a la vez.

type EstadoMensaje = 'EN_COLA' | 'ENVIANDO' | 'TERMINADO'

interface MensajeEnviado {
  id: number
  titulo: string
  texto: string
  estado: EstadoMensaje
  creado_en: string
  terminado_en: string | null
  creado_por: string
  total: number
  enviados: number
  con_aviso: number
  errores: number
}

interface Respuesta {
  alcance: { google: number; apple: number }
  limites: { titulo: number; texto: number }
  mensajes: MensajeEnviado[]
}

const TEXTO_ESTADO: Record<EstadoMensaje, string> = { EN_COLA: 'En cola', ENVIANDO: 'Enviando', TERMINADO: 'Enviado' }
const COLOR: Record<EstadoMensaje, string> = {
  EN_COLA: 'bg-surface-container text-on-surface-variant',
  ENVIANDO: 'bg-tertiary-container text-on-tertiary-container',
  TERMINADO: 'bg-secondary-container text-on-secondary-container',
}

const fecha = (iso: string) => new Date(iso).toLocaleString('es-BO', { dateStyle: 'short', timeStyle: 'short' })

export default function MensajesClientesPage() {
  const [datos, setDatos] = useState<Respuesta | null>(null)
  const [error, setError] = useState(false)
  const [version, setVersion] = useState(0)
  const [titulo, setTitulo] = useState('')
  const [texto, setTexto] = useState('')
  const [confirmando, setConfirmando] = useState(false)
  const [enviando, setEnviando] = useState(false)
  const [aviso, setAviso] = useState<{ ok: boolean; texto: string } | null>(null)

  useEffect(() => {
    let activo = true
    api<Respuesta>('/sorteo/admin/mensajes/')
      .then((r) => {
        if (!activo) return
        setDatos(r)
        setError(false)
      })
      .catch(() => activo && setError(true))
    return () => {
      activo = false
    }
  }, [version])

  // Mientras uno se envía, el avance se actualiza solo.
  const enCurso = datos?.mensajes.some((m) => m.estado !== 'TERMINADO') ?? false
  useEffect(() => {
    if (!enCurso) return
    const id = window.setInterval(() => setVersion((v) => v + 1), 10000)
    return () => window.clearInterval(id)
  }, [enCurso])

  const alcance = datos ? datos.alcance.google + datos.alcance.apple : 0
  const listo = titulo.trim().length >= 3 && texto.trim().length >= 5 && !enCurso && alcance > 0

  function revisar(e: FormEvent) {
    e.preventDefault()
    setAviso(null)
    if (listo) setConfirmando(true)
  }

  async function enviar() {
    setEnviando(true)
    try {
      await api('/sorteo/admin/mensajes/', { method: 'POST', body: { titulo, texto } })
      setTitulo('')
      setTexto('')
      setAviso({ ok: true, texto: 'Mensaje en camino. Llega a todas las tarjetas en los próximos minutos.' })
    } catch (err) {
      setAviso({ ok: false, texto: err instanceof ApiError ? err.message : 'No se pudo enviar. Inténtalo de nuevo.' })
    } finally {
      setEnviando(false)
      setConfirmando(false)
      setVersion((v) => v + 1)
    }
  }

  return (
    <>
      <Encabezado
        titulo="Mensajes a clientes"
        descripcion="Un aviso del Paseo que llega a la tarjeta de Wallet de cada cliente, como una notificación en su teléfono."
        ejemplo={false}
      />

      {error && <Mensaje error titulo="No se pudo cargar">Recarga la página para volver a intentarlo.</Mensaje>}

      {datos && (
        <div className="mb-space-md grid grid-cols-1 gap-space-md lg:grid-cols-[3fr_2fr]">
          <form onSubmit={revisar} className={`${panel} flex flex-col gap-space-sm p-space-md`} aria-label="Nuevo mensaje">
            <h2 className="font-headline-sm text-headline-sm text-on-surface">Nuevo mensaje</h2>
            <label className="flex flex-col gap-1 font-label-md text-label-md text-on-surface-variant">
              Título
              <input className={campo} value={titulo} maxLength={datos.limites.titulo} onChange={(e) => setTitulo(e.target.value)}
                placeholder="¡Faltan 3 días para el sorteo!" />
              <span className="self-end font-body-sm text-body-sm">{titulo.length}/{datos.limites.titulo}</span>
            </label>
            <label className="flex flex-col gap-1 font-label-md text-label-md text-on-surface-variant">
              Mensaje
              <textarea className={`${campo} min-h-28 py-2`} value={texto} maxLength={datos.limites.texto}
                onChange={(e) => setTexto(e.target.value)} placeholder="El sorteo es el sábado 20 a las 18:00 en la plaza central." />
              <span className="self-end font-body-sm text-body-sm">{texto.length}/{datos.limites.texto}</span>
            </label>
            <p className="font-body-sm text-body-sm text-on-surface-variant">
              Llega a <strong className="text-on-surface">{datos.alcance.google}</strong> tarjeta(s) en Google Wallet y{' '}
              <strong className="text-on-surface">{datos.alcance.apple}</strong> en Apple Wallet. Google deja que suene como
              mucho 3 veces al día por tarjeta: si a alguien ya le sonó hoy, le llega igual pero en silencio. Úsalo para lo
              importante.
            </p>
            {enCurso && (
              <p role="status" className="font-body-sm text-body-sm text-on-surface-variant">
                Hay un mensaje enviándose: espera a que termine para mandar otro.
              </p>
            )}
            {alcance === 0 && (
              <p role="status" className="font-body-sm text-body-sm text-on-surface-variant">
                Todavía nadie guardó su tarjeta en Wallet.
              </p>
            )}
            {!confirmando ? (
              <button type="submit" className={`${principal} self-start`} disabled={!listo}>
                <Icono nombre="send" />Revisar y enviar
              </button>
            ) : (
              <div role="alertdialog" aria-label="Confirmar envío" className="flex flex-col gap-space-sm rounded-lg border border-outline-variant/60 p-space-sm">
                <p className="font-body-md text-body-md text-on-surface">
                  ¿Enviar a <strong>{alcance}</strong> tarjeta(s)? No se puede deshacer.
                </p>
                <div className="flex flex-wrap gap-space-sm">
                  <button type="button" className={principal} onClick={enviar} disabled={enviando}>
                    {enviando ? 'Enviando…' : 'Sí, enviar a todos'}
                  </button>
                  <button type="button" className={boton} onClick={() => setConfirmando(false)} disabled={enviando}>
                    Cancelar
                  </button>
                </div>
              </div>
            )}
            {aviso && (
              <p role="status" className={`rounded-lg px-space-md py-space-sm font-body-md text-body-md ${aviso.ok ? 'bg-secondary-container text-on-secondary-container' : 'bg-error-container text-on-error-container'}`}>
                {aviso.texto}
              </p>
            )}
          </form>

          <section aria-label="Vista previa" className={`${panel} p-space-md`}>
            <h2 className="mb-space-sm font-headline-sm text-headline-sm text-on-surface">Así se ve en el teléfono</h2>
            <div className="rounded-2xl bg-[#0B1F3A] p-4 text-white shadow">
              <p className="font-label-sm text-label-sm text-white/70">Paseo Aranjuez · Google Wallet</p>
              <p className="mt-1 font-body-md text-body-md font-semibold">{titulo.trim() || 'Título del mensaje'}</p>
              <p className="mt-1 whitespace-pre-line font-body-sm text-body-sm text-white/90">
                {texto.trim() || 'Aquí va el texto que leerá el cliente.'}
              </p>
            </div>
          </section>
        </div>
      )}

      {datos && datos.mensajes.length === 0 && (
        <Mensaje titulo="Todavía no se envió ningún mensaje">Los que envíes aparecen aquí, con cuántas tarjetas los recibieron.</Mensaje>
      )}
      {datos && datos.mensajes.length > 0 && (
        <section className={panel} aria-label="Mensajes enviados">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left">
              <thead>
                <tr>
                  <th className={th}>Mensaje</th>
                  <th className={th}>Estado</th>
                  <th className={th}>Google Wallet</th>
                  <th className={th}>Fecha</th>
                </tr>
              </thead>
              <tbody>
                {datos.mensajes.map((m) => (
                  <tr key={m.id}>
                    <td className={td}>
                      <span className="block font-body-md text-body-md text-on-surface">{m.titulo}</span>
                      <span className="block max-w-md font-body-sm text-body-sm text-on-surface-variant">{m.texto}</span>
                    </td>
                    <td className={td}>
                      <span className={`rounded-full px-2.5 py-1 font-label-sm text-label-sm ${COLOR[m.estado]}`}>{TEXTO_ESTADO[m.estado]}</span>
                    </td>
                    <td className={`${td} font-body-sm text-body-sm text-on-surface-variant`}>
                      {m.enviados} de {m.total} · {m.con_aviso} con aviso
                      {m.errores > 0 && <span className="block text-error">{m.errores} no llegaron</span>}
                    </td>
                    <td className={`${td} font-body-sm text-body-sm text-on-surface-variant`}>
                      {fecha(m.creado_en)}
                      {m.creado_por && <span className="block">por {m.creado_por}</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  )
}
