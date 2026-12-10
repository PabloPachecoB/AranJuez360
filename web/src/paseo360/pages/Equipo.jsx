import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import Crud from "../Crud";
import { api } from "../api";
import { fecha } from "../format";

const estado = (f) => <span className={`pill ${f.is_active ? "on" : "off"}`}>{f.is_active ? "● Activo" : "○ Inactivo"}</span>;

/** El personal recibe acceso temporal por correo; cada área conserva sus propios permisos. */
export default function Equipo() {
  const [params, setParams] = useSearchParams();
  const validador = params.get("tipo") === "validadores";
  const endpoint = validador ? "/admin/validadores/" : "/admin/porteros/";
  const [aviso, setAviso] = useState(null);
  const [error, setError] = useState(null);
  const [reenviando, setReenviando] = useState(null);

  const reenviar = async (portero) => {
    setAviso(null);
    setError(null);
    setReenviando(portero.id);
    try {
      await api(`${endpoint}${portero.id}/reenviar-acceso/`, { method: "POST" });
      setAviso(`Le enviamos un acceso nuevo a ${portero.email}.`);
    } catch (err) {
      setError(err.message);
    } finally {
      setReenviando(null);
    }
  };

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Equipo del Paseo</h1>
          <p>Crea las cuentas del personal. El usuario y la contraseña temporal llegan a su correo; al ingresar deben cambiarla.</p>
        </div>
      </div>
      <nav aria-label="Área del equipo" className="acciones" style={{ marginBottom: 16 }}>
        {[[false, "Portería"], [true, "Recepción del sorteo"]].map(([esValidador, texto]) => (
          <button key={texto} type="button" className={`btn ${validador === esValidador ? "" : "ghost"}`}
            aria-pressed={validador === esValidador} onClick={() => {
              setParams(esValidador ? { tipo: "validadores" } : {});
              setAviso(null); setError(null);
            }}>{texto}</button>
        ))}
      </nav>
      {aviso && <p className="aviso-ok card">{aviso}</p>}
      {error && <p role="alert" className="error card">{error}</p>}
      <Crud
        key={endpoint}
        titulo={validador ? "Validadores de facturas" : "Porteros"}
        subtitulo={validador
          ? "Recepción registra facturas en mostrador y aprueba o rechaza las enviadas por clientes. No accede a la administración. Las cuentas se desactivan, no se borran."
          : "Su app solo tiene escáner de QR, eventos y cartelera. No se borran: se desactivan."}
        endpoint={endpoint}
        textoNuevo={validador ? "Agregar validador" : "Agregar portero"}
        nombreFila={(f) => `${f.first_name} ${f.last_name}`.trim()}
        sinEliminar
        inicial={{ first_name: "", last_name: "", email: "", celular: "", is_active: true }}
        campos={[
          { k: "first_name", label: "Nombre", requerido: true },
          { k: "last_name", label: "Apellido" },
          { k: "email", label: "Correo", requerido: true, ayuda: "Ahí recibe su usuario y contraseña temporal" },
          { k: "celular", label: "Celular" },
          { k: "is_active", label: "Activo", tipo: "checkbox" },
        ]}
        columnas={[
          { label: validador ? "Validador" : "Portero", render: (f) => <strong>{`${f.first_name} ${f.last_name}`.trim()}</strong> },
          { label: "Correo", render: (f) => f.email },
          { label: "Celular", render: (f) => f.celular || "—" },
          { label: "Desde", render: (f) => fecha(f.date_joined) },
          { label: "Estado", render: estado },
        ]}
        acciones={(f) => (
          <>
            <button className="btn ghost small" disabled={reenviando !== null || !f.is_active}
              onClick={() => reenviar(f)}>{reenviando === f.id ? "Enviando…" : "Reenviar acceso"}</button>{" "}
          </>
        )}
      />
    </>
  );
}
