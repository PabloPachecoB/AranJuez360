"""Fija el último número ya usado en papel, para que los tickets digitales sigan desde el siguiente.

    python manage.py fijar_contador_tickets --campania 3 --ultimo 552    # el primer digital será el 553

Solo con la campaña sin tickets digitales (así ningún número ya entregado cambia) y nunca por debajo de un cupón de
papel ya cargado. Queda en el historial de la campaña.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Max

from sorteo.campanias import _registrar
from sorteo.models import Campania, EventoCampania, TicketFisico, TicketSorteo


class Command(BaseCommand):
    help = "Fija el contador de tickets de una campaña (último número de papel) antes del primer ticket digital."

    def add_arguments(self, parser):
        parser.add_argument("--campania", type=int, required=True)
        parser.add_argument("--ultimo", type=int, required=True, help="Último número entregado en papel.")

    def handle(self, *args, campania, ultimo, **opciones):
        if ultimo < 0:
            raise CommandError("El número no puede ser negativo.")
        with transaction.atomic():
            c = Campania.objects.select_for_update().filter(pk=campania).first()
            if c is None:
                raise CommandError("La campaña no existe.")
            if c.estado == Campania.Estado.CERRADA:
                raise CommandError("La campaña está cerrada.")
            if TicketSorteo.objects.filter(campania=c).exists():
                raise CommandError("La campaña ya tiene tickets digitales: el contador ya no se cambia.")
            mayor_papel = TicketFisico.objects.filter(campania=c).aggregate(m=Max("numero"))["m"] or 0
            if ultimo < mayor_papel:
                raise CommandError(f"Ya hay un cupón de papel cargado con el número {mayor_papel}.")
            antes = c.ultimo_ticket
            Campania.objects.filter(pk=c.pk).update(ultimo_ticket=ultimo)
            _registrar(c, EventoCampania.Tipo.EDITADA, None,
                       f"Contador de tickets fijado en {ultimo} (antes {antes}): el primer digital será el {ultimo + 1}.")
        self.stdout.write(self.style.SUCCESS(
            f"Campaña {c.pk} «{c.nombre}»: contador en {ultimo}. El primer ticket digital será "
            f"{c.prefijo_ticket}-{ultimo + 1:06d}."))
