"""Actualiza en segundo plano los pases de Wallet marcados como pendientes (p. ej. tras cambiar de sorteo).

En cada vuelta cierra también los sorteos cuya fecha de cierre ya pasó.

Uso:
    python manage.py sincronizar_pases               # una pasada (cron)
    python manage.py sincronizar_pases --continuo    # servicio «wallet» del docker-compose
    python manage.py sincronizar_pases --reintentar-errores   # vuelve a intentar los que quedaron en ERROR
"""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from sorteo import campanias, pase
from sorteo.models import PaseWallet

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Publica en Google y avisa a Apple los pases de Wallet pendientes de actualizar."

    def add_arguments(self, parser):
        parser.add_argument("--continuo", action="store_true", help="No termina: revisa cada --pausa segundos.")
        parser.add_argument("--pausa", type=int, default=30, help="Segundos entre revisiones (con --continuo).")
        parser.add_argument("--lote", type=int, default=100, help="Pases por tanda.")
        parser.add_argument("--reintentar-errores", action="store_true",
                            help="Antes de empezar, marca como pendientes los pases en ERROR.")

    def handle(self, *args, continuo=False, pausa=30, lote=100, reintentar_errores=False, **opciones):
        lote, pausa = max(1, lote), max(5, pausa)
        if reintentar_errores:
            n = PaseWallet.objects.filter(estado_sync=PaseWallet.Sync.ERROR).update(
                estado_sync=PaseWallet.Sync.PENDIENTE)
            self.stdout.write(f"{n} pase(s) con error vuelven a la cola.")
        while True:
            total = self._vaciar_cola(lote)
            if total:
                self.stdout.write(f"{total} pase(s) actualizado(s).")
            if not continuo:
                return
            close_old_connections()
            time.sleep(pausa)

    def _vaciar_cola(self, lote: int) -> int:
        # Primero cierra los sorteos vencidos: así sus pases entran en esta misma vuelta.
        try:
            cerradas = campanias.cerrar_vencidas()
        except Exception:  # noqa: BLE001
            logger.exception("No se pudieron cerrar los sorteos vencidos")
        else:
            if cerradas:
                self.stdout.write(f"{cerradas} sorteo(s) cerrado(s) al vencer su fecha de cierre.")
        total = 0
        while True:
            try:
                hechos = pase.procesar_pendientes(lote)
            except Exception:  # noqa: BLE001 — el servicio no debe morir por un pase raro; se registra y sigue
                logger.exception("Falló una tanda de pases de Wallet")
                return total
            total += hechos
            if hechos < lote:
                return total
