// Aviso de mantenimiento: cuando el servidor responde 502/503/504 (se está actualizando), los clientes
// HTTP llaman a avisarSiMantenimiento y la web muestra «Estamos trabajando aquí» encima de la pantalla,
// sin desmontarla: lo que el cajero estaba escribiendo sigue ahí cuando el sistema vuelve.

const EVENTO = 'paseo:mantenimiento'

export function avisarSiMantenimiento(status: number) {
  if (status === 502 || status === 503 || status === 504) window.dispatchEvent(new Event(EVENTO))
}

export function alEntrarEnMantenimiento(fn: () => void) {
  window.addEventListener(EVENTO, fn)
  return () => window.removeEventListener(EVENTO, fn)
}
