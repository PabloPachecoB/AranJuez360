import { useEffect, useState } from 'react'
import { apiBlob } from '../../../api/client'
import { bs, fecha } from '../../../admin/format'
import type { EnvioAdmin } from '../datos/tipos'
import { boton, panel } from './elementosPresentacion'

const ESTADO = { PENDIENTE: 'Por revisar', APROBADA: 'Aprobada', RECHAZADA: 'No aceptada' }

export function FacturasEnviadas({ envios }: { envios: EnvioAdmin[] }) {
  const [elegida, setElegida] = useState<EnvioAdmin | null>(null)
  const [foto, setFoto] = useState<{ id: number; url: string } | null>(null)
  const [error, setError] = useState(false)
  useEffect(() => {
    if (!elegida) return
    let vigente = true
    let url: string | null = null
    apiBlob(`/sorteo/recepcion/bandeja/${elegida.id}/foto/`).then((blob) => {
      if (!vigente) return
      url = URL.createObjectURL(blob)
      setFoto({ id: elegida.id, url })
    }).catch(() => vigente && setError(true))
    return () => { vigente = false; if (url) URL.revokeObjectURL(url) }
  }, [elegida])
  return <section className={`${panel} mb-space-md p-space-md`} aria-label="Facturas enviadas por el cliente">
    <h2 className="font-headline-sm text-headline-sm">Facturas enviadas por el cliente</h2>
    <p className="mt-1 mb-space-md text-body-sm text-on-surface-variant">Últimos 100 envíos del sorteo. Los pendientes y rechazados no suman al monto aprobado.</p>
    {!envios.length && <p className="text-body-sm text-on-surface-variant">Todavía no envió facturas desde su tarjeta.</p>}
    <ul className="space-y-space-sm">{envios.map((e) => <li key={e.id} className="flex flex-wrap items-center justify-between gap-space-sm rounded-lg bg-surface-container-low p-space-sm">
      <div className="min-w-0 text-body-sm">
        <p className="wrap-break-words font-semibold">Factura {e.comprobante} · {bs(e.monto)}</p>
        <p className="text-on-surface-variant">NIT {e.nit_emisor} · {fecha(e.fecha_factura)} · {ESTADO[e.estado]}</p>
        {e.cuf && <p className="mt-1 break-all font-mono text-label-sm">CUF: {e.cuf}</p>}
        {e.revisada_por && <p>Revisada por {e.revisada_por}</p>}
        {e.motivo_rechazo && <p className="wrap-break-words text-error">{e.motivo_rechazo}</p>}
      </div>
      {e.tiene_foto && <button type="button" className={boton} onClick={() => { setError(false); setElegida(e) }}>Ver foto de {e.comprobante}</button>}
    </li>)}</ul>
    {elegida && <div className="mt-space-md rounded-lg bg-surface-container-low p-space-md" role="region" aria-label={`Foto de factura ${elegida.comprobante}`}>
      <button type="button" className={`${boton} mb-space-sm`} onClick={() => setElegida(null)}>Cerrar foto</button>
      {error ? <p role="alert">No se pudo cargar la foto. Ciérrala y vuelve a intentarlo.</p>
        : foto?.id === elegida.id ? <img src={foto.url} alt={`Factura enviada ${elegida.comprobante}`} className="max-h-[70vh] w-full rounded-lg object-contain" />
        : <p role="status">Cargando foto…</p>}
    </div>}
  </section>
}
