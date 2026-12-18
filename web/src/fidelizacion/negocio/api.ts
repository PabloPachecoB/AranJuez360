// Llamadas del escáner de negocio y cajero al Sorteo Paseo. Usan la sesión del panel (JWT).
// Reglas en el servidor (backend/sorteo/compras.py): solo suma con el sorteo en curso y dentro de sus fechas.
import { api, ApiError, apiBlob, apiForm } from "../../api/client";
import { ErrorRed, type ClienteResuelto, type CompraRegistrada, type EstadoWallet, type ModoEscaner, type ProgresoCliente } from "./tipos";

const RUTA_COMPRAS: Record<ModoEscaner, string> = {
  caja: "/sorteo/negocio/compras/",
  recepcion: "/sorteo/recepcion/compras/",
};

const FORMA_CODIGO = /^PA-[A-Z0-9]{6}$/;
const MENSAJE_TARJETA_INVALIDA = "Esta tarjeta no es válida. Pide al cliente que abra su tarjeta de nuevo.";

interface RespuestaResolver {
  referencia: string;
  nombre: string;
  campania_activa: boolean;
  faltan_datos_cupon?: ("cedula" | "fecha_nacimiento")[];
  apellidos?: string;
  sin_correo?: boolean;
}

interface CompraApi {
  id: number;
  codigo: string;
  nombre: string;
  comprobante: string;
  cuf?: string;
  monto: string;
  fecha: string;
  estado: "APROBADA" | "DEVUELTA";
  motivo_devolucion: string;
  wallet: EstadoWallet;
  progreso?: ProgresoCliente;
  ya_registrada?: boolean;
  nit_emisor?: string;
  tickets_nuevos?: string[];
  tickets?: string[];
}

function aCompra(c: CompraApi): CompraRegistrada {
  return {
    id: c.id,
    codigo: c.codigo,
    nombreReducido: c.nombre,
    comprobante: c.comprobante,
    monto: Number(c.monto),
    fecha: c.fecha,
    estado: c.estado,
    motivoDevolucion: c.motivo_devolucion,
    wallet: c.wallet,
    progreso: c.progreso,
    yaRegistrada: c.ya_registrada,
    nitEmisor: c.nit_emisor,
    ticketsNuevos: c.tickets_nuevos,
    tickets: c.tickets,
  };
}

/** Traduce los errores comunes; los de negocio (sorteo en pausa, comprobante repetido…) llegan tal cual. */
function errorDeCaja(err: unknown): Error {
  if (!(err instanceof ApiError)) return new ErrorRed("Sin conexión. Revisa tu internet e inténtalo de nuevo.");
  if (err.status === 401) return new Error("Tu sesión venció. Vuelve a iniciar sesión.");
  // La caja de un local ya no canjea: el servidor explica que es en recepción.
  if (err.status === 403 && err.fields.codigo === "canje_en_recepcion") return new Error(err.message);
  if (err.status === 403) return new Error("Tu usuario no puede registrar compras del sorteo. Revisa que tu cuenta esté activa.");
  if (err.status === 429) return new Error("Demasiadas operaciones seguidas. Espera un minuto e inténtalo de nuevo.");
  if (err.status >= 500) return new ErrorRed("No disponible por ahora. Prueba en unos minutos.");
  return err;
}

/** GET /api/v1/sorteo/resolver/<codigo>/ — nombre reducido del titular de una tarjeta activa. */
export async function resolverCodigo(valor: string): Promise<ClienteResuelto> {
  const codigo = valor.trim().toUpperCase();
  // Un QR cualquiera (un enlace, un texto) no se envía al servidor: no gasta su límite de consultas.
  if (!FORMA_CODIGO.test(codigo)) throw new Error(MENSAJE_TARJETA_INVALIDA);
  try {
    const datos = await api<RespuestaResolver>(`/sorteo/resolver/${codigo}/`);
    return { codigo, nombreReducido: datos.nombre, faltanDatosCupon: datos.faltan_datos_cupon, apellidos: datos.apellidos,
             sinCorreo: datos.sin_correo };
  } catch (err) {
    throw errorDeCaja(err);
  }
}

/** Tarjeta encontrada o creada en el mostrador (atención en persona). */
export interface TarjetaPresencial {
  codigo: string;
  nombre: string;
  /** El carnet ya tenía tarjeta (por ejemplo, la creó un familiar por internet): se usa esa. */
  existente: boolean;
  /** Sin correo ni celular: todo se le entrega impreso. */
  sinContacto: boolean;
}

interface TarjetaPresencialApi {
  codigo: string;
  nombre: string;
  existente: boolean;
  sin_contacto: boolean;
}

const aTarjetaPresencial = (d: TarjetaPresencialApi): TarjetaPresencial =>
  ({ codigo: d.codigo, nombre: d.nombre, existente: d.existente, sinContacto: d.sin_contacto });

/** POST /api/v1/sorteo/recepcion/alta-presencial/ — recepción registra al cliente con su carnet delante. */
export async function altaPresencial(datos: {
  nombres: string;
  apellidos: string;
  cedula: string;
  fechaNacimiento: string;
  explicoTerminos: boolean;
  firmoTerminos: boolean;
}): Promise<TarjetaPresencial> {
  try {
    return aTarjetaPresencial(await api<TarjetaPresencialApi>("/sorteo/recepcion/alta-presencial/", {
      method: "POST",
      body: {
        nombres: datos.nombres, apellidos: datos.apellidos, cedula: datos.cedula,
        fecha_nacimiento: datos.fechaNacimiento, explico_terminos: datos.explicoTerminos,
        firmo_terminos: datos.firmoTerminos,
      },
    }));
  } catch (err) {
    throw errorDeCaja(err);
  }
}

/** POST /api/v1/sorteo/recepcion/buscar-cedula/ — la tarjeta de quien olvidó la suya, por su carnet. */
export async function buscarPorCedula(cedula: string): Promise<TarjetaPresencial> {
  try {
    return aTarjetaPresencial(await api<TarjetaPresencialApi>("/sorteo/recepcion/buscar-cedula/", {
      method: "POST",
      body: { cedula },
    }));
  } catch (err) {
    throw errorDeCaja(err);
  }
}

/** POST /api/v1/sorteo/recepcion/datos-cupon/ — recepción carga o corrige cédula y fecha de nacimiento. */
export async function guardarDatosCupon(codigo: string, cedula: string, fechaNacimiento: string): Promise<void> {
  try {
    await api("/sorteo/recepcion/datos-cupon/", {
      method: "POST",
      body: { codigo, cedula, fecha_nacimiento: fechaNacimiento },
    });
  } catch (err) {
    throw errorDeCaja(err);
  }
}

/**
 * POST /api/v1/sorteo/negocio/compras/ — registra y aprueba la compra.
 * Reintentar con la misma clave (doble clic, corte de red) devuelve la misma compra sin sumar dos veces.
 */
export async function registrarCompra(datos: {
  codigo: string;
  comprobante: string;
  cuf?: string;
  monto: string;
  clave: string;
  foto: File | null;
  nitEmisor?: string;
  fechaFactura?: string;
  /** Recepción marcó la revisión: fecha, tienda del Paseo y apellido del cliente. */
  facturaRevisada?: boolean;
}, modo: ModoEscaner = "caja"): Promise<CompraRegistrada> {
  const form = new FormData();
  form.append("codigo", datos.codigo);
  form.append("comprobante", datos.comprobante);
  if (datos.cuf) form.append("cuf", datos.cuf);
  form.append("monto", datos.monto);
  form.append("clave", datos.clave);
  if (datos.nitEmisor) form.append("nit_emisor", datos.nitEmisor);
  if (datos.fechaFactura) form.append("fecha_factura", datos.fechaFactura);
  if (datos.facturaRevisada) form.append("factura_revisada", "true");
  if (datos.foto) form.append("foto", datos.foto);
  try {
    return aCompra(await apiForm<CompraApi>(RUTA_COMPRAS[modo], form, "POST"));
  } catch (err) {
    throw errorDeCaja(err);
  }
}

/** GET /api/v1/sorteo/negocio/compras/ — últimas compras de este local (nunca las de otros). */
export async function historialLocal(modo: ModoEscaner = "caja"): Promise<CompraRegistrada[]> {
  try {
    const datos = await api<{ results: CompraApi[] }>(RUTA_COMPRAS[modo]);
    return datos.results.map(aCompra);
  } catch (err) {
    throw errorDeCaja(err);
  }
}

/** POST /api/v1/sorteo/compras/<id>/devolver/ — la compra deja de sumar puntos (queda en el historial). */
export async function devolverCompra(id: number, motivo: string): Promise<CompraRegistrada> {
  try {
    return aCompra(await api<CompraApi>(`/sorteo/compras/${id}/devolver/`, { method: "POST", body: { motivo } }));
  } catch (err) {
    throw errorDeCaja(err);
  }
}

// --- Bandeja de recepción: facturas que subieron los clientes desde su tarjeta ---

export interface FacturaPorRevisar {
  id: number;
  nit_emisor: string;
  comprobante: string;
  cuf?: string;
  monto: string;
  fecha_factura: string;
  estado: "PENDIENTE" | "APROBADA" | "RECHAZADA";
  motivo_rechazo: string;
  enviada_en: string;
  cliente: string;
  /** Apellidos completos del cliente, para compararlos con el nombre de la factura. */
  apellidos?: string;
  campania: string;
  tickets_nuevos: string[];
  /** Dato que ya no cumple las reglas (NIT o CUF): hay que corregirlo antes de aprobar. */
  aviso?: string;
  /** False si el cliente escaneó el QR y no subió foto: se revisa en Impuestos con `enlace_sin`. */
  tiene_foto?: boolean;
  /** La factura oficial en la consulta pública del SIN (muestra nombre del cliente, fecha, tienda y monto). */
  enlace_sin?: string;
}

export async function bandejaRecepcion(): Promise<{ total: number; results: FacturaPorRevisar[] }> {
  try {
    return await api("/sorteo/recepcion/bandeja/");
  } catch (err) {
    throw errorDeCaja(err);
  }
}

export async function fotoFacturaEnviada(id: number): Promise<Blob> {
  try {
    return await apiBlob(`/sorteo/recepcion/bandeja/${id}/foto/`);
  } catch (err) {
    throw errorDeCaja(err);
  }
}

export async function aprobarFacturaEnviada(
  id: number,
  correccion: { nit_emisor: string; comprobante: string; monto: string; fecha_factura: string; cuf?: string; factura_revisada: boolean; verificada_en_sin?: boolean },
): Promise<FacturaPorRevisar> {
  try {
    return await api(`/sorteo/recepcion/bandeja/${id}/aprobar/`, {
      method: "POST",
      body: { ...correccion, monto: correccion.monto.replace(",", ".") },
    });
  } catch (err) {
    throw errorDeCaja(err);
  }
}

export async function rechazarFacturaEnviada(id: number, motivo: string): Promise<FacturaPorRevisar> {
  try {
    return await api(`/sorteo/recepcion/bandeja/${id}/rechazar/`, { method: "POST", body: { motivo } });
  } catch (err) {
    throw errorDeCaja(err);
  }
}

/** Dónde se emitió la factura, comparando NIT y sucursal (del CUF) con la lista de tiendas del Paseo. */
export interface UbicacionFactura {
  estado: "sin_lista" | "paseo" | "paseo_sin_sucursal" | "otra_sucursal" | "desconocida";
  texto?: string;
  tienda?: string;
  sucursal?: number | null;
}

/** GET /api/v1/sorteo/recepcion/ubicacion/ — solo un aviso para recepción; si falla, no se muestra nada. */
export async function ubicacionFactura(nit: string, cuf: string, numero: string): Promise<UbicacionFactura> {
  const params = new URLSearchParams({ nit, cuf, numero });
  return api<UbicacionFactura>(`/sorteo/recepcion/ubicacion/?${params}`);
}
