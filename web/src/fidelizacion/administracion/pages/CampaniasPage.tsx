import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { api, ApiError } from '../../../api/client'
import { boton, campo, Encabezado, Icono, panel, principal } from '../components/elementosPresentacion'

// Campañas del Sorteo Paseo. Todas las reglas viven en el servidor (backend/sorteo/campanias.py):
// esta pantalla solo muestra las acciones que el servidor permite y explica qué pasa con cada una.

type EstadoCampania = 'BORRADOR' | 'ACTIVA' | 'PAUSADA' | 'CERRADA'
type Accion = 'editar' | 'eliminar' | 'lanzar' | 'renombrar' | 'pausar' | 'reanudar' | 'extender' | 'cerrar'

interface Evento {
  tipo: string
  texto: string
  actor: string
  detalle: string
  creado_en: string
}

interface Campania {
  id: number
  nombre: string
  estado: EstadoCampania
  bs_por_punto: string
  inicio: string | null
  cierre: string | null
  fecha_sorteo: string | null
  horarios_validacion: { desde: string; hasta: string }[]
  hora_cierre_validacion: string
  puede_configurar_horarios: boolean
  lanzada_en: string | null
  lanzada_por: string | null
  dias_para_cierre: number | null
  acciones: Accion[]
  faltan_para_lanzar: string[]
  cierre_anticipado: boolean
  eventos: Evento[]
}

type ConteoPases = Record<'sin_emitir' | 'pendiente' | 'sincronizado' | 'error', number>

interface Panel {
  hoy: string
  campanias: Campania[]
  pases: { google: ConteoPases; apple: ConteoPases }
  pases_emitidos: number
}

type Dialogo =
  | { tipo: 'nueva' }
  | { tipo: 'editar' | 'renombrar' | 'lanzar' | 'pausar' | 'reanudar' | 'extender' | 'cerrar' | 'eliminar' | 'horarios'; campania: Campania }

const RUTA = '/sorteo/admin/campanias/'

const ESTADOS: Record<EstadoCampania, { texto: string; clase: string; icono: string }> = {
  BORRADOR: { texto: 'Borrador', clase: 'bg-primary-fixed text-on-primary-fixed-variant', icono: 'edit_note' },
  ACTIVA: { texto: 'En curso', clase: 'bg-tertiary-container text-on-tertiary-container', icono: 'play_circle' },
  PAUSADA: { texto: 'En pausa', clase: 'bg-secondary-container text-on-secondary-container', icono: 'pause_circle' },
  CERRADA: { texto: 'Cerrado', clase: 'bg-surface-container text-on-surface-variant', icono: 'lock' },
}

const peligro =
  'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-error/50 px-space-md py-2 font-label-sm text-label-sm text-error transition-colors hover:bg-error-container/50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-error disabled:cursor-not-allowed disabled:opacity-40'

function fecha(iso: string | null, conAnio = true) {
  if (!iso) return 'Sin fecha'
  const d = new Date(`${iso.slice(0, 10)}T12:00:00`)
  return d.toLocaleDateString('es-BO', { day: 'numeric', month: 'short', ...(conAnio ? { year: 'numeric' } : {}) })
}

function fechaHora(iso: string) {
  return new Date(iso).toLocaleString('es-BO', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
}

function monto(valor: string) {
  const n = Number(valor)
  return Number.isInteger(n) ? String(n) : n.toFixed(2).replace('.', ',')
}

function Chip({ estado }: { estado: EstadoCampania }) {
  const e = ESTADOS[estado]
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-1 font-label-sm text-label-sm font-semibold ${e.clase}`}>
      <Icono nombre={e.icono} />
      {e.texto}
    </span>
  )
}

/** Ventana modal accesible (elemento <dialog>: Esc la cierra y el foco queda dentro). */
function Ventana({ titulo, children, onCerrar, desplazable = false }: { titulo: string; children: ReactNode; onCerrar: () => void; desplazable?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  // Sin cleanup que llame close(): dispararía onClose (y en modo estricto cerraría la ventana recién abierta).
  // Al desmontarse, el <dialog> sale del DOM y el modo modal termina solo.
  useEffect(() => {
    const dialogo = ref.current
    if (dialogo && !dialogo.open) dialogo.showModal()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-label={titulo}
      onClose={onCerrar}
      className={`m-auto w-[min(34rem,calc(100vw-2rem))] rounded-2xl bg-surface-container-lowest p-0 text-on-surface shadow-2xl backdrop:bg-on-surface/40 ${desplazable ? 'max-h-[calc(100dvh-2rem)] overflow-hidden open:flex open:flex-col' : ''}`}
    >
      <div className="flex shrink-0 items-start justify-between gap-space-sm border-b border-outline-variant/40 px-space-lg py-space-md">
        <h2 className="font-headline-sm text-headline-sm">{titulo}</h2>
        <button type="button" aria-label="Cerrar" className="grid size-10 place-items-center rounded-lg hover:bg-surface-container-low" onClick={onCerrar}>
          <Icono nombre="close" />
        </button>
      </div>
      <div className={`px-space-lg py-space-md ${desplazable ? 'min-h-0 overflow-y-auto' : ''}`}>{children}</div>
    </dialog>
  )
}

function Campo({ etiqueta, ayuda, error, children }: { etiqueta: string; ayuda?: string; error?: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="font-label-md text-label-md font-semibold text-on-surface">{etiqueta}</span>
      {children}
      {ayuda && !error && <span className="font-body-sm text-body-sm text-on-surface-variant">{ayuda}</span>}
      {error && <span className="font-body-sm text-body-sm text-error">{error}</span>}
    </label>
  )
}

function errorDe(fields: Record<string, unknown>, nombre: string) {
  const v = fields[nombre]
  return Array.isArray(v) ? String(v[0]) : typeof v === 'string' ? v : undefined
}

// --- Formularios ----------------------------------------------------------------------------------------

function FormCampania({ campania, soloNombre, onListo, onCerrar }: {
  campania?: Campania
  soloNombre?: boolean
  onListo: (mensaje: string) => void
  onCerrar: () => void
}) {
  const [datos, setDatos] = useState({
    nombre: campania?.nombre ?? '',
    bs_por_punto: campania ? monto(campania.bs_por_punto) : '200',
    inicio: campania?.inicio ?? '',
    cierre: campania?.cierre ?? '',
    fecha_sorteo: campania?.fecha_sorteo ?? '',
  })
  const [errores, setErrores] = useState<Record<string, unknown>>({})
  const [enviando, setEnviando] = useState(false)
  const poner = (clave: keyof typeof datos) => (e: { target: { value: string } }) => setDatos({ ...datos, [clave]: e.target.value })

  async function guardar(e: FormEvent) {
    e.preventDefault()
    setEnviando(true)
    setErrores({})
    const cuerpo = soloNombre
      ? { nombre: datos.nombre }
      : { ...datos, bs_por_punto: datos.bs_por_punto.replace(',', '.'), inicio: datos.inicio || null, cierre: datos.cierre || null, fecha_sorteo: datos.fecha_sorteo || null }
    try {
      await api(campania ? `${RUTA}${campania.id}/` : RUTA, { method: campania ? 'PATCH' : 'POST', body: cuerpo })
      onListo(campania ? 'Cambios guardados.' : 'Borrador creado. Revísalo y lánzalo cuando esté listo.')
    } catch (err) {
      setErrores(err instanceof ApiError ? { ...err.fields, general: err.message } : { general: 'No se pudo guardar.' })
    } finally {
      setEnviando(false)
    }
  }

  return (
    <form onSubmit={guardar} className="flex flex-col gap-space-md">
      <Campo etiqueta="Nombre del sorteo" error={errorDe(errores, 'nombre')}>
        <input className={campo} value={datos.nombre} onChange={poner('nombre')} placeholder="Ej.: Sorteo de verano 2027" required />
      </Campo>
      {!soloNombre && (
        <>
          <Campo etiqueta="Bs en compras por cada punto" error={errorDe(errores, 'bs_por_punto')}
            ayuda={`Cada Bs ${datos.bs_por_punto || '…'} en compras aprobadas = 1 punto y 1 participación. Queda fijo al lanzarlo.`}>
            <input className={campo} inputMode="decimal" value={datos.bs_por_punto} onChange={poner('bs_por_punto')} required />
          </Campo>
          <div className="grid gap-space-md sm:grid-cols-3">
            <Campo etiqueta="Inicio" ayuda="Vacío: el día que lo lances." error={errorDe(errores, 'inicio')}>
              <input type="date" className={campo} value={datos.inicio} onChange={poner('inicio')} />
            </Campo>
            <Campo etiqueta="Cierre" ayuda="Último día de compras." error={errorDe(errores, 'cierre')}>
              <input type="date" className={campo} value={datos.cierre} onChange={poner('cierre')} />
            </Campo>
            <Campo etiqueta="Fecha del sorteo" error={errorDe(errores, 'fecha_sorteo')}>
              <input type="date" className={campo} value={datos.fecha_sorteo} onChange={poner('fecha_sorteo')} />
            </Campo>
          </div>
        </>
      )}
      {typeof errores.general === 'string' && <p role="alert" className="font-body-sm text-body-sm text-error">{errores.general}</p>}
      <div className="flex justify-end gap-space-sm">
        <button type="button" className={boton} onClick={onCerrar}>Cancelar</button>
        <button type="submit" className={principal} disabled={enviando}>{campania ? 'Guardar' : 'Crear borrador'}</button>
      </div>
    </form>
  )
}

function FormHorario({ campania, onListo, onCerrar }: {
  campania: Campania; onListo: (mensaje: string) => void; onCerrar: () => void
}) {
  const [limitar, setLimitar] = useState(campania.horarios_validacion.length > 0)
  const [franjas, setFranjas] = useState(campania.horarios_validacion.length ? campania.horarios_validacion : [
    { desde: '10:00', hasta: '12:00' }, { desde: '14:00', hasta: '23:00' },
  ])
  const [corte, setCorte] = useState(campania.hora_cierre_validacion)
  const [motivo, setMotivo] = useState('')
  const [error, setError] = useState('')
  const [enviando, setEnviando] = useState(false)
  async function guardar(e: FormEvent) {
    e.preventDefault()
    setEnviando(true)
    setError('')
    try {
      await api(`${RUTA}${campania.id}/horarios/`, { method: 'POST', body: {
        horarios_validacion: limitar ? franjas : [], hora_cierre_validacion: corte, motivo,
      } })
      onListo('Horario de validación guardado. La tarjeta y Wallet siguen disponibles.')
    } catch (err) {
      setError(err instanceof ApiError ? Object.values(err.fields).flat().join(' ') || err.message : 'No se pudo guardar el horario.')
    } finally { setEnviando(false) }
  }
  function cambiar(i: number, clave: 'desde' | 'hasta', valor: string) {
    setFranjas(franjas.map((f, n) => n === i ? { ...f, [clave]: valor } : f))
  }
  return (
    <form onSubmit={guardar} className="flex flex-col gap-space-md">
      <p className="font-body-sm text-body-sm text-on-surface-variant">
        Hora de Bolivia · America/La_Paz. Estos horarios se repiten todos los días y controlan la aprobación de facturas.
        Los clientes pueden consultar su tarjeta y subir facturas fuera de horario mientras la campaña reciba envíos.
      </p>
      <label className="flex min-h-11 items-center gap-space-sm font-label-md text-label-md">
        <input type="checkbox" checked={limitar} onChange={(e) => setLimitar(e.target.checked)} />
        Limitar a franjas diarias
      </label>
      {limitar ? <div className="flex flex-col gap-space-sm">
        {franjas.map((f, i) => <fieldset key={i} className="rounded-lg bg-surface-container-low p-space-sm">
          <legend className="font-label-sm text-label-sm">Franja {i + 1}</legend>
          <div className="grid grid-cols-2 gap-space-sm">
            <Campo etiqueta={`Desde · franja ${i + 1}`}><input type="time" required className={`${campo} min-w-0`} value={f.desde} onChange={(e) => cambiar(i, 'desde', e.target.value)} /></Campo>
            <Campo etiqueta={`Hasta · franja ${i + 1}`}><input type="time" required className={`${campo} min-w-0`} value={f.hasta} onChange={(e) => cambiar(i, 'hasta', e.target.value)} /></Campo>
          </div>
          {franjas.length > 1 && <button type="button" className={boton} onClick={() => setFranjas(franjas.filter((_, n) => n !== i))}>Quitar franja {i + 1}</button>}
        </fieldset>)}
        {franjas.length < 4 && <button type="button" className={boton} onClick={() => setFranjas([...franjas, { desde: '', hasta: '' }])}>Añadir franja</button>}
      </div> : <p className="font-body-sm text-body-sm text-on-surface-variant">Sin restricción diaria: se puede validar a cualquier hora hasta el corte definitivo.</p>}
      <Campo etiqueta="Corte el día del sorteo" ayuda={`El ${fecha(campania.fecha_sorteo)} a esta hora deja de emitir tickets. Define el corte antes de realizar el sorteo; una vez vencido no se puede reabrir.`}>
        <input type="time" required className={campo} value={corte} onChange={(e) => setCorte(e.target.value)} />
      </Campo>
      <Campo etiqueta="Motivo del cambio" ayuda="Queda en el historial con tu usuario.">
        <input required minLength={5} maxLength={100} className={campo} value={motivo} onChange={(e) => setMotivo(e.target.value)} />
      </Campo>
      {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
      <div className="flex justify-end gap-space-sm">
        <button type="button" className={boton} onClick={onCerrar}>Cancelar</button>
        <button type="submit" className={principal} disabled={enviando}>{enviando ? 'Guardando…' : 'Guardar horario'}</button>
      </div>
    </form>
  )
}

function resumenHorario(c: Campania) {
  return `${c.horarios_validacion.map((f) => `${f.desde}–${f.hasta}`).join(' y ') || 'Sin restricción diaria'} · Corte del sorteo: ${c.hora_cierre_validacion} · Hora de Bolivia`
}

const TEXTOS: Record<'lanzar' | 'pausar' | 'reanudar' | 'extender' | 'cerrar' | 'eliminar', { titulo: string; boton: string; puntos: (c: Campania) => string[] }> = {
  lanzar: {
    titulo: 'Lanzar sorteo',
    boton: 'Lanzar sorteo',
    puntos: (c) => [
      `La regla queda fija: Bs ${monto(c.bs_por_punto)} = 1 punto. Para otra regla habrá que crear otra campaña.`,
      'Todos los clientes empiezan este sorteo con 0 puntos.',
      'Las tarjetas Wallet se actualizan solas en los próximos minutos.',
    ],
  },
  pausar: {
    titulo: 'Poner en pausa',
    boton: 'Pausar sorteo',
    puntos: () => [
      'Mientras está en pausa, las compras no suman puntos.',
      'Las tarjetas Wallet muestran «En pausa».',
      'Puedes reanudarlo cuando quieras, antes de la fecha de cierre.',
    ],
  },
  reanudar: {
    titulo: 'Reanudar sorteo',
    boton: 'Reanudar',
    puntos: () => ['Las compras vuelven a sumar puntos.', 'Las tarjetas Wallet vuelven a mostrar la fecha del sorteo.'],
  },
  extender: {
    titulo: 'Extender fechas',
    boton: 'Guardar fechas nuevas',
    puntos: () => ['Solo se puede alargar: el cierre y el sorteo nunca se adelantan.', 'La regla de Bs por punto no cambia.'],
  },
  cerrar: {
    titulo: 'Cerrar sorteo',
    boton: 'Cerrar sorteo',
    puntos: () => [
      'No se puede deshacer: un sorteo cerrado no se vuelve a abrir.',
      'Los clientes ven «Sorteo terminado» con sus puntos finales y guardan su tarjeta para el próximo.',
      'Mientras no haya otro sorteo en curso, nadie puede crear tarjetas nuevas.',
    ],
  },
  eliminar: {
    titulo: 'Eliminar borrador',
    boton: 'Eliminar',
    puntos: () => ['El borrador se borra. Nunca fue visible para los clientes.'],
  },
}

function FormAccion({ accion, campania, onListo, onCerrar }: {
  accion: keyof typeof TEXTOS
  campania: Campania
  onListo: (panel: Panel | null, mensaje: string) => void
  onCerrar: () => void
}) {
  const t = TEXTOS[accion]
  const pideMotivo = accion === 'pausar' || accion === 'extender' || (accion === 'cerrar' && campania.cierre_anticipado)
  const [motivo, setMotivo] = useState('')
  const [cierre, setCierre] = useState(campania.cierre ?? '')
  const [sorteo, setSorteo] = useState(campania.fecha_sorteo ?? '')
  const mismasFechas = accion === 'extender' && cierre === (campania.cierre ?? '') && sorteo === (campania.fecha_sorteo ?? '')
  const [entiendo, setEntiendo] = useState(accion !== 'cerrar')
  const [errores, setErrores] = useState<Record<string, unknown>>({})
  const [enviando, setEnviando] = useState(false)

  async function confirmar(e: FormEvent) {
    e.preventDefault()
    if (enviando || mismasFechas) return
    setEnviando(true)
    setErrores({})
    try {
      if (accion === 'eliminar') {
        await api(`${RUTA}${campania.id}/`, { method: 'DELETE' })
        onListo(null, `Se eliminó el borrador «${campania.nombre}».`)
        return
      }
      const cuerpo = accion === 'extender' ? { motivo, cierre: cierre || null, fecha_sorteo: sorteo || null } : { motivo }
      const panel = await api<Panel>(`${RUTA}${campania.id}/${accion}/`, { method: 'POST', body: cuerpo })
      const hechos = { lanzar: 'lanzado', pausar: 'en pausa', reanudar: 'reanudado', extender: 'extendido', cerrar: 'cerrado' }
      onListo(panel, `Sorteo ${hechos[accion]}. Las tarjetas Wallet se actualizan solas en los próximos minutos.`)
    } catch (err) {
      const hayErrorVisible = err instanceof ApiError && ['cierre', 'fecha_sorteo', 'motivo'].some(k => errorDe(err.fields, k))
      setErrores(err instanceof ApiError ? { ...err.fields, general: hayErrorVisible ? undefined : err.message } : { general: 'No se pudo completar.' })
    } finally {
      setEnviando(false)
    }
  }

  return (
    <form onSubmit={confirmar} className="flex flex-col gap-space-md">
      <p className="font-body-md text-body-md">
        <strong>{campania.nombre}</strong> · Bs {monto(campania.bs_por_punto)} = 1 punto
      </p>
      <ul className="flex flex-col gap-space-xs">
        {t.puntos(campania).map((p) => (
          <li key={p} className="flex gap-space-xs font-body-md text-body-md text-on-surface-variant">
            <span className="text-secondary"><Icono nombre="info" /></span>
            {p}
          </li>
        ))}
      </ul>
      {accion === 'extender' && (
        <div className="grid gap-space-md sm:grid-cols-2">
          <Campo etiqueta="Nuevo cierre" error={errorDe(errores, 'cierre')}>
            <input type="date" className={campo} value={cierre} min={campania.cierre ?? undefined} onChange={(e) => setCierre(e.target.value)} />
          </Campo>
          <Campo etiqueta="Nueva fecha del sorteo" error={errorDe(errores, 'fecha_sorteo')}>
            <input type="date" className={campo} value={sorteo} min={campania.fecha_sorteo ?? undefined} onChange={(e) => setSorteo(e.target.value)} />
          </Campo>
        </div>
      )}
      {pideMotivo && (
        <Campo etiqueta="Motivo" ayuda="Queda en el historial con tu nombre." error={errorDe(errores, 'motivo')}>
          <textarea className={`${campo} min-h-20`} value={motivo} onChange={(e) => setMotivo(e.target.value)} required minLength={5} maxLength={250}
            placeholder={accion === 'cerrar' ? 'Ej.: cambio de reglas para el próximo sorteo' : 'Ej.: revisión de comprobantes'} />
        </Campo>
      )}
      {accion === 'cerrar' && (
        <label className="flex items-start gap-space-sm font-body-md text-body-md">
          <input type="checkbox" className="mt-1 size-5 accent-primary" checked={entiendo} onChange={(e) => setEntiendo(e.target.checked)} />
          Entiendo que este sorteo no se puede volver a abrir.
        </label>
      )}
      {typeof errores.general === 'string' && <p role="alert" className="font-body-sm text-body-sm text-error">{errores.general}</p>}
      <div className="flex justify-end gap-space-sm">
        <button type="button" className={boton} onClick={onCerrar}>Cancelar</button>
        <button type="submit" className={accion === 'cerrar' || accion === 'eliminar' ? peligro : principal} disabled={enviando || !entiendo || mismasFechas}>
          {t.boton}
        </button>
      </div>
    </form>
  )
}

// --- Piezas del panel ------------------------------------------------------------------------------------

const PASOS: { estado: EstadoCampania; titulo: string; texto: string }[] = [
  { estado: 'BORRADOR', titulo: 'Borrador', texto: 'Se prepara: nombre, Bs por punto y fechas. Nadie lo ve.' },
  { estado: 'ACTIVA', titulo: 'En curso', texto: 'Las compras suman puntos. La regla queda fija.' },
  { estado: 'PAUSADA', titulo: 'En pausa (opcional)', texto: 'Las compras no suman. Se puede reanudar.' },
  { estado: 'CERRADA', titulo: 'Cerrado', texto: 'Al cerrarlo o al vencer el cierre. Queda en el historial.' },
]

function Ciclo({ actual }: { actual?: EstadoCampania }) {
  return (
    <ol aria-label="Ciclo de un sorteo" className="grid gap-space-sm sm:grid-cols-2 xl:grid-cols-4">
      {PASOS.map((paso, i) => {
        const aqui = paso.estado === actual
        return (
          <li key={paso.estado} aria-current={aqui ? 'step' : undefined}
            className={`rounded-xl border p-space-md ${aqui ? 'border-primary bg-primary-fixed/50' : 'border-outline-variant/40 bg-surface-container-lowest'}`}>
            <div className="mb-1 flex items-center gap-space-xs">
              <span className={`grid size-7 place-items-center rounded-full font-label-md text-label-md font-bold ${aqui ? 'bg-primary text-on-primary' : 'bg-surface-container text-on-surface-variant'}`}>{i + 1}</span>
              <strong className="font-label-lg text-label-lg">{paso.titulo}</strong>
              {aqui && <span className="ml-auto font-label-sm text-label-sm text-primary">Ahora</span>}
            </div>
            <p className="font-body-sm text-body-sm text-on-surface-variant">{paso.texto}</p>
          </li>
        )
      })}
    </ol>
  )
}

function Historial({ eventos }: { eventos: Evento[] }) {
  if (!eventos.length) return null
  return (
    <details className="group mt-space-sm">
      <summary className="inline-flex min-h-10 cursor-pointer items-center gap-1 rounded-lg font-label-md text-label-md text-primary hover:underline">
        <Icono nombre="history" /> Ver historial ({eventos.length})
      </summary>
      <ol className="mt-space-xs flex flex-col gap-space-xs border-l-2 border-outline-variant/50 pl-space-md">
        {eventos.map((e, i) => (
          <li key={`${e.creado_en}-${i}`} className="font-body-sm text-body-sm">
            <strong>{e.texto}</strong> · {e.actor} · <span className="text-on-surface-variant">{fechaHora(e.creado_en)}</span>
            {e.detalle && <div className="text-on-surface-variant">{e.detalle}</div>}
          </li>
        ))}
      </ol>
    </details>
  )
}

function BotonesAcciones({ campania, abrir }: { campania: Campania; abrir: (d: Dialogo) => void }) {
  const a = new Set(campania.acciones)
  return (
    <div className="flex flex-wrap gap-space-sm">
      {campania.puede_configurar_horarios && <button type="button" className={boton} onClick={() => abrir({ tipo: 'horarios', campania })}><Icono nombre="schedule" />Horario de validación</button>}
      {a.has('lanzar') && <button type="button" className={principal} onClick={() => abrir({ tipo: 'lanzar', campania })}><Icono nombre="rocket_launch" />Lanzar</button>}
      {a.has('reanudar') && <button type="button" className={principal} onClick={() => abrir({ tipo: 'reanudar', campania })}><Icono nombre="play_arrow" />Reanudar</button>}
      {a.has('editar') && <button type="button" className={boton} onClick={() => abrir({ tipo: 'editar', campania })}><Icono nombre="edit" />Editar</button>}
      {a.has('pausar') && <button type="button" className={boton} onClick={() => abrir({ tipo: 'pausar', campania })}><Icono nombre="pause" />Pausar</button>}
      {a.has('extender') && <button type="button" className={boton} onClick={() => abrir({ tipo: 'extender', campania })}><Icono nombre="event_upcoming" />Extender fechas</button>}
      {a.has('renombrar') && <button type="button" className={boton} onClick={() => abrir({ tipo: 'renombrar', campania })}><Icono nombre="edit" />Renombrar</button>}
      {a.has('cerrar') && <button type="button" className={peligro} onClick={() => abrir({ tipo: 'cerrar', campania })}><Icono nombre="lock" />Cerrar sorteo</button>}
      {a.has('eliminar') && <button type="button" className={peligro} onClick={() => abrir({ tipo: 'eliminar', campania })}><Icono nombre="delete" />Eliminar</button>}
    </div>
  )
}

function Dato({ etiqueta, valor, nota }: { etiqueta: string; valor: string; nota?: string }) {
  return (
    <div className="min-w-0">
      <dt className="font-label-md text-label-md text-on-surface-variant">{etiqueta}</dt>
      <dd className="font-headline-sm text-headline-sm">{valor}</dd>
      {nota && <dd className="font-body-sm text-body-sm text-on-surface-variant">{nota}</dd>}
    </div>
  )
}

function SorteoEnCurso({ campania, abrir }: { campania: Campania; abrir: (d: Dialogo) => void }) {
  const dias = campania.dias_para_cierre
  const notaCierre = dias === null ? 'Sin fecha: no se cierra solo' : dias === 0 ? 'Se cierra hoy al terminar el día' : `Faltan ${dias} día${dias === 1 ? '' : 's'}; se cierra solo`
  return (
    <section aria-labelledby="en-curso" className={`${panel} overflow-hidden`}>
      <div className="flex flex-wrap items-center justify-between gap-space-sm bg-primary px-space-lg py-space-md text-on-primary">
        <div className="min-w-0">
          <p className="font-label-sm text-label-sm uppercase tracking-[0.12em] text-on-primary/75">Sorteo en curso</p>
          <h2 id="en-curso" className="font-headline-md text-headline-md">{campania.nombre}</h2>
        </div>
        <Chip estado={campania.estado} />
      </div>
      <div className="flex flex-col gap-space-md p-space-lg">
        {campania.estado === 'PAUSADA' && (
          <p role="status" className="rounded-lg bg-secondary-container px-space-md py-space-sm font-body-md text-body-md text-on-secondary-container">
            En pausa: las compras no suman puntos y las tarjetas muestran «En pausa».
          </p>
        )}
        <dl className="grid gap-space-md sm:grid-cols-2 xl:grid-cols-4">
          <Dato etiqueta="Regla" valor={`Bs ${monto(campania.bs_por_punto)} = 1 punto`} nota="Fija mientras dure" />
          <Dato etiqueta="Inicio" valor={fecha(campania.inicio)} nota={campania.lanzada_por ? `Lanzó: ${campania.lanzada_por}` : undefined} />
          <Dato etiqueta="Cierre" valor={fecha(campania.cierre)} nota={notaCierre} />
          <Dato etiqueta="Sorteo" valor={fecha(campania.fecha_sorteo)} />
        </dl>
        <p className="font-body-sm text-body-sm text-on-surface-variant tabular-nums">{resumenHorario(campania)}</p>
        <BotonesAcciones campania={campania} abrir={abrir} />
        <Historial eventos={campania.eventos} />
      </div>
    </section>
  )
}

function Tarjetas({ panelDatos, onReintentar }: { panelDatos: Panel; onReintentar: () => void }) {
  const filas = [
    { nombre: 'Google Wallet', c: panelDatos.pases.google },
    { nombre: 'Apple Wallet', c: panelDatos.pases.apple },
  ]
  const errores = filas.reduce((s, f) => s + f.c.error, 0)
  const enCola = filas.reduce((s, f) => s + f.c.pendiente, 0)
  return (
    <section aria-labelledby="tarjetas" className={`${panel} flex flex-col gap-space-md p-space-lg`}>
      <div>
        <h2 id="tarjetas" className="font-headline-sm text-headline-sm">Tarjetas Wallet</h2>
        <p className="font-body-sm text-body-sm text-on-surface-variant">
          {panelDatos.pases_emitidos} tarjeta{panelDatos.pases_emitidos === 1 ? '' : 's'} en celulares. Tras cada cambio se actualizan solas en unos minutos.
        </p>
      </div>
      <table className="w-full text-left font-body-sm text-body-sm">
        <thead>
          <tr className="text-on-surface-variant">
            <th className="py-1 font-semibold">Plataforma</th>
            <th className="py-1 text-right font-semibold">Al día</th>
            <th className="py-1 text-right font-semibold">En cola</th>
            <th className="py-1 text-right font-semibold">Con error</th>
          </tr>
        </thead>
        <tbody>
          {filas.map((f) => (
            <tr key={f.nombre} className="border-t border-outline-variant/40">
              <td className="py-2">{f.nombre}</td>
              <td className="py-2 text-right">{f.c.sincronizado}</td>
              <td className="py-2 text-right">{f.c.pendiente}</td>
              <td className={`py-2 text-right ${f.c.error ? 'font-bold text-error' : ''}`}>{f.c.error}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {enCola > 0 && <p className="font-body-sm text-body-sm text-on-surface-variant">{enCola} en cola: se están actualizando.</p>}
      {errores > 0 && (
        <button type="button" className={boton} onClick={onReintentar}><Icono nombre="refresh" />Reintentar las {errores} con error</button>
      )}
    </section>
  )
}

function FilaCampania({ campania, abrir }: { campania: Campania; abrir: (d: Dialogo) => void }) {
  return (
    <li className="flex flex-col gap-space-sm border-t border-outline-variant/40 px-space-lg py-space-md first:border-t-0">
      <div className="flex flex-wrap items-center justify-between gap-space-sm">
        <div className="min-w-0">
          <h3 className="font-headline-sm text-headline-sm">{campania.nombre}</h3>
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            Bs {monto(campania.bs_por_punto)} = 1 punto
            {' · '}Del {campania.inicio ? fecha(campania.inicio, false) : campania.estado === 'BORRADOR' ? 'día que se lance' : '—'}
            {' al '}{campania.cierre ? fecha(campania.cierre) : 'cierre sin fecha'}
            {' · '}Sorteo: {campania.fecha_sorteo ? fecha(campania.fecha_sorteo) : 'sin fecha'}
          </p>
        </div>
        <Chip estado={campania.estado} />
      </div>
      {campania.faltan_para_lanzar.length > 0 && (
        <ul aria-label="Falta para lanzar" className="flex flex-col gap-1 rounded-lg bg-surface-container-low px-space-md py-space-sm">
          {campania.faltan_para_lanzar.map((f) => (
            <li key={f} className="flex items-center gap-space-xs font-body-sm text-body-sm"><span className="text-error"><Icono nombre="error" /></span>{f}</li>
          ))}
        </ul>
      )}
      <BotonesAcciones campania={campania} abrir={abrir} />
      <Historial eventos={campania.eventos} />
    </li>
  )
}

const PREGUNTAS: [string, string][] = [
  ['¿Puedo cambiar los Bs por punto de un sorteo en curso?', 'No: sería injusto con quien ya está sumando. Ciérralo y lanza otra campaña con la regla nueva (por ejemplo Bs 500 = 1 punto).'],
  ['¿Qué pasa con los puntos al cerrar un sorteo?', 'Quedan guardados en el historial de ese sorteo. El siguiente sorteo empieza en 0 para todos y el sobrante no pasa de un sorteo a otro.'],
  ['¿Los clientes tienen que volver a guardar su tarjeta Wallet?', 'No. La misma tarjeta sirve para todos los sorteos: se actualiza sola. Entre sorteos muestra «Terminado» con un aviso.'],
  ['¿Puedo alargar un sorteo?', 'Sí, con «Extender fechas». Solo se puede alargar el cierre o postergar el sorteo, nunca adelantarlos, y pide un motivo.'],
  ['¿Qué pasa cuando llega la fecha de cierre?', 'El sorteo se cierra solo al terminar ese día y las tarjetas pasan a «Terminado». No hace falta hacer nada.'],
  ['¿Puedo volver a abrir un sorteo cerrado?', 'No. Para continuar, crea una campaña nueva. Así cada sorteo queda completo para la auditoría.'],
  ['¿Pueden convivir dos sorteos?', 'No. Solo uno en curso (activo o en pausa). Prepara el siguiente como borrador y lánzalo al cerrar el actual.'],
]

// --- Página -----------------------------------------------------------------------------------------------

export default function CampaniasPage() {
  const [datos, setDatos] = useState<Panel | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [dialogo, setDialogo] = useState<Dialogo | null>(null)
  const [aviso, setAviso] = useState('')

  const cargar = useCallback(() => {
    api<Panel>(RUTA)
      .then((p) => { setDatos(p); setError(null) })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'No se pudieron cargar las campañas.'))
  }, [])
  useEffect(cargar, [cargar])

  const listo = (panelNuevo: Panel | null, mensaje: string) => {
    setDialogo(null)
    setAviso(mensaje)
    if (panelNuevo) setDatos(panelNuevo)
    else cargar()
  }

  async function reintentar() {
    const r = await api<{ reintentados: number; pases: Panel['pases'] }>('/sorteo/admin/pases/reintentar/', { method: 'POST' })
    setDatos((d) => (d ? { ...d, pases: r.pases } : d))
    setAviso(`${r.reintentados} tarjeta(s) vuelven a la cola de actualización.`)
  }

  const enCurso = datos?.campanias.find((c) => c.estado === 'ACTIVA' || c.estado === 'PAUSADA')
  const borradores = datos?.campanias.filter((c) => c.estado === 'BORRADOR') ?? []
  const cerradas = datos?.campanias.filter((c) => c.estado === 'CERRADA') ?? []

  return (
    <div className="flex flex-col gap-space-lg">
      <Encabezado
        titulo="Campañas del sorteo"
        descripcion="Prepara, lanza, pausa o cierra el Sorteo Paseo. Cada cambio llega solo a las tarjetas Wallet de los clientes."
        ejemplo={false}
      />
      <p aria-live="polite" className={aviso ? 'rounded-lg bg-tertiary-fixed px-space-md py-space-sm font-body-md text-body-md text-on-tertiary-fixed' : 'sr-only'}>
        {aviso}
      </p>
      {error && <p role="alert" className="font-body-md text-body-md text-error">{error}</p>}
      {!datos && !error && <p className="font-body-md text-body-md text-on-surface-variant">Cargando…</p>}

      {datos && (
        <>
          <Ciclo actual={enCurso?.estado} />
          <div className="grid items-start gap-space-lg xl:grid-cols-[minmax(0,2fr)_minmax(18rem,1fr)]">
            {enCurso ? (
              <SorteoEnCurso campania={enCurso} abrir={setDialogo} />
            ) : (
              <section className={`${panel} flex flex-col items-start gap-space-sm p-space-lg`}>
                <h2 className="font-headline-md text-headline-md">No hay sorteo en curso</h2>
                <p className="font-body-md text-body-md text-on-surface-variant">
                  Las tarjetas Wallet muestran el último sorteo como «Terminado» y nadie puede crear tarjetas nuevas.
                  {borradores.length ? ' Lanza un borrador para empezar el siguiente.' : ' Crea una campaña para empezar el siguiente.'}
                </p>
                <button type="button" className={principal} onClick={() => setDialogo({ tipo: 'nueva' })}><Icono nombre="add" />Nueva campaña</button>
              </section>
            )}
            <Tarjetas panelDatos={datos} onReintentar={reintentar} />
          </div>

          <section aria-labelledby="proximos" className={panel}>
            <div className="flex flex-wrap items-center justify-between gap-space-sm px-space-lg py-space-md">
              <div>
                <h2 id="proximos" className="font-headline-sm text-headline-sm">Próximos sorteos (borradores)</h2>
                <p className="font-body-sm text-body-sm text-on-surface-variant">Se editan libremente hasta lanzarlos.</p>
              </div>
              <button type="button" className={principal} onClick={() => setDialogo({ tipo: 'nueva' })}><Icono nombre="add" />Nueva campaña</button>
            </div>
            {borradores.length ? (
              <ul>{borradores.map((c) => <FilaCampania key={c.id} campania={c} abrir={setDialogo} />)}</ul>
            ) : (
              <p className="border-t border-outline-variant/40 px-space-lg py-space-md font-body-md text-body-md text-on-surface-variant">No hay borradores.</p>
            )}
          </section>

          <section aria-labelledby="anteriores" className={panel}>
            <h2 id="anteriores" className="px-space-lg py-space-md font-headline-sm text-headline-sm">Sorteos anteriores</h2>
            {cerradas.length ? (
              <ul>{cerradas.map((c) => <FilaCampania key={c.id} campania={c} abrir={setDialogo} />)}</ul>
            ) : (
              <p className="border-t border-outline-variant/40 px-space-lg py-space-md font-body-md text-body-md text-on-surface-variant">Todavía no se cerró ningún sorteo.</p>
            )}
          </section>

          <section aria-labelledby="preguntas" className={`${panel} p-space-lg`}>
            <h2 id="preguntas" className="mb-space-sm font-headline-sm text-headline-sm">¿Qué pasa si…?</h2>
            <div className="flex flex-col divide-y divide-outline-variant/40">
              {PREGUNTAS.map(([p, r]) => (
                <details key={p} className="py-space-sm">
                  <summary className="min-h-10 cursor-pointer font-label-lg text-label-lg">{p}</summary>
                  <p className="mt-1 font-body-md text-body-md text-on-surface-variant">{r}</p>
                </details>
              ))}
            </div>
          </section>
        </>
      )}

      {dialogo?.tipo === 'nueva' && (
        <Ventana titulo="Nueva campaña" onCerrar={() => setDialogo(null)}>
          <FormCampania onListo={(m) => listo(null, m)} onCerrar={() => setDialogo(null)} />
        </Ventana>
      )}
      {(dialogo?.tipo === 'editar' || dialogo?.tipo === 'renombrar') && (
        <Ventana titulo={dialogo.tipo === 'editar' ? 'Editar borrador' : 'Renombrar sorteo'} onCerrar={() => setDialogo(null)}>
          <FormCampania campania={dialogo.campania} soloNombre={dialogo.tipo === 'renombrar'} onListo={(m) => listo(null, m)} onCerrar={() => setDialogo(null)} />
        </Ventana>
      )}
      {dialogo?.tipo === 'horarios' && (
        <Ventana titulo="Horario de validación" desplazable onCerrar={() => setDialogo(null)}>
          <FormHorario campania={dialogo.campania} onListo={(m) => listo(null, m)} onCerrar={() => setDialogo(null)} />
        </Ventana>
      )}
      {dialogo && dialogo.tipo !== 'nueva' && dialogo.tipo !== 'editar' && dialogo.tipo !== 'renombrar' && dialogo.tipo !== 'horarios' && (
        <Ventana titulo={TEXTOS[dialogo.tipo].titulo} onCerrar={() => setDialogo(null)}>
          <FormAccion accion={dialogo.tipo} campania={dialogo.campania} onListo={listo} onCerrar={() => setDialogo(null)} />
        </Ventana>
      )}
    </div>
  )
}
