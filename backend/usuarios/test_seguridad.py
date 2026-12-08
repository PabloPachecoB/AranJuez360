"""Primer ingreso (contraseña temporal obligatoria de cambiar) y avisos de seguridad por correo."""

import re

from django.core import mail
from django.core.cache import cache, caches
from rest_framework.test import APITestCase

from .models import Usuario

CLAVE = "PaseoSeguro9"


class SeguridadBase(APITestCase):
    def setUp(self):
        cache.clear()
        caches["sorteo_throttle"].clear()
        self.admin = Usuario.objects.create_user(
            "jefa@paseo.test", email="jefa@paseo.test", password=CLAVE, rol=Usuario.Rol.ADMIN,
            email_verificado=True, first_name="Jefa",
        )
        mail.outbox.clear()


class CambioPasswordObligatorioTests(SeguridadBase):
    URL = "/api/v1/auth/cambiar-password/"

    def test_requiere_sesion(self):
        resp = self.client.post(self.URL, {"password_actual": CLAVE, "password_nueva": "OtraClave2027"}, format="json")
        self.assertEqual(resp.status_code, 401)

    def test_cambia_la_temporal_y_avisa(self):
        Usuario.objects.filter(pk=self.admin.pk).update(debe_cambiar_password=True)
        self.client.force_authenticate(Usuario.objects.get(pk=self.admin.pk))
        self.assertTrue(self.client.get("/api/v1/auth/yo/").data["debe_cambiar_password"])
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(self.URL, {"password_actual": CLAVE, "password_nueva": "OtraClave2027"},
                                    format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["usuario"]["debe_cambiar_password"])
        self.assertTrue(any("contraseña cambió" in m.subject for m in mail.outbox))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("OtraClave2027"))

    def test_no_acepta_la_misma_ni_una_debil(self):
        self.client.force_authenticate(self.admin)
        for nueva in (CLAVE, "12345678", "corta1", "password"):
            resp = self.client.post(self.URL, {"password_actual": CLAVE, "password_nueva": nueva}, format="json")
            self.assertEqual(resp.status_code, 400, nueva)

    def test_temporal_equivocada(self):
        self.client.force_authenticate(self.admin)
        resp = self.client.post(self.URL, {"password_actual": "otra", "password_nueva": "OtraClave2027"}, format="json")
        self.assertEqual(resp.status_code, 400)


class AvisosTests(SeguridadBase):
    def test_admin_entra_con_codigo_del_correo_y_recibe_aviso(self):
        resp = self.client.post("/api/v1/auth/login/", {"email": "jefa@paseo.test", "password": CLAVE}, format="json")
        self.assertEqual(resp.data["paso"], "codigo_login")
        codigo = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post("/api/v1/auth/verificar-codigo/",
                                    {"desafio": resp.data["desafio"], "codigo": codigo}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertTrue(any("inicio de sesión" in m.subject for m in mail.outbox))

    def test_cliente_no_recibe_aviso_de_inicio(self):
        Usuario.objects.create_user("c@x.test", email="c@x.test", password=CLAVE, email_verificado=True)
        resp = self.client.post("/api/v1/auth/login/", {"email": "c@x.test", "password": CLAVE}, format="json")
        codigo = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post("/api/v1/auth/verificar-codigo/", {"desafio": resp.data["desafio"], "codigo": codigo},
                             format="json")
        self.assertEqual(len(mail.outbox), 0)

    def test_avisa_a_los_admins_cuando_hay_uno_nuevo(self):
        with self.captureOnCommitCallbacks(execute=True):
            Usuario.objects.create_user("nueva@paseo.test", email="nueva@paseo.test", password=CLAVE,
                                        rol=Usuario.Rol.ADMIN)
        destinatarios = {m.to[0] for m in mail.outbox if "nuevo administrador" in m.subject}
        self.assertEqual(destinatarios, {"jefa@paseo.test", "nueva@paseo.test"})

    def test_avisa_cuando_se_desactiva_un_admin(self):
        otra = Usuario.objects.create_user("otra@paseo.test", email="otra@paseo.test", password=CLAVE,
                                           rol=Usuario.Rol.ADMIN)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            otra.is_active = False
            otra.save()
        self.assertEqual([m.to[0] for m in mail.outbox if "Se quitó" in m.subject], ["jefa@paseo.test"])

    def test_guardar_last_login_no_avisa(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.admin.save(update_fields=["last_login"])
        self.assertEqual(len(mail.outbox), 0)


class RecuperarPasswordTests(SeguridadBase):
    def _pedir(self, email="jefa@paseo.test"):
        return self.client.post("/api/v1/auth/recuperar-password/", {"email": email}, format="json")

    def _restablecer(self, desafio, codigo, nueva="NuevaClave2027"):
        return self.client.post("/api/v1/auth/restablecer-password/",
                                {"desafio": desafio, "codigo": codigo, "password_nueva": nueva}, format="json")

    def _codigo(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def test_flujo_completo(self):
        resp = self._pedir("JEFA@paseo.test")
        self.assertEqual(resp.data["paso"], "codigo_recuperar")
        self.assertIn("Recupera tu contraseña", mail.outbox[-1].subject)
        with self.captureOnCommitCallbacks(execute=True):
            ok = self._restablecer(resp.data["desafio"], self._codigo())
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertNotIn("access", ok.data)  # recuperar no abre sesión: luego se entra con el login normal
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("NuevaClave2027"))
        self.assertTrue(any("contraseña cambió" in m.subject for m in mail.outbox))

    def test_correo_inexistente_responde_igual_y_no_manda_nada(self):
        resp = self._pedir("nadie@paseo.test")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["paso"], "codigo_recuperar")
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self._restablecer(resp.data["desafio"], "123456").status_code, 400)

    def test_codigo_de_recuperar_no_abre_sesion(self):
        desafio = self._pedir().data["desafio"]
        resp = self.client.post("/api/v1/auth/verificar-codigo/", {"desafio": desafio, "codigo": self._codigo()},
                                format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertNotIn("access", resp.data)

    def test_codigo_de_login_no_cambia_la_contrasena(self):
        desafio = self.client.post("/api/v1/auth/login/", {"email": "jefa@paseo.test", "password": CLAVE},
                                   format="json").data["desafio"]
        self.assertEqual(self._restablecer(desafio, self._codigo()).status_code, 400)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password(CLAVE))

    def test_contrasena_debil_no_gasta_el_codigo(self):
        desafio = self._pedir().data["desafio"]
        codigo = self._codigo()
        debil = self._restablecer(desafio, codigo, nueva="12345678")
        self.assertEqual(debil.status_code, 400)
        self.assertIn("password_nueva", debil.data)
        self.assertEqual(self._restablecer(desafio, codigo).status_code, 200)

    def test_codigo_equivocado_y_reuso(self):
        desafio = self._pedir().data["desafio"]
        codigo = self._codigo()
        malo = "000000" if codigo != "000000" else "111111"
        self.assertEqual(self._restablecer(desafio, malo).status_code, 400)
        self.assertEqual(self._restablecer(desafio, codigo).status_code, 200)
        self.assertEqual(self._restablecer(desafio, codigo, nueva="OtraMas2028").status_code, 400)

    def test_cierra_las_sesiones_abiertas(self):
        from rest_framework_simplejwt.tokens import RefreshToken
        vieja = str(RefreshToken.for_user(self.admin))
        desafio = self._pedir().data["desafio"]
        self._restablecer(desafio, self._codigo())
        resp = self.client.post("/auth/token/refresh/", {"refresh": vieja}, format="json")
        self.assertEqual(resp.status_code, 401)

    def test_cuenta_desactivada_no_recibe_codigo(self):
        Usuario.objects.filter(pk=self.admin.pk).update(is_active=False)
        self._pedir()
        self.assertEqual(len(mail.outbox), 0)
