# Sorteo Paseo — fidelización con Wallet

Registro público, tarjeta del cliente (con Google Wallet), escáner del negocio y
panel admin del módulo de fidelización. Guía del equipo: `docs/FIDELIZACION_EQUIPO.md`.

## Tarjeta del cliente (cuenta real, issues #41 y #42)

`TarjetaApp.tsx` monta las rutas públicas (sesión propia, sin login de paneles):

- `/tarjeta` — registro, verificación por código, recuperación y mi tarjeta
  (`pages/`), contra el backend real de `backend/sorteo/`.
- «Agregar a Google Wallet» llama a `mi-tarjeta/google-wallet/`, que arma el pase
  desde la cuenta en el servidor (`backend/sorteo/pase.py`); el navegador nunca
  manda puntos ni montos.
- Sin backend se puede desarrollar con `VITE_SORTEO_SIMULADO=1` (`simulacion.ts`).

La primera versión simulada de #42 (`/fidelizacion/registro`, `/fidelizacion/mi-tarjeta`
y el puente `POST /sorteo-paseo/wallet/publicar/`) se retiró al unir #41: la
reemplaza la cuenta real.

## Banner de progreso del pase

Cada pase lleva su banner (puntos acumulados y barra hacia el siguiente punto),
servido en `GET /api/v1/sorteo-paseo/wallet/banner/<token>.png` con un token
firmado sin datos del cliente. Google lo descarga desde internet, así que solo
aparece con `GOOGLE_WALLET_BANNER_BASE_URL` apuntando a un dominio https público;
sin esa variable se usa el banner fijo de `GOOGLE_WALLET_HERO_URL`.

## Negocio y admin

- `negocio/` — escáner y aprobación de compras (`/fidelizacion/escanear`), aún
  con datos simulados hasta que exista la API de compras (#44).
- `administracion/` — participantes y compras en el panel admin.

## Configuración local de Google Wallet

`backend/.env` necesita (llave JSON fuera del repo, nunca en git):
```
GOOGLE_WALLET_ISSUER_ID=...
GOOGLE_WALLET_KEY_PATH=/ruta/a/llave-wallet.json
GOOGLE_WALLET_LOGO_URL=https://.../logo-paseo-sello-wallet.png
GOOGLE_WALLET_LOGO_ANCHO_URL=https://.../logo-360-ancho-wallet.png
```
Mientras no haya VPS con dominio, sirve una URL de `raw.githubusercontent.com`
para los logos. Probar siempre en un Android físico.
