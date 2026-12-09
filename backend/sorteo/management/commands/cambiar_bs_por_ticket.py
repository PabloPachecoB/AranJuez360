"""Cambia los Bs por ticket del sorteo en curso y recalcula lo acumulado. Se usa una sola vez por decisión.

    python manage.py cambiar_bs_por_ticket 300 --motivo "Reunión campaña navideña: Bs 300 por cupón"
    python manage.py cambiar_bs_por_ticket 300 --motivo "..." --confirmar

Las reglas de un sorteo lanzado no se cambian desde el panel (para otra estrategia, otro sorteo, que empieza en
0). Este comando es la excepción acordada: conserva las compras del sorteo y, como los tickets salen siempre de
`total ÷ Bs por ticket` con el sobrante guardado, todo lo acumulado se recalcula solo (Bs 730 con 300 = 2 tickets
y Bs 130 a favor). Queda en el historial del sorteo quién lo cambió, de cuánto a cuánto y por qué, y los pases de
Wallet se ponen en cola para mostrar la cifra nueva.

Sin `--confirmar` solo muestra qué cambiaría.
"""

from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count

from sorteo.models import Campania, CompraSorteo, EventoCampania, PaseWallet

_EN_CURSO = (Campania.Estado.ACTIVA, Campania.Estado.PAUSADA)


class Command(BaseCommand):
    help = "Cambia los Bs por ticket del sorteo en curso (activo o en pausa) y recalcula lo acumulado."

    def add_arguments(self, parser):
        parser.add_argument("bs_por_ticket", help="Bs de compras por cada ticket, por ejemplo 300.")
        parser.add_argument("--motivo", required=True, help="Por qué se cambia (queda en el historial del sorteo).")
        parser.add_argument("--confirmar", action="store_true", help="Aplicar el cambio (sin esto solo lo muestra).")

    def handle(self, *args, bs_por_ticket, motivo, confirmar=False, **opciones):
        nuevo = self._monto(bs_por_ticket)
        motivo = (motivo or "").strip()
        if len(motivo) < 5:
            raise CommandError("Escribe el motivo del cambio (al menos 5 letras).")
        with transaction.atomic():
            campania = Campania.objects.select_for_update().filter(estado__in=_EN_CURSO).order_by("-creada_en").first()
            if campania is None:
                raise CommandError("No hay un sorteo activo ni en pausa: crea uno nuevo con la regla que corresponda.")
            anterior = campania.bs_por_punto
            if anterior == nuevo:
                self.stdout.write(f"El sorteo «{campania.nombre}» ya usa Bs {nuevo} por ticket: no hay nada que cambiar.")
                return
            clientes = (CompraSorteo.objects.filter(campania=campania, estado=CompraSorteo.Estado.APROBADA)
                        .aggregate(n=Count("cuenta", distinct=True))["n"])
            self.stdout.write(f"Sorteo «{campania.nombre}»: Bs {anterior} → Bs {nuevo} por ticket. "
                              f"Se recalcula lo acumulado de {clientes} cliente(s).")
            if not confirmar:
                self.stdout.write("No se cambió nada. Agrega --confirmar para aplicarlo.")
                return
            # `update` a propósito: el modelo bloquea este campo en un sorteo lanzado (ver Campania).
            Campania.objects.filter(pk=campania.pk).update(bs_por_punto=nuevo)
            EventoCampania.objects.create(
                campania=campania, tipo=EventoCampania.Tipo.REGLA_CAMBIADA,
                detalle=f"Bs {anterior} → Bs {nuevo} por ticket: {motivo}"[:300],
            )
            # Todos los pases muestran «te faltan Bs X», también los de quien aún no compró: el trabajador de
            # Wallet los republica por tandas, fuera de esta transacción.
            en_cola = (PaseWallet.objects.exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR)
                       .update(estado_sync=PaseWallet.Sync.PENDIENTE))
        self.stdout.write(self.style.SUCCESS(
            f"Listo: Bs {nuevo} por ticket. {en_cola} pase(s) de Wallet en cola para actualizarse."))

    @staticmethod
    def _monto(valor) -> Decimal:
        try:
            monto = Decimal(str(valor).replace(",", "."))
        except (InvalidOperation, ValueError):
            raise CommandError("Los Bs por ticket deben ser un número, por ejemplo 300.")
        if not monto.is_finite() or monto <= 0 or monto > Decimal("100000") or monto != monto.quantize(Decimal("0.01")):
            raise CommandError("Los Bs por ticket deben ser mayores que cero, con hasta 2 decimales.")
        return monto
