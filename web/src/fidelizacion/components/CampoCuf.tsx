/** El dato leído del QR se conserva y puede revisarse junto a la factura. */
export function CampoCuf({ valor, cambiar }: { valor: string; cambiar: (valor: string) => void }) {
  return <label className="flex min-w-0 flex-col gap-1.5 font-label-md text-label-md text-on-surface font-semibold">
    CUF de la factura (opcional)
    <textarea value={valor} onChange={(e) => cambiar(e.target.value.toUpperCase())} maxLength={128} rows={2}
      autoCapitalize="characters" autoComplete="off" spellCheck={false}
      className="w-full min-w-0 resize-y rounded-lg border border-outline-variant bg-surface-container-low px-3 py-2 font-mono text-body-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary" />
    <span className="font-body-sm text-body-sm font-normal text-on-surface-variant">
      Se completa al leer el QR. Si no figura en tu factura, déjalo vacío. Ayuda a detectar facturas repetidas.
    </span>
  </label>
}
