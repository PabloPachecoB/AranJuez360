// Datos de mentira: todavía no existe el endpoint que resuelva un código a su
// cliente real ni el que registre una compra (es tarea de "Backend compartido
// de fidelización", sin asignar — ver docs/FIDELIZACION_EQUIPO.md). Esto
// simula los casos que pide la issue #45: código válido, código revocado,
// compra duplicada, Wallet pendiente de sincronizar y corte de red.
//
// Códigos de prueba:
//   PA-TEST01, PA-7K3M9X  clientes normales
//   PA-WALLET             la compra se aprueba, pero Wallet queda pendiente de sincronizar
//   PA-SINRED             la primera confirmación pierde la respuesta por un corte de red
//   PA-REVOCADO           tarjeta revocada
import { ErrorRed, type ClienteResuelto, type CompraRegistrada } from "./tipos";

const CLIENTES_DEMO: Record<string, ClienteResuelto> = {
  "PA-TEST01": { codigo: "PA-TEST01", nombreReducido: "María G." },
  "PA-7K3M9X": { codigo: "PA-7K3M9X", nombreReducido: "Alan M." },
  "PA-WALLET": { codigo: "PA-WALLET", nombreReducido: "Jhojan M." },
  "PA-SINRED": { codigo: "PA-SINRED", nombreReducido: "Carlos L." },
};

const CODIGOS_REVOCADOS = new Set(["PA-REVOCADO"]);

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
// Claves de PA-SINRED a las que ya se les "perdió" la respuesta una vez.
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

/** Simula GET /sorteo-paseo/negocio/resolver/<codigo>/ — cliente real, revocado o inexistente. */
export function resolverCodigo(codigo: string): Promise<ClienteResuelto> {
  return new Promise((resolve, reject) => {
    setTimeout(() => {
      if (sinInternet()) {
        reject(new ErrorRed(MENSAJE_SIN_INTERNET));
        return;
      }
      if (CODIGOS_REVOCADOS.has(codigo)) {
        reject(new Error("Este código fue revocado. No se puede registrar la compra."));
        return;
      }
      const cliente = CLIENTES_DEMO[codigo];
      if (!cliente) {
        reject(new Error("Código no encontrado. Verifica que esté bien escrito o pide que lo vuelvan a mostrar."));
        return;
      }
      resolve(cliente);
    }, 500);
  });
}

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
        estadoSincronizacion: codigo === "PA-WALLET" ? "pendiente" : "sincronizado",
      };
      historial = [compra, ...historial];
      comprasPorClave.set(claveIdempotencia, compra);

      // Corte de red típico: el servidor ya guardó la compra, pero la respuesta no llega.
      // Reintentar con la misma clave devuelve esa compra sin duplicarla.
      if (codigo === "PA-SINRED" && !clavesConRespuestaPerdida.has(claveIdempotencia)) {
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
