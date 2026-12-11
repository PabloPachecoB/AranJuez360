# Reglas para agentes de IA — AranJuez360 (Paseo Aranjuez 360)

Este archivo lo leen los agentes de código (Claude Code, Codex, Cursor, etc.) antes de trabajar.
Es producción pensada para **~1.000.000 de personas**: la seguridad y los datos de los clientes van primero.

- Relevo de Wallet, PDF y facturas: [`docs/RELEVO_EQUIPO_2026-12-10.md`](docs/RELEVO_EQUIPO_2026-12-10.md). Leer antes de continuar estos módulos; distingue producción, PR y pendientes.
- Flujo de cliente, recepción y administración: [`docs/fidelizacion/FLUJO_COMPLETO_OPERACION.md`](docs/fidelizacion/FLUJO_COMPLETO_OPERACION.md) (permisos, pantallas y comprobaciones).
- Qué hacer: [`docs/TAREAS_AGENTES.md`](docs/TAREAS_AGENTES.md) (lista priorizada, con criterio de terminado).
- Por qué está así: [`docs/Revision_seguridad_2026-12-04.md`](docs/Revision_seguridad_2026-12-04.md).
- Reglas del negocio de la fidelización: [`docs/FIDELIZACION_EQUIPO.md`](docs/FIDELIZACION_EQUIPO.md).

## Proyecto en 30 segundos

| Carpeta | Qué es |
|---|---|
| `backend/` | Django 5.2 LTS + DRF 3.18 + JWT (simplejwt). Apps: `usuarios`, `empresas`, `pedidos`, `fidelizacion` (monedas + Google Wallet), `sorteo` (tarjeta del sorteo, sesión propia), `entretenimiento`, agente Jarvis |
| `web/` | React + Vite + TypeScript (panel y tarjeta pública en `web/src/fidelizacion/`) |
| `app/` | Expo / React Native |
| `e2e/` | Playwright (38 pruebas) |

Rama de trabajo común: **`integracion-equipo`**. Nunca push directo a `main`/`master`, nunca `--force` en ramas compartidas.
Cada tarea en su rama `feature/...` y PR hacia `integracion-equipo`. El VPS solo se actualiza con una **versión
etiquetada** (`v...`) y lo hace el responsable de despliegue: un push nunca cambia producción.
Flujo completo: [`docs/FLUJO_DE_TRABAJO.md`](docs/FLUJO_DE_TRABAJO.md).

## Reglas de seguridad (no negociables)

1. **Secretos.** Nunca subas a git, ni pegues en el chat, ni imprimas en logs: `backend/.env`, la llave JSON de
   Google Wallet (vive fuera del repo), certificados de Apple, claves de API o contraseñas. Si ves un secreto en un
   archivo, no lo repitas: avisa a una persona del equipo. Las variables nuevas van en `.env.example` **sin valor**.
2. **No debilites lo que ya protege.** No quitar ni relajar sin acuerdo del equipo:
   - rotación + lista negra de tokens JWT, cookies seguras y HSTS en producción (`paseo_erp/settings.py`);
   - límites de intentos (`ScopedRateThrottle`, `SORTEO_*_THROTTLE`, `SORTEO_ENVIOS_DIA*`);
   - IP real del visitante solo desde `SORTEO_IP_HEADER` — **nunca** leer `X-Forwarded-For`;
   - sesión de la tarjeta (`sorteo/sesion.py`) con versión revocable; códigos HMAC (`sorteo/codigos.py`);
   - `validar_imagen_subida` en **todo** `ImageField` nuevo (tamaño y dimensiones máximas).
3. **Aislamiento de datos.** Un negocio solo ve lo suyo, un cliente solo lo suyo, el titular de una tarjeta no
   resuelve códigos ajenos. Todo endpoint nuevo declara `permission_classes` explícitas y filtra el queryset por
   usuario/empresa. Agrega pruebas de 401/403 y de "otra empresa no ve esto".
4. **Datos personales.** El pase de Wallet lleva solo código opaco, puntos/montos y **primer nombre**. Nunca correo,
   celular ni en qué local compró (hay prueba `test_pase_sin_datos_de_contacto`: no la borres). Respuestas de error
   sin detalles internos.
5. **Dinero y puntos.** Siempre `Decimal` (nunca `float`). Operaciones que suman o restan saldo: `transaction.atomic`
   + `select_for_update` + idempotencia (la misma compra aprobada dos veces suma una sola vez).
6. **Google Wallet / servicios externos.** Nunca llames a Google dentro de una petición web sin plazo: usa
   `sorteo.pase.publicar_google` (ya tiene tope de 12 s). Actualizaciones masivas (p. ej. tras cada compra) van por
   cola en segundo plano, no en la petición.
7. **Dependencias.** Versiones fijadas en `backend/requirements.txt`. Antes de subir una, revisa sus CVE y notas de
   versión; no agregues paquetes sin necesidad.
8. **Migraciones.** Todo cambio de modelo con su migración. `python manage.py makemigrations --check` debe dar
   "No changes detected" antes del PR.

## Antes de abrir un PR

```sh
cd backend
python manage.py test                     # hoy: 693 pruebas OK
python manage.py makemigrations --check --dry-run
cd ../web && npm run build                # si tocaste la web
```

Si tocaste flujos de usuario, corre también `e2e/` (Playwright). La prueba "1.4 cerrar sesión" a veces falla por
tiempo: repítela antes de darla por rota.

Al describir el PR: qué cambió, qué pruebas agregaste, y cualquier riesgo de seguridad que quede abierto.
**No marques algo como terminado si no lo probaste**; si algo no se pudo probar (p. ej. un iPhone real), dilo.

## Lo que un agente NO hace

- Cambiar contraseñas, rotar claves, tocar el VPS de producción ni el `.env` de otra persona: eso lo hace una persona.
- Hacer merge a `integracion-equipo` sin revisión de una persona del equipo.
- Desactivar pruebas para que "pase" el CI.
