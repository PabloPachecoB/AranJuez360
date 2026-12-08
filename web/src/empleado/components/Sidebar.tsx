import { useEffect, useRef } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useNegocio } from "../context/NegocioContext";
import { usePedidos } from "../context/PedidosContext";
import { useAuth } from "../../auth/AuthContext";

interface Enlace {
  to: string;
  etiqueta: string;
  icono: string;
}

// Agrupado por lo que el negocio viene a hacer: vender, mantener su catálogo y su local. Mismas rutas de siempre.
const GRUPOS: { titulo: string; enlaces: Enlace[] }[] = [
  {
    titulo: "Ventas",
    enlaces: [
      { to: "/negocio", etiqueta: "Resumen", icono: "monitoring" },
      { to: "/pedidos", etiqueta: "Pedidos para recoger", icono: "receipt_long" },
      // Paseo Points: compras con el QR del local y premios canjeados.
      { to: "/caja", etiqueta: "Caja", icono: "point_of_sale" },
      { to: "/fidelizacion/escanear", etiqueta: "Sorteo Paseo", icono: "qr_code_scanner" },
      { to: "/fidelizacion/cartel", etiqueta: "Cartel QR del sorteo", icono: "print" },
    ],
  },
  {
    titulo: "Catálogo",
    enlaces: [
      { to: "/productos", etiqueta: "Productos", icono: "inventory_2" },
      { to: "/ofertas", etiqueta: "Ofertas", icono: "sell" },
      { to: "/recompensas", etiqueta: "Recompensas", icono: "redeem" },
    ],
  },
  {
    titulo: "Mi local",
    enlaces: [
      { to: "/ficha", etiqueta: "Ficha pública", icono: "storefront" },
      { to: "/horarios", etiqueta: "Horarios", icono: "schedule" },
      { to: "/fotos", etiqueta: "Fotos", icono: "photo_library" },
      { to: "/mi-qr", etiqueta: "Mi QR de caja", icono: "qr_code_2" },
      { to: "/cajeros", etiqueta: "Cajeros", icono: "group" },
    ],
  },
];

interface Props {
  abierto: boolean;
  onCerrar: () => void;
}

export function Sidebar({ abierto, onCerrar }: Props) {
  const { negocio } = useNegocio();
  const { pedidos } = usePedidos();
  const { cerrarSesion } = useAuth();
  const nuevos = pedidos.filter((p) => p.estado === "RECIBIDO").length;
  const { pathname } = useLocation();
  const menu = useRef<HTMLDivElement>(null);

  // En pantallas bajas el menú se desplaza: la opción activa siempre queda a la vista.
  useEffect(() => {
    menu.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest" });
  }, [pathname, negocio]);

  const clasesAside = [
    // Menú en índigo (color base de la paleta «Cielo y lima»), como el del panel de administración.
    "fixed left-0 top-0 h-full w-72 bg-primary text-on-primary z-50 flex flex-col justify-between",
    "shadow-[0_1px_12px_rgba(0,0,0,0.03)] transform transition-transform duration-200",
    abierto ? "translate-x-0" : "-translate-x-full",
    "md:translate-x-0",
  ].join(" ");

  return (
    <>
      {abierto && (
        <div
          className="fixed inset-0 bg-on-surface/40 z-40 md:hidden"
          onClick={onCerrar}
          aria-hidden="true"
        />
      )}
      <aside className={clasesAside}>
        {/* Con muchas opciones o pantallas bajas, el menú se desplaza y el pie («Cerrar sesión») siempre queda visible. */}
        <div ref={menu} className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          <div className="px-space-lg pt-space-lg pb-space-md">
            <div className="flex items-center justify-between mb-space-sm">
              <div className="flex items-center gap-space-sm">
                <div className="h-8 w-8 rounded-lg bg-tertiary-container text-on-tertiary-container flex items-center justify-center shrink-0">
                  <span aria-hidden="true" className="material-symbols-outlined text-[18px]">storefront</span>
                </div>
                <div className="flex flex-col">
                  <span className="font-headline-sm text-headline-sm text-on-primary tracking-tight">
                    Paseo Aranjuez 360
                  </span>
                  <span className="font-badge-code text-badge-code text-on-primary/70 uppercase">
                    Portal Locatarios
                  </span>
                </div>
              </div>
              <button
                type="button"
                className="p-1.5 rounded-full text-on-primary/80 hover:bg-white/10 md:hidden"
                onClick={onCerrar}
                aria-label="Cerrar menu"
              >
                <span aria-hidden="true" className="material-symbols-outlined text-[22px]">close</span>
              </button>
            </div>
            {/* En escritorio el encabezado ya muestra local y piso; esta tarjeta solo hace falta en el celular. */}
            {negocio && (
              <div className="mt-space-sm p-space-sm bg-white/10 rounded-lg md:hidden">
                <div className="flex items-center justify-between">
                  <span className="font-label-md text-label-md text-on-primary font-semibold">
                    {negocio.nombre}
                  </span>
                  <span className="flex h-2 w-2 relative">
                    {negocio.activo && (
                      <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-secondary-fixed-dim opacity-75" />
                    )}
                    <span
                      className={
                        "relative inline-flex rounded-full h-2 w-2 " +
                        (negocio.activo ? "bg-secondary-fixed-dim" : "bg-outline-variant")
                      }
                    />
                  </span>
                </div>
                <div className="flex items-center gap-space-xs mt-1 text-on-primary/75">
                  <span aria-hidden="true" className="material-symbols-outlined text-[14px]">store</span>
                  <span className="font-body-sm text-body-sm text-on-primary/75">
                    Piso {negocio.piso} - Local {negocio.local}
                  </span>
                </div>
              </div>
            )}
          </div>
          <nav aria-label="Secciones del portal" className="flex flex-col gap-space-md px-space-md pb-space-sm">
            {GRUPOS.map((grupo) => (
              <section key={grupo.titulo} aria-label={grupo.titulo}>
                <h2 className="mb-1 px-space-md font-label-sm text-label-sm font-semibold uppercase tracking-[0.12em] text-on-primary/60">
                  {grupo.titulo}
                </h2>
                <ul className="flex flex-col gap-0.5">
                  {grupo.enlaces.map(({ to, etiqueta, icono }) => (
                    <li key={to}>
                      <NavLink
                        to={to}
                        onClick={onCerrar}
                        className={({ isActive }) =>
                          "flex min-h-10 items-center justify-between px-space-md py-1.5 rounded-lg transition-all " +
                          (isActive
                            ? "bg-white text-primary font-semibold shadow-sm"
                            : "text-on-primary/80 hover:bg-white/10 hover:text-on-primary")
                        }
                      >
                        <div className="flex items-center gap-space-sm">
                          <span aria-hidden="true" className="material-symbols-outlined text-[20px]">{icono}</span>
                          <span className="font-body-md text-body-md">{etiqueta}</span>
                        </div>
                        {to === "/pedidos" && nuevos > 0 && (
                          <span className="bg-tertiary-container text-on-tertiary-container font-label-sm text-label-sm px-2 py-0.5 rounded-full">
                            {nuevos} nuevos
                          </span>
                        )}
                      </NavLink>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </nav>
        </div>
        {/* El estado abierto/cerrado se ve y se cambia en el interruptor «Recepción» del encabezado. */}
        <div className="shrink-0 border-t border-white/10 p-space-md bg-primary flex flex-col gap-space-sm">
          <button
            type="button"
            onClick={cerrarSesion}
            className="flex items-center gap-space-xs px-space-sm py-2 rounded-lg text-on-primary/80 hover:bg-white/10 hover:text-on-primary font-label-md text-label-md font-semibold transition-colors"
          >
            <span aria-hidden="true" className="material-symbols-outlined text-[18px]">logout</span>
            Cerrar sesión
          </button>
        </div>
      </aside>
    </>
  );
}
