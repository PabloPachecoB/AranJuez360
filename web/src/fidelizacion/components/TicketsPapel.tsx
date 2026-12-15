import type { EstadoTicketPapel, TicketPapel } from "../tipos";

const ESTADO: Record<EstadoTicketPapel, { texto: string; clase: string }> = {
  POR_CONFIRMAR: { texto: "Por confirmar", clase: "bg-surface-container-high text-on-surface-variant" },
  CONFIRMADO: { texto: "Confirmado", clase: "bg-secondary-container text-on-secondary-container" },
  RECHAZADO: { texto: "No confirmado", clase: "bg-error-container text-on-error-container" },
};

/** Los tickets de papel que el titular registró, con su estado. */
export function ListaTicketsPapel({ tickets }: { tickets: TicketPapel[] }) {
  if (tickets.length === 0) return null;
  return (
    <ul aria-label="Tus tickets de papel" className="flex flex-col gap-2">
      {tickets.map((t) => (
        <li key={t.id} className="flex flex-col gap-1 rounded-lg border border-outline-variant bg-surface-container-lowest px-3 py-2">
          <div className="flex items-center justify-between gap-3">
            <span className="font-mono font-bold text-on-surface">{t.numero ? `Papel N° ${t.numero}` : "Sin número (te ayudamos)"}</span>
            <span className={`rounded-full px-2.5 py-0.5 font-label-md text-label-md ${ESTADO[t.estado].clase}`}>
              {ESTADO[t.estado].texto}
            </span>
          </div>
          {t.estado === "RECHAZADO" && t.motivo && (
            <p className="font-body-sm text-body-sm text-on-surface-variant">Motivo: {t.motivo}</p>
          )}
        </li>
      ))}
    </ul>
  );
}
