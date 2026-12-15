// Clave única de un envío (factura o compra): el servidor la usa para no registrarlo dos veces si se reintenta.
// crypto.randomUUID no existe en http:// (LAN) ni en navegadores viejos (Android/Chrome < 92, Safari < 15.4):
// ahí se usa getRandomValues. El servidor acepta el UUID también como 32 caracteres hex.
// Arreglo de Brenda (fix/brenda-subir-factura-http, ba0727a), compartido por la tarjeta y recepción.
export function nuevaClave(): string {
  const c = globalThis.crypto as Crypto | undefined;
  if (c?.randomUUID) return c.randomUUID();
  const bytes = c?.getRandomValues
    ? c.getRandomValues(new Uint8Array(16))
    : Uint8Array.from({ length: 16 }, () => Math.floor(Math.random() * 256));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}
