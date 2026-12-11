import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, ApiError, qs } from '../../../api/client'
import { Estado, useApi } from '../../../admin/components/ui'
import { bs, fecha } from '../../../admin/format'
import { boton, campo, Encabezado, panel, Paginacion, principal } from '../components/elementosPresentacion'

interface Cuenta {
  id: number; nombre: string; correo: string; celular: string; cedula: string
  fecha_nacimiento: string | null; registrada_en: string; estado: string; codigo: string
  correo_verificado: boolean; celular_verificado: boolean; monto: string; tickets: number; pendientes: number
}
interface Datos {
  campania: { id: number; nombre: string } | null
  campanias: { id: number; nombre: string }[]
  resultados: Cuenta[]; total: number; pagina: number; paginas: number
}
const ESTADOS: Record<string, string> = {
  ACTIVA: 'Activa', PENDIENTE: 'Pendiente de verificar', BLOQUEADA: 'Bloqueada',
}
const nacimiento = (valor: string | null) => valor ? valor.split('-').reverse().join('/') : 'Sin registrar'

/** Cargar o corregir cédula y fecha de nacimiento del cupón. Queda auditado con el usuario del panel. */
function EditarDatosCupon({ cuenta, alGuardar }: { cuenta: Cuenta; alGuardar: () => void }) {
  const [cedula, setCedula] = useState(cuenta.cedula)
  const [fechaNac, setFechaNac] = useState(cuenta.fecha_nacimiento ?? '')
  const [error, setError] = useState('')
  const [enviando, setEnviando] = useState(false)
  async function guardar(e: FormEvent) {
    e.preventDefault()
    if (enviando) return
    setEnviando(true)
    setError('')
    try {
      await api(`/sorteo/admin/cuentas/${cuenta.id}/datos-cupon/`, {
        method: 'POST', body: { cedula: cedula.trim().toUpperCase(), fecha_nacimiento: fechaNac },
      })
      alGuardar()
    } catch (err) {
      const porCampo = err instanceof ApiError
        ? ['cedula', 'fecha_nacimiento'].flatMap((k) => (Array.isArray(err.fields[k]) ? err.fields[k] as string[] : [])) : []
      setError(porCampo.join(' ') || (err instanceof ApiError ? err.message : 'No se pudo guardar.'))
    } finally {
      setEnviando(false)
    }
  }
  const faltan = !cuenta.cedula || !cuenta.fecha_nacimiento
  return (
    <details className="mt-space-sm" open={false}>
      <summary className="cursor-pointer font-label-md text-label-md text-primary">
        {faltan ? 'Completar datos del cupón' : 'Corregir datos del cupón'}
      </summary>
      <form onSubmit={guardar} className="mt-space-sm grid gap-space-sm sm:grid-cols-[1fr_1fr_auto]" aria-label={`Datos del cupón de ${cuenta.nombre}`}>
        <label className="flex min-w-0 flex-col gap-1.5">Cédula
          <input className={campo} value={cedula} maxLength={24} onChange={(e) => setCedula(e.target.value)} required />
        </label>
        <label className="flex min-w-0 flex-col gap-1.5">Fecha de nacimiento
          <input className={campo} type="date" value={fechaNac} onChange={(e) => setFechaNac(e.target.value)} required />
        </label>
        <button type="submit" className={`${principal} self-end`} disabled={enviando}>{enviando ? 'Guardando…' : 'Guardar'}</button>
        {error && <p role="alert" className="text-body-sm text-error sm:col-span-3">{error}</p>}
      </form>
    </details>
  )
}

export default function CuentasPage() {
  const [params, setParams] = useSearchParams()
  const filtros = { q: params.get('q') || '', estado: params.get('estado') || '',
    campania: params.get('campania') || '', pagina: params.get('pagina') || '' }
  const lista = useApi<Datos>(`/sorteo/admin/cuentas/${qs(filtros)}`)
  function cambiar(nombre: string, valor: string) {
    setParams((previos) => {
      const nuevos = new URLSearchParams(previos)
      if (valor) nuevos.set(nombre, valor)
      else nuevos.delete(nombre)
      if (nombre !== 'pagina') nuevos.delete('pagina')
      return nuevos
    })
  }
  function ficha(id: number) {
    const contexto = new URLSearchParams(params)
    contexto.set('campania', String(lista.data?.campania?.id ?? ''))
    contexto.set('origen', 'cuentas')
    return `/fidelizacion/participantes/${id}?${contexto}`
  }
  return <>
    <Encabezado titulo="Cuentas registradas" descripcion="Clientes desde el registro, aunque todavía no tengan compras aprobadas. Los importes corresponden al sorteo seleccionado." ejemplo={false} />
    <div className="mb-space-md flex flex-wrap gap-space-sm">
      <Link className={boton} to="/equipo?tipo=validadores">Gestionar recepción</Link>
      <Link className={boton} to="/fidelizacion">Ver ranking</Link>
      <Link className={boton} to="/fidelizacion/campanias">Configurar campaña</Link>
    </div>
    <section className={`${panel} mb-space-md p-space-md`} aria-label="Buscar cuentas">
      <form role="search" key={filtros.q} className="grid min-w-0 gap-space-sm sm:grid-cols-2 xl:grid-cols-[minmax(180px,1fr)_auto_auto]" onSubmit={(e) => {
        e.preventDefault()
        cambiar('q', String(new FormData(e.currentTarget).get('q') || '').trim())
      }}>
        <label className="flex min-w-0 flex-col gap-1.5">Buscar cliente
          <input name="q" type="search" className={`${campo} w-full`} defaultValue={filtros.q} placeholder="Nombre, correo, celular, cédula o código" />
        </label>
        <button type="submit" className={principal}>Buscar</button>
        <label className="flex min-w-0 flex-col gap-1.5">Estado de la cuenta
          <select className={campo} value={filtros.estado} onChange={(e) => cambiar('estado', e.target.value)}>
            <option value="">Todos los estados</option>
            {Object.entries(ESTADOS).map(([k, texto]) => <option key={k} value={k}>{texto}</option>)}
          </select>
        </label>
        {!!lista.data?.campanias.length && <label className="flex min-w-0 flex-col gap-1.5">Sorteo
          <select className={`${campo} w-full`} value={lista.data.campania?.id ?? ''} onChange={(e) => cambiar('campania', e.target.value)}>
            {lista.data.campanias.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}
          </select>
        </label>}
        <button type="button" className={boton} disabled={lista.cargando} onClick={lista.recargar}>Actualizar</button>
      </form>
    </section>
    <Estado cargando={lista.cargando && !lista.data} error={lista.error} vacio={false}>
      {lista.data && <div aria-busy={lista.cargando}>
        <p className="mb-space-sm font-body-sm text-body-sm text-on-surface-variant" role="status">
          {lista.data.total} cuentas · {lista.data.campania?.nombre ?? 'Sin campaña: configura y lanza el sorteo para validar compras.'}
        </p>
        {lista.data.resultados.length === 0 && <p className={`${panel} p-space-lg`}>No hay cuentas para estos filtros.</p>}
        <ul aria-label="Cuentas de fidelización" className="grid min-w-0 gap-space-md lg:grid-cols-2">
          {lista.data.resultados.map((c) => <li key={c.id} className={`${panel} min-w-0 p-space-md`}>
            <div className="mb-space-sm flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0"><h2 className="wrap-break-words font-headline-sm text-headline-sm">{c.nombre}</h2>
                <p className="text-body-sm text-on-surface-variant">{c.codigo || 'Sin código activo'} · {ESTADOS[c.estado] || c.estado}</p></div>
              {lista.data?.campania && <Link className={boton} to={ficha(c.id)}>Ver ficha</Link>}
            </div>
            <dl className="grid grid-cols-1 gap-space-sm text-body-sm sm:grid-cols-2">
              {[
                ['Correo', `${c.correo} · ${c.correo_verificado ? 'Verificado' : 'Sin verificar'}`],
                ['Celular', `${c.celular} · ${c.celular_verificado ? 'Verificado' : 'Sin verificar'}`],
                ['Cédula', c.cedula || 'Sin registrar'], ['Nacimiento', nacimiento(c.fecha_nacimiento)],
                ['Registro', fecha(c.registrada_en)], ['Monto aprobado', bs(c.monto)],
                ['Tickets vigentes', String(c.tickets)], ['Facturas por revisar', String(c.pendientes)],
              ].map(([etiqueta, valor]) => <div key={etiqueta} className="min-w-0">
                <dt className="text-label-sm text-on-surface-variant">{etiqueta}</dt>
                <dd className="mt-1 wrap-break-words font-medium">{valor}</dd>
              </div>)}
            </dl>
            {c.estado !== 'BAJA' && <EditarDatosCupon cuenta={c} alGuardar={lista.recargar} />}
          </li>)}
        </ul>
        <Paginacion pagina={lista.data.pagina} paginas={lista.data.paginas} total={lista.data.total} tamano={20}
          cambiar={(p) => cambiar('pagina', String(p))} etiqueta="cuentas" />
      </div>}
    </Estado>
  </>
}
