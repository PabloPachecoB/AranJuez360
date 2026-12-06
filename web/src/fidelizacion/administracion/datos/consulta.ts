import type { CompraFidelizacion } from "./tipos";

// El ranking (búsqueda, orden y páginas) lo arma el servidor. Aquí quedan las ayudas de la URL
// y los filtros del historial de un participante (sus compras ya están todas en la ficha).
export const TAMANO_PAGINA = 10;
export const TAMANO_HISTORIAL = 5;

export function actualizarParametroConsulta(parametros: URLSearchParams, clave: string, valor: string) {
  const siguientes = new URLSearchParams(parametros);
  if (valor) siguientes.set(clave, valor);
  else siguientes.delete(clave);
  siguientes.delete("pagina");
  return siguientes;
}

export function parametrosDeRegresoLista(parametros: URLSearchParams) {
  const siguientes = new URLSearchParams(parametros);
  for (const clave of ["historialPagina", "historialLocal", "historialDesde", "historialHasta", "historialEstado"]) siguientes.delete(clave);
  return siguientes;
}

export interface FiltrosActividad {
  local: string;
  desde: string;
  hasta: string;
  participaciones?: string;
  estado?: string;
}

function fechaValida(valor: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(valor)) return false;
  const fecha = new Date(`${valor}T00:00:00Z`);
  return Number.isFinite(fecha.getTime()) && fecha.toISOString().slice(0, 10) === valor;
}

export function validarPeriodo(desde: string, hasta: string): string | null {
  if ((desde && !fechaValida(desde)) || (hasta && !fechaValida(hasta))) return "Introduce fechas válidas para el periodo.";
  if (desde && hasta && desde > hasta) return "La fecha inicial no puede ser posterior a la fecha final.";
  return null;
}

export function filtrarCompras(compras: readonly CompraFidelizacion[], filtros: FiltrosActividad) {
  if (validarPeriodo(filtros.desde, filtros.hasta)) return [];
  // `fecha` viene completa (ISO con hora): se compara solo el día.
  return compras.filter((compra) => (!filtros.local || compra.localNombre === filtros.local)
    && (!filtros.desde || compra.fecha.slice(0, 10) >= filtros.desde)
    && (!filtros.hasta || compra.fecha.slice(0, 10) <= filtros.hasta)
    && (!filtros.estado || compra.estado === filtros.estado));
}

export function actualizarPaginaHistorial(parametros: URLSearchParams, pagina: number) {
  const siguientes = new URLSearchParams(parametros);
  if (pagina <= 1) siguientes.delete("historialPagina");
  else siguientes.set("historialPagina", String(pagina));
  return siguientes;
}

export function normalizarPagina(valor: string | null, totalPaginas: number) {
  const parseada = valor !== null && /^\d+$/.test(valor) ? Number(valor) : NaN;
  const paginaSolicitada = Number.isSafeInteger(parseada) && parseada > 0 ? parseada : 1;
  const maximo = Math.max(1, totalPaginas);
  return {
    pagina: Math.min(paginaSolicitada, maximo),
    necesitaNormalizar: valor !== null && (!Number.isSafeInteger(parseada) || parseada < 1 || parseada > maximo),
  };
}
