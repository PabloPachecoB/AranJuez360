// Service worker de la tarjeta instalada como app (solo /tarjeta/). No guarda datos de la cuenta ni respuestas
// de la API: siempre va a la red. Solo guarda una página «sin conexión» que muestra el QR que la tarjeta dejó
// guardado en este celular, para mostrarlo en recepción aunque no haya internet.
const CACHE = "tarjeta-v2"; // v2: ícono con el emblema del Paseo
const SIN_CONEXION = "/tarjeta/sin-conexion.html";

self.addEventListener("install", (evento) => {
  evento.waitUntil(caches.open(CACHE).then((c) => c.addAll([SIN_CONEXION, "/paseo-icono-192.png"])));
  self.skipWaiting();
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches.keys()
      .then((claves) => Promise.all(claves.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (evento) => {
  if (evento.request.mode !== "navigate") return; // API, imágenes y scripts: el navegador, como siempre
  evento.respondWith(fetch(evento.request).catch(() => caches.match(SIN_CONEXION)));
});
