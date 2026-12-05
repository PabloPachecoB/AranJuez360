from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from paseo_erp.validadores import MAX_ALTO, MAX_ANCHO, MAX_BYTES, validar_imagen_subida


class _Falsa:
    def __init__(self, size=1024, width=100, height=100):
        self.size, self.width, self.height = size, width, height


class ValidarImagenSubidaTests(SimpleTestCase):
    def test_imagen_normal_pasa(self):
        validar_imagen_subida(_Falsa(size=500_000, width=800, height=600))  # no levanta

    def test_rechaza_archivo_demasiado_pesado(self):
        with self.assertRaises(ValidationError):
            validar_imagen_subida(_Falsa(size=MAX_BYTES + 1))

    def test_rechaza_dimensiones_desmesuradas(self):
        with self.assertRaises(ValidationError):
            validar_imagen_subida(_Falsa(width=MAX_ANCHO + 1, height=10))
        with self.assertRaises(ValidationError):
            validar_imagen_subida(_Falsa(width=10, height=MAX_ALTO + 1))
