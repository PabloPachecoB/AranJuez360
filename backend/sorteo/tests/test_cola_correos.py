"""Cola de correos de tickets: la recepción no espera al correo, se reintenta y se agrupa por cuenta."""

import uuid
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from paseo_erp.correo import CupoCorreoAgotado
from sorteo import cola_correos
from sorteo.models import CorreoTickets, CuentaFidelizacion, TicketSorteo

from .test_tickets import TicketsRecepcionTests


def correos_de_tickets():
    return [m for m in mail.outbox if "ticket" in m.subject.lower()]


def ya_toca():
    CorreoTickets.objects.update(proximo_intento=timezone.now() - timedelta(seconds=1))


@override_settings(SORTEO_TICKETS_EN_COLA=True)
class ColaCorreosTicketsTests(TicketsRecepcionTests):
    """Hereda las pruebas de tickets: todas deben seguir valiendo con la cola encendida."""

    def test_correo_con_los_tickets_nuevos(self):
        # Con cola, el correo sale cuando pasa el trabajador, no al confirmar la compra.
        with self.captureOnCommitCallbacks(execute=True):
            self.validar("1", "650")
        self.assertEqual(correos_de_tickets(), [])
        self.assertEqual(CorreoTickets.objects.count(), 1)
        self.assertEqual(cola_correos.procesar(), 1)
        correo = correos_de_tickets()
        self.assertEqual(len(correo), 1)
        self.assertEqual(correo[0].to, [self.cuenta.correo])
        self.assertIn("N-000001", correo[0].body)
        self.assertIn("N-000002", correo[0].body)
        self.assertEqual(correo[0].attachments[0][2], "application/pdf")
        self.assertIsNotNone(CorreoTickets.objects.get().enviado_en)
        self.assertEqual(cola_correos.procesar(), 0)  # no se repite
        self.assertEqual(len(correos_de_tickets()), 1)

    def test_reintento_con_la_misma_clave_no_duplica_tickets(self):
        clave = uuid.uuid4()
        self.assertEqual(self.validar("1", "600", clave=clave).status_code, 201)
        r = self.validar("1", "600", clave=clave)
        self.assertEqual((r.status_code, r.data["ya_registrada"]), (200, True))
        self.assertEqual(TicketSorteo.objects.count(), 2)
        self.assertEqual(CorreoTickets.objects.count(), 1)  # un solo correo en cola
        cola_correos.procesar()
        self.assertEqual(len(correos_de_tickets()), 1)

    def test_varias_compras_seguidas_salen_en_un_solo_correo(self):
        self.validar("1", "300")
        self.validar("2", "600")
        self.assertEqual(CorreoTickets.objects.count(), 2)
        cola_correos.procesar()
        correo = correos_de_tickets()
        self.assertEqual(len(correo), 1)
        self.assertIn("Tienes 3 tickets nuevos", correo[0].subject)
        for codigo in ("N-000001", "N-000002", "N-000003"):
            self.assertIn(codigo, correo[0].body)
        self.assertEqual(CorreoTickets.objects.filter(enviado_en__isnull=False).count(), 2)

    def test_si_falla_se_reintenta_con_espera_y_luego_sale(self):
        self.validar("1", "300")
        with mock.patch("sorteo.tickets.EmailMultiAlternatives.send", side_effect=OSError("smtp caído")):
            self.assertEqual(cola_correos.procesar(), 0)
        pendiente = CorreoTickets.objects.get()
        self.assertEqual((pendiente.intentos, pendiente.ultimo_error, pendiente.enviado_en), (1, "OSError", None))
        self.assertGreater(pendiente.proximo_intento, timezone.now())
        self.assertEqual(cola_correos.procesar(), 0)  # todavía no toca
        ya_toca()
        self.assertEqual(cola_correos.procesar(), 1)
        self.assertEqual(len(correos_de_tickets()), 1)

    def test_tras_todos_los_reintentos_se_descarta_y_el_ticket_sigue(self):
        self.validar("1", "300")
        with mock.patch("sorteo.tickets.EmailMultiAlternatives.send", side_effect=OSError):
            for _ in range(len(cola_correos.ESPERAS_MINUTOS) + 1):
                ya_toca()
                cola_correos.procesar()
        pendiente = CorreoTickets.objects.get()
        self.assertTrue(pendiente.descartado)
        self.assertEqual(TicketSorteo.objects.filter(estado=TicketSorteo.Estado.VALIDO).count(), 1)
        ya_toca()
        self.assertEqual(cola_correos.procesar(), 0)

    def test_sin_cupo_espera_sin_gastar_intentos(self):
        self.validar("1", "300")
        with mock.patch("sorteo.tickets.EmailMultiAlternatives.send", side_effect=CupoCorreoAgotado):
            cola_correos.procesar()
        pendiente = CorreoTickets.objects.get()
        self.assertEqual((pendiente.intentos, pendiente.descartado), (0, False))
        self.assertGreater(pendiente.proximo_intento, timezone.now() + timedelta(minutes=5))

    def test_cuenta_dada_de_baja_no_recibe_y_se_descarta(self):
        self.validar("1", "300")
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(estado=CuentaFidelizacion.Estado.BLOQUEADA)
        self.assertEqual(cola_correos.procesar(), 0)
        self.assertEqual(correos_de_tickets(), [])
        self.assertTrue(CorreoTickets.objects.get().descartado)

    def test_si_la_compra_falla_no_queda_correo_en_cola(self):
        self.validar("1", "300", clave="11111111-1111-1111-1111-111111111111")
        self.validar("1", "300")  # la misma factura otra vez: rechazada
        self.assertEqual(CorreoTickets.objects.count(), 1)

    def test_el_comando_envia_lo_pendiente(self):
        self.validar("1", "300")
        call_command("enviar_correos_pendientes", stdout=mock.MagicMock())
        self.assertEqual(len(correos_de_tickets()), 1)

    def test_los_enviados_viejos_se_borran(self):
        self.validar("1", "300")
        cola_correos.procesar()
        CorreoTickets.objects.update(creado_en=timezone.now() - timedelta(days=31))
        cola_correos.procesar()
        self.assertFalse(CorreoTickets.objects.exists())


class RecuperarRegistroAMediasTests(TicketsRecepcionTests.__mro__[1]):
    """«Recuperar mi tarjeta» con un registro que no se terminó: dice qué hacer en vez de «no existe»."""

    def test_dice_que_se_registre_otra_vez_y_eso_funciona(self):
        self.registrar()  # el código nunca se escribió
        mail.outbox.clear()
        r = self.post("recuperar/", {"contacto": "maria@ejemplo.com"})
        self.assertEqual((r.status_code, r.data["codigo"]), (404, "sin_tarjeta"))
        self.assertIn("no se terminó", r.data["detail"])
        self.assertIn("Regístrate", r.data["detail"])
        self.assertEqual(len(mail.outbox), 0)
        self.envejecer("maria@ejemplo.com")
        self.activar()  # registrarse de nuevo con el mismo correo reutiliza la cuenta
        self.assertEqual(CuentaFidelizacion.objects.count(), 1)
