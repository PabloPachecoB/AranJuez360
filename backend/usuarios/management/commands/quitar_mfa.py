"""Apaga la doble verificación con app de una cuenta (p. ej. perdió el celular y sus códigos de respaldo).

Uso:  python manage.py quitar_mfa correo@dominio.com
La próxima vez que entre, el panel le pedirá configurar la app de nuevo. Solo lo hace una persona del equipo.
"""

from django.core.management.base import BaseCommand, CommandError

from usuarios import avisos, mfa
from usuarios.models import Usuario


class Command(BaseCommand):
    help = "Apaga la doble verificación con app de una cuenta para que la vuelva a configurar."

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, *args, email, **options):
        usuario = Usuario.objects.filter(username=email.strip().lower()).first()
        if usuario is None:
            raise CommandError("No existe una cuenta con ese correo.")
        mfa.quitar(usuario)
        avisos._enviar([usuario], "Se reinició tu doble verificación",
                       ["La próxima vez que entres al panel te pediremos configurar tu app de autenticación otra vez."])
        self.stdout.write(self.style.SUCCESS(f"Doble verificación reiniciada: {usuario.email}"))
