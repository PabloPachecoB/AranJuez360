"""Sirve el banner de progreso del pase a Google Wallet (ver wallet_banner.py).

Es público a propósito: Google descarga la imagen sin sesión. La URL va firmada,
así que solo se pueden ver banners que el propio backend emitió.

Como es público, no debe costar CPU por visita: la misma combinación de números se dibuja
una sola vez por proceso (caché acotada) y cada IP tiene un límite de peticiones.
"""

from functools import lru_cache

from django.conf import settings
from django.core import signing
from django.core.cache import caches
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET

from sorteo.red import ip_cliente

from .wallet_banner import generar_banner, leer_banner

# Máximo de banners por minuto por IP (Google los baja una vez por cambio; un abuso repite la URL).
LIMITE_POR_MINUTO = getattr(settings, "WALLET_BANNER_POR_MINUTO", 120)


@lru_cache(maxsize=1024)
def _banner_png(puntos: int, faltan_bs: int, participaciones: int, fecha_sorteo: str, bs_por_punto: str,
                monto_minimo_compra: str) -> bytes:
    return generar_banner(puntos=puntos, faltan_bs=faltan_bs, monto_por_punto=bs_por_punto,
                          participaciones=participaciones, fecha_sorteo=fecha_sorteo,
                          monto_minimo_compra=monto_minimo_compra)


def _dentro_del_limite(request) -> bool:
    cache = caches["sorteo_throttle"]  # compartida por los workers
    clave = f"wallet-banner:{ip_cliente(request)}"
    cache.add(clave, 0, timeout=60)
    try:
        return cache.incr(clave) <= LIMITE_POR_MINUTO
    except ValueError:  # la clave venció entre add e incr
        cache.set(clave, 1, timeout=60)
        return True


@require_GET
def banner_pase(request, token: str):
    try:
        datos = leer_banner(token)
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise Http404("Banner no encontrado.")
    if not _dentro_del_limite(request):
        respuesta = HttpResponse(status=429)
        respuesta["Retry-After"] = "60"
        return respuesta
    respuesta = HttpResponse(_banner_png(**datos), content_type="image/png")
    # El contenido de una URL nunca cambia (el estado va en la URL).
    respuesta["Cache-Control"] = "public, max-age=31536000, immutable"
    return respuesta
