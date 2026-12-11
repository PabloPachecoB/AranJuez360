#!/usr/bin/env bash
# Respaldo del Paseo: base de datos + archivos subidos (fotos de facturas, logos, datos).
#
#   ~/AranJuez360/deploy/respaldar.sh            hace el respaldo en ~/respaldos
#   ~/AranJuez360/deploy/respaldar.sh --probar   además lo restaura en una base de prueba y cuenta los registros
#
# Solo borra respaldos viejos después de comprobar que el nuevo está bien: un fallo nunca deja la carpeta vacía.
# No copia secretos (.env, llave de Google Wallet, certificados de Apple): esos se guardan aparte, a mano.
set -euo pipefail
cd "$(dirname "$0")"

DESTINO="${RESPALDOS:-$HOME/respaldos}"
DIAS_BASE="${DIAS_BASE:-14}"          # cuántos días se guardan los respaldos de la base
DIAS_ARCHIVOS="${DIAS_ARCHIVOS:-7}"   # y los de las fotos (pesan más)
COMPOSE=(docker compose -f "${ARCHIVO_COMPOSE:-docker-compose.yml}")
FECHA="$(date +%F-%H%M)"

umask 077
mkdir -p "$DESTINO"
chmod 700 "$DESTINO"

registro() { echo "$(date '+%F %T') $*" | tee -a "$DESTINO/respaldo.log"; }
fallo() { registro "ERROR: $*"; rm -f "$DESTINO"/*.tmp; exit 1; }

libre_mb="$(df -Pm "$DESTINO" | awk 'NR==2 {print $4}')"
[ "$libre_mb" -ge 1024 ] || fallo "queda poco disco: ${libre_mb} MB libres. Libera espacio antes de seguir."

# 1) Base de datos
base="$DESTINO/db-$FECHA.sql.gz"
"${COMPOSE[@]}" exec -T db sh -c 'pg_dump --no-owner --no-privileges -U "$POSTGRES_USER" "$POSTGRES_DB"' \
  | gzip > "$base.tmp" || fallo "no se pudo copiar la base de datos (¿está corriendo el contenedor db?)"
gzip -t "$base.tmp" || fallo "el respaldo de la base salió dañado"
gunzip -c "$base.tmp" | tail -n 5 | grep -q "PostgreSQL database dump complete" \
  || fallo "el respaldo de la base quedó incompleto"
mv "$base.tmp" "$base"

# 2) Fotos de facturas y datos subidos
archivos="$DESTINO/archivos-$FECHA.tar.gz"
"${COMPOSE[@]}" exec -T backend tar czf - -C /app mediafiles datos > "$archivos.tmp" \
  || fallo "no se pudieron copiar las fotos (¿está corriendo el contenedor backend?)"
gzip -t "$archivos.tmp" || fallo "el respaldo de las fotos salió dañado"
mv "$archivos.tmp" "$archivos"

# 3) Recién ahora se borran los viejos
find "$DESTINO" -maxdepth 1 -name 'db-*.sql.gz' -mtime +"$DIAS_BASE" -delete
find "$DESTINO" -maxdepth 1 -name 'archivos-*.tar.gz' -mtime +"$DIAS_ARCHIVOS" -delete
registro "RESPALDO OK  base $(du -h "$base" | cut -f1), fotos $(du -h "$archivos" | cut -f1), quedan ${libre_mb} MB libres"

# 4) Prueba: restaurar en una base desechable y contar (no toca la base real)
if [ "${1:-}" = "--probar" ]; then
  prueba="respaldo-prueba-$$"
  docker run -d --rm --name "$prueba" -e POSTGRES_PASSWORD=solo-prueba postgres:16-alpine > /dev/null
  trap 'docker stop "$prueba" > /dev/null 2>&1 || true' EXIT
  for _ in $(seq 1 60); do
    docker exec "$prueba" pg_isready -h 127.0.0.1 -U postgres > /dev/null 2>&1 && break
    sleep 1
  done
  gunzip -c "$base" | docker exec -i "$prueba" psql -q -v ON_ERROR_STOP=1 -U postgres > /dev/null \
    || fallo "el respaldo NO se pudo restaurar"
  conteo="$(docker exec "$prueba" psql -tA -U postgres -c "SELECT 'cuentas ' || (SELECT count(*) FROM sorteo_cuentafidelizacion) || ', compras ' || (SELECT count(*) FROM sorteo_comprasorteo) || ', tickets ' || (SELECT count(*) FROM sorteo_ticketsorteo)")"
  registro "PRUEBA OK  el respaldo se restaura: $conteo"
fi
