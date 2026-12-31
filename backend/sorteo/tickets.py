"""Tickets numerados del sorteo: cada «Bs por punto» aprobados de una cuenta = 1 ticket (N-000001...).

- Se recalculan después de cada compra aprobada o devuelta, dentro de la misma transacción.
- Quien llama debe tener bloqueada la fila de la campaña (select_for_update): así dos aprobaciones a la vez
  nunca toman el mismo número.
- Los números no se reutilizan: si el total baja, se anulan los últimos tickets de esa cuenta.
- Al cliente le llega un correo con sus tickets nuevos. Con SORTEO_TICKETS_EN_COLA lo envía el servicio «correos»
  (cola con reintentos, ver cola_correos.py); si no, se envía al confirmar la transacción y un fallo queda en el log.
"""

import logging
from decimal import ROUND_FLOOR, Decimal

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from paseo_erp.correo import remitente_tickets

from .models import Campania, CompraSorteo, CuentaFidelizacion, TicketSorteo

logger = logging.getLogger(__name__)


def deseados(total: Decimal, bs_por_ticket: Decimal) -> int:
    return int((Decimal(total) / Decimal(bs_por_ticket)).to_integral_value(rounding=ROUND_FLOOR))


@transaction.atomic
def sincronizar(cuenta: CuentaFidelizacion, campania: Campania, *, avisar: bool = True) -> list[TicketSorteo]:
    """Deja la cuenta con tantos tickets válidos como le corresponden. Devuelve los tickets nuevos.

    Bloquea la campaña incluso si el llamador trajo una instancia antigua.
    `avisar=False`: sin correo al cliente.
    """
    from . import services

    # No se confía en un contador de una instancia leída antes de otra aprobación.
    # Los llamadores también bloquean la campaña para validar sus reglas.
    campania = Campania.objects.select_for_update().get(pk=campania.pk)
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
        codigos = [t.codigo for t in nuevos]
        if settings.SORTEO_TICKETS_EN_COLA:
            from . import cola_correos

            cola_correos.encolar(cuenta, campania, codigos)  # misma transacción: si la compra queda, el correo también
        else:
            transaction.on_commit(lambda: enviar_correo(cuenta, campania, codigos))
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
    """Envío directo (sin cola): un correo que no sale queda en el log y no se reintenta."""
    try:
        enviar(cuenta, campania, codigos)
    except Exception as exc:  # el ticket ya existe: un correo que no sale no lo anula ni lo vuelve a emitir
        logger.warning("No se pudo enviar el correo de tickets a la cuenta %s (%s)", cuenta.pk, type(exc).__name__)


def enviar(cuenta: CuentaFidelizacion, campania: Campania, codigos: list[str]) -> bool:
    """Envía un correo con los tickets `codigos` que sigan válidos. Si el envío falla, lanza la excepción.

    Devuelve False si no había nada que enviar (cuenta no activa o sin correo verificado, tickets anulados).
    """
    from . import services, tickets_pdf

    if not codigos:
        return False
    # El PDF incluye identidad: solo se envía al correo cuyo titular la verificó.
    cuenta = CuentaFidelizacion.objects.filter(pk=cuenta.pk, estado=CuentaFidelizacion.Estado.ACTIVA,
                                               correo_verificado_en__isnull=False).first()
    if cuenta is None or not cuenta.correo:
        return False
    campania = Campania.objects.get(pk=campania.pk)
    prefijo = f"{campania.prefijo_ticket}-"
    numeros = {int(c[len(prefijo):]) for c in codigos if c.startswith(prefijo) and c[len(prefijo):].isdigit()}
    emitidos = list(TicketSorteo.objects.filter(cuenta=cuenta, campania=campania, numero__in=numeros,
                                              estado=TicketSorteo.Estado.VALIDO).select_related("campania")
                    .order_by("numero"))
    if not emitidos:
        return False
    codigos = [t.codigo for t in emitidos]
    cantidad = "1 ticket nuevo" if len(codigos) == 1 else f"{len(codigos)} tickets nuevos"
    progreso = services.calcular_progreso(services.total_aprobado(cuenta, campania), campania.bs_por_punto)
    correo = EmailMultiAlternatives(
        subject=f"Tienes {cantidad} para {campania.nombre} - Paseo Aranjuez",
        body=(f"Hola, {cuenta.nombres}:\n\nTus tickets nuevos para {campania.nombre}:\n\n"
                 + "\n".join(f"    {c}" for c in codigos)
                 + f"\n\nCada Bs {tickets_pdf.monto(campania.bs_por_punto)} en compras aprobadas es un ticket.\n"
                 + "Adjuntamos tus cupones en PDF con los mismos números. Una copia no genera otra participación.\n"),
        from_email=remitente_tickets(),
        to=[cuenta.correo],
        connection=get_connection(timeout=12),
    )
    correo.attach_alternative(_html(cuenta.nombres, campania, codigos), "text/html")
    for inicio in range(0, len(emitidos), tickets_pdf.MAX_TICKETS_POR_PDF):
        pdf, nombre = tickets_pdf.generar(cuenta, campania,
                                        emitidos[inicio:inicio + tickets_pdf.MAX_TICKETS_POR_PDF], progreso)
        correo.attach(nombre, pdf, "application/pdf")
    correo.send(fail_silently=False)
    return True


def verificar_integridad(campania: Campania) -> dict:
    """Revisión de los tickets de una campaña: que ningún número se repita y que cada cuenta tenga los suyos.

    Solo lee. La base ya impide números repetidos (`sorteo_ticket_numero_unico`); esto lo comprueba igual y
    además detecta lo que la base no puede impedir: números fuera del contador o cuentas con tickets de más o
    de menos frente a sus compras aprobadas. Devuelve conteos e ids de cuenta, nunca datos personales.
    """
    from django.db.models import Count, Q, Sum

    tickets = TicketSorteo.objects.filter(campania=campania)
    validos = tickets.filter(estado=TicketSorteo.Estado.VALIDO)
    repetidos = list(tickets.values("numero").annotate(n=Count("pk")).filter(n__gt=1)
                     .order_by("numero").values_list("numero", flat=True)[:50])
    fuera_de_rango = list(tickets.filter(Q(numero__lt=1) | Q(numero__gt=campania.ultimo_ticket))
                          .order_by("numero").values_list("numero", flat=True)[:50])
    totales = dict(CompraSorteo.objects.filter(campania=campania, estado=CompraSorteo.Estado.APROBADA)
                   .values("cuenta").annotate(t=Sum("monto")).values_list("cuenta", "t"))
    tienen = dict(validos.values("cuenta").annotate(n=Count("pk")).values_list("cuenta", "n"))
    desfasadas = []
    for cuenta_id in sorted(set(totales) | set(tienen)):
        esperados = deseados(totales.get(cuenta_id) or Decimal("0"), campania.bs_por_punto)
        if tienen.get(cuenta_id, 0) != esperados:
            desfasadas.append({"cuenta": cuenta_id, "tiene": tienen.get(cuenta_id, 0), "le_corresponden": esperados})
    fuera = validos.exclude(cuenta__estado=CuentaFidelizacion.Estado.ACTIVA).count()
    # Cupones de papel: sus números deben estar dentro del contador y no ser de ningún ticket digital.
    from .models import TicketFisico

    de_papel = TicketFisico.objects.filter(campania=campania)
    fisicos_cruzados = list(de_papel.filter(numero__in=tickets.values("numero"))
                            .order_by("numero").values_list("numero", flat=True)[:50])
    fisicos_fuera_de_rango = list(de_papel.filter(numero__gt=campania.ultimo_ticket)
                                  .order_by("numero").values_list("numero", flat=True)[:50])
    return {
        "campania": campania.pk,
        "ultimo_numero": campania.ultimo_ticket,
        "validos": validos.count(),
        "anulados": tickets.filter(estado=TicketSorteo.Estado.ANULADO).count(),
        "numeros_repetidos": repetidos,
        "numeros_fuera_de_rango": fuera_de_rango,
        "cuentas_desfasadas": desfasadas[:50],
        "total_cuentas_desfasadas": len(desfasadas),
        # Informativo: no entran a la lista oficial (cuentas bloqueadas o dadas de baja).
        "validos_de_cuentas_no_activas": fuera,
        "fisicos": de_papel.filter(anulado=False).count(),
        "fisicos_anulados": de_papel.filter(anulado=True).count(),
        "numeros_fisicos_usados_por_digitales": fisicos_cruzados,
        "numeros_fisicos_fuera_de_rango": fisicos_fuera_de_rango,
        "ok": (not repetidos and not fuera_de_rango and not desfasadas and not fisicos_cruzados
               and not fisicos_fuera_de_rango),
    }
