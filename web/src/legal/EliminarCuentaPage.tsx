import { useEffect, useState, type FormEvent } from "react";
import { iniciarLogin, verificarCodigo } from "../api/auth";
import { api, ApiError, setTokens } from "../api/client";

/**
 * Página pública para eliminar la cuenta de la app sin instalarla (Google Play exige este enlace en su ficha).
 * Mismo backend que la pantalla de la app (POST /auth/eliminar-cuenta/): se identifica con correo, contraseña y
 * el código de 6 dígitos, y luego confirma escribiendo ELIMINAR. Al final no queda ninguna sesión en este navegador.
 */
type Paso = "credenciales" | "codigo" | "confirmar" | "listo";

const input = "h-12 px-4 bg-surface-container-low rounded-lg font-body-md text-body-md text-on-surface focus:outline-none focus:ring-2 focus:ring-primary";
const label = "flex flex-col gap-1.5 font-label-md text-label-md text-on-surface font-semibold";
const boton = "h-12 rounded-lg bg-primary text-on-primary font-label-md text-label-md font-semibold disabled:opacity-60";

export function EliminarCuentaPage() {
  const [paso, setPaso] = useState<Paso>("credenciales");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [desafio, setDesafio] = useState("");
  const [codigo, setCodigo] = useState("");
  const [confirmacion, setConfirmacion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);

  useEffect(() => {
    const anterior = document.title;
    document.title = "Eliminar mi cuenta · Paseo Aranjuez 360";
    return () => {
      document.title = anterior;
      setTokens(null); // nunca dejar una sesión abierta al salir de esta página
    };
  }, []);

  async function paso1(e: FormEvent) {
    e.preventDefault();
    await intentar(async () => {
      const r = await iniciarLogin(email.trim().toLowerCase(), password);
      setDesafio(r.desafio);
      setPaso("codigo");
    });
  }

  async function paso2(e: FormEvent) {
    e.preventDefault();
    await intentar(async () => {
      await verificarCodigo(desafio, codigo);
      setPaso("confirmar");
    });
  }

  async function paso3(e: FormEvent) {
    e.preventDefault();
    await intentar(async () => {
      await api("/auth/eliminar-cuenta/", { method: "POST", body: { password, confirmacion: "ELIMINAR" } });
      setTokens(null);
      setPassword("");
      setPaso("listo");
    });
  }

  async function intentar(accion: () => Promise<void>) {
    setError(null);
    setCargando(true);
    try {
      await accion();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "No se pudo completar. Intenta de nuevo.");
    } finally {
      setCargando(false);
    }
  }

  return (
    <main className="min-h-screen bg-background text-on-surface px-space-md py-space-lg">
      <div className="max-w-md mx-auto flex flex-col gap-space-md">
        <div className="flex flex-col items-center gap-1 text-center mb-space-sm">
          <img src="/logo-360.svg" alt="Paseo Aranjuez 360" className="w-48 max-w-full" />
          <h1 className="font-headline-sm text-headline-sm text-primary">Eliminar mi cuenta</h1>
        </div>

        {paso !== "listo" && (
          <div className="font-body-md text-body-md text-on-surface-variant flex flex-col gap-2">
            <p>
              También puedes hacerlo desde la app: toca tu foto de perfil y elige <strong>«Eliminar mi cuenta»</strong>.
              Al eliminarla:
            </p>
            <ul className="list-disc pl-space-md flex flex-col gap-1">
              <li>Se borran tu nombre, correo, celular, carnet, NIT y fecha de nacimiento.</li>
              <li>Pierdes tus monedas, cupones y beneficios, y se borran tus conversaciones con Jarvis.</li>
              <li>Tus compras y pedidos pasados quedan sin tu nombre, solo para la contabilidad de los locales.</li>
            </ul>
            <p>Esto es para cuentas de clientes. Los negocios y el personal del Paseo se dan de baja con la administración.</p>
          </div>
        )}

        {paso === "credenciales" && (
          <form onSubmit={paso1} className="flex flex-col gap-space-md">
            <label className={label}>Correo
              <input type="email" required className={input} value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" />
            </label>
            <label className={label}>Contraseña
              <input type="password" required className={input} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
            </label>
            {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
            <button type="submit" disabled={cargando} className={boton}>{cargando ? "Enviando…" : "Continuar"}</button>
          </form>
        )}

        {paso === "codigo" && (
          <form onSubmit={paso2} className="flex flex-col gap-space-md">
            <p className="font-body-sm text-body-sm text-on-surface-variant">Te enviamos un código de 6 dígitos a tu correo.</p>
            <label className={label}>Código
              <input required inputMode="numeric" autoComplete="one-time-code" maxLength={6}
                className={`${input} text-center tracking-[0.3em]`} value={codigo}
                onChange={(e) => setCodigo(e.target.value.replace(/\D/g, "").slice(0, 6))} />
            </label>
            {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
            <button type="submit" disabled={cargando} className={boton}>{cargando ? "Verificando…" : "Verificar"}</button>
          </form>
        )}

        {paso === "confirmar" && (
          <form onSubmit={paso3} className="flex flex-col gap-space-md">
            <p className="rounded-lg bg-error-container px-space-md py-space-sm font-body-md text-body-md text-on-error-container">
              <strong>Esto no se puede deshacer.</strong>
            </p>
            <label className={label}>Escribe ELIMINAR para confirmar
              <input required className={input} value={confirmacion} onChange={(e) => setConfirmacion(e.target.value)} autoCapitalize="characters" />
            </label>
            {error && <p role="alert" className="font-body-sm text-body-sm text-error">{error}</p>}
            <button type="submit" disabled={cargando || confirmacion.trim().toUpperCase() !== "ELIMINAR"}
              className="h-12 rounded-lg bg-error text-on-error font-label-md text-label-md font-semibold disabled:opacity-60">
              {cargando ? "Eliminando…" : "Eliminar mi cuenta para siempre"}
            </button>
          </form>
        )}

        {paso === "listo" && (
          <p role="status" className="font-body-md text-body-md text-on-surface text-center">
            Listo: tu cuenta fue eliminada y se cerró tu sesión en todos tus teléfonos.
          </p>
        )}
      </div>
    </main>
  );
}
