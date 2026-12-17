"""Cola de correos de tickets: los envía el servicio «correos» (enviar_correos_pendientes), fuera de la petición.

- La compra en recepción ya no espera al servidor de correo (antes ~3 s por compra con tickets).
- Si el envío falla se reintenta con esperas crecientes; si se acabó el cupo propio (CupoCorreoAgotado) espera
  sin gastar intentos, porque los códigos de acceso tienen prioridad.
- Los pendientes de una misma cuenta y campaña salen juntos: varias compras seguidas = un solo correo.
- Un solo trabajador: el «arriendo» (proximo_intento corrido) evita repetir un envío si el proceso se reinicia.
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from paseo_erp.correo import CupoCorreoAgotado

from .models import Campania, CorreoTickets, CuentaFidelizacion

logger = logging.getLogger(__name__)

ESPERAS_MINUTOS = (1, 5, 15, 60, 180, 360)  # tras el último intento fallido se descarta (queda el ticket)
ESPERA_SIN_CUPO = timedelta(minutes=10)
ARRIENDO = timedelta(minutes=10)
GUARDAR_ENVIADOS = timedelta(days=30)


def encolar(cuenta: CuentaFidelizacion, campania: Campania, codigos: list[str]) -> CorreoTickets | None:
    if not codigos:
        return None
    return CorreoTickets.objects.create(cuenta=cuenta, campania=campania, codigos=list(codigos))


def pendientes():
    return CorreoTickets.objects.filter(enviado_en__isnull=True, descartado=False)


def _tomar_grupo():
    """Toma el pendiente más antiguo que ya toca y los demás de su cuenta y campaña; les corre el plazo."""
    ahora = timezone.now()
    with transaction.atomic():
        primero = (pendientes().filter(proximo_intento__lte=ahora).select_for_update(skip_locked=True)
                   .order_by("proximo_intento", "pk").first())
        if primero is None:
            return []
        grupo = list(pendientes().filter(cuenta_id=primero.cuenta_id, campania_id=primero.campania_id)
                     .select_for_update(skip_locked=True).order_by("pk"))
        CorreoTickets.objects.filter(pk__in=[c.pk for c in grupo]).update(proximo_intento=ahora + ARRIENDO)
    return grupo


def procesar(lote: int = 20) -> int:
    """Envía hasta `lote` correos. Devuelve cuántos salieron."""
    from . import tickets

    enviados = 0
    for _ in range(max(1, lote)):
        grupo = _tomar_grupo()
        if not grupo:
            break
        pks = [c.pk for c in grupo]
        codigos = list(dict.fromkeys(codigo for c in grupo for codigo in c.codigos))
        try:
            salio = tickets.enviar(grupo[0].cuenta, grupo[0].campania, codigos)
        except CupoCorreoAgotado:
            CorreoTickets.objects.filter(pk__in=pks).update(proximo_intento=timezone.now() + ESPERA_SIN_CUPO,
                                                            ultimo_error="Sin cupo de correo")
            logger.info("Sin cupo de correo: %s correo(s) de tickets esperan", pendientes().count())
            break
        except Exception as exc:  # noqa: BLE001 - cualquier fallo del envío se reintenta
            intentos = max(c.intentos for c in grupo) + 1
            datos = {"intentos": intentos, "ultimo_error": type(exc).__name__[:120]}
            if intentos > len(ESPERAS_MINUTOS):
                datos["descartado"] = True
                logger.warning("Correo de tickets descartado tras %s intentos (cuenta %s, %s)",
                               intentos, grupo[0].cuenta_id, type(exc).__name__)
            else:
                datos["proximo_intento"] = timezone.now() + timedelta(minutes=ESPERAS_MINUTOS[intentos - 1])
                logger.warning("No salió el correo de tickets de la cuenta %s (%s); se reintenta",
                               grupo[0].cuenta_id, type(exc).__name__)
            CorreoTickets.objects.filter(pk__in=pks).update(**datos)
            continue
        if salio:
            CorreoTickets.objects.filter(pk__in=pks).update(enviado_en=timezone.now(), ultimo_error="")
            enviados += 1
        else:  # cuenta dada de baja o sin correo verificado, tickets anulados: no hay nada que mandar
            CorreoTickets.objects.filter(pk__in=pks).update(descartado=True, ultimo_error="Nada que enviar")
    CorreoTickets.objects.filter(creado_en__lt=timezone.now() - GUARDAR_ENVIADOS).exclude(
        enviado_en__isnull=True, descartado=False).delete()
    return enviados
