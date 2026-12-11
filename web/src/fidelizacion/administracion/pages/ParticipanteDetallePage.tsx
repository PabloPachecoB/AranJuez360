import { useEffect, useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { bs, num } from '../../../admin/format'
import { StatTile } from '../../../admin/components/ui'
import { cargarFichaParticipante, descargarHistorialPdf } from '../datos/proveedor'
import {
  actualizarPaginaHistorial,
  filtrarCompras,
  normalizarPagina,
  parametrosDeRegresoLista,
  TAMANO_HISTORIAL,
  type FiltrosActividad as ValoresActividad,
} from '../datos/consulta'
import { HistorialCompras } from '../components/HistorialCompras'
import { AccionesTarjeta } from '../components/AccionesTarjeta'
import { FacturasEnviadas } from '../components/FacturasEnviadas'
import type { ResultadoFichaParticipante } from '../datos/tipos'
import {
  Encabezado,
  Icono,
  Mensaje,
  panel,
  principal,
} from '../components/elementosPresentacion'

type EstadoCarga = { estado: 'cargando' | 'error' } | ResultadoFichaParticipante

export default function ParticipanteDetallePage() {
  const { id } = useParams<{ id: string }>()
  const [params, setParams] = useSearchParams()
  const campaniaId = params.get('campania') ?? ''
  const [pdf, setPdf] = useState<'listo' | 'bajando' | 'error'>('listo')
  const [aviso, setAviso] = useState('')
  const [version, setVersion] = useState(0) // sube tras bloquear/revocar para volver a leer la ficha
  const [resultado, setResultado] = useState<{
    id: string
    estado: EstadoCarga
  } | null>(null)
  useEffect(() => {
    let activo = true
    if (!id) return
    cargarFichaParticipante(id, campaniaId)
      .then((estado) => activo && setResultado({ id, estado }))
      .catch(() => activo && setResultado({ id, estado: { estado: 'error' } }))
    return () => {
      activo = false
    }
  }, [id, campaniaId, version])
  const estado: EstadoCarga = !id
    ? { estado: 'no_encontrado' }
    : resultado?.id === id
      ? resultado.estado
      : { estado: 'cargando' }
  const datos = estado.estado === 'disponible' ? estado : null
  const todasLasCompras = datos?.compras ?? []
  const valorHistorial = (clave: string, heredada: string) =>
    params.has(clave) ? (params.get(clave) ?? '') : (params.get(heredada) ?? '')
  const filtros: ValoresActividad = {
    local: valorHistorial('historialLocal', 'local'),
    desde: valorHistorial('historialDesde', 'desde'),
    hasta: valorHistorial('historialHasta', 'hasta'),
    estado: ['PENDIENTE', 'APROBADA', 'RECHAZADA', 'DEVUELTA'].includes(
      params.get('historialEstado') ?? '',
    )
      ? params.get('historialEstado')!
      : '',
  }
  const compras = filtrarCompras(todasLasCompras, filtros)
  const paginas = Math.max(1, Math.ceil(compras.length / TAMANO_HISTORIAL))
  const paginaParam = params.get('historialPagina')
  const normalizada = normalizarPagina(paginaParam, paginas)
  const pagina = normalizada.pagina
  useEffect(() => {
    if (datos && normalizada.necesitaNormalizar)
      setParams(actualizarPaginaHistorial(params, pagina), { replace: true })
  }, [datos, normalizada.necesitaNormalizar, pagina, params, setParams])
  const listaParams = parametrosDeRegresoLista(params).toString()
  const cuentasParams = new URLSearchParams()
  for (const clave of ['q', 'estado', 'campania', 'pagina']) {
    const valor = params.get(clave)
    if (valor) cuentasParams.set(clave, valor)
  }
  const regreso = {
    to: params.get('origen') === 'cuentas' ? `/fidelizacion/cuentas?${cuentasParams}` : `/fidelizacion${listaParams ? `?${listaParams}` : ''}`,
    texto: params.get('origen') === 'cuentas' ? 'Volver a cuentas registradas' : 'Volver a participantes',
  }
  const filas = compras.slice(
    (pagina - 1) * TAMANO_HISTORIAL,
    pagina * TAMANO_HISTORIAL,
  )
  const verComprobante = (compraId: string) =>
    `/fidelizacion/participantes/${encodeURIComponent(id ?? '')}/compras/${encodeURIComponent(compraId)}${params.size ? `?${params}` : ''}`
  function aplicarFiltros(nuevos: ValoresActividad) {
    setParams((actuales) => {
      const siguientes = new URLSearchParams(actuales)
      // Un valor vacío explícito permite limpiar el historial sin cambiar la lista original.
      siguientes.set('historialLocal', nuevos.local)
      siguientes.set('historialDesde', nuevos.desde)
      siguientes.set('historialHasta', nuevos.hasta)
      siguientes.set('historialEstado', nuevos.estado ?? '')
      siguientes.delete('historialPagina')
      return siguientes
    })
  }
  const limpiarHistorial = () =>
    aplicarFiltros({ local: '', desde: '', hasta: '', estado: '' })

  return (
    <>
      <Encabezado
        ejemplo={false}
        titulo={datos?.participante.nombre ?? 'Ficha del participante'}
        descripcion={
          datos
            ? `${datos.participante.codigo} · ${datos.campania.nombre}`
            : 'Datos del participante e historial de compras.'
        }
        regreso={regreso}
      />
      {estado.estado === 'cargando' && (
        <Mensaje titulo="Cargando participante…" />
      )}
      {estado.estado === 'error' && (
        <Mensaje error titulo="No se pudo cargar la ficha">
          Recarga la página para volver a intentarlo.
        </Mensaje>
      )}
      {estado.estado === 'no_encontrado' && (
        <Mensaje titulo="Participante no encontrado">
          Verifica el enlace o regresa a la lista de participantes.
        </Mensaje>
      )}

      {datos && (
        <>
          <div className="mb-space-md grid grid-cols-[repeat(auto-fit,minmax(160px,1fr))] gap-space-md">
            <StatTile
              label="Puesto en el ranking"
              value={datos.participante.puesto ?? 0}
              formato={(n) => (n ? `${num(Number(n))}.º` : 'Sin puesto')}
            />
            <StatTile
              label="Puntos"
              value={datos.participante.puntos}
              formato={num}
            />
            <StatTile
              label="Tickets vigentes"
              value={datos.tickets.length}
              formato={num}
            />
            <StatTile
              label="Monto aprobado"
              value={datos.participante.montoAprobadoBs}
              formato={bs}
            />
            <StatTile
              label="Sobrante"
              value={datos.participante.sobranteBs}
              formato={bs}
            />
          </div>
          <section
            className={`${panel} mb-space-md p-space-md`}
            aria-label="Datos del participante"
          >
            <div className="mb-space-sm flex flex-wrap items-center justify-between gap-space-sm">
              <h2 className="font-headline-sm text-headline-sm text-on-surface">
                Datos del cliente
              </h2>
              <div className="flex flex-col items-end gap-1">
                <button
                  type="button"
                  className={principal}
                  disabled={pdf === 'bajando' || todasLasCompras.length === 0}
                  onClick={() => {
                    setPdf('bajando')
                    descargarHistorialPdf(datos.participante, datos.campania.id)
                      .then(() => setPdf('listo'))
                      .catch(() => setPdf('error'))
                  }}
                >
                  <Icono nombre="picture_as_pdf" />
                  {pdf === 'bajando' ? 'Preparando PDF…' : 'Descargar historial en PDF'}
                </button>
                <p className="font-body-sm text-body-sm text-on-surface-variant" role="status">
                  {pdf === 'error'
                    ? 'No se pudo generar el PDF. Inténtalo de nuevo.'
                    : todasLasCompras.length ? 'Compras con día, hora, local, quién la registró y la foto de cada ticket.' : 'El historial se habilita con la primera compra aprobada.'}
                </p>
              </div>
            </div>
            <dl className="grid grid-cols-1 gap-space-md sm:grid-cols-2 xl:grid-cols-3">
              {[
                ['Correo', `${datos.participante.correo} · ${datos.participante.correoVerificado ? 'Verificado' : 'Sin verificar'}`],
                ['Celular', `${datos.participante.celular} · ${datos.participante.celularVerificado ? 'Verificado' : 'Sin verificar'}`],
                ['Cédula', datos.participante.cedula || 'Sin registrar'],
                ['Fecha de nacimiento', datos.participante.fechaNacimiento?.split('-').reverse().join('/') || 'Sin registrar'],
                ['Campaña', datos.campania.nombre],
              ].map(([etiqueta, valor]) => (
                <div key={etiqueta} className="min-w-0">
                  <dt className="font-label-md text-label-md text-on-surface-variant">
                    {etiqueta}
                  </dt>
                  <dd className="mt-1 wrap-break-words font-body-sm text-body-sm text-on-surface">
                    {valor}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
          <section className={`${panel} mb-space-md p-space-md`} aria-label="Tickets vigentes">
            <h2 className="font-headline-sm text-headline-sm">Tickets vigentes ({datos.tickets.length})</h2>
            {datos.tickets.length ? <ul className="mt-space-sm flex flex-wrap gap-2">{datos.tickets.map((t) =>
              <li key={t} className="rounded-lg bg-primary-fixed px-3 py-2 font-mono text-body-sm text-on-primary-fixed">{t}</li>)}</ul>
              : <p className="mt-1 text-body-sm text-on-surface-variant">Esta cuenta aún no tiene tickets vigentes en el sorteo seleccionado.</p>}
          </section>
          <FacturasEnviadas envios={datos.envios} />
          {aviso && (
            <p role="status" className="mb-space-md rounded-lg bg-secondary-container px-space-md py-space-sm font-body-md text-body-md text-on-secondary-container">
              {aviso}
            </p>
          )}
          <AccionesTarjeta
            cuentaId={datos.participante.id}
            tarjeta={datos.tarjeta}
            tieneCedula={Boolean(datos.participante.cedula)}
            alCambiar={(texto) => {
              setAviso(texto)
              setVersion((v) => v + 1)
            }}
          />
          <HistorialCompras
            participante={datos.participante.nombre}
            todasLasCompras={todasLasCompras}
            compras={compras}
            filas={filas}
            filtros={filtros}
            pagina={pagina}
            paginas={paginas}
            aplicarFiltros={aplicarFiltros}
            limpiarFiltros={limpiarHistorial}
            urlComprobante={verComprobante}
            cambiarPagina={(n) => setParams(actualizarPaginaHistorial(params, n))}
          />        </>
      )}
    </>
  )
}
