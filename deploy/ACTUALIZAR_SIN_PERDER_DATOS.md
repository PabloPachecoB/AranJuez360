# Cómo actualizar sin perder datos

Guía para quien instala una versión nueva en el VPS, **también con una campaña en marcha**.
Una actualización cambia el **programa**; los **datos** (clientes, tarjetas, facturas, tickets, puntos, fotos)
viven en volúmenes de Docker aparte y **no se tocan**. Los números de ticket nunca se reutilizan: después de
actualizar, el siguiente ticket sigue la cuenta de la campaña.

| Qué | Dónde vive | ¿Lo cambia una actualización? |
|---|---|---|
| Programa (código, pantallas) | contenedores | Sí, se reemplaza |
| Clientes, tarjetas, facturas, tickets | volumen `postgres` | **No** |
| Fotos de facturas, logos, datos | volúmenes `media` y `datos` | **No** |

## Reglas de oro

1. **Respaldo antes de cada actualización**, y comprobar que no está vacío.
2. **Nunca** usar estos comandos en producción (borran los datos para siempre):
   - `docker compose down -v` (la `-v` borra los volúmenes)
   - `docker volume rm …`, `docker volume prune`, `docker system prune --volumes`
   - `python manage.py flush`, `migrate sorteo zero` ni nada que diga «reset» o «zero»
3. Solo se instala una **versión etiquetada** (`v…`), nunca una rama.
4. Con la campaña en marcha: actualizar en horario de poco movimiento (temprano o de noche), nunca un sábado
   por la tarde. El corte dura uno o dos minutos.
5. Si algo no se parece a lo de esta guía: **parar y preguntar** antes de seguir.

## Paso a paso

Todo desde la carpeta del repositorio en el VPS (donde está `deploy/`).

**1. Contar lo que hay** (anota los dos números):

```bash
cd deploy
sudo docker compose -f docker-compose.yml exec -T backend python manage.py shell -c "from sorteo.models import CuentaFidelizacion as C, TicketSorteo as T; print('cuentas', C.objects.count(), 'tickets', T.objects.count())"
```

**2. Respaldo y comprobarlo:**

```bash
mkdir -p ~/respaldos
set -o pipefail
sudo docker compose -f docker-compose.yml exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > ~/respaldos/antes-de-actualizar-$(date +%F-%H%M).sql.gz && echo RESPALDO OK
ls -lh ~/respaldos | tail -3
```

Tiene que decir `RESPALDO OK` y el archivo nuevo debe pesar más que unos pocos KB. Si no, **no sigas**.

**3. (Opcional, para cambios grandes) cartel de mantenimiento:** `touch mantenimiento/ACTIVO`

**4. Bajar la versión e instalarla** (cambia `vAAAA.MM.DD` por la que te indicaron):

```bash
cd ..
git fetch --tags
git checkout vAAAA.MM.DD
git describe --tags          # debe mostrar la versión nueva
cd deploy
sudo docker compose -f docker-compose.yml up -d --build
```

Al arrancar, el backend aplica solo las migraciones nuevas: **agregan** columnas o tablas, no borran datos.

**5. Comprobar:**

```bash
sudo docker compose -f docker-compose.yml ps                      # todo "running"/"healthy"
sudo docker compose -f docker-compose.yml exec -T backend python manage.py showmigrations sorteo | tail -3   # todas con [X]
```

Repite el conteo del paso 1: **cuentas y tickets deben ser iguales o más, nunca menos.**
Desde `v2026.12.12` corre también:

```bash
sudo docker compose -f docker-compose.yml exec -T backend python manage.py verificar_tickets
```

Debe decir que no hay problemas. Después abre la web, entra al panel y a una tarjeta.

**6. Quitar el cartel** (si lo pusiste): `rm mantenimiento/ACTIVO`

## Si algo sale mal

- **La web no levanta o da error:** volver a la versión anterior, sin tocar los datos:
  `git checkout <versión anterior>` y otra vez `sudo docker compose -f docker-compose.yml up -d --build`.
  Si la versión nueva traía migraciones, avisa antes: la anterior puede no funcionar con la base nueva.
- **Faltan datos (el conteo bajó):** no hagas nada más y avisa al responsable de despliegue. Restaurar un
  respaldo reemplaza la base entera: se hace solo con una persona del equipo al lado.

Los respaldos diarios automáticos (script [`respaldar.sh`](respaldar.sh)), la copia fuera del VPS y cómo restaurar están en [`PRODUCCION.md`](PRODUCCION.md), paso 8. Antes de actualizar también puedes correr `./respaldar.sh` en lugar del comando del paso 2.
