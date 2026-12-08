"""Servicio web de Apple Wallet (PassKit): así los pases del iPhone se actualizan solos.

Lo llama el iPhone, no la web del Paseo. Rutas fijadas por Apple, bajo `APPLE_WALLET_WEB_SERVICE_URL`
(p. ej. https://<dominio>/api/v1/sorteo/apple):

- POST/DELETE v1/devices/<dispositivo>/registrations/<pass_type>/<serial>  registrar / olvidar
- GET  v1/devices/<dispositivo>/registrations/<pass_type>?passesUpdatedSince=  qué pases cambiaron
- GET  v1/passes/<pass_type>/<serial>  el pase actualizado
- POST v1/log  errores que reporta el iPhone

Las rutas de un pase concreto exigen la cabecera `Authorization: ApplePass <token>` del propio pase.
"""

import hmac
import logging
import re
from datetime import datetime, timezone as tz

from django.http import HttpResponse
from django.utils.http import http_date, parse_http_date_safe
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from fidelizacion.wallet_apple import TIPO_CONTENIDO, token_autenticacion

from . import pase as pases
from .errores import SorteoError
from .models import CuentaFidelizacion, DispositivoApple, PaseWallet, RegistroPaseApple
from .views import _ConLimite

logger = logging.getLogger(__name__)

_DISPOSITIVO = re.compile(r"^[A-Za-z0-9-]{1,128}$")
_PUSH_TOKEN = re.compile(r"^[0-9A-Fa-f]{32,200}$")


def _marca(momento: datetime) -> str:
    """Etiqueta opaca de «última actualización» para Apple: microsegundos desde 1970."""
    return str(int(momento.timestamp() * 1_000_000))


def _desde_marca(texto: str) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(texto) / 1_000_000, tz=tz.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


class _ServicioApple(_ConLimite):
    authentication_classes = []
    permission_classes = [AllowAny]
    renderer_classes = [JSONRenderer]
    throttle_scope = "sorteo_apple"

    def _cfg_o_404(self, pass_type: str):
        """Sin Apple configurado o con otro Pass Type ID, el servicio no existe."""
        try:
            cfg = pases.config_apple()
        except SorteoError as exc:
            raise SorteoError("no_encontrado", "No encontrado.", 404) from exc
        if pass_type != cfg.pass_type_id:
            raise SorteoError("no_encontrado", "No encontrado.", 404)
        return cfg

    def _pase_autenticado(self, request, pass_type: str, serial: str, *, bloqueada_ok: bool = False) -> PaseWallet:
        """El pase del serial, solo si la cabecera trae su token. Cualquier fallo de autenticación = 401.

        `bloqueada_ok`: una cuenta bloqueada todavía puede bajar su pase (llega anulado, `voided`) y dar de baja
        el iPhone, pero no registrar dispositivos nuevos."""
        permitidos = {CuentaFidelizacion.Estado.ACTIVA}
        if bloqueada_ok:
            permitidos.update({CuentaFidelizacion.Estado.BLOQUEADA, CuentaFidelizacion.Estado.BAJA})
        cfg = self._cfg_o_404(pass_type)
        cabecera = request.headers.get("Authorization", "")
        presentado = cabecera[len("ApplePass "):] if cabecera.startswith("ApplePass ") else ""
        if not presentado or not hmac.compare_digest(presentado, token_autenticacion(cfg, serial)):
            raise SorteoError("no_autorizado", "No autorizado.", 401)
        pase = (PaseWallet.objects.select_related("cuenta")
                .filter(pase_id=serial, plataforma=PaseWallet.Plataforma.APPLE).first())
        if pase is None or pase.cuenta.estado not in permitidos:
            raise SorteoError("no_autorizado", "No autorizado.", 401)
        return pase


class RegistroDispositivoView(_ServicioApple):
    def post(self, request, dispositivo, pass_type, serial):
        pase = self._pase_autenticado(request, pass_type, serial)
        push_token = (request.data or {}).get("pushToken", "") if isinstance(request.data, dict) else ""
        if not _DISPOSITIVO.match(dispositivo) or not _PUSH_TOKEN.match(push_token or ""):
            raise SorteoError("datos_invalidos", "Datos inválidos.", 400)
        equipo, _ = DispositivoApple.objects.get_or_create(identificador=dispositivo,
                                                           defaults={"push_token": push_token})
        if equipo.push_token != push_token:  # el iPhone renovó su token
            equipo.push_token = push_token
            equipo.save(update_fields=["push_token"])
        _, creado = RegistroPaseApple.objects.get_or_create(dispositivo=equipo, pase=pase)
        return Response(status=status.HTTP_201_CREATED if creado else status.HTTP_200_OK)

    def delete(self, request, dispositivo, pass_type, serial):
        pase = self._pase_autenticado(request, pass_type, serial, bloqueada_ok=True)
        RegistroPaseApple.objects.filter(dispositivo__identificador=dispositivo, pase=pase).delete()
        DispositivoApple.objects.filter(identificador=dispositivo, registros__isnull=True).delete()
        return Response(status=status.HTTP_200_OK)


class PasesCambiadosView(_ServicioApple):
    def get(self, request, dispositivo, pass_type):
        self._cfg_o_404(pass_type)
        pases_dispositivo = PaseWallet.objects.filter(
            registros_apple__dispositivo__identificador=dispositivo, actualizado_en__isnull=False)
        desde = _desde_marca(request.query_params.get("passesUpdatedSince", ""))
        if desde is not None:
            pases_dispositivo = pases_dispositivo.filter(actualizado_en__gt=desde)
        filas = list(pases_dispositivo.values_list("pase_id", "actualizado_en"))
        if not filas:
            return Response(status=status.HTTP_204_NO_CONTENT)
        return Response({"serialNumbers": [serial for serial, _ in filas],
                         "lastUpdated": _marca(max(momento for _, momento in filas))})


class PaseActualizadoView(_ServicioApple):
    def get(self, request, pass_type, serial):
        pase = self._pase_autenticado(request, pass_type, serial, bloqueada_ok=True)
        modificado = pase.actualizado_en or pase.sincronizado_en
        if modificado is not None:
            visto = parse_http_date_safe(request.headers.get("If-Modified-Since", ""))
            if visto is not None and int(modificado.timestamp()) <= visto:
                return HttpResponse(status=status.HTTP_304_NOT_MODIFIED)
        respuesta = HttpResponse(pases.pkpass_de(pase), content_type=TIPO_CONTENIDO)
        if modificado is not None:
            respuesta["Last-Modified"] = http_date(modificado.timestamp())
        return respuesta


class LogAppleView(_ServicioApple):
    def post(self, request):
        lineas = request.data.get("logs", []) if isinstance(request.data, dict) else []
        for linea in list(lineas)[:20]:  # nunca guardar sin límite lo que manda un cliente
            logger.info("Apple Wallet (dispositivo): %s", str(linea)[:500])
        return Response(status=status.HTTP_200_OK)
