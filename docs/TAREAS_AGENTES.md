# Tareas pendientes — para el equipo y sus agentes de IA

**Relevo 2026-12-10:** para Wallet, compras, tickets y PDF, consultar primero
[`RELEVO_EQUIPO_2026-12-10.md`](RELEVO_EQUIPO_2026-12-10.md). El estado del 5 de diciembre
que sigue es histórico: sus recuentos de pruebas y afirmaciones sobre Apple Wallet o compras
no describen por sí solos el código actual. No repetir tareas sin revisar el código y los PR.

Actualizado: 2026-12-05 (revisión antes de subir a la nube). Base: rama `feature/apple-wallet`.

**Revisión 2026-12-05:** `check --deploy` sin avisos; pip-audit y npm audit (web, e2e) sin vulnerabilidades tras
subir `langgraph-checkpoint-sqlite` 3.1.3, `python-dotenv` 1.2.4 y `react-router-dom` 7.18.7. Login/registro
ahora usan el límite compartido entre workers con la IP de `SORTEO_IP_HEADER` (antes DRF leía `X-Forwarded-For`);
Jarvis tiene límite por usuario (minuto y día); `createsuperuser` crea rol ADMIN; llaves del Wallet montadas desde
`deploy/secretos/`. La app Expo (`app/`) tiene avisos de npm en herramientas de compilación de Expo 57 → tarea T10.
Antes de empezar, el agente debe leer [`AGENTS.md`](../AGENTS.md) (reglas de seguridad) y la sección de su tarea.

Cómo usar este archivo con tu agente:

> «Lee `AGENTS.md` y `docs/TAREAS_AGENTES.md`. Haz la tarea **T2** en una rama `feature/...`, con pruebas,
> y no la des por terminada hasta cumplir su criterio de terminado.»

Cuando termines una tarea, marca `[x]`, agrega la rama/PR y actualiza este archivo en el mismo PR.

## Estado verificado hoy

- 477 pruebas del backend OK; 28 e2e OK (antes de los últimos arreglos del Wallet).
- Django 5.2.20 LTS, DRF 3.18.3 y dependencias sin CVE conocidos a diciembre 2026.
- Google Wallet (Android): implementado, con tope de tiempo y clase publicada una vez.
- **Apple Wallet (iOS): no existe** (`AppleWalletView` responde 501).
- **Puntos: siempre 0** — `sorteo/services.py` → `total_aprobado()` devuelve `Decimal("0")` porque no existe el
  registro de compras (entrega 2). Todas las tarjetas, web y Wallet, muestran 0 puntos y "0 compras" pendientes.

---

## P0 — Solo personas (un agente NO hace esto)

| | Tarea | Por qué |
|---|---|---|
| [ ] H1 | Revocar la contraseña de aplicación de Gmail expuesta y crear una nueva en el `.env` del servidor | Quedó expuesta durante las pruebas |
| [ ] H2 | Cambiar la contraseña del superadmin del VPS | La actual es una clave de demo conocida |
| [ ] H3 | En el `.env` de producción, `EMAIL_BACKEND` debe ser SMTP real (no consola) | En local se puso consola porque el firewall bloquea SMTP |
| [ ] H4 | Publicar el logo del pase en una URL **https** pública, cuadrado 660×660 PNG, y ponerlo en `GOOGLE_WALLET_LOGO_URL` | Sin logo, "Agregar a Google Wallet" responde 503 |
| [ ] H5 | Cada integrante, tras `git pull`: `pip install -r backend/requirements.txt` y `python backend/manage.py migrate` | Django 5.2 y 3 migraciones nuevas |
| [ ] H6 | Cuenta de Apple Developer + Pass Type ID + certificado del pase (responsable: Pablo) | Bloquea T3 |

---

## P1 — Funcionalidad que falta para lanzar

### [x] T1 — Registro y aprobación de compras (entrega 2)

**Hecho (2026-12-06):** `CompraSorteo` (migración 0004) y reglas en `backend/sorteo/compras.py`.
API: `POST/GET /api/v1/sorteo/negocio/compras/` (caja de un local activo, no oficinas), `POST compras/<id>/devolver/`
(su local o el admin; motivo obligatorio; no en sorteos cerrados) y `GET compras/<id>/foto/` (foto en carpeta privada
`SORTEO_COMPROBANTES_DIR`, nunca en `/media`). Solo suma con el sorteo **en curso** y hoy entre `inicio` y `cierre`
(en pausa o fuera de fechas: 409 con mensaje para la caja). Idempotencia por `clave` (UUID de la caja) y comprobante
único por local (restricción en la base). Tras aprobar o devolver, el pase queda PENDIENTE para `sincronizar_pases`.
Pruebas: `sorteo/tests/test_compras.py` (21) y e2e `e2e/tests/compras-sorteo.spec.ts`.
**Falta:** `pendientes` sigue en 0 (la caja aprueba al registrar, no hay compras «por revisar»), OCR del ticket y
alertas de montos/frecuencia (entrega 3).

Responsable: backend de fidelización. Rama: `feature/fidelizacion-backend`.
Contrato y reglas: [`FIDELIZACION_EQUIPO.md`](FIDELIZACION_EQUIPO.md) (fila "2. Compra en el negocio").

- Modelo de compra en la app `sorteo` (cuenta, campaña, empresa, monto `Decimal`, comprobante, foto, estado,
  quién aprobó, cuándo). Foto con `validar_imagen_subida` y acceso protegido (no URL pública adivinable).
- El negocio escanea el QR → `ResolverView` (ya existe) → registra la compra → la aprueba. Solo puede aprobar compras
  **de su propia empresa**.
- `total_aprobado()` suma compras aprobadas menos devoluciones; `calcular_progreso(..., pendientes=N)` recibe las
  pendientes reales (hoy siempre 0).
- **Cada compra queda ligada a su campaña** (la activa al registrarla) y `total_aprobado(cuenta, campania)` filtra
  por esa campaña. Así, al lanzar el sorteo siguiente (p. ej. Bs 500 = 1 punto) todos empiezan en 0 y el sobrante no
  pasa de un sorteo a otro; las compras viejas quedan para la auditoría. Sin campaña activa no se registran compras:
  **en pausa no suman** y solo cuentan las de fecha entre `inicio` y `cierre` (el panel de Campañas ya se lo promete
  al admin y al cliente).
- Idempotencia: la misma compra (mismo comprobante + empresa) no se cuenta dos veces, ni con dos clics simultáneos
  (`transaction.atomic` + `select_for_update` o restricción única).
- Tras aprobar, actualizar el pase **fuera de la petición**: marcar el pase de la cuenta como `PENDIENTE` y dejar que
  lo publique el trabajador `sincronizar_pases` (ver T4); si falla, el pase queda en `ERROR` y se reintenta — la
  compra no se pierde.
- Auditoría: cada aprobación/rechazo/devolución crea un `EventoAuditoria`.

**Terminado cuando:** Bs 150 + Bs 80 aprobados dan 1 punto, 1 participación y Bs 30 de sobrante (prueba automática);
existen pruebas de: otra empresa recibe 403, compra duplicada concurrente cuenta una vez, devolución resta, y el pase
recibe el estado nuevo.

### [x] T2 — Web del negocio: escanear y aprobar compras

**Hecho (2026-12-06):** `/fidelizacion/escanear` (`EscanearPage.tsx`) usa la API real (`negocio/api.ts`); se borró
`datosSimulados.ts`. Muestra los puntos del cliente tras aprobar, el historial del local y permite devolver con motivo.
El pase de Wallet ya no se «reintenta» desde la caja: se actualiza solo en segundo plano.

Rama: `feature/fidelizacion-frontend`. Depende del contrato de T1 (pueden avanzar en paralelo con datos simulados,
como `web/src/fidelizacion/simulacion.ts`).

- Escáner de QR + código manual, formulario (comprobante, monto, foto), resumen y botón aprobar/rechazar, historial
  del local.
- Mensajes de error sin detalles internos; el negocio nunca ve correo ni celular completos del cliente.

**Terminado cuando:** e2e de Playwright cubre escanear → registrar → aprobar → el cliente ve el punto en su tarjeta.

### [ ] T3 — Apple Wallet (iOS)

Responsable: Pablo. Rama: `feature/apple-wallet`.

**Fase 1 — hecha (sin probar en iPhone real):** `fidelizacion/wallet_apple.py` genera y firma el `.pkpass`
(firma verificada con OpenSSL); `POST mi-tarjeta/apple-wallet/` prepara el pase y da un enlace firmado de 5 min;
`GET pase-apple/<token>/` lo descarga; botón "Agregar a Apple Wallet" en la web. Sin variables `APPLE_WALLET_*`
el botón sigue en "pronto" (501).

**Fase 2 — hecha (sin probar en iPhone real):** servicio de PassKit en `sorteo/apple_servicio.py`
(`/api/v1/sorteo/apple/v1/...`: registrar/olvidar dispositivo, pases cambiados, pase nuevo con 304, log) y avisos
push por APNs con HTTP/2 (`ClienteAPNs`, httpx + h2). `pase.notificar_cambio_apple(cuenta)` marca el pase y avisa;
ya se llama al revocar el código. **T1 debe llamarla al aprobar o devolver una compra** (idealmente desde la cola, T4).

**Falta:** certificado real (bloqueado por H6), `APPLE_WALLET_WEB_SERVICE_URL=https://<dominio>/api/v1/sorteo/apple`
con dominio propio, y prueba en iPhone (guardar, revocar el código y ver que el QR cambia solo).

- Generar `.pkpass` firmado (pass.json + imágenes + manifest + firma PKCS#7 con el certificado del Pass Type ID).
  Mismo contenido que el de Google: código opaco en QR, puntos, participaciones, cuánto falta, fecha del sorteo,
  **solo primer nombre**, sin contacto.
- Servicio web de PassKit para actualizar el pase (registrar dispositivo, lista de pases actualizados, último pase,
  log) con `authenticationToken` por pase, y push por APNs cuando cambian los puntos.
- Certificados y llaves **fuera del repo**, ruta por variable de entorno (mismo patrón que `GOOGLE_WALLET_KEY_PATH`).
- `estado_pases()` deja de devolver `apple: "NO_DISPONIBLE"`; habilitar el botón web.

**Terminado cuando:** un iPhone real guarda el pase, el QR se escanea en caja, y al aprobar una compra el pase se
actualiza solo. Pruebas automáticas del contenido del pase y de que no lleva datos de contacto.

### [ ] T11 — Panel de administración: módulo «Fidelización» completo

Responsable: frontend admin + backend de fidelización. El menú ya está ordenado en
`web/src/admin/components/AdminSidebar.tsx` (grupo «Fidelización»; las opciones en gris esperan su pantalla).

**Participantes y ranking — hecho (2026-12-06), con API real:** `/fidelizacion` sobre `/api/v1/sorteo/admin/participantes/`
(solo `EsAdmin`; reglas en `backend/sorteo/ranking.py`). Ranking por campaña: más puntos primero; empate en puntos →
quien compró más; mismo monto → quien llegó primero. El primero es el **ganador** cuando el sorteo está cerrado (con
0 puntos nadie gana). Búsqueda con el puesto real, ficha con todas sus compras y foto del ticket (bajada con sesión).
La tabla se actualiza sola cada 10 s (y al volver a la pestaña). La ficha descarga el historial en PDF
(`sorteo/historial_pdf.py`, reportlab): día, hora, local, quién la registró y la foto de cada ticket a página completa
sin recomprimir; cada descarga queda auditada (`HISTORIAL_PDF`). La caja achica fotos de más de 5 MB a 3500 px y rechaza
fotos chicas (< 1000 px) que no se leerían.
Pruebas: `sorteo/tests/test_ranking.py` y el paso del admin en `e2e/tests/compras-sorteo.spec.ts`.
**Campañas — hecho (2026-12-06), con API real:** `/fidelizacion/campanias` (`CampaniasPage.tsx`) sobre
`/api/v1/sorteo/admin/campanias/` (solo `EsAdmin`). Reglas en `backend/sorteo/campanias.py`, las mismas para el admin
de Django: borrador editable → lanzar (pide cierre y fecha del sorteo; solo un sorteo en curso) → pausar/reanudar →
extender fechas (solo alargar, con motivo) → cerrar (con motivo si es antes de tiempo; no se reabre). Al vencer el
cierre se cierra solo (trabajador `sincronizar_pases`). Cada paso queda en `EventoCampania` y actualiza los pases.
La pantalla muestra también el estado de las tarjetas Wallet (al día / en cola / con error, con «Reintentar»).
Pruebas: `sorteo/tests/test_campanias_admin.py` y e2e `e2e/tests/campanias.spec.ts`.
**Acciones del admin y Pases Wallet — hecho (2026-12-07):** en la ficha, «Tarjeta del sorteo» muestra el estado
(activa/bloqueada), los pases de Google y Apple y el historial de auditoría; bloquear/desbloquear
(`POST /api/v1/sorteo/admin/cuentas/<id>/bloqueo/`, `services.cambiar_bloqueo`) y revocar código, siempre con motivo.
En el comprobante, «Devolver compra» con motivo (mismo servicio que la caja). Pantalla `/fidelizacion/pases`
(`sorteo/pases_admin.py`): resumen por Wallet, filtros, búsqueda y reintentar uno o todos los pases con error (solo
vuelven a la cola; no se llama a Google en la petición). Índice `sorteo_pase_estado_idx` para el trabajador y los
filtros; `resumen_pases` ahora cuenta en la base. Pruebas: `test_bloqueo_panel.py`, `test_pases_admin.py`,
e2e `compras-sorteo.spec.ts` (bloquear/desbloquear) y `pases-wallet.spec.ts`.
**Exportar a CSV — hecho (2026-12-07):** «Ranking (CSV)» y «Compras (CSV)» en Participantes y ranking (`sorteo/exportar.py`, `GET /api/v1/sorteo/admin/exportar/{ranking,compras}/`). Contactos enmascarados, formato Excel en español (`;`, coma decimal, BOM), celdas con fórmulas neutralizadas, en partes (sirve con millones de filas) y cada descarga auditada en la campaña. Pruebas: `test_exportar.py` (6) y paso en `compras-sorteo.spec.ts`.
**Falta:** OCR del ticket.
Reglas: [`FIDELIZACION_EQUIPO.md`](FIDELIZACION_EQUIPO.md), sección «Admin del Paseo: participantes, ranking y
comprobantes».

Administración del Paseo es quien revisa **todo**: compras, comprobantes, clientes, campañas y pases. El negocio
aprueba lo suyo en caja (T2); el admin supervisa, audita y resuelve excepciones y devoluciones. Hoy esto solo se
puede ver en el admin técnico de Django (`/admin/sorteo/`), que no es para el personal.

Menú (grupo «Fidelización», en este orden):

| Opción | Ruta | Qué muestra / hace |
|---|---|---|
| Participantes y ranking | `/fidelizacion` (hecho: ranking, ganador, ficha y foto; faltan bloquear/revocar) | Arriba, resumen de la campaña (días para el sorteo, participantes, compras aprobadas/pendientes/rechazadas, Bs aprobados, top locales). Ranking por compras aprobadas **netas de devoluciones**. Ficha `/fidelizacion/participantes/:id`: primer nombre + contacto enmascarado, puntos, participaciones, historial, bloquear/desbloquear, revocar código. Comprobante `.../compras/:compraId`: foto ampliable, monto, número, quién y cuándo aprobó, auditoría; anular/devolver con motivo obligatorio |
| Campañas del sorteo | `/fidelizacion/campanias` (hecho) | Ciclo completo del sorteo, historial de cambios y estado de las tarjetas Wallet; solo uno en curso |
| Pases Wallet | `/fidelizacion/pases` | Estado de cada pase (Google/Apple): emitido, pendiente, error; reintentar pases en `ERROR` (usa la cola de T4) |
| Paseo Points | `/monedas` | Lo actual, sin cambios |

Backend:
- API admin bajo `/api/v1/sorteo/admin/...`, **solo `EsAdmin`**, paginada, con filtros en servidor y totales coherentes
  con los filtros. Pruebas 401 (sin sesión) y 403 (NEGOCIO, CAJERO, CLIENTE).
- Fotos de comprobantes en almacenamiento **privado**: se entregan por un endpoint con permiso, nunca por `/media/`
  público ni URL adivinable.
- Toda acción del admin (anular, devolver, bloquear, revocar, editar campaña, reintentar pase) crea un
  `EventoAuditoria` con el motivo y quién lo hizo; la anulación o devolución resta puntos con
  `transaction.atomic` + `select_for_update` y avisa al pase (`resincronizar_si_existe` / `notificar_cambio_apple`).
- Exportar a CSV (compras y ranking) para el día del sorteo, sin correo ni celular completos.

**Terminado cuando:** un admin ve una compra aprobada por un local con su foto de comprobante, la devuelve con motivo,
el ranking y el pase del cliente bajan sus puntos, y la auditoría lo registra; NEGOCIO/CAJERO reciben 403 en todas
las rutas admin; e2e de Playwright cubre recorrer las 5 opciones del menú.

---

## P2 — Escala para 1M de usuarios

### [ ] T4 — Cola en segundo plano para actualizar pases

**Base hecha (2026-12-06):** tabla de pendientes + trabajador. Lanzar, pausar o cerrar una campaña en el admin marca
todos los pases emitidos como `PENDIENTE` (`pase.marcar_pases_pendientes`) sin llamar a Google en la petición; el
servicio `wallet` del `docker-compose` corre `python manage.py sincronizar_pases --continuo` y los publica por lotes
(Google: se vuelve a publicar; Apple: aviso push al iPhone). Entre sorteos el pase no se borra: muestra
«Terminado»/«En pausa» con un aviso y los puntos finales; al lanzar el siguiente pasa a 0 con la regla nueva.
`--reintentar-errores` vuelve a la cola los pases en `ERROR`. Pruebas: `sorteo/tests/test_cambio_sorteo.py`.

**Falta:**
- Hoy el pase de una sola cuenta (crear la tarjeta, revocar, bloquear) aún se publica dentro de la petición (tope de
  12 s). Con compras (T1) esas actualizaciones también deben ir a la cola, y la cola debe respetar los 429 de Google
  (esperar y seguir, no marcar ERROR de inmediato).

**Terminado cuando:** aprobar una compra responde sin llamar a Google, y una prueba demuestra que el pase pendiente
se publica después y que un fallo se reintenta.

**Correcciones de sincronización (2026-12-09, `feature/wallet-sincronizacion`):**
- Subir, retirar o rechazar una factura encola los pases de esa cuenta en la misma transacción, sin llamar a Google
  ni a Apple desde esas acciones. Los reintentos idempotentes no agregan otro cambio.
- `PaseWallet.version_cambios` aumenta con cada cambio encolado. Una publicación anterior deja pendiente la versión
  nueva, también al bloquear/revocar durante la primera emisión. Se conserva la espera por límites de Google.
- APNs informa los fallos de red/429/5xx para reintentarlos con espera; un fallo permanente queda visible como ERROR.
  Los tokens muertos se eliminan aunque otro dispositivo falle.
- Pruebas de regresión en `test_envios.py`, `test_cola_google.py`, `test_cola_apple.py` y `test_wallet_apple.py`.
- Validación local: backend **759 aprobadas y 1 omitida** (concurrencia en PostgreSQL); **40/40 e2e** con base de
  pruebas nueva; `makemigrations --check --dry-run` sin cambios. No se usó Docker ni se modificó el VPS.
- Al desplegar la versión aprobada, aplicar **`sorteo.0016_pasewallet_version_cambios` antes de iniciar el código nuevo**
  (backend y trabajador de Wallet). Es un campo adicional con valor inicial 0; no modifica compras, tickets ni saldos.
  La prueba final en Android/iPhone reales sigue pendiente.

**Revisión de facturas tras el cierre (2026-12-09, mismo PR #70):** la aprobación usa la campaña original del envío,
incluido el estado `CERRADA` si se presentó dentro de sus fechas. No puede pasar al sorteo nuevo. La pausa sigue
bloqueando aprobaciones y las compras nuevas siguen exigiendo campaña activa. Detalle de reglas, bloqueos, pruebas
y alcance: [Facturas pendientes: campaña original y cierre](fidelizacion/REVISION_FACTURAS_POR_CAMPANIA.md).
Validación tras este arreglo: **769 pruebas del backend aprobadas y 1 omitida** por necesitar PostgreSQL;
**41/41 e2e aprobadas**; comprobación de migraciones sin cambios. No añade una migración nueva.

**Observación de Alan y pedido del responsable en el #70:** se añade corte definitivo y
[horarios de validación configurables por admin](fidelizacion/HORARIOS_VALIDACION.md), por ejemplo
10:00–12:00 y 14:00–23:00. El corte del día del sorteo se configura aparte; revisar su valor inicial 00:00
antes de producción. Los PDF indican sorteo el 6 de enero de 2027 a las 19:00. Wallet y la tarjeta siguen
disponibles fuera de horario. [Cupones físicos y diferencias del registro digital](fidelizacion/REFERENCIA_VIAJE_CON_SANTA.md):
conservar Bs 50 mínimo y Bs 300 por cupón; quedan por resolver edad, CI/nacimiento y equivalencia del ánfora.

Validación tras añadir horarios: **786 pruebas backend aprobadas y una omitida; 42/42 e2e aprobadas**.
Compilación web y comprobación de migraciones correctas. Incluye migración aditiva `sorteo.0017_horarios_validacion`.

### [ ] T5 — Caché compartida (Redis)

- `CACHES["sorteo_throttle"]` usa archivos en disco y `default` es memoria local: con varios servidores los límites
  de intentos no se comparten. Pasar a Redis por variable de entorno (sin romper el modo local de desarrollo).

**Terminado cuando:** con `REDIS_URL` definida se usa Redis; sin ella sigue funcionando como hoy; pruebas OK.

### [x] T6 — Publicar la clase de Wallet al desplegar

Hecha en `feature/wallet-publicar-clase` (Alan): `sorteo/management/commands/publicar_clase_wallet.py`, se corre al
arrancar el backend (`backend/Dockerfile`) y está documentado en `deploy/README.md`. No hace fallar el despliegue si
Google no responde (`--estricto` sí). 5 pruebas en `sorteo/tests/test_publicar_clase_wallet.py`; probado contra Google
real con el emisor de pruebas.

- Comando `manage.py publicar_clase_wallet` que se corre en cada deploy (hoy la publica la primera emisión de cada
  proceso). Documentarlo en `deploy/`.

### [x] T7 — Pase inactivo si la cuenta se bloquea

Rama: `feature/wallet-pase-inactivo` (Alan).

- Hoy el pase siempre se publica `state: "ACTIVE"`. Si la cuenta se bloquea o se da de baja, publicar el pase como
  `INACTIVE` para que el cliente no vea una tarjeta "válida" (el QR ya se rechaza en caja).
- Hecho: `EstadoTarjeta.activo` → `state` `ACTIVE`/`INACTIVE`; `sorteo/pase.py` lo saca del estado de la cuenta
  (`BLOQUEADA` = inactivo). Al cambiar el estado en el admin, el pase se republica al confirmar el guardado.
  No existe un estado «de baja»: hoy dar de baja = bloquear.

**Terminado cuando:** prueba: bloquear cuenta → el pase publicado tiene `state` `INACTIVE`.
Pruebas: `sorteo/tests/test_pase.py` → `PaseCuentaBloqueadaTests` (bloquear, desbloquear, admin, falla de Google).

---

## P3 — Calidad

- [ ] T8 — Estabilizar la e2e "1.4 cerrar sesión" (falla a veces por tiempo; esperar al estado, no a un timeout fijo).
- [ ] T10 — App Expo: `npm audit` marca 14 avisos (node-forge, cross-spawn, ws, zod…) dentro de las herramientas
  de Expo 57 (`@expo/cli`), no en el código que corre en el celular. Subir Expo a su último parche 57.x con
  `npx expo install --fix` y probar en Android/iOS antes de publicar en tiendas. No usar `npm audit fix --force`
  (bajaría Expo a 52).
- [x] T12 — Banner de progreso de Google Wallet (`fidelizacion/wallet_banner.py`): **hecho (2026-12-07).** El token
  firmado lleva `bs_por_punto` de la campaña («b») y la barra y los textos lo usan (acepta decimales: «Bs 110,50 /
  150,50»). Los banners ya publicados sin «b» siguen funcionando como Bs 200. Pruebas en `test_wallet_google.py`.
- [ ] T9 — Revisar mensualmente dependencias (Django, DRF, Pillow, requests, cryptography, PyJWT) contra avisos de
  seguridad y anotar el resultado en `docs/Revision_seguridad_*.md`.
