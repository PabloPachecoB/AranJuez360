"""Tarjeta del Sorteo Paseo en Apple Wallet (iPhone).

Arma el pase `.pkpass` (tipo storeCard) con el mismo contenido que el de Google Wallet y lo firma
con el certificado del Pass Type ID. No usa librerías nuevas: la firma PKCS#7 es de `cryptography`.

Configuración por variables de entorno (nunca en git; certificados y llave fuera del repo):
- APPLE_WALLET_PASS_TYPE_ID: identificador del pase, ej. «pass.bo.paseo.sorteo».
- APPLE_WALLET_TEAM_ID: Team ID de la cuenta de Apple Developer (10 letras/números).
- APPLE_WALLET_CERT_PATH: certificado del Pass Type ID (el `pass.cer` de Apple, DER o PEM).
- APPLE_WALLET_KEY_PATH: llave privada con la que se pidió ese certificado (PEM).
- APPLE_WALLET_KEY_PASSWORD: contraseña de la llave, si tiene (opcional).
- APPLE_WALLET_WWDR_PATH: certificado intermedio «Apple WWDR G4» (público, DER o PEM).
- APPLE_WALLET_IMAGENES_DIR: carpeta con icon.png, icon@2x.png, logo.png… (opcional; reemplaza a las
  del Paseo, que vienen en `imagenes_apple/`).
- APPLE_WALLET_WEB_SERVICE_URL: https del servicio que actualiza los pases (opcional; sin él el
  pase no se actualiza solo).

El pase solo lleva el código opaco del cliente, montos, tickets y, si se pasa, su primer nombre.
Nunca correo, celular ni en qué local compró.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs7

from .wallet_banner import generar_franja_apple
from .wallet_google import EstadoTarjeta, WalletNoConfigurado

TIPO_CONTENIDO = "application/vnd.apple.pkpass"
COLOR_FONDO = "rgb(11, 31, 58)"  # azul del Paseo Aranjuez, igual que el pase de Google (#0B1F3A)
COLOR_TEXTO = "rgb(255, 255, 255)"
COLOR_ETIQUETA = "rgb(176, 196, 222)"
_PASS_TYPE = re.compile(r"^pass\.[A-Za-z0-9.-]+$")
_TEAM_ID = re.compile(r"^[A-Z0-9]{10}$")
# Imágenes fijas del pase; las demás de la carpeta se ignoran. La franja (strip) se dibuja para cada cliente.
IMAGENES = ("icon.png", "icon@2x.png", "icon@3x.png", "logo.png", "logo@2x.png", "logo@3x.png")
IMAGENES_PASEO = Path(__file__).resolve().parent / "imagenes_apple"


@dataclass(frozen=True)
class ConfigApple:
    pass_type_id: str
    team_id: str
    certificado: x509.Certificate
    llave: object  # llave privada RSA/EC de cryptography
    wwdr: x509.Certificate
    imagenes: dict  # nombre → bytes
    web_service_url: str = ""
    sitio_url: str = ""
    reglas_url: str = ""
    secreto_tokens: bytes = b""
    ruta_llave: str = ""  # para la conexión TLS con APNs (el certificado se pasa en PEM)
    clave_llave: bytes | None = None


def _leer_certificado(ruta: Path, nombre: str) -> x509.Certificate:
    if not ruta.is_file():
        raise WalletNoConfigurado(f"No existe el archivo de {nombre}: {ruta}")
    datos = ruta.read_bytes()
    try:
        if b"-----BEGIN CERTIFICATE-----" in datos:
            return x509.load_pem_x509_certificate(datos)
        return x509.load_der_x509_certificate(datos)
    except ValueError as exc:
        raise WalletNoConfigurado(f"{nombre} no es un certificado válido.") from exc


def _cargar_imagenes(carpeta: str) -> dict:
    """Ícono y logo del Paseo; los que estén en `carpeta` los reemplazan. Apple exige icon.png."""
    imagenes = {n: (IMAGENES_PASEO / n).read_bytes() for n in IMAGENES}
    if carpeta:
        base = Path(carpeta)
        if not base.is_dir():
            raise WalletNoConfigurado(f"No existe la carpeta de imágenes: {base}")
        propias = {n: (base / n).read_bytes() for n in IMAGENES if (base / n).is_file()}
        for tipo in {n.split(".")[0].split("@")[0] for n in propias}:
            # Un logo propio reemplaza todos los tamaños: si no, el iPhone usaría el @3x del Paseo.
            imagenes = {n: d for n, d in imagenes.items() if not n.startswith(tipo)}
        imagenes.update(propias)
    return imagenes


def _https_opcional(valor: str, nombre: str) -> str:
    valor = (valor or "").strip()
    if valor and not valor.startswith("https://"):
        raise WalletNoConfigurado(f"{nombre} debe ser una URL https.")
    return valor


def cargar_config(entorno=None, secreto: str = "") -> ConfigApple:
    entorno = os.environ if entorno is None else entorno
    valores = {n: (entorno.get(n) or "").strip() for n in (
        "APPLE_WALLET_PASS_TYPE_ID", "APPLE_WALLET_TEAM_ID", "APPLE_WALLET_CERT_PATH",
        "APPLE_WALLET_KEY_PATH", "APPLE_WALLET_WWDR_PATH")}
    faltan = [n for n, v in valores.items() if not v]
    if faltan:
        raise WalletNoConfigurado("Faltan variables: " + ", ".join(faltan))
    if not _PASS_TYPE.match(valores["APPLE_WALLET_PASS_TYPE_ID"]):
        raise WalletNoConfigurado("APPLE_WALLET_PASS_TYPE_ID debe empezar con «pass.».")
    if not _TEAM_ID.match(valores["APPLE_WALLET_TEAM_ID"]):
        raise WalletNoConfigurado("APPLE_WALLET_TEAM_ID debe tener 10 letras mayúsculas o números.")

    certificado = _leer_certificado(Path(valores["APPLE_WALLET_CERT_PATH"]), "el certificado del pase")
    wwdr = _leer_certificado(Path(valores["APPLE_WALLET_WWDR_PATH"]), "el certificado WWDR de Apple")
    ruta_llave = Path(valores["APPLE_WALLET_KEY_PATH"])
    if not ruta_llave.is_file():
        raise WalletNoConfigurado(f"No existe el archivo de la llave: {ruta_llave}")
    clave = (entorno.get("APPLE_WALLET_KEY_PASSWORD") or "").encode() or None
    try:
        llave = serialization.load_pem_private_key(ruta_llave.read_bytes(), password=clave)
    except (ValueError, TypeError) as exc:
        raise WalletNoConfigurado("No se pudo abrir la llave privada (¿contraseña?).") from exc
    if llave.public_key().public_numbers() != certificado.public_key().public_numbers():
        raise WalletNoConfigurado("La llave privada no corresponde al certificado del pase.")

    return ConfigApple(
        pass_type_id=valores["APPLE_WALLET_PASS_TYPE_ID"],
        team_id=valores["APPLE_WALLET_TEAM_ID"],
        certificado=certificado, llave=llave, wwdr=wwdr,
        imagenes=_cargar_imagenes((entorno.get("APPLE_WALLET_IMAGENES_DIR") or "").strip()),
        web_service_url=_https_opcional(entorno.get("APPLE_WALLET_WEB_SERVICE_URL", ""),
                                        "APPLE_WALLET_WEB_SERVICE_URL"),
        sitio_url=_https_opcional(entorno.get("GOOGLE_WALLET_SITIO_URL", ""), "GOOGLE_WALLET_SITIO_URL"),
        reglas_url=_https_opcional(entorno.get("GOOGLE_WALLET_REGLAS_URL", ""), "GOOGLE_WALLET_REGLAS_URL"),
        secreto_tokens=secreto.encode(),
        ruta_llave=str(ruta_llave),
        clave_llave=clave,
    )


def token_autenticacion(cfg: ConfigApple, serial: str) -> str:
    """Token que el iPhone presenta al servicio de actualización. Derivado: no hace falta guardarlo."""
    if not cfg.secreto_tokens:
        raise ValueError("Falta el secreto para los tokens del pase.")
    return hmac.new(cfg.secreto_tokens, f"apple-pass:{serial}".encode(), hashlib.sha256).hexdigest()


def contenido_pase(cfg: ConfigApple, estado: EstadoTarjeta) -> dict:
    """pass.json: lo que se ve en el iPhone (frente y reverso)."""
    serial = estado.id_pase
    if not re.match(r"^[A-Za-z0-9._-]+$", serial):
        raise ValueError("El código del pase solo admite letras, números, punto, guion y guion bajo.")
    from .wallet_google import como_participar, plural, texto_tickets

    pendientes = plural(estado.pendientes, "factura", "facturas")
    nombre = (estado.primer_nombre or "").strip().split(" ")[0]

    # Lo mismo que dibuja la franja, en texto: así también lo lee VoiceOver.
    progreso = f"Te faltan Bs {estado.faltan_bs} para tu siguiente ticket."
    if Decimal(estado.monto_minimo_compra.replace(",", ".")) > 0:
        progreso += f" Cada factura debe ser de Bs {estado.monto_minimo_compra} o más."
    reverso = [
        {"key": "tickets", "label": "Tus tickets", "value": texto_tickets(estado.tickets)},
        {"key": "como", "label": "Cómo participar", "value": como_participar(estado.bs_por_punto)},
        {"key": "codigo", "label": "Tu código", "value": estado.codigo},
    ]
    if estado.aviso:  # sorteo en pausa o terminado: no se invita a completar otro ticket
        reverso.insert(0, {"key": "aviso", "label": "Aviso", "value": estado.aviso})
    else:
        reverso.insert(0, {"key": "progreso", "label": "Tu siguiente ticket", "value": progreso})
    if estado.mensajes:
        # El mensaje más nuevo del Paseo. Al cambiar, el iPhone lo muestra en la pantalla bloqueada (changeMessage).
        _, titulo, texto = estado.mensajes[0]
        reverso.insert(0, {"key": "mensaje", "label": titulo, "value": texto, "changeMessage": "%@"})
    if estado.enlace_subir:
        reverso.insert(0, {"key": "subir", "label": "Sube tus facturas", "value": "Toca aquí para subirlas",
                           "attributedValue": f'<a href="{estado.enlace_subir}">Toca aquí para subirlas</a>'})
    if cfg.sitio_url:
        reverso.append({"key": "sitio", "label": "Paseo Aranjuez", "value": cfg.sitio_url})
    if cfg.reglas_url:
        reverso.append({"key": "reglas", "label": "Reglas del sorteo", "value": cfg.reglas_url})

    tarjeta = {
        "headerFields": [{"key": "puntos", "label": "TICKETS", "value": estado.puntos,
                          "changeMessage": "Ahora tienes %@ tickets para el sorteo."}],
        # Sin primaryFields: Apple los escribe encima de la franja y taparían la barra de progreso.
        "secondaryFields": [
            {"key": "participaciones", "label": "Último ticket",
             "value": estado.tickets[-1] if estado.tickets else "Aún no"},
            {"key": "pendientes", "label": "Por revisar", "value": pendientes},
            # Al cerrar o lanzar un sorteo el iPhone avisa en la pantalla bloqueada («Sorteo: Terminado»).
            {"key": "sorteo", "label": "Sorteo", "value": estado.fecha_sorteo, "changeMessage": "Sorteo: %@"},
        ],
        "backFields": reverso,
    }
    if nombre:
        tarjeta["auxiliaryFields"] = [{"key": "nombre", "label": "Titular", "value": nombre}]

    pase = {
        "formatVersion": 1,
        "passTypeIdentifier": cfg.pass_type_id,
        "teamIdentifier": cfg.team_id,
        "serialNumber": serial,
        "organizationName": "Paseo Aranjuez",
        "description": "Tarjeta del Sorteo Paseo",
        "logoText": "Sorteo",
        "backgroundColor": COLOR_FONDO,
        "foregroundColor": COLOR_TEXTO,
        "labelColor": COLOR_ETIQUETA,
        "sharingProhibited": True,
        "barcodes": [{"format": "PKBarcodeFormatQR", "message": estado.codigo,
                      "messageEncoding": "iso-8859-1", "altText": estado.codigo}],
        "storeCard": tarjeta,
    }
    if not estado.activo:
        # Cuenta bloqueada: el iPhone muestra la tarjeta anulada (equivale al INACTIVE de Google).
        pase["voided"] = True
    if cfg.web_service_url:
        pase["webServiceURL"] = cfg.web_service_url
        pase["authenticationToken"] = token_autenticacion(cfg, serial)
    return pase


def firmar_manifiesto(cfg: ConfigApple, manifiesto: bytes) -> bytes:
    """Firma PKCS#7 separada (DER) del manifest.json, con la cadena WWDR incluida."""
    return (
        pkcs7.PKCS7SignatureBuilder()
        .set_data(manifiesto)
        .add_signer(cfg.certificado, cfg.llave, hashes.SHA256())
        .add_certificate(cfg.wwdr)
        .sign(serialization.Encoding.DER, [pkcs7.PKCS7Options.DetachedSignature, pkcs7.PKCS7Options.Binary])
    )


URL_APNS = "https://api.push.apple.com"
# Respuestas de APNs que significan «este dispositivo ya no existe»: hay que borrar su registro.
_APNS_TOKEN_MUERTO = frozenset({"BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"})


class APNsError(RuntimeError):
    """Fallo de notificación, sin tokens ni respuestas privadas en el mensaje."""

    def __init__(self, *, transitorio, muertos=()):
        super().__init__("No se pudo notificar el cambio a Apple Wallet.")
        self.transitorio = transitorio
        self.muertos = tuple(muertos)


class ClienteAPNs:
    """Avisa a los iPhone que un pase cambió (push vacío). El iPhone luego pide el pase nuevo al servicio.

    Usa el mismo certificado del Pass Type ID. APNs exige HTTP/2, por eso httpx y no requests.
    """

    def __init__(self, cfg: ConfigApple, cliente_http=None, timeout: float = 10.0):
        self.cfg = cfg
        self._http = cliente_http or self._cliente_tls(cfg, timeout)

    @staticmethod
    def _cliente_tls(cfg: ConfigApple, timeout: float):
        import ssl
        import tempfile

        if not cfg.ruta_llave:
            raise WalletNoConfigurado("Falta la llave del pase para los avisos de Apple.")
        contexto = ssl.create_default_context()
        # load_cert_chain solo lee archivos: el certificado (público) va a un temporal en PEM.
        with tempfile.NamedTemporaryFile("wb", suffix=".pem", delete=False) as temporal:
            temporal.write(cfg.certificado.public_bytes(serialization.Encoding.PEM))
        try:
            contexto.load_cert_chain(temporal.name, cfg.ruta_llave, password=cfg.clave_llave)
        finally:
            os.unlink(temporal.name)
        return httpx.Client(http2=True, verify=contexto, timeout=timeout, trust_env=False)

    def avisar(self, push_tokens) -> list[str]:
        """Intenta todos los dispositivos; conserva los fallos para que la cola pueda reintentarlos."""
        muertos = []
        fallos = False
        transitorio = False
        for token in push_tokens:
            try:
                respuesta = self._http.post(f"{URL_APNS}/3/device/{token}", json={},
                                            headers={"apns-topic": self.cfg.pass_type_id, "apns-priority": "5"})
            except httpx.HTTPError:  # un dispositivo o una conexión caída no debe frenar a los demás
                fallos = transitorio = True
                continue
            if respuesta.status_code == 410:
                muertos.append(token)
            elif respuesta.status_code == 400:
                try:
                    motivo = respuesta.json().get("reason", "")
                except ValueError:
                    motivo = ""
                if motivo in _APNS_TOKEN_MUERTO:
                    muertos.append(token)
                else:
                    fallos = True
            elif respuesta.status_code != 200:
                fallos = True
                transitorio = transitorio or respuesta.status_code == 429 or respuesta.status_code >= 500
        if fallos:
            raise APNsError(transitorio=transitorio, muertos=muertos)
        return muertos


def generar_pkpass(cfg: ConfigApple, estado: EstadoTarjeta) -> bytes:
    """El archivo .pkpass completo (zip con pass.json, imágenes, manifest.json y signature)."""
    archivos = {"pass.json": json.dumps(contenido_pase(cfg, estado), ensure_ascii=False).encode("utf-8")}
    archivos.update(cfg.imagenes)
    archivos.update(generar_franja_apple(estado.puntos, estado.faltan_bs, estado.bs_por_punto,
                                         estado.monto_minimo_compra,
                                         estado.fecha_sorteo if estado.aviso else ""))
    manifiesto = json.dumps({n: hashlib.sha1(d).hexdigest() for n, d in archivos.items()},  # noqa: S324 (Apple exige SHA-1)
                            sort_keys=True).encode("utf-8")
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as zipeado:
        for nombre, datos in archivos.items():
            zipeado.writestr(nombre, datos)
        zipeado.writestr("manifest.json", manifiesto)
        zipeado.writestr("signature", firmar_manifiesto(cfg, manifiesto))
    return salida.getvalue()
