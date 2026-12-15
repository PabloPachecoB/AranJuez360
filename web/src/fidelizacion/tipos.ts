// Contrato de la primera entrega del Sorteo Paseo (ver docs/fidelizacion/PLAN_ENTREGA_1_REGISTRO_Y_CUENTA.md).

export type Canal = "CORREO" | "CELULAR";

/** Por qué no hay una campaña activa: pausada, cerrada o todavía no existe. */
export type EstadoCampania = "ACTIVA" | "PAUSADA" | "CERRADA" | "SIN_CAMPANIA";

export interface CampaniaPublica {
  activa: boolean;
  estado: EstadoCampania;
  nombre: string | null;
  bs_por_punto: string | null;
  /** Monto mínimo por factura para participar (0: sin mínimo). */
  monto_minimo_compra?: string | null;
  /** Edad mínima de la campaña en curso (0: sin límite). */
  edad_minima?: number | null;
  fecha_sorteo: string | null;
  canales: Canal[];
  /** Enlace público a los términos; null mientras el Paseo no lo publique. */
  terminos_url: string | null;
}

export interface DatosRegistro {
  nombres: string;
  apellidos: string;
  correo: string;
  celular: string;
  cedula?: string;
  fecha_nacimiento?: string;
  canal: Canal;
  acepta_terminos: boolean;
}

/** Respuesta de registro, reenvío y recuperación: el destino llega enmascarado. */
export interface Desafio {
  desafio: string;
  canal: Canal;
  destino: string;
  vence_en_minutos: number;
}

export interface Progreso {
  total_aprobado: string;
  puntos: number;
  participaciones: number;
  sobrante: string;
  faltan: string;
  pendientes: number;
}

export interface Tarjeta {
  codigo: string;
  primer_nombre: string;
  campania: Omit<CampaniaPublica, "canales" | "terminos_url">;
  /** Null mientras no haya una campaña activa. */
  progreso: Progreso | null;
  /** Tickets numerados de la campaña en curso (N-000001…): cada uno entra al sorteo final. */
  tickets?: string[];
  pases: { google: EstadoPase; apple: EstadoPase | "NO_DISPONIBLE" };
  /** Datos del cupón que faltan (tarjetas creadas antes de pedirlos). Vacío si está completo. */
  faltan_datos_cupon?: DatoCupon[];
  /** Tickets de papel que el titular registró en la campaña activa. */
  papel?: TicketPapel[];
}

export type EstadoTicketPapel = "POR_CONFIRMAR" | "CONFIRMADO" | "RECHAZADO";

export interface TicketPapel {
  id: number;
  /** Vacío si el cliente no recordaba el número y dejó un mensaje. */
  numero: string;
  estado: EstadoTicketPapel;
  mensaje: string;
  motivo: string;
  creado_en: string;
}

export type DatoCupon = "cedula" | "fecha_nacimiento";

export type EstadoPase = "SIN_EMITIR" | "PENDIENTE" | "SINCRONIZADO" | "ERROR";

export interface RespuestaVerificar {
  sesion: string;
  tarjeta: Tarjeta;
}

export interface RespuestaGoogleWallet {
  url: string;
  estado: EstadoPase;
}

export interface RespuestaAppleWallet {
  /** Ruta relativa al backend del .pkpass (enlace firmado que vence en 5 minutos). */
  ruta: string;
  estado: EstadoPase;
}

/** Códigos de error estables del backend. */
export type CodigoError =
  | "qr_invalido"
  | "campania_inactiva"
  | "desafio_invalido"
  | "codigo_incorrecto"
  | "codigo_vencido"
  | "codigo_agotado"
  | "demasiados_intentos"
  | "contacto_en_uso"
  | "contacto_invalido"
  | "contacto_registrado"
  | "cedula_registrada"
  | "sin_tarjeta"
  | "espera_reenvio"
  | "limite_envios"
  | "canal_no_disponible"
  | "sesion_invalida"
  | "wallet_no_configurado"
  | "wallet_error"
  | "apple_pendiente"
  | "enlace_vencido"
  | "enlace_invalido"
  | "cuenta_bloqueada"
  | "demasiadas_peticiones"
  | "envio_fallido"
  | "servicio_no_disponible"
  | "red";

export interface ApiSorteo {
  campania(): Promise<CampaniaPublica>;
  registro(datos: DatosRegistro): Promise<Desafio>;
  verificar(desafio: string, codigo: string): Promise<RespuestaVerificar>;
  reenviar(desafio: string): Promise<Desafio>;
  recuperar(contacto: string): Promise<Desafio>;
  miTarjeta(): Promise<Tarjeta>;
  googleWallet(): Promise<RespuestaGoogleWallet>;
  /** Devuelve la URL completa del .pkpass para abrirla en Safari. */
  appleWallet(): Promise<{ url: string; estado: EstadoPase }>;
  /** Cierra la sesión en el servidor (en todos los dispositivos). */
  cerrarSesion(): Promise<void>;
  /** Da de baja la tarjeta: borra los datos, anula el QR y el pase. Pide escribir «DAR DE BAJA». */
  darDeBaja(confirmacion: string): Promise<void>;
  /** Completa la cédula y la fecha de nacimiento del cupón (solo lo que falta). */
  completarDatosCupon(datos: { cedula: string; fecha_nacimiento: string }): Promise<{ faltan_datos_cupon: DatoCupon[] }>;
}
