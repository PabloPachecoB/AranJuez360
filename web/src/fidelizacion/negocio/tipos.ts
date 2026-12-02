export interface ClienteResuelto {
  codigo: string;
  nombreReducido: string;
}

/** "pendiente": la compra ya está aprobada y su pase de Wallet se actualizará en un reintento. */
export type EstadoSincronizacion = "sincronizado" | "pendiente";

/** Falló la conexión: la compra puede haberse guardado o no, así que se reintenta con la misma clave. */
export class ErrorRed extends Error {
  constructor(mensaje: string) {
    super(mensaje);
    this.name = "ErrorRed";
  }
}

export interface CompraRegistrada {
  id: string;
  codigo: string;
  nombreReducido: string;
  /** Número de factura o ticket, tal como lo escribe el negocio (sin espacios sobrantes). */
  comprobante: string;
  monto: number;
  fecha: string;
  estadoSincronizacion: EstadoSincronizacion;
}
