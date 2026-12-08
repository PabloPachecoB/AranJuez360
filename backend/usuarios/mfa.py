"""Doble verificación con app (TOTP, RFC 6238): Google Authenticator, Microsoft Authenticator, etc.

- Obligatoria para los administradores del Paseo; el resto de los roles sigue con el código por correo.
- El secreto se guarda cifrado (Fernet, clave derivada de SECRET_KEY): si cambia SECRET_KEY, cada admin
  debe volver a activar su app (`manage.py quitar_mfa correo@...` y entrar de nuevo).
- Un mismo código no sirve dos veces (se recuerda el último paso de 30 s usado).
- Códigos de respaldo: 8 de un solo uso, guardados solo como HMAC, para cuando se pierde el celular.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import CodigoRespaldoMfa, Usuario

EMISOR = "Paseo Aranjuez 360"
PERIODO = 30
DIGITOS = 6
VENTANA = 1  # acepta el código anterior y el siguiente (relojes de celular algo desfasados)
CANTIDAD_RESPALDO = 8
_ALFABETO_RESPALDO = "abcdefghjkmnpqrstuvwxyz23456789"  # sin 0/o, 1/l/i para que no se confundan


class MfaError(Exception):
    """Error que se muestra a la persona como 400."""


def _fernet() -> Fernet:
    clave = hashlib.sha256(("usuarios.mfa:" + settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(clave))


def _cifrar(secreto_b32: str) -> str:
    return _fernet().encrypt(secreto_b32.encode()).decode()


def _descifrar(cifrado: str) -> str:
    try:
        return _fernet().decrypt(cifrado.encode()).decode()
    except InvalidToken as exc:  # SECRET_KEY cambió: hay que volver a activar la app
        raise MfaError("Tu doble verificación debe configurarse de nuevo. Pide ayuda a soporte.") from exc


def codigo_totp(secreto_b32: str, paso: int) -> str:
    """Código de 6 dígitos para un paso de 30 s (HMAC-SHA1, truncado dinámico de RFC 4226)."""
    relleno = "=" * (-len(secreto_b32) % 8)
    clave = base64.b32decode(secreto_b32.upper() + relleno)
    resumen = hmac.new(clave, struct.pack(">Q", paso), hashlib.sha1).digest()
    desfase = resumen[-1] & 0x0F
    numero = struct.unpack(">I", resumen[desfase:desfase + 4])[0] & 0x7FFFFFFF
    return f"{numero % 10 ** DIGITOS:0{DIGITOS}d}"


def _paso_actual() -> int:
    return int(time.time()) // PERIODO


def uri_app(usuario: Usuario, secreto_b32: str) -> str:
    """Enlace otpauth:// que la app lee desde el QR."""
    etiqueta = quote(f"{EMISOR}:{usuario.email}")
    return (f"otpauth://totp/{etiqueta}?secret={secreto_b32}&issuer={quote(EMISOR)}"
            f"&algorithm=SHA1&digits={DIGITOS}&period={PERIODO}")


def _hash_respaldo(codigo: str) -> str:
    normal = codigo.replace("-", "").replace(" ", "").lower()
    return hmac.new(settings.SECRET_KEY.encode(), ("respaldo:" + normal).encode(), hashlib.sha256).hexdigest()


def es_formato_respaldo(codigo: str) -> bool:
    normal = codigo.replace("-", "").replace(" ", "").lower()
    return len(normal) == 10 and all(c in _ALFABETO_RESPALDO for c in normal)


@transaction.atomic
def iniciar(usuario: Usuario) -> dict:
    """Genera un secreto nuevo (aún sin activar) y devuelve lo que la app necesita para el QR."""
    usuario = Usuario.objects.select_for_update().get(pk=usuario.pk)
    if usuario.mfa_activo:
        raise MfaError("Tu doble verificación ya está activa.")
    secreto = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    usuario.mfa_secreto = _cifrar(secreto)
    usuario.mfa_ultimo_paso = None
    usuario.save(update_fields=["mfa_secreto", "mfa_ultimo_paso"])
    return {"secreto": secreto, "uri": uri_app(usuario, secreto)}


def _totp_valido(usuario: Usuario, codigo: str) -> bool:
    """Comprueba el código contra el secreto y consume ese paso (no se puede reusar). Requiere fila bloqueada."""
    if not usuario.mfa_secreto or not (len(codigo) == DIGITOS and codigo.isdigit()):
        return False
    secreto = _descifrar(usuario.mfa_secreto)
    ahora = _paso_actual()
    for paso in range(ahora - VENTANA, ahora + VENTANA + 1):
        if usuario.mfa_ultimo_paso is not None and paso <= usuario.mfa_ultimo_paso:
            continue
        if hmac.compare_digest(codigo_totp(secreto, paso), codigo):
            usuario.mfa_ultimo_paso = paso
            usuario.save(update_fields=["mfa_ultimo_paso"])
            return True
    return False


@transaction.atomic
def activar(usuario: Usuario, codigo: str) -> list[str]:
    """Confirma que la app quedó bien configurada y entrega los códigos de respaldo (se muestran una sola vez)."""
    usuario = Usuario.objects.select_for_update().get(pk=usuario.pk)
    if usuario.mfa_activo:
        raise MfaError("Tu doble verificación ya está activa.")
    if not usuario.mfa_secreto:
        raise MfaError("Primero escanea el código QR.")
    if not _totp_valido(usuario, codigo.strip()):
        raise MfaError("El código no coincide. Revisa que la hora de tu celular sea la automática y prueba de nuevo.")
    usuario.mfa_activo = True
    usuario.save(update_fields=["mfa_activo"])
    return _nuevos_respaldos(usuario)


def _nuevos_respaldos(usuario: Usuario) -> list[str]:
    usuario.codigos_respaldo.all().delete()
    codigos = []
    for _ in range(CANTIDAD_RESPALDO):
        crudo = "".join(secrets.choice(_ALFABETO_RESPALDO) for _ in range(10))
        codigos.append(f"{crudo[:5]}-{crudo[5:]}")
    CodigoRespaldoMfa.objects.bulk_create(
        [CodigoRespaldoMfa(usuario=usuario, codigo_hash=_hash_respaldo(c)) for c in codigos]
    )
    return codigos


def verificar(usuario: Usuario, codigo: str) -> bool:
    """Segundo paso del login: código de la app o, si no, un código de respaldo (se gasta).

    Debe llamarse dentro de una transacción.
    """
    usuario = Usuario.objects.select_for_update().get(pk=usuario.pk)
    codigo = codigo.strip()
    if _totp_valido(usuario, codigo):
        return True
    if es_formato_respaldo(codigo):
        respaldo = usuario.codigos_respaldo.filter(codigo_hash=_hash_respaldo(codigo), usado_en__isnull=True).first()
        if respaldo:
            respaldo.usado_en = timezone.now()
            respaldo.save(update_fields=["usado_en"])
            return True
    return False


@transaction.atomic
def quitar(usuario: Usuario):
    """Apaga la doble verificación (celular perdido). Lo hace una persona desde el servidor."""
    usuario = Usuario.objects.select_for_update().get(pk=usuario.pk)
    usuario.mfa_activo = False
    usuario.mfa_secreto = ""
    usuario.mfa_ultimo_paso = None
    usuario.save(update_fields=["mfa_activo", "mfa_secreto", "mfa_ultimo_paso"])
    usuario.codigos_respaldo.all().delete()
