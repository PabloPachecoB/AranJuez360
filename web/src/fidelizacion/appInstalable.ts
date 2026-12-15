// La tarjeta se puede instalar como app (ícono en la pantalla de inicio, se abre sin barra del navegador).
// Sirve a quien no tiene Google Wallet: Huawei, iPhone sin Apple Wallet activado, Android viejos.
// Solo para /tarjeta/: el manifiesto y el service worker no tocan los paneles.
import { useEffect, useState } from "react";

const CLAVE_SIN_CONEXION = "paseo-tarjeta-sin-conexion";

interface EventoInstalar extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

let pendiente: EventoInstalar | null = null;
const avisar = new Set<() => void>();
let preparada = false;

/** Pone el manifiesto, registra el service worker y guarda el aviso de «instalar» de Chrome/Samsung/Edge. */
export function prepararAppTarjeta() {
  if (preparada || typeof document === "undefined") return;
  preparada = true;
  if (!document.querySelector('link[rel="manifest"]')) {
    const enlace = document.createElement("link");
    enlace.rel = "manifest";
    enlace.href = "/tarjeta.webmanifest";
    document.head.appendChild(enlace);
  }
  for (const [nombre, valor] of [["apple-mobile-web-app-capable", "yes"], ["mobile-web-app-capable", "yes"],
    ["apple-mobile-web-app-title", "Paseo 360"], ["apple-mobile-web-app-status-bar-style", "black-translucent"]]) {
    const meta = document.createElement("meta");
    meta.name = nombre;
    meta.content = valor;
    document.head.appendChild(meta);
  }
  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault(); // lo mostramos con nuestro botón, no con la barra del navegador
    pendiente = e as EventoInstalar;
    avisar.forEach((f) => f());
  });
  window.addEventListener("appinstalled", () => {
    pendiente = null;
    avisar.forEach((f) => f());
  });
  if ("serviceWorker" in navigator && window.isSecureContext) {
    navigator.serviceWorker.register("/tarjeta/sw.js", { scope: "/tarjeta/" }).catch(() => undefined);
  }
}

export function abiertaComoApp(): boolean {
  return window.matchMedia?.("(display-mode: standalone)").matches
    || (navigator as Navigator & { standalone?: boolean }).standalone === true;
}

export type Plataforma = "iphone" | "huawei" | "samsung" | "android" | "otro";

export function plataforma(ua = navigator.userAgent): Plataforma {
  if (/iPhone|iPad|iPod/i.test(ua) || (/Macintosh/i.test(ua) && navigator.maxTouchPoints > 1)) return "iphone";
  if (/HuaweiBrowser|HONOR|HUAWEI|HarmonyOS|HMSCore/i.test(ua)) return "huawei";
  if (/SamsungBrowser/i.test(ua)) return "samsung";
  if (/Android/i.test(ua)) return "android";
  return "otro";
}

/** ¿El navegador ofrece instalar con un botón (Chrome, Edge, Samsung)? */
export function useInstalar() {
  const [, refrescar] = useState(0);
  useEffect(() => {
    const f = () => refrescar((n) => n + 1);
    avisar.add(f);
    return () => {
      avisar.delete(f);
    };
  }, []);
  return {
    puedeInstalar: pendiente !== null,
    instalar: async () => {
      const e = pendiente;
      if (!e) return false;
      await e.prompt();
      const { outcome } = await e.userChoice;
      pendiente = null;
      avisar.forEach((f) => f());
      return outcome === "accepted";
    },
  };
}

/** Guarda el código y su QR para la página «sin conexión» de la app (nada más: ni nombre ni tickets). */
export function guardarTarjetaSinConexion(codigo: string, qrSvg: string) {
  try {
    localStorage.setItem(CLAVE_SIN_CONEXION, JSON.stringify({ codigo, qr: qrSvg }));
  } catch {
    // modo privado o sin espacio: la app funciona igual con internet
  }
}

export function borrarTarjetaSinConexion() {
  try {
    localStorage.removeItem(CLAVE_SIN_CONEXION);
  } catch {
    // nada que borrar
  }
}
