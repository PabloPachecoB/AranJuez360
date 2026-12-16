"""Pase de la tarjeta en Google Wallet: arma el estado desde la cuenta y lo publica.

El pase se identifica por `PaseWallet.pase_id` (estable); el QR lleva el código de tarjeta, que se puede revocar.
Si Google falla, la cuenta no se ve afectada: el pase queda en ERROR y se reintenta.
"""

import hashlib
import json
import logging
import os
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import ROUND_CEILING, Decimal

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Q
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

from . import services, tickets
from .codigos import nuevo_pase_id
from .sesion import llave_wallet
from .errores import SorteoError
from .models import CuentaFidelizacion, DispositivoApple, EventoAuditoria, FacturaEnviada, MensajeClientes, PaseWallet

logger = logging.getLogger(__name__)

_MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

# Dentro de una petición web: pocos reintentos, esperas cortas y un tope total. Si Google está
# saturado es mejor responder «prueba de nuevo» que dejar bloqueado un proceso del servidor.
PLAZO_PETICION_SEGUNDOS = 12
REINTENTOS_EN_PETICION = 2
ESPERA_MAX_EN_PETICION = 3.0
TIMEOUT_EN_PETICION = 8.0

# Cola del trabajador ante fallos pasajeros de Google (429, 5xx, red): el pase sigue PENDIENTE y espera
# cada vez más (30 s, 1 min, 2 min… hasta 1 h). Recién al fallar FALLOS_PASAJEROS_MAX veces seguidas queda
# en ERROR. Un 429 además frena toda la tanda: Google está pidiendo bajar el ritmo a todos.
FALLOS_PASAJEROS_MAX = 8
ESPERA_COLA_BASE_SEGUNDOS = 30
ESPERA_COLA_MAX_SEGUNDOS = 3600
PAUSA_POR_LIMITE_MAX_SEGUNDOS = 300

# Avisos con sonido en Android. Google acepta como mucho 3 por pase cada 24 h (mensajes y cambios de puntos
# juntos); los de «subiste puntos» usan 2 como mucho, para que siempre quede 1 para un mensaje del Paseo.
AVISOS_GOOGLE_POR_DIA = 3
AVISOS_POR_PUNTOS_POR_DIA = 2
# Mensajes del Paseo que se siguen viendo en el detalle de la tarjeta.
MENSAJES_EN_TARJETA = 3
DIAS_MENSAJE_EN_TARJETA = 30


class GoogleSaturado(Exception):
    """Google respondió 429: el trabajador debe pausar toda la cola `espera` segundos."""

    def __init__(self, espera: float):
        super().__init__(f"Google Wallet pidió esperar {espera:.0f} s")
        self.espera = espera


def _espera_cola(fallos: int, pedido: float | None) -> float:
    exponencial = min(ESPERA_COLA_BASE_SEGUNDOS * 2 ** max(fallos - 1, 0), ESPERA_COLA_MAX_SEGUNDOS)
    return max(exponencial, min(pedido or 0, ESPERA_COLA_MAX_SEGUNDOS))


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
    _config_apple_cache.clear()


# Entre sorteos el pase sigue en el teléfono (no hay que volver a guardarlo): muestra los puntos finales de la
# última campaña y un aviso. Al lanzar la siguiente, el trabajador lo pasa a 0 puntos con la regla nueva.
_SORTEO_EN_PAUSA = ("En pausa", "El sorteo está en pausa: por ahora las facturas no suman tickets. "
                                "Te avisaremos aquí cuando siga.")
_SORTEO_TERMINADO = ("Terminado", "Este sorteo terminó. Guarda esta tarjeta: sirve para el próximo sorteo "
                                  "y aquí verás cuando empiece.")


def estado_tarjeta(cuenta: CuentaFidelizacion, campania, pase_id: str) -> EstadoTarjeta:
    progreso = services.calcular_progreso(services.total_aprobado(cuenta, campania), campania.bs_por_punto)
    faltan = Decimal(progreso["faltan"])
    fecha, aviso = fecha_corta(campania.fecha_sorteo), ""
    if campania.estado == campania.Estado.PAUSADA:
        fecha, aviso = _SORTEO_EN_PAUSA
    elif campania.estado == campania.Estado.CERRADA:
        fecha, aviso = _SORTEO_TERMINADO
    codigo = services.asegurar_codigo(cuenta).codigo
    enlace = ""
    if campania.estado == campania.Estado.ACTIVA and cuenta.estado == CuentaFidelizacion.Estado.ACTIVA:
        enlace = f"{settings.SORTEO_TARJETA_URL.rstrip('/')}/entrar#{llave_wallet(cuenta, codigo)}"
    return EstadoTarjeta(
        codigo=codigo,
        enlace_subir=enlace,
        pase_id=pase_id,
        puntos=progreso["puntos"],
        participaciones=progreso["participaciones"],
        faltan_bs=int(faltan.to_integral_value(rounding=ROUND_CEILING)),
        fecha_sorteo=fecha,
        primer_nombre=cuenta.primer_nombre,
        bs_por_punto=monto_corto(campania.bs_por_punto),
        monto_minimo_compra=monto_corto(campania.monto_minimo_compra),
        # Cuenta bloqueada: el pase queda INACTIVE en el teléfono (en caja el QR ya se rechaza).
        activo=cuenta.estado == CuentaFidelizacion.Estado.ACTIVA,
        aviso=aviso,
        tickets=tuple(tickets.de_la_cuenta(cuenta, campania)),
        pendientes=FacturaEnviada.objects.filter(cuenta=cuenta, estado=FacturaEnviada.Estado.PENDIENTE).count(),
    )


def avisos_recientes(pase: PaseWallet, ahora=None) -> list[str]:
    """Avisos con sonido de este pase en las últimas 24 h (fechas ISO)."""
    limite = (ahora or timezone.now()) - timedelta(hours=24)
    recientes = []
    for valor in pase.avisos_google or []:
        try:
            if datetime.fromisoformat(valor) > limite:
                recientes.append(valor)
        except (TypeError, ValueError):
            continue
    return recientes


def mensaje_id_google(mensaje: MensajeClientes) -> str:
    return f"paseo-msg-{mensaje.pk}"


def mensajes_del_pase(pase: PaseWallet) -> tuple:
    """Mensajes del Paseo que muestra la tarjeta (el más nuevo primero).

    En Google, uno que todavía se está enviando solo aparece en los pases a los que ya llegó: a los demás se lo
    agrega el envío, con su aviso (si apareciera antes, ese aviso ya no sonaría)."""
    desde = timezone.now() - timedelta(days=DIAS_MENSAJE_EN_TARJETA)
    salida = []
    for m in MensajeClientes.objects.filter(creado_en__gte=desde).order_by("-creado_en")[:MENSAJES_EN_TARJETA]:
        llego = m.estado == MensajeClientes.Estado.TERMINADO or (pase.pk or 0) <= m.ultimo_pase_id
        if pase.plataforma == PaseWallet.Plataforma.GOOGLE and not llego:
            continue
        salida.append((mensaje_id_google(m), m.titulo, m.texto))
    return tuple(salida)


def _config():
    try:
        return cargar_config()
    except WalletNoConfigurado as exc:
        logger.warning("Google Wallet sin configurar: %s", exc)
        raise SorteoError(
            "wallet_no_configurado", "Google Wallet aún no está disponible.", 503,
        ) from exc


def publicar_google(cuenta: CuentaFidelizacion, entre_sorteos: bool = False) -> tuple[PaseWallet, str]:
    """Crea o actualiza el pase de Google y devuelve el enlace «Agregar a Google Wallet».

    Un pase nuevo solo se emite con un sorteo activo. `entre_sorteos=True` (actualizar un pase que ya existe)
    acepta también la última campaña en pausa o terminada, para que el teléfono muestre ese aviso.
    """
    campania = services.campania_del_pase() if entre_sorteos else services.campania_activa()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    cfg = _config()

    pase, _ = PaseWallet.objects.get_or_create(
        cuenta=cuenta, plataforma=PaseWallet.Plataforma.GOOGLE, defaults={"pase_id": nuevo_pase_id()},
    )
    # Desde que se pide la emisión, sus cambios también deben entrar en cola (incluso durante la primera llamada).
    PaseWallet.objects.filter(pk=pase.pk, estado_sync=PaseWallet.Sync.SIN_EMITIR).update(
        estado_sync=PaseWallet.Sync.PENDIENTE)
    pase.refresh_from_db()
    # La versión se leyó antes de armar el estado. El llamador puede traer una cuenta/campaña antigua.
    cuenta.refresh_from_db()
    campania = services.campania_del_pase() if entre_sorteos else services.campania_activa()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    estado = replace(estado_tarjeta(cuenta, campania, pase.pase_id), mensajes=mensajes_del_pase(pase))
    ahora = timezone.now()
    avisos = avisos_recientes(pase, ahora)
    # Suena en el teléfono solo si subieron los puntos desde la última publicación (no al crear el pase, ni al
    # cambiar de sorteo) y queda cupo de Google para hoy.
    avisar = (pase.puntos_publicados is not None and estado.puntos > pase.puntos_publicados
              and len(avisos) < AVISOS_POR_PUNTOS_POR_DIA)
    try:
        cliente = _cliente(cfg)
        with cliente.plazo(PLAZO_PETICION_SEGUNDOS):
            _asegurar_clase(cliente, cfg)
            cliente.publicar_pase(estado, avisar=avisar)
    except (WalletErrorAPI, RequestException, ValueError) as exc:
        _registrar_fallo(pase, cuenta, exc)
        raise SorteoError("wallet_error", "No pudimos preparar tu tarjeta. Prueba de nuevo.", 503) from exc

    _completar_publicacion(pase, puntos=estado.puntos,
                          aviso=ahora.isoformat() if avisar and not cliente.aviso_rechazado else None)
    services._auditar(cuenta, EventoAuditoria.Tipo.WALLET_PUBLICADO, detalle=pase.pase_id)
    return pase, enlace_guardar_existente(cfg, pase.pase_id)


def _completar_publicacion(pase: PaseWallet, *, puntos=None, aviso=None) -> None:
    """La red se usa sin bloqueo. Solo al guardar se compara con los cambios que llegaron mientras tanto."""
    with transaction.atomic():
        actual = PaseWallet.objects.select_for_update().get(pk=pase.pk)
        campos = ["intentos", "estado_sync"]
        actual.intentos += 1
        if puntos is not None:
            actual.puntos_publicados = puntos
            campos.append("puntos_publicados")
        if aviso:
            actual.avisos_google = avisos_recientes(actual) + [aviso]
            campos.append("avisos_google")
        if actual.version_cambios == pase.version_cambios:
            actual.estado_sync = PaseWallet.Sync.SINCRONIZADO
            actual.sincronizado_en = timezone.now()
            actual.ultimo_error = ""
            actual.fallos_seguidos = 0
            actual.proximo_intento = None
            campos += ["sincronizado_en", "ultimo_error", "fallos_seguidos", "proximo_intento"]
        else:
            # Incluso si otro publicador terminó primero, esta respuesta antigua puede haberlo sobrescrito.
            actual.estado_sync = PaseWallet.Sync.PENDIENTE
            # Invalida también una respuesta nueva que siga en vuelo: pudo llegar a Google antes que esta.
            actual.version_cambios += 1
            campos.append("version_cambios")
        actual.save(update_fields=campos)
    pase.refresh_from_db()


def _registrar_fallo(pase: PaseWallet, cuenta: CuentaFidelizacion, exc: Exception) -> None:
    with transaction.atomic():
        actual = PaseWallet.objects.select_for_update().get(pk=pase.pk)
        if actual.version_cambios != pase.version_cambios:
            # Un error de una publicación antigua no reemplaza el resultado de la nueva.
            return
        definitivo = _guardar_fallo(actual, exc)
    if definitivo:
        # Fuera del bloqueo del pase: una compra puede tener bloqueada la cuenta y estar encolando su pase.
        services._auditar(cuenta, EventoAuditoria.Tipo.WALLET_ERROR, detalle=actual.ultimo_error)
    pase.refresh_from_db()


def _guardar_fallo(pase: PaseWallet, exc: Exception) -> bool:
    """Fallo pasajero: el pase sigue en la cola con espera creciente. Permanente (o demasiados): ERROR."""
    pasajero = (isinstance(exc, RequestException)
                or isinstance(exc, (WalletErrorAPI, wallet_apple.APNsError)) and exc.transitorio)
    pase.ultimo_error = "Error de conexión con Google Wallet." if isinstance(exc, RequestException) else str(exc)[:300]
    pase.intentos += 1
    pase.fallos_seguidos += 1
    if pasajero and pase.fallos_seguidos < FALLOS_PASAJEROS_MAX:
        pase.estado_sync = PaseWallet.Sync.PENDIENTE
        espera = _espera_cola(pase.fallos_seguidos, getattr(exc, "reintentar_en", None))
        pase.proximo_intento = timezone.now() + timedelta(seconds=espera)
    else:
        pase.estado_sync = PaseWallet.Sync.ERROR
        pase.proximo_intento = None
    pase.save(update_fields=["estado_sync", "ultimo_error", "intentos", "fallos_seguidos", "proximo_intento"])
    # Solo el fallo definitivo va a la auditoría: un pico de 429 no debe llenarla de millones de filas.
    return pase.estado_sync == PaseWallet.Sync.ERROR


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


_VARIABLES_APPLE_OPCIONALES = ("APPLE_WALLET_KEY_PASSWORD", "APPLE_WALLET_IMAGENES_DIR",
                               "APPLE_WALLET_WEB_SERVICE_URL", "GOOGLE_WALLET_SITIO_URL", "GOOGLE_WALLET_REGLAS_URL")
_config_apple_cache: dict = {}


def config_apple():
    """Configuración de Apple (certificados ya leídos). Se guarda por proceso: los iPhone consultan seguido."""
    clave = tuple(os.environ.get(n, "") for n in _VARIABLES_APPLE + _VARIABLES_APPLE_OPCIONALES)
    cfg = _config_apple_cache.get(clave)
    if cfg is not None:
        return cfg
    try:
        cfg = wallet_apple.cargar_config(secreto=settings.SECRET_KEY)
    except WalletNoConfigurado as exc:
        logger.warning("Apple Wallet sin configurar: %s", exc)
        raise SorteoError("wallet_no_configurado", "Apple Wallet aún no está disponible.", 503) from exc
    _config_apple_cache.clear()
    _config_apple_cache[clave] = cfg
    return cfg


_config_apple = config_apple


def pkpass_de(pase: PaseWallet) -> bytes:
    """El .pkpass con el estado actual de la cuenta (para la descarga y para el servicio de actualización).

    Entre sorteos el iPhone sigue bajando el pase: muestra la última campaña con su aviso.
    """
    campania = services.campania_del_pase()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    estado = replace(estado_tarjeta(pase.cuenta, campania, pase.pase_id), mensajes=mensajes_del_pase(pase))
    return wallet_apple.generar_pkpass(config_apple(), estado)


def notificar_cambio_apple(cuenta: CuentaFidelizacion, *, estricto=False) -> None:
    """El contenido del pase cambió: lo marca y avisa a los iPhone que lo tienen para que lo bajen de nuevo.

    Un fallo al avisar no debe romper la operación que causó el cambio (revocar, aprobar una compra…).
    """
    pase = cuenta.pases.filter(plataforma=PaseWallet.Plataforma.APPLE).first()
    if pase is None:
        return
    pase.actualizado_en = timezone.now()
    pase.save(update_fields=["actualizado_en"])
    tokens = list(DispositivoApple.objects.filter(registros__pase=pase).values_list("push_token", flat=True))
    if not tokens:
        return
    try:
        muertos = wallet_apple.ClienteAPNs(config_apple()).avisar(tokens)
    except wallet_apple.APNsError as exc:
        DispositivoApple.objects.filter(push_token__in=exc.muertos).delete()
        if estricto:
            raise
        _registrar_fallo(pase, cuenta, exc)
        return
    except (SorteoError, WalletNoConfigurado) as exc:
        if estricto:
            raise
        _registrar_fallo(pase, cuenta, exc)
        logger.warning("No se pudo avisar a Apple del cambio del pase %s: %s", pase.pase_id, exc)
        return
    if muertos:  # dispositivos que ya no existen: se olvidan
        DispositivoApple.objects.filter(push_token__in=muertos).delete()


def preparar_apple(cuenta: CuentaFidelizacion) -> tuple[PaseWallet, str]:
    """Registra el pase de Apple, comprueba que se puede firmar y devuelve el token de descarga."""
    campania = services.campania_activa()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    cfg = _config_apple()
    pase, _ = PaseWallet.objects.get_or_create(
        cuenta=cuenta, plataforma=PaseWallet.Plataforma.APPLE, defaults={"pase_id": nuevo_pase_id()},
    )
    PaseWallet.objects.filter(pk=pase.pk, estado_sync=PaseWallet.Sync.SIN_EMITIR).update(
        estado_sync=PaseWallet.Sync.PENDIENTE)
    pase.refresh_from_db()
    cuenta.refresh_from_db()
    campania = services.campania_activa()
    if campania is None:
        raise SorteoError("campania_inactiva", "El sorteo aún no está activo.", 409)
    try:
        wallet_apple.generar_pkpass(cfg, estado_tarjeta(cuenta, campania, pase.pase_id))
    except ValueError as exc:
        _registrar_fallo(pase, cuenta, exc)
        raise SorteoError("wallet_error", "No pudimos preparar tu tarjeta. Prueba de nuevo.", 503) from exc

    PaseWallet.objects.filter(pk=pase.pk, actualizado_en__isnull=True).update(actualizado_en=timezone.now())
    _completar_publicacion(pase)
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
    return pkpass_de(pase)


def resincronizar_si_existe(cuenta: CuentaFidelizacion) -> None:
    """Vuelve a publicar los pases de la cuenta tras un cambio hecho por el Paseo.

    Se usa al revocar el código (cambia el QR) y al bloquear o desbloquear la cuenta (el pase pasa a INACTIVE o
    vuelve a ACTIVE). Un fallo con Google o Apple no debe impedir el cambio: el pase queda en ERROR o PENDIENTE.
    """
    notificar_cambio_apple(cuenta)
    if not cuenta.pases.filter(plataforma=PaseWallet.Plataforma.GOOGLE).exists():
        return
    try:
        publicar_google(cuenta, entre_sorteos=True)
    except SorteoError as exc:
        logger.warning("No se pudo actualizar el pase de la cuenta %s: %s", cuenta.pk, exc.codigo)


# --- Cambio de sorteo: actualización de todos los pases en segundo plano ------------------------------
# Lanzar, pausar o cerrar una campaña cambia lo que muestran TODOS los pases. Nunca se publican dentro de
# la petición del admin (serían miles de llamadas a Google): se marcan PENDIENTE y el trabajador
# `python manage.py sincronizar_pases --continuo` los actualiza por lotes.

def marcar_pases_pendientes() -> int:
    """Marca para actualizar todos los pases ya emitidos. Devuelve cuántos."""
    return PaseWallet.objects.encolar()


def procesar_pendientes(lote: int = 100, por_segundo: float = 0) -> int:
    """Actualiza hasta `lote` pases PENDIENTE cuyo turno ya llegó (Google: se publica; Apple: aviso al iPhone).

    - `por_segundo` (> 0) limita el ritmo de llamadas a Google, para no pasar su cuota.
    - Fallo pasajero: el pase vuelve a la cola con espera (ver _registrar_fallo); permanente: ERROR.
    - Si Google responde 429, corta la tanda y lanza GoogleSaturado para que el trabajador pause.
    Devuelve cuántos procesó.
    """
    turno = Q(proximo_intento__isnull=True) | Q(proximo_intento__lte=timezone.now())
    pases = list(PaseWallet.objects.filter(turno, estado_sync=PaseWallet.Sync.PENDIENTE)
                 .select_related("cuenta").order_by("pk")[:lote])
    intervalo = 1 / por_segundo if por_segundo > 0 else 0
    for pase in pases:
        if pase.plataforma == PaseWallet.Plataforma.APPLE:
            try:
                notificar_cambio_apple(pase.cuenta, estricto=True)
            except (wallet_apple.APNsError, SorteoError, WalletNoConfigurado) as exc:
                _registrar_fallo(pase, pase.cuenta, exc)
            else:
                _completar_publicacion(pase)
            continue
        inicio = time.monotonic()
        try:
            publicar_google(pase.cuenta, entre_sorteos=True)
        except SorteoError as exc:
            causa = exc.__cause__
            if isinstance(causa, WalletErrorAPI) and causa.limite_de_google:
                raise GoogleSaturado(_espera_cola(1, causa.reintentar_en)) from exc
            if not isinstance(causa, (WalletErrorAPI, RequestException, ValueError)):
                # Faltó configuración o campaña (publicar_google no llegó a Google): no se arregla esperando.
                PaseWallet.objects.filter(pk=pase.pk, version_cambios=pase.version_cambios,
                                         estado_sync=PaseWallet.Sync.PENDIENTE).update(
                    estado_sync=PaseWallet.Sync.ERROR, ultimo_error=exc.mensaje[:300], proximo_intento=None)
        if intervalo:
            time.sleep(max(0.0, intervalo - (time.monotonic() - inicio)))
    return len(pases)
