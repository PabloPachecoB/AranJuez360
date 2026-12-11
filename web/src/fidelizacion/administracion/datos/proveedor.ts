// Datos reales del Sorteo Paseo para el admin (backend/sorteo/ranking.py). Solo el rol ADMIN puede leerlos.
import { api, ApiError, apiBlob, qs } from "../../../api/client";
import type {
  CampaniaFidelizacion,
  CompraFidelizacion,
  ParticipanteFidelizacion,
  RankingParticipantes,
  ResultadoComprobante,
  ResultadoFichaParticipante,
  TarjetaParticipante,
  EnvioAdmin,
} from "./tipos";

// --- Acciones del admin sobre una tarjeta o una compra (cada una queda en la auditoría con su motivo) ---

/** Bloquear (fraude, duplicado) o desbloquear. Bloqueada: la caja rechaza su QR y sale del ranking. */
export function cambiarBloqueo(cuentaId: string, bloquear: boolean, motivo: string) {
  return api<{ estado: TarjetaParticipante["estado"] }>(`/sorteo/admin/cuentas/${encodeURIComponent(cuentaId)}/bloqueo/`, {
    method: "POST",
    body: { bloquear, motivo },
  });
}

/** Quita la cédula de una tarjeta (tipeo o cédula ajena) para que su dueño real pueda registrarla. */
export function quitarCedula(cuentaId: string, motivo: string) {
  return api(`/sorteo/admin/cuentas/${encodeURIComponent(cuentaId)}/quitar-cedula/`, {
    method: "POST",
    body: { motivo },
  });
}

/** Revoca el código de la tarjeta (el QR viejo deja de servir) y emite uno nuevo. */
export function revocarCodigo(cuentaId: string, motivo: string) {
  return api<{ codigo: string }>(`/sorteo/admin/cuentas/${encodeURIComponent(cuentaId)}/revocar-codigo/`, {
    method: "POST",
    body: { motivo },
  });
}

/** Devuelve una compra: deja de sumar puntos y el pase del cliente se actualiza. */
export function devolverCompra(compraId: string, motivo: string) {
  return api(`/sorteo/compras/${encodeURIComponent(compraId)}/devolver/`, { method: "POST", body: { motivo } });
}

interface CampaniaApi {
  id: number;
  nombre: string;
  estado: "ACTIVA" | "PAUSADA" | "CERRADA";
  fecha_sorteo: string | null;
}

interface ParticipanteApi {
  id: number;
  puesto: number | null;
  nombre: string;
  correo: string;
  celular: string;
  codigo: string;
  puntos: number;
  participaciones: number;
  tickets?: number;
  monto: string;
  sobrante: string;
  cedula?: string;
  fecha_nacimiento?: string | null;
  correo_verificado?: boolean;
  celular_verificado?: boolean;
  registrada_en?: string;
}

interface CompraApi {
  id: number;
  local: string;
  fecha: string;
  comprobante: string;
  cuf?: string;
  monto: string;
  estado: "APROBADA" | "DEVUELTA";
  tiene_foto: boolean;
  aprobada_por: string | null;
  motivo_devolucion: string;
}

const campania = (c: CampaniaApi): CampaniaFidelizacion => ({
  id: String(c.id), nombre: c.nombre, estado: c.estado, fechaSorteo: c.fecha_sorteo,
});

const participante = (p: ParticipanteApi, campaniaId: string): ParticipanteFidelizacion => ({
  id: String(p.id),
  puesto: p.puesto,
  nombre: p.nombre,
  correo: p.correo,
  celular: p.celular,
  codigo: p.codigo,
  puntos: p.puntos,
  participaciones: p.participaciones,
  tickets: p.tickets,
  montoAprobadoBs: Number(p.monto),
  sobranteBs: Number(p.sobrante),
  campaniaId,
  cedula: p.cedula,
  fechaNacimiento: p.fecha_nacimiento,
  correoVerificado: p.correo_verificado,
  celularVerificado: p.celular_verificado,
  registradaEn: p.registrada_en,
});

const compra = (c: CompraApi, participanteId: string, campaniaId: string): CompraFidelizacion => ({
  id: String(c.id),
  participanteId,
  campaniaId,
  localNombre: c.local,
  fecha: c.fecha,
  numeroComprobante: c.comprobante,
  cuf: c.cuf,
  montoBs: Number(c.monto),
  estado: c.estado,
  imagenEstado: c.tiene_foto ? "disponible" : "fallida",
  // La lectura automática del ticket (OCR) todavía no existe: queda pendiente.
  ocrEstado: "PENDIENTE",
  ocrTexto: null,
  operador: c.aprobada_por,
  fechaAprobacion: c.fecha,
  fotoRuta: c.tiene_foto ? `/sorteo/compras/${c.id}/foto/` : null,
  motivoDevolucion: c.motivo_devolucion,
});

export async function cargarRanking(filtros: { campania: string; q: string; pagina: number }): Promise<RankingParticipantes> {
  const datos = await api<{
    campanias: CampaniaApi[];
    campania: CampaniaApi | null;
    resultados: ParticipanteApi[];
    total: number;
    pagina: number;
    paginas: number;
    resumen: { participantes: number; puntos: number; monto: string };
    ganador: ParticipanteApi | null;
    empate_en_puntos: boolean;
    desempate: string;
  }>(`/sorteo/admin/participantes/${qs({ campania: filtros.campania, q: filtros.q, pagina: filtros.pagina > 1 ? filtros.pagina : "" })}`);
  const id = datos.campania ? String(datos.campania.id) : "";
  return {
    campanias: datos.campanias.map(campania),
    campania: datos.campania ? campania(datos.campania) : null,
    participantes: datos.resultados.map((p) => participante(p, id)),
    total: datos.total,
    pagina: datos.pagina,
    paginas: datos.paginas,
    resumen: { participantes: datos.resumen.participantes, puntos: datos.resumen.puntos, montoBs: Number(datos.resumen.monto) },
    ganador: datos.ganador ? participante(datos.ganador, id) : null,
    empateEnPuntos: datos.empate_en_puntos,
    desempate: datos.desempate,
  };
}

export async function cargarFichaParticipante(id: string, campaniaId = ""): Promise<ResultadoFichaParticipante> {
  try {
    const datos = await api<{ campania: CampaniaApi; participante: ParticipanteApi; compras: CompraApi[]; cuenta: TarjetaParticipante; tickets?: string[]; envios?: EnvioAdmin[] }>(
      `/sorteo/admin/participantes/${encodeURIComponent(id)}/${qs({ campania: campaniaId })}`,
    );
    const c = String(datos.campania.id);
    return {
      estado: "disponible",
      campania: campania(datos.campania),
      participante: participante(datos.participante, c),
      compras: datos.compras.map((x) => compra(x, id, c)),
      tarjeta: datos.cuenta,
      tickets: datos.tickets ?? [],
      envios: datos.envios ?? [],
    };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return { estado: "no_encontrado" };
    throw err;
  }
}

function guardarArchivo(blob: Blob, nombre: string) {
  const url = URL.createObjectURL(blob);
  const enlace = document.createElement("a");
  enlace.href = url;
  enlace.download = nombre;
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

/** Baja el PDF del historial (compras, quién las registró y fotos de los tickets) y lo guarda en el equipo. */
export async function descargarHistorialPdf(participante: ParticipanteFidelizacion, campaniaId: string) {
  const blob = await apiBlob(
    `/sorteo/admin/participantes/${encodeURIComponent(participante.id)}/pdf/${qs({ campania: campaniaId })}`,
  );
  guardarArchivo(blob, `historial-${participante.codigo || participante.id}.pdf`);
}

/** CSV del ranking o de todas las compras de la campaña (contactos enmascarados; la descarga queda auditada).
 *  «tickets» es la lista oficial para el sorteo en otro sistema (solo campaña cerrada, con cédula y celular).
 *  Devuelve la huella SHA-256 del archivo descargado para anotarla en el acta (null si el navegador no la calcula). */
export interface TicketsFuera {
  edad_minima: number;
  sin_cedula: number;
  sin_fecha_nacimiento: number;
  menores: number;
  cuentas: number;
}

/** Tickets válidos que la lista oficial dejaría fuera: sin cédula o por la edad mínima de la campaña. */
export function cargarTicketsFuera(campaniaId: string): Promise<TicketsFuera> {
  return api<TicketsFuera>(`/sorteo/admin/exportar/tickets/fuera/${qs({ campania: campaniaId })}`);
}

export async function descargarCsv(tipo: "ranking" | "compras" | "tickets", campaniaId: string): Promise<string | null> {
  const blob = await apiBlob(`/sorteo/admin/exportar/${tipo}/${qs({ campania: campaniaId })}`);
  guardarArchivo(blob, `sorteo-${campaniaId}-${tipo}-${new Date().toISOString().slice(0, 10)}.csv`);
  if (!globalThis.crypto?.subtle) return null;
  const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

export async function cargarComprobante(participanteId: string, compraId: string, campaniaId = ""): Promise<ResultadoComprobante> {
  const ficha = await cargarFichaParticipante(participanteId, campaniaId);
  if (ficha.estado !== "disponible") return ficha;
  const encontrada = ficha.compras.find((c) => c.id === compraId);
  return encontrada
    ? { estado: "disponible", participante: ficha.participante, campania: ficha.campania, compra: encontrada }
    : { estado: "no_encontrado" };
}
