# Primera puesta en producción — lista paso a paso

Para la persona que instala el VPS de producción (Ubuntu 24.04; la IP la tiene el responsable de despliegue, no se escribe en el repo). Sigue el orden: cada paso dice cómo
comprobar que salió bien antes de pasar al siguiente. Los detalles de cada pieza están en [`README.md`](README.md).

> Reglas: en producción **solo se instala una versión etiquetada** (`v...`), nunca una rama.
> **Nunca** corras `cargar_demo` en producción. Ningún secreto (`.env`, llaves) se sube a Git ni se pega en el chat.

Versión a instalar: **`v2026.12.07`**.

---

## 1. Usuario y firewall (una sola vez)

```bash
ssh root@<IP_DEL_VPS>
adduser paseo && usermod -aG sudo paseo
# copia tu llave SSH al usuario nuevo y entra con él:
rsync --archive --chown=paseo:paseo ~/.ssh /home/paseo
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw enable
```

Después, en `/etc/ssh/sshd_config`: `PermitRootLogin no` y `PasswordAuthentication no`, y `systemctl restart ssh`.

**Comprobar:** desde otra terminal, `ssh paseo@<IP_DEL_VPS>` entra sin pedir contraseña. Recién entonces cierra la de root.

## 2. Docker

Instala Docker Engine y el plugin Compose con las instrucciones oficiales de Docker para Ubuntu.

Para no usar `sudo` en cada comando (y para que funcionen las tareas programadas del paso 8):

```bash
sudo usermod -aG docker paseo   # sal y vuelve a entrar por SSH para que tome efecto
```

**Comprobar:** `docker run --rm hello-world` y `docker compose version`, sin `sudo`.

## 3. Llave de solo lectura del repositorio (deploy key)

Así el VPS puede bajar el código aunque el repositorio pase a ser **privado**.

```bash
ssh-keygen -t ed25519 -C "vps-produccion-aranjuez360" -f ~/.ssh/aranjuez360_deploy -N ""
cat ~/.ssh/aranjuez360_deploy.pub
cat >> ~/.ssh/config <<'EOF'
Host github-aranjuez360
  HostName github.com
  User git
  IdentityFile ~/.ssh/aranjuez360_deploy
  IdentitiesOnly yes
EOF
```

En GitHub: **AranJuez360 → Settings → Deploy keys → Add deploy key**. Pega la línea `.pub`, nombre
«VPS producción» y **sin** marcar «Allow write access» (solo lectura).

**Comprobar:** `ssh -T github-aranjuez360` responde «Hi PabloPachecoB/AranJuez360! You've successfully authenticated».

## 4. Bajar la versión

```bash
cd ~
git clone github-aranjuez360:PabloPachecoB/AranJuez360.git
cd AranJuez360
git checkout v2026.12.07
```

**Comprobar:** `git describe --tags` muestra `v2026.12.07`.

## 5. Configuración (`deploy/.env`)

```bash
cd ~/AranJuez360/deploy
sudo docker network create proxy
cp .env.example .env && chmod 600 .env
nano .env
```

Revisa como mínimo:

| Variable | Valor |
|---|---|
| `DOMINIO` | el dominio de producción (o `<ip-con-guiones>.sslip.io` solo mientras no haya dominio) |
| `DEBUG` | `False` |
| `SECRET_KEY` | una nueva: `python3 -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `POSTGRES_PASSWORD` | una nueva y larga (no la del ejemplo) |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `CORS_ALLOWED_ORIGINS`, `WEB_PANEL_URL`, `PUBLIC_BASE_URL` | con la misma dirección de `DOMINIO` (con `https://` donde corresponda) |
| `CODIGOS_DEMO_EN_LOG` | `False` |
| `EMAIL_DEMO_REDIRIGIR` | vacío |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` / `DEFAULT_FROM_EMAIL` | la cuenta de envío; con Gmail, una **contraseña de aplicación nueva** |
| `SORTEO_IP_HEADER` | `X-Client-IP` (como viene) |

Las llaves de Google Wallet y Apple van en `deploy/secretos/` (ver «Llaves del Wallet» en el README). Sin ellas el
sistema funciona; solo no se ofrecen los botones de Wallet.

> Ojo: las invitaciones y los correos llevan la dirección de `PUBLIC_BASE_URL`. Si invitas negocios con la de
> `sslip.io` y después cambias al dominio, esos enlaces dejan de servir y hay que reenviarlos.

## 6. Levantar

```bash
sudo docker compose -f docker-compose.proxy.yml up -d
sudo docker compose -f docker-compose.yml up -d --build
```

Las migraciones de la base de datos corren solas al arrancar el backend.

**Comprobar:**
- `sudo docker compose -f docker-compose.yml ps`: todos `running` (`healthy` donde aplique).
- `curl -s https://<DOMINIO>/api/v1/salud/` responde que está bien.
- La web abre con candado (HTTPS) en el navegador.

## 7. Administrador real

```bash
sudo docker compose -f docker-compose.yml exec backend python manage.py crear_admin correo-del-admin@... --nombre "Nombre Apellido"
```

Pide la contraseña sin mostrarla. **Comprobar:** entra al panel con esa cuenta.

## 8. Respaldo diario (antes de cargar datos reales)

```bash
mkdir -p ~/respaldos
crontab -e
```

Agrega (respaldo a las 03:00, guarda 14 días; y la limpieza diaria del sorteo a las 04:00):

```cron
0 3 * * * cd ~/AranJuez360/deploy && docker compose -f docker-compose.yml exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > ~/respaldos/db-$(date +\%F).sql.gz && find ~/respaldos -name 'db-*.sql.gz' -mtime +14 -delete
0 4 * * * cd ~/AranJuez360/deploy && docker compose -f docker-compose.yml exec -T backend python manage.py limpiar_sorteo
```

Funciona sin `sudo` porque `paseo` está en el grupo `docker` (paso 2). Copia los respaldos **fuera del VPS** (por
ejemplo, con `rsync` a otra máquina o al almacenamiento de Hostinger) al menos una vez por semana.

**Comprobar:** corre la primera línea a mano y verifica que aparece `~/respaldos/db-AAAA-MM-DD.sql.gz` con tamaño > 0.

## 9. Prueba con uno mismo

1. En el panel: **Invitaciones** → invita a un correo propio como negocio.
2. Comprueba que el correo llega (revisa también spam) y que el enlace abre la dirección correcta.
3. Completa el registro del negocio de prueba y entra a su panel.
4. Si va bien, anula o desactiva ese negocio de prueba.

## 10. Abrir a los negocios

Recién ahora: el admin invita a los negocios reales desde **Invitaciones**.

## 11. Repositorio privado

Con la deploy key funcionando (paso 3), el dueño del repo lo pasa a privado en
**GitHub → Settings → General → Danger Zone → Change visibility**.

**Comprobar** desde el VPS: `cd ~/AranJuez360 && git fetch --tags` sigue funcionando.

---

## Actualizar a una versión nueva

> Guía completa, con comprobaciones y lo que nunca hay que ejecutar: [`ACTUALIZAR_SIN_PERDER_DATOS.md`](ACTUALIZAR_SIN_PERDER_DATOS.md).

Solo cuando el responsable de despliegue lo indique y con una etiqueta nueva (por ejemplo `v2026.12.20`):

```bash
cd ~/AranJuez360
touch deploy/mantenimiento/ACTIVO          # muestra «Estamos trabajando aquí» (opcional, para cambios grandes)
# respaldo antes de actualizar:
cd deploy && sudo docker compose -f docker-compose.yml exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' | gzip > ~/respaldos/antes-de-actualizar-$(date +\%F-\%H\%M).sql.gz && cd ..
git fetch --tags
git checkout v2026.12.20
cd deploy && sudo docker compose -f docker-compose.yml up -d --build && cd ..
rm deploy/mantenimiento/ACTIVO
```

**Volver atrás** si algo falla: `git checkout <etiqueta anterior>` y el mismo `up -d --build`. Si la versión nueva
cambió la base de datos, restaura el respaldo de antes de actualizar (pide ayuda antes de hacerlo).
