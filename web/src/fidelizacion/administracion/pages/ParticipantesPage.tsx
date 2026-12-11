import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { bs, num } from '../../../admin/format'
import { StatTile } from '../../../admin/components/ui'
import { ApiError } from '../../../api/client'
import { cargarRanking, cargarTicketsFuera, descargarCsv, type TicketsFuera } from '../datos/proveedor'
import { actualizarParametroConsulta } from '../datos/consulta'
import { ListaParticipantes } from '../components/ListaParticipantes'
import type { ParticipanteFidelizacion, RankingParticipantes } from '../datos/tipos'
import { boton, campo, Encabezado, Icono, Mensaje, panel, principal } from '../components/elementosPresentacion'

type EstadoCarga =
  | { estado: 'cargando' }
  | { estado: 'error' }
  | { estado: 'listo'; clave: string; datos: RankingParticipantes }

const REFRESCO_MS = 10_000
const TEXTO_ESTADO ={ ACTIVA: 'En curso', PAUSADA: 'En pausa', CERRADA: 'Cerrado' } as const

// Respaldo del día del sorteo: ranking completo y todas las compras en CSV (se abren en Excel).
// Con la campaña cerrada, además, la lista oficial de tickets para hacer el sorteo en el otro sistema.
function totalFuera(f: TicketsFuera) {
  return (f.sin_cedula ?? 0) + f.sin_fecha_nacimiento + f.menores
}

/** «2 sin cédula, 1 sin fecha de nacimiento y 3 de menores de 18»: solo los motivos que tienen tickets. */
function motivosFuera(f: TicketsFuera) {
  const partes = [
    f.sin_cedula ? `${f.sin_cedula} sin cédula` : '',
    f.sin_fecha_nacimiento ? `${f.sin_fecha_nacimiento} sin fecha de nacimiento` : '',
    f.menores ? `${f.menores} de menores de ${f.edad_minima}` : '',
  ].filter(Boolean)
  return partes.length > 1 ? `${partes.slice(0, -1).join(', ')} y ${partes[partes.length - 1]}` : partes[0]
}

function Exportar({ campaniaId, cerrada }: { campaniaId: string; cerrada: boolean }) {
  const [bajando, setBajando] = useState<'' | 'ranking' | 'compras' | 'tickets'>('')
  const [aviso, setAviso] = useState('')
  const [huella, setHuella] = useState('')
  const [fuera, setFuera] = useState<TicketsFuera | null>(null)
  useEffect(() => {
    let activo = true
    setFuera(null)
    cargarTicketsFuera(campaniaId).then((d) => activo && setFuera(d)).catch(() => undefined)
    return () => {
      activo = false
    }
  }, [campaniaId])
  async function bajar(tipo: 'ranking' | 'compras' | 'tickets') {
    setBajando(tipo)
    setAviso('')
    setHuella('')
    try {
      const sha = await descargarCsv(tipo, campaniaId)
      if (tipo === 'tickets') {
        setAviso('Lista oficial de tickets descargada. Anota la huella en el acta del sorteo; también quedó en el historial de la campaña.')
        setHuella(sha ?? '')
      } else {
        setAviso(tipo === 'ranking' ? 'Ranking descargado.' : 'Compras descargadas.')
      }
    } catch (err) {
      setAviso(err instanceof ApiError && err.status === 409 ? err.message : 'No se pudo descargar. Intenta de nuevo.')
    } finally {
      setBajando('')
    }
  }
  return (
    <section className={`${panel} mb-space-md flex flex-wrap items-center gap-space-sm p-space-md`} aria-label="Exportar a Excel">
      <p className="mr-auto max-w-md font-body-sm text-body-sm text-on-surface-variant">
        Descarga en CSV (se abre en Excel). En el ranking y las compras los correos y celulares salen ocultos.
        Cada descarga queda registrada.
      </p>
      <button type="button" className={boton} disabled={bajando !== ''} onClick={() => bajar('ranking')}>
        <Icono nombre="download" />{bajando === 'ranking' ? 'Descargando…' : 'Ranking (CSV)'}
      </button>
      <button type="button" className={boton} disabled={bajando !== ''} onClick={() => bajar('compras')}>
        <Icono nombre="receipt_long" />{bajando === 'compras' ? 'Descargando…' : 'Compras (CSV)'}
      </button>
      <button
        type="button"
        className={principal}
        disabled={bajando !== '' || !cerrada}
        title={cerrada ? undefined : 'Disponible cuando la campaña esté cerrada'}
        onClick={() => bajar('tickets')}
      >
        <Icono nombre="confirmation_number" />{bajando === 'tickets' ? 'Descargando…' : 'Tickets para el sorteo (CSV)'}
      </button>
      <p className="w-full font-label-sm text-label-sm text-on-surface-variant">
        {cerrada
          ? 'La lista de tickets lleva nombre, cédula y celular completos para identificar a quien gane: compártela solo con quien hace el sorteo.'
          : 'La lista oficial de tickets se habilita al cerrar la campaña, para que no cambie después.'}
      </p>
      {fuera && totalFuera(fuera) > 0 && (
        <p role="alert" className="w-full rounded-lg bg-error-container p-space-sm font-label-sm text-label-sm text-on-error-container">
          {totalFuera(fuera) === 1 ? '1 ticket queda' : `${totalFuera(fuera)} tickets quedan`} fuera de la lista oficial,
          de {fuera.cuentas} {fuera.cuentas === 1 ? 'persona' : 'personas'}: {motivosFuera(fuera)}.
          Ya recibieron su cupón: antes del corte, recepción puede completar los datos que faltan.
        </p>
      )}
      {aviso && <p role="status" className="w-full font-label-sm text-label-sm text-on-surface-variant">{aviso}</p>}
      {huella && <p className="w-full break-all font-label-sm text-label-sm text-on-surface">SHA-256: <code>{huella}</code></p>}
    </section>
  )
}

/** Ganador (sorteo cerrado) o quien va primero (sorteo en curso). */
function Podio({ datos, urlFicha }: { datos: RankingParticipantes; urlFicha: (id: string) => string }) {
  const cerrado = datos.campania?.estado === 'CERRADA'
  const primero: ParticipanteFidelizacion | undefined = cerrado
    ? datos.ganador ?? undefined
    : datos.participantes.find((p) => p.puesto === 1)
  // Sin puntos no hay participación: nadie «va primero» ni gana con 0 puntos.
  if (!primero || primero.puntos < 1) return null
  return (
    <section
      aria-label={cerrado ? 'Ganador del sorteo' : 'Va primero'}
      className="mb-space-md flex flex-wrap items-center gap-space-md rounded-xl bg-primary p-space-md text-on-primary"
    >
      <span className="grid size-12 shrink-0 place-items-center rounded-full bg-tertiary-container text-on-tertiary-container">
        <span className="material-symbols-outlined text-[28px]" aria-hidden="true">emoji_events</span>
      </span>
      <div className="min-w-0 flex-1">
        <p className="font-label-sm text-label-sm uppercase tracking-[0.12em] text-on-primary/75">
          {cerrado ? 'Ganador del sorteo' : 'Va primero (el sorteo sigue en curso)'}
        </p>
        <p className="font-headline-md text-headline-md">{primero.nombre}</p>
        <p className="font-body-sm text-body-sm text-on-primary/85">
          {num(primero.puntos)} punto{primero.puntos === 1 ? '' : 's'} · {bs(primero.montoAprobadoBs)} en compras · {primero.codigo}
        </p>
        {datos.empateEnPuntos && (
          <p className="mt-1 font-body-sm text-body-sm text-on-primary/85">
            Empate en puntos con el 2.º puesto: {datos.desempate.split('. ').slice(1).join('. ')}
          </p>
        )}
      </div>
      <Link to={urlFicha(primero.id)} className="inline-flex min-h-11 items-center gap-1 rounded-lg bg-white px-space-md font-label-md text-label-md text-primary hover:bg-white/90">
        Ver ficha <Icono nombre="chevron_right" />
      </Link>
    </section>
  )
}

export default function ParticipantesPage() {
  const [params, setParams] = useSearchParams()
  const buscador = useRef<HTMLFormElement>(null)
  const [estado, setEstado] = useState<EstadoCarga>({ estado: 'cargando' })

  const query = params.get('q') ?? ''
  const campania = params.get('campania') ?? ''
  const pagina = Math.max(1, Number(params.get('pagina')) || 1)
  const clave = `${campania}|${query}|${pagina}`
  const [vuelta, setVuelta] = useState(0)
  const [actualizado, setActualizado] = useState<Date | null>(null)

  // Tiempo real: cada 10 s mientras la pestaña está a la vista, y al instante cuando el admin vuelve a ella.
  useEffect(() => {
    const visible = () => document.visibilityState === 'visible'
    const reloj = setInterval(() => visible() && setVuelta((v) => v + 1), REFRESCO_MS)
    const alVolver = () => visible() && setVuelta((v) => v + 1)
    document.addEventListener('visibilitychange', alVolver)
    return () => {
      clearInterval(reloj)
      document.removeEventListener('visibilitychange', alVolver)
    }
  }, [])

  useEffect(() => {
    let activo = true
    cargarRanking({ campania, q: query, pagina })
      .then((datos) => {
        if (!activo) return
        setEstado({ estado: 'listo', clave, datos })
        setActualizado(new Date())
      })
      // Si falla una actualización de fondo, se queda la tabla que ya se ve (no se borra la pantalla).
      .catch(() => activo && setEstado((previo) => (previo.estado === 'listo' && previo.clave === clave ? previo : { estado: 'error' })))
    return () => {
      activo = false
    }
  }, [campania, query, pagina, clave, vuelta])

  const datos = estado.estado === 'listo' ? estado.datos : null
  const actualizando = estado.estado === 'listo' && estado.clave !== clave

  function cambiar(nombre: string, valor: string) {
    setParams((actuales) => actualizarParametroConsulta(actuales, nombre, valor))
  }
  function buscar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    cambiar('q', String(new FormData(event.currentTarget).get('buscar') ?? '').trim())
  }
  function limpiar() {
    buscador.current?.reset()
    cambiar('q', '')
  }
  function irPagina(nueva: number) {
    setParams((actuales) => {
      const siguientes = new URLSearchParams(actuales)
      if (nueva <= 1) siguientes.delete('pagina')
      else siguientes.set('pagina', String(nueva))
      return siguientes
    })
  }
  function ficha(id: string) {
    const enlace = new URLSearchParams(params)
    if (datos?.campania) enlace.set('campania', datos.campania.id)
    return `/fidelizacion/participantes/${encodeURIComponent(id)}?${enlace}`
  }

  return (
    <>
      <Encabezado
        titulo="Participantes y ranking"
        descripcion="Quién tiene más puntos en el sorteo. El primero del ranking es el ganador."
        ejemplo={false}
      />
      {estado.estado === 'cargando' && <Mensaje titulo="Cargando participantes…" />}
      {estado.estado === 'error' && (
        <Mensaje error titulo="No se pudieron cargar los participantes">
          Recarga la página para volver a intentarlo.
        </Mensaje>
      )}
      {datos && !datos.campania && (
        <Mensaje titulo="Todavía no hay sorteos">
          Lanza un sorteo en <Link className="text-primary underline" to="/fidelizacion/campanias">Campañas del sorteo</Link> para
          empezar a sumar participantes.
        </Mensaje>
      )}
      {datos?.campania && (
        <div aria-busy={actualizando}>
          <section className={`${panel} mb-space-md flex flex-wrap items-end justify-between gap-space-md p-space-md`} aria-label="Sorteo">
            <label className="flex min-w-60 flex-col gap-1.5 font-label-md text-label-md text-on-surface-variant">
              Sorteo
              <select aria-label="Sorteo" className={campo} value={datos.campania.id} onChange={(e) => cambiar('campania', e.target.value)}>
                {datos.campanias.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.nombre}{c.estado ? ` · ${TEXTO_ESTADO[c.estado]}` : ''}
                  </option>
                ))}
              </select>
            </label>
            <div className="max-w-xl">
              <p className="font-body-sm text-body-sm text-on-surface-variant">{datos.desempate}</p>
              {actualizado && (
                <p className="mt-1 flex items-center gap-1.5 font-label-sm text-label-sm text-on-surface-variant">
                  <span className="size-2 rounded-full bg-tertiary motion-safe:animate-pulse" aria-hidden="true" />
                  En vivo · actualizado a las {actualizado.toLocaleTimeString('es-BO')}
                </p>
              )}
            </div>
          </section>

          <Exportar campaniaId={datos.campania.id} cerrada={datos.campania.estado === 'CERRADA'} />

          <Podio datos={datos} urlFicha={ficha} />

          <div className="mb-space-md grid grid-cols-[repeat(auto-fit,minmax(160px,1fr))] gap-space-md" aria-label="Resumen del sorteo">
            <StatTile label="Participantes" value={datos.resumen.participantes} formato={num} />
            <StatTile label="Puntos (participaciones)" value={datos.resumen.puntos} formato={num} />
            <StatTile label="Monto aprobado" value={datos.resumen.montoBs} formato={bs} />
          </div>

          <section className={`${panel} mb-space-md p-space-md`} aria-label="Buscar participantes">
            <form ref={buscador} key={query} onSubmit={buscar} role="search" className="flex flex-col gap-1.5">
              <label htmlFor="buscar-participante" className="font-label-md text-label-md text-on-surface-variant">
                Buscar participante
              </label>
              <div className="flex flex-wrap gap-2">
                <div className="relative min-w-0 flex-1">
                  <span className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-on-surface-variant">
                    <Icono nombre="search" />
                  </span>
                  <input id="buscar-participante" name="buscar" type="search" defaultValue={query}
                    placeholder="Nombre, correo, celular o código" className={`${campo} w-full pl-10`} />
                </div>
                <button className={principal} type="submit">Buscar</button>
                {query && (
                  <button type="button" className="min-h-10 rounded px-2 text-body-sm text-primary hover:underline" onClick={limpiar}>
                    Ver todos
                  </button>
                )}
              </div>
            </form>
            {query && (
              <p className="mt-space-sm text-body-sm text-on-surface-variant" aria-live="polite">
                {num(datos.total)} resultado{datos.total === 1 ? '' : 's'} para <strong className="font-semibold text-on-surface">“{query}”</strong>.
                El puesto es el de todo el sorteo.
              </p>
            )}
          </section>

          {datos.resumen.participantes === 0 ? (
            <Mensaje titulo="Aún nadie suma puntos en este sorteo">
              Cuando un local apruebe la primera compra, el participante aparece aquí.
            </Mensaje>
          ) : (
            <ListaParticipantes
              participantes={datos.participantes}
              pagina={datos.pagina}
              paginas={datos.paginas}
              total={datos.total}
              cambiarPagina={irPagina}
              limpiarFiltros={limpiar}
              urlFicha={ficha}
            />
          )}
        </div>
      )}
    </>
  )
}
