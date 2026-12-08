# Cómo trabajamos — ramas, revisiones y despliegue

Vigente desde el 2026-12-07. Aplica a todo el equipo y a los agentes de IA.

**La regla de oro:** subir código a GitHub **nunca** cambia el servidor. El VPS solo se actualiza
cuando una persona responsable decide desplegar una **versión etiquetada** (`v2026.12.07`, por ejemplo).
Así, un push a cualquier rama, incluso a `master`, no puede romper lo que usan los clientes.

## Las ramas

```text
feature/brenda-tiendas ─┐
fix/alan-login ─────────┼─► integracion-equipo ──► master ──► etiqueta v2026.12.07 ──► VPS
feature/pablo-csv ──────┘   (todo junto, probado)  (lo que está   (la versión exacta
                                                     en producción)  que se despliega)
```

| Rama | Para qué | Quién la cambia |
|---|---|---|
| `master` | Lo que está (o va a estar) en producción. Siempre estable. | Solo por PR desde `integracion-equipo` o `hotfix/...`, con revisión. |
| `integracion-equipo` | Donde se junta el trabajo de todos y se prueba. | Solo por PR desde `feature/...` o `fix/...`, con revisión. |
| `feature/<nombre>-<tema>` | Una tarea nueva. Ejemplo: `feature/brenda-beneficios`. | Su autor. |
| `fix/<nombre>-<tema>` | Arreglo de algo que ya existe. | Su autor. |
| `hotfix/<tema>` | Arreglo **urgente** de producción. Sale de `master`. | Con aviso al responsable de despliegue. |

Nadie hace push directo a `master` ni a `integracion-equipo`. Nunca `--force` en ramas compartidas.

## El día a día

1. **Empieza al día:**
   ```bash
   git checkout integracion-equipo && git pull
   git checkout -b feature/tu-nombre-tema
   ```
2. **Trabaja en commits pequeños** y súbelos a tu rama cuando quieras (`git push -u origin feature/...`):
   es tu respaldo y no afecta a nadie.
3. **Antes del PR**, trae lo último de los demás y prueba:
   ```bash
   git fetch origin && git merge origin/integracion-equipo
   cd backend && python manage.py test && python manage.py makemigrations --check --dry-run
   cd ../web && npm run build        # si tocaste la web
   ```
4. **Abre el PR hacia `integracion-equipo`** con la plantilla: qué cambió, cómo se probó, riesgos.
5. **Otra persona lo revisa y lo aprueba.** Nadie aprueba su propio PR.
6. **Al hacer merge, borra tu rama.** Una rama = una tarea; no la reutilices para otra cosa.

Ramas cortas: si una rama vive más de una semana, se vuelve difícil de juntar. Mejor varios PR pequeños.

## La base de datos (migraciones)

- Todo cambio de modelo va con su migración **en el mismo PR**.
- **Dos personas tocando la misma app** (por ejemplo `sorteo`) generan migraciones con el mismo número.
  El segundo en hacer merge debe traer lo último y regenerar la suya:
  borrar su migración nueva → `python manage.py makemigrations` → probar.
  Nunca editar una migración que ya está en `integracion-equipo` o `master`.
- Cambios seguros con datos reales: campos nuevos con `default` o `null=True`; borrar un campo en dos
  versiones (primero se deja de usar, después se borra). Detalle en `deploy/README.md`.
- Nunca editar la base de producción a mano.

## Publicar una versión (despliegue)

Lo hace **solo el responsable de despliegue** (hoy: Pablo), de madrugada (2:00–5:00), nunca en día
de sorteo ni en hora pico del Paseo.

1. PR de `integracion-equipo` a `master`, revisado, con todas las pruebas en verde (incluido `e2e/`).
2. Etiquetar la versión en `master`:
   ```bash
   git checkout master && git pull
   git tag -a v2026.12.07 -m "Qué trae esta versión"
   git push origin v2026.12.07
   ```
3. En el VPS, **respaldo primero** y después la versión etiquetada (nunca una rama):
   ```bash
   cd ~/AranJuez360/deploy
   docker compose exec db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/respaldos/antes-v2026.12.07.sql
   cd .. && git fetch --tags && git checkout v2026.12.07
   cd deploy && docker compose -f docker-compose.yml up -d --build
   ```
   Mientras se reconstruye, clientes y negocios ven «Estamos trabajando aquí» (sale sola).
4. Probar lo principal: entrar al panel, escanear una tarjeta en la caja, ver la tarjeta del cliente.
5. Avisar en el grupo: versión, qué trae y si algo cambió para los negocios.

**Si algo sale mal:** volver a la etiqueta anterior (`git checkout v2026.12.06` y `up -d --build`).
Si la base quedó mal, restaurar el respaldo de ese mismo día.

## Secretos

`deploy/.env`, las llaves de Google y Apple Wallet y cualquier contraseña: **nunca en git, nunca en el
chat ni en capturas**. Viven solo en el VPS y en el gestor de contraseñas del equipo. Si alguien ve un
secreto expuesto, avisa: se cambia, no se borra en silencio.

## La app móvil (`app/`)

Hoy vive en este mismo repositorio. Para que más adelante pueda tener su propio repositorio sin dolor:

- **La app solo habla con el backend por la API** (`/api/v1/...`). Nada de importar código del backend
  ni de la web.
- **La API no se rompe:** se pueden agregar campos y endpoints; quitar o cambiar uno que la app usa
  necesita una versión nueva (`/api/v2/`) o esperar a que todas las apps instaladas se actualicen.
  Las apps viejas siguen instaladas en celulares durante meses.
- Los PR que tocan `app/` y el backend a la vez deben decirlo en la descripción.

Cuando la app tenga equipo propio o salga a las tiendas, se separa con su historial completo:

```bash
git subtree split --prefix=app -b solo-app     # rama con solo la carpeta app/ y su historia
# nuevo repo AranJuez360-app → git push <nuevo-repo> solo-app:main
```

Después se borra `app/` de este repositorio en un PR y cada repo sigue su propio ciclo de versiones
(la app con las tiendas; el backend y la web con etiquetas `v...`).

## Configuración pendiente en GitHub (la hace el dueño del repo)

En **Settings → Branches**, proteger `master` e `integracion-equipo`:
- exigir PR con al menos **1 aprobación**;
- bloquear push directo y `--force`;
- no permitir borrar la rama.
