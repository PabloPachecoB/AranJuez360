// Llamadas al API del Sorteo Paseo (/api/v1/sorteo/). Usa su propia sesión (cabecera `Tarjeta`),
// nunca los tokens de los paneles.

import { sesionSimulada } from "./simulacion";
import { sesionTarjeta } from "./sesion";
import { avisarSiMantenimiento } from "../api/mantenimiento";
import type {
  ApiSorteo,
  CampaniaPublica,
  CodigoError,
  DatoCupon,
  DatosRegistro,
  Desafio,
  RespuestaAppleWallet,
  RespuestaGoogleWallet,
  RespuestaVerificar,
  Tarjeta,
} from "./tipos";

const BACKEND = (import.meta.env.VITE_BACKEND_URL ?? "").replace(/\/$/, "");
const BASE = `${BACKEND}/api/v1/sorteo`;

export class SorteoApiError extends Error {
  status: number;
  codigo: CodigoError | string;
  /** Errores por campo de DRF ({campo: ["mensaje"]}). */
  campos: Record<string, string>;
  constructor(status: number, codigo: CodigoError | string, mensaje: string, campos: Record<string, string> = {}) {
    super(mensaje);
    this.status = status;
    this.codigo = codigo;
    this.campos = campos;
  }
}

function aTexto(valor: unknown): string {
  return Array.isArray(valor) ? String(valor[0] ?? "") : typeof valor === "string" ? valor : "";
}

async function pedir<T>(ruta: string, opciones: { metodo?: "GET" | "POST" | "DELETE"; cuerpo?: unknown; sesion?: boolean } = {}): Promise<T> {
  const { metodo = "GET", cuerpo, sesion = false } = opciones;
  const cabeceras: Record<string, string> = {};
  const esForm = cuerpo instanceof FormData;
  if (cuerpo !== undefined && !esForm) cabeceras["Content-Type"] = "application/json";
  if (sesion) {
    const token = sesionTarjeta.obtener();
    if (token) cabeceras["Authorization"] = `Tarjeta ${token}`;
  }

  let res: Response;
  try {
    res = await fetch(`${BASE}${ruta}`, {
      method: metodo,
      headers: cabeceras,
      body: esForm ? cuerpo : cuerpo !== undefined ? JSON.stringify(cuerpo) : undefined,
    });
  } catch {
    throw new SorteoApiError(0, "red", "Sin conexión. Revisa tu internet.");
  }

  if (res.status === 204) return undefined as T;
  if (res.ok) return (await res.json()) as T;
  avisarSiMantenimiento(res.status);

  let datos: Record<string, unknown> = {};
  try {
    datos = (await res.json()) as Record<string, unknown>;
  } catch {
    // respuesta sin cuerpo JSON
  }
  const codigo = aTexto(datos.codigo);
  if (sesion && res.status === 401) sesionTarjeta.borrar();
  // Caída del servidor o del proxy (sin un error nuestro): se dice claro y no como «error inesperado».
  if (res.status >= 500 && !codigo) {
    throw new SorteoApiError(res.status, "servicio_no_disponible", "No disponible por ahora. Prueba en unos minutos.");
  }
  const campos: Record<string, string> = {};
  for (const [campo, valor] of Object.entries(datos)) {
    if (campo !== "detail" && campo !== "codigo") campos[campo] = aTexto(valor);
  }
  const primerCampo = Object.values(campos).find(Boolean);
  const mensaje = aTexto(datos.detail) || primerCampo || "Algo salió mal. Prueba de nuevo.";
  throw new SorteoApiError(res.status, codigo, mensaje, campos);
}

const real: ApiSorteo = {
  campania: () => pedir<CampaniaPublica>("/campania/"),
  registro: (datos: DatosRegistro) => pedir<Desafio>("/registro/", { metodo: "POST", cuerpo: datos }),
  verificar: (desafio, codigo) => pedir<RespuestaVerificar>("/verificar/", { metodo: "POST", cuerpo: { desafio, codigo } }),
  reenviar: (desafio) => pedir<Desafio>("/reenviar/", { metodo: "POST", cuerpo: { desafio } }),
  recuperar: (contacto) => pedir<Desafio>("/recuperar/", { metodo: "POST", cuerpo: { contacto } }),
  miTarjeta: () => pedir<Tarjeta>("/mi-tarjeta/", { sesion: true }),
  googleWallet: () => pedir<RespuestaGoogleWallet>("/mi-tarjeta/google-wallet/", { metodo: "POST", sesion: true }),
  appleWallet: async () => {
    const { ruta, estado } = await pedir<RespuestaAppleWallet>("/mi-tarjeta/apple-wallet/", { metodo: "POST", sesion: true });
    return { url: `${BACKEND}${ruta}`, estado };
  },
  cerrarSesion: () => pedir<void>("/mi-tarjeta/cerrar-sesion/", { metodo: "POST", sesion: true }),
  darDeBaja: (confirmacion: string) =>
    pedir<void>("/mi-tarjeta/dar-de-baja/", { metodo: "POST", sesion: true, cuerpo: { confirmacion } }),
  completarDatosCupon: (datos) =>
    pedir<{ faltan_datos_cupon: DatoCupon[] }>("/mi-tarjeta/datos-cupon/", { metodo: "POST", sesion: true, cuerpo: datos }),
};

/** Solo en desarrollo y con VITE_SORTEO_SIMULADO=1: datos de ejemplo sin backend. */
export const SIMULADO = import.meta.env.DEV && import.meta.env.VITE_SORTEO_SIMULADO === "1";

export const api: ApiSorteo = SIMULADO ? sesionSimulada(SorteoApiError) : real;

// --- Facturas que el cliente sube desde su tarjeta (recepción las revisa) ---

export type EstadoFacturaEnviada = "PENDIENTE" | "APROBADA" | "RECHAZADA";

export interface FacturaEnviada {
  id: number;
  nit_emisor: string;
  comprobante: string;
  cuf?: string;
  monto: string;
  fecha_factura: string;
  estado: EstadoFacturaEnviada;
  motivo_rechazo: string;
  enviada_en: string;
  tiene_foto?: boolean;
}

export function misFacturas(): Promise<{ results: FacturaEnviada[] }> {
  return pedir("/mi-tarjeta/facturas/", { sesion: true });
}

export function subirFactura(datos: {
  nit: string;
  numero: string;
  cuf?: string;
  monto: string;
  fecha: string;
  /** Opcional solo si el QR se escaneó (el servidor comprueba el CUF con el NIT y el número). */
  foto: File | null;
  clave: string;
}): Promise<FacturaEnviada & { ya_enviada: boolean }> {
  const form = new FormData();
  form.append("nit_emisor", datos.nit);
  form.append("comprobante", datos.numero);
  if (datos.cuf) form.append("cuf", datos.cuf);
  form.append("monto", datos.monto.replace(",", "."));
  form.append("fecha_factura", datos.fecha);
  form.append("clave", datos.clave);
  if (datos.foto) form.append("foto", datos.foto);
  return pedir("/mi-tarjeta/facturas/", { metodo: "POST", cuerpo: form, sesion: true });
}

/** Retira una factura que todavía nadie revisó (se borra con su foto). */
export function retirarFactura(id: number): Promise<void> {
  return pedir(`/mi-tarjeta/facturas/${id}/`, { metodo: "DELETE", sesion: true });
}

/** Botón «Sube tus facturas» del Wallet: cambia la llave del pase por una sesión que solo ve y sube facturas. */
export function entrarDesdeWallet(llave: string): Promise<{ sesion: string; alcance: string }> {
  return pedir("/entrar-wallet/", { metodo: "POST", cuerpo: { llave } });
}
