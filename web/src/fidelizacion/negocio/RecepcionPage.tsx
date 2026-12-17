// Recepción del Paseo: valida facturas en el mostrador (con el cliente delante) y revisa las que los clientes
// subieron desde su tarjeta.
import { useState } from "react";
import { BandejaFacturas } from "./BandejaFacturas";
import { EscanearPage } from "./EscanearPage";

type Pestana = "mostrador" | "bandeja";

export function RecepcionPage() {
  const [pestana, setPestana] = useState<Pestana>("mostrador");
  const [pendientes, setPendientes] = useState<number | null>(null);
  const clase = (p: Pestana) =>
    `flex-1 h-11 rounded-lg font-label-md text-label-md ${pestana === p ? "bg-primary text-on-primary" : "bg-surface-container-low text-on-surface"}`;
  return (
    <div className="flex flex-col gap-space-md">
      <div role="tablist" aria-label="Recepción" className="flex gap-2 max-w-xl w-full mx-auto">
        <button type="button" role="tab" aria-selected={pestana === "mostrador"} onClick={() => setPestana("mostrador")} className={clase("mostrador")}>
          En el mostrador
        </button>
        <button type="button" role="tab" aria-selected={pestana === "bandeja"} onClick={() => setPestana("bandeja")} className={clase("bandeja")}>
          Subidas por clientes{pendientes ? ` (${pendientes})` : ""}
        </button>
      </div>
      {/* La bandeja sigue montada (oculta) para que el número de pendientes se actualice solo. */}
      <div hidden={pestana !== "bandeja"} className="max-w-xl w-full mx-auto">
        <BandejaFacturas alCambiarTotal={setPendientes} />
      </div>
      {/* Igual que la bandeja: oculto, no desmontado, para no perder al cliente ni lo escrito al cambiar de pestaña. */}
      <div hidden={pestana !== "mostrador"}>
        <EscanearPage modo="recepcion" visible={pestana === "mostrador"} />
      </div>
    </div>
  );
}
