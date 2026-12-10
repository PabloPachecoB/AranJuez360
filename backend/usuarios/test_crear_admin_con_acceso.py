from io import StringIO
from unittest.mock import patch

from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from usuarios.models import Usuario


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class CrearAdminConAccesoTests(TestCase):
    def test_envia_acceso_temporal_y_exige_cambio(self):
        salida = StringIO()
        call_command("crear_admin_con_acceso", "admin@ejemplo.com", nombre="Ana", stdout=salida)
        usuario = Usuario.objects.get(username="admin@ejemplo.com")
        self.assertEqual(usuario.rol, Usuario.Rol.ADMIN)
        self.assertTrue(usuario.is_staff)
        self.assertFalse(usuario.is_superuser)
        self.assertTrue(usuario.debe_cambiar_password)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["admin@ejemplo.com"])
        self.assertIn("Contraseña temporal:", mail.outbox[0].body)
        self.assertNotIn("Contraseña temporal:", salida.getvalue())

    def test_fallo_de_correo_revierte_alta(self):
        with patch("usuarios.services._correo_credenciales", side_effect=OSError):
            with self.assertRaises(CommandError):
                call_command("crear_admin_con_acceso", "admin@ejemplo.com", nombre="Ana")
        self.assertFalse(Usuario.objects.filter(username="admin@ejemplo.com").exists())
