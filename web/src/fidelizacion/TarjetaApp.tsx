import { Navigate, Route, Routes } from "react-router-dom";
import { EntrarWalletPage } from "./pages/EntrarWalletPage";
import { MiTarjetaPage } from "./pages/MiTarjetaPage";
import { RecuperarPage } from "./pages/RecuperarPage";
import { RegistroPage } from "./pages/RegistroPage";
import { VerificarPage } from "./pages/VerificarPage";
import { prepararAppTarjeta } from "./appInstalable";

prepararAppTarjeta();

/** Páginas públicas de la tarjeta del Sorteo Paseo: no usan la sesión de los paneles. */
export default function TarjetaApp() {
  return (
    <Routes>
      <Route path="/tarjeta" element={<RegistroPage />} />
      <Route path="/tarjeta/verificar" element={<VerificarPage />} />
      <Route path="/tarjeta/recuperar" element={<RecuperarPage />} />
      <Route path="/tarjeta/mi" element={<MiTarjetaPage />} />
      <Route path="/tarjeta/entrar" element={<EntrarWalletPage />} />
      <Route path="*" element={<Navigate to="/tarjeta" replace />} />
    </Routes>
  );
}
