"""Da de alta un administrador y envía una contraseña temporal por correo."""

from django.core.management.base import BaseCommand, CommandError

from usuarios.models import Usuario
from usuarios.services import AccesoNoEnviado, crear_cuenta_con_acceso


class Command(BaseCommand):
    help = "Crea un administrador y envía su acceso temporal al correo indicado."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("--nombre", required=True)

    def handle(self, *args, email, nombre, **options):
        email = email.strip().lower()
        nombre = nombre.strip()
        if not email or not nombre:
            raise CommandError("Indica un correo y un nombre.")
        if Usuario.objects.filter(username=email).exists():
            raise CommandError("Ya existe una cuenta con ese correo.")
        try:
            crear_cuenta_con_acceso(
                email, Usuario.Rol.ADMIN, nombre,
                first_name=nombre, is_staff=True, email_verificado=True,
            )
        except AccesoNoEnviado:
            raise CommandError("No se pudo enviar el acceso. La cuenta no fue creada.") from None
        self.stdout.write(self.style.SUCCESS("Administrador creado y acceso enviado."))
