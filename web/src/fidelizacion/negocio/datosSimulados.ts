// Datos de mentira: todavía no existe el endpoint que resuelva un código a su
// cliente real ni el que registre una compra (es tarea de "Backend compartido
// de fidelización", sin asignar — ver docs/FIDELIZACION_EQUIPO.md). Esto
// simula los 3 casos que pide la issue #45: código válido, código revocado y
// compra duplicada.
import type { ClienteResuelto, CompraRegistrada } from "./tipos";

const CLIENTES_DEMO: Record<string, ClienteResuelto> = {
  "PA-TEST01": { codigo: "PA-TEST01", nombreReducido: "María G." },
  "PA-7K3M9X": { codigo: "PA-7K3M9X", nombreReducido: "Alan M." },
};

const CODIGOS_REVOCADOS = new Set(["PA-REVOCADO"]);

/** Dos escrituras del mismo ticket ("f-0001 " y "F-0001") cuentan como una sola. */
function claveComprobante(comprobante: string): string {
  return comprobante.trim().toUpperCase();
}

// Compras ya procesadas, por clave de idempotencia: reenviar la misma compra devuelve el
// resultado anterior en vez de registrarla otra vez (doble clic, reintento tras un corte).
const comprasPorClave = new Map<string, CompraRegistrada>();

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
      const compra: CompraRegistrada = {
        id: `demo-${Date.now()}`,
        codigo,
        nombreReducido,
        comprobante,
        monto,
        fecha: new Date().toISOString(),
        estadoSincronizacion: "sincronizado",
      };
      historial = [compra, ...historial];
      comprasPorClave.set(claveIdempotencia, compra);
      resolve(compra);
    }, 700);
  });
}

export function obtenerHistorialLocal(): CompraRegistrada[] {
  return historial;
}
