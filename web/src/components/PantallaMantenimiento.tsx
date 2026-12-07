import { useEffect, useState } from 'react'
import { alEntrarEnMantenimiento } from '../api/mantenimiento'

// Muestra public/mantenimiento.html (la misma página que ve quien entra con el sistema caído) a pantalla
// completa. La página revisa /api/v1/salud/ y, al volver, avisa con postMessage: se cierra sola.
export default function PantallaMantenimiento() {
  const [visible, setVisible] = useState(false)

  useEffect(() => alEntrarEnMantenimiento(() => setVisible(true)), [])

  useEffect(() => {
    if (!visible) return
    function alMensaje(e: MessageEvent) {
      if (e.origin === window.location.origin && e.data?.tipo === 'paseo:sistema-listo') setVisible(false)
    }
    window.addEventListener('message', alMensaje)
    return () => window.removeEventListener('message', alMensaje)
  }, [visible])

  if (!visible) return null
  return (
    <div role="dialog" aria-modal="true" aria-label="Estamos trabajando aquí" className="fixed inset-0 z-[9999]">
      <iframe src="/mantenimiento.html?embebida=1" title="Estamos trabajando aquí" className="size-full border-0" />
    </div>
  )
}
