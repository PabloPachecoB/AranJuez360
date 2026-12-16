import { useEffect, useRef, useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { entrarDesdeWallet, SorteoApiError } from "../api";
import { Alerta, Marco } from "../components/Marco";
import { sesionTarjeta } from "../sesion";

const DESTINO = "/tarjeta/mi?escanear=1";

/**
 * Botón «Sube tus facturas» del Wallet: /tarjeta/entrar#<llave>. La llave va después del «#», así que nunca llega al
 * servidor web ni a sus registros: se cambia aquí por una sesión que solo ve la tarjeta y sube facturas.
 */
export function EntrarWalletPage() {
  const [listo, setListo] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const enCurso = useRef(false);

  useEffect(() => {
    if (enCurso.current) return;
    enCurso.current = true;
    const llave = decodeURIComponent(window.location.hash.replace(/^#/, ""));
    // La llave no se queda en la barra de direcciones ni en el historial.
    window.history.replaceState(null, "", window.location.pathname);
    if (sesionTarjeta.obtener()) {
      setListo(true); // ya hay una sesión en este celular: no se cambia por una más limitada
      return;
    }
    if (!llave) {
      setError("Este enlace está incompleto. Entra a tu tarjeta con tu correo.");
      return;
    }
    entrarDesdeWallet(llave)
      .then((r) => {
        sesionTarjeta.guardar(r.sesion);
        setListo(true);
      })
      .catch((err) => setError(err instanceof SorteoApiError ? err.message : "No pudimos abrir tu tarjeta. Prueba de nuevo."));
  }, []);

  if (listo) return <Navigate to={DESTINO} replace />;
  return (
    <Marco titulo="Abriendo tu tarjeta">
      <div className="flex flex-col gap-4">
        {error ? (
          <>
            <Alerta>{error}</Alerta>
            <Link to="/tarjeta/recuperar" className="text-center text-primary underline">Entrar con mi correo</Link>
          </>
        ) : (
          <p role="status" className="text-on-surface-variant">Un momento…</p>
        )}
      </div>
    </Marco>
  );
}
