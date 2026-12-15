// «Tener la tarjeta como app»: para quien no tiene Google Wallet (Huawei, iPhone, otros). Con Chrome, Edge o
// Samsung es un botón; en el iPhone y en el navegador de Huawei el navegador no deja instalar con un botón,
// así que se muestran los pasos de ese celular.
import { useState } from "react";
import { abiertaComoApp, plataforma, useInstalar, type Plataforma } from "../appInstalable";

const PASOS: Record<Plataforma, string[]> = {
  iphone: [
    "Abre esta página en Safari.",
    "Toca el botón Compartir (el cuadrado con la flecha hacia arriba).",
    "Elige «Agregar a inicio» y toca «Agregar».",
  ],
  huawei: [
    "Toca el menú del navegador (☰ o ⋮, abajo o arriba a la derecha).",
    "Elige «Añadir a» → «Pantalla de inicio» (o «Añadir a pantalla de inicio»).",
    "Si no aparece, abre esta página en Chrome o Firefox y repite.",
  ],
  samsung: ["Toca el menú ≡ (abajo a la derecha).", "Elige «Añadir página a» → «Pantalla de inicio»."],
  android: ["Toca el menú ⋮ (arriba a la derecha).", "Elige «Instalar app» o «Agregar a la pantalla principal»."],
  otro: ["Abre esta página en tu celular y agrégala a la pantalla de inicio desde el menú del navegador."],
};

export function InstalarApp() {
  const { puedeInstalar, instalar } = useInstalar();
  const [verPasos, setVerPasos] = useState(false);
  const [listo, setListo] = useState(false);
  if (abiertaComoApp()) return null;
  const pasos = PASOS[plataforma()];

  return (
    <section aria-label="Tener la tarjeta como app" className="flex flex-col gap-2 rounded-2xl border border-outline-variant bg-surface-container-lowest p-4">
      <div className="flex items-center gap-3">
        <img src="/tarjeta-icono-192.png" alt="" className="h-12 w-12 rounded-xl" />
        <div>
          <h2 className="font-label-lg text-label-lg text-on-surface">Tenla como app en tu celular</h2>
          <p className="font-body-sm text-body-sm text-on-surface-variant">
            Un ícono «Paseo 360» en tu pantalla de inicio que abre tu tarjeta. Ideal si no tienes Google Wallet (Huawei, iPhone y otros).
          </p>
        </div>
      </div>
      {listo ? (
        <p role="status" className="font-body-sm text-body-sm text-secondary">Listo: busca el ícono «Paseo 360» en tu pantalla de inicio.</p>
      ) : puedeInstalar ? (
        <button type="button" onClick={() => void instalar().then(setListo)}
          className="flex min-h-12 items-center justify-center gap-2 rounded-lg bg-primary px-4 font-label-md text-label-md text-on-primary">
          <span className="material-symbols-outlined">install_mobile</span>
          Instalar como app
        </button>
      ) : (
        <>
          <button type="button" aria-expanded={verPasos} onClick={() => setVerPasos((v) => !v)}
            className="flex min-h-12 items-center justify-center gap-2 rounded-lg border border-primary px-4 font-label-md text-label-md text-primary">
            <span className="material-symbols-outlined">add_to_home_screen</span>
            Agregar a mi pantalla de inicio
          </button>
          {verPasos && (
            <ol className="ml-5 list-decimal font-body-sm text-body-sm text-on-surface">
              {pasos.map((p) => <li key={p}>{p}</li>)}
            </ol>
          )}
        </>
      )}
    </section>
  );
}
