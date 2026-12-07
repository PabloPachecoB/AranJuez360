"""Publica (o actualiza) la clase del Sorteo Paseo en Google Wallet. Se corre en cada despliegue.

    python manage.py publicar_clase_wallet
    python manage.py publicar_clase_wallet --estricto   # sale con error si no se pudo publicar

La clase lleva lo común a todas las tarjetas (logo, banner fijo, colores, enlaces). Publicarla al desplegar
evita que el primer cliente después de un cambio de configuración espere esa llamada extra a Google.

Por defecto nunca hace fallar el despliegue: si el Wallet no está configurado o Google no responde, lo avisa
y termina bien; la primera tarjeta que se guarde volverá a intentarlo (`sorteo.pase._asegurar_clase`).
"""

from django.core.management.base import BaseCommand, CommandError
from requests import RequestException

from fidelizacion.wallet_google import ClienteWallet, WalletErrorAPI, WalletNoConfigurado, cargar_config


class Command(BaseCommand):
    help = "Publica o actualiza la clase del Sorteo Paseo en Google Wallet (correr en cada despliegue)."

    def add_arguments(self, parser):
        parser.add_argument("--estricto", action="store_true",
                            help="Salir con error si el Wallet no está configurado o Google rechaza la clase.")

    def _no_publicada(self, motivo: str, estricto: bool) -> None:
        if estricto:
            raise CommandError(motivo)
        self.stderr.write(self.style.WARNING(f"{motivo} Se intentará de nuevo con la primera tarjeta."))

    def handle(self, *args, estricto=False, **opciones):
        try:
            cfg = cargar_config()
        except WalletNoConfigurado:
            # No se muestra el detalle: puede nombrar rutas o variables del servidor.
            return self._no_publicada("Google Wallet no está configurado: la clase no se publicó.", estricto)
        except Exception as exc:  # llave ilegible o dañada: nunca debe impedir que arranque el backend
            return self._no_publicada(f"No se pudo leer la configuración de Google Wallet ({type(exc).__name__}).",
                                      estricto)
        try:
            ClienteWallet(cfg).publicar_clase()
        except WalletErrorAPI as exc:
            return self._no_publicada(f"Google Wallet rechazó la clase: {exc}", estricto)
        except RequestException as exc:
            return self._no_publicada(f"No se pudo conectar con Google Wallet ({type(exc).__name__}).", estricto)
        except Exception as exc:  # p. ej. la llave no sirve para firmar: solo el tipo, sin detalles
            return self._no_publicada(f"No se pudo publicar la clase ({type(exc).__name__}).", estricto)
        self.stdout.write(self.style.SUCCESS(f"Clase de Google Wallet publicada: {cfg.clase_id}"))
