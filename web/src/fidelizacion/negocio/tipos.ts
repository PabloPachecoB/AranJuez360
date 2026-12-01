export interface ClienteResuelto {
  codigo: string;
  nombreReducido: string;
}

export type EstadoSincronizacion = "sincronizado" | "error";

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
