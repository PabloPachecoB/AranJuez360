from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase
from requests import ConnectionError as ErrorConexion

from fidelizacion.wallet_google import WalletErrorAPI, WalletNoConfigurado, clase_lealtad

from .test_pase import CFG

COMANDO = "sorteo.management.commands.publicar_clase_wallet"


class _Cliente:
    publicadas = []
    error = None

    def __init__(self, cfg, *args, **kwargs):
        self.cfg = cfg

    def publicar_clase(self):
        if _Cliente.error:
            raise _Cliente.error
        _Cliente.publicadas.append(clase_lealtad(self.cfg))


class PublicarClaseWalletTests(SimpleTestCase):
    def setUp(self):
        _Cliente.publicadas, _Cliente.error = [], None
        for destino, opciones in ((f"{COMANDO}.cargar_config", {"return_value": CFG}),
                                  (f"{COMANDO}.ClienteWallet", {"new": _Cliente})):
            parche = mock.patch(destino, **opciones)
            parche.start()
            self.addCleanup(parche.stop)

    def correr(self, *args):
        salida, errores = StringIO(), StringIO()
        call_command("publicar_clase_wallet", *args, stdout=salida, stderr=errores)
        return salida.getvalue(), errores.getvalue()

    def test_publica_la_clase_con_la_configuracion_del_servidor(self):
        salida, _ = self.correr()
        self.assertEqual(len(_Cliente.publicadas), 1)
        self.assertEqual(_Cliente.publicadas[0]["id"], CFG.clase_id)
        self.assertIn(CFG.clase_id, salida)

    def test_sin_configurar_no_rompe_el_despliegue_ni_muestra_detalles(self):
        with mock.patch(f"{COMANDO}.cargar_config", side_effect=WalletNoConfigurado("falta /app/secretos/x.json")):
            salida, errores = self.correr()
        self.assertEqual(_Cliente.publicadas, [])
        self.assertIn("no está configurado", errores)
        self.assertNotIn("secretos", salida + errores)

    def test_sin_configurar_y_estricto_falla(self):
        with mock.patch(f"{COMANDO}.cargar_config", side_effect=WalletNoConfigurado("faltan variables")):
            with self.assertRaises(CommandError):
                self.correr("--estricto")

    def test_si_google_rechaza_la_clase_avisa_y_no_rompe_el_despliegue(self):
        _Cliente.error = WalletErrorAPI("Google Wallet rechazó loyaltyClass (400)")
        _, errores = self.correr()
        self.assertIn("400", errores)
        with self.assertRaises(CommandError):
            self.correr("--estricto")

    def test_sin_red_avisa_y_no_rompe_el_despliegue(self):
        _Cliente.error = ErrorConexion("sin red")
        _, errores = self.correr()
        self.assertIn("No se pudo conectar", errores)
        with self.assertRaises(CommandError):
            self.correr("--estricto")

    def test_llave_ilegible_o_danada_no_impide_arrancar_el_backend(self):
        for error in (PermissionError("/app/secretos/google-wallet.json"), ValueError("JSON roto")):
            with self.subTest(error=type(error).__name__):
                with mock.patch(f"{COMANDO}.cargar_config", side_effect=error):
                    salida, errores = self.correr()
                    self.assertIn(type(error).__name__, errores)
                    self.assertNotIn("secretos", salida + errores)
                    with self.assertRaises(CommandError):
                        self.correr("--estricto")
        _Cliente.error = ValueError("la llave no sirve para firmar")
        _, errores = self.correr()
        self.assertIn("No se pudo publicar la clase (ValueError)", errores)
