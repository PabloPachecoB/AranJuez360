import { useAuth } from "../../auth/AuthContext";
import { useNegocio } from "../context/NegocioContext";
import { Switch } from "./Switch";

const ROL_EN_PORTAL: Record<string, string> = {
  NEGOCIO: "Responsable del negocio",
  CAJERO: "Cajero",
  OFICINA: "Responsable de oficina",
};

interface Props {
  onAbrirMenu: () => void;
}

export function Header({ onAbrirMenu }: Props) {
  const { negocio, guardar } = useNegocio();
  const { usuario } = useAuth();
  // Quién usa el portal (antes decía «Administrador» a todos, aunque fuera el dueño del local).
  const nombre = [usuario?.first_name, usuario?.last_name].filter(Boolean).join(" ") || usuario?.email || "";
  const rol = ROL_EN_PORTAL[usuario?.rol ?? ""] ?? "Portal Locatarios";

  return (
    <header className="fixed top-0 left-0 md:left-72 right-0 h-16 bg-surface-container-lowest/90 backdrop-blur-xl shadow-[0_1px_8px_rgba(0,0,0,0.03)] z-30 flex items-center justify-between px-space-md md:px-space-lg gap-space-sm">
      <div className="flex items-center gap-space-sm min-w-0">
        <button
          type="button"
          className="p-1.5 -ml-1.5 rounded-full text-on-surface-variant hover:bg-surface-container-low md:hidden shrink-0"
          onClick={onAbrirMenu}
          aria-label="Abrir menú"
        >
          <span aria-hidden="true" className="material-symbols-outlined text-[24px]">menu</span>
        </button>
        <div className="min-w-0">
          <h2 className="font-headline-sm text-headline-sm text-on-surface truncate">
            {negocio?.nombre ?? "Cargando..."}
          </h2>
          {negocio && (
            <p className="font-body-sm text-body-sm text-on-surface-variant truncate hidden sm:block">
              Paseo Aranjuez · Piso {negocio.piso} · Local {negocio.local}
            </p>
          )}
        </div>
      </div>
      {negocio && (
        <div className="flex items-center gap-space-sm md:gap-space-lg shrink-0">
          <div
            className="flex items-center gap-space-sm bg-surface-container-low px-space-sm md:px-space-md py-1.5 rounded-full"
            title={negocio.activo ? "Recibiendo pedidos para recojo en tienda" : "No visible para nuevos pedidos"}
          >
            <span className="font-label-sm text-label-sm text-on-surface font-semibold hidden sm:inline">
              Recepción {negocio.activo ? "activa" : "pausada"}
            </span>
            <Switch
              checked={negocio.activo}
              onChange={(activo) => guardar({ activo })}
              label="Recepción activa"
            />
          </div>
          <div className="hidden md:flex items-center gap-space-sm pl-space-sm">
            <div aria-hidden="true" className="w-8 h-8 rounded-full bg-primary-fixed text-on-primary-fixed-variant flex items-center justify-center font-headline-sm text-headline-sm ring-2 ring-surface-container-high">
              {(nombre || negocio.nombre).charAt(0).toUpperCase()}
            </div>
            <div className="flex min-w-0 max-w-[14rem] flex-col text-left">
              <span className="truncate font-label-md text-label-md text-on-surface font-bold">{nombre || negocio.nombre}</span>
              <span className="font-badge-code text-badge-code text-on-surface-variant">{rol}</span>
            </div>
          </div>
        </div>
      )}
    </header>
  );
}
