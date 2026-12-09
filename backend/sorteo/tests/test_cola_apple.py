"""Apple solo se da por notificado si APNs aceptó el aviso (o ya no hay dispositivos)."""
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

import httpx
from django.utils import timezone

from fidelizacion.wallet_apple import ClienteAPNs
from sorteo import pase
from sorteo.models import CuentaFidelizacion, DispositivoApple, PaseWallet, RegistroPaseApple

from .base import SorteoBase


class ColaAppleTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.cuenta = CuentaFidelizacion.objects.create(
            nombres="Persona", apellidos="Prueba", correo="apple@ejemplo.com", estado="ACTIVA")
        self.registro = PaseWallet.objects.create(cuenta=self.cuenta, plataforma="APPLE", pase_id="pw-apple-cola",
                                                  estado_sync=PaseWallet.Sync.PENDIENTE)
        self.dispositivo = DispositivoApple.objects.create(identificador="iphone", push_token="token-privado")
        RegistroPaseApple.objects.create(dispositivo=self.dispositivo, pase=self.registro)

    def procesar(self, respuesta):
        cfg = SimpleNamespace(pass_type_id="pass.ejemplo")
        with httpx.Client(transport=httpx.MockTransport(respuesta)) as http:
            cliente = ClienteAPNs(cfg, cliente_http=http)
            with mock.patch("sorteo.pase.config_apple", return_value=cfg), mock.patch(
                    "sorteo.pase.wallet_apple.ClienteAPNs", return_value=cliente):
                pase.procesar_pendientes()
        self.registro.refresh_from_db()

    def test_un_503_se_reintenta_y_el_exito_limpia_el_error(self):
        self.procesar(lambda _: httpx.Response(503))
        self.assertEqual((self.registro.estado_sync, self.registro.fallos_seguidos), ("PENDIENTE", 1))
        self.assertIsNone(self.registro.sincronizado_en)
        self.assertGreater(self.registro.proximo_intento, timezone.now())
        self.assertNotIn(self.dispositivo.push_token, self.registro.ultimo_error)
        with mock.patch("sorteo.pase.notificar_cambio_apple") as notificar:
            self.assertEqual(pase.procesar_pendientes(), 0)  # respeta la espera
        notificar.assert_not_called()
        PaseWallet.objects.filter(pk=self.registro.pk).update(proximo_intento=timezone.now() - timedelta(seconds=1))
        self.procesar(lambda _: httpx.Response(200))
        self.assertEqual((self.registro.estado_sync, self.registro.fallos_seguidos), ("SINCRONIZADO", 0))
        self.assertIsNone(self.registro.proximo_intento)
        self.assertEqual(self.registro.ultimo_error, "")

    def test_un_fallo_de_red_conserva_el_aviso_pendiente(self):
        def sin_red(_):
            raise httpx.ConnectError("sin red")

        self.procesar(sin_red)
        self.assertEqual((self.registro.estado_sync, self.registro.fallos_seguidos), ("PENDIENTE", 1))

    def test_error_permanente_se_ve_en_el_panel_y_conserva_el_dispositivo(self):
        self.procesar(lambda _: httpx.Response(403))
        self.assertEqual(self.registro.estado_sync, "ERROR")
        self.assertTrue(DispositivoApple.objects.filter(pk=self.dispositivo.pk).exists())

    def test_tokens_muertos_se_borran_incluso_si_otro_dispositivo_falla(self):
        muerto = DispositivoApple.objects.create(identificador="viejo", push_token="muerto")
        RegistroPaseApple.objects.create(dispositivo=muerto, pase=self.registro)
        self.procesar(lambda r: httpx.Response(410 if r.url.path.endswith("/muerto") else 503))
        self.assertFalse(DispositivoApple.objects.filter(pk=muerto.pk).exists())
        self.assertTrue(DispositivoApple.objects.filter(pk=self.dispositivo.pk).exists())
        self.assertEqual(self.registro.estado_sync, "PENDIENTE")

    def test_un_cambio_durante_el_push_no_se_da_por_sincronizado(self):
        def cambiar(_):
            self.cuenta.pases.encolar()
            return httpx.Response(200)

        self.procesar(cambiar)
        self.assertEqual((self.registro.estado_sync, self.registro.version_cambios), ("PENDIENTE", 2))

    def test_sin_dispositivos_no_se_llama_a_apns(self):
        self.dispositivo.delete()
        with mock.patch("sorteo.pase.wallet_apple.ClienteAPNs") as cliente:
            pase.procesar_pendientes()
        cliente.assert_not_called()
        self.registro.refresh_from_db()
        self.assertEqual(self.registro.estado_sync, "SINCRONIZADO")
