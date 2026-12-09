import { lazy, Suspense, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Sidebar } from "./empleado/components/Sidebar";
import { Header } from "./empleado/components/Header";
import { ProductosPage } from "./empleado/pages/ProductosPage";
import { PedidosPage } from "./empleado/pages/PedidosPage";
import { NegocioPage } from "./empleado/pages/NegocioPage";
import { CajerosPage } from "./empleado/pages/CajerosPage";
import { LoginPage } from "./auth/LoginPage";
import { faltaSeguridad, PasosSeguridad } from "./auth/PasosSeguridad";
import { PedidosProvider } from "./empleado/context/PedidosContext";
import { NegocioProvider } from "./empleado/context/NegocioContext";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { ClienteApp } from "./cliente/ClienteApp";
import AdminApp from "./admin/AdminApp";
import Paseo360 from "./paseo360/Paseo360";
import Sitio from "./paseo360/empresa/Sitio";
import EmpresaApp from "./paseo360/empresa/EmpresaApp";
import Activar from "./paseo360/pages/Activar";
import CajeroApp from "./paseo360/empresa/CajeroApp";
import { CajaNegocio, FichaNegocio, FotosNegocio, HorariosNegocio, OfertasNegocio, QRNegocio, RecompensasNegocio } from "./paseo360/empresa/ParaNegocio";
import { PrivacidadPage } from "./legal/PrivacidadPage";
import { EliminarCuentaPage } from "./legal/EliminarCuentaPage";
import { EscanearPage } from "./fidelizacion/negocio/EscanearPage";
import { RecepcionPage } from "./fidelizacion/negocio/RecepcionPage";
import { CartelRegistroPage } from "./fidelizacion/negocio/CartelRegistroPage";

const Recepcion = lazy(() => import("./recepcion/Recepcion"));
const TarjetaApp = lazy(() => import("./fidelizacion/TarjetaApp"));

function PanelAutenticado() {
  const [menuAbierto, setMenuAbierto] = useState(false);

  return (
    <NegocioProvider>
      <PedidosProvider>
        <div className="min-h-screen bg-background font-body-md text-on-surface antialiased">
          <Sidebar abierto={menuAbierto} onCerrar={() => setMenuAbierto(false)} />
          <div className="md:pl-72">
            <Header onAbrirMenu={() => setMenuAbierto(true)} />
            <main className="w-full pt-16 px-space-md md:px-space-lg py-space-lg bg-background min-h-screen overflow-x-hidden">
              <Routes>
                <Route path="/" element={<Navigate to="/productos" replace />} />
                <Route path="/productos" element={<ProductosPage />} />
                <Route path="/pedidos" element={<PedidosPage />} />
                <Route path="/negocio" element={<NegocioPage />} />
                <Route path="/cajeros" element={<CajerosPage />} />
                {/* Paseo 360: lo que se ve en la app del Paseo y en la página pública del negocio */}
                <Route path="/caja" element={<CajaNegocio />} />
                <Route path="/mi-qr" element={<QRNegocio />} />
                <Route path="/recompensas" element={<RecompensasNegocio />} />
                <Route path="/horarios" element={<HorariosNegocio />} />
                <Route path="/ofertas" element={<OfertasNegocio />} />
                <Route path="/fotos" element={<FotosNegocio />} />
                <Route path="/ficha" element={<FichaNegocio />} />
                {/* Sorteo Paseo (Wallet): escanear y aprobar compras de clientes */}
                <Route path="/fidelizacion/escanear" element={<EscanearPage />} />
                <Route path="/fidelizacion/cartel" element={<CartelRegistroPage />} />
              </Routes>
            </main>
          </div>
        </div>
      </PedidosProvider>
    </NegocioProvider>
  );
}

function Contenido() {
  const { usuario, cargando, cerrarSesion } = useAuth();
  const { pathname } = useLocation();

  // Páginas públicas (sin sesión): mini-sitio de cada empresa y alta por invitación.
  if (pathname.startsWith("/sitio/")) {
    return <Paseo360><Routes><Route path="/sitio/:id" element={<Sitio />} /></Routes></Paseo360>;
  }
  if (pathname.startsWith("/activar/")) {
    return <Paseo360><Routes><Route path="/activar/:token" element={<Activar />} /></Routes></Paseo360>;
  }
  if (pathname === "/privacidad") {
    return <PrivacidadPage />;
  }
  if (pathname === "/eliminar-cuenta") {
    return <EliminarCuentaPage />; // enlace que pide Google Play: borrar la cuenta sin instalar la app
  }
  // Tarjeta del Sorteo Paseo: registro público y vista de progreso del cliente (sesión propia, sin login de paneles).
  // Sin distinguir mayúsculas: quien teclea «/Tarjeta» a mano también llega (las rutas internas ya son así).
  const ruta = pathname.toLowerCase();
  if (ruta === "/tarjeta" || ruta.startsWith("/tarjeta/")) {
    return <Suspense fallback={null}><TarjetaApp /></Suspense>;
  }

  if (cargando) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background text-on-surface-variant font-body-md text-body-md">
        Cargando...
      </div>
    );
  }

  if (!usuario) return <LoginPage />;
  // Contraseña temporal (llegó por correo): primero crear una propia, después el panel.
  if (faltaSeguridad(usuario)) return <PasosSeguridad />;
  if (usuario.rol === "PORTERO") return <Suspense fallback={<p>Cargando recepción…</p>}><Recepcion /></Suspense>;
  if (pathname === "/recepcion") return <main style={{ padding: 40 }}><h1>Recepción virtual</h1><p>Esta pantalla requiere una cuenta de portería.</p><button onClick={cerrarSesion}>Cambiar de cuenta</button></main>;
  if (usuario.rol === "ADMIN") return <AdminApp />;
  if (usuario.rol === "NEGOCIO") return <PanelAutenticado />;
  // Oficinas: ficha, horario de atención, servicios, fotos y visitas (Paseo 360).
  if (usuario.rol === "OFICINA") return <Paseo360><EmpresaApp /></Paseo360>;
  // Cajeros: aprueban o rechazan las compras que los clientes registran con el QR de caja.
  if (usuario.rol === "CAJERO") {
    if (pathname === "/fidelizacion/escanear") {
      return (
        <Paseo360>
          <div className="cajero">
            <header className="cajero-barra">
              <div>
                <strong>{usuario.empresa_nombre || "Mi negocio"}</strong>
                <span className="muted"> · Sorteo Paseo</span>
              </div>
              <a className="btn ghost small" href="/">Volver a Caja</a>
            </header>
            <main className="main"><EscanearPage /></main>
          </div>
        </Paseo360>
      );
    }
    return <CajeroApp />;
  }
  // Recepción del Paseo: valida facturas de cualquier local y entrega tickets del sorteo.
  if (usuario.rol === "VALIDADOR") {
    return (
      <Paseo360>
        <div className="cajero">
          <header className="cajero-barra">
            <div>
              <strong>Recepción · Paseo Aranjuez</strong>
              <span className="muted"> · {usuario.first_name || usuario.email}</span>
            </div>
            <button type="button" className="btn ghost small" onClick={cerrarSesion}>Cerrar sesión</button>
          </header>
          <main className="main"><RecepcionPage /></main>
        </div>
      </Paseo360>
    );
  }
  if (usuario.rol === "CLIENTE") return <ClienteApp />;

  return (
    <div className="min-h-screen flex flex-col items-center justify-center gap-4 bg-background text-on-surface">
      <p>El panel para el rol {usuario.rol} todavía no está disponible.</p>
      <button
        type="button"
        onClick={cerrarSesion}
        className="rounded-lg bg-primary px-space-md py-space-sm text-on-primary"
      >
        Cerrar sesión
      </button>
    </div>
  );
}

function App() {
  return (
    <AuthProvider>
      <Contenido />
    </AuthProvider>
  );
}

export default App;
