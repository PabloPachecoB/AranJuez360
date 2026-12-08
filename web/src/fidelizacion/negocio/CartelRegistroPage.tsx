import { QrRegistroCliente } from "./QrRegistroCliente";

/** Cartel para imprimir y pegar en el mostrador: el cliente se registra mientras espera, sin ocupar al cajero. */
export function CartelRegistroPage() {
  return (
    <div className="max-w-md mx-auto flex flex-col gap-space-lg">
      <div className="print:hidden flex flex-wrap items-center justify-between gap-2">
        <h1 className="font-headline-sm text-headline-sm text-primary">Cartel QR del sorteo</h1>
        <button type="button" onClick={() => window.print()}
          className="h-10 px-4 rounded-lg bg-primary text-on-primary font-label-md text-label-md">
          Imprimir
        </button>
      </div>
      <p className="print:hidden font-body-sm text-body-sm text-on-surface-variant">
        Pégalo en tu mostrador. Tus clientes crean su tarjeta del Sorteo Paseo con su celular y luego te muestran su QR
        al pagar.
      </p>
      <div className="cartel-sorteo rounded-2xl border-2 border-primary bg-white p-space-lg">
        <p className="mb-space-md text-center font-headline-md text-headline-md text-primary">Sorteo Paseo Aranjuez</p>
        <QrRegistroCliente tamano={300} />
      </div>
    </div>
  );
}
