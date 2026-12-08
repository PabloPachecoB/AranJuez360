"""Avisos de Wallet: suena en Android al subir los puntos, y mensajes del Paseo a todas las tarjetas.

Google acepta como mucho 3 avisos con sonido por pase cada 24 h: los de puntos usan 2 y siempre queda 1 para
un mensaje del Paseo; pasado el cupo, el contenido llega igual pero en silencio.
"""

import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.management import call_command
from django.utils import timezone

from empresas.models import Empresa
from fidelizacion.test_wallet_apple import config_de_prueba
from fidelizacion.wallet_apple import contenido_pase
from fidelizacion.wallet_google import EstadoTarjeta, WalletErrorAPI, mensaje_google, objeto_lealtad
from sorteo import mensajes, pase, services
from sorteo.errores import SorteoError
from sorteo.models import CompraSorteo, CuentaFidelizacion, MensajeClientes, PaseWallet
from usuarios.models import Usuario

from .base import SorteoBase
from .test_pase import CFG, _ClienteFalso, _preparar

ADMIN = "/api/v1/sorteo/admin/mensajes/"


class _ConGoogleFalso(SorteoBase):
    def setUp(self):
        super().setUp()
        _preparar()
        for destino, valor in (("sorteo.pase.cargar_config", CFG), ("sorteo.mensajes.cargar_config", CFG)):
            parche = mock.patch(destino, return_value=valor)
            parche.start()
            self.addCleanup(parche.stop)
        parche = mock.patch("sorteo.pase.ClienteWallet", new=_ClienteFalso)
        parche.start()
        self.addCleanup(parche.stop)
        self.local = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        self._n = 0

    def cuenta(self, estado=CuentaFidelizacion.Estado.ACTIVA):
        self._n += 1
        return CuentaFidelizacion.objects.create(
            nombres=f"Cliente{self._n}", apellidos="Prueba", correo=f"c{self._n}@x.bo",
            celular=f"7{self._n:07d}", estado=estado)

    def con_pase(self, plataforma=PaseWallet.Plataforma.GOOGLE, **kwargs):
        c = self.cuenta(**kwargs)
        p = PaseWallet.objects.create(cuenta=c, plataforma=plataforma, pase_id=f"pw-{uuid.uuid4().hex[:10]}",
                                      estado_sync=PaseWallet.Sync.SINCRONIZADO)
        return c, p

    def compra(self, cuenta, monto="200"):
        CompraSorteo.objects.create(
            cuenta=cuenta, campania=self.campania, empresa=self.local,
            codigo_tarjeta=services.asegurar_codigo(cuenta).codigo, comprobante=f"F-{uuid.uuid4().hex[:8]}",
            monto=Decimal(monto), clave_idempotencia=uuid.uuid4())


class AvisoPorPuntosTests(_ConGoogleFalso):
    def setUp(self):
        super().setUp()
        self.c = self.cuenta()

    def publicar(self):
        pase.publicar_google(self.c)
        return PaseWallet.objects.get(cuenta=self.c)

    def test_al_crear_el_pase_no_suena(self):
        p = self.publicar()
        self.assertEqual(_ClienteFalso.avisos, [False])
        self.assertEqual((p.puntos_publicados, p.avisos_google), (0, []))

    def test_suena_cuando_suben_los_puntos(self):
        self.publicar()
        self.compra(self.c)
        p = self.publicar()
        self.assertEqual(_ClienteFalso.avisos, [False, True])
        self.assertEqual(p.puntos_publicados, 1)
        self.assertEqual(len(p.avisos_google), 1)

    def test_no_suena_si_los_puntos_no_suben(self):
        self.publicar()
        self.compra(self.c, "50")  # Bs 50 no completa un punto
        self.publicar()
        self.assertEqual(_ClienteFalso.avisos, [False, False])

    def test_como_mucho_dos_avisos_por_puntos_al_dia(self):
        self.publicar()
        for _ in range(3):
            self.compra(self.c)
            self.publicar()
        self.assertEqual(_ClienteFalso.avisos, [False, True, True, False])
        self.assertEqual(len(PaseWallet.objects.get(cuenta=self.c).avisos_google), 2)

    def test_los_avisos_de_ayer_no_cuentan(self):
        self.publicar()
        viejo = (timezone.now() - timedelta(hours=25)).isoformat()
        PaseWallet.objects.filter(cuenta=self.c).update(avisos_google=[viejo, viejo])
        self.compra(self.c)
        p = self.publicar()
        self.assertTrue(_ClienteFalso.avisos[-1])
        self.assertEqual(len(p.avisos_google), 1)  # los de hace más de 24 h se descartan

    def test_si_google_rechaza_el_aviso_no_gasta_cupo(self):
        self.publicar()
        _ClienteFalso.rechazar_aviso = True
        self.compra(self.c)
        p = self.publicar()
        self.assertEqual((p.puntos_publicados, p.avisos_google), (1, []))

    def test_desde_la_cola_tambien_suena(self):
        self.publicar()
        self.compra(self.c)
        PaseWallet.objects.filter(cuenta=self.c).update(estado_sync=PaseWallet.Sync.PENDIENTE)
        pase.procesar_pendientes()
        self.assertEqual(_ClienteFalso.avisos, [False, True])


class MensajeEnElPaseTests(SorteoBase):
    ESTADO = EstadoTarjeta(codigo="PA-AAAAAA", puntos=1, participaciones=1, faltan_bs=100, pendientes=0,
                           fecha_sorteo="20 dic", mensajes=(("paseo-msg-2", "¡Faltan 3 días!", "El sorteo es el 20."),
                                                            ("paseo-msg-1", "Hola", "Bienvenido.")))

    def test_google_lleva_los_mensajes_sin_sonido(self):
        objeto = objeto_lealtad(CFG, self.ESTADO)
        self.assertEqual([m["id"] for m in objeto["messages"]], ["paseo-msg-2", "paseo-msg-1"])
        self.assertEqual({m["messageType"] for m in objeto["messages"]}, {"TEXT"})
        self.assertEqual(mensaje_google("x", "t", "b", avisar=True)["messageType"], "TEXT_AND_NOTIFY")

    def test_apple_muestra_el_mas_nuevo_con_aviso(self):
        reverso = contenido_pase(config_de_prueba(), self.ESTADO)["storeCard"]["backFields"]
        self.assertEqual(reverso[0], {"key": "mensaje", "label": "¡Faltan 3 días!", "value": "El sorteo es el 20.",
                                      "changeMessage": "%@"})

    def test_sin_mensajes_no_agrega_nada(self):
        estado = EstadoTarjeta(codigo="PA-AAAAAA", puntos=0, participaciones=0, faltan_bs=200, pendientes=0,
                               fecha_sorteo="20 dic")
        self.assertNotIn("messages", objeto_lealtad(CFG, estado))
        reverso = contenido_pase(config_de_prueba(), estado)["storeCard"]["backFields"]
        self.assertNotIn("mensaje", [f["key"] for f in reverso])


class MensajesClientesTests(_ConGoogleFalso):
    def setUp(self):
        super().setUp()
        self.admin = Usuario.objects.create_user("admin@paseo.test", password="x", rol=Usuario.Rol.ADMIN)

    def crear(self, titulo="Faltan 3 días", texto="El sorteo es el sábado 20 a las 18:00."):
        return mensajes.crear(self.admin, titulo, texto)

    def test_valida_el_texto(self):
        self.con_pase()
        for titulo, texto in (("", "Texto válido"), ("Hola", "abc"), ("x" * 41, "Texto válido"),
                              ("Hola", "y" * 301), ("Hola", "<b>negrita</b> no")):
            with self.subTest(titulo=titulo[:10], texto=texto[:10]), self.assertRaises(SorteoError) as e:
                mensajes.crear(self.admin, titulo, texto)
            self.assertEqual(e.exception.codigo, "mensaje_invalido")

    def test_sin_tarjetas_en_wallet_no_se_crea(self):
        with self.assertRaises(SorteoError) as e:
            self.crear()
        self.assertEqual(e.exception.codigo, "sin_tarjetas")

    def test_uno_a_la_vez(self):
        self.con_pase()
        self.crear()
        with self.assertRaises(SorteoError) as e:
            self.crear()
        self.assertEqual(e.exception.codigo, "mensaje_en_curso")

    def test_llega_a_las_tarjetas_activas_con_aviso(self):
        _, p1 = self.con_pase()
        _, p2 = self.con_pase()
        self.con_pase(estado=CuentaFidelizacion.Estado.BLOQUEADA)
        self.con_pase(estado=CuentaFidelizacion.Estado.BAJA)
        m = self.crear()
        self.assertEqual(m.total, 2)
        self.assertEqual(mensajes.procesar(), 2)
        self.assertEqual(mensajes.procesar(), 0)  # nada más: termina
        m.refresh_from_db()
        self.assertEqual((m.estado, m.enviados, m.con_aviso, m.errores), ("TERMINADO", 2, 2, 0))
        self.assertIsNotNone(m.terminado_en)
        self.assertEqual([(x[0], x[1], x[4]) for x in _ClienteFalso.mensajes],
                         [(p1.pase_id, f"paseo-msg-{m.pk}", True), (p2.pase_id, f"paseo-msg-{m.pk}", True)])
        self.assertEqual(len(PaseWallet.objects.get(pk=p1.pk).avisos_google), 1)

    def test_sin_cupo_de_google_llega_en_silencio(self):
        _, p = self.con_pase()
        ahora = timezone.now().isoformat()
        PaseWallet.objects.filter(pk=p.pk).update(avisos_google=[ahora] * 3)
        m = self.crear()
        mensajes.procesar()
        m.refresh_from_db()
        self.assertEqual((m.enviados, m.con_aviso), (1, 0))
        self.assertFalse(_ClienteFalso.mensajes[0][4])

    def test_si_google_pide_esperar_sigue_donde_quedo_sin_repetir(self):
        _, p1 = self.con_pase()
        _, p2 = self.con_pase()
        m = self.crear()
        limite = WalletErrorAPI("cuota", estado=429)
        # p1 llega; p2: 429 con aviso y otra vez sin aviso (Google está saturado): pausa.
        _ClienteFalso.error_mensaje = [None, limite, limite]
        with self.assertRaises(pase.GoogleSaturado):
            mensajes.procesar()
        m.refresh_from_db()
        self.assertEqual((m.enviados, m.ultimo_pase_id), (1, p1.pk))
        mensajes.procesar()
        m.refresh_from_db()
        self.assertEqual([x[0] for x in _ClienteFalso.mensajes], [p1.pase_id, p2.pase_id])
        self.assertEqual(m.enviados, 2)

    def test_un_429_por_el_cupo_del_pase_reintenta_sin_aviso(self):
        self.con_pase()
        m = self.crear()
        _ClienteFalso.error_mensaje = [WalletErrorAPI("cupo del pase", estado=429)]
        mensajes.procesar()
        m.refresh_from_db()
        self.assertEqual((m.enviados, m.con_aviso), (1, 0))

    def test_un_pase_con_error_no_frena_a_los_demas(self):
        self.con_pase()
        self.con_pase()
        m = self.crear()
        _ClienteFalso.error_mensaje = [WalletErrorAPI("no existe", estado=404)]
        mensajes.procesar()
        m.refresh_from_db()
        self.assertEqual((m.enviados, m.errores), (1, 1))

    def test_apple_queda_en_cola_para_avisar_al_iphone(self):
        _, p = self.con_pase(PaseWallet.Plataforma.APPLE)
        m = self.crear()
        p.refresh_from_db()
        self.assertEqual(p.estado_sync, PaseWallet.Sync.PENDIENTE)
        m.refresh_from_db()
        self.assertEqual(m.estado, "TERMINADO")  # sin pases de Google no hay nada más que enviar

    def test_el_pase_de_google_muestra_el_mensaje_solo_cuando_ya_le_llego(self):
        _, p1 = self.con_pase()
        _, p2 = self.con_pase()
        m = self.crear()
        self.assertEqual(pase.mensajes_del_pase(p1), ())  # todavía no le llegó: lo agrega el envío, con aviso
        MensajeClientes.objects.filter(pk=m.pk).update(ultimo_pase_id=p1.pk)
        self.assertEqual(pase.mensajes_del_pase(p1)[0][0], f"paseo-msg-{m.pk}")
        self.assertEqual(pase.mensajes_del_pase(p2), ())
        _, apple = self.con_pase(PaseWallet.Plataforma.APPLE)
        self.assertEqual(len(pase.mensajes_del_pase(apple)), 1)  # Apple: el pase lo lleva desde el principio

    def test_el_trabajador_envia_el_mensaje(self):
        self.con_pase()
        m = self.crear()
        with mock.patch("sorteo.management.commands.sincronizar_pases.time.sleep"):
            call_command("sincronizar_pases", stdout=mock.MagicMock())
        mensajes.procesar()  # la tanda siguiente lo da por terminado
        m.refresh_from_db()
        self.assertEqual((m.enviados, m.estado), (1, "TERMINADO"))


class MensajesApiTests(_ConGoogleFalso):
    def test_solo_el_admin_del_paseo(self):
        self.con_pase()
        datos = {"titulo": "Hola", "texto": "Mensaje de prueba"}
        self.assertEqual(self.client.get(ADMIN).status_code, 401)
        for rol in (Usuario.Rol.NEGOCIO, Usuario.Rol.CAJERO, Usuario.Rol.CLIENTE):
            self.client.force_authenticate(Usuario.objects.create_user(f"{rol}@x.bo", password="x", rol=rol))
            self.assertEqual(self.client.get(ADMIN).status_code, 403, rol)
            self.assertEqual(self.client.post(ADMIN, datos, format="json").status_code, 403, rol)
        self.assertFalse(MensajeClientes.objects.exists())

    def test_el_admin_ve_el_alcance_y_envia(self):
        self.con_pase()
        self.con_pase(PaseWallet.Plataforma.APPLE)
        admin = Usuario.objects.create_user("admin@paseo.test", password="x", rol=Usuario.Rol.ADMIN,
                                            first_name="Ana", last_name="Rojas")
        self.client.force_authenticate(admin)
        r = self.client.get(ADMIN)
        self.assertEqual(r.data["alcance"], {"google": 1, "apple": 1})
        r = self.client.post(ADMIN, {"titulo": "  Faltan   3 días ", "texto": "El sorteo es el 20."}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["titulo"], r.data["estado"], r.data["total"], r.data["creado_por"]),
                         ("Faltan 3 días", "EN_COLA", 1, "Ana Rojas"))
        self.assertEqual(self.client.get(ADMIN).data["mensajes"][0]["id"], r.data["id"])
        r = self.client.post(ADMIN, {"titulo": "Otro", "texto": "Segundo mensaje"}, format="json")
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "mensaje_en_curso"))
