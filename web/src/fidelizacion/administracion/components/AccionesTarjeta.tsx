import { useState, type FormEvent } from 'react'
import { ApiError } from '../../../api/client'
import { cambiarBloqueo, quitarCedula, revocarCodigo } from '../datos/proveedor'
import type { EstadoPase, TarjetaParticipante } from '../datos/tipos'
import { boton, campo, Icono, panel, principal } from './elementosPresentacion'

type Accion = 'bloquear' | 'desbloquear' | 'revocar' | 'quitarCedula'

const TEXTO_PASE: Record<EstadoPase, string> = {
  SIN_EMITIR: 'No la guardó',
  PENDIENTE: 'Actualizándose',
  SINCRONIZADO: 'Al día',
  ERROR: 'Con error',
  NO_DISPONIBLE: 'Aún no disponible',
}

const ACCIONES: Record<Accion, { titulo: string; ayuda: string; boton: string }> = {
  bloquear: {
    titulo: 'Bloquear la tarjeta',
    ayuda: 'La caja rechazará su QR y sus tickets salen del sorteo: no puede ganar. Su tarjeta en la Wallet queda inactiva.',
    boton: 'Bloquear',
  },
  desbloquear: {
    titulo: 'Desbloquear la tarjeta',
    ayuda: 'Vuelve a sumar en caja y sus tickets vuelven al sorteo. Su tarjeta en la Wallet vuelve a estar activa.',
    boton: 'Desbloquear',
  },
  revocar: {
    titulo: 'Revocar el código',
    ayuda: 'El QR actual deja de servir (por ejemplo, si alguien lo copió) y se crea uno nuevo; la Wallet se actualiza sola.',
    boton: 'Revocar y crear uno nuevo',
  },
  quitarCedula: {
    titulo: 'Quitar la cédula',
    ayuda: 'Para cuando la cédula está mal escrita o es de otra persona: queda libre para su dueño real. La tarjeta sigue activa con sus compras, pero sus tickets no entran a la lista oficial del sorteo hasta que su titular vuelva a escribir una cédula (se le pide al abrir su tarjeta). Si la registró a propósito, bloquea también la tarjeta: así no puede volver a escribir la misma cédula antes que su dueño real.',
    boton: 'Quitar cédula',
  },
}

/** Estado de la tarjeta, sus pases y las acciones del admin (cada una con motivo, que queda en la auditoría). */
export function AccionesTarjeta({ cuentaId, tarjeta, tieneCedula = false, alCambiar }: {
  cuentaId: string
  tarjeta: TarjetaParticipante
  tieneCedula?: boolean
  alCambiar: (aviso: string) => void
}) {
  const [accion, setAccion] = useState<Accion | null>(null)
  const [motivo, setMotivo] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)
  const bloqueada = tarjeta.estado === 'BLOQUEADA'
  const deBaja = tarjeta.estado === 'BAJA'

  function abrir(a: Accion) {
    setAccion(a)
    setMotivo('')
    setError(null)
  }

  async function confirmar(e: FormEvent) {
    e.preventDefault()
    if (!accion) return
    setEnviando(true)
    setError(null)
    try {
      if (accion === 'quitarCedula') {
        await quitarCedula(cuentaId, motivo)
        alCambiar('Cédula quitada. Su titular tendrá que volver a escribirla.')
      } else if (accion === 'revocar') {
        const r = await revocarCodigo(cuentaId, motivo)
        alCambiar(`Código revocado. El nuevo es ${r.codigo}.`)
      } else {
        await cambiarBloqueo(cuentaId, accion === 'bloquear', motivo)
        alCambiar(accion === 'bloquear' ? 'Tarjeta bloqueada.' : 'Tarjeta desbloqueada.')
      }
      setAccion(null)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'No se pudo completar. Inténtalo de nuevo.')
    } finally {
      setEnviando(false)
    }
  }

  return (
    <section className={`${panel} mb-space-md p-space-md`} aria-label="Tarjeta del sorteo">
      <div className="mb-space-sm flex flex-wrap items-center justify-between gap-space-sm">
        <h2 className="font-headline-sm text-headline-sm text-on-surface">Tarjeta del sorteo</h2>
        <span
          className={`rounded-full px-3 py-1 font-label-md text-label-md ${bloqueada ? 'bg-error-container text-on-error-container' : deBaja ? 'bg-surface-container text-on-surface-variant' : 'bg-secondary-container text-on-secondary-container'}`}
        >
          {bloqueada ? 'Bloqueada' : deBaja ? 'Dada de baja por el cliente' : tarjeta.estado === 'ACTIVA' ? 'Activa' : 'Sin verificar'}
        </span>
      </div>
      <dl className="mb-space-md grid grid-cols-1 gap-space-sm sm:grid-cols-2">
        {([['Google Wallet', tarjeta.pases.google], ['Apple Wallet', tarjeta.pases.apple]] as const).map(([n, e]) => (
          <div key={n}>
            <dt className="font-label-md text-label-md text-on-surface-variant">{n}</dt>
            <dd className={`mt-1 font-body-sm text-body-sm ${e === 'ERROR' ? 'text-error' : 'text-on-surface'}`}>{TEXTO_PASE[e]}</dd>
          </div>
        ))}
      </dl>

      {(tarjeta.estado === 'ACTIVA' || bloqueada) && !accion && (
        <div className="flex flex-wrap gap-space-sm">
          <button type="button" className={boton} onClick={() => abrir(bloqueada ? 'desbloquear' : 'bloquear')}>
            <Icono nombre={bloqueada ? 'lock_open' : 'block'} />
            {bloqueada ? 'Desbloquear' : 'Bloquear'}
          </button>
          {!bloqueada && (
            <button type="button" className={boton} onClick={() => abrir('revocar')}>
              <Icono nombre="qr_code_2" />
              Revocar código
            </button>
          )}
          {tieneCedula && (
            <button type="button" className={boton} onClick={() => abrir('quitarCedula')}>
              <Icono nombre="badge" />
              Quitar cédula
            </button>
          )}
        </div>
      )}

      {accion && (
        <form onSubmit={confirmar} className="flex flex-col gap-space-sm rounded-lg bg-surface-container-low p-space-md">
          <h3 className="font-label-md text-label-md font-bold text-on-surface">{ACCIONES[accion].titulo}</h3>
          <p className="font-body-sm text-body-sm text-on-surface-variant">{ACCIONES[accion].ayuda}</p>
          <label className="flex flex-col gap-1 font-label-md text-label-md text-on-surface">
            Motivo (queda en la auditoría)
            <textarea required minLength={5} maxLength={200} rows={2} className={campo} value={motivo}
              onChange={(e) => setMotivo(e.target.value)} />
          </label>
          {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
          <div className="flex flex-wrap gap-space-sm">
            <button type="submit" className={principal} disabled={enviando || motivo.trim().length < 5}>
              {enviando ? 'Guardando…' : ACCIONES[accion].boton}
            </button>
            <button type="button" className={boton} onClick={() => setAccion(null)} disabled={enviando}>Cancelar</button>
          </div>
        </form>
      )}

      {tarjeta.auditoria.length > 0 && (
        <details className="mt-space-md">
          <summary className="cursor-pointer font-label-md text-label-md text-primary">
            Historial de la tarjeta ({tarjeta.auditoria.length})
          </summary>
          <ol className="mt-space-sm flex flex-col gap-2">
            {tarjeta.auditoria.map((e, i) => (
              <li key={i} className="font-body-sm text-body-sm text-on-surface">
                <span className="text-on-surface-variant">
                  {new Date(e.fecha).toLocaleString('es-BO', { dateStyle: 'short', timeStyle: 'short' })}
                </span>{' '}
                · <strong>{e.texto}</strong>
                {e.actor ? ` · ${e.actor}` : ''}
                {e.detalle ? <span className="block text-on-surface-variant">{e.detalle}</span> : null}
              </li>
            ))}
          </ol>
        </details>
      )}
    </section>
  )
}
