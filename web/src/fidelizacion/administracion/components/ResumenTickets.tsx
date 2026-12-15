import { Link } from 'react-router-dom'
import { Estado, useApi } from '../../../admin/components/ui'
import { num } from '../../../admin/format'

interface FilaRanking { id: number; puesto: number; nombre: string; codigo: string; puntos: number; tickets?: number }
interface Ranking {
  campania: { id: number; nombre: string; estado: string } | null
  resultados: FilaRanking[]
  resumen: { participantes: number }
}
interface Integridad {
  ok: boolean; validos: number; anulados: number; ultimo_numero: number
  numeros_repetidos: number[]; numeros_fuera_de_rango: number[]; total_cuentas_desfasadas: number
  validos_de_cuentas_no_activas: number
}

const tarjeta = 'min-w-0 rounded-xl border border-outline-variant/40 bg-surface-container-lowest p-space-md'

/** Quién tiene más tickets en el sorteo en curso y la revisión de que ningún número se repita. */
export function ResumenTickets({ limite = 5 }: { limite?: number }) {
  const ranking = useApi<Ranking>('/sorteo/admin/participantes/')
  const campaniaId = ranking.data?.campania?.id
  const integridad = useApi<Integridad>(campaniaId ? `/sorteo/admin/tickets/integridad/?campania=${campaniaId}` : null)
  const filas = (ranking.data?.resultados ?? []).slice(0, limite)
  const ficha = (id: number) => `/fidelizacion/participantes/${id}?campania=${campaniaId ?? ''}`

  return (
    <section className={tarjeta} aria-label="Tickets del sorteo">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-headline-sm text-headline-sm text-on-surface">Sorteo: quién tiene más tickets</h2>
        {ranking.data?.campania && <Link className="text-body-sm text-primary underline" to="/fidelizacion">Ver todos los participantes</Link>}
      </div>
      <p className="mb-space-sm text-body-sm text-on-surface-variant">
        {ranking.data?.campania ? `${ranking.data.campania.nombre} · ${num(ranking.data.resumen.participantes)} participantes` : 'Sin campaña lanzada'}
      </p>
      <Estado cargando={ranking.cargando && !ranking.data} error={ranking.error} vacio={!filas.length}>
        <ol className="flex flex-col divide-y divide-outline-variant/40">
          {filas.map((f) => {
            const tickets = f.tickets ?? f.puntos
            return (
              <li key={f.id} className="flex items-center justify-between gap-3 py-2">
                <Link to={ficha(f.id)} className="min-w-0 text-primary hover:underline">
                  <span className="mr-2 tabular-nums text-on-surface-variant">{f.puesto}.</span>{f.nombre}
                  <span className="ml-2 text-label-sm text-on-surface-variant">{f.codigo}</span>
                </Link>
                <span className={`shrink-0 font-semibold tabular-nums ${tickets === f.puntos ? 'text-on-surface' : 'text-error'}`}
                  title={tickets === f.puntos ? undefined : `Le corresponden ${f.puntos}`}>
                  {num(tickets)} {tickets === 1 ? 'ticket' : 'tickets'}{tickets === f.puntos ? '' : ' ⚠'}
                </span>
              </li>
            )
          })}
        </ol>
      </Estado>
      {integridad.data && (
        <p role="status" className={`mt-space-sm rounded-lg px-3 py-2 text-body-sm ${integridad.data.ok ? 'bg-primary-fixed/30 text-on-surface' : 'bg-error-container text-on-error-container'}`}>
          {integridad.data.ok
            ? `Revisión de tickets OK: ${num(integridad.data.validos)} válidos, ningún número repetido (del 1 al ${num(integridad.data.ultimo_numero)}), cada cuenta con los que le corresponden.`
            : `Revisión de tickets con problemas: ${integridad.data.numeros_repetidos.length} números repetidos, ${integridad.data.numeros_fuera_de_rango.length} fuera del contador y ${integridad.data.total_cuentas_desfasadas} cuentas con tickets de más o de menos. Avisa al equipo técnico antes de exportar la lista.`}
          {integridad.data.validos_de_cuentas_no_activas > 0 && ` ${num(integridad.data.validos_de_cuentas_no_activas)} tickets son de cuentas bloqueadas o dadas de baja y no entran a la lista oficial.`}
        </p>
      )}
      {integridad.error && <p className="mt-space-sm text-body-sm text-error">No se pudo revisar la integridad de los tickets.</p>}
    </section>
  )
}
