// Lee el QR impreso en las facturas bolivianas para no escribir a mano el NIT y el número.
//
// 1) Factura electrónica / en línea (SIAT): el QR es un enlace de consulta de Impuestos con, entre otros,
//    los parámetros nit (NIT del emisor), cuf y numero (número de factura).
//    Ej.: https://siat.impuestos.gob.bo/consulta/QR?nit=1020304025&cuf=4F2A...&numero=123&t=2
// 2) Factura computarizada (antigua, con código de control): datos separados por «|»:
//    NIT emisor | N° factura | N° autorización | fecha | importe total | ...
//
// Lo que no reconoce devuelve null y recepción escribe los datos a mano.
// El servidor vuelve a validar todo; esto solo ahorra escribir.

export interface DatosFactura {
  nit: string;
  numero: string;
  cuf?: string;
  /** Solo las computarizadas traen el monto en el QR; en las electrónicas se escribe mirando la factura. */
  monto?: string;
  /** Fecha AAAA-MM-DD (solo las computarizadas la traen en el QR). */
  fecha?: string;
}

function fechaIso(texto: string): string | undefined {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(texto.trim());
  return m ? `${m[3]}-${m[2]}-${m[1]}` : undefined;
}

function desdeEnlaceSiat(texto: string): DatosFactura | null {
  let url: URL;
  try {
    url = new URL(texto.trim());
  } catch {
    return null;
  }
  if (url.protocol !== "https:" || url.username || url.password || url.port
    || !(url.hostname === "impuestos.gob.bo" || url.hostname.endsWith(".impuestos.gob.bo"))) return null;
  const parametros = new Map<string, string>();
  for (const [clave, valor] of url.searchParams) {
    const nombre = clave.toLowerCase();
    if (parametros.has(nombre)) return null;
    parametros.set(nombre, valor);
  }
  // Los nombres de parámetro llegan en distintas mayúsculas según el sistema de facturación del local.
  const nit = parametros.get("nit") ?? "";
  const numero = parametros.get("numero") ?? "";
  const cuf = (parametros.get("cuf") ?? "").replace(/\s/g, "").toUpperCase();
  if (!/^\d{5,20}$/.test(nit) || !/^\d{1,40}$/.test(numero) || !/^[A-F0-9]{1,128}$/.test(cuf)) return null;
  return { nit, numero, cuf };
}

function desdeComputarizada(texto: string): DatosFactura | null {
  const partes = texto.split("|").map((p) => p.trim());
  if (partes.length < 5) return null;
  const nit = partes[0];
  const numero = partes[1];
  if (!/^\d{5,20}$/.test(nit) || !/^\d{1,40}$/.test(numero)) return null;
  const total = partes[4].replace(",", ".");
  return {
    nit,
    numero,
    monto: /^\d{1,7}(\.\d{1,2})?$/.test(total) ? total : undefined,
    fecha: fechaIso(partes[3]),
  };
}

export function leerQrFactura(texto: string): DatosFactura | null {
  return desdeEnlaceSiat(texto) ?? desdeComputarizada(texto);
}

/**
 * Busca el QR dentro de la foto de la factura (el cliente fotografía la factura entera). Prueba la foto
 * reducida, la mitad de abajo (donde suele ir el QR) más grande y, si el QR salió chico, por partes. Sin QR: null.
 */
export async function leerQrDeFoto(archivo: File): Promise<DatosFactura | null> {
  let imagen: ImageBitmap;
  try {
    imagen = await createImageBitmap(archivo, { imageOrientation: "from-image" });
  } catch {
    return null;
  }
  const jsQR = (await import("jsqr")).default;
  const lienzo = document.createElement("canvas");
  const ctx = lienzo.getContext("2d", { willReadFrequently: true });
  if (!ctx) {
    imagen.close();
    return null;
  }
  const W = imagen.width;
  const H = imagen.height;
  // [x, y, ancho, alto] del recorte en la foto, y el lado largo con el que se analiza. Primero la foto entera;
  // si el QR salió chico (factura entera desde lejos), por partes que se solapan, cada una más grande.
  const intentos: [number, number, number, number, number][] = [
    [0, 0, W, H, 1400],
    [0, H / 2, W, H / 2, 1800],
    [0, 0, W, H, 2400],
    [W * 0.15, H * 0.15, W * 0.7, H * 0.7, 2000],
    ...[0, 0.3, 0.6].flatMap((fy) => [0, 0.45].map(
      (fx) => [W * fx, H * fy, W * 0.55, H * 0.4, 1400] as [number, number, number, number, number])),
  ];
  try {
    for (const [x, y, ancho, alto, lado] of intentos) {
      const escala = Math.min(1, lado / Math.max(ancho, alto));
      lienzo.width = Math.round(ancho * escala);
      lienzo.height = Math.round(alto * escala);
      ctx.drawImage(imagen, x, y, ancho, alto, 0, 0, lienzo.width, lienzo.height);
      const pixeles = ctx.getImageData(0, 0, lienzo.width, lienzo.height);
      let qr: ReturnType<typeof jsQR> = null;
      try {
        qr = jsQR(pixeles.data, pixeles.width, pixeles.height, { inversionAttempts: "attemptBoth" });
      } catch {
        qr = null; // jsqr a veces falla con recortes borrosos: se prueba el siguiente
      }
      const datos = qr ? leerQrFactura(qr.data) : null;
      if (datos) return datos;
    }
    return null;
  } finally {
    imagen.close();
  }
}
