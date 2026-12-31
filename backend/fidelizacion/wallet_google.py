"""Tarjeta del Sorteo Paseo en Google Wallet.

Arma la clase de lealtad «Paseo Aranjuez» y el pase de cada cliente, los crea o
actualiza por la API de Google Wallet y firma el enlace «Agregar a Google Wallet».
Usa el emisor de ThinkUSoft con la marca del Paseo (ver la nota de Obsidian
«Sorteo Paseo (fidelización con Wallet)»).

Configuración por variables de entorno (nunca en git):
- GOOGLE_WALLET_ISSUER_ID: número del emisor en la consola de Google Pay & Wallet.
- GOOGLE_WALLET_KEY_PATH: ruta al JSON de la cuenta de servicio, fuera del repo.
- GOOGLE_WALLET_LOGO_URL: logo público por HTTPS, cuadrado (ideal 660×660, PNG o JPG).
- GOOGLE_WALLET_LOGO_ANCHO_URL: logo ancho del encabezado (opcional, ideal 1280×400).
- GOOGLE_WALLET_HERO_URL: banner público por HTTPS (opcional, ideal 1032×336).
- GOOGLE_WALLET_SITIO_URL: web del Paseo (opcional).
- GOOGLE_WALLET_REGLAS_URL: página con las reglas del sorteo (opcional).
- GOOGLE_WALLET_BANNER_BASE_URL: URL https pública de este backend hasta
  «/api/v1/sorteo-paseo/wallet/banner» (opcional). Si está, cada pase lleva su
  banner de progreso; si no, se usa el banner fijo de GOOGLE_WALLET_HERO_URL.
- GOOGLE_WALLET_CLASE: sufijo de la clase (por defecto «paseo_sorteo»).

El pase solo lleva el código opaco del cliente, montos, puntos y, si se pasa,
su primer nombre. Nunca correo, celular ni en qué local compró.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import jwt
import requests

from .wallet_banner import firmar_banner

logger = logging.getLogger(__name__)

URL_GUARDAR = "https://pay.google.com/gp/v/save/"
URL_API = "https://walletobjects.googleapis.com/walletobjects/v1"
URL_TOKEN = "https://oauth2.googleapis.com/token"
ALCANCE = "https://www.googleapis.com/auth/wallet_object.issuer"
# Azul del Paseo Aranjuez: el pase se queda en este azul aunque la web use «Cielo y lima» (decisión 2026-12-06).
COLOR_FONDO = "#0B1F3A"
_ID_VALIDO = re.compile(r"^[A-Za-z0-9._-]+$")

# Reintentos ante rate-limit (429) o fallos transitorios de Google (5xx) o de red.
# A escala (decenas de miles de pases) esto evita que un pico de 429 tumbe las
# actualizaciones: respeta Retry-After y, si no viene, usa backoff exponencial.
REINTENTOS_MAX = 4
ESTADOS_REINTENTABLES = frozenset({429, 500, 502, 503, 504})
ESPERA_BASE_SEGUNDOS = 1.0
ESPERA_MAX_SEGUNDOS = 30.0


class WalletNoConfigurado(RuntimeError):
    """Faltan el emisor, la llave o el logo en las variables de entorno."""


class WalletErrorAPI(RuntimeError):
    """Google Wallet respondió con un error.

    `estado` es el código HTTP (None si no hubo respuesta: red o plazo agotado). Un error *transitorio*
    (429, 5xx, red) se arregla esperando: el trabajador deja el pase en la cola en vez de darlo por fallido.
    `reintentar_en` son los segundos que Google pidió esperar (Retry-After), si los dijo.
    """

    def __init__(self, mensaje: str, *, estado: int | None = None, reintentar_en: float | None = None):
        super().__init__(mensaje)
        self.estado = estado
        self.reintentar_en = reintentar_en

    @property
    def transitorio(self) -> bool:
        return self.estado is None or self.estado in ESTADOS_REINTENTABLES

    @property
    def limite_de_google(self) -> bool:
        """Google dijo «demasiadas solicitudes»: hay que bajar el ritmo de todos, no solo de este pase."""
        return self.estado == 429


def _retry_after(respuesta) -> float | None:
    valor = respuesta.headers.get("Retry-After") if respuesta is not None else None
    try:
        return float(valor) if valor else None
    except ValueError:
        return None  # también puede venir como fecha HTTP


@dataclass(frozen=True)
class ConfigWallet:
    issuer_id: str
    email_cuenta: str
    llave_privada: str
    logo_url: str
    clase: str = "paseo_sorteo"
    hero_url: str = ""
    logo_ancho_url: str = ""
    sitio_url: str = ""
    reglas_url: str = ""
    banner_base_url: str = ""

    @property
    def clase_id(self) -> str:
        return f"{self.issuer_id}.{self.clase}"

    def objeto_id(self, codigo: str) -> str:
        if not _ID_VALIDO.match(codigo):
            raise ValueError("El código del pase solo admite letras, números, punto, guion y guion bajo.")
        return f"{self.issuer_id}.{codigo}"


@dataclass(frozen=True)
class EstadoTarjeta:
    """Lo que se ve en el pase. Montos en Bs enteros."""

    codigo: str  # código opaco y revocable del QR, ej. PA-7K3M9X
    puntos: int
    participaciones: int
    faltan_bs: int
    pendientes: int
    fecha_sorteo: str  # texto ya formateado, ej. «20 dic»
    primer_nombre: str = ""  # opcional; solo el primer nombre
    # Identificador estable del pase en Google. Si se deja vacío se usa el código del QR (pases de prueba).
    # Con `pase_id`, revocar el código del QR no obliga a volver a guardar la tarjeta.
    pase_id: str = ""
    # Bs de compra por punto, ya formateado («200», «150,50»): sale de la campaña, nunca fijo.
    bs_por_punto: str = "200"
    # False si la cuenta está bloqueada: el pase se publica INACTIVE para que no parezca una tarjeta válida.
    activo: bool = True
    # Mensaje para el cliente cuando el sorteo no está activo (en pausa o terminado). Vacío si está activo.
    aviso: str = ""
    # Mensajes del Paseo que se ven en el detalle de la tarjeta: (id, título, texto), el más nuevo primero.
    mensajes: tuple = ()
    # Tickets numerados válidos de la campaña («N-000001»...), en orden. Cada uno entra al sorteo final.
    tickets: tuple = ()
    # Mínimo por factura de la campaña (0 = sin mínimo); no es la meta por ticket.
    monto_minimo_compra: str = "0"
    # Botón «Sube tus facturas»: abre la tarjeta ya iniciada (solo para ver y subir facturas). Vacío = sin botón.
    enlace_subir: str = ""

    @property
    def id_pase(self) -> str:
        return self.pase_id or self.codigo


def _https_opcional(valor: str, nombre: str) -> str:
    valor = (valor or "").strip()
    if valor and not valor.startswith("https://"):
        raise WalletNoConfigurado(f"{nombre} debe ser una URL https.")
    return valor


def cargar_config(entorno=None) -> ConfigWallet:
    entorno = os.environ if entorno is None else entorno
    issuer = (entorno.get("GOOGLE_WALLET_ISSUER_ID") or "").strip()
    ruta = (entorno.get("GOOGLE_WALLET_KEY_PATH") or "").strip()
    logo = (entorno.get("GOOGLE_WALLET_LOGO_URL") or "").strip()
    faltan = [n for n, v in (("GOOGLE_WALLET_ISSUER_ID", issuer), ("GOOGLE_WALLET_KEY_PATH", ruta),
                             ("GOOGLE_WALLET_LOGO_URL", logo)) if not v]
    if faltan:
        raise WalletNoConfigurado("Faltan variables: " + ", ".join(faltan))
    if not issuer.isdigit():
        raise WalletNoConfigurado("GOOGLE_WALLET_ISSUER_ID debe ser solo números.")
    _https_opcional(logo, "GOOGLE_WALLET_LOGO_URL")
    archivo = Path(ruta)
    if not archivo.is_file():
        raise WalletNoConfigurado(f"No existe el archivo de la llave: {archivo}")
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    if not datos.get("client_email") or not datos.get("private_key"):
        raise WalletNoConfigurado("El JSON no parece una llave de cuenta de servicio.")
    clase = (entorno.get("GOOGLE_WALLET_CLASE") or "paseo_sorteo").strip()
    if not _ID_VALIDO.match(clase):
        raise WalletNoConfigurado("GOOGLE_WALLET_CLASE solo admite letras, números, punto, guion y guion bajo.")
    return ConfigWallet(
        issuer_id=issuer, email_cuenta=datos["client_email"], llave_privada=datos["private_key"],
        logo_url=logo, clase=clase,
        logo_ancho_url=_https_opcional(entorno.get("GOOGLE_WALLET_LOGO_ANCHO_URL", ""),
                                       "GOOGLE_WALLET_LOGO_ANCHO_URL"),
        hero_url=_https_opcional(entorno.get("GOOGLE_WALLET_HERO_URL", ""), "GOOGLE_WALLET_HERO_URL"),
        sitio_url=_https_opcional(entorno.get("GOOGLE_WALLET_SITIO_URL", ""), "GOOGLE_WALLET_SITIO_URL"),
        reglas_url=_https_opcional(entorno.get("GOOGLE_WALLET_REGLAS_URL", ""), "GOOGLE_WALLET_REGLAS_URL"),
        banner_base_url=_https_opcional(entorno.get("GOOGLE_WALLET_BANNER_BASE_URL", ""),
                                        "GOOGLE_WALLET_BANNER_BASE_URL").rstrip("/"),
    )


def _texto(valor: str) -> dict:
    return {"defaultValue": {"language": "es", "value": valor}}


def _imagen(url: str, descripcion: str) -> dict:
    return {"sourceUri": {"uri": url}, "contentDescription": _texto(descripcion)}


def _campo(id_modulo: str) -> dict:
    return {"fields": [{"fieldPath": f"object.textModulesData['{id_modulo}']"}]}


def clase_lealtad(cfg: ConfigWallet) -> dict:
    clase = {
        "id": cfg.clase_id,
        "issuerName": "Paseo Aranjuez",
        "programName": "Sorteo Paseo",
        "programLogo": _imagen(cfg.logo_url, "Logo de Paseo Aranjuez"),
        "hexBackgroundColor": COLOR_FONDO,
        "reviewStatus": "UNDER_REVIEW",
        "countryCode": "BO",
        "localizedIssuerName": _texto("Paseo Aranjuez"),
        "localizedProgramName": _texto("Sorteo Paseo"),
        "multipleDevicesAndHoldersAllowedStatus": "ONE_USER_ALL_DEVICES",
        # Frente de la tarjeta. Al personalizar las filas, Google deja de mostrar los
        # puntos por su cuenta, así que van explícitos en la primera fila.
        "classTemplateInfo": {
            "cardTemplateOverride": {
                "cardRowTemplateInfos": [
                    {"twoItems": {
                        "startItem": {"firstValue": _campo("puntos")},
                        "endItem": {"firstValue": _campo("participaciones")},
                    }},
                    {"threeItems": {
                        "startItem": {"firstValue": _campo("faltan")},
                        "middleItem": {"firstValue": _campo("pendientes")},
                        "endItem": {"firstValue": _campo("sorteo")},
                    }},
                ],
            },
        },
    }
    if cfg.logo_ancho_url:
        # Reemplaza al logo redondo + nombre en el encabezado de la tarjeta.
        clase["wideProgramLogo"] = _imagen(cfg.logo_ancho_url, "Paseo Aranjuez 360")
    if cfg.hero_url:
        clase["heroImage"] = _imagen(cfg.hero_url, "Paseo Aranjuez")
    enlaces = []
    if cfg.sitio_url:
        enlaces.append({"id": "sitio", "uri": cfg.sitio_url, "description": "Paseo Aranjuez"})
    if cfg.reglas_url:
        enlaces.append({"id": "reglas", "uri": cfg.reglas_url, "description": "Reglas del sorteo"})
    if enlaces:
        clase["linksModuleData"] = {"uris": enlaces}
    return clase


# Tope de seguridad del texto «Tus tickets»: con los seguidos agrupados («N-000501 al N-000510») entran todos los de
# una cuenta normal; solo si alguien tuviera cientos de tickets sueltos se resume el final (Google recomienda textos
# cortos y el pase tiene que seguir liviano).
TEXTO_TICKETS_MAXIMO = 1500


def plural(n: int, singular: str, plural_: str) -> str:
    return f"{n} {singular if n == 1 else plural_}"


def _grupos_seguidos(tickets: tuple) -> list[tuple[str, int]]:
    """Agrupa los números seguidos: («N-000001 al N-000004», 4). Dos seguidos se escriben uno por uno."""
    grupos: list[list[str]] = []
    anterior = None
    for t in tickets:
        prefijo, _, numero = t.rpartition("-")
        actual = (prefijo, len(numero), int(numero)) if numero.isdigit() else None
        if grupos and actual and anterior and actual[:2] == anterior[:2] and actual[2] == anterior[2] + 1:
            grupos[-1].append(t)
        else:
            grupos.append([t])
        anterior = actual
    salida: list[tuple[str, int]] = []
    for g in grupos:
        if len(g) >= 3:
            salida.append((f"{g[0]} al {g[-1]}", len(g)))
        else:
            salida.extend((t, 1) for t in g)
    return salida


def texto_tickets(tickets: tuple) -> str:
    """Todos los tickets de la cuenta: «N-000001 al N-000004, N-000009»."""
    if not tickets:
        return "Todavía no tienes tickets."
    partes: list[str] = []
    mostrados = 0
    for texto, cuantos in _grupos_seguidos(tickets):
        if partes and len(", ".join(partes + [texto])) > TEXTO_TICKETS_MAXIMO:
            break
        partes.append(texto)
        mostrados += cuantos
    resto = len(tickets) - mostrados
    visibles = ", ".join(partes)
    return f"{visibles} y {resto} más (los ves todos en tu tarjeta web)." if resto > 0 else visibles


def como_participar(bs_por_punto: str) -> str:
    return (f"Cada Bs {bs_por_punto} en facturas aprobadas es 1 ticket para el sorteo; lo que sobra se acumula. "
            "Valida tus facturas en recepción del Paseo o súbelas desde tu tarjeta web.")


def objeto_lealtad(cfg: ConfigWallet, estado: EstadoTarjeta) -> dict:
    pendientes = plural(estado.pendientes, "factura", "facturas")
    objeto = {
        "id": cfg.objeto_id(estado.id_pase),
        "classId": cfg.clase_id,
        "state": "ACTIVE" if estado.activo else "INACTIVE",
        "accountId": estado.codigo,
        # Los id de los módulos no cambian (la plantilla de la clase los usa); cambian los títulos.
        "loyaltyPoints": {"label": "Tickets", "balance": {"int": estado.puntos}},
        "textModulesData": [
            {"id": "puntos", "header": "Tickets", "body": str(estado.puntos)},
            {"id": "participaciones", "header": "Último ticket",
             "body": estado.tickets[-1] if estado.tickets else "Aún no"},
            {"id": "faltan", "header": "Te faltan", "body": "—" if estado.aviso else f"Bs {estado.faltan_bs}"},
            {"id": "pendientes", "header": "Por revisar", "body": pendientes},
            {"id": "sorteo", "header": "Sorteo", "body": estado.fecha_sorteo},
            {"id": "tickets", "header": "Tus tickets", "body": texto_tickets(estado.tickets)},
            {"id": "como", "header": "Cómo participar", "body": como_participar(estado.bs_por_punto)},
        ],
        "barcode": {"type": "QR_CODE", "value": estado.codigo, "alternateText": estado.codigo},
    }
    if estado.aviso:
        objeto["textModulesData"].insert(0, {"id": "aviso", "header": "Aviso", "body": estado.aviso})
    if estado.enlace_subir:
        objeto["linksModuleData"] = {"uris": [{"id": "subir", "uri": estado.enlace_subir,
                                               "description": "Sube tus facturas"}]}
    if estado.mensajes:
        # Sin sonido: el aviso con sonido lo da `agregar_mensaje` una sola vez. Van en cada publicación porque
        # actualizar el pase reemplaza la lista de mensajes.
        objeto["messages"] = [mensaje_google(*m, avisar=False) for m in estado.mensajes]
    nombre = (estado.primer_nombre or "").strip().split(" ")[0]
    if nombre:
        objeto["accountName"] = nombre
    if cfg.banner_base_url:
        # Banner de progreso propio de este cliente; reemplaza al banner fijo de la clase.
        token = firmar_banner(estado.puntos, estado.faltan_bs, estado.participaciones, estado.fecha_sorteo,
                              estado.bs_por_punto, estado.monto_minimo_compra)
        objeto["heroImage"] = _imagen(f"{cfg.banner_base_url}/{token}.png",
                                      f"{plural(estado.puntos, 'ticket', 'tickets')}, "
                                      + (f"sorteo: {estado.fecha_sorteo.lower()}" if estado.aviso
                                         else f"te faltan Bs {estado.faltan_bs} para el siguiente"))
    return objeto


def mensaje_google(mensaje_id: str, titulo: str, texto: str, *, avisar: bool) -> dict:
    """Mensaje del pase. `TEXT_AND_NOTIFY` además suena en el teléfono (Google: 3 por pase cada 24 h)."""
    return {"id": mensaje_id, "header": titulo, "body": texto,
            "messageType": "TEXT_AND_NOTIFY" if avisar else "TEXT"}


# Valor de `notifyPreference` para que Google avise al cambiar los puntos (solo `loyaltyPoints.balance` y
# `secondaryLoyaltyPoints.balance` disparan el aviso). Es de esa sola petición: hay que mandarlo cada vez.
AVISAR_AL_ACTUALIZAR = "NOTIFY_ON_UPDATE"


def enlace_guardar(cfg: ConfigWallet, estado: EstadoTarjeta, origenes: list[str] | None = None,
                   ahora: int | None = None) -> str:
    """Enlace con la clase y el pase completos dentro del JWT (sirve sin llamar a la API).

    Ojo: si la clase o el pase ya existen en Google, el enlace NO los actualiza.
    Para eso se usa ClienteWallet.publicar() y después enlace_guardar_existente().
    """
    return _firmar(cfg, {"loyaltyClasses": [clase_lealtad(cfg)],
                         "loyaltyObjects": [objeto_lealtad(cfg, estado)]}, origenes, ahora)


def enlace_guardar_existente(cfg: ConfigWallet, codigo: str, origenes: list[str] | None = None,
                             ahora: int | None = None) -> str:
    """Enlace corto a un pase que ya existe en Google (creado con ClienteWallet).

    `codigo` es el identificador con el que se publicó el pase: su `pase_id` o, si no tiene, el código del QR.
    """
    return _firmar(cfg, {"loyaltyObjects": [{"id": cfg.objeto_id(codigo), "classId": cfg.clase_id}]},
                   origenes, ahora)


def _firmar(cfg: ConfigWallet, carga: dict, origenes, ahora) -> str:
    reclamo = {
        "iss": cfg.email_cuenta,
        "aud": "google",
        "typ": "savetowallet",
        "iat": int(time.time()) if ahora is None else ahora,
        "origins": origenes or [],
        "payload": carga,
    }
    return URL_GUARDAR + jwt.encode(reclamo, cfg.llave_privada, algorithm="RS256")


class ClienteWallet:
    """Crea o actualiza la clase y los pases en Google Wallet."""

    def __init__(self, cfg: ConfigWallet, sesion: requests.Session | None = None, *,
                 reintentos_max: int = REINTENTOS_MAX, espera_max: float = ESPERA_MAX_SEGUNDOS,
                 timeout: float = 20):
        self.cfg = cfg
        self.sesion = sesion or requests.Session()
        # No usar .netrc ni proxies del entorno: solo hablamos con Google con nuestras
        # credenciales (mitiga CVE-2024-47081, fuga de credenciales .netrc en requests).
        self.sesion.trust_env = False
        self.reintentos_max = reintentos_max
        self.espera_max = espera_max
        self.timeout = timeout
        self._fin: float | None = None  # plazo total de la operación en curso (monotonic)
        self.aviso_rechazado = False  # la última publicación pidió aviso y Google no lo aceptó
        self._token = ""
        self._vence = 0.0

    @contextmanager
    def plazo(self, segundos: float):
        """Limita el tiempo total (todas las llamadas y reintentos) de lo que se haga dentro.

        Dentro de una petición web no se puede esperar 30 s a Google: con muchos usuarios
        los procesos del servidor quedarían bloqueados y se caería todo el sitio.
        """
        anterior, self._fin = self._fin, time.monotonic() + segundos
        try:
            yield self
        finally:
            self._fin = anterior

    def _restante(self) -> float | None:
        return None if self._fin is None else self._fin - time.monotonic()

    def _espera_reintento(self, intento: int, respuesta) -> float:
        """Segundos a esperar: respeta Retry-After de Google; si no, backoff exponencial con jitter."""
        if respuesta is not None:
            retry_after = respuesta.headers.get("Retry-After")
            if retry_after:
                try:
                    return min(float(retry_after), self.espera_max)
                except ValueError:
                    pass  # también puede venir como fecha HTTP; caemos al backoff
        base = min(ESPERA_BASE_SEGUNDOS * (2 ** intento), self.espera_max)
        return base + random.uniform(0, base * 0.25)

    def _puede_esperar(self, espera: float) -> bool:
        restante = self._restante()
        return restante is None or espera < restante

    def _solicitar(self, metodo: str, url: str, **kwargs):
        """HTTP con reintentos ante 429/5xx y errores de red, dentro del plazo si lo hay."""
        enviar = getattr(self.sesion, metodo.lower())  # .get / .post / .put
        respuesta = None
        for intento in range(self.reintentos_max + 1):
            restante = self._restante()
            if restante is not None and restante <= 0:
                raise WalletErrorAPI("Google Wallet tardó demasiado en responder.")
            kwargs["timeout"] = self.timeout if restante is None else min(self.timeout, restante)
            ultimo = intento == self.reintentos_max
            try:
                respuesta = enviar(url, **kwargs)
            except requests.RequestException as exc:
                espera = self._espera_reintento(intento, None)
                if ultimo or not self._puede_esperar(espera):
                    raise WalletErrorAPI(f"No se pudo contactar Google Wallet: {exc}") from exc
                time.sleep(espera)
                continue
            if respuesta.status_code in ESTADOS_REINTENTABLES and not ultimo:
                espera = self._espera_reintento(intento, respuesta)
                if self._puede_esperar(espera):
                    time.sleep(espera)
                    continue
            return respuesta
        return respuesta

    def _cabeceras(self) -> dict:
        if time.time() > self._vence - 60:
            ahora = int(time.time())
            asercion = jwt.encode({"iss": self.cfg.email_cuenta, "scope": ALCANCE, "aud": URL_TOKEN,
                                   "iat": ahora, "exp": ahora + 3600},
                                  self.cfg.llave_privada, algorithm="RS256")
            r = self._solicitar("POST", URL_TOKEN, data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": asercion})
            if r.status_code != 200:
                raise WalletErrorAPI(f"No se obtuvo el token de Google ({r.status_code}).",
                                     estado=r.status_code, reintentar_en=_retry_after(r))
            datos = r.json()
            self._token = datos["access_token"]
            self._vence = time.time() + int(datos.get("expires_in", 3600))
        return {"Authorization": f"Bearer {self._token}"}

    def _guardar(self, recurso: str, cuerpo: dict, al_actualizar: dict | None = None) -> dict:
        """Crea el recurso o, si ya existe, lo reemplaza con el contenido nuevo.

        `al_actualizar`: campos que solo van al reemplazar (el pedido de aviso). Si Google los rechaza, el pase se
        actualiza igual sin ellos: un aviso que no suena nunca debe dejar los puntos sin actualizar."""
        url = f"{URL_API}/{recurso}"
        r = self._solicitar("GET", f"{url}/{cuerpo['id']}", headers=self._cabeceras())
        if r.status_code == 404:
            r = self._solicitar("POST", url, json=cuerpo, headers=self._cabeceras())
        elif r.status_code == 200:
            destino = f"{url}/{cuerpo['id']}"
            r = self._solicitar("PUT", destino, json={**cuerpo, **(al_actualizar or {})}, headers=self._cabeceras())
            if al_actualizar and 400 <= r.status_code < 500 and r.status_code not in (401, 403, 404, 429):
                logger.warning("Google rechazó el aviso del pase %s (%s): se actualiza sin aviso.",
                               cuerpo["id"], r.status_code)
                self.aviso_rechazado = True
                r = self._solicitar("PUT", destino, json=cuerpo, headers=self._cabeceras())
        if r.status_code not in (200, 201):
            raise WalletErrorAPI(f"Google Wallet rechazó {recurso} ({r.status_code}): {r.text[:300]}",
                                 estado=r.status_code, reintentar_en=_retry_after(r))
        return r.json()

    def publicar_clase(self) -> dict:
        return self._guardar("loyaltyClass", clase_lealtad(self.cfg))

    def publicar_pase(self, estado: EstadoTarjeta, *, avisar: bool = False) -> dict:
        """Crea o actualiza el pase; Google lo refresca solo en los teléfonos que lo tienen.

        `avisar`: además, que suene en el teléfono (para cuando suben los puntos)."""
        extra = {"notifyPreference": AVISAR_AL_ACTUALIZAR} if avisar else None
        self.aviso_rechazado = False
        return self._guardar("loyaltyObject", objeto_lealtad(self.cfg, estado), extra)

    def agregar_mensaje(self, id_pase: str, mensaje_id: str, titulo: str, texto: str, *, avisar: bool) -> dict:
        """Agrega un mensaje del Paseo al pase (y, con `avisar`, una notificación en el teléfono)."""
        objeto = self.cfg.objeto_id(id_pase)
        r = self._solicitar("POST", f"{URL_API}/loyaltyObject/{objeto}/addMessage",
                            json={"message": mensaje_google(mensaje_id, titulo, texto, avisar=avisar)},
                            headers=self._cabeceras())
        if r.status_code != 200:
            raise WalletErrorAPI(f"Google Wallet rechazó el mensaje ({r.status_code}): {r.text[:300]}",
                                 estado=r.status_code, reintentar_en=_retry_after(r))
        return r.json()
