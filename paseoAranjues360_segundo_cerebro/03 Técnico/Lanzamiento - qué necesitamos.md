---
tags: [lanzamiento, infraestructura, tiendas, costos, pendientes]
creado: 2026-12-06
actualizado: 2026-12-06
---

# Lanzamiento — qué necesitamos (servidor, servicios, tiendas y app)

Revisión del 2026-12-06 sobre el código de la rama `integracion/sincronizar-todo` (deploy/, .env.example,
backend, web y app Expo). **No se revisó el VPS actual por dentro.** Precios aproximados: verificar el día de compra.

Estados: ⬜ pendiente · ⏳ en curso · ✅ hecho (anotar fecha y commit al marcar).

Relacionado: [[Despliegue VPS]] · [[Seguridad]] · [[Arquitectura]] · [[Sorteo Paseo (fidelización con Wallet)]] · [[Pendientes]]

---

## 1. Servidor (VPS)

Corre 5 contenedores (`deploy/docker-compose*.yml`): Caddy (https), web (React), backend (Django + gunicorn),
PostgreSQL 16 y el trabajador de Wallet (`sincronizar_pases --continuo`).

| Etapa | Clientes | Servidor | Costo aprox. |
|---|---|---|---|
| 1 · Lanzamiento | hasta ~50.000 clientes, ~200 negocios/emprendimientos, 200–500 conectados a la vez | **4 vCPU · 16 GB RAM · 200 GB NVMe** + backups (Hostinger KVM 4) | US$ 15–30/mes |
| 2 · Crecimiento | 100.000–300.000 | 8 vCPU · 32 GB (KVM 8) o separar base de datos en otro servidor | US$ 30–80/mes |
| 3 · ~1.000.000 | — | Varios servidores + balanceador, PostgreSQL administrado con réplica, Redis, almacenamiento de archivos + CDN | a cotizar |

- ⬜ Comprar/redimensionar el VPS (etapa 1).
- ⬜ Jarvis con **Qwen en la nube**, no Ollama dentro del VPS (un modelo local necesitaría GPU).

## 2. Servicios externos

| Estado | Qué | Situación hoy | Qué hace falta | Costo aprox. |
|---|---|---|---|---|
| ⬜ | **Dominio propio** | Se usa `sslip.io` (provisorio) | Obligatorio: Apple Wallet, QR impresos y la app lo necesitan | US$ 15–60/año |
| ⬜ | **Correo masivo** | Gmail con contraseña de aplicación | ⚠️ Gmail permite ~500 correos/día; cada registro y login manda código. Pasar a **Amazon SES** o **Brevo** | SES US$ 0,10 por 1.000 |
| ⬜ | **Google Wallet** | Funciona en modo de prueba | ⚠️ Pedir a Google el **acceso de publicación**: sin eso solo los usuarios de prueba guardan el pase | Gratis |
| ⬜ | **Apple Wallet** | Cuenta pagada, activación pendiente | Certificado del pase, cargarlo en el VPS, probar en iPhone real | US$ 99/año (pagado) |
| ⬜ | **Almacenamiento de archivos** (Cloudflare R2 / Backblaze B2) | Fotos de tickets en el disco del VPS | Mover fotos de tickets, logos y fotos de locales | ~US$ 0,015/GB/mes (100.000 compras ≈ 200 GB ≈ US$ 3/mes) |
| ⬜ | **Copias de seguridad fuera del VPS** | **No hay ninguna** en el despliegue | Copia diaria de la base + comprobantes, y probar restaurar | Centavos |
| ⬜ | **Monitoreo** (UptimeRobot + Sentry) | No existe | Aviso si se cae y registro de errores | Gratis |
| ⬜ | Jarvis IA (Qwen DashScope) | Configurado | Poner tope mensual de gasto | Por uso |
| ⬜ | Jarvis voz | edge-tts gratis (Fish/ElevenLabs opcionales) | Basta la gratis para lanzar | US$ 0 |
| ⬜ | WhatsApp/SMS para verificar celular | Desactivado (solo correo) | Opcional: WhatsApp Business de Meta | ~US$ 0,01–0,05 por código |
| ⬜ | **Cobro con QR bancario** (Comer) | **Simulado** | Contrato con banco o intermediario de pagos boliviano | Comisión por venta |

## 3. Cuentas de tienda (app móvil)

| Estado | Qué | Costo |
|---|---|---|
| ✅ | Apple Developer | US$ 99/año (pagado, activación pendiente) |
| ⬜ | Google Play Console — **cuenta de empresa** (D-U-N-S gratis) | US$ 25 único |
| ⬜ | Expo EAS | Gratis al inicio |
| ⬜ | Firebase + llave APNs de Apple (solo si se hacen notificaciones) | Gratis |

## 4. Equipos en el Paseo

- ⬜ Cajas: un celular o tableta con cámara por local (la cámara solo funciona con https → dominio propio).
- ⬜ Recepción con Jarvis: pantalla táctil o tableta con cámara, micrófono y parlante.
- ⬜ Carteles QR impresos por mostrador (el panel ya los genera: «Cartel QR del sorteo»).

## 5. Revisión de la app (Expo)

### Bloquea la publicación en las tiendas
- ⏳ **A1 · «Eliminar mi cuenta» — hecho en código el 2026-12-06** (commit «usuarios: eliminar mi cuenta»): app (foto de perfil → «Eliminar mi cuenta»), web pública `/eliminar-cuenta` (la URL que pide Google Play) y `POST /api/v1/auth/eliminar-cuenta/`. Solo clientes; anonimiza (pedidos y movimientos quedan sin nombre), cierra todas las sesiones, borra conversaciones de Jarvis y bloquea si hay un pedido en curso. **Falta:** probarlo en un teléfono real y que la tarjeta del sorteo también se pueda dar de baja sola (hoy por correo al Paseo). Antes: no existía. Apple lo exige si la app crea cuentas; Google Play pide además una URL para pedir el borrado. Programar: pantalla + endpoint + qué pasa con puntos y pedidos.
- ⬜ **A2 · Identificadores personales** `com.pablopacheco.paseoaranjuez360` (`app/app.json`). Cuenta de Google Play **personal y nueva** = prueba cerrada con ≥12 personas durante 14 días antes de publicar; con **cuenta de empresa** no aplica. Decidir ANTES de la primera publicación: el identificador no se cambia después.
- ⬜ **A3 · Política de privacidad publicada** que explique cámara, micrófono y Face ID/huella (rama `feature/politica-privacidad`; falta `SORTEO_TERMINOS_URL`).
- ⬜ **A4 · Dirección del backend fija al compilar** (`EXPO_PUBLIC_API_BASE`): tener el dominio https antes de compilar para tiendas.

### Simulado (no sirve para clientes reales)
- ⬜ **A5 · Billetera Paseo** (`app/services/billeteraSimulada.js`): simulación, no guarda saldos ni mueve dinero; reglas sin aprobar. Consultar con abogado: guardar saldo de clientes puede estar regulado por ASFI.
- ⬜ **A6 · Pago QR en «Comer»** (`app/components/PedidoComer.js`, `backend/pedidos/`): banco simulado y botón «Simular pago (demo)». Ocultarlo en la versión pública o pasar a «pagas en el local» hasta tener banco. Apple rechaza apps con botones de demo o pagos falsos.
- ⬜ **A7 · Notificaciones**: no existen (la campana dice «Pronto verás aquí tus avisos»).

### Pesa en el servidor
- ⬜ **A8 · «Comer» consulta pedidos cada 5 s** (`app/screens/ComerScreen.js`, `REFRESCO_MS = 5000`): 1.000 personas ≈ 200 consultas/s. Limitar a cuando hay pedido activo o usar notificaciones.
- ⬜ **A9 · Cotización del dólar** desde BCB y Binance P2P (`backend/fidelizacion/cotizaciones.py`): necesita salida a internet; cachear unos minutos.

### Para decidir
- ⬜ **A10 · Dos programas de fidelización**: la app tiene **Paseo Points** (monedas, «Mi QR de caja», recompensas); la web y la Wallet tienen el **Sorteo Paseo**. La app no muestra la tarjeta del sorteo. Decidir: conviven, se unen o la app enlaza a la tarjeta.

## 6. Cambios de código antes de abrir al público

1. ⬜ Correo: SES o Brevo (configuración + prueba).
2. ⬜ Fotos al almacenamiento de archivos (no al disco).
3. ⬜ Copias de seguridad diarias automáticas + prueba de restauración.
4. ⬜ Gunicorn: procesos según la CPU (hoy 3 fijos, `backend/Dockerfile`).
5. ⬜ Caché en Redis cuando haya más de un proceso/servidor (hoy `LocMemCache`).
6. ⬜ Monitoreo y alertas.
7. ⬜ Términos y política de privacidad publicados.
8. ⬜ Cambiar la clave del admin demo en el VPS (lo hace una persona).
9. ⏳ A1 eliminar cuenta (hecho en código; falta teléfono real) · ⬜ A6 ocultar lo simulado · A8 menos consultas en Comer.

## 7. Costo mensual estimado (etapa 1)

| | Mínimo | Holgado |
|---|---|---|
| VPS | 15 | 30 |
| Almacenamiento + copias | 1 | 5 |
| Correo | 0–5 | 15 |
| Jarvis IA | 5 | 30 |
| Dominio (prorrateado) | 2 | 5 |
| **Total** | **~US$ 25/mes** | **~US$ 85/mes** |

Aparte: Google Play US$ 25 único, equipos de cajas y recepción, comisión bancaria, asesoría legal (billetera, sorteo, datos personales).

## Lo urgente

1. Dominio propio · 2. Correo masivo · 3. Acceso de publicación de Google Wallet · 4. Copias de seguridad ·
5. Eliminar cuenta (A1) · 6. Decidir cuenta e identificador de tiendas (A2) · 7. Ocultar lo simulado (A5–A6).

## Historial de revisiones
- 2026-12-06 — A1 «Eliminar mi cuenta» hecho en código (app, web y backend; 9 pruebas de backend + 1 e2e).
- 2026-12-06 — primera revisión (servidor, servicios, tiendas y app). Escala a 1M en detalle: «modo titi» → `docs/Auditoria_escala_1M.md` (aún no creada).
