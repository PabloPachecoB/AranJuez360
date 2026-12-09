"""Actualiza en segundo plano los pases de Wallet marcados como pendientes (p. ej. tras cambiar de sorteo).

En cada vuelta cierra también los sorteos cuya fecha de cierre ya pasó.

Uso:
    python manage.py sincronizar_pases               # una pasada (cron)
    python manage.py sincronizar_pases --continuo    # servicio «wallet» del docker-compose
    python manage.py sincronizar_pases --reintentar-errores   # vuelve a intentar los que quedaron en ERROR
    python manage.py sincronizar_pases --todos       # republica todos (p. ej. tras cambiar los textos del pase)
"""

import logging
import time

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from sorteo import campanias, mensajes, pase
from sorteo.models import PaseWallet

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Publica en Google y avisa a Apple los pases de Wallet pendientes de actualizar."

    def add_arguments(self, parser):
        parser.add_argument("--continuo", action="store_true", help="No termina: revisa cada --pausa segundos.")
        parser.add_argument("--pausa", type=int, default=30, help="Segundos entre revisiones (con --continuo).")
        parser.add_argument("--lote", type=int, default=100, help="Pases por tanda.")
        parser.add_argument("--por-segundo", type=float, default=None,
                            help="Tope de pases a Google por segundo (por defecto WALLET_GOOGLE_POR_SEGUNDO).")
        parser.add_argument("--reintentar-errores", action="store_true",
                            help="Antes de empezar, marca como pendientes los pases en ERROR.")
        parser.add_argument("--todos", action="store_true",
                            help="Antes de empezar, marca como pendientes todos los pases ya emitidos (no suenan: "
                                 "el aviso con sonido es solo cuando suben los tickets).")

    def handle(self, *args, continuo=False, pausa=30, lote=100, reintentar_errores=False, por_segundo=None,
               todos=False, **opciones):
        lote, pausa = max(1, lote), max(5, pausa)
        self.por_segundo = settings.WALLET_GOOGLE_POR_SEGUNDO if por_segundo is None else max(0.0, por_segundo)
        if reintentar_errores:
            n = PaseWallet.objects.filter(estado_sync=PaseWallet.Sync.ERROR).update(
                estado_sync=PaseWallet.Sync.PENDIENTE, fallos_seguidos=0, proximo_intento=None)
            self.stdout.write(f"{n} pase(s) con error vuelven a la cola.")
        if todos:
            n = PaseWallet.objects.exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR).update(
                estado_sync=PaseWallet.Sync.PENDIENTE, fallos_seguidos=0, proximo_intento=None)
            self.stdout.write(f"{n} pase(s) en cola para republicarse.")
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
        # Primero los pases con cambios (puntos, sorteo); después el mensaje del Paseo en curso, si hay.
        total = 0
        for paso in (pase.procesar_pendientes, mensajes.procesar):
            hechos_paso, seguir = self._vaciar(paso, lote)
            total += hechos_paso
            if not seguir:
                return total
        return total

    def _vaciar(self, paso, lote: int) -> tuple[int, bool]:
        """Repite `paso` por tandas hasta vaciarlo. Devuelve (hechos, si conviene seguir con el siguiente paso)."""
        total = 0
        while True:
            try:
                hechos = paso(lote, self.por_segundo)
            except pase.GoogleSaturado as exc:
                # 429: Google pide bajar el ritmo. Se frena toda la cola (no solo ese pase) y se sigue después.
                espera = min(exc.espera, pase.PAUSA_POR_LIMITE_MAX_SEGUNDOS)
                logger.warning("Google Wallet pidió esperar: la cola se pausa %.0f s", espera)
                self.stdout.write(f"Google Wallet pidió esperar: pausa de {espera:.0f} s.")
                time.sleep(espera)
                return total, False
            except Exception:  # noqa: BLE001 — el servicio no debe morir por un pase raro; se registra y sigue
                logger.exception("Falló una tanda de pases de Wallet")
                return total, True
            total += hechos
            if hechos < lote:
                return total, True
