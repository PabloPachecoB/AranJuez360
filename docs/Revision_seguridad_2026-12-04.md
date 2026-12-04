# Revisión de seguridad y mejoras — Paseo Aranjuez 360

**Fecha:** 2026-12-04
**Rama revisada:** `integracion-equipo`
**Alcance de esta pasada:** backend Django (API v1), frontend web, app móvil, configuración y dependencias.
**Método:** lectura de código módulo por módulo + corrida completa del e2e (28/28 en verde, 2026-12-04).

> Nota de honestidad: esta primera pasada profundizó en **configuración, `usuarios` (auth), `empresas` y `fidelizacion`**, que son los módulos más sensibles. `pedidos`, `oficinas`, `entretenimiento`, `reportes` y `agente` se revisaron en superficie (permisos declarados); quedan marcados como **pendientes de revisión a fondo** al final.

---

## Semáforo general

| Área | Estado |
|---|---|
| Autenticación (login + 2FA por correo) | 🟢 Muy sólida |
| Integridad de puntos/monedas (doble gasto, IDOR) | 🟢 Muy sólida |
| Aislamiento entre empresas (multi-tenant) | 🟢 Correcto |
| Gestión de sesión JWT (revocación/logout) | 🟡 Falta revocación |
| Cabeceras y endurecimiento HTTPS en producción | 🟡 Incompleto |
| Superusuario de demo con contraseña pública | 🔴 Riesgo en producción |
| Almacenamiento de token en web | 🟡 `localStorage` (riesgo XSS) |
| Subida de imágenes (tamaño/tipo) | 🟡 Sin límites |
| Dependencias (Django 4.2.10) | 🟡 Desactualizada |
| Módulo `agente` (Jarvis/LangGraph/OpenAI) | ⚪ Sin revisar |

---

## 1. Configuración (`paseo_erp/settings.py`)

**Bien:**
- 12-factor con `django-environ`; `DEBUG` por defecto `False`; `ALLOWED_HOSTS` desde entorno.
- En producción (`USAR_HTTPS`): `SECURE_PROXY_SSL_HEADER`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` activados.
- `CORS_ALLOW_ALL_ORIGINS` solo en `DEBUG`; en producción lista blanca.
- Validadores de contraseña completos (incluye uno propio, `LetrasYNumerosValidator`).

**Mejoras:**
- 🟡 **Faltan cabeceras de endurecimiento en producción:** `SECURE_HSTS_SECONDS` (+ `INCLUDE_SUBDOMAINS`/`PRELOAD`), `SECURE_SSL_REDIRECT`, `SECURE_CONTENT_TYPE_NOSNIFF`. Hoy no se fuerza HSTS ni no-sniff.
- 🟡 **`SECRET_KEY` con default `"dev-insecure-change-me"`** y sin guardia que impida arrancar en producción con el valor por defecto. Sugerencia: si `not DEBUG and SECRET_KEY == default` → abortar.
- 🟡 **Throttling solo en `auth`.** No hay `DEFAULT_THROTTLE_CLASSES` globales (Anon/User). Los endpoints públicos del directorio (`EmpresaPublicaViewSet`, etc.) no tienen límite de tasa → posible abuso/scraping.
- 🟢 Correos: el código 2FA nunca se imprime salvo en `DEBUG` o cuentas demo con `CODIGOS_DEMO_EN_LOG`.

## 2. `usuarios` — Autenticación 🟢

**Bien (diseño ejemplar):**
- **2FA obligatorio:** login = correo+contraseña → código de 6 dígitos al correo → recién ahí se entregan tokens.
- **Sin enumeración de usuarios:** "Correo o contraseña incorrectos" genérico.
- **Códigos:** solo se guarda el **HMAC** (SHA-256 con `SECRET_KEY`), nunca el código en claro; comparación con `hmac.compare_digest` (timing-safe); **vencen** a los 10 min; **5 intentos** máximo; **cooldown de 60 s** para reenviar; reenviar invalida los anteriores.
- `throttle_scope = "auth"` en registro/login/verificar/reenviar.
- No se puede autodesactivar la propia cuenta de admin.

**Mejoras:**
- 🟡 **Sin revocación de sesión (ver §Transversal JWT).**
- 🟢 `crear_admin` pide contraseña por `getpass` y la valida — correcto.

## 3. `empresas` — Multi-tenant 🟢

**Bien:**
- Aislamiento por tenant correcto: `_DeMiEmpresaViewSet.get_queryset()` filtra por `empresa=request.user.empresa` y `perform_create` **fuerza** la empresa. Un negocio no puede leer/editar/borrar objetos de otro (devuelve 404).
- **Sin mass-assignment:** `ProductoSerializer`/`OfertaSerializer` no exponen `empresa`; `OfertaSerializer` valida que el producto sea de la propia empresa; `EmpresaPerfilSerializer` marca `nombre`, `tipo`, `email_contacto` como `read_only`.
- Autorregistro de empresas **apagado** por defecto (`PERMITIR_AUTORREGISTRO_EMPRESAS=False`); alta por invitación con token.

**Mejoras:**
- 🟡 **Subida de imágenes sin límites** (`FotoEmpresa.imagen`, logos, `Producto.imagen`): `ImageField` valida que sea imagen (vía Pillow) pero **no hay tope de tamaño ni de dimensiones** → DoS por archivos enormes / agotar disco. Recomendado: validador de `size` (p. ej. ≤ 5 MB) y dimensiones máximas.
- 🟡 Servir `MEDIA` desde un dominio/propósito separado o con `Content-Disposition`/`X-Content-Type-Options: nosniff` para evitar que un archivo subido se interprete como contenido activo.

## 4. `fidelizacion` — Puntos/monedas 🟢 (lo más crítico, muy bien resuelto)

**Bien:**
- **IDOR cubierto:** `_bloquear_pendiente` filtra `empresa_id=cajero.empresa_id` → una caja solo aprueba/rechaza solicitudes de **su** empresa. `_puede_validar` restringe canjes al negocio dueño del premio (o admin).
- **Sin doble acreditación / doble gasto:** `select_for_update` + verificación de estado en aprobar solicitud, canjear y usar cupón; todo en `transaction.atomic`.
- **Saldo nunca negativo:** `cobrar_monedas` valida saldo antes de descontar.
- **QR del cliente anti-replay:** `TimestampSigner` firmado con `SECRET_KEY` + salt y **vencimiento corto** (120 s) → una captura reenviada no sirve.
- **Anti-farming de visitas:** cooldown `horas_entre_visitas`; actividades con `horas_espera`.
- Límites por cliente/empresa/día en `crear_solicitud`, serializados con `select_for_update`.

**Mejoras:**
- 🟢 Nada crítico. Menor: considerar límite de tasa específico al endpoint de escaneo/solicitud (hoy depende del throttle global ausente — ver §1).

## 5. Frontend web (`web/src`)

- 🟡 **Tokens en `localStorage`** (`api/client.ts`): access **y refresh** (30 días). Si aparece cualquier XSS en el panel, el atacante roba el refresh y obtiene 30 días de acceso no revocable. Mitigación ideal: refresh en cookie `HttpOnly`+`Secure`+`SameSite`, o al menos acortar su vida y añadir revocación. React escapa por defecto (ayuda), pero el riesgo persiste.
- Pendiente: revisar usos de `dangerouslySetInnerHTML` y render de contenido de negocios (nombres/descripciones) por XSS almacenado.

## 6. App móvil (`app/`) 🟢

- **Tokens en `SecureStore`** (cifrado por el SO) en el dispositivo; `AsyncStorage` solo en web. Correcto.
- Acceso directo con huella/Face ID reutiliza el refresh desde `SecureStore` — diseño razonable.

## 7. Dependencias (`requirements.txt`)

- 🟡 **`Django==4.2.10`** (LTS pero de inicios de 2024): hay varias *security releases* 4.2.x posteriores. **Subir a la última 4.2.x.**
- Revisar con `pip-audit`/`safety` el resto (DRF 3.16, simplejwt 5.5, Pillow 11.3, cryptography 50, openai, langchain/langgraph).

## 8. 🔴 Transversal — Superusuario de demo con contraseña pública

- `empresas/management/commands/cargar_demo.py` crea `admin@paseo.bo` con **`is_superuser=True`** y contraseña **`Paseo2026!`** (literal en el repo).
- Si `cargar_demo` se ejecutó en el **VPS de producción**, existe un superusuario con contraseña conocida → acceso total al panel y al admin de Django.
- **Acción:** confirmar que en el VPS la clave de `admin@paseo.bo` ya se cambió (lo marca la memoria del proyecto) y, mejor aún, **no ejecutar `cargar_demo` en producción** o que no cree superusuarios allí.

## 9. 🟡 Transversal — Gestión de sesión JWT

- Solo existe `TokenRefreshView`. **No hay:** endpoint de logout, `ROTATE_REFRESH_TOKENS`, `BLACKLIST_AFTER_ROTATION`, ni la app `token_blacklist`.
- Consecuencia: un refresh (vida **30 días**) **no se puede revocar**. Logout en el cliente solo borra el token local; si fue robado, sigue válido.
- **Acción recomendada:** instalar `rest_framework_simplejwt.token_blacklist`, activar rotación + blacklist y exponer `/auth/logout/` que haga blacklist del refresh.

---

## Tabla priorizada de acciones

| # | Prioridad | Módulo | Acción |
|---|---|---|---|
| 1 | 🔴 Alta | Deploy | Verificar/cambiar clave de `admin@paseo.bo` en el VPS; no sembrar demo en producción |
| 2 | 🟡 Media-alta | JWT | Rotación + blacklist + endpoint de logout |
| 3 | 🟡 Media-alta | Web | Mover refresh a cookie `HttpOnly` o acortar vida + revocación |
| 4 | 🟡 Media | settings | HSTS + `SSL_REDIRECT` + `nosniff`; guardia de `SECRET_KEY` por defecto |
| 5 | 🟡 Media | settings | Throttling global (Anon/User) para endpoints públicos |
| 6 | 🟡 Media | empresas | Límite de tamaño/dimensiones en subida de imágenes |
| 7 | 🟡 Media | deps | Subir Django a última 4.2.x; correr `pip-audit` |
| 8 | ⚪ | agente | Revisión dedicada de Jarvis/LangGraph/OpenAI (prompt injection, exposición de API key, costo) |

---

# Segunda pasada (2026-12-04) — módulos restantes

Revisados a fondo `pedidos`, `oficinas`, `entretenimiento`, `reportes`, `agente` (Jarvis) y el frontend. **Resultado: la autorización es consistentemente sólida en todos los módulos.** Hallazgos:

## 10. `pedidos` (PaseoYa) 🟢 con 1 aviso
- **IDOR cubierto:** `validar_retiro`, `avanzar_estado` y `cancelar_pedido` filtran por `empresa_id` (un negocio no toca pedidos de otro); los del cliente por `cliente=request.user`.
- **Sin manipulación de precio:** `crear_pedido` recalcula el total en el servidor y lo compara con `total_esperado`; valida que los productos sean del mismo negocio activo.
- **Códigos no enumerables:** `codigo_retiro` y `pago_referencia` con `secrets.token_hex` (32–40 bits).
- 🟡 **Aviso de concepto:** `/pago-simulado/<ref>/` es una **vista pública que marca el pedido como pagado** (banco simulado de la demo). La referencia es aleatoria (no se puede enumerar) e idempotente, así que no es explotable por fuerza bruta, **pero no es un pago real**: antes de producción hay que conectar una pasarela de verdad y no dejar este endpoint como camino de pago.

## 11. `oficinas` 🟢
- Cliente ve solo sus invitaciones (`cliente=request.user`); la oficina solo las suyas (`oficina_id=empresa_id`); la validación en puerta es rol `EsPortero` (staff de confianza).

## 12. `entretenimiento` 🟢
- Los **3 endpoints `AllowAny`** (`resumen`, cartelera pública, espacios) son **solo lectura** de catálogo público, sin datos sensibles ni escritura. La lista de asistentes a un evento es `EsAdmin`.

## 13. `reportes` 🟢
- Las 16 vistas son **`EsAdmin`** (solo administración del Paseo).

## 14. `agente` / Jarvis 🟢 (hardening opcional)
- `IsAuthenticated` en todo; conversaciones y acciones **aisladas por usuario**.
- **Human-in-the-loop:** el LLM *propone* una acción (`AgentAction` PENDIENTE) y solo se ejecuta cuando el usuario toca **Confirmar** (con expiración de 15 min y chequeo de propiedad). Una inyección de prompt no puede auto-ejecutar nada.
- **Sin inyección de código:** `ejecutar` solo despacha a un **registro fijo de herramientas**; los parámetros se validan en el servidor (`preparar`) antes de guardarse en el payload.
- 🟡 **Hardening opcional:** `ACCIONES_SENSIBLES` está **vacío**, así que acciones que **gastan monedas** (canjear recompensa, cine con monedas) o crean pedidos se ejecutan al confirmar **sin reautenticación**. Aceptable por el paso humano; si se quiere más fricción, marcar esas acciones como sensibles para exigir contraseña.

## 15. Frontend 🟢
- **Sin sinks de XSS:** no hay `dangerouslySetInnerHTML`, `innerHTML` ni `eval` en `web/src` ni en la app. React escapa por defecto.

## 16. 🟡 Secretos en `backend/.env`
- El `.env` local tiene una **contraseña de aplicación de Gmail en texto plano** (y claves de ElevenLabs/Qwen/Wallet). Está **gitignored y sin trackear** (no va al repo), pero como quedó a la vista conviene **rotar la app password de Gmail** y mantener la regla de no commitearlo nunca.

---

# Arreglos aplicados en esta sesión (2026-12-04)

Validados con el e2e completo (**28/28 verde** sobre base limpia):

1. **`settings.py`** — guardia anti-`SECRET_KEY` de ejemplo en producción; `SECURE_SSL_REDIRECT` + HSTS (1 año, subdominios, preload) + `SECURE_CONTENT_TYPE_NOSNIFF`.
2. **JWT** — app `token_blacklist` + `ROTATE_REFRESH_TOKENS` + `BLACKLIST_AFTER_ROTATION`; endpoint nuevo `POST /auth/salir/` que invalida el refresh (logout real). Migraciones aplicadas.
3. **Clientes** — web (`client.ts`) y app (`apiClient.js`) ahora guardan el **refresh rotado** (si no, la sesión se caería a los 60 min).
4. **`cargar_demo`** — ya no siembra el superadmin con contraseña pública en producción sin `--forzar`, y avisa que hay que cambiar la clave.

## Sigue pendiente (no-código / operativo)
- **VPS:** cambiar la clave de `admin@paseo.bo` si la demo corrió allí (`python manage.py crear_admin admin@paseo.bo`).
- **Rotar** la app password de Gmail expuesta en `.env`.
- **Throttling global** (Anon/User) y **límite de tamaño en subida de imágenes** (de la 1ª pasada) — aún sin implementar.
- **Pasarela de pago real** que reemplace `/pago-simulado/`.
- **Subir Django** a la última 4.2.x + `pip-audit`.

---

# Wallet (Google Wallet / Sorteo) a escala 10k–100k

**Estado:** `wallet_google.py` + `wallet_banner.py` son una **librería probada pero NO cableada** al flujo (ningún endpoint/señal la llama; solo el comando de prueba). No hay bug activo en el request path; lo relevante es el diseño antes de integrarla.

## Qué tener en cuenta
1. 🔴 **No actualizar el pase dentro del request de puntos.** Cada update = 2 llamadas a Google (GET+PUT, 20s c/u). Acoplar eso a `aprobar_solicitud`/`escanear` mete latencia en caja y un punto de falla externo. → **Cola asíncrona / outbox** (no existe ninguna cola en el proyecto aún): acreditar puntos ya, actualizar el pase aparte con reintentos.
2. 🔴 **Banner-imagen por compra no escala.** `generar_banner` crea un PNG por cliente y por compra; a 100k = CPU + almacenamiento + hosting HTTPS + el **cache agresivo del heroImage de Google** (no refresca sin cambiar la URL). → Preferir los campos nativos (`loyaltyPoints`, `textModulesData`) que se actualizan por API sin imágenes.
3. 🟡 **Cuotas/rate-limit de Google.** → *(aplicado)* reintentos con backoff y `Retry-After` en `_guardar`; falta pedir ampliación de cuota y limitar concurrencia.
4. 🟡 **Token OAuth:** reusar `ClienteWallet`/cachear el token entre tareas (hoy se cachea por instancia).
5. 🟡 **Concurrencia por pase:** serializar por `codigo` en la cola o usar PATCH parcial en vez de PUT completo.
6. 🟡 **Sorteo:** conteo de participaciones y elección del ganador con consultas **indexadas y auditables**.
7. 🟢 **Privacidad:** el pase solo lleva código opaco + montos + primer nombre. Mantener.

## Aplicado en esta sesión
- **Reintentos + backoff + `Retry-After`** en `ClienteWallet._guardar`/`_cabeceras` (`wallet_google.py`). Validado con **18/18 tests** (2 nuevos: reintento ante 429 y agotamiento ante 5xx).

## IMPORTANTE — dónde vive el Wallet realmente
El Wallet **cableado y probado por Alan** está en una **app aparte `backend/sorteo/`**, presente solo en las ramas **`origin/issues-paseo-aranjuez` (#41)**, **`origin/wallet-registro-cuenta`** y **`origin/feature/fidelizacion-frontend`** — **NO en `integracion-equipo`, `main` ni `master`**. Reutiliza `fidelizacion/wallet_google.py`. La revisión de seguridad principal de este documento es sobre `integracion-equipo`; la app `sorteo` se revisó directamente en la rama de Alan.

### `sorteo` — hallazgos (rama `issues-paseo-aranjuez`)
**🟢 Seguridad de nivel producción:**
- Auth del titular con `version_sesion` (revocación de sesiones) y token sin rol (inútil en paneles).
- Códigos con HMAC+sal propia; `pase_id` estable; alfabeto sin ambiguos.
- Límite diario de envíos + intentos de verificación + candado por contacto (`pg_advisory_xact_lock`, parametrizado).
- Rate-limit por IP leída solo del proxy de confianza (anti-spoof), IP hasheada; resolver con throttle + auditoría.
- Correo con fallo controlado (503, reintentable) — mejor que el login principal.
- Buenos índices, auditoría (`EventoAuditoria`) y limpieza/retención. No actualiza el pase por compra ni usa banner-imagen.

**🟡 Escala 100k:**
1. Throttle sobre **caché de archivos** (`sorteo_throttle`) → migrar a **Redis/Memcached**.
2. Correo y publicación del pase **síncronos** (acciones del usuario, OK hoy; cola si crece).
3. `ClienteWallet` se crea por llamada → re-pide token; cachearlo.
4. SMS sin proveedor real aún (`consola`/`ninguno`).
5. El fix de reintentos de `wallet_google.py` beneficia a esta app al integrarse.

**🟡 Integración:** ~~la app `sorteo` + el cableado **no están mergeados**~~ → **MERGEADO** el 2026-12-04 (merge `02cc876`, rama `issues-paseo-aranjuez` #41). Verificado: `check` limpio, sin migraciones pendientes, **466 tests + 28 e2e en verde**, aislamiento por usuario/empresa/titular probado por nombre.

---

## Auditoría de dependencias (fuentes de diciembre 2026)

Barrido de código: **cero patrones peligrosos** (`eval/exec/pickle/subprocess/os.system/shell=True/yaml.load/mark_safe`). Superficie real = **subida de imágenes de usuario** (`ImageField` en empresas/entretenimiento/fidelizacion), que Django valida **con Pillow** → los CVE de Pillow pegan ahí. No hay límite explícito de tamaño/dimensión de subida.

| Paquete | Instalado | Estado | Acción recomendada | Prioridad |
|---|---|---|---|---|
| **Django** | 4.2.10 | 🔴 4.2 LTS **EOL 7-abr-2026** (último 4.2.30); además ~20 parches atrás | Migrar a **5.2 LTS** (soporte ~abr-2028). CVE recientes 4.2.x: CVE-2026-33033/33034, 3902, 4277, 4292 | **P0** |
| **Pillow** | 11.3.0 | 🔴 CVE 2026 de escritura fuera de límites (PSD/TIFF/img) | **≥12.3.0** (clave: procesa imágenes subidas por usuarios) + validar tamaño/dimensión | **P1** |
| **djangorestframework** | 3.16.0 | 🟠 3 advisories alta sev. 22-oct-2026 (JSONParser, TokenProxy.delete, Accept) | **≥3.18.3** (atado a la versión de Django) | **P1** |
| **requests** | 2.32.3 | 🟠 CVE-2024-47081 (fuga de credenciales .netrc) | **≥2.32.4**; además `trust_env=False` en la sesión del Wallet | **P2** |
| **PyJWT** | 2.9.0 | 🟡 posible CVE-2026-114134 (verificar) | Verificar y bumpear a la última 2.x | **P2** |
| **simplejwt** | 5.5.0 | 🟡 última 5.5.1 (sin CVE propia) | Bump menor | **P3** |
| **urllib3** | 2.8.0 | 🟢 2.8.0 ya trae los fixes de CVE-2026-97687/97689 | Ninguna urgente | — |
| **gunicorn** | 23.0.0 | 🟢 cubre smuggling (CVE-2024-1135/6827) | Opcional subir a 25.x | — |

**Orden sugerido:** P2 (requests, fácil) → P1 (Pillow + validador de subida; DRF) → P0 (Django 5.2, migración mayor con pruebas). Las versiones exactas conviene confirmarlas en PyPI/GHSA antes de fijar.

Fuentes: Django EOL y releases (djangoproject.com weblog feb/mar/abr 2026, 4.2.30 release notes); requests CVE-2024-47081 (NVD, osv.dev); Pillow CVE-2026-59197/54059/25990 (OX Security, Red Hat Bugzilla, Fedora); DRF advisories 22-oct-2026 (advisories.gitlab.com, Corgea); urllib3/gunicorn (Snyk, Debian tracker). Versiones confirmadas contra PyPI el 2026-12-04.

### Aplicado — Grupo 1 (bumps seguros + validador), 2026-12-04
- **Dependencias:** Pillow 11.3.0→**13.0.0**, requests 2.32.3→**2.34.2**, cryptography 50.0.2→**51.0.1**, PyJWT 2.9.0→**2.15.1** (ahora pineado), simplejwt 5.5.0→**5.5.1**. urllib3 ya estaba al día (2.8.0).
- **Wallet:** `trust_env=False` en la sesión de `ClienteWallet` (mitiga CVE-2024-47081).
- **Subida de imágenes:** `paseo_erp/validadores.py` (`validar_imagen_subida`: ≤5 MB, ≤6000×6000 px, ajustable por settings) aplicado a los 8 `ImageField` de empresas/entretenimiento/fidelizacion (+3 migraciones) + 3 tests unitarios del validador.
- **Verificado:** suite completa **466 ✅** tras los bumps; **102 ✅** en los 3 módulos con el validador; **3 ✅** del validador.

### Pendiente — Grupo 2 (migración mayor, rama aparte)
- **Django 4.2.10 → 5.2.20** (4.2 EOL) y **DRF 3.16.0 → 3.18.3** (advisories oct-2026). Requiere pasar la guía de upgrade de Django y correr todo. gunicorn 23→27 y cryptography ya en 51 son opcionales.
