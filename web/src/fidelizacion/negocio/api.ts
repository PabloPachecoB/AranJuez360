// Llamadas reales del escáner de negocio y cajero. Usan la sesión del panel (JWT).
// Registrar compras sigue simulado (datosSimulados.ts) hasta que exista ese backend.
import { api, ApiError } from "../../api/client";
import { ErrorRed, type ClienteResuelto } from "./tipos";

const FORMA_CODIGO = /^PA-[A-Z0-9]{6}$/;
const MENSAJE_TARJETA_INVALIDA = "Esta tarjeta no es válida. Pide al cliente que abra su tarjeta de nuevo.";

interface RespuestaResolver {
  referencia: string;
  nombre: string;
  campania_activa: boolean;
}

/** GET /api/v1/sorteo/resolver/<codigo>/ — nombre reducido del titular de una tarjeta activa. */
export async function resolverCodigo(valor: string): Promise<ClienteResuelto> {
  const codigo = valor.trim().toUpperCase();
  // Un QR cualquiera (un enlace, un texto) no se envía al servidor: no gasta su límite de consultas.
  if (!FORMA_CODIGO.test(codigo)) throw new Error(MENSAJE_TARJETA_INVALIDA);

  try {
    const datos = await api<RespuestaResolver>(`/sorteo/resolver/${codigo}/`);
    return { codigo, nombreReducido: datos.nombre };
  } catch (err) {
    if (!(err instanceof ApiError)) throw new ErrorRed("Sin conexión. Revisa tu internet e inténtalo de nuevo.");
    if (err.status === 401) throw new Error("Tu sesión venció. Vuelve a iniciar sesión.");
    if (err.status === 403) throw new Error("Tu usuario no puede consultar tarjetas. Revisa que tu local esté activo.");
    if (err.status === 429) throw new Error("Demasiadas consultas seguidas. Espera un minuto e inténtalo de nuevo.");
    if (err.status >= 500) throw new Error("No disponible por ahora. Prueba en unos minutos.");
    throw err; // p. ej. tarjeta inexistente o revocada: se muestra el mensaje del servidor
  }
}
