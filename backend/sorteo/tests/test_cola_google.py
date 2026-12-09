"""La cola de pases ante los límites de Google: un 429 o una caída pasajera no deja miles de pases en ERROR.

- Fallo pasajero (429, 5xx, red): el pase sigue PENDIENTE y espera cada vez más; recién tras varios, ERROR.
- Fallo permanente (p. ej. 400, dato inválido): ERROR al primero, con auditoría.
- Un 429 frena toda la tanda (GoogleSaturado) y el trabajador pausa.
- El trabajador respeta un ritmo máximo de pases por segundo.
"""

from datetime import timedelta
from io import StringIO
from unittest import mock

import requests
from django.core.management import call_command
from django.test import SimpleTestCase
from django.utils import timezone

from fidelizacion.wallet_google import ClienteWallet, WalletErrorAPI
from sorteo import pase, services
from sorteo.models import CuentaFidelizacion, EventoAuditoria, PaseWallet
from usuarios.models import Usuario

from .base import SorteoBase
from .test_pase import CFG, _ClienteFalso, _preparar

S = PaseWallet.Sync


class ColaGoogleTests(SorteoBase):
    def setUp(self):
        super().setUp()
        _preparar()
        for destino, valor in (("sorteo.pase.cargar_config", CFG), ("sorteo.pase.ClienteWallet", _ClienteFalso)):
            parche = mock.patch(destino, **({"return_value": valor} if destino.endswith("config") else {"new": valor}))
            parche.start()
            self.addCleanup(parche.stop)
        self.n = 0

    def pase_pendiente(self, **campos):
        self.n += 1
        cuenta = CuentaFidelizacion.objects.create(
            nombres=f"Persona{self.n}", apellidos="Prueba", correo=f"p{self.n}@ejemplo.com",
            celular=f"7100000{self.n}", estado=CuentaFidelizacion.Estado.ACTIVA)
        return PaseWallet.objects.create(cuenta=cuenta, plataforma=PaseWallet.Plataforma.GOOGLE,
                                         pase_id=f"pw-cola-{self.n}", estado_sync=S.PENDIENTE, **campos)

    def fallar_con(self, error):
        parche = mock.patch.object(_ClienteFalso, "publicar_pase", side_effect=error)
        parche.start()
        self.addCleanup(parche.stop)

    def test_un_fallo_pasajero_deja_el_pase_en_la_cola_con_espera(self):
        registro = self.pase_pendiente()
        self.fallar_con(WalletErrorAPI("Google 503", estado=503))
        antes = timezone.now()
        self.assertEqual(pase.procesar_pendientes(), 1)
        registro.refresh_from_db()
        self.assertEqual(registro.estado_sync, S.PENDIENTE)
        self.assertEqual(registro.fallos_seguidos, 1)
        self.assertGreaterEqual(registro.proximo_intento, antes + timedelta(seconds=pase.ESPERA_COLA_BASE_SEGUNDOS))
        self.assertFalse(EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.WALLET_ERROR).exists())
        # Todavía no es su turno: la siguiente vuelta no lo toca.
        self.assertEqual(pase.procesar_pendientes(), 0)

    def test_la_red_caida_tambien_es_pasajera(self):
        registro = self.pase_pendiente()
        self.fallar_con(requests.ConnectionError("sin red"))
        pase.procesar_pendientes()
        registro.refresh_from_db()
        self.assertEqual((registro.estado_sync, registro.fallos_seguidos), (S.PENDIENTE, 1))

    def test_la_espera_crece_y_respeta_retry_after(self):
        self.assertEqual(pase._espera_cola(1, None), 30)
        self.assertEqual(pase._espera_cola(3, None), 120)
        self.assertEqual(pase._espera_cola(20, None), pase.ESPERA_COLA_MAX_SEGUNDOS)
        self.assertEqual(pase._espera_cola(1, 90), 90)  # Google pidió más que nuestra espera
        self.assertEqual(pase._espera_cola(1, 10**6), pase.ESPERA_COLA_MAX_SEGUNDOS)

    def test_tras_varios_fallos_pasajeros_queda_en_error(self):
        registro = self.pase_pendiente(fallos_seguidos=pase.FALLOS_PASAJEROS_MAX - 1)
        self.fallar_con(WalletErrorAPI("Google 500", estado=500))
        pase.procesar_pendientes()
        registro.refresh_from_db()
        self.assertEqual(registro.estado_sync, S.ERROR)
        self.assertIsNone(registro.proximo_intento)
        self.assertTrue(EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.WALLET_ERROR).exists())

    def test_un_error_permanente_va_directo_a_error(self):
        registro = self.pase_pendiente()
        self.fallar_con(WalletErrorAPI("Google rechazó el pase (400)", estado=400))
        pase.procesar_pendientes()
        registro.refresh_from_db()
        self.assertEqual(registro.estado_sync, S.ERROR)

    def test_al_publicarse_bien_se_limpia_la_espera(self):
        registro = self.pase_pendiente(fallos_seguidos=3, proximo_intento=timezone.now() - timedelta(seconds=1))
        self.assertEqual(pase.procesar_pendientes(), 1)
        registro.refresh_from_db()
        self.assertEqual((registro.estado_sync, registro.fallos_seguidos, registro.proximo_intento),
                         (S.SINCRONIZADO, 0, None))

    def test_un_bloqueo_durante_la_publicacion_se_conserva_para_la_siguiente(self):
        registro = self.pase_pendiente()
        vistos = []

        def publicar(cliente, estado, *, avisar=False):
            vistos.append(estado.activo)
            services.cambiar_bloqueo(registro.cuenta_id, None, "Bloqueo por revisión", bloquear=True)

        with mock.patch.object(_ClienteFalso, "publicar_pase", new=publicar):
            pase.procesar_pendientes()
        self.assertEqual(vistos, [True])
        registro.refresh_from_db()
        self.assertEqual((registro.estado_sync, registro.version_cambios), (S.PENDIENTE, 2))
        # La siguiente vuelta toma la cuenta actual, aunque el llamador conserve un objeto antiguo.
        pase.publicar_google(registro.cuenta, entre_sorteos=True)
        self.assertFalse(_ClienteFalso.publicados[-1].activo)
        registro.refresh_from_db()
        self.assertEqual(registro.estado_sync, S.SINCRONIZADO)

    def test_revocar_un_pase_que_ya_estaba_pendiente_no_pierde_el_qr_nuevo(self):
        registro = self.pase_pendiente()
        codigos = []

        def publicar(cliente, estado, *, avisar=False):
            codigos.append(estado.codigo)
            services.revocar_codigo(registro.cuenta_id, None, "Código compartido")

        with mock.patch.object(_ClienteFalso, "publicar_pase", new=publicar):
            pase.procesar_pendientes()
        registro.refresh_from_db()
        self.assertEqual((registro.estado_sync, registro.version_cambios), (S.PENDIENTE, 2))
        pase.procesar_pendientes()
        self.assertNotEqual(_ClienteFalso.publicados[-1].codigo, codigos[0])

    def test_cambios_durante_la_primera_emision_tambien_se_encolan(self):
        registro = self.pase_pendiente()
        PaseWallet.objects.filter(pk=registro.pk).update(estado_sync=S.SIN_EMITIR)

        def bloquear(cliente, estado, *, avisar=False):
            services.cambiar_bloqueo(registro.cuenta_id, None, "Bloqueo mientras se emite", bloquear=True)

        with mock.patch.object(_ClienteFalso, "publicar_pase", new=bloquear):
            pase.publicar_google(registro.cuenta, entre_sorteos=True)
        registro.refresh_from_db()
        self.assertEqual((registro.estado_sync, registro.version_cambios), (S.PENDIENTE, 2))

    def test_dos_respuestas_fuera_de_orden_no_cancelan_la_reparacion(self):
        anterior = self.pase_pendiente()
        anterior.cuenta.pases.encolar()
        nuevo = PaseWallet.objects.get(pk=anterior.pk)
        # Google recibió primero el estado nuevo y luego el antiguo; las respuestas terminan al revés.
        pase._completar_publicacion(anterior, puntos=0)
        pase._completar_publicacion(nuevo, puntos=1)
        nuevo.refresh_from_db()
        self.assertEqual(nuevo.estado_sync, S.PENDIENTE)
        pase.procesar_pendientes()
        nuevo.refresh_from_db()
        self.assertEqual(nuevo.estado_sync, S.SINCRONIZADO)

    def test_error_de_una_version_antigua_no_sobrescribe_el_reintento_nuevo(self):
        registro = self.pase_pendiente()

        def fallar(cliente, estado, *, avisar=False):
            registro.cuenta.pases.encolar(reiniciar_reintentos=True)
            raise WalletErrorAPI("Google rechazó la versión antigua", estado=400)

        with mock.patch.object(_ClienteFalso, "publicar_pase", new=fallar):
            pase.procesar_pendientes()
        registro.refresh_from_db()
        self.assertEqual((registro.estado_sync, registro.fallos_seguidos), (S.PENDIENTE, 0))
        self.assertFalse(EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.WALLET_ERROR).exists())

    def test_encolar_cambios_respeta_la_espera_de_google_y_no_emite_pases_nuevos(self):
        espera = timezone.now() + timedelta(minutes=5)
        registro = self.pase_pendiente(proximo_intento=espera, fallos_seguidos=2)
        sin_emitir = PaseWallet.objects.create(cuenta=registro.cuenta, plataforma="APPLE", pase_id="pw-sin-emitir")
        registro.cuenta.pases.encolar()
        registro.refresh_from_db()
        sin_emitir.refresh_from_db()
        self.assertEqual((registro.proximo_intento, registro.fallos_seguidos), (espera, 2))
        self.assertEqual((sin_emitir.estado_sync, sin_emitir.version_cambios), (S.SIN_EMITIR, 0))

    def test_un_429_frena_toda_la_tanda(self):
        primero, segundo = self.pase_pendiente(), self.pase_pendiente()
        self.fallar_con(WalletErrorAPI("Too Many Requests", estado=429, reintentar_en=45))
        with self.assertRaises(pase.GoogleSaturado) as ctx:
            pase.procesar_pendientes()
        self.assertEqual(ctx.exception.espera, 45)
        primero.refresh_from_db()
        segundo.refresh_from_db()
        self.assertEqual((primero.estado_sync, primero.fallos_seguidos), (S.PENDIENTE, 1))
        self.assertEqual((segundo.fallos_seguidos, segundo.proximo_intento), (0, None))  # ni lo intentó

    def test_respeta_el_ritmo_maximo(self):
        self.pase_pendiente()
        self.pase_pendiente()
        with mock.patch("sorteo.pase.time.sleep") as dormir:
            pase.procesar_pendientes(por_segundo=5)
        self.assertEqual(dormir.call_count, 2)
        self.assertLessEqual(max(c.args[0] for c in dormir.call_args_list), 0.2)

    def test_el_trabajador_pausa_cuando_google_pide_esperar(self):
        self.pase_pendiente()
        self.fallar_con(WalletErrorAPI("Too Many Requests", estado=429, reintentar_en=10**6))
        salida = StringIO()
        with mock.patch("sorteo.management.commands.sincronizar_pases.time.sleep") as dormir:
            call_command("sincronizar_pases", "--por-segundo", "0", stdout=salida)
        dormir.assert_called_once_with(pase.PAUSA_POR_LIMITE_MAX_SEGUNDOS)
        self.assertIn("pidió esperar", salida.getvalue())

    def test_reintentar_desde_el_panel_borra_la_espera(self):
        registro = self.pase_pendiente()
        PaseWallet.objects.filter(pk=registro.pk).update(estado_sync=S.ERROR, fallos_seguidos=8)
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(admin)
        self.assertEqual(self.post("admin/pases/reintentar/").status_code, 200)
        registro.refresh_from_db()
        self.assertEqual((registro.estado_sync, registro.fallos_seguidos, registro.proximo_intento),
                         (S.PENDIENTE, 0, None))


class ErrorDeGoogleTests(SimpleTestCase):
    """El cliente de Google dice qué código respondió y cuánto pidió esperar."""

    def respuesta(self, codigo, cabeceras=None):
        r = requests.Response()
        r.status_code, r._content = codigo, b"{}"
        r.headers.update(cabeceras or {})
        return r

    def test_429_con_retry_after(self):
        sesion = mock.Mock()
        sesion.get.return_value = self.respuesta(429, {"Retry-After": "30"})
        cliente = ClienteWallet(CFG, sesion, reintentos_max=0)
        cliente._token, cliente._vence = "t", 10**12
        with self.assertRaises(WalletErrorAPI) as ctx:
            cliente._guardar("loyaltyObject", {"id": "x.1"})
        error = ctx.exception
        self.assertEqual((error.estado, error.reintentar_en), (429, 30.0))
        self.assertTrue(error.transitorio)
        self.assertTrue(error.limite_de_google)

    def test_400_no_es_pasajero(self):
        error = WalletErrorAPI("mal", estado=400)
        self.assertFalse(error.transitorio)
        self.assertFalse(error.limite_de_google)
        self.assertTrue(WalletErrorAPI("sin respuesta").transitorio)  # red o plazo agotado
