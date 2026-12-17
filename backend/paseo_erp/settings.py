"""Configuración del ERP (base portada de TorreSegura, sin su dominio).

Patrón: 12-factor vía django-environ, JWT + sesión para DRF, CORS para el
cliente móvil/web, y SQLite en local (USE_LOCAL_DB=True) o Postgres por
DATABASE_URL en producción.
"""

import mimetypes
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    USE_LOCAL_DB=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY", default="dev-insecure-change-me")
DEBUG = env("DEBUG")

# En producción (sin DEBUG) la SECRET_KEY por defecto es un riesgo: aborta el arranque
# para que nadie despliegue con la clave de ejemplo (firmaría JWT y QR con un secreto público).
if not DEBUG and SECRET_KEY == "dev-insecure-change-me":
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured(
        "SECRET_KEY no configurada: define una clave propia en el entorno antes de desplegar."
    )

ALLOWED_HOSTS = [
    h for h in env("ALLOWED_HOSTS", default="localhost,127.0.0.1").split(",") if h
]

# --- Apps -------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt",
    # Permite invalidar refresh tokens (logout real y rotación de sesiones).
    "rest_framework_simplejwt.token_blacklist",
]

LOCAL_APPS = [
    "usuarios",
    "empresas",
    "fidelizacion",
    "sorteo",
    "reportes",
    "entretenimiento",
    "oficinas",
    "pedidos",
    "agente",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "paseo_erp.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "paseo_erp.wsgi.application"
ASGI_APPLICATION = "paseo_erp.asgi.application"

# --- Base de datos ----------------------------------------------------------
USE_LOCAL_DB = env.bool("USE_LOCAL_DB", default=DEBUG)
if USE_LOCAL_DB:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            # SQLITE_PATH permite a las pruebas e2e usar su propia base sin tocar la de desarrollo.
            "NAME": env("SQLITE_PATH", default=str(BASE_DIR / "db.sqlite3")),
        }
    }
else:
    import dj_database_url

    DATABASES = {
        "default": dj_database_url.config(
            default=env("DATABASE_URL"), conn_max_age=600
        )
    }

AUTH_USER_MODEL = "usuarios.Usuario"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "usuarios.validators.LetrasYNumerosValidator"},
]

LANGUAGE_CODE = "es"
TIME_ZONE = "America/La_Paz"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "mediafiles"
# Fotos de comprobantes del sorteo: fuera de MEDIA_ROOT (que se sirve en público). Solo se leen por la API,
# con permiso (admin o el local de la compra). En el VPS van al volumen `datos` (deploy/docker-compose.yml).
SORTEO_COMPROBANTES_DIR = env("SORTEO_COMPROBANTES_DIR", default=str(BASE_DIR / "privado" / "comprobantes"))
# Ritmo máximo del trabajador `sincronizar_pases` hacia Google Wallet (pases por segundo; 0 = sin tope).
# Si Google responde 429 igual, la cola se pausa sola; bajar este valor si pasa seguido.
WALLET_GOOGLE_POR_SEGUNDO = env.float("WALLET_GOOGLE_POR_SEGUNDO", default=10.0)
# Windows no siempre registra .webp (los logos de paseoaranjuez.com): sin esto se sirven como octet-stream.
mimetypes.add_type("image/webp", ".webp")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- DRF / JWT --------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    # Los mismos parsers por defecto de DRF, con un JSON que no responde 500 ante cuerpos anidados en exceso.
    "DEFAULT_PARSER_CLASSES": [
        "paseo_erp.parsers.JSONSeguroParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_THROTTLE_RATES": {
        # Por IP y compartido por los workers (antes era por worker: 20 × 3 workers = 60 reales). El Wi-Fi del Paseo
        # sale por una sola IP, así que 60/min mantiene el límite efectivo de antes sin bloquear al público.
        "auth": env("AUTH_THROTTLE_RATE", default="60/min"),
        # Jarvis gasta saldo del LLM y de la voz: por usuario, por minuto y tope diario.
        "jarvis": env("JARVIS_THROTTLE", default="20/min"),
        "jarvis_dia": env("JARVIS_DIA_THROTTLE", default="300/day"),
        # Alta de cajeros: cada una envía un correo con contraseña (por negocio).
        "cajeros_alta": env("CAJEROS_ALTA_THROTTLE", default="20/hour"),
        # Sorteo Paseo. Son por IP y el Wi-Fi del Paseo comparte una sola: por eso son holgados. El control fino
        # (reenvío cada 60 s, tope diario por contacto, intentos por código) se guarda en la base de datos.
        "sorteo_envio": env("SORTEO_ENVIO_THROTTLE", default="60/min"),
        "sorteo_verificar": env("SORTEO_VERIFICAR_THROTTLE", default="120/min"),
        "sorteo_resolver": env("SORTEO_RESOLVER_THROTTLE", default="60/min"),  # por usuario de caja
        "sorteo_compra": env("SORTEO_COMPRA_THROTTLE", default="30/min"),  # compras registradas por usuario de caja
        # Facturas que sube el cliente desde su celular (por tarjeta): por minuto y por día.
        "sorteo_factura": env("SORTEO_FACTURA_THROTTLE", default="10/min"),
        "sorteo_factura_dia": env("SORTEO_FACTURA_DIA_THROTTLE", default="40/day"),
        "sorteo_apple": env("SORTEO_APPLE_THROTTLE", default="300/min"),  # servicio de PassKit (iPhones)
    },
}

from datetime import timedelta  # noqa: E402

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
    # Sesión larga en el celular: el "acceso directo" con huella reutiliza el refresh.
    "REFRESH_TOKEN_LIFETIME": timedelta(days=30),
    # Al refrescar se emite un refresh nuevo y el anterior queda en la lista negra:
    # si roban un refresh, deja de servir en cuanto el dueño vuelve a refrescar.
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
}

# --- CORS -------------------------------------------------------------------
if DEBUG:
    CORS_ALLOW_ALL_ORIGINS = True
else:
    CORS_ALLOW_ALL_ORIGINS = False
    CORS_ALLOWED_ORIGINS = [
        o for o in env("CORS_ALLOWED_ORIGINS", default="").split(",") if o
    ]
CORS_ALLOW_CREDENTIALS = True

# --- Producción detrás de HTTPS (Caddy/Nginx en el VPS) -------------------------
CSRF_TRUSTED_ORIGINS = [o for o in env("CSRF_TRUSTED_ORIGINS", default="").split(",") if o]
# False si el VPS se usa solo con su IP (http://, sin certificado).
USAR_HTTPS = env.bool("USAR_HTTPS", default=not DEBUG)
if USAR_HTTPS:
    # El proxy termina el HTTPS: así Django arma enlaces https:// (imágenes, QR, correos).
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Redirige http:// a https:// y obliga a los navegadores a usar siempre HTTPS (HSTS).
    SECURE_SSL_REDIRECT = True
    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)  # 1 año
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True

# Evita que el navegador "adivine" el tipo de un archivo subido y lo ejecute (defensa XSS en MEDIA).
SECURE_CONTENT_TYPE_NOSNIFF = True

# --- Correo (credenciales de empresas) ----------------------------------------
# En desarrollo los correos se imprimen en la consola; en producción usar SMTP.
EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default="django.core.mail.backends.console.EmailBackend"
    if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_FILE_PATH = env("EMAIL_FILE_PATH", default=str(BASE_DIR / "tmp" / "correos"))  # backend filebased (e2e)
EMAIL_HOST = env("EMAIL_HOST", default="smtp.gmail.com")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
# Puerto 465 (p. ej. Hostinger o cPanel) usa SSL directo: EMAIL_USE_SSL=True. Django no acepta
# TLS y SSL a la vez, así que SSL apaga TLS.
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)
EMAIL_USE_TLS = False if EMAIL_USE_SSL else env.bool("EMAIL_USE_TLS", default=True)
# Plazo para hablar con el servidor de correo: sin esto una petición web podría quedar colgada.
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=20)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
# Dominios inventados de las cuentas de demo: no se les envía correo real (ver paseo_erp/correo.py).
# En producción, muestra en los logs los códigos de las cuentas de demo (para presentaciones).
CODIGOS_DEMO_EN_LOG = env.bool("CODIGOS_DEMO_EN_LOG", default=False)
EMAIL_DOMINIOS_DEMO = [d.strip().lower() for d in env("EMAIL_DOMINIOS_DEMO", default="paseo.bo").split(",") if d.strip()]
# Si tiene un correo, los mensajes para cuentas de demo se le reenvían (asunto "[Demo: cuenta]").
EMAIL_DEMO_REDIRIGIR = env("EMAIL_DEMO_REDIRIGIR", default="").strip()
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Paseo Aranjuez 360 <no-responder@localhost>")
# Remitente por tipo de correo: alias del mismo buzón (ver paseo_erp/correo.py). Vacío = DEFAULT_FROM_EMAIL.
EMAIL_VERIFICACION_FROM = env("EMAIL_VERIFICACION_FROM", default="").strip()
EMAIL_TICKETS_FROM = env("EMAIL_TICKETS_FROM", default="").strip()
# Cupo de envíos que la app se pone (con SmtpSinDemoBackend), por debajo del tope del proveedor
# (Hostinger: 3000 cada 24 h móviles por buzón, contando también lo que se manda a mano desde el webmail).
# 0 = sin tope. Al llegar al (100 - EMAIL_CUPO_RESERVA) % se frenan tickets y avisos; el resto queda para códigos.
EMAIL_CUPO_24H = env.int("EMAIL_CUPO_24H", default=0)
EMAIL_CUPO_HORA = env.int("EMAIL_CUPO_HORA", default=0)
EMAIL_CUPO_RESERVA = min(max(env.int("EMAIL_CUPO_RESERVA", default=20), 0), 90)

# --- Enlaces de la plataforma ----------------------------------------------------
# Autorregistro de negocios (rama reto3-paseoya). Apagado: las empresas entran por invitación.
PERMITIR_AUTORREGISTRO_EMPRESAS = env.bool("PERMITIR_AUTORREGISTRO_EMPRESAS", default=False)
WEB_PANEL_URL = env("WEB_PANEL_URL", default="http://localhost:3000")
# Esquema de la app: el QR/NFC de cada empresa abre {APP_DEEP_LINK}/puntos/<codigo>
APP_DEEP_LINK = env("APP_DEEP_LINK", default="paseo360:/")
# URL pública del backend: las invitaciones por WhatsApp enlazan a {PUBLIC_BASE_URL}/invitacion/<código>/
PUBLIC_BASE_URL = env("PUBLIC_BASE_URL", default="http://localhost:8001")

# --- Paseo Points ------------------------------------------------------------------
# Vigencia del QR personal del cliente (la app lo renueva antes de que venza).
QR_CLIENTE_VIGENCIA_SEGUNDOS = env.int("QR_CLIENTE_VIGENCIA_SEGUNDOS", default=120)

# --- Códigos por correo (verificación y doble autenticación) ------------------
CODIGO_VERIFICACION_MINUTOS = env.int("CODIGO_VERIFICACION_MINUTOS", default=10)
CODIGO_VERIFICACION_INTENTOS = env.int("CODIGO_VERIFICACION_INTENTOS", default=5)

# --- Cachés --------------------------------------------------------------------------
# `default` (en memoria) sirve a lo existente. Los límites del Sorteo Paseo usan una caché de archivos para que
# los 3 workers de gunicorn compartan el mismo contador (con la caché en memoria cada worker tendría el suyo).
import sys  # noqa: E402
import tempfile  # noqa: E402

_CARPETA_LIMITES = env(
    "SORTEO_THROTTLE_CACHE_DIR", default=str(Path(tempfile.gettempdir()) / "paseo_sorteo_throttle"),
)
if sys.argv[1:2] == ["test"]:
    # Cada corrida de pruebas con contadores vacíos: los de una corrida anterior no deben dar 429 en la siguiente.
    _CARPETA_LIMITES = tempfile.mkdtemp(prefix="paseo_limites_test_")

CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
    "sorteo_throttle": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": _CARPETA_LIMITES,
        # Una entrada por IP y tipo de ruta. Con el máximo por defecto (300) la caché borra contadores al azar
        # en cuanto hay más visitantes que eso, y esos visitantes quedarían sin límite.
        "OPTIONS": {"MAX_ENTRIES": 100_000},
    },
}

# --- Sorteo Paseo (tarjeta en Wallet) -----------------------------------------------
# Celular: "ninguno" (sin proveedor de SMS/WhatsApp: solo se ofrece el correo), "consola" (el código sale en
# la terminal del backend; solo desarrollo) o el proveedor que se elija más adelante.
SORTEO_CANAL_CELULAR = env("SORTEO_CANAL_CELULAR", default="consola" if DEBUG else "ninguno").strip().lower()
SORTEO_SESION_DIAS = env.int("SORTEO_SESION_DIAS", default=30)
# Página pública de la tarjeta: el botón «Sube tus facturas» del Wallet abre {esta}/entrar#<llave>.
SORTEO_TARJETA_URL = env("SORTEO_TARJETA_URL", default="https://paseoaranjuez360.tech/tarjeta")
# Códigos que se pueden pedir a un mismo contacto en 24 horas (el límite se guarda en la base de datos).
SORTEO_ENVIOS_DIA = env.int("SORTEO_ENVIOS_DIA", default=10)
# De esos, los que puede pedir una misma IP para un mismo contacto: así un tercero no agota el cupo de otra persona.
SORTEO_ENVIOS_DIA_POR_IP = env.int("SORTEO_ENVIOS_DIA_POR_IP", default=5)
# Cabecera donde el proxy deja la IP real del visitante (en el VPS: X-Client-IP, ver Caddyfile de la web).
# Vacía: se usa la dirección de la conexión. Nunca se lee X-Forwarded-For (se puede falsificar).
SORTEO_IP_HEADER = env("SORTEO_IP_HEADER", default="").strip()
# Enlace público a los términos y condiciones. Solo https; vacío: el registro no muestra enlace.
SORTEO_TERMINOS_URL = env("SORTEO_TERMINOS_URL", default="").strip()
# Campaña con canje en recepción (idea del PR #66 y #68, Alan): las cajas de los locales ya no registran
# compras del sorteo, salvo SORTEO_REGISTRO_EN_CAJA=True. Siguen viendo su historial.
SORTEO_REGISTRO_EN_CAJA = env.bool("SORTEO_REGISTRO_EN_CAJA", default=False)
# Aviso a recepción cuando un cliente sube una factura (lista separada por comas; vacío = solo la bandeja).
# Sin fotos, nombres ni montos; uno cada SORTEO_AVISO_RECEPCION_MINUTOS como mucho.
SORTEO_CORREO_RECEPCION = [c.strip() for c in env("SORTEO_CORREO_RECEPCION", default="").split(",") if c.strip()]
SORTEO_AVISO_RECEPCION_MINUTOS = env.int("SORTEO_AVISO_RECEPCION_MINUTOS", default=10)
# Correos de tickets por cola (servicio «correos»: enviar_correos_pendientes --continuo), con reintentos.
# False = se envían al momento, dentro de la petición, sin reintentos (como antes).
SORTEO_TICKETS_EN_COLA = env.bool("SORTEO_TICKETS_EN_COLA", default=False)
if SORTEO_TERMINOS_URL and not SORTEO_TERMINOS_URL.startswith("https://"):
    SORTEO_TERMINOS_URL = ""
