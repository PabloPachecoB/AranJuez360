export interface CampaniaFidelizacion {
  id: string;
  nombre: string;
  estado?: "ACTIVA" | "PAUSADA" | "CERRADA";
  fechaSorteo?: string | null;
}

export interface ParticipanteFidelizacion {
  id: string;
  /** Puesto en el ranking de toda la campaña (también al buscar). Sin compras vigentes: null. */
  puesto?: number | null;
  nombre: string;
  correo: string;
  celular: string;
  codigo: string;
  puntos: number;
  participaciones: number;
  /** Tickets VÁLIDOS guardados (los que entran al sorteo). Si no coincide con `puntos`, hay un desfase. */
  tickets?: number;
  montoAprobadoBs: number;
  sobranteBs: number;
  campaniaId: string;
  cedula?: string;
  fechaNacimiento?: string | null;
  correoVerificado?: boolean;
  celularVerificado?: boolean;
  registradaEn?: string;
}

export type EstadoCompraFidelizacion = "PENDIENTE" | "APROBADA" | "RECHAZADA" | "DEVUELTA";
export type EstadoImagenComprobante = "disponible" | "fallida";
export type EstadoOcrComprobante = "PENDIENTE" | "PROCESANDO" | "COMPLETADO" | "FALLIDO";

export interface CompraFidelizacion {
  id: string;
  participanteId: string;
  campaniaId: string;
  localNombre: string;
  fecha: string;
  numeroComprobante: string;
  cuf?: string;
  montoBs: number;
  estado: EstadoCompraFidelizacion;
  imagenEstado: EstadoImagenComprobante;
  ocrEstado: EstadoOcrComprobante;
  ocrTexto: string | null;
  operador: string | null;
  fechaAprobacion: string | null;
  /** Ruta del API para bajar la foto (con la sesión del admin). Sin foto: null. */
  fotoRuta: string | null;
  motivoDevolucion: string;
}

export interface RankingParticipantes {
  campanias: CampaniaFidelizacion[];
  campania: CampaniaFidelizacion | null;
  participantes: ParticipanteFidelizacion[];
  total: number;
  pagina: number;
  paginas: number;
  resumen: { participantes: number; puntos: number; montoBs: number };
  /** Solo cuando el sorteo cerró: el primero del ranking. */
  ganador: ParticipanteFidelizacion | null;
  /** El primero y el segundo tienen los mismos puntos: decidió el desempate. */
  empateEnPuntos: boolean;
  desempate: string;
}

export type EstadoTarjeta = "ACTIVA" | "BLOQUEADA" | "PENDIENTE" | "BAJA";
export type EstadoPase = "SIN_EMITIR" | "PENDIENTE" | "SINCRONIZADO" | "ERROR" | "NO_DISPONIBLE";

export interface EventoTarjeta {
  tipo: string;
  texto: string;
  detalle: string;
  actor: string | null;
  fecha: string;
}

/** Estado de la tarjeta (no de la campaña): bloqueo, pases de Wallet y lo que se hizo con ella. */
export interface TarjetaParticipante {
  estado: EstadoTarjeta;
  pases: { google: EstadoPase; apple: EstadoPase };
  auditoria: EventoTarjeta[];
}

export type ResultadoFichaParticipante =
  | { estado: "disponible"; participante: ParticipanteFidelizacion; campania: CampaniaFidelizacion; compras: CompraFidelizacion[]; tarjeta: TarjetaParticipante; tickets: string[]; envios: EnvioAdmin[] }
  | { estado: "no_encontrado" };

export interface EnvioAdmin {
  id: number; comprobante: string; nit_emisor: string; monto: string; fecha_factura: string
  estado: 'PENDIENTE' | 'APROBADA' | 'RECHAZADA'; enviada_en: string; revisada_por: string | null
  motivo_rechazo: string; tiene_foto: boolean
  cuf?: string
}

export type ResultadoComprobante =
  | { estado: "disponible"; participante: ParticipanteFidelizacion; campania: CampaniaFidelizacion; compra: CompraFidelizacion }
  | { estado: "no_encontrado" };
