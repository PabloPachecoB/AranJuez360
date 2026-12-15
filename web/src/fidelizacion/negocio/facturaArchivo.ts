// Lee una factura elegida por el cliente o por recepción: foto (JPG/PNG) o PDF (la factura electrónica que llega
// por correo o se descarga). De un PDF se dibuja la primera página como imagen (eso es lo que se sube: el servidor
// sigue recibiendo solo fotos), se lee su QR y, como el PDF trae texto, también el monto y la fecha.
import { leerQrDeFoto, type DatosFactura } from "./facturaQr";
import { prepararFotoTicket, TIPOS_FOTO } from "./fotoTicket";

/** Para el atributo `accept` de los selectores de archivo. */
export const ACEPTA_FACTURA = "image/jpeg,image/png,application/pdf,.pdf";
const MAX_PDF_BYTES = 10 * 1024 * 1024;
/** Lado largo de la página dibujada: el QR sale nítido y la letra chica se lee. */
const LADO_PAGINA = 2200;

export interface FacturaLeida {
  /** Imagen lista para subir (la foto, o la primera página del PDF). */
  imagen: File;
  /** Lo que salió del QR (NIT, número, CUF y, en las computarizadas, monto y fecha). */
  qr: DatosFactura | null;
  /** Del texto del PDF, si el QR no lo trae: monto como «780,00» y fecha AAAA-MM-DD. */
  monto?: string;
  fecha?: string;
  esPdf: boolean;
}

export function esPdf(archivo: File): boolean {
  return archivo.type === "application/pdf" || /\.pdf$/i.test(archivo.name);
}

export async function leerArchivoFactura(archivo: File): Promise<FacturaLeida | { error: string }> {
  if (esPdf(archivo)) return leerPdf(archivo);
  if (!TIPOS_FOTO.includes(archivo.type)) return { error: "Elige una foto (JPG o PNG) o el PDF de la factura." };
  const [lista, qr] = await Promise.all([prepararFotoTicket(archivo), leerQrDeFoto(archivo).catch(() => null)]);
  if ("error" in lista) return lista;
  return { imagen: lista.archivo, qr, esPdf: false };
}

async function leerPdf(archivo: File): Promise<FacturaLeida | { error: string }> {
  if (archivo.size > MAX_PDF_BYTES) return { error: "Ese PDF pesa más de 10 MB. ¿Es la factura? Prueba con una foto." };
  let lienzo: HTMLCanvasElement;
  let texto: ItemTexto[] = [];
  try {
    // pdf.js se descarga solo cuando alguien elige un PDF.
    const pdfjs = await import("pdfjs-dist");
    const { default: trabajador } = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
    pdfjs.GlobalWorkerOptions.workerSrc = trabajador;
    // pdf.js 6 ya no ejecuta código del PDF (la falla de fuentes de 2024 se quitó de raíz); los formularios XFA,
    // que no hacen falta para una factura, quedan apagados.
    const tarea = pdfjs.getDocument({ data: new Uint8Array(await archivo.arrayBuffer()), enableXfa: false });
    try {
      const documento = await tarea.promise;
      const pagina = await documento.getPage(1);
      const base = pagina.getViewport({ scale: 1 });
      const vista = pagina.getViewport({ scale: Math.min(6, LADO_PAGINA / Math.max(base.width, base.height)) });
      lienzo = document.createElement("canvas");
      lienzo.width = Math.ceil(vista.width);
      lienzo.height = Math.ceil(vista.height);
      await pagina.render({ canvas: lienzo, viewport: vista, background: "#ffffff" }).promise;
      const contenido = await pagina.getTextContent();
      texto = contenido.items.flatMap((i) => ("str" in i && i.str.trim()
        ? [{ str: i.str, x: i.transform[4], y: i.transform[5], alto: Math.abs(i.transform[3]) || 8 }]
        : []));
    } finally {
      void tarea.destroy();
    }
  } catch {
    return { error: "No pudimos abrir ese PDF. Prueba con una foto de la factura." };
  }
  const blob = await new Promise<Blob | null>((ok) => lienzo.toBlob(ok, "image/jpeg", 0.9));
  if (!blob) return { error: "No pudimos abrir ese PDF. Prueba con una foto de la factura." };
  const imagen = new File([blob], archivo.name.replace(/\.pdf$/i, "") + ".jpg", { type: "image/jpeg" });
  const lista = await prepararFotoTicket(imagen);
  if ("error" in lista) return lista;
  const qr = await leerQrDeFoto(lista.archivo).catch(() => null);
  return { imagen: lista.archivo, qr, monto: montoDelTexto(texto), fecha: fechaDelTexto(texto), esPdf: true };
}

export interface ItemTexto { str: string; x: number; y: number; alto: number }

// Del más confiable al menos: lo que de verdad se pagó, antes que subtotales.
const ETIQUETAS_MONTO = [/monto\s+a\s+pagar/i, /total\s+a\s+pagar/i, /importe\s+total/i, /^\s*total\b(?!\s*desc)/i];
const NUMERO = /\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?/;

/** «1.099,00», «1,099.00» o «1099.00» → «1099,00» (sin separador de miles: así lo pide el formulario). */
export function normalizarMonto(texto: string): string | undefined {
  const limpio = texto.replace(/\s/g, "");
  if (!/^\d[\d.,]*$/.test(limpio)) return undefined;
  const ultimo = Math.max(limpio.lastIndexOf("."), limpio.lastIndexOf(","));
  let entero = limpio;
  let decimales = "";
  if (ultimo >= 0 && limpio.length - ultimo - 1 <= 2) {
    entero = limpio.slice(0, ultimo);
    decimales = limpio.slice(ultimo + 1);
  }
  entero = entero.replace(/[.,]/g, "");
  if (!entero || entero.length > 7) return undefined;
  const valor = Number(`${entero}.${decimales || "0"}`);
  if (!(valor > 0)) return undefined;
  return decimales ? `${Number(entero)},${decimales.padEnd(2, "0")}` : String(Number(entero));
}

/** Busca el monto junto a «MONTO A PAGAR», «TOTAL A PAGAR»… en la misma línea (a la derecha) o en el mismo texto. */
export function montoDelTexto(items: ItemTexto[]): string | undefined {
  for (const etiqueta of ETIQUETAS_MONTO) {
    for (const item of items) {
      const m = etiqueta.exec(item.str);
      if (!m) continue;
      // «MONTO A PAGAR Bs 780.00» en un solo texto.
      const resto = item.str.slice(m.index + m[0].length).replace(/bs\.?|:|\$/gi, " ");
      const enElMismo = NUMERO.exec(resto);
      if (enElMismo) {
        const monto = normalizarMonto(enElMismo[0]);
        if (monto) return monto;
      }
      // La etiqueta en una celda y el número en otra, en la misma línea.
      const tolerancia = Math.max(3, item.alto * 0.6);
      const candidatos = items
        .filter((o) => o !== item && o.x > item.x && Math.abs(o.y - item.y) <= tolerancia)
        .map((o) => ({ o, monto: normalizarMonto(o.str.replace(/bs\.?|:|\$/gi, "").trim()) }))
        .filter((c): c is { o: ItemTexto; monto: string } => !!c.monto)
        .sort((a, b) => a.o.x - b.o.x);
      if (candidatos.length) return candidatos[0].monto;
    }
  }
  return undefined;
}

/** Primera fecha DD/MM/AAAA del texto (la de emisión va arriba), como AAAA-MM-DD. */
export function fechaDelTexto(items: ItemTexto[]): string | undefined {
  const ordenados = [...items].sort((a, b) => b.y - a.y || a.x - b.x);
  for (const item of ordenados) {
    const m = /\b(\d{2})\/(\d{2})\/(\d{4})\b/.exec(item.str);
    if (m && Number(m[1]) <= 31 && Number(m[2]) <= 12) return `${m[3]}-${m[2]}-${m[1]}`;
  }
  return undefined;
}

/** Lo que se le dice a la persona después de leer el archivo. */
export function avisoLectura(leida: FacturaLeida): string {
  const monto = leida.qr?.monto ?? leida.monto;
  if (leida.qr && monto) return "Leímos la factura. Revisa que los datos coincidan.";
  if (leida.qr) return "Leímos el QR de la factura. Escribe el monto total.";
  if (leida.esPdf) return "No encontramos el QR en el PDF: escribe los datos mirando la factura.";
  return "No encontramos el QR en la foto: escribe los datos mirando la factura.";
}
