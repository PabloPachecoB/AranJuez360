import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, tokens } from "../api";

const QUE_HARAS = {
  NEGOCIO: "Vas a poder llenar la ficha de tu negocio, tus productos, ofertas y atender tu caja de puntos.",
  EMPRENDIMIENTO: "Vas a poder presentar tu emprendimiento, los días que estarás en el Paseo y tus productos.",
  OFICINA: "Vas a poder presentar tu oficina, tu horario de atención, servicios y aprobar visitas.",
};

/** Guía visual; las reglas reales las valida el servidor (AUTH_PASSWORD_VALIDATORS). */
function reglas(clave, confirmacion) {
  return [
    { ok: clave.length >= 8, texto: "Al menos 8 caracteres" },
    { ok: /[a-zA-Z]/.test(clave) && /\d/.test(clave), texto: "Letras y números" },
    { ok: clave.length > 0 && clave === confirmacion, texto: "Las dos contraseñas coinciden" },
  ];
}

/** Enlace del correo de invitación: el invitado crea su cuenta con su propia contraseña. */
export default function Activar() {
  const { token } = useParams();
  const [inv, setInv] = useState(null);
  const [error, setError] = useState(null);
  const [form, setForm] = useState({ nombre_empresa: "", first_name: "", last_name: "", password: "", password_confirmacion: "" });
  const [errores, setErrores] = useState({});
  const [listo, setListo] = useState(null);
  const [enviando, setEnviando] = useState(false);
  // En el iPhone, Safari suele llenar los campos con una «contraseña segura» sugerida: el ojito deja ver qué quedó.
  const [verClave, setVerClave] = useState(false);

  useEffect(() => {
    api(`/auth/invitacion-empresa/${token}/`)
      .then((data) => {
        setInv(data);
        setForm((f) => ({ ...f, nombre_empresa: data.nombre_sugerido || "" }));
      })
      .catch((err) => setError(err.message));
  }, [token]);

  const enviar = async (e) => {
    e.preventDefault();
    setEnviando(true);
    setErrores({});
    try {
      setListo(await api(`/auth/invitacion-empresa/${token}/`, { method: "POST", body: form }));
    } catch (err) {
      setErrores({ ...err.fields, general: err.message });
    } finally {
      setEnviando(false);
    }
  };

  const irAlLogin = () => {
    tokens.clear(); // por si había otra sesión abierta en este navegador
    // El login abre con el correo ya escrito (en el navegador, nunca en la URL).
    if (listo?.email) sessionStorage.setItem("paseo:email-login", listo.email);
    window.location.href = "/";
  };

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const err = (k) => errores[k] && <small className="error">{[].concat(errores[k]).join(" ")}</small>;

  return (
    <div className="login">
      <div className="card" style={{ maxWidth: 440 }}>
        {error ? (
          <>
            <h1>Invitación no disponible</h1>
            <p className="error">{error}</p>
            <button className="btn" onClick={irAlLogin}>Ir a iniciar sesión</button>
          </>
        ) : !inv ? (
          <div className="empty">Cargando invitación…</div>
        ) : listo ? (
          <>
            <h1>¡Cuenta creada!</h1>
            <p><strong>{listo.empresa}</strong> ya está en Paseo Aranjuez 360.</p>
            <p className="muted">Inicia sesión con <strong>{listo.email}</strong> y tu contraseña. Te enviaremos un código a tu correo.</p>
            <button className="btn" onClick={irAlLogin}>Iniciar sesión</button>
          </>
        ) : (
          <form onSubmit={enviar}>
            <h1>Bienvenido a Paseo Aranjuez</h1>
            <p className="muted">
              {inv.empresa_nombre
                ? <>Te invitaron como encargado de <strong>{inv.empresa_nombre}</strong>.</>
                : <>Te invitaron a registrar tu <strong>{inv.tipo_nombre.toLowerCase()}</strong>{inv.categoria_nombre ? ` (${inv.categoria_nombre})` : ""}. {QUE_HARAS[inv.tipo]}</>}
            </p>
            {inv.mensaje && <p className="card" style={{ background: "var(--surface-2)", padding: 12 }}>{inv.mensaje}</p>}

            <label>Correo</label>
            <input className="input" value={inv.email} disabled />
            {!inv.empresa_nombre && (
              <>
                <label>Nombre de tu {inv.tipo_nombre.toLowerCase()}</label>
                <input className="input" required value={form.nombre_empresa} onChange={set("nombre_empresa")} />
                {err("nombre_empresa")}
              </>
            )}
            <label>Tu nombre</label>
            <input className="input" required value={form.first_name} onChange={set("first_name")} />
            {err("first_name")}
            <label>Tu apellido</label>
            <input className="input" required value={form.last_name} onChange={set("last_name")} />
            {err("last_name")}
            <label>Crea tu contraseña</label>
            <input className="input" type={verClave ? "text" : "password"} required value={form.password} onChange={set("password")} autoComplete="new-password" />
            {err("password")}
            <label>Repite la contraseña</label>
            <input className="input" type={verClave ? "text" : "password"} required value={form.password_confirmacion} onChange={set("password_confirmacion")} autoComplete="new-password" />
            {err("password_confirmacion")}
            <label style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 400 }}>
              <input type="checkbox" checked={verClave} onChange={(e) => setVerClave(e.target.checked)} /> Mostrar la contraseña
            </label>
            <ul className="muted" style={{ fontSize: 13, margin: "4px 0 8px", paddingLeft: 18 }}>
              {reglas(form.password, form.password_confirmacion).map((r) => (
                <li key={r.texto} style={{ color: r.ok ? "#2f7a1f" : undefined }}>{r.ok ? "✓" : "○"} {r.texto}</li>
              ))}
            </ul>
            {errores.general && !Object.keys(errores).some((k) => k !== "general") && <p className="error">{errores.general}</p>}
            <button className="btn" disabled={enviando}>{enviando ? "Creando…" : "Crear mi cuenta"}</button>
            <p className="muted" style={{ fontSize: 12 }}>Vence el {new Date(inv.expira_en).toLocaleString("es-BO")}</p>
          </form>
        )}
      </div>
    </div>
  );
}
