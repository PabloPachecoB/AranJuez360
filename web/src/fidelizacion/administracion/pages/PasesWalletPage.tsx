import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, qs } from '../../../api/client'
import { boton, campo, Encabezado, Icono, Mensaje, Paginacion, panel, td, th } from '../components/elementosPresentacion'

// Pantalla «Pases Wallet» (backend/sorteo/pases_admin.py): cada tarjeta guardada en Google o Apple Wallet y si
// muestra lo último. Reintentar solo la devuelve a la cola; la publica el trabajador sincronizar_pases.

type Estado = 'PENDIENTE' | 'SINCRONIZADO' | 'ERROR'
type Plataforma = 'GOOGLE' | 'APPLE'

interface Fila {
  id: number
  cuenta_id: number
  nombre: string
  plataforma: Plataforma
  estado: Estado
  sincronizado_en: string | null
  intentos: number
  error: string
  proximo_intento: string | null
}

type Conteo = Record<'pendiente' | 'sincronizado' | 'error' | 'sin_emitir', number>

interface Respuesta {
  resumen: { google: Conteo; apple: Conteo }
  total: number
  pagina: number
  paginas: number
  resultados: Fila[]
}

const TEXTO: Record<Estado, string> = { SINCRONIZADO: 'Al día', PENDIENTE: 'En cola', ERROR: 'Con error' }
const COLOR: Record<Estado, string> = {
  SINCRONIZADO: 'bg-secondary-container text-on-secondary-container',
  PENDIENTE: 'bg-surface-container text-on-surface-variant',
  ERROR: 'bg-error-container text-on-error-container',
}

export default function PasesWalletPage() {
  const [filtros, setFiltros] = useState({ estado: '', plataforma: '', q: '', pagina: 1 })
  const [busqueda, setBusqueda] = useState('')
  const [datos, setDatos] = useState<Respuesta | null>(null)
  const [error, setError] = useState(false)
  const [aviso, setAviso] = useState('')
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let activo = true
    api<Respuesta>(`/sorteo/admin/pases/${qs({ ...filtros, pagina: filtros.pagina > 1 ? filtros.pagina : '' })}`)
      .then((r) => {
        if (!activo) return
        setDatos(r)
        setError(false)
      })
      .catch(() => activo && setError(true))
    return () => {
      activo = false
    }
  }, [filtros, version])

  async function reintentar(fila: Fila) {
    try {
      await api(`/sorteo/admin/pases/${fila.id}/reintentar/`, { method: 'POST' })
      setAviso(`El pase de ${fila.nombre} volvió a la cola: se actualizará en los próximos minutos.`)
    } catch (err) {
      setAviso(err instanceof ApiError ? err.message : 'No se pudo reintentar.')
    }
    setVersion((v) => v + 1)
  }

  async function reintentarTodos() {
    const r = await api<{ reintentados: number }>('/sorteo/admin/pases/reintentar/', { method: 'POST' })
    setAviso(`${r.reintentados} pase(s) con error volvieron a la cola.`)
    setVersion((v) => v + 1)
  }

  function buscar(e: FormEvent) {
    e.preventDefault()
    setFiltros((f) => ({ ...f, q: busqueda.trim(), pagina: 1 }))
  }

  const errores = datos ? datos.resumen.google.error + datos.resumen.apple.error : 0

  return (
    <>
      <Encabezado
        titulo="Pases Wallet"
        descripcion="Las tarjetas del sorteo guardadas en Google Wallet y Apple Wallet, y si ya muestran los puntos de hoy."
        ejemplo={false}
      />
      {datos && (
        <div className="mb-space-md grid grid-cols-1 gap-space-md sm:grid-cols-2">
          {(['google', 'apple'] as const).map((p) => {
            const c = datos.resumen[p]
            return (
              <section key={p} className={`${panel} p-space-md`} aria-label={p === 'google' ? 'Google Wallet' : 'Apple Wallet'}>
                <h2 className="mb-space-sm font-headline-sm text-headline-sm text-on-surface">
                  {p === 'google' ? 'Google Wallet' : 'Apple Wallet'}
                </h2>
                <p className="font-body-md text-body-md text-on-surface">
                  <strong>{c.sincronizado}</strong> al día · <strong>{c.pendiente}</strong> en cola ·{' '}
                  <strong className={c.error ? 'text-error' : ''}>{c.error}</strong> con error
                </p>
              </section>
            )
          })}
        </div>
      )}

      {aviso && (
        <p role="status" className="mb-space-md rounded-lg bg-secondary-container px-space-md py-space-sm font-body-md text-body-md text-on-secondary-container">
          {aviso}
        </p>
      )}

      <div className={`${panel} mb-space-md flex flex-wrap items-end gap-space-sm p-space-md`}>
        <label className="flex flex-col gap-1 font-label-md text-label-md text-on-surface-variant">
          Estado
          <select className={campo} value={filtros.estado} onChange={(e) => setFiltros((f) => ({ ...f, estado: e.target.value, pagina: 1 }))}>
            <option value="">Todos</option>
            <option value="ERROR">Con error</option>
            <option value="PENDIENTE">En cola</option>
            <option value="SINCRONIZADO">Al día</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 font-label-md text-label-md text-on-surface-variant">
          Wallet
          <select className={campo} value={filtros.plataforma} onChange={(e) => setFiltros((f) => ({ ...f, plataforma: e.target.value, pagina: 1 }))}>
            <option value="">Google y Apple</option>
            <option value="GOOGLE">Google Wallet</option>
            <option value="APPLE">Apple Wallet</option>
          </select>
        </label>
        <form onSubmit={buscar} className="flex flex-1 items-end gap-space-sm">
          <label className="flex min-w-48 flex-1 flex-col gap-1 font-label-md text-label-md text-on-surface-variant">
            Buscar por nombre, correo o código
            <input className={campo} value={busqueda} onChange={(e) => setBusqueda(e.target.value)} />
          </label>
          <button type="submit" className={boton}><Icono nombre="search" />Buscar</button>
        </form>
        {errores > 0 && (
          <button type="button" className={boton} onClick={reintentarTodos}>
            <Icono nombre="refresh" />Reintentar todos los con error ({errores})
          </button>
        )}
      </div>

      {error && <Mensaje error titulo="No se pudieron cargar los pases">Recarga la página para volver a intentarlo.</Mensaje>}
      {datos && datos.total === 0 && (
        <Mensaje titulo="No hay pases con estos filtros">Cuando un cliente guarda su tarjeta en la Wallet, aparece aquí.</Mensaje>
      )}
      {datos && datos.total > 0 && (
        <section className={panel} aria-label="Lista de pases">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left">
              <thead>
                <tr>
                  <th className={th}>Cliente</th>
                  <th className={th}>Wallet</th>
                  <th className={th}>Estado</th>
                  <th className={th}>Última actualización</th>
                  <th className={th}><span className="sr-only">Acciones</span></th>
                </tr>
              </thead>
              <tbody>
                {datos.resultados.map((f) => (
                  <tr key={f.id}>
                    <td className={td}>
                      <Link className="font-body-md text-body-md text-primary hover:underline" to={`/fidelizacion/participantes/${f.cuenta_id}`}>
                        {f.nombre}
                      </Link>
                    </td>
                    <td className={`${td} font-body-sm text-body-sm`}>{f.plataforma === 'GOOGLE' ? 'Google' : 'Apple'}</td>
                    <td className={td}>
                      <span className={`rounded-full px-2.5 py-1 font-label-sm text-label-sm ${COLOR[f.estado]}`}>{TEXTO[f.estado]}</span>
                      {f.error && <span className="mt-1 block max-w-xs font-body-sm text-body-sm text-error">{f.error}</span>}
                      {f.proximo_intento && (
                        <span className="mt-1 block font-body-sm text-body-sm text-on-surface-variant">
                          Google pidió esperar: se reintenta solo a las{' '}
                          {new Date(f.proximo_intento).toLocaleTimeString('es-BO', { hour: '2-digit', minute: '2-digit' })}
                        </span>
                      )}
                    </td>
                    <td className={`${td} font-body-sm text-body-sm text-on-surface-variant`}>
                      {f.sincronizado_en ? new Date(f.sincronizado_en).toLocaleString('es-BO', { dateStyle: 'short', timeStyle: 'short' }) : '—'}
                    </td>
                    <td className={`${td} text-right`}>
                      {f.estado === 'ERROR' && (
                        <button type="button" className={boton} onClick={() => reintentar(f)}>Reintentar</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Paginacion pagina={datos.pagina} paginas={datos.paginas} total={datos.total} tamano={50} etiqueta="pases"
            cambiar={(n) => setFiltros((f) => ({ ...f, pagina: n }))} />
        </section>
      )}
    </>
  )
}
