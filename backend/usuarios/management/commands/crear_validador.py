"""Crea una cuenta de validador de facturas (recepción del Paseo) y le manda su acceso por correo.

Uso:  python manage.py crear_validador correo@dominio.com "Nombre Apellido"
Recibe una contraseña temporal por correo y el panel le obliga a cambiarla al entrar.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from usuarios.models import Usuario
from usuarios.services import crear_cuenta_con_acceso


class Command(BaseCommand):
    help = "Crea un validador de facturas (recepción) y le envía su acceso por correo."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("nombre")

    def handle(self, *args, email, nombre, **options):
        email = email.strip().lower()
        if Usuario.objects.filter(username=email).exists():
            raise CommandError("Ya existe una cuenta con ese correo.")
        partes = nombre.strip().split(" ", 1)
        with transaction.atomic():
            crear_cuenta_con_acceso(email, Usuario.Rol.VALIDADOR, nombre.strip(),
                                    first_name=partes[0], last_name=partes[1] if len(partes) > 1 else "")
        self.stdout.write(self.style.SUCCESS(f"Validador creado y acceso enviado a {email}"))
