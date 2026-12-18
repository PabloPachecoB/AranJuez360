export interface ClienteResuelto {
  codigo: string;
  nombreReducido: string;
  /** Solo recepción y admin: datos del cupón que le faltan a la tarjeta (sin sus valores). */
  faltanDatosCupon?: ("cedula" | "fecha_nacimiento")[];
  /** Solo recepción: apellidos completos, para compararlos con el nombre de la factura. */
  apellidos?: string;
  /** Solo recepción: sin correo verificado, sus tickets no le llegan por correo (se imprimen). */
  sinCorreo?: boolean;
}

/**
 * Estado de la tarjeta Wallet del cliente tras la compra:
 * "pendiente": la compra ya está aprobada; el pase se actualiza solo en unos minutos (trabajador en segundo plano).
 * "sin_wallet": el cliente no guardó su tarjeta en Wallet; ve sus puntos en la web.
 */
export type EstadoWallet = "sincronizado" | "pendiente" | "sin_wallet";

/** Falló la conexión: la compra puede haberse guardado o no, así que se reintenta con la misma clave. */
export class ErrorRed extends Error {
  constructor(mensaje: string) {
    super(mensaje);
    this.name = "ErrorRed";
  }
}

export interface ProgresoCliente {
  puntos: number;
  participaciones: number;
  sobrante: string;
  faltan: string;
}

export interface CompraRegistrada {
  id: number;
  codigo: string;
  nombreReducido: string;
  /** Número de factura o ticket, en mayúsculas y sin espacios sobrantes (así lo guarda el servidor). */
  comprobante: string;
  monto: number;
  fecha: string;
  estado: "APROBADA" | "DEVUELTA";
  motivoDevolucion: string;
  wallet: EstadoWallet;
  /** Solo al registrarla: puntos del cliente en el sorteo en curso, calculados por el servidor. */
  progreso?: ProgresoCliente;
  /** La misma compra ya estaba registrada (reintento con la misma clave): no sumó de nuevo. */
  yaRegistrada?: boolean;
  /** NIT de quien emitió la factura (recepción). */
  nitEmisor?: string;
  /** Solo al registrarla: tickets que esta compra le dio y todos sus tickets válidos (N-000001…). */
  ticketsNuevos?: string[];
  tickets?: string[];
}

/** Caja de un local (sus compras) o recepción del Paseo (facturas de cualquier local, por NIT + número). */
export type ModoEscaner = "caja" | "recepcion";
