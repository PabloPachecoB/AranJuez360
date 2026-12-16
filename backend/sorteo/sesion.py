"""Sesión del titular de una tarjeta.

No es un `Usuario` ni lleva rol: es un token firmado con el id de la cuenta y su `version_sesion`. Recuperar la
cuenta sube esa versión y deja sin efecto las sesiones anteriores. Solo se declara en las vistas del titular,
así que nunca sirve para los paneles de admin, negocio o caja.
"""

from django.conf import settings
from django.core import signing
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .errores import SorteoError
from .models import CuentaFidelizacion

SAL = "sorteo.sesion"
ESQUEMA = "Tarjeta"


# Sesión abierta desde el botón del Wallet: solo sirve para ver la tarjeta y subir facturas
# (no para cambiar datos ni dar de baja). Ver `EsTitularCompleto`.
ALCANCE_FACTURAS = "f"
SAL_WALLET = "sorteo.wallet"
# Cuánto dura la sesión que da el botón «Sube tus facturas» del Wallet (la completa dura SORTEO_SESION_DIAS).
SESION_WALLET_HORAS = 24


def emitir_sesion(cuenta: CuentaFidelizacion, alcance: str = "") -> str:
    datos = {"c": cuenta.pk, "v": cuenta.version_sesion}
    if alcance:
        datos["a"] = alcance
    return signing.dumps(datos, salt=SAL)


def _datos_de_token(token: str) -> tuple[CuentaFidelizacion | None, str]:
    """(cuenta, alcance) si la firma, el vencimiento y la versión de sesión son válidos (sea cual sea su estado)."""
    try:
        datos = signing.loads(token, salt=SAL, max_age=settings.SORTEO_SESION_DIAS * 86400)
        cuenta = CuentaFidelizacion.objects.get(pk=datos["c"])
    except (signing.BadSignature, KeyError, TypeError, CuentaFidelizacion.DoesNotExist):
        return None, ""
    if cuenta.version_sesion != datos["v"]:
        return None, ""
    alcance = str(datos.get("a", ""))
    if alcance:
        # La sesión limitada del Wallet dura poco: el botón la vuelve a pedir cuando haga falta.
        try:
            signing.loads(token, salt=SAL, max_age=SESION_WALLET_HORAS * 3600)
        except signing.BadSignature:
            return None, ""
    return cuenta, alcance


def _cuenta_de_token(token: str) -> CuentaFidelizacion | None:
    return _datos_de_token(token)[0]


def cuenta_de_sesion(token: str) -> CuentaFidelizacion | None:
    cuenta = _cuenta_de_token(token)
    return cuenta if cuenta is not None and cuenta.estado == CuentaFidelizacion.Estado.ACTIVA else None


def llave_wallet(cuenta: CuentaFidelizacion, codigo: str) -> str:
    """Llave del botón «Sube tus facturas» del pase. Atada al código del QR: revocarlo la anula (y el pase se
    vuelve a publicar con una nueva). No vence sola, porque el pase vive en el teléfono."""
    return signing.dumps({"c": cuenta.pk, "q": codigo}, salt=SAL_WALLET, compress=True)


def cuenta_de_llave_wallet(llave: str) -> CuentaFidelizacion | None:
    try:
        datos = signing.loads(llave, salt=SAL_WALLET)
        cuenta = CuentaFidelizacion.objects.get(pk=datos["c"], estado=CuentaFidelizacion.Estado.ACTIVA)
    except (signing.BadSignature, KeyError, TypeError, ValueError, CuentaFidelizacion.DoesNotExist):
        return None
    vigente = cuenta.codigos.filter(activo=True, codigo=datos.get("q")).exists()
    return cuenta if vigente else None


class TitularTarjeta:
    """Lo que ve DRF como `request.user` en las vistas del titular."""

    is_authenticated = True
    is_anonymous = False
    is_active = True
    rol = None
    empresa_id = None

    def __init__(self, cuenta: CuentaFidelizacion, alcance: str = ""):
        self.cuenta = cuenta
        self.alcance = alcance  # "" = sesión completa; ALCANCE_FACTURAS = entró con el botón del Wallet


class SesionTarjeta(BaseAuthentication):
    """Cabecera `Authorization: Tarjeta <token>` (el esquema no distingue mayúsculas, como manda HTTP)."""

    def authenticate(self, request):
        cabecera = request.headers.get("Authorization", "")
        esquema, _, token = cabecera.partition(" ")
        if esquema.lower() != ESQUEMA.lower() or not token.strip():
            return None
        cuenta, alcance = _datos_de_token(token.strip())
        if cuenta is None:
            raise AuthenticationFailed({"detail": "Tu sesión venció. Recupera tu tarjeta.", "codigo": "sesion_invalida"})
        if cuenta.estado != CuentaFidelizacion.Estado.ACTIVA:
            raise SorteoError(
                "cuenta_bloqueada", "Tu tarjeta está bloqueada. Pide ayuda en el mostrador.", 403,
            )
        return TitularTarjeta(cuenta, alcance), token

    def authenticate_header(self, request):
        return ESQUEMA
