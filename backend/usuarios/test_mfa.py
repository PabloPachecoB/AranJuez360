"""Doble verificación con app (TOTP) para administradores, cambio de contraseña obligatorio y avisos de seguridad."""

from unittest import mock

from django.core import mail
from django.core.cache import cache, caches
from django.core.management import call_command
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from . import mfa
from .models import CodigoRespaldoMfa, Usuario

CLAVE = "PaseoSeguro9"


class TotpRfcTests(SimpleTestCase):
    def test_vector_rfc_6238(self):
        # RFC 6238, apéndice B (SHA1, secreto "12345678901234567890"): T=59 s -> 94287082 (8 dígitos) -> 287082.
        secreto = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        self.assertEqual(mfa.codigo_totp(secreto, 59 // 30), "287082")
        self.assertEqual(mfa.codigo_totp(secreto, 1111111109 // 30), "081804")

    def test_formato_respaldo(self):
        self.assertTrue(mfa.es_formato_respaldo("abcde-fghjk"))
        self.assertFalse(mfa.es_formato_respaldo("123456"))


class MfaBase(APITestCase):
    def setUp(self):
        cache.clear()
        caches["sorteo_throttle"].clear()
        self.admin = Usuario.objects.create_user(
            "jefa@paseo.test", email="jefa@paseo.test", password=CLAVE, rol=Usuario.Rol.ADMIN,
            email_verificado=True, first_name="Jefa",
        )
        mail.outbox.clear()

    def _activar_app(self, usuario):
        self.client.force_authenticate(usuario)
        datos = self.client.post("/api/v1/auth/mfa/iniciar/").data
        codigo = mfa.codigo_totp(datos["secreto"], mfa._paso_actual())
        resp = self.client.post("/api/v1/auth/mfa/activar/", {"codigo": codigo}, format="json")
        self.client.force_authenticate(None)
        return datos["secreto"], resp

    def _login(self, email="jefa@paseo.test"):
        return self.client.post("/api/v1/auth/login/", {"email": email, "password": CLAVE}, format="json")

    def _verificar(self, desafio, codigo):
        return self.client.post("/api/v1/auth/verificar-codigo/", {"desafio": desafio, "codigo": codigo}, format="json")


class ActivarMfaTests(MfaBase):
    def test_requiere_sesion(self):
        self.assertEqual(self.client.post("/api/v1/auth/mfa/iniciar/").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/mfa/activar/", {"codigo": "123456"}).status_code, 401)

    def test_admin_sin_app_debe_configurarla(self):
        self.client.force_authenticate(self.admin)
        datos = self.client.get("/api/v1/auth/yo/").data
        self.assertTrue(datos["mfa_requerido"])
        self.assertFalse(datos["mfa_activo"])

    def test_cliente_no_esta_obligado(self):
        cliente = Usuario.objects.create_user("c@x.test", email="c@x.test", password=CLAVE)
        self.client.force_authenticate(cliente)
        self.assertFalse(self.client.get("/api/v1/auth/yo/").data["mfa_requerido"])

    def test_activar_entrega_codigos_de_respaldo_y_guarda_secreto_cifrado(self):
        with self.captureOnCommitCallbacks(execute=True):
            secreto, resp = self._activar_app(self.admin)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(len(resp.data["codigos_respaldo"]), 8)
        self.assertFalse(resp.data["usuario"]["mfa_requerido"])
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.mfa_activo)
        self.assertNotIn(secreto, self.admin.mfa_secreto)  # nunca en claro
        self.assertEqual(CodigoRespaldoMfa.objects.filter(usuario=self.admin).count(), 8)
        self.assertTrue(any("doble verificación" in m.subject for m in mail.outbox))

    def test_codigo_equivocado_no_activa(self):
        self.client.force_authenticate(self.admin)
        self.client.post("/api/v1/auth/mfa/iniciar/")
        resp = self.client.post("/api/v1/auth/mfa/activar/", {"codigo": "000000"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.mfa_activo)

    def test_no_se_puede_reiniciar_si_ya_esta_activa(self):
        self._activar_app(self.admin)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post("/api/v1/auth/mfa/iniciar/").status_code, 400)


class LoginConAppTests(MfaBase):
    def setUp(self):
        super().setUp()
        self.secreto, _ = self._activar_app(self.admin)
        mail.outbox.clear()

    def _codigo_siguiente(self):
        # El código de activación ya gastó el paso actual: el login usa el siguiente (ventana de ±1).
        return mfa.codigo_totp(self.secreto, mfa._paso_actual() + 1)

    def test_login_pide_codigo_de_app_sin_mandar_correo(self):
        resp = self._login()
        self.assertEqual(resp.data["paso"], "codigo_app")
        self.assertEqual(len(mail.outbox), 0)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self._verificar(resp.data["desafio"], self._codigo_siguiente())
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertIn("access", resp.data)
        self.assertTrue(any("inicio de sesión" in m.subject for m in mail.outbox))

    def test_mismo_codigo_no_sirve_dos_veces(self):
        codigo = self._codigo_siguiente()
        self.assertEqual(self._verificar(self._login().data["desafio"], codigo).status_code, 200)
        self.assertEqual(self._verificar(self._login().data["desafio"], codigo).status_code, 400)

    def test_codigo_de_respaldo_sirve_una_sola_vez(self):
        self.admin.refresh_from_db()
        Usuario.objects.filter(pk=self.admin.pk).update(mfa_activo=False)
        self.client.force_authenticate(self.admin)
        # Reactivar para conocer los códigos de respaldo en claro.
        datos = self.client.post("/api/v1/auth/mfa/iniciar/").data
        codigos = self.client.post(
            "/api/v1/auth/mfa/activar/", {"codigo": mfa.codigo_totp(datos["secreto"], mfa._paso_actual())},
            format="json").data["codigos_respaldo"]
        self.client.force_authenticate(None)
        self.assertEqual(self._verificar(self._login().data["desafio"], codigos[0]).status_code, 200)
        self.assertEqual(self._verificar(self._login().data["desafio"], codigos[0]).status_code, 400)

    def test_codigo_del_correo_no_se_puede_reenviar(self):
        desafio = self._login().data["desafio"]
        resp = self.client.post("/api/v1/auth/reenviar-codigo/", {"desafio": desafio}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(len(mail.outbox), 0)

    def test_quitar_mfa_vuelve_al_correo(self):
        call_command("quitar_mfa", "jefa@paseo.test", stdout=mock.MagicMock())
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.mfa_activo)
        self.assertEqual(self.admin.codigos_respaldo.count(), 0)
        self.assertEqual(self._login().data["paso"], "codigo_login")


class CambioPasswordObligatorioTests(MfaBase):
    def test_cambia_la_temporal_y_avisa(self):
        Usuario.objects.filter(pk=self.admin.pk).update(debe_cambiar_password=True)
        self.client.force_authenticate(Usuario.objects.get(pk=self.admin.pk))
        self.assertTrue(self.client.get("/api/v1/auth/yo/").data["debe_cambiar_password"])
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post("/api/v1/auth/cambiar-password/",
                                    {"password_actual": CLAVE, "password_nueva": "OtraClave2027"}, format="json")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertFalse(resp.data["usuario"]["debe_cambiar_password"])
        self.assertTrue(any("contraseña cambió" in m.subject for m in mail.outbox))

    def test_no_acepta_la_misma_ni_una_debil(self):
        self.client.force_authenticate(self.admin)
        for nueva in (CLAVE, "12345678", "corta1"):
            resp = self.client.post("/api/v1/auth/cambiar-password/",
                                    {"password_actual": CLAVE, "password_nueva": nueva}, format="json")
            self.assertEqual(resp.status_code, 400, nueva)


class AvisoAdminNuevoTests(MfaBase):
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
