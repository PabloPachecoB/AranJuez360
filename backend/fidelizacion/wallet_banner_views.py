"""Sirve el banner de progreso del pase a Google Wallet (ver wallet_banner.py).

Es público a propósito: Google descarga la imagen sin sesión. La URL va firmada,
así que solo se pueden ver banners que el propio backend emitió.
"""

from django.core import signing
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET

from .wallet_banner import generar_banner, leer_banner


@require_GET
def banner_pase(request, token: str):
    try:
        datos = leer_banner(token)
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise Http404("Banner no encontrado.")
    respuesta = HttpResponse(generar_banner(**datos), content_type="image/png")
    # El contenido de una URL nunca cambia (el estado va en la URL).
    respuesta["Cache-Control"] = "public, max-age=31536000, immutable"
    return respuesta
