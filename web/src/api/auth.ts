import { api, setTokens } from "./client";

export type Rol = "ADMIN" | "PORTERO" | "CLIENTE" | "NEGOCIO" | "CAJERO" | "OFICINA" | "VALIDADOR";

export interface Usuario {
  id: number;
  username: string;
  first_name: string;
  last_name: string;
  email: string;
  rol: Rol;
  empresa: number | null;
  empresa_nombre: string | null;
  puntos_saldo: number;
  // Primer ingreso con contraseña temporal: el panel obliga a cambiarla.
  debe_cambiar_password?: boolean;
}

interface LoginResponse {
  paso: string;
  desafio: string;
  email: string;
  vence_en_minutos: number;
}

interface VerificarResponse {
  access: string;
  refresh: string;
  usuario: Usuario;
}

// Paso 1: email + password -> el backend manda un código de 6 dígitos por
// correo (en desarrollo se imprime en la consola del servidor) y devuelve un
// "desafío" (un id de esa solicitud de login, no un token todavía).
export function iniciarLogin(email: string, password: string) {
  return api<LoginResponse>("/auth/login/", {
    method: "POST",
    body: { email, password },
    auth: false,
  });
}

export type TipoEmpresa = "NEGOCIO" | "EMPRENDIMIENTO";

export interface RegistroNegocioInput {
  nombre: string;
  tipo: TipoEmpresa;
  categoria: number;
  email: string;
  telefono?: string;
  password: string;
  password_confirmacion: string;
}

// ¿Está abierto el autorregistro? En producción lo normal es «no»: los negocios entran por invitación.
export function autorregistroHabilitado() {
  return api<{ habilitado: boolean }>("/auth/registro-negocio/", { auth: false })
    .then((r) => r.habilitado)
    .catch(() => false);
}

// Autorregistro de negocio/emprendimiento: misma respuesta que /auth/login/
// (desafío + código por correo) — reutiliza verificarCodigo tal cual.
export function registrarNegocio(datos: RegistroNegocioInput) {
  return api<LoginResponse>("/auth/registro-negocio/", {
    method: "POST",
    body: datos,
    auth: false,
  });
}

// Paso 2: desafío + código -> recién aquí llegan los JWT (access + refresh).
export async function verificarCodigo(desafio: string, codigo: string) {
  const data = await api<VerificarResponse>("/auth/verificar-codigo/", {
    method: "POST",
    body: { desafio, codigo },
    auth: false,
  });
  setTokens({ access: data.access, refresh: data.refresh });
  return data.usuario;
}

export function obtenerYo() {
  return api<Usuario>("/auth/yo/");
}

export async function cambiarPassword(passwordActual: string, passwordNueva: string) {
  const data = await api<{ usuario: Usuario }>("/auth/cambiar-password/", {
    method: "POST",
    body: { password_actual: passwordActual, password_nueva: passwordNueva },
  });
  return data.usuario;
}

// ¿Olvidaste tu contraseña? 1) se pide un código al correo (la respuesta es igual exista o no la cuenta);
// 2) código + contraseña nueva. No abre sesión: después se entra con el login normal.
export function pedirRecuperacion(email: string) {
  return api<LoginResponse>("/auth/recuperar-password/", { method: "POST", body: { email }, auth: false });
}

export function restablecerPassword(desafio: string, codigo: string, passwordNueva: string) {
  return api<{ status: string }>("/auth/restablecer-password/", {
    method: "POST",
    body: { desafio, codigo, password_nueva: passwordNueva },
    auth: false,
  });
}

export function cerrarSesion() {
  setTokens(null);
}
