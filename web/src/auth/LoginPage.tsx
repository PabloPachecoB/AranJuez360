// Diseño del acceso tomado de la rama ux/ui (Ricardo, oct-2026): video del Paseo en dron, logo grande y tarjeta
// animada. Se mantienen los flujos de esta rama: iniciar sesión, registrar negocio y código de 6 dígitos.
import { useEffect, useState, useSyncExternalStore, type FormEvent, type ReactNode } from "react";
import { autorregistroHabilitado, iniciarLogin, pedirRecuperacion, registrarNegocio, restablecerPassword, verificarCodigo, type TipoEmpresa } from "../api/auth";
import { listarCategorias, type CategoriaApi } from "../api/categorias";
import { ApiError } from "../api/client";
import { useAuth } from "./AuthContext";

const AZUL = "#0B1F3A";
const inputClase =
  "min-h-[52px] w-full min-w-0 rounded-md border border-[#dedde8] bg-[#f6f6f9] px-4 py-3 text-base text-[#19182d] outline-none transition-colors placeholder:text-[#858397] focus:border-[#0B1F3A] focus:bg-white focus:ring-4 focus:ring-[#0B1F3A]/10 sm:text-sm";
const labelClase = "flex min-w-0 flex-col gap-2 text-xs font-bold text-[#2c2b40]";
const botonClase =
  "mt-1 flex motion-safe:transition-transform motion-safe:hover:-translate-y-px motion-safe:active:scale-[0.99] min-h-[54px] items-center justify-center gap-3 rounded-md bg-[#0B1F3A] px-4 py-3 text-[0.95rem] font-bold text-white transition-colors hover:bg-[#06142a] disabled:cursor-wait disabled:opacity-65";
const enlaceClase = "self-center text-[0.82rem] font-bold text-[#686779] hover:text-[#0B1F3A] hover:underline";

type Paso = "credenciales" | "registro" | "codigo" | "recuperar" | "restablecer";

/** Si la persona pidió menos movimiento en su sistema: sin video ni animaciones. */
const consultaMovimiento = "(prefers-reduced-motion: reduce)";
function useMenosMovimiento() {
  return useSyncExternalStore(
    (avisar) => {
      const media = window.matchMedia(consultaMovimiento);
      media.addEventListener("change", avisar);
      return () => media.removeEventListener("change", avisar);
    },
    () => window.matchMedia(consultaMovimiento).matches,
    () => false,
  );
}

function Icono({ nombre, className = "h-5 w-5 shrink-0" }: { nombre: "ojo" | "ojoTachado" | "flecha"; className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      {nombre === "ojo" && (
        <>
          <path d="M2.5 12s3.5-6 9.5-6 9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6Z" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
          <circle cx="12" cy="12" r="2.5" stroke="currentColor" strokeWidth="1.8" />
        </>
      )}
      {nombre === "ojoTachado" && (
        <path
          d="m3 3 18 18M10.6 10.7a2 2 0 0 0 2.7 2.7M9.9 4.4A10.6 10.6 0 0 1 12 4c5.5 0 9 6 9 6a14 14 0 0 1-2.1 2.8M6.2 6.2C4.1 7.6 3 10 3 10s3.5 6 9 6c1.2 0 2.3-.3 3.3-.7"
          stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"
        />
      )}
      {nombre === "flecha" && <path d="M4 12h15m-6-6 6 6-6 6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />}
    </svg>
  );
}

/** Campo de clave con botón para verla. El botón queda fuera del <label> para que «Contraseña» nombre solo al campo. */
function CampoClave({ etiqueta, valor, cambiar, ver, alternar, autoComplete }: {
  etiqueta: string; valor: string; cambiar: (v: string) => void; ver: boolean; alternar: () => void; autoComplete: string;
}) {
  return (
    <div className="relative">
      <label className={labelClase}>
        {etiqueta}
        <input type={ver ? "text" : "password"} required className={`${inputClase} pr-12`} value={valor}
          onChange={(e) => cambiar(e.target.value)} autoComplete={autoComplete} />
      </label>
      <button type="button" onClick={alternar} aria-pressed={ver} aria-label={ver ? "Ocultar lo escrito" : "Ver lo escrito"}
        className="absolute right-1.5 bottom-1.5 grid size-10 place-items-center rounded text-[#686779] hover:text-[#0B1F3A]">
        <Icono nombre={ver ? "ojoTachado" : "ojo"} />
      </button>
    </div>
  );
}

function AvisoError({ children }: { children: ReactNode }) {
  return (
    <p role="alert"
      className="motion-safe:animate-[login-aparecer_.2s_ease-out] rounded border-l-[3px] border-[#ae352b] bg-[#fff1ed] px-3 py-2.5 text-[0.82rem] leading-5 text-[#842b24]">
      {children}
    </p>
  );
}

const TEXTOS: Record<Paso, { antetitulo: string; titulo: string; bajada: string }> = {
  credenciales: { antetitulo: "Bienvenido de nuevo", titulo: "Inicia sesión", bajada: "Panel de administración, negocios y oficinas." },
  registro: { antetitulo: "Registro", titulo: "Registra tu negocio", bajada: "Completa los datos de tu establecimiento." },
  codigo: { antetitulo: "Verificación segura", titulo: "Confirma tu acceso", bajada: "Un paso más y estarás dentro." },
  recuperar: { antetitulo: "Recuperar acceso", titulo: "¿Olvidaste tu contraseña?", bajada: "Te enviaremos un código a tu correo para crear una nueva." },
  restablecer: { antetitulo: "Recuperar acceso", titulo: "Crea tu nueva contraseña", bajada: "Escribe el código que te llegó y tu contraseña nueva." },
};

export function LoginPage() {
  const { setUsuario } = useAuth();
  const reducirMovimiento = useMenosMovimiento();
  const [paso, setPaso] = useState<Paso>("credenciales");

  // Recién activada la cuenta por invitación, el correo llega ya escrito (ver paseo360/pages/Activar.jsx).
  const [email, setEmail] = useState(() => sessionStorage.getItem("paseo:email-login") ?? "");
  const [password, setPassword] = useState("");
  const [verClave, setVerClave] = useState(false);

  const [categorias, setCategorias] = useState<CategoriaApi[]>([]);
  const [nombreEmpresa, setNombreEmpresa] = useState("");
  const [tipo, setTipo] = useState<TipoEmpresa>("NEGOCIO");
  const [categoriaId, setCategoriaId] = useState<number | "">("");
  const [telefono, setTelefono] = useState("");
  const [passwordReg, setPasswordReg] = useState("");
  const [passwordConfirmacion, setPasswordConfirmacion] = useState("");

  const [emailPendiente, setEmailPendiente] = useState("");
  const [desafio, setDesafio] = useState("");
  const [codigo, setCodigo] = useState("");

  const [passwordNueva, setPasswordNueva] = useState("");
  const [passwordNuevaConf, setPasswordNuevaConf] = useState("");
  const [aviso, setAviso] = useState<string | null>(null);

  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);

  // El enlace «Registra tu negocio» solo aparece si el backend lo permite (si no, es por invitación).
  const [autorregistro, setAutorregistro] = useState(false);
  useEffect(() => {
    autorregistroHabilitado().then(setAutorregistro);
  }, []);

  useEffect(() => {
    if (paso === "registro" && categorias.length === 0) {
      listarCategorias()
        .then(setCategorias)
        .catch(() => setError("No se pudieron cargar las categorías."));
    }
  }, [paso, categorias.length]);

  function ir(siguiente: Paso) {
    setError(null);
    setAviso(null);
    setPaso(siguiente);
  }

  async function enviar(accion: () => Promise<void>, mensaje: string) {
    setError(null);
    setCargando(true);
    try {
      await accion();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : mensaje);
    } finally {
      setCargando(false);
    }
  }

  function enviarCredenciales(e: FormEvent) {
    e.preventDefault();
    void enviar(async () => {
      const resp = await iniciarLogin(email, password);
      setDesafio(resp.desafio);
      setEmailPendiente(resp.email);
      setCodigo("");
      setPaso("codigo");
    }, "No se pudo iniciar sesión.");
  }

  function enviarRegistro(e: FormEvent) {
    e.preventDefault();
    if (categoriaId === "") {
      setError("Elige una categoría.");
      return;
    }
    void enviar(async () => {
      const resp = await registrarNegocio({
        nombre: nombreEmpresa, tipo, categoria: categoriaId, email, telefono,
        password: passwordReg, password_confirmacion: passwordConfirmacion,
      });
      setDesafio(resp.desafio);
      setEmailPendiente(resp.email);
      setCodigo("");
      setPaso("codigo");
    }, "No se pudo crear la cuenta.");
  }

  function enviarCodigo(e: FormEvent) {
    e.preventDefault();
    void enviar(async () => setUsuario(await verificarCodigo(desafio, codigo)), "Código inválido.");
  }

  function enviarRecuperar(e: FormEvent) {
    e.preventDefault();
    void enviar(async () => {
      const resp = await pedirRecuperacion(email);
      setDesafio(resp.desafio);
      setEmailPendiente(resp.email);
      setCodigo("");
      setPasswordNueva("");
      setPasswordNuevaConf("");
      setPaso("restablecer");
    }, "No se pudo enviar el código.");
  }

  function enviarRestablecer(e: FormEvent) {
    e.preventDefault();
    if (passwordNueva !== passwordNuevaConf) {
      setError("Las dos contraseñas no coinciden.");
      return;
    }
    void enviar(async () => {
      await restablecerPassword(desafio, codigo, passwordNueva);
      setPassword("");
      setPaso("credenciales");
      setAviso("Listo: tu contraseña cambió. Inicia sesión con la nueva.");
    }, "No se pudo cambiar la contraseña.");
  }

  const texto = TEXTOS[paso];

  return (
    <main className="motion-safe:animate-[login-aparecer_.35s_ease-out] grid min-h-svh min-w-0 bg-[#f5f6f1] font-sans text-[#19182d] lg:h-svh lg:grid-cols-[minmax(300px,0.92fr)_minmax(440px,1.08fr)] lg:overflow-hidden"
    >
      {/* Panel de marca: video del Paseo en dron (se apaga si la persona pidió menos movimiento). */}
      <aside className="motion-safe:animate-[login-entrar-izq_.45s_ease-out] relative hidden flex-col overflow-hidden p-8 text-white lg:flex xl:p-12"
        style={{ backgroundColor: AZUL }}
        aria-label="Paseo Aranjuez 360"
      >
        {!reducirMovimiento && (
          <video className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-45"
            autoPlay loop muted playsInline preload="metadata" aria-hidden="true">
            <source src="/video_dron.mp4" type="video/mp4" />
          </video>
        )}
        <div className="pointer-events-none absolute inset-0 bg-[#0B1F3A]/35" aria-hidden="true" />
        <div className="relative z-10 flex min-h-0 w-full flex-1 flex-col items-center justify-center">
          <img src="/logo-paseo-aranjuez.svg" alt="Paseo Aranjuez" className="size-48 object-contain" />
          <div className="w-full max-w-xl text-center">
            <img src="/icon-label.svg" alt="Paseo Aranjuez 360"
              className="mx-auto -mt-32 h-auto max-h-[340px] w-full max-w-[560px] object-contain invert mix-blend-screen" />
            <p className="mx-auto -mt-20 max-w-md text-base leading-7 text-[#dfe6f2]">
              Un mundo de experiencias, al alcance de tus manos.
            </p>
          </div>
        </div>
        <div className="relative z-10 mt-auto flex flex-col items-center gap-1.5 border-t border-white/40 pt-3 text-center text-[0.64rem] font-bold tracking-wide text-[#d2dbe8]">
          <span>COCHABAMBA · BOLIVIA</span>
          <span>COMUNIDAD PASEO ARANJUEZ</span>
        </div>
      </aside>

      <section className="grid min-h-svh min-w-0 place-items-center px-4 py-6 sm:px-8 lg:h-full lg:min-h-0 lg:overflow-hidden lg:px-16 lg:py-8">
        <div className={`motion-safe:animate-[login-subir_.35s_ease-out_.08s_both] w-full rounded-xl border border-[#e1e0e9] bg-white p-6 shadow-[0_18px_56px_rgba(11,31,58,0.08)] sm:p-10 lg:max-h-full lg:overflow-y-auto lg:overscroll-contain ${paso === "registro" ? "max-w-[620px]" : "max-w-[520px]"}`}
        >
          {/* En el celular no hay panel de video: el logo va arriba de la tarjeta. */}
          <div className="mb-8 flex justify-center lg:hidden">
            <span className="grid size-32 place-items-center rounded-xl p-4" style={{ backgroundColor: AZUL }}>
              <img src="/logo-paseo-aranjuez.svg" alt="Paseo Aranjuez" className="size-full object-contain" />
            </span>
          </div>
          <header className="mb-7">
            <span className="text-xs font-bold uppercase tracking-[0.08em] text-[#0B1F3A]">{texto.antetitulo}</span>
            <h1 className="mt-2 text-[1.85rem] font-extrabold leading-tight text-[#19182d] sm:text-[2.2rem]">{texto.titulo}</h1>
            <p className="mt-2 text-sm leading-6 text-[#686779]">{texto.bajada}</p>
          </header>

          {/* Cada paso entra con un leve deslizamiento (la clave hace que se vuelva a montar). */}
          <div key={paso} className="motion-safe:animate-[login-subir_.2s_ease-out]">
              {paso === "credenciales" && (
                <form onSubmit={enviarCredenciales} className="flex flex-col gap-4">
                  <label className={labelClase}>
                    Correo
                    <input type="email" required autoFocus className={inputClase} value={email}
                      onChange={(e) => setEmail(e.target.value)} placeholder="tucorreo@ejemplo.com" autoComplete="username" />
                  </label>
                  <CampoClave etiqueta="Contraseña" valor={password} cambiar={setPassword} ver={verClave}
                    alternar={() => setVerClave((v) => !v)} autoComplete="current-password" />
                  <button type="button" className={`${enlaceClase} -mt-2 self-end`} onClick={() => ir("recuperar")}>
                    ¿Olvidaste tu contraseña?
                  </button>
                  {aviso && (
                    <p role="status" className="rounded border-l-[3px] border-[#b9e12f] bg-[#f5f9ec] px-3 py-2.5 text-[0.82rem] leading-5 text-[#2f4a10]">
                      {aviso}
                    </p>
                  )}
                  {error && <AvisoError>{error}</AvisoError>}
                  <button type="submit" disabled={cargando} className={botonClase}>
                    {cargando ? "Enviando…" : "Continuar"}
                    {!cargando && <Icono nombre="flecha" className="h-5 w-5 text-[#b9e12f]" />}
                  </button>
                  {autorregistro ? (
                    <button type="button" className={enlaceClase} onClick={() => ir("registro")}>
                      ¿Tienes un local en el Paseo? Registra tu negocio
                    </button>
                  ) : (
                    <p className="text-center text-sm text-[#686779]">
                      ¿Tienes un local en el Paseo? Pide tu invitación a la administración del Paseo.
                    </p>
                  )}
                </form>
              )}

              {paso === "registro" && (
                <form onSubmit={enviarRegistro} className="flex flex-col gap-4">
                  <p className="text-sm leading-6 text-[#686779]">
                    Crea tu cuenta y empieza a vender en Paseo Aranjuez sin esperar aprobación.
                  </p>
                  <fieldset className="flex flex-col gap-2">
                    <legend className={`${labelClase} mb-2`}>¿Qué eres dentro de Paseo Aranjuez?</legend>
                    {([
                      ["NEGOCIO", "Negocio establecido", "Tienda o local fijo dentro de Paseo Aranjuez."],
                      ["EMPRENDIMIENTO", "Emprendimiento momentáneo", "Vienes temporalmente a ofrecer tus productos."],
                    ] as const).map(([valor, titulo, detalle]) => (
                      <label key={valor}
                        className={`flex cursor-pointer items-start gap-3 rounded-md border px-3 py-3 transition-colors ${tipo === valor ? "border-[#0B1F3A] bg-[#eef3fa]" : "border-[#dedde8]"}`}>
                        <input type="radio" name="tipo" className="mt-1 accent-[#0B1F3A]" checked={tipo === valor} onChange={() => setTipo(valor)} />
                        <span className="flex flex-col">
                          <strong className="text-sm text-[#19182d]">{titulo}</strong>
                          <span className="mt-1 text-xs leading-5 text-[#686779]">{detalle}</span>
                        </span>
                      </label>
                    ))}
                  </fieldset>
                  <label className={labelClase}>
                    Nombre del negocio/emprendimiento
                    <input required className={inputClase} value={nombreEmpresa} onChange={(e) => setNombreEmpresa(e.target.value)} placeholder="Ej. Helados Express" />
                  </label>
                  <label className={labelClase}>
                    Categoría
                    <select required className={inputClase} value={categoriaId} onChange={(e) => setCategoriaId(Number(e.target.value))}>
                      <option value="" disabled>Elige una categoría</option>
                      {categorias.map((c) => <option key={c.id} value={c.id}>{c.nombre}</option>)}
                    </select>
                  </label>
                  <label className={labelClase}>
                    Correo
                    <input type="email" required className={inputClase} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
                  </label>
                  <label className={labelClase}>
                    Teléfono (opcional)
                    <input className={inputClase} value={telefono} onChange={(e) => setTelefono(e.target.value)} autoComplete="tel" />
                  </label>
                  <CampoClave etiqueta="Contraseña" valor={passwordReg} cambiar={setPasswordReg} ver={verClave}
                    alternar={() => setVerClave((v) => !v)} autoComplete="new-password" />
                  <CampoClave etiqueta="Confirmar contraseña" valor={passwordConfirmacion} cambiar={setPasswordConfirmacion} ver={verClave}
                    alternar={() => setVerClave((v) => !v)} autoComplete="new-password" />
                  {error && <AvisoError>{error}</AvisoError>}
                  <button type="submit" disabled={cargando} className={botonClase}>
                    {cargando ? "Creando cuenta…" : "Crear cuenta"}
                    {!cargando && <Icono nombre="flecha" className="h-5 w-5 text-[#b9e12f]" />}
                  </button>
                  <button type="button" className={enlaceClase} onClick={() => ir("credenciales")}>Ya tengo cuenta — volver</button>
                </form>
              )}

              {paso === "recuperar" && (
                <form onSubmit={enviarRecuperar} className="flex flex-col gap-4">
                  <label className={labelClase}>
                    Correo de tu cuenta
                    <input type="email" required autoFocus className={inputClase} value={email}
                      onChange={(e) => setEmail(e.target.value)} placeholder="tucorreo@ejemplo.com" autoComplete="username" />
                  </label>
                  {error && <AvisoError>{error}</AvisoError>}
                  <button type="submit" disabled={cargando} className={botonClase}>
                    {cargando ? "Enviando…" : "Enviarme un código"}
                    {!cargando && <Icono nombre="flecha" className="h-5 w-5 text-[#b9e12f]" />}
                  </button>
                  <button type="button" className={enlaceClase} onClick={() => ir("credenciales")}>Volver</button>
                </form>
              )}

              {paso === "restablecer" && (
                <form onSubmit={enviarRestablecer} className="flex flex-col gap-4">
                  <p className="rounded border-l-[3px] border-[#b9e12f] bg-[#f5f9ec] px-4 py-3 text-sm leading-6 text-[#4a4a5c]">
                    Si <strong>{emailPendiente}</strong> tiene una cuenta, te llegó un código de 6 dígitos. Revisa también la carpeta de spam.
                  </p>
                  <label className={labelClase}>
                    Código
                    <input required autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={6}
                      className={`${inputClase} h-[62px] text-center text-2xl font-extrabold tracking-[0.3em]`}
                      value={codigo} onChange={(e) => setCodigo(e.target.value.replace(/\D/g, "").slice(0, 6))} />
                  </label>
                  <CampoClave etiqueta="Nueva contraseña" valor={passwordNueva} cambiar={setPasswordNueva} ver={verClave}
                    alternar={() => setVerClave((v) => !v)} autoComplete="new-password" />
                  <CampoClave etiqueta="Repite la nueva contraseña" valor={passwordNuevaConf} cambiar={setPasswordNuevaConf} ver={verClave}
                    alternar={() => setVerClave((v) => !v)} autoComplete="new-password" />
                  <p className="text-xs leading-5 text-[#686779]">Al menos 8 caracteres, con letras y números.</p>
                  {error && <AvisoError>{error}</AvisoError>}
                  <button type="submit" disabled={cargando} className={botonClase}>
                    {cargando ? "Guardando…" : "Cambiar contraseña"}
                    {!cargando && <Icono nombre="flecha" className="h-5 w-5 text-[#b9e12f]" />}
                  </button>
                  <button type="button" className={enlaceClase} onClick={() => ir("recuperar")}>No me llegó: pedir otro código</button>
                </form>
              )}

              {paso === "codigo" && (
                <form onSubmit={enviarCodigo} className="flex flex-col gap-4">
                  <p className="rounded border-l-[3px] border-[#b9e12f] bg-[#f5f9ec] px-4 py-3 text-sm leading-6 text-[#4a4a5c]">
                    Enviamos un código de 6 dígitos a <strong>{emailPendiente}</strong>.
                    {import.meta.env.DEV && " En desarrollo se imprime en la consola del servidor (no llega un correo real)."}
                  </p>
                  <label className={labelClase}>
                    Código
                    <input required autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={6}
                      className={`${inputClase} h-[62px] text-center text-2xl font-extrabold tracking-[0.3em]`}
                      value={codigo} onChange={(e) => setCodigo(e.target.value.replace(/\D/g, "").slice(0, 6))} />
                  </label>
                  {error && <AvisoError>{error}</AvisoError>}
                  <button type="submit" disabled={cargando} className={botonClase}>
                    {cargando ? "Verificando…" : "Ingresar"}
                    {!cargando && <Icono nombre="flecha" className="h-5 w-5 text-[#b9e12f]" />}
                  </button>
                  <button type="button" className={enlaceClase} onClick={() => ir("credenciales")}>Volver</button>
                </form>
              )}
          </div>
        </div>
      </section>
    </main>
  );
}
