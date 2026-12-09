// Foto del ticket o factura lista para subir (la usan la caja, recepción y el cliente desde su tarjeta).

export const TIPOS_FOTO = ["image/jpeg", "image/png"];
const MAX_FOTO_BYTES = 5 * 1024 * 1024;
/** Por debajo de esto un ticket ya no se lee bien (letras de 1-2 mm). */
const MIN_LADO_LARGO = 1000;
/** Si hay que achicar, el lado largo queda en 3500 px: la letra chica del ticket se sigue leyendo. */
const LADO_REDUCIDO = 3500;
const MAX_LADO = 6000;

/**
 * Deja la foto del ticket lista para subir sin perder lo que se lee. Si ya cumple (≤ 5 MB y ≤ 6000 px) se sube
 * tal cual, sin recomprimir. Si es más pesada o más grande (celulares de 48-200 MP), se achica a 3500 px en JPEG de
 * calidad alta. Una foto demasiado chica se rechaza: el admin no podría leer el ticket.
 */
export async function prepararFotoTicket(archivo: File): Promise<{ archivo: File } | { error: string }> {
  let imagen: ImageBitmap;
  try {
    imagen = await createImageBitmap(archivo, { imageOrientation: "from-image" });
  } catch {
    return { error: "No se pudo abrir la foto. Toma otra." };
  }
  const largo = Math.max(imagen.width, imagen.height);
  if (largo < MIN_LADO_LARGO) {
    imagen.close();
    return { error: "La foto es muy chica y el ticket no se leería. Acércate y toma otra con buena luz." };
  }
  if (archivo.size <= MAX_FOTO_BYTES && largo <= MAX_LADO) {
    imagen.close();
    return { archivo };
  }
  const escala = Math.min(1, LADO_REDUCIDO / largo);
  const lienzo = document.createElement("canvas");
  lienzo.width = Math.round(imagen.width * escala);
  lienzo.height = Math.round(imagen.height * escala);
  const ctx = lienzo.getContext("2d");
  if (!ctx) {
    imagen.close();
    return { error: "No se pudo preparar la foto. Toma otra." };
  }
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(imagen, 0, 0, lienzo.width, lienzo.height);
  imagen.close();
  for (const calidad of [0.92, 0.85, 0.78]) {
    const blob = await new Promise<Blob | null>((ok) => lienzo.toBlob(ok, "image/jpeg", calidad));
    if (blob && blob.size <= MAX_FOTO_BYTES) {
      return { archivo: new File([blob], archivo.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) };
    }
  }
  return { error: "La foto pesa demasiado. Toma otra un poco más lejos." };
}
