// Datos reales del Sorteo Paseo para el admin (backend/sorteo/ranking.py). Solo el rol ADMIN puede leerlos.
import { api, ApiError, apiBlob, qs } from "../../../api/client";
import type {
  CampaniaFidelizacion,
  CompraFidelizacion,
  ParticipanteFidelizacion,
  RankingParticipantes,
  ResultadoComprobante,
  ResultadoFichaParticipante,
} from "./tipos";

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
  monto: string;
  sobrante: string;
}

interface CompraApi {
  id: number;
  local: string;
  fecha: string;
  comprobante: string;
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
  montoAprobadoBs: Number(p.monto),
  sobranteBs: Number(p.sobrante),
  campaniaId,
});

const compra = (c: CompraApi, participanteId: string, campaniaId: string): CompraFidelizacion => ({
  id: String(c.id),
  participanteId,
  campaniaId,
  localNombre: c.local,
  fecha: c.fecha,
  numeroComprobante: c.comprobante,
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
    const datos = await api<{ campania: CampaniaApi; participante: ParticipanteApi; compras: CompraApi[] }>(
      `/sorteo/admin/participantes/${encodeURIComponent(id)}/${qs({ campania: campaniaId })}`,
    );
    const c = String(datos.campania.id);
    return {
      estado: "disponible",
      campania: campania(datos.campania),
      participante: participante(datos.participante, c),
      compras: datos.compras.map((x) => compra(x, id, c)),
    };
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return { estado: "no_encontrado" };
    throw err;
  }
}

/** Baja el PDF del historial (compras, quién las registró y fotos de los tickets) y lo guarda en el equipo. */
export async function descargarHistorialPdf(participante: ParticipanteFidelizacion, campaniaId: string) {
  const blob = await apiBlob(
    `/sorteo/admin/participantes/${encodeURIComponent(participante.id)}/pdf/${qs({ campania: campaniaId })}`,
  );
  const url = URL.createObjectURL(blob);
  const enlace = document.createElement("a");
  enlace.href = url;
  enlace.download = `historial-${participante.codigo || participante.id}.pdf`;
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export async function cargarComprobante(participanteId: string, compraId: string, campaniaId = ""): Promise<ResultadoComprobante> {
  const ficha = await cargarFichaParticipante(participanteId, campaniaId);
  if (ficha.estado !== "disponible") return ficha;
  const encontrada = ficha.compras.find((c) => c.id === compraId);
  return encontrada
    ? { estado: "disponible", participante: ficha.participante, campania: ficha.campania, compra: encontrada }
    : { estado: "no_encontrado" };
}
