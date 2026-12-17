"""Cupo propio de envíos de correo: tickets y avisos se frenan antes que los códigos."""

import uuid
from datetime import timedelta

from django.core import mail
from django.core.mail import get_connection, send_mail
from django.core.mail.backends.locmem import EmailBackend as LocMem
from django.test import override_settings
from django.utils import timezone

from paseo_erp.correo import ConCupoMixin, CupoCorreoAgotado, conexion_prioritaria
from sorteo.models import Campania, DesafioContacto, TicketSorteo
from usuarios.models import EnvioCorreo, Usuario

from .base import SorteoBase

HOY = timezone.localdate()


class BackendDePrueba(ConCupoMixin, LocMem):
    """Igual que el backend de producción en el cupo, pero guarda los correos en mail.outbox."""


def mandar(prioritario=False, **opciones):
    conexion = conexion_prioritaria(**opciones) if prioritario else get_connection(**opciones)
    return send_mail("Asunto", "Cuerpo", "avisos@ejemplo.com", ["alguien@ejemplo.com"], connection=conexion)


def ya_enviados(cantidad, hace=timedelta(minutes=5)):
    """Simula `cantidad` correos enviados hace `hace`."""
    nuevos = EnvioCorreo.objects.bulk_create([EnvioCorreo() for _ in range(cantidad)])
    EnvioCorreo.objects.filter(pk__in=[e.pk for e in nuevos]).update(enviado_en=timezone.now() - hace)


BACKEND = "sorteo.tests.test_cupo_correo.BackendDePrueba"


@override_settings(EMAIL_BACKEND=BACKEND, EMAIL_CUPO_24H=10, EMAIL_CUPO_HORA=0, EMAIL_CUPO_RESERVA=20)
class CupoCorreoTests(SorteoBase):
    def test_cada_envio_queda_contado(self):
        mandar()
        mandar(prioritario=True)
        self.assertEqual(EnvioCorreo.objects.count(), 2)
        self.assertEqual(EnvioCorreo.objects.filter(prioritario=True).count(), 1)

    def test_lo_que_puede_esperar_se_frena_al_80_por_ciento(self):
        ya_enviados(8)
        with self.assertRaises(CupoCorreoAgotado):
            mandar()
        self.assertEqual(len(mail.outbox), 0)

    def test_los_codigos_usan_la_reserva_hasta_el_100_por_ciento(self):
        ya_enviados(8)
        mandar(prioritario=True)
        mandar(prioritario=True)
        self.assertEqual(len(mail.outbox), 2)
        with self.assertRaises(CupoCorreoAgotado):
            mandar(prioritario=True)

    def test_lo_de_hace_mas_de_24_horas_no_cuenta_y_lo_de_2_dias_se_borra(self):
        ya_enviados(10, hace=timedelta(hours=30))
        ya_enviados(3, hace=timedelta(days=3))
        mandar()  # hay cupo: lo de hace más de 24 h ya no cuenta
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(EnvioCorreo.objects.filter(enviado_en__lt=timezone.now() - timedelta(days=2)).exists())
        self.assertEqual(EnvioCorreo.objects.count(), 11)  # los 10 de hace 30 h + el nuevo

    def test_fail_silently_no_lanza(self):
        ya_enviados(10)
        self.assertEqual(mandar(prioritario=True, fail_silently=True), 0)
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(EMAIL_CUPO_24H=0, EMAIL_CUPO_HORA=5)
    def test_el_tope_por_hora_tambien_frena(self):
        ya_enviados(4)  # 80 % de 5
        with self.assertRaises(CupoCorreoAgotado):
            mandar()
        mandar(prioritario=True)
        EnvioCorreo.objects.update(enviado_en=timezone.now() - timedelta(hours=2))  # pasó la hora
        mandar()
        self.assertEqual(len(mail.outbox), 2)

    @override_settings(EMAIL_CUPO_24H=0, EMAIL_CUPO_HORA=0)
    def test_sin_tope_no_frena_ni_cuenta_nada(self):
        ya_enviados(5000)
        mandar()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(EnvioCorreo.objects.count(), 5000)  # sin tope no se registra el envío

    def test_sin_cupo_el_registro_avisa_y_no_deja_un_codigo_que_nunca_llego(self):
        ya_enviados(10)
        r = self.registrar()
        self.assertEqual((r.status_code, r.data["codigo"]), (503, "envio_fallido"))
        self.assertFalse(DesafioContacto.objects.exists())

    def test_el_codigo_de_la_tarjeta_sale_con_la_reserva(self):
        ya_enviados(8)  # tickets y avisos ya frenados
        self.assertEqual(self.registrar().status_code, 201)
        self.assertEqual(len(mail.outbox), 1)


@override_settings(EMAIL_BACKEND=BACKEND, EMAIL_CUPO_24H=10, EMAIL_CUPO_HORA=0, EMAIL_CUPO_RESERVA=20)
class CupoTicketsTests(SorteoBase):
    def test_sin_cupo_para_avisos_los_tickets_se_emiten_igual(self):
        Campania.objects.filter(pk=self.campania.pk).update(
            nombre="Navidad Paseo", bs_por_punto=300, monto_minimo_compra=50, prefijo_ticket="N",
            inicio=HOY - timedelta(days=4), cierre=HOY + timedelta(days=20), fecha_sorteo=HOY + timedelta(days=21))
        tarjeta = self.activar().data["tarjeta"]
        self.client.force_authenticate(
            Usuario.objects.create_user("recepcion@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR))
        EnvioCorreo.objects.all().delete()
        ya_enviados(8)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post("recepcion/compras/", {"codigo": tarjeta["codigo"], "comprobante": "1", "monto": "650",
                                                 "nit_emisor": "1020304025", "clave": str(uuid.uuid4()),
                                                 "fecha_factura": HOY.isoformat()})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(TicketSorteo.objects.count(), 2)  # el ticket vale aunque su correo espere
        self.assertFalse([m for m in mail.outbox if "ticket" in m.subject.lower()])


@override_settings(EMAIL_BACKEND=BACKEND, EMAIL_CUPO_24H=10, EMAIL_CUPO_HORA=0, EMAIL_CUPO_RESERVA=20)
class CupoAgotadoPanelTests(SorteoBase):
    """Sin cupo ni para los prioritarios: el panel responde 503 claro (no 500) y no deja nada a medias."""

    def setUp(self):
        super().setUp()
        from usuarios.models import CodigoVerificacion

        self.CodigoVerificacion = CodigoVerificacion
        self.usuario = Usuario.objects.create_user("ana@ejemplo.com", email="ana@ejemplo.com", password="PaseoSeguro9",
                                                   rol=Usuario.Rol.CLIENTE, email_verificado=True)
        ya_enviados(10)

    def test_reenviar_acceso_sin_cupo_avisa_y_no_cambia_la_contrasena(self):
        from usuarios import services as cuentas

        with self.assertRaises(cuentas.AccesoNoEnviado):
            cuentas.reenviar_acceso(self.usuario, "Ana")
        self.usuario.refresh_from_db()
        self.assertTrue(self.usuario.check_password("PaseoSeguro9"))

    def test_login_del_panel_sin_cupo_responde_503(self):
        r = self.client.post("/api/v1/auth/login/", {"email": "ana@ejemplo.com", "password": "PaseoSeguro9"},
                             format="json")
        self.assertEqual((r.status_code, r.data["detail"].code), (503, "codigo_no_enviado"))
        self.assertFalse(self.CodigoVerificacion.objects.exists())  # el código que no salió no queda guardado

    def test_si_el_reenvio_no_sale_el_codigo_anterior_sigue_valiendo(self):
        from usuarios import verificacion

        EnvioCorreo.objects.all().delete()
        anterior = verificacion.emitir_codigo(self.usuario, self.CodigoVerificacion.Proposito.LOGIN)
        ya_enviados(10)
        with self.assertRaises(verificacion.CodigoNoEnviado):
            verificacion.emitir_codigo(self.usuario, self.CodigoVerificacion.Proposito.LOGIN)
        anterior.refresh_from_db()
        self.assertFalse(anterior.usado)
        self.assertEqual(self.CodigoVerificacion.objects.count(), 1)
