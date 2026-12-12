// Validación en la página, antes de enviar: dice en pocas palabras qué falta.
// Las mismas reglas (y los mismos textos) que el servidor, que sigue siendo quien decide.

import { BOLIVIA } from "./paises";

const NOMBRE = /^\p{L}+(?:[ '’\-.]+\p{L}+)*\.?$/u;
const CORREO = /^[^\s@]+@[^\s@]+\.[^\s@.]+$/;

/** Deja pasar solo lo que puede llevar un celular: números (y, con «Otro país», el + del código). */
export function soloCelular(pais: string, texto: string): string {
  if (pais === "") {
    const limpio = texto.replace(/[^\d+ ]/g, "");
    return (limpio.slice(0, 1) + limpio.slice(1).replace(/\+/g, "")).slice(0, 20);
  }
  return texto.replace(/\D/g, "").slice(0, pais === BOLIVIA ? 8 : 13);
}

export function errorCelular(pais: string, numero: string): string | null {
  const texto = numero.trim();
  const digitos = texto.replace(/\D/g, "");
  if (!texto) return "Escribe tu celular.";
  if (pais === BOLIVIA) {
    if (digitos.length < 8) return "Celular incompleto.";
    return /^[67]/.test(digitos) ? null : "El celular empieza con 6 o 7.";
  }
  if (pais === "") {
    if (!texto.startsWith("+")) return "Agrega el código de tu país. Ej.: +44";
    if (digitos.length < 8) return "Celular incompleto.";
    return digitos.length > 15 ? "Revisa tu celular." : null;
  }
  return digitos.length < 6 ? "Celular incompleto." : null;
}

export function errorCorreo(correo: string): string | null {
  const texto = correo.trim();
  if (!texto) return "Escribe tu correo.";
  const [usuario, dominio = ""] = texto.split("@");
  if (!texto.includes("@") || !usuario || !dominio.includes(".") || dominio.endsWith(".")) return "Correo incompleto.";
  const sugerido = sugerenciaCorreo(texto);
  if (sugerido) return `¿Quisiste decir ${sugerido}? Revisa cómo está escrito tu correo.`;
  return CORREO.test(texto) ? null : "Revisa tu correo.";
}

// Los mismos dominios mal escritos que rechaza el servidor (sorteo/services.py): el código nunca llegaría.
const DOMINIOS_MAL_ESCRITOS: Record<string, string> = {
  "gmial.com": "gmail.com", "gmal.com": "gmail.com", "gamil.com": "gmail.com", "gmai.com": "gmail.com",
  "gmail.co": "gmail.com", "gmail.con": "gmail.com", "gmail.cm": "gmail.com", "gmail.om": "gmail.com",
  "gmaill.com": "gmail.com", "gmail.comm": "gmail.com", "gnail.com": "gmail.com", "gmail.es": "gmail.com",
  "hotmial.com": "hotmail.com", "hotmal.com": "hotmail.com", "hotmail.con": "hotmail.com",
  "hotmail.co": "hotmail.com", "hotmai.com": "hotmail.com", "hotamil.com": "hotmail.com",
  "outlok.com": "outlook.com", "outlook.con": "outlook.com", "outllook.com": "outlook.com",
  "yaho.com": "yahoo.com", "yahoo.con": "yahoo.com", "yahooo.com": "yahoo.com",
  "icloud.con": "icloud.com", "iclod.com": "icloud.com",
};

export function sugerenciaCorreo(correo: string): string | null {
  const texto = correo.trim().toLowerCase();
  const i = texto.lastIndexOf("@");
  if (i <= 0) return null;
  const bueno = DOMINIOS_MAL_ESCRITOS[texto.slice(i + 1)];
  return bueno ? `${texto.slice(0, i)}@${bueno}` : null;
}

export function errorNombre(valor: string): string | null {
  const texto = valor.trim().replace(/\s+/g, " ");
  if (!texto) return "Completa este campo.";
  if (texto.length < 2) return "Escribe al menos 2 letras.";
  return NOMBRE.test(texto.normalize("NFC")) ? null : "Usa solo letras.";
}

// Igual que el servidor (sorteo/identidad.py): número de 4 a 10 dígitos, complemento opcional (dígito y letra,
// «1B») y lugar opcional; «E-» para extranjeros.
const CEDULA = /^(E-?)?\d{4,10}(?:[ -]*[0-9][A-Z])?(?:[ -]*(LP|CB|SC|OR|PT|CH|TJ|BE|BN|PD|PA))?$/;

export function errorCedula(valor: string): string | null {
  const texto = valor.trim().toUpperCase().replace(/\./g, "").replace(/\s+/g, " ");
  return CEDULA.test(texto)
    ? null
    : "Escribe tu cédula como está en tu carnet: el número, el complemento si tiene (ej. 1234567-1B) y, si quieres, el lugar (LP, SC, CB…).";
}

export function fechaLocalHoy(): string {
  const hoy = new Date();
  return `${hoy.getFullYear()}-${String(hoy.getMonth() + 1).padStart(2, "0")}-${String(hoy.getDate()).padStart(2, "0")}`;
}

/** Fecha (AAAA-MM-DD) desde la que alguien nacido en `valor` ya tiene `edad` años. 29/02 → 01/03. */
function cumpleEdad(valor: string, edad: number): string {
  const [a, m, d] = valor.split("-").map(Number);
  const anio = a + edad;
  const bisiesto = (anio % 4 === 0 && anio % 100 !== 0) || anio % 400 === 0;
  const [mes, dia] = m === 2 && d === 29 && !bisiesto ? [3, 1] : [m, d];
  return `${anio}-${String(mes).padStart(2, "0")}-${String(dia).padStart(2, "0")}`;
}

/** `edadMinima`: la de la campaña en curso (0 o sin campaña: sin límite). El servidor es quien decide. */
export function errorFechaNacimiento(valor: string, edadMinima = 0): string | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(valor)) return "Escribe tu fecha de nacimiento.";
  const hoy = fechaLocalHoy();
  if (valor > hoy) return "La fecha de nacimiento no puede estar en el futuro.";
  if (cumpleEdad(valor, 110) < hoy) return "Revisa el año de tu fecha de nacimiento.";
  return edadMinima > 0 && cumpleEdad(valor, edadMinima) > hoy ? `Este sorteo es solo para mayores de ${edadMinima} años.` : null;
}
