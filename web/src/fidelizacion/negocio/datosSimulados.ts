// Datos de mentira: todavía no existe el endpoint que registre una compra (es tarea de
// "Backend compartido de fidelización", sin asignar — ver docs/FIDELIZACION_EQUIPO.md).
// La consulta del código del cliente ya es real (ver api.ts). Aquí se simulan los casos
// de la issue #45 que dependen de la compra: duplicada, Wallet pendiente y corte de red.
//
// Para probarlos con cualquier tarjeta, usa estos comprobantes:
//   SIM-WALLET...  la compra se aprueba, pero Wallet queda pendiente de sincronizar
//   SIM-SINRED...  la primera confirmación pierde la respuesta por un corte de red
import { ErrorRed, type CompraRegistrada } from "./tipos";

const MENSAJE_SIN_INTERNET = "No hay conexión a internet. Revisa tu red e inténtalo de nuevo.";

function sinInternet(): boolean {
  return typeof navigator !== "undefined" && navigator.onLine === false;
}

/** Dos escrituras del mismo ticket ("f-0001 " y "F-0001") cuentan como una sola. */
function claveComprobante(comprobante: string): string {
  return comprobante.trim().toUpperCase();
}

// Compras ya procesadas, por clave de idempotencia: reenviar la misma compra devuelve el
// resultado anterior en vez de registrarla otra vez (doble clic, reintento tras un corte).
const comprasPorClave = new Map<string, CompraRegistrada>();
// Claves de compras SIM-SINRED a las que ya se les "perdió" la respuesta una vez.
const clavesConRespuestaPerdida = new Set<string>();
let contadorCompras = 1;

let historial: CompraRegistrada[] = [
  {
    id: "demo-1",
    codigo: "PA-TEST01",
    nombreReducido: "María G.",
    comprobante: "F-0001",
    monto: 150,
    fecha: new Date(Date.now() - 1000 * 60 * 60 * 6).toISOString(),
    estadoSincronizacion: "sincronizado",
  },
];

/** Simula POST /sorteo-paseo/negocio/compras/ — detecta si ya se registró la misma compra. */
export function registrarCompra(
  codigo: string,
  nombreReducido: string,
  comprobante: string,
  monto: number,
  claveIdempotencia: string,
): Promise<CompraRegistrada> {
  return new Promise((resolve, reject) => {
    setTimeout(() => {
      if (sinInternet()) {
        reject(new ErrorRed(MENSAJE_SIN_INTERNET));
        return;
      }
      // Misma clave = misma compra: se devuelve lo ya registrado, sin acreditar de nuevo.
      const previa = comprasPorClave.get(claveIdempotencia);
      if (previa) {
        resolve(previa);
        return;
      }
      // El comprobante es único dentro del local, sin importar el cliente ni el monto.
      // La simulación tiene un solo local, así que basta con mirar su historial.
      const clave = claveComprobante(comprobante);
      if (historial.some((c) => claveComprobante(c.comprobante) === clave)) {
        reject(new Error(`El comprobante ${comprobante.trim()} ya fue registrado en este local.`));
        return;
      }
      contadorCompras += 1;
      const compra: CompraRegistrada = {
        id: `demo-${contadorCompras}`,
        codigo,
        nombreReducido,
        comprobante,
        monto,
        fecha: new Date().toISOString(),
        // Si Wallet falla, la compra queda aprobada igual y la sincronización se reintenta aparte.
        estadoSincronizacion: clave.startsWith("SIM-WALLET") ? "pendiente" : "sincronizado",
      };
      historial = [compra, ...historial];
      comprasPorClave.set(claveIdempotencia, compra);

      // Corte de red típico: el servidor ya guardó la compra, pero la respuesta no llega.
      // Reintentar con la misma clave devuelve esa compra sin duplicarla.
      if (clave.startsWith("SIM-SINRED") && !clavesConRespuestaPerdida.has(claveIdempotencia)) {
        clavesConRespuestaPerdida.add(claveIdempotencia);
        reject(new ErrorRed("Se perdió la conexión antes de recibir la respuesta."));
        return;
      }
      resolve(compra);
    }, 700);
  });
}

/** Simula el reintento de actualizar el pase de Wallet de una compra ya aprobada. */
export function sincronizarPase(idCompra: string): Promise<CompraRegistrada> {
  return new Promise((resolve, reject) => {
    setTimeout(() => {
      if (sinInternet()) {
        reject(new ErrorRed(MENSAJE_SIN_INTERNET));
        return;
      }
      const actual = historial.find((c) => c.id === idCompra);
      if (!actual) {
        reject(new Error("No se encontró la compra."));
        return;
      }
      const actualizada: CompraRegistrada = { ...actual, estadoSincronizacion: "sincronizado" };
      historial = historial.map((c) => (c.id === idCompra ? actualizada : c));
      for (const [clave, compra] of comprasPorClave) {
        if (compra.id === idCompra) comprasPorClave.set(clave, actualizada);
      }
      resolve(actualizada);
    }, 600);
  });
}

export function obtenerHistorialLocal(): CompraRegistrada[] {
  return historial;
}
