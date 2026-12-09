"""Cambio de sorteo: al lanzar, pausar o cerrar una campaña, todos los pases se actualizan en segundo plano."""

from datetime import date
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.urls import reverse

from fidelizacion.wallet_google import WalletNoConfigurado, objeto_lealtad
from sorteo import pase
from sorteo.models import Campania, CuentaFidelizacion, PaseWallet
from usuarios.models import Usuario

from .base import SorteoBase
from .test_pase import CFG, _ClienteFalso, _preparar


class CambioDeSorteoTests(SorteoBase):
    def setUp(self):
        super().setUp()
        _preparar()
        for destino, valor in (("sorteo.pase.cargar_config", CFG), ("sorteo.pase.ClienteWallet", _ClienteFalso)):
            parche = mock.patch(destino, **({"return_value": valor} if destino.endswith("config") else {"new": valor}))
            parche.start()
            self.addCleanup(parche.stop)
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        resp = self.post("mi-tarjeta/google-wallet/", **self.auth(self.sesion))
        self.assertEqual(resp.status_code, 200, resp.data)
        self.admin = Usuario.objects.create_superuser("jefe", password="x", rol=Usuario.Rol.ADMIN)

    def accion(self, nombre, campania):
        self.client.force_login(self.admin)
        # Los pases se marcan al confirmarse la transacción (on_commit), como en producción.
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("admin:sorteo_campania_changelist"),
                                    {"action": nombre, "_selected_action": [campania.pk]}, follow=True)

    def ultimo(self):
        return _ClienteFalso.publicados[-1]

    def test_cerrar_no_publica_en_la_peticion_solo_marca_los_pases(self):
        publicados = len(_ClienteFalso.publicados)
        resp = self.accion("cerrar", self.campania)
        self.assertContains(resp, "1 pase(s) de Wallet se actualizarán")
        self.assertEqual(len(_ClienteFalso.publicados), publicados)  # nada de Google dentro del admin
        self.assertEqual(PaseWallet.objects.get().estado_sync, PaseWallet.Sync.PENDIENTE)

    def test_al_cerrar_el_pase_dice_terminado_y_conserva_los_puntos_finales(self):
        self.accion("cerrar", self.campania)
        self.assertEqual(pase.procesar_pendientes(), 1)
        estado = self.ultimo()
        self.assertEqual(estado.fecha_sorteo, "Terminado")
        self.assertIn("terminó", estado.aviso)
        self.assertTrue(estado.activo)  # la tarjeta sigue sirviendo para el próximo sorteo
        modulos = {m["id"]: m["body"] for m in objeto_lealtad(CFG, estado)["textModulesData"]}
        self.assertIn("próximo sorteo", modulos["aviso"])
        self.assertEqual(PaseWallet.objects.get().estado_sync, PaseWallet.Sync.SINCRONIZADO)

    def test_en_pausa_avisa_que_las_compras_no_suman(self):
        self.accion("pausar", self.campania)
        pase.procesar_pendientes()
        self.assertEqual(self.ultimo().fecha_sorteo, "En pausa")
        self.assertIn("pausa", self.ultimo().aviso)

    def test_el_siguiente_sorteo_con_otra_regla_llega_al_mismo_pase(self):
        pase_id = PaseWallet.objects.get().pase_id
        self.accion("cerrar", self.campania)
        pase.procesar_pendientes()
        nueva = Campania.objects.create(nombre="Sorteo de verano", bs_por_punto=Decimal("500"),
                                        cierre=date(2027, 3, 1), fecha_sorteo=date(2027, 3, 15))
        self.accion("lanzar", nueva)
        self.assertEqual(Campania.objects.get(pk=nueva.pk).estado, Campania.Estado.ACTIVA)
        pase.procesar_pendientes()

        estado = self.ultimo()
        self.assertEqual((estado.pase_id, estado.bs_por_punto, estado.fecha_sorteo, estado.aviso),
                         (pase_id, "500", "15 mar", ""))
        self.assertEqual((estado.puntos, estado.faltan_bs), (0, 500))  # los puntos se cuentan por campaña
        self.assertEqual(PaseWallet.objects.count(), 1)  # el cliente no vuelve a guardar la tarjeta
        como = {m["id"]: m["body"] for m in objeto_lealtad(CFG, estado)["textModulesData"]}["como"]
        self.assertIn("Cada Bs 500 en facturas aprobadas es 1 ticket", como)

    def test_entre_sorteos_no_se_emiten_tarjetas_nuevas(self):
        self.accion("cerrar", self.campania)
        PaseWallet.objects.all().delete()
        resp = self.post("mi-tarjeta/google-wallet/", **self.auth(self.sesion))
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "campania_inactiva"))

    def test_si_falta_la_configuracion_el_pase_queda_en_error_sin_repetirse(self):
        self.accion("cerrar", self.campania)
        with mock.patch("sorteo.pase.cargar_config", side_effect=WalletNoConfigurado("faltan variables")):
            self.assertEqual(pase.procesar_pendientes(), 1)
            self.assertEqual(pase.procesar_pendientes(), 0)  # no vuelve a la cola por su cuenta
        registro = PaseWallet.objects.get()
        self.assertEqual(registro.estado_sync, PaseWallet.Sync.ERROR)
        self.assertNotIn("variables", registro.ultimo_error)

    def test_el_pase_de_apple_se_marca_para_que_el_iphone_lo_baje(self):
        apple = PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.APPLE,
                                          pase_id="pw-apple-1", estado_sync=PaseWallet.Sync.SINCRONIZADO)
        self.accion("cerrar", self.campania)
        self.assertEqual(pase.procesar_pendientes(), 2)
        apple.refresh_from_db()
        self.assertEqual(apple.estado_sync, PaseWallet.Sync.SINCRONIZADO)
        self.assertIsNotNone(apple.actualizado_en)

    def test_pases_sin_emitir_no_entran_en_la_cola(self):
        PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.APPLE, pase_id="pw-sin")
        self.accion("cerrar", self.campania)
        self.assertEqual(PaseWallet.objects.filter(estado_sync=PaseWallet.Sync.PENDIENTE).count(), 1)

    def test_comando_procesa_por_lotes_y_reintenta_errores(self):
        self.accion("cerrar", self.campania)
        salida = StringIO()
        call_command("sincronizar_pases", "--lote", "1", stdout=salida)
        self.assertIn("1 pase(s) actualizado(s)", salida.getvalue())
        PaseWallet.objects.update(estado_sync=PaseWallet.Sync.ERROR)
        call_command("sincronizar_pases", "--reintentar-errores", stdout=salida)
        self.assertIn("1 pase(s) con error vuelven a la cola", salida.getvalue())
        self.assertEqual(PaseWallet.objects.get().estado_sync, PaseWallet.Sync.SINCRONIZADO)
