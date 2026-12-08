"""/api/v1/salud/: pública, sin datos, y 503 si la base no responde."""

from unittest import mock

from django.db.utils import OperationalError
from django.test import TestCase


class SaludTests(TestCase):
    url = "/api/v1/salud/"

    def test_listo_sin_sesion(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"ok": True})
        self.assertEqual(r["Cache-Control"], "no-store")

    def test_base_caida_da_503_sin_detalles(self):
        with mock.patch("paseo_erp.salud.connection.cursor", side_effect=OperationalError("clave secreta host")):
            r = self.client.get(self.url)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.json(), {"ok": False})
        self.assertNotIn("secreta", r.content.decode())

    def test_solo_get(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)
