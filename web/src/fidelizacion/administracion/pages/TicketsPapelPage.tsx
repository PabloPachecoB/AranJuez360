import { useEffect, useState } from 'react'
import { api, apiForm, ApiError } from '../../../api/client'
import { boton, campo, Encabezado, Mensaje, panel, principal, td, th } from '../components/elementosPresentacion'

// «Tickets de papel» (backend/sorteo/papel.py): clientes que llenaron un ticket a mano registran su número desde
// su tarjeta (enlace /sorteo/papel por WhatsApp). Aquí se comparan con el papel y se confirman o rechazan.
// La planilla CSV con lo que dicen los papeles (hecha con las fotos) ayuda a comparar y confirma sola los pedidos
// cuyo papel trae el correo o el celular que esa persona verificó.

type Estado = 'POR_CONFIRMAR' | 'CONFIRMADO' | 'RECHAZADO'

interface Pedido {
  id: number
  numero: string
  estado: Estado
  mensaje: string
  motivo: string
  creado_en: string
  confirmado_solo: boolean
  cuenta: { id: number; nombre: string; correo: string; celular: string; correo_verificado: boolean; celular_verificado: boolean }
  papel: { numero: string; nombre: string; correo: string; celular: string } | null
  confirmado_a_otra: boolean
}

interface Lista {
  results: Pedido[]
  conteos: Partial<Record<Estado, number>>
  cargados: number
}

const PESTANAS: { estado: Estado; texto: string }[] = [
  { estado: 'POR_CONFIRMAR', texto: 'Por confirmar' },
  { estado: 'CONFIRMADO', texto: 'Confirmados' },
  { estado: 'RECHAZADO', texto: 'Rechazados' },
]

const PLANTILLA = 'numero;nombres;apellidos;correo;celular\n0001;María;Gómez Pérez;maria@ejemplo.com;71234567\n'

function descargarPlantilla() {
  const url = URL.createObjectURL(new Blob(['﻿' + PLANTILLA], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = 'tickets-de-papel.csv'
  a.click()
  URL.revokeObjectURL(url)
}

export default function TicketsPapelPage() {
  const [estado, setEstado] = useState<Estado>('POR_CONFIRMAR')
  const [lista, setLista] = useState<Lista | null>(null)
  const [error, setError] = useState(false)
  const [version, setVersion] = useState(0)
  const [aviso, setAviso] = useState('')
  const [numeros, setNumeros] = useState<Record<number, string>>({})
  const [motivos, setMotivos] = useState<Record<number, string>>({})
  const [ocupado, setOcupado] = useState<number | 'csv' | null>(null)

  useEffect(() => {
    let activo = true
    setLista(null)
    api<Lista>(`/sorteo/admin/papel/?estado=${estado}`)
      .then((r) => {
        if (!activo) return
        setLista(r)
        setError(false)
      })
      .catch(() => activo && setError(true))
    return () => {
      activo = false
    }
  }, [estado, version])

  async function accion(p: Pedido, tipo: 'confirmar' | 'rechazar') {
    setOcupado(p.id)
    setAviso('')
    try {
      const body = tipo === 'confirmar' ? { numero: numeros[p.id] ?? p.numero } : { motivo: motivos[p.id] ?? '' }
      const r = await api<{ numero: string }>(`/sorteo/admin/papel/${p.id}/${tipo}/`, { method: 'POST', body })
      setAviso(tipo === 'confirmar' ? `Papel N° ${r.numero} confirmado a ${p.cuenta.nombre}. Le llega un correo.` : `Pedido de ${p.cuenta.nombre} rechazado.`)
      setVersion((v) => v + 1)
    } catch (err) {
      setAviso(err instanceof ApiError ? err.message : 'No se pudo guardar. Prueba de nuevo.')
    } finally {
      setOcupado(null)
    }
  }

  async function subir(archivo: File | undefined) {
    if (!archivo) return
    setOcupado('csv')
    setAviso('')
    const datos = new FormData()
    datos.append('archivo', archivo)
    try {
      const r = await apiForm<{ cargados: number; total_errores: number; errores: { fila: number; error: string }[]; confirmados_solos: number }>(
        '/sorteo/admin/papel/cargar/', datos, 'POST')
      const errores = r.total_errores
        ? ` ${r.total_errores} fila(s) con problemas: ${r.errores.slice(0, 5).map((e) => `fila ${e.fila} (${e.error})`).join(', ')}.`
        : ''
      setAviso(`Cargados ${r.cargados} tickets de papel. Se confirmaron solos ${r.confirmados_solos}.${errores}`)
      setVersion((v) => v + 1)
    } catch (err) {
      setAviso(err instanceof ApiError ? err.message : 'No se pudo cargar el archivo.')
    } finally {
      setOcupado(null)
    }
  }

  return (
    <>
      <Encabezado
        titulo="Tickets de papel"
        descripcion="Clientes que llenaron un ticket a mano y lo registran desde su tarjeta (enlace paseoaranjuez360.tech/sorteo/papel). Compara con la foto del papel y confirma: al cliente le llega un correo."
        ejemplo={false}
      />

      <section aria-label="Cargar planilla de papeles" className={`${panel} mb-space-md flex flex-wrap items-center gap-space-sm p-space-md`}>
        <p className="basis-full font-body-sm text-body-sm text-on-surface-variant">
          Planilla con lo que dicen los papeles (columnas: numero, nombres, apellidos, correo, celular). En Excel: «Guardar como → CSV».
          Si el papel trae el correo o el celular que la persona verificó, su pedido se confirma solo. Papeles cargados: {lista?.cargados ?? '…'}.
        </p>
        <label className={`${principal} cursor-pointer`}>
          {ocupado === 'csv' ? 'Cargando…' : 'Subir planilla CSV'}
          <input type="file" accept=".csv,text/csv" className="sr-only" disabled={ocupado !== null}
            onChange={(e) => { void subir(e.target.files?.[0]); e.target.value = '' }} />
        </label>
        <button type="button" className={boton} onClick={descargarPlantilla}>Descargar plantilla</button>
      </section>

      <div role="tablist" aria-label="Estado" className="mb-space-md flex flex-wrap gap-space-sm">
        {PESTANAS.map((p) => (
          <button key={p.estado} type="button" role="tab" aria-selected={estado === p.estado}
            className={estado === p.estado ? principal : boton} onClick={() => setEstado(p.estado)}>
            {p.texto}{lista?.conteos[p.estado] !== undefined ? ` (${lista.conteos[p.estado]})` : ''}
          </button>
        ))}
      </div>

      {aviso && <p role="status" className="mb-space-md font-body-sm text-body-sm text-secondary">{aviso}</p>}

      {error ? (
        <Mensaje titulo="No se pudo cargar la lista" error accion={<button type="button" className={boton} onClick={() => setVersion((v) => v + 1)}>Reintentar</button>} />
      ) : lista === null ? (
        <p role="status" className="font-body-md text-body-md text-on-surface-variant">Cargando…</p>
      ) : lista.results.length === 0 ? (
        <Mensaje titulo={estado === 'POR_CONFIRMAR' ? 'No hay pedidos por confirmar' : 'Todavía no hay ninguno'}>
          Los clientes registran su ticket de papel desde paseoaranjuez360.tech/sorteo/papel.
        </Mensaje>
      ) : (
        <div className={`${panel} overflow-x-auto`}>
          <table aria-label="Tickets de papel" className="w-full">
            <thead>
              <tr>
                <th className={th}>N° papel</th><th className={th}>Cliente (verificado)</th><th className={th}>Lo que dice el papel</th>
                <th className={th}>Mensaje</th><th className={th}>{estado === 'POR_CONFIRMAR' ? 'Acción' : 'Estado'}</th>
              </tr>
            </thead>
            <tbody>
              {lista.results.map((p) => (
                <tr key={p.id} className="align-top">
                  <td className={td}>
                    {estado === 'POR_CONFIRMAR' ? (
                      <input aria-label={`Número de papel de ${p.cuenta.nombre}`} className={`${campo} w-28`} maxLength={20}
                        value={numeros[p.id] ?? p.numero} placeholder="¿?" onChange={(e) => setNumeros({ ...numeros, [p.id]: e.target.value })} />
                    ) : (p.numero || '—')}
                    {p.confirmado_a_otra && <p className="mt-1 font-body-sm text-body-sm text-error">Ya confirmado a otra persona</p>}
                  </td>
                  <td className={td}>
                    <p className="font-semibold">{p.cuenta.nombre}</p>
                    <p>{p.cuenta.correo}{p.cuenta.correo_verificado ? ' ✓' : ''}</p>
                    <p>{p.cuenta.celular}{p.cuenta.celular_verificado ? ' ✓' : ''}</p>
                  </td>
                  <td className={td}>
                    {p.papel ? (<><p>{p.papel.nombre || '—'}</p><p>{p.papel.correo}</p><p>{p.papel.celular}</p></>) : <span className="text-on-surface-variant">Sin cargar: mira la foto</span>}
                  </td>
                  <td className={td}>{p.mensaje || '—'}</td>
                  <td className={td}>
                    {estado === 'POR_CONFIRMAR' ? (
                      <div className="flex min-w-56 flex-col gap-1">
                        <button type="button" className={principal} disabled={ocupado !== null} onClick={() => void accion(p, 'confirmar')}>Confirmar</button>
                        <input aria-label={`Motivo de rechazo para ${p.cuenta.nombre}`} className={campo} maxLength={200} placeholder="Motivo si rechazas"
                          value={motivos[p.id] ?? ''} onChange={(e) => setMotivos({ ...motivos, [p.id]: e.target.value })} />
                        <button type="button" className={boton} disabled={ocupado !== null || (motivos[p.id] ?? '').trim().length < 3}
                          onClick={() => void accion(p, 'rechazar')}>Rechazar</button>
                      </div>
                    ) : estado === 'CONFIRMADO' ? (p.confirmado_solo ? 'Confirmado solo (coincidió el contacto)' : 'Confirmado') : `Rechazado: ${p.motivo}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
