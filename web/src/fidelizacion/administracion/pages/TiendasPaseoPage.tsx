import { useEffect, useState, type FormEvent } from 'react'
import { api, ApiError } from '../../../api/client'
import { boton, campo, Encabezado, Mensaje, panel, principal, td, th } from '../components/elementosPresentacion'

// «Tiendas del Paseo» (backend/sorteo/tiendas.py): NIT y sucursal del SIN de cada local. Recepción ve si una
// factura es de una de ellas (el CUF del QR trae NIT y sucursal). Es un aviso: decide recepción.

interface Tienda {
  id: number
  nombre: string
  nit: string
  sucursal: number | null
  activa: boolean
}

interface FueraDeLista {
  nit: string
  sucursal: number | null
  facturas: number
}

const vacio = { nombre: '', nit: '', sucursal: '' }

export default function TiendasPaseoPage() {
  const [tiendas, setTiendas] = useState<Tienda[] | null>(null)
  const [fuera, setFuera] = useState<FueraDeLista[]>([])
  const [error, setError] = useState(false)
  const [version, setVersion] = useState(0)
  const [form, setForm] = useState(vacio)
  const [aviso, setAviso] = useState('')
  const [errorForm, setErrorForm] = useState('')
  const [guardando, setGuardando] = useState(false)

  useEffect(() => {
    let activo = true
    api<{ results: Tienda[]; fuera_de_lista: FueraDeLista[] }>('/sorteo/admin/tiendas/')
      .then((r) => {
        if (!activo) return
        setTiendas(r.results)
        setFuera(r.fuera_de_lista)
        setError(false)
      })
      .catch(() => activo && setError(true))
    return () => {
      activo = false
    }
  }, [version])

  async function agregar(e: FormEvent) {
    e.preventDefault()
    setGuardando(true)
    setErrorForm('')
    setAviso('')
    try {
      const t = await api<Tienda>('/sorteo/admin/tiendas/', {
        method: 'POST',
        body: { nombre: form.nombre, nit: form.nit, sucursal: form.sucursal.trim() === '' ? null : Number(form.sucursal) },
      })
      setAviso(`${t.nombre} agregada.`)
      setForm(vacio)
      setVersion((v) => v + 1)
    } catch (err) {
      setErrorForm(err instanceof ApiError ? err.message : 'No se pudo guardar. Prueba de nuevo.')
    } finally {
      setGuardando(false)
    }
  }

  async function cambiar(t: Tienda) {
    try {
      await api(`/sorteo/admin/tiendas/${t.id}/`, { method: 'PATCH', body: { activa: !t.activa } })
      setAviso(t.activa ? `${t.nombre} quitada de la lista.` : `${t.nombre} vuelve a la lista.`)
      setVersion((v) => v + 1)
    } catch (err) {
      setAviso(err instanceof ApiError ? err.message : 'No se pudo cambiar.')
    }
  }

  return (
    <>
      <Encabezado
        titulo="Tiendas del Paseo"
        descripcion="NIT y sucursal (del SIN) de cada local. Al revisar una factura, recepción ve si es de una de estas tiendas o de otra sucursal de la misma marca."
        ejemplo={false}
      />

      <form onSubmit={agregar} aria-label="Agregar tienda" className={`${panel} mb-space-md flex flex-wrap items-end gap-space-sm p-space-md`}>
        <label className="flex min-w-48 flex-1 flex-col gap-1 font-label-md text-label-md text-on-surface">
          Nombre de la tienda
          <input className={campo} value={form.nombre} maxLength={120} onChange={(e) => setForm({ ...form, nombre: e.target.value })} />
        </label>
        <label className="flex w-44 flex-col gap-1 font-label-md text-label-md text-on-surface">
          NIT
          <input className={campo} inputMode="numeric" value={form.nit} maxLength={20}
            onChange={(e) => setForm({ ...form, nit: e.target.value.replace(/\D/g, '') })} />
        </label>
        <label className="flex w-36 flex-col gap-1 font-label-md text-label-md text-on-surface">
          Sucursal (opcional)
          <input className={campo} inputMode="numeric" placeholder="Ej.: 35" value={form.sucursal} maxLength={4}
            onChange={(e) => setForm({ ...form, sucursal: e.target.value.replace(/\D/g, '') })} />
        </label>
        <button type="submit" disabled={guardando || !form.nombre.trim() || form.nit.length < 5} className={principal}>
          {guardando ? 'Guardando…' : 'Agregar'}
        </button>
        <p className="basis-full font-body-sm text-body-sm text-on-surface-variant">
          La sucursal es el número de la sucursal del Paseo en la factura («Sucursal N.º» o «Casa matriz» = 0). Si la dejas
          vacía, cualquier factura con ese NIT cuenta como del Paseo.
        </p>
        {errorForm && <p role="alert" className="basis-full font-body-sm text-body-sm text-error">{errorForm}</p>}
      </form>
      {aviso && <p role="status" className="mb-space-md font-body-sm text-body-sm text-secondary">{aviso}</p>}

      {error ? (
        <Mensaje titulo="No se pudo cargar la lista" error accion={<button type="button" className={boton} onClick={() => setVersion((v) => v + 1)}>Reintentar</button>} />
      ) : tiendas === null ? (
        <p role="status" className="font-body-md text-body-md text-on-surface-variant">Cargando…</p>
      ) : tiendas.length === 0 ? (
        <Mensaje titulo="Todavía no hay tiendas">
          Agrega la primera arriba, o usa las de facturas ya aprobadas (abajo). Mientras la lista esté vacía, recepción no ve avisos.
        </Mensaje>
      ) : (
        <div className={`${panel} mb-space-md overflow-x-auto`}>
          <table aria-label="Tiendas del Paseo" className="w-full">
            <thead>
              <tr><th className={th}>Tienda</th><th className={th}>NIT</th><th className={th}>Sucursal</th><th className={th}>Estado</th><th className={th}><span className="sr-only">Acción</span></th></tr>
            </thead>
            <tbody>
              {tiendas.map((t) => (
                <tr key={t.id}>
                  <td className={td}>{t.nombre}</td>
                  <td className={td}>{t.nit}</td>
                  <td className={td}>{t.sucursal ?? 'Cualquiera'}</td>
                  <td className={td}>{t.activa ? 'En la lista' : 'Quitada'}</td>
                  <td className={td}>
                    <button type="button" className={boton} onClick={() => void cambiar(t)}>{t.activa ? 'Quitar' : 'Volver a agregar'}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {fuera.length > 0 && (
        <section aria-label="NIT de facturas aprobadas que no están en la lista" className={`${panel} overflow-x-auto p-space-md`}>
          <h2 className="font-headline-sm text-headline-sm text-on-surface">En facturas aprobadas, pero no en la lista</h2>
          <p className="mb-space-sm font-body-sm text-body-sm text-on-surface-variant">
            Si es un local del Paseo, toca «Usar» y escribe su nombre. Si no lo es, revisa esas facturas.
          </p>
          <table className="w-full">
            <thead><tr><th className={th}>NIT</th><th className={th}>Sucursal</th><th className={th}>Facturas</th><th className={th}><span className="sr-only">Acción</span></th></tr></thead>
            <tbody>
              {fuera.map((f) => (
                <tr key={`${f.nit}-${f.sucursal}`}>
                  <td className={td}>{f.nit}</td>
                  <td className={td}>{f.sucursal ?? 'Sin CUF'}</td>
                  <td className={td}>{f.facturas}</td>
                  <td className={td}>
                    <button type="button" className={boton} onClick={() => {
                      setForm({ nombre: '', nit: f.nit, sucursal: f.sucursal === null ? '' : String(f.sucursal) })
                      window.scrollTo({ top: 0, behavior: 'smooth' })
                    }}>Usar</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  )
}
