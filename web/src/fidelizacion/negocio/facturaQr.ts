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
  // Algunos sistemas de facturación imprimen el enlace con http: se acepta igual (solo se leen los datos y el
  // servidor vuelve a validarlos; el enlace de consulta que se muestra a recepción siempre se arma con https).
  if (!(url.protocol === "https:" || url.protocol === "http:") || url.username || url.password || url.port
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

type DetectorDeFoto = { detect: (fuente: ImageBitmapSource) => Promise<{ rawValue: string }[]> };

/** El lector de QR del teléfono (Chrome en Android): lee mucho mejor que jsqr en fotos. */
async function leerConLectorNativo(imagen: ImageBitmap): Promise<DatosFactura | null> {
  const Nativo = (window as unknown as { BarcodeDetector?: new (opts: { formats: string[] }) => DetectorDeFoto })
    .BarcodeDetector;
  if (!Nativo) return null;
  try {
    const detector = new Nativo({ formats: ["qr_code"] });
    // Una factura puede traer más de un código: se usa el primero que sea de una factura.
    for (const codigo of await detector.detect(imagen)) {
      const datos = leerQrFactura(codigo.rawValue);
      if (datos) return datos;
    }
  } catch {
    // existe pero no soporta QR en este equipo, o no pudo con esta foto: sigue jsqr
  }
  return null;
}

type Intento = [x: number, y: number, ancho: number, alto: number, lado: number, realzado: boolean];

/**
 * Cuadros que recorren la foto (se solapan a la mitad y llegan hasta el borde), de `fraccion` del lado corto,
 * analizados chicos. Con las fotos reales de facturas térmicas es lo que mejor funciona: achicar suaviza los
 * puntos y rayas de la impresión, y el cuadro deja afuera el teclado, la mano y el resto de la factura.
 */
function cuadros(W: number, H: number, fraccion: number, salida: number): Intento[] {
  const lado = Math.min(W, H) * fraccion;
  const posiciones = (total: number) => {
    const lista: number[] = [];
    for (let p = 0; p + lado < total; p += lado / 2) lista.push(p);
    lista.push(Math.max(0, total - lado));
    return lista;
  };
  // Primero las filas de abajo: el QR suele ir al pie de la factura.
  return posiciones(H).reverse().flatMap((y) => posiciones(W).map((x): Intento => [x, y, lado, lado, salida, false]));
}

/** Lectura rápida (la foto aparece enseguida): la foto reducida, la mitad de abajo y, por partes, más grande. */
function intentosRapidos(W: number, H: number): Intento[] {
  return [
    [0, 0, W, H, 1400, false],
    ...cuadros(W, H, 0.7, 450),
    ...cuadros(W, H, 0.5, 450),
    ...cuadros(W, H, 0.7, 300),
    ...cuadros(W, H, 0.5, 300),
    [0, H / 2, W, H / 2, 1800, false],
    [0, 0, W, H, 2400, false],
    [W * 0.15, H * 0.15, W * 0.7, H * 0.7, 2000, false],
    ...[0, 0.3, 0.6].flatMap((fy) => [0, 0.45].map(
      (fx): Intento => [W * fx, H * fy, W * 0.55, H * 0.4, 1400, false])),
  ];
}

/**
 * Búsqueda a fondo, si la rápida no encontró nada (QR chico, torcido o borroso, como en muchas fotos de
 * celular): con más contraste y nitidez, y una cuadrícula de 3×4 ampliada (jsqr necesita que cada cuadrito del
 * QR tenga varios píxeles). Primero el centro y abajo, donde suele ir el QR.
 */
function intentosAFondo(W: number, H: number): Intento[] {
  return [
    [0, 0, W, H, 1400, true],
    [0, H / 2, W, H / 2, 1800, true],
    [W * 0.15, H * 0.15, W * 0.7, H * 0.7, 2000, true],
    ...[0.44, 0.66, 0.22, 0].flatMap((fy) => [0.3, 0, 0.6].flatMap(
      (fx): Intento[] => [[W * fx, H * fy, W * 0.4, H * 0.34, 2000, false], [W * fx, H * fy, W * 0.4, H * 0.34, 2000, true]])),
  ];
}

/**
 * Busca el QR dentro de la foto de la factura (el cliente fotografía la factura entera). Primero con el lector
 * del teléfono si lo tiene; si no, con jsqr: `aFondo` hace la búsqueda lenta (ver `intentosAFondo`). Sin QR: null.
 */
export async function leerQrDeFoto(archivo: File, { aFondo = false }: { aFondo?: boolean } = {}): Promise<DatosFactura | null> {
  let imagen: ImageBitmap;
  try {
    imagen = await createImageBitmap(archivo, { imageOrientation: "from-image" });
  } catch {
    return null;
  }
  if (!aFondo) {
    const nativo = await leerConLectorNativo(imagen);
    if (nativo) {
      imagen.close();
      return nativo;
    }
  }
  const jsQR = (await import("jsqr")).default;
  const lienzo = document.createElement("canvas");
  const ctx = lienzo.getContext("2d", { willReadFrequently: true });
  if (!ctx) {
    imagen.close();
    return null;
  }
  // Al achicar, promedia bien los píxeles (suaviza la impresión térmica en vez de saltarse puntos).
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  const intentos = (aFondo ? intentosAFondo : intentosRapidos)(imagen.width, imagen.height);
  const inicio = Date.now();
  try {
    for (const [x, y, ancho, alto, lado, realzado] of intentos) {
      // Tope de tiempo: en un celular lento no se queda pensando; sin QR, el cliente escribe los datos.
      if (Date.now() - inicio > TIEMPO_MAXIMO_MS) return null;
      // Hasta el doble: ampliar un recorte chico ayuda a jsqr con QR borrosos.
      const escala = Math.min(2, lado / Math.max(ancho, alto));
      lienzo.width = Math.round(ancho * escala);
      lienzo.height = Math.round(alto * escala);
      ctx.drawImage(imagen, x, y, ancho, alto, 0, 0, lienzo.width, lienzo.height);
      const pixeles = ctx.getImageData(0, 0, lienzo.width, lienzo.height);
      if (realzado) realzar(pixeles);
      let qr: ReturnType<typeof jsQR> = null;
      try {
        // Las facturas traen el QR negro sobre blanco: buscarlo también invertido duplica el tiempo sin ayudar.
        qr = jsQR(pixeles.data, pixeles.width, pixeles.height, { inversionAttempts: "dontInvert" });
      } catch {
        qr = null; // jsqr a veces falla con recortes borrosos: se prueba el siguiente
      }
      const datos = qr ? leerQrFactura(qr.data) : null;
      if (datos) return datos;
      // Deja respirar a la pantalla entre intento e intento.
      await new Promise((listo) => setTimeout(listo, 0));
    }
    return null;
  } finally {
    imagen.close();
  }
}

/** Cuánto busca el QR en una foto, como máximo, antes de dejar que el cliente escriba los datos. */
const TIEMPO_MAXIMO_MS = 20_000;

/**
 * Gris con más contraste (estira del 2 % al 98 % de los tonos) y más nitidez (máscara de enfoque con un
 * desenfoque de caja de 5×5). Así jsqr separa mejor los cuadritos de un QR borroso o con poca luz.
 */
export function realzar(imagen: ImageData): void {
  const { data, width: ancho, height: alto } = imagen;
  const n = ancho * alto;
  const gris = new Float32Array(n);
  const histograma = new Uint32Array(256);
  for (let i = 0; i < n; i++) {
    const g = (data[i * 4] * 77 + data[i * 4 + 1] * 150 + data[i * 4 + 2] * 29) >> 8;
    gris[i] = g;
    histograma[g]++;
  }
  let bajo = 0;
  let alto2 = 255;
  for (let acum = 0, v = 0; v < 256; v++) {
    acum += histograma[v];
    if (acum >= n * 0.02) { bajo = v; break; }
  }
  for (let acum = 0, v = 255; v >= 0; v--) {
    acum += histograma[v];
    if (acum >= n * 0.02) { alto2 = v; break; }
  }
  const rango = Math.max(1, alto2 - bajo);
  for (let i = 0; i < n; i++) gris[i] = Math.min(255, Math.max(0, ((gris[i] - bajo) * 255) / rango));
  // Desenfoque de caja con una imagen integral (rápido aunque el recorte sea grande).
  const r = 2;
  const integral = new Float64Array((ancho + 1) * (alto + 1));
  for (let y = 0; y < alto; y++) {
    let fila = 0;
    for (let x = 0; x < ancho; x++) {
      fila += gris[y * ancho + x];
      integral[(y + 1) * (ancho + 1) + x + 1] = integral[y * (ancho + 1) + x + 1] + fila;
    }
  }
  for (let y = 0; y < alto; y++) {
    const y0 = Math.max(0, y - r);
    const y1 = Math.min(alto, y + r + 1);
    for (let x = 0; x < ancho; x++) {
      const x0 = Math.max(0, x - r);
      const x1 = Math.min(ancho, x + r + 1);
      const suma = integral[y1 * (ancho + 1) + x1] - integral[y0 * (ancho + 1) + x1]
        - integral[y1 * (ancho + 1) + x0] + integral[y0 * (ancho + 1) + x0];
      const promedio = suma / ((x1 - x0) * (y1 - y0));
      const i = y * ancho + x;
      const v = Math.min(255, Math.max(0, gris[i] + 2 * (gris[i] - promedio)));
      data[i * 4] = data[i * 4 + 1] = data[i * 4 + 2] = v;
    }
  }
}
