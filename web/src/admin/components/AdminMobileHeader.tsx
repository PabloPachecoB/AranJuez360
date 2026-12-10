import { useSidebar } from "./SidebarContext";

export function AdminMobileHeader() {
  const { abierto, alternar } = useSidebar();

  return (
    <header className="sticky top-0 z-20 flex h-16 items-center gap-space-sm border-b border-outline-variant/40 bg-surface-container-lowest px-space-md md:hidden">
      <button
        type="button"
        aria-label={abierto ? "Cerrar menú" : "Abrir menú"}
        aria-controls="admin-sidebar"
        aria-expanded={abierto}
        onClick={alternar}
        className="grid h-11 w-11 shrink-0 place-items-center rounded-lg text-on-surface-variant transition-colors hover:bg-surface-container-low hover:text-on-surface"
      >
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d={abierto ? 'm6 6 12 12M6 18 18 6' : 'M4 6h16M4 12h16M4 18h16'} stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
      </button>
      <img src="/logo-paseo-aranjuez.svg" alt="" className="h-9 w-9 shrink-0 object-contain" />
      <span className="truncate font-headline-sm text-headline-sm font-semibold text-primary">Panel administrativo</span>
    </header>
  );
}
