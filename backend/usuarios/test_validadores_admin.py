from unittest.mock import patch

from django.core import mail
from django.test import override_settings
from rest_framework.test import APITestCase

from .models import Usuario


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ValidadoresAdminTests(APITestCase):
    RUTA = "/api/v1/admin/validadores/"

    def setUp(self):
        self.admin = Usuario.objects.create_user("admin@ejemplo.com", rol="ADMIN")
        self.client.force_authenticate(self.admin)

    def crear(self):
        return self.client.post(self.RUTA, {"first_name": "Rosa", "last_name": "Recepción",
            "email": "rosa@ejemplo.com", "celular": "71234567"}, format="json")

    def test_crear_y_reenviar_acceso_privado_sin_elevar_privilegios(self):
        r = self.crear()
        self.assertEqual(r.status_code, 201, r.data)
        user = Usuario.objects.get(pk=r.data["id"])
        self.assertEqual(user.rol, "VALIDADOR")
        self.assertTrue(user.debe_cambiar_password)
        self.assertFalse(user.is_superuser or user.is_staff)
        self.assertEqual(mail.outbox[0].to, ["rosa@ejemplo.com"])
        self.assertIn("contraseña temporal", mail.outbox[0].body.lower())
        self.assertNotIn("password", r.data)
        anterior = user.password
        self.assertEqual(self.client.post(f"{self.RUTA}{user.pk}/reenviar-acceso/").status_code, 200)
        user.refresh_from_db()
        self.assertNotEqual(anterior, user.password)
        self.assertTrue(user.debe_cambiar_password)
        self.assertEqual(self.client.patch(f"{self.RUTA}{user.pk}/", {"is_active": False}).status_code, 200)
        user.refresh_from_db()
        self.assertFalse(user.is_active)

    def test_correo_repetido_y_fallo_smtp_no_dejan_cuentas_huerfanas(self):
        with patch("usuarios.services.send_mail", side_effect=OSError("detalle privado del proveedor")):
            fallo = self.crear()
        self.assertEqual(fallo.status_code, 503)
        self.assertNotIn("privado", str(fallo.data))
        self.assertFalse(Usuario.objects.filter(email="rosa@ejemplo.com").exists())
        self.assertEqual(self.crear().status_code, 201)
        self.assertEqual(self.crear().status_code, 400)

    def test_no_se_crean_cuentas_sin_nombre_o_correo_y_un_reenvio_fallido_conserva_la_clave(self):
        self.assertEqual(self.client.post(self.RUTA, {"first_name": "", "email": ""}).status_code, 400)
        pk = self.crear().data["id"]
        antes = Usuario.objects.get(pk=pk).password
        with patch("usuarios.services.send_mail", side_effect=OSError("no disponible")):
            self.assertEqual(self.client.post(f"{self.RUTA}{pk}/reenviar-acceso/").status_code, 503)
        self.assertEqual(Usuario.objects.get(pk=pk).password, antes)

    def test_solo_admin_gestiona_cuentas_de_recepcion(self):
        pk = self.crear().data["id"]
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.RUTA).status_code, 401)
        for rol in ("CLIENTE", "VALIDADOR", "NEGOCIO", "CAJERO", "PORTERO"):
            self.client.force_authenticate(Usuario.objects.create_user(f"{rol}@ejemplo.com", rol=rol))
            self.assertEqual(self.client.get(self.RUTA).status_code, 403)
            self.assertEqual(self.crear().status_code, 403)
            self.assertEqual(self.client.patch(f"{self.RUTA}{pk}/", {"is_active": False}).status_code, 403)
            self.assertEqual(self.client.post(f"{self.RUTA}{pk}/reenviar-acceso/").status_code, 403)
