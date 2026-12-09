"""Tickets numerados del sorteo: cada «Bs por punto» aprobados de una cuenta = 1 ticket (N-000001...).

- Se recalculan después de cada compra aprobada o devuelta, dentro de la misma transacción.
- Quien llama debe tener bloqueada la fila de la campaña (select_for_update): así dos aprobaciones a la vez
  nunca toman el mismo número.
- Los números no se reutilizan: si el total baja, se anulan los últimos tickets de esa cuenta.
- Al cliente le llega un correo con sus tickets nuevos (al confirmar la transacción; si falla, queda en el log).
"""

import logging
from decimal import ROUND_FLOOR, Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from .models import Campania, CuentaFidelizacion, TicketSorteo

logger = logging.getLogger(__name__)


def deseados(total: Decimal, bs_por_ticket: Decimal) -> int:
    return int((Decimal(total) / Decimal(bs_por_ticket)).to_integral_value(rounding=ROUND_FLOOR))


def sincronizar(cuenta: CuentaFidelizacion, campania: Campania, *, avisar: bool = True) -> list[TicketSorteo]:
    """Deja la cuenta con tantos tickets válidos como le corresponden. Devuelve los tickets nuevos.

    Requiere transacción abierta y la campaña bloqueada por quien llama. `avisar=False`: sin correo al cliente.
    """
    from . import services

    objetivo = deseados(services.total_aprobado(cuenta, campania), campania.bs_por_punto)
    validos = list(
        TicketSorteo.objects.select_for_update()
        .filter(cuenta=cuenta, campania=campania, estado=TicketSorteo.Estado.VALIDO)
        .order_by("numero")
    )
    if objetivo < len(validos):
        sobran = [t.pk for t in validos[objetivo:]]
        TicketSorteo.objects.filter(pk__in=sobran).update(estado=TicketSorteo.Estado.ANULADO, anulado_en=timezone.now())
        return []
    faltan = objetivo - len(validos)
    if not faltan:
        return []
    # El contador vive en la campaña (bloqueada): números correlativos y sin huecos entre tickets nuevos.
    Campania.objects.filter(pk=campania.pk).update(ultimo_ticket=campania.ultimo_ticket + faltan)
    primero = campania.ultimo_ticket + 1
    campania.ultimo_ticket += faltan
    nuevos = TicketSorteo.objects.bulk_create(
        [TicketSorteo(campania=campania, cuenta=cuenta, numero=n) for n in range(primero, primero + faltan)]
    )
    for t in nuevos:
        t.campania = campania
    if avisar:
        transaction.on_commit(lambda: enviar_correo(cuenta, campania, [t.codigo for t in nuevos]))
    return nuevos


def de_la_cuenta(cuenta: CuentaFidelizacion, campania: Campania | None) -> list[str]:
    if campania is None:
        return []
    return [
        t.codigo for t in TicketSorteo.objects.filter(cuenta=cuenta, campania=campania, estado=TicketSorteo.Estado.VALIDO)
        .select_related("campania").order_by("numero")
    ]


def _html(nombre: str, campania: Campania, codigos: list[str]) -> str:
    filas = "".join(
        f'<div style="display:inline-block;margin:4px;padding:10px 14px;border-radius:10px;background:#f1f4f9;'
        f'font-family:monospace;font-size:20px;font-weight:800;color:#00324b">{escape(c)}</div>'
        for c in codigos
    )
    return f"""
<div style="font-family:Arial,Helvetica,sans-serif;background:#f7f9ff;padding:24px">
  <div style="max-width:440px;margin:auto;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e5e8ee">
    <div style="background:#00324b;padding:20px 24px">
      <span style="color:#f6be3b;font-weight:800;font-size:18px">PASEO ARANJUEZ 360</span>
    </div>
    <div style="padding:24px">
      <p style="color:#181c20;font-size:16px;margin:0 0 8px">Hola, <b>{escape(nombre)}</b>:</p>
      <p style="color:#41474d;font-size:15px;margin:0 0 16px">
        ¡Ya participas en <b>{escape(campania.nombre)}</b>! Estos son tus tickets nuevos:
      </p>
      <div style="text-align:center">{filas}</div>
      <p style="color:#72787e;font-size:13px;margin:20px 0 0">
        Cada Bs {campania.bs_por_punto:.0f} en compras aprobadas es un ticket. Guarda este correo:
        todos tus tickets también están en tu tarjeta del Paseo.
      </p>
    </div>
  </div>
</div>"""


def enviar_correo(cuenta: CuentaFidelizacion, campania: Campania, codigos: list[str]) -> None:
    if not codigos or not cuenta.correo:
        return
    cantidad = "1 ticket nuevo" if len(codigos) == 1 else f"{len(codigos)} tickets nuevos"
    try:
        send_mail(
            subject=f"Tienes {cantidad} para {campania.nombre} - Paseo Aranjuez",
            message=(f"Hola, {cuenta.nombres}:\n\nTus tickets nuevos para {campania.nombre}:\n\n"
                     + "\n".join(f"    {c}" for c in codigos)
                     + f"\n\nCada Bs {campania.bs_por_punto:.0f} en compras aprobadas es un ticket.\n"),
            html_message=_html(cuenta.nombres, campania, codigos),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[cuenta.correo],
        )
    except Exception:  # el ticket ya existe: un correo que no sale no lo anula
        logger.exception("No se pudo enviar el correo de tickets a la cuenta %s", cuenta.pk)
