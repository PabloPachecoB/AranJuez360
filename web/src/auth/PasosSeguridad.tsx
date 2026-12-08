// Pasos obligatorios antes de entrar al panel:
// 1) si la cuenta tiene contraseña temporal (llegó por correo), crear una propia;
// 2) si es administración, activar la doble verificación con app (Google/Microsoft Authenticator).
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { QRCodeSVG } from "qrcode.react";
import { activarMfa, cambiarPassword, iniciarMfa, type Usuario } from "../api/auth";
import { ApiError } from "../api/client";
import { useAuth } from "./AuthContext";

const inputClase =
  "min-h-[52px] w-full min-w-0 rounded-md border border-[#dedde8] bg-[#f6f6f9] px-4 py-3 text-base text-[#19182d] outline-none transition-colors focus:border-[#0B1F3A] focus:bg-white focus:ring-4 focus:ring-[#0B1F3A]/10 sm:text-sm";
const labelClase = "flex min-w-0 flex-col gap-2 text-xs font-bold text-[#2c2b40]";
const botonClase =
  "mt-1 flex min-h-[54px] items-center justify-center rounded-md bg-[#0B1F3A] px-4 py-3 text-[0.95rem] font-bold text-white hover:bg-[#06142a] disabled:cursor-wait disabled:opacity-65";
const enlaceClase = "self-center text-[0.82rem] font-bold text-[#686779] hover:text-[#0B1F3A] hover:underline";

function Tarjeta({ antetitulo, titulo, bajada, children }: { antetitulo: string; titulo: string; bajada: string; children: ReactNode }) {
  return (
    <main className="grid min-h-svh place-items-center bg-[#f5f6f1] px-4 py-8 font-sans text-[#19182d]">
      <div className="w-full max-w-[520px] rounded-xl border border-[#e1e0e9] bg-white p-6 shadow-[0_18px_56px_rgba(11,31,58,0.08)] sm:p-10">
        <header className="mb-6">
          <span className="text-xs font-bold uppercase tracking-[0.08em] text-[#0B1F3A]">{antetitulo}</span>
          <h1 className="mt-2 text-[1.7rem] font-extrabold leading-tight sm:text-[2rem]">{titulo}</h1>
          <p className="mt-2 text-sm leading-6 text-[#686779]">{bajada}</p>
        </header>
        {children}
      </div>
    </main>
  );
}

function AvisoError({ children }: { children: ReactNode }) {
  return (
    <p role="alert" className="rounded border-l-[3px] border-[#ae352b] bg-[#fff1ed] px-3 py-2.5 text-[0.82rem] leading-5 text-[#842b24]">
      {children}
    </p>
  );
}

function mensaje(err: unknown, porDefecto: string) {
  return err instanceof ApiError ? err.message : porDefecto;
}

/** Reglas que también valida el servidor (AUTH_PASSWORD_VALIDATORS). Se muestran para guiar, no reemplazan al backend. */
function reglas(clave: string, confirmacion: string) {
  return [
    { ok: clave.length >= 8, texto: "Al menos 8 caracteres" },
    { ok: /[a-zA-Z]/.test(clave) && /\d/.test(clave), texto: "Letras y números" },
    { ok: !/^\d+$/.test(clave) && clave.length > 0, texto: "No solo números" },
    { ok: clave.length > 0 && clave === confirmacion, texto: "Las dos contraseñas coinciden" },
  ];
}

function CambiarClave({ alTerminar, salir }: { alTerminar: (u: Usuario) => void; salir: () => void }) {
  const [actual, setActual] = useState("");
  const [nueva, setNueva] = useState("");
  const [confirmacion, setConfirmacion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);
  const lista = reglas(nueva, confirmacion);
  const listo = lista.every((r) => r.ok) && actual.length > 0;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (!listo) return;
    setError(null);
    setCargando(true);
    try {
      alTerminar(await cambiarPassword(actual, nueva));
    } catch (err) {
      setError(mensaje(err, "No se pudo cambiar la contraseña."));
    } finally {
      setCargando(false);
    }
  }

  return (
    <Tarjeta antetitulo="Primer ingreso" titulo="Crea tu contraseña"
      bajada="Entraste con la contraseña temporal que te llegó por correo. Elige una propia que solo tú conozcas.">
      <form onSubmit={enviar} className="flex flex-col gap-4">
        <label className={labelClase}>
          Contraseña temporal (la del correo)
          <input type="password" required autoFocus className={inputClase} value={actual}
            onChange={(e) => setActual(e.target.value)} autoComplete="current-password" />
        </label>
        <label className={labelClase}>
          Nueva contraseña
          <input type="password" required className={inputClase} value={nueva}
            onChange={(e) => setNueva(e.target.value)} autoComplete="new-password" />
        </label>
        <label className={labelClase}>
          Repite la nueva contraseña
          <input type="password" required className={inputClase} value={confirmacion}
            onChange={(e) => setConfirmacion(e.target.value)} autoComplete="new-password" />
        </label>
        <ul className="flex flex-col gap-1 text-sm" aria-label="Requisitos de la contraseña">
          {lista.map((r) => (
            <li key={r.texto} className={r.ok ? "text-[#2f7a1f]" : "text-[#686779]"}>
              {r.ok ? "✓" : "○"} {r.texto}
            </li>
          ))}
          <li className="text-[#686779]">○ Que no se parezca a tu nombre o correo, ni sea una muy común</li>
        </ul>
        {error && <AvisoError>{error}</AvisoError>}
        <button type="submit" disabled={cargando || !listo} className={botonClase}>
          {cargando ? "Guardando…" : "Guardar contraseña"}
        </button>
        <button type="button" className={enlaceClase} onClick={salir}>Cerrar sesión</button>
      </form>
    </Tarjeta>
  );
}

function ActivarApp({ alTerminar, salir }: { alTerminar: (u: Usuario) => void; salir: () => void }) {
  const [datos, setDatos] = useState<{ secreto: string; uri: string } | null>(null);
  const [codigo, setCodigo] = useState("");
  const [respaldo, setRespaldo] = useState<{ codigos: string[]; usuario: Usuario } | null>(null);
  const [guardados, setGuardados] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);

  useEffect(() => {
    iniciarMfa().then(setDatos).catch((err) => setError(mensaje(err, "No se pudo preparar el código QR.")));
  }, []);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setCargando(true);
    try {
      const r = await activarMfa(codigo);
      setRespaldo({ codigos: r.codigos_respaldo, usuario: r.usuario });
    } catch (err) {
      setError(mensaje(err, "El código no coincide."));
    } finally {
      setCargando(false);
    }
  }

  if (respaldo) {
    return (
      <Tarjeta antetitulo="Doble verificación activa" titulo="Guarda tus códigos de respaldo"
        bajada="Si pierdes tu celular, cada uno de estos códigos te deja entrar una vez. Solo se muestran ahora.">
        <div className="flex flex-col gap-4">
          <ol className="grid grid-cols-2 gap-2 rounded-md bg-[#f1f4f9] p-4 font-mono text-base font-bold text-[#0B1F3A]">
            {respaldo.codigos.map((c) => <li key={c}>{c}</li>)}
          </ol>
          <button type="button" className={enlaceClase}
            onClick={() => void navigator.clipboard?.writeText(respaldo.codigos.join("\n"))}>
            Copiar los códigos
          </button>
          <label className="flex items-start gap-3 text-sm text-[#2c2b40]">
            <input type="checkbox" className="mt-1 accent-[#0B1F3A]" checked={guardados} onChange={(e) => setGuardados(e.target.checked)} />
            Los guardé en un lugar seguro (no en este mismo correo).
          </label>
          <button type="button" disabled={!guardados} className={botonClase} onClick={() => alTerminar(respaldo.usuario)}>
            Entrar al panel
          </button>
        </div>
      </Tarjeta>
    );
  }

  return (
    <Tarjeta antetitulo="Seguridad de administración" titulo="Activa tu doble verificación"
      bajada="Para entrar al panel de administración necesitas un código de tu celular, además de tu contraseña.">
      <form onSubmit={enviar} className="flex flex-col gap-4">
        <ol className="flex list-decimal flex-col gap-2 pl-5 text-sm leading-6 text-[#41474d]">
          <li>Instala <strong>Google Authenticator</strong> o <strong>Microsoft Authenticator</strong> en tu celular.</li>
          <li>En la app toca <strong>«+»</strong> → <strong>«Escanear un código QR»</strong> y apunta a este código.</li>
          <li>Escribe abajo el código de 6 números que te muestra la app.</li>
        </ol>
        <div className="grid place-items-center rounded-md border border-[#e1e0e9] bg-white p-4">
          {datos ? <QRCodeSVG value={datos.uri} size={196} level="M" /> : <span className="text-sm text-[#686779]">Preparando…</span>}
        </div>
        {datos && (
          <details className="text-xs text-[#686779]">
            <summary className="cursor-pointer font-bold">¿No puedes escanear? Escribe esta clave en la app</summary>
            <code className="mt-2 block break-all rounded bg-[#f1f4f9] p-2 font-mono text-sm text-[#0B1F3A]">{datos.secreto}</code>
          </details>
        )}
        <label className={labelClase}>
          Código de la app
          <input required inputMode="numeric" autoComplete="one-time-code" maxLength={6}
            className={`${inputClase} h-[62px] text-center text-2xl font-extrabold tracking-[0.3em]`}
            value={codigo} onChange={(e) => setCodigo(e.target.value.replace(/\D/g, "").slice(0, 6))} />
        </label>
        {error && <AvisoError>{error}</AvisoError>}
        <button type="submit" disabled={cargando || !datos || codigo.length !== 6} className={botonClase}>
          {cargando ? "Verificando…" : "Activar"}
        </button>
        <button type="button" className={enlaceClase} onClick={salir}>Cerrar sesión</button>
      </form>
    </Tarjeta>
  );
}

export function PasosSeguridad() {
  const { usuario, setUsuario, cerrarSesion } = useAuth();
  if (!usuario) return null;
  if (usuario.debe_cambiar_password) return <CambiarClave alTerminar={setUsuario} salir={cerrarSesion} />;
  return <ActivarApp alTerminar={setUsuario} salir={cerrarSesion} />;
}

/** ¿Debe pasar por estos pasos antes de ver su panel? */
export function faltaSeguridad(usuario: Usuario) {
  return Boolean(usuario.debe_cambiar_password || usuario.mfa_requerido);
}
