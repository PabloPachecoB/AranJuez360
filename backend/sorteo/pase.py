"""Pase de la tarjeta en Google Wallet: arma el estado desde la cuenta y lo publica.

El pase se identifica por `PaseWallet.pase_id` (estable); el QR lleva el código de tarjeta, que se puede revocar.
Si Google falla, la cuenta no se ve afectada: el pase queda en ERROR y se reintenta.
"""

import hashlib
import json
import logging
import os
import threading
from decimal import ROUND_CEILING, Decimal

from django.conf import settings
from django.core import signing
from django.utils import timezone
from requests import RequestException

from fidelizacion import wallet_apple
from fidelizacion.wallet_google import (
    ClienteWallet,
    EstadoTarjeta,
    WalletErrorAPI,
    WalletNoConfigurado,
    cargar_config,
    clase_lealtad,
    enlace_guardar_existente,
)

from . import services
from .codigos import nuevo_pase_id
from .errores import SorteoError
from .models import CuentaFidelizacion, EventoAuditoria, PaseWallet

logger = logging.getLogger(__name__)

_MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# Dentro de una petición web: pocos reintentos, esperas cortas y un tope total. Si Google está
# saturado es mejor responder «prueba de nuevo» que dejar bloqueado un proceso del servidor.
PLAZO_PETICION_SEGUNDOS = 12
REINTENTOS_EN_PETICION = 2
ESPERA_MAX_EN_PETICION = 3.0
TIMEOUT_EN_PETICION = 8.0

# Un cliente por hilo (reutiliza el token de Google y las conexiones) y la huella de las
# clases ya publicadas por este proceso: la clase se publica una vez, no una por usuario.
_local = threading.local()
_clases_publicadas: set[str] = set()
_candado_clases = threading.Lock()


def fecha_corta(fecha) -> str:
    return f"{fecha.day} {_MESES[fecha.month - 1]}" if fecha else "Por anunciar"


def monto_corto(valor) -> str:
    """Bs para mostrar: «200» si es entero, «150,50» si tiene centavos."""
    valor = Decimal(valor)
    if valor == valor.to_integral_value():
        return str(int(valor))
    return f"{valor:.2f}".replace(".", ",")


def _cliente(cfg) -> ClienteWallet:
    cliente = getattr(_local, "cliente", None)
    if cliente is None or type(cliente) is not ClienteWallet or cliente.cfg != cfg:
        cliente = ClienteWallet(cfg, reintentos_max=REINTENTOS_EN_PETICION,
                                espera_max=ESPERA_MAX_EN_PETICION, timeout=TIMEOUT_EN_PETICION)
        _local.cliente = cliente
    return cliente


def _asegurar_clase(cliente: ClienteWallet, cfg) -> None:
    """Publica la clase solo si este proceso aún no publicó esta misma versión.

    Si la configuración cambia (logo, banner, enlaces) la huella cambia y se vuelve a publicar.
    Si la publicación falla, no se anota: la siguiente emisión la reintenta.
    """
    huella = hashlib.sha256(json.dumps(clase_lealtad(cfg), sort_keys=True).encode()).hexdigest()
    if huella in _clases_publicadas:
        return
    cliente.publicar_clase()
    with _candado_clases:
        _clases_publicadas.add(huella)


def olvidar_estado_proceso() -> None:
    """Para pruebas: descarta el cliente reutilizado y las clases anotadas."""
    _local.cliente = None
    with _candado_clases:
        _clases_publicadas.clear()


def estado_tarjeta(cuenta: CuentaFidelizacion, campania, pase_id: str) -> EstadoTarjeta:
    progreso = services.calcular_progreso(services.total_aprobado(cuenta, campania), campania.bs_por_punto)
    faltan = Decimal(progreso["faltan"])
    return EstadoTarjeta(
        codigo=services.asegurar_codigo(cuenta).codigo,
        pase_id=pase_id,
        puntos=progreso["puntos"],
        participaciones=progreso["participaciones"],
        faltan_bs=int(faltan.to_integral_value(rounding=ROUND_CEILING)),
        pendientes=progreso["pendientes"],
        fecha_sorteo=fecha_corta(campania.fecha_sorteo),
        primer_nombre=cuenta.primer_nombre,
        bs_por_punto=monto_corto(campania.bs_por_punto),
    )


def _config():
    try:
        return cargar_config()
    except WalletNoConfigurado as exc:
        logger.warning("Google Wallet sin configurar: %s", exc)
        raise SorteoError(
            "wallet_no_configurado", "Google Wallet aún no está disponible.", 503,
        ) from exc


def publicar_google(cuenta: CuentaFidelizacion) -> tuple[PaseWallet, str]:
    """Crea o actualiza el pase de Google y devuelve el enlace «Agregar a Google Wallet»."""
    campania = services.campania_activa()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    cfg = _config()

    pase, _ = PaseWallet.objects.get_or_create(
        cuenta=cuenta, plataforma=PaseWallet.Plataforma.GOOGLE, defaults={"pase_id": nuevo_pase_id()},
    )
    estado = estado_tarjeta(cuenta, campania, pase.pase_id)
    try:
        cliente = _cliente(cfg)
        with cliente.plazo(PLAZO_PETICION_SEGUNDOS):
            _asegurar_clase(cliente, cfg)
            cliente.publicar_pase(estado)
    except (WalletErrorAPI, RequestException, ValueError) as exc:
        pase.estado_sync = PaseWallet.Sync.ERROR
        pase.ultimo_error = "Error de conexión con Google Wallet." if isinstance(exc, RequestException) else str(exc)[:300]
        pase.intentos += 1
        pase.save(update_fields=["estado_sync", "ultimo_error", "intentos"])
        services._auditar(cuenta, EventoAuditoria.Tipo.WALLET_ERROR, detalle=pase.ultimo_error)
        raise SorteoError("wallet_error", "No pudimos preparar tu tarjeta. Prueba de nuevo.", 503) from exc

    pase.estado_sync = PaseWallet.Sync.SINCRONIZADO
    pase.sincronizado_en = timezone.now()
    pase.ultimo_error = ""
    pase.intentos += 1
    pase.save(update_fields=["estado_sync", "sincronizado_en", "ultimo_error", "intentos"])
    services._auditar(cuenta, EventoAuditoria.Tipo.WALLET_PUBLICADO, detalle=pase.pase_id)
    return pase, enlace_guardar_existente(cfg, pase.pase_id)


# --- Apple Wallet -----------------------------------------------------------------------------
# El iPhone descarga el .pkpass con un enlace firmado y de corta vida: la sesión de la tarjeta va
# en una cabecera, que una navegación normal no puede llevar. El enlace no contiene datos personales.
SAL_DESCARGA_APPLE = "sorteo.pase_apple"
VIGENCIA_DESCARGA_APPLE_SEGUNDOS = 300
_VARIABLES_APPLE = ("APPLE_WALLET_PASS_TYPE_ID", "APPLE_WALLET_TEAM_ID", "APPLE_WALLET_CERT_PATH",
                    "APPLE_WALLET_KEY_PATH", "APPLE_WALLET_WWDR_PATH")


def apple_configurado() -> bool:
    """Si están las variables de Apple (sin leer archivos: se llama en cada carga de la tarjeta)."""
    return all((os.environ.get(n) or "").strip() for n in _VARIABLES_APPLE)


def _config_apple():
    try:
        return wallet_apple.cargar_config(secreto=settings.SECRET_KEY)
    except WalletNoConfigurado as exc:
        logger.warning("Apple Wallet sin configurar: %s", exc)
        raise SorteoError("wallet_no_configurado", "Apple Wallet aún no está disponible.", 503) from exc


def preparar_apple(cuenta: CuentaFidelizacion) -> tuple[PaseWallet, str]:
    """Registra el pase de Apple, comprueba que se puede firmar y devuelve el token de descarga."""
    campania = services.campania_activa()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    cfg = _config_apple()
    pase, _ = PaseWallet.objects.get_or_create(
        cuenta=cuenta, plataforma=PaseWallet.Plataforma.APPLE, defaults={"pase_id": nuevo_pase_id()},
    )
    try:
        wallet_apple.generar_pkpass(cfg, estado_tarjeta(cuenta, campania, pase.pase_id))
    except ValueError as exc:
        pase.estado_sync = PaseWallet.Sync.ERROR
        pase.ultimo_error = str(exc)[:300]
        pase.intentos += 1
        pase.save(update_fields=["estado_sync", "ultimo_error", "intentos"])
        services._auditar(cuenta, EventoAuditoria.Tipo.WALLET_ERROR, detalle=pase.ultimo_error)
        raise SorteoError("wallet_error", "No pudimos preparar tu tarjeta. Prueba de nuevo.", 503) from exc

    pase.estado_sync = PaseWallet.Sync.SINCRONIZADO
    pase.sincronizado_en = timezone.now()
    pase.ultimo_error = ""
    pase.intentos += 1
    pase.save(update_fields=["estado_sync", "sincronizado_en", "ultimo_error", "intentos"])
    services._auditar(cuenta, EventoAuditoria.Tipo.WALLET_PUBLICADO, detalle=pase.pase_id)
    return pase, signing.dumps({"p": pase.pase_id}, salt=SAL_DESCARGA_APPLE)


def pkpass_por_token(token: str) -> bytes:
    """El .pkpass con el estado actual de la cuenta, si el enlace es válido y no venció."""
    try:
        datos = signing.loads(token, salt=SAL_DESCARGA_APPLE, max_age=VIGENCIA_DESCARGA_APPLE_SEGUNDOS)
    except signing.SignatureExpired as exc:
        raise SorteoError("enlace_vencido", "El enlace venció. Vuelve a tocar «Agregar a Apple Wallet».", 410) from exc
    except signing.BadSignature as exc:
        raise SorteoError("enlace_invalido", "El enlace no es válido.", 404) from exc
    pase = (PaseWallet.objects.select_related("cuenta")
            .filter(pase_id=datos.get("p"), plataforma=PaseWallet.Plataforma.APPLE).first())
    if pase is None or pase.cuenta.estado != CuentaFidelizacion.Estado.ACTIVA:
        raise SorteoError("enlace_invalido", "El enlace no es válido.", 404)
    campania = services.campania_activa()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    return wallet_apple.generar_pkpass(_config_apple(), estado_tarjeta(pase.cuenta, campania, pase.pase_id))


def resincronizar_si_existe(cuenta: CuentaFidelizacion) -> None:
    """Tras revocar el código: actualiza el QR del pase. Un fallo no debe impedir la revocación."""
    if not cuenta.pases.filter(plataforma=PaseWallet.Plataforma.GOOGLE).exists():
        return
    try:
        publicar_google(cuenta)
    except SorteoError as exc:
        logger.warning("No se pudo actualizar el pase de la cuenta %s tras revocar: %s", cuenta.pk, exc.codigo)
