"""Envía los correos de tickets en cola (SORTEO_TICKETS_EN_COLA=True).

Uso:
    python manage.py enviar_correos_pendientes               # una pasada
    python manage.py enviar_correos_pendientes --continuo    # servicio «correos» del docker-compose
"""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from sorteo import cola_correos

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Envía los correos de tickets pendientes, con reintentos."

    def add_arguments(self, parser):
        parser.add_argument("--continuo", action="store_true", help="No termina: revisa cada --pausa segundos.")
        parser.add_argument("--pausa", type=int, default=10, help="Segundos entre revisiones (con --continuo).")
        parser.add_argument("--lote", type=int, default=20, help="Correos por vuelta.")

    def handle(self, *args, continuo=False, pausa=10, lote=20, **opciones):
        pausa = max(2, pausa)
        while True:
            try:
                enviados = cola_correos.procesar(lote)
            except Exception:  # noqa: BLE001 - p. ej. la base reiniciándose: el servicio sigue
                logger.exception("Falló una vuelta de la cola de correos")
                enviados = 0
            if enviados:
                self.stdout.write(f"{enviados} correo(s) de tickets enviado(s).")
            if not continuo:
                return
            close_old_connections()
            if enviados < lote:  # si quedó lleno, sigue sin esperar
                time.sleep(pausa)
