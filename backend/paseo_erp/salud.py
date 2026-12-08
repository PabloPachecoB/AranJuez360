"""GET /api/v1/salud/: ¿el sistema está listo para atender?

La usa la página de mantenimiento (web/public/mantenimiento.html) para saber cuándo volver sola.
Pública a propósito y sin datos: solo dice sí o no. Revisa la base con una consulta mínima; si no
responde, 503 (sin el detalle del error).
"""

from django.db import connection
from django.http import JsonResponse
from django.views.decorators.http import require_GET


@require_GET
def salud(_request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        respuesta = JsonResponse({"ok": True})
    except Exception:  # noqa: BLE001 — cualquier falla de la base es «todavía no»
        respuesta = JsonResponse({"ok": False}, status=503)
    respuesta["Cache-Control"] = "no-store"
    return respuesta
