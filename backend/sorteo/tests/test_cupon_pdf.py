from datetime import date, timedelta
from decimal import Decimal
from unittest import mock
import uuid

from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone
from reportlab.pdfgen.canvas import Canvas

from sorteo import services, tickets, tickets_pdf
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase


class IdentidadCuponTests(SorteoBase):
    def test_registro_guarda_identidad_sin_publicarla_en_la_tarjeta(self):
        respuesta = self.activar(cedula=" 1234567  1a ", fecha_nacimiento="1995-04-03")
        cuenta = CuentaFidelizacion.objects.get()
        self.assertEqual((cuenta.cedula, cuenta.fecha_nacimiento), ("1234567-1A", date(1995, 4, 3)))
        self.assertNotIn("1234567", str(respuesta.data))
        self.assertNotIn("1995-04-03", str(respuesta.data))

    def test_fecha_futura_y_cedula_invalida_no_crean_cuenta(self):
        casos = ({"cedula": "<script>"}, {"cedula": ""},
                 {"fecha_nacimiento": str(timezone.localdate() + timedelta(days=1))},
                 {"fecha_nacimiento": "2020-02-31"})
        for datos in casos:
            with self.subTest(datos=datos):
                self.assertEqual(self.registrar(**datos).status_code, 400)
        self.assertFalse(CuentaFidelizacion.objects.exists())

    def test_sin_cedula_ni_fecha_no_se_registra(self):
        datos = {k: v for k, v in self.DATOS.items() if k not in ("cedula", "fecha_nacimiento")}
        resp = self.post("registro/", datos)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("cedula", resp.data)
        self.assertIn("fecha_nacimiento", resp.data)
        for vacio in ({"cedula": ""}, {"fecha_nacimiento": None}):
            self.assertEqual(self.registrar(**vacio).status_code, 400, vacio)
        self.assertFalse(CuentaFidelizacion.objects.exists())

    def test_baja_borra_tambien_cedula_y_nacimiento(self):
        self.activar(cedula="1234567", fecha_nacimiento="1995-04-03")
        cuenta = CuentaFidelizacion.objects.get()
        services.dar_de_baja(cuenta.pk, "DAR DE BAJA")
        cuenta.refresh_from_db()
        self.assertEqual((cuenta.cedula, cuenta.fecha_nacimiento), ("", None))


class CuponPdfTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.activar(cedula="1234567 1A", fecha_nacimiento="1995-04-03")
        self.cuenta = CuentaFidelizacion.objects.get()
        Campania.objects.filter(pk=self.campania.pk).update(nombre="Viaje con Santa", bs_por_punto=300,
                                                         monto_minimo_compra=50, prefijo_ticket="N")
        self.campania.refresh_from_db()
        self.operador = Usuario.objects.create_user("operador@ejemplo.com", password="x", rol=Usuario.Rol.VALIDADOR)
        self.codigo = services.asegurar_codigo(self.cuenta).codigo
        self.compra = CompraSorteo.objects.create(cuenta=self.cuenta, campania=self.campania,
                                                monto=Decimal("650"), comprobante="F1", nit_emisor="12345",
                                                codigo_tarjeta=self.codigo, clave_idempotencia=uuid.uuid4(),
                                                aprobada_por=self.operador)
        self.emitidos = tickets.sincronizar(self.cuenta, self.campania, avisar=False)
        mail.outbox.clear()

    def progreso(self):
        return services.calcular_progreso(services.total_aprobado(self.cuenta, self.campania), self.campania.bs_por_punto)

    def test_pdf_usa_la_identidad_real_y_los_numeros_persistidos(self):
        original = Canvas.drawString
        with mock.patch.object(Canvas, "drawString", autospec=True, side_effect=original) as dibujar:
            contenido, nombre = tickets_pdf.generar(self.cuenta, self.campania, self.emitidos, self.progreso())
        textos = [c.args[3] for c in dibujar.call_args_list]
        for valor in (self.cuenta.nombre_completo, "1234567-1A", "03/04/1995", self.cuenta.celular,
                      "N-000001", "N-000002", "Bs 650", "Bs 50 / 300"):
            self.assertIn(valor, textos)
        self.assertEqual(textos.count("N-000001"), 2)
        self.assertEqual(textos.count("N-000002"), 2)
        self.assertTrue(contenido.startswith(b"%PDF"))
        self.assertNotIn(self.cuenta.nombres, nombre)

    def test_pdf_rechaza_ticket_ajeno_anulado_o_repetido(self):
        otra = CuentaFidelizacion.objects.create(nombres="Otra", apellidos="Persona", correo="otra@ejemplo.com")
        ajeno = TicketSorteo.objects.create(cuenta=otra, campania=self.campania, numero=99)
        for grupo in ([ajeno], [self.emitidos[0], self.emitidos[0]]):
            with self.subTest(grupo=[t.pk for t in grupo]), self.assertRaises(ValueError):
                tickets_pdf.generar(self.cuenta, self.campania, grupo, self.progreso())
        self.emitidos[0].estado = TicketSorteo.Estado.ANULADO
        with self.assertRaises(ValueError):
            tickets_pdf.generar(self.cuenta, self.campania, self.emitidos, self.progreso())

    def test_correo_adjunto_al_titular_y_reenvio_no_crea_tickets(self):
        codigos = [t.codigo for t in self.emitidos]
        tickets.enviar_correo(self.cuenta, self.campania, codigos)
        self.assertEqual(len(mail.outbox), 1)
        mensaje = mail.outbox[0]
        self.assertEqual(mensaje.to, [self.cuenta.correo])
        self.assertEqual(len(mensaje.attachments), 1)
        adjunto = mensaje.attachments[0]
        self.assertEqual(adjunto[2], "application/pdf")
        self.assertTrue(adjunto[1].startswith(b"%PDF"))
        self.assertIn("N-000001", mensaje.body)
        self.assertIn("N-000002", mensaje.body)
        tickets.enviar_correo(self.cuenta, self.campania, codigos)
        self.assertEqual(TicketSorteo.objects.count(), 2)
        self.campania.refresh_from_db()
        self.assertEqual(self.campania.ultimo_ticket, 2)

    def test_no_envia_identidad_a_correo_sin_verificar_ni_tickets_ajenos(self):
        self.cuenta.correo_verificado_en = None
        self.cuenta.save(update_fields=["correo_verificado_en"])
        tickets.enviar_correo(self.cuenta, self.campania, [t.codigo for t in self.emitidos])
        self.assertEqual(mail.outbox, [])
        self.cuenta.correo_verificado_en = timezone.now()
        self.cuenta.save(update_fields=["correo_verificado_en"])
        otra = CuentaFidelizacion.objects.create(nombres="Otra", apellidos="Persona", correo="otra@ejemplo.com")
        ajeno = TicketSorteo.objects.create(cuenta=otra, campania=self.campania, numero=99)
        tickets.enviar_correo(self.cuenta, self.campania, [ajeno.codigo])
        self.assertEqual(mail.outbox, [])

    def test_fallo_de_correo_no_anula_ni_reemite_tickets(self):
        with mock.patch("sorteo.tickets.EmailMultiAlternatives.send", side_effect=OSError("SMTP no disponible")), \
                self.assertLogs("sorteo.tickets", "WARNING"):
            tickets.enviar_correo(self.cuenta, self.campania, [t.codigo for t in self.emitidos])
        self.assertEqual(TicketSorteo.objects.filter(estado="VALIDO").count(), 2)

    def test_instancia_antigua_no_repite_el_contador(self):
        # self.campania todavía conserva ultimo_ticket=0; la base ya emitió 1 y 2.
        CompraSorteo.objects.create(cuenta=self.cuenta, campania=self.campania, monto=300, comprobante="F2",
                                   codigo_tarjeta=self.codigo, clave_idempotencia=uuid.uuid4())
        nuevos = tickets.sincronizar(self.cuenta, self.campania, avisar=False)
        self.assertEqual([t.numero for t in nuevos], [3])
        self.assertEqual(list(TicketSorteo.objects.order_by("numero").values_list("numero", flat=True)), [1, 2, 3])

    def test_restriccion_de_base_impide_duplicados_solo_en_la_misma_campania(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            TicketSorteo.objects.create(cuenta=self.cuenta, campania=self.campania, numero=1)
        otra = Campania.objects.create(nombre="Otra campaña", bs_por_punto=300)
        TicketSorteo.objects.create(cuenta=self.cuenta, campania=otra, numero=1)
        self.assertEqual(TicketSorteo.objects.filter(numero=1).count(), 2)
