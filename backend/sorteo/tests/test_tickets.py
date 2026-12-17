"""Campaña con tickets: recepción valida facturas (NIT + número), monto mínimo, tickets numerados y su correo."""

import threading
import uuid
from datetime import timedelta

from django.core import mail
from django.db import connection
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone

from empresas.models import Empresa
from sorteo import compras, tickets
from sorteo.codigos import nuevo_codigo_tarjeta
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase

HOY = timezone.localdate()


class TicketsRecepcionTests(SorteoBase):
    RUTA = "recepcion/compras/"

    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(
            nombre="Navidad Paseo", bs_por_punto=300, monto_minimo_compra=50, prefijo_ticket="N",
            inicio=HOY - timedelta(days=4), cierre=HOY + timedelta(days=20), fecha_sorteo=HOY + timedelta(days=21))
        self.campania.refresh_from_db()
        self.tarjeta = self.activar().data["tarjeta"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.validador = Usuario.objects.create_user("recepcion@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR)
        self.client.force_authenticate(self.validador)
        mail.outbox.clear()

    def validar(self, numero="1001", monto="150", nit="1020304025", clave=None, fecha=None):
        return self.post(self.RUTA, {"codigo": self.tarjeta["codigo"], "comprobante": numero, "monto": monto,
                                     "nit_emisor": nit, "clave": str(clave or uuid.uuid4()),
                                     "fecha_factura": (fecha or HOY).isoformat()})

    def test_cada_300_un_ticket_numerado_y_el_sobrante_se_acumula(self):
        r = self.validar("1", "150")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["tickets_nuevos"], [])
        r = self.validar("2", "200")  # 350: 1 ticket, sobran 50
        self.assertEqual(r.data["tickets_nuevos"], ["N-000001"])
        self.assertEqual(r.data["progreso"]["sobrante"], "50.00")
        r = self.validar("3", "560")  # 910: 3 tickets
        self.assertEqual(r.data["tickets_nuevos"], ["N-000002", "N-000003"])
        self.assertEqual(r.data["tickets"], ["N-000001", "N-000002", "N-000003"])

    def test_correo_con_los_tickets_nuevos(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.validar("1", "650")
        correo = [m for m in mail.outbox if "ticket" in m.subject.lower()]
        self.assertEqual(len(correo), 1)
        self.assertEqual(correo[0].to, [self.cuenta.correo])
        self.assertIn("N-000001", correo[0].body)
        self.assertIn("N-000002", correo[0].body)
        self.assertEqual(len(correo[0].attachments), 1)
        self.assertEqual(correo[0].attachments[0][2], "application/pdf")
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.validar("2", "60")  # 710: sigue en 2 tickets, no hay correo
        self.assertFalse([m for m in mail.outbox if "ticket" in m.subject.lower()])

    def test_factura_menor_al_minimo_no_suma(self):
        r = self.validar("1", "49.99")
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "monto_menor_al_minimo"))
        self.assertFalse(CompraSorteo.objects.exists())
        self.assertEqual(self.validar("1", "50").status_code, 201)

    def test_misma_factura_mismo_nit_no_suma_dos_veces_aunque_la_suba_otro(self):
        self.assertEqual(self.validar("1001", "300", nit="1020-304-025").status_code, 201)
        r = self.validar("1001", "300", nit="1020304025")
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "comprobante_repetido"))
        # La caja de un local tampoco puede volver a sumar esa factura con su NIT.
        cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=cafe)
        self.client.force_authenticate(caja)
        with self.settings(SORTEO_REGISTRO_EN_CAJA=True):
            r = self.post("negocio/compras/", {"codigo": self.tarjeta["codigo"], "comprobante": "1001",
                                               "monto": "300", "nit_emisor": "1020304025", "clave": str(uuid.uuid4())})
        self.assertEqual(r.status_code, 409)
        # Mismo número de otro NIT sí es otra factura.
        self.client.force_authenticate(self.validador)
        self.assertEqual(self.validar("1001", "300", nit="999888777").status_code, 201)

    def test_recepcion_exige_nit(self):
        r = self.validar("1", "100", nit="")
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "nit_requerido"))

    def test_reintento_con_la_misma_clave_no_duplica_tickets(self):
        clave = uuid.uuid4()
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.validar("1", "600", clave=clave).status_code, 201)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.validar("1", "600", clave=clave)
        self.assertEqual((r.status_code, r.data["ya_registrada"]), (200, True))
        self.assertEqual(TicketSorteo.objects.count(), 2)
        self.assertEqual(len(mail.outbox), 1)

    def test_anular_una_factura_anula_los_ultimos_tickets_y_no_reusa_numeros(self):
        self.validar("1", "300")
        compra = CompraSorteo.objects.get(pk=self.validar("2", "300").data["id"])
        r = self.post(f"compras/{compra.pk}/devolver/", {"motivo": "Factura duplicada en papel"})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(tickets.de_la_cuenta(self.cuenta, self.campania), ["N-000001"])
        self.assertEqual(TicketSorteo.objects.get(numero=2).estado, TicketSorteo.Estado.ANULADO)
        r = self.validar("3", "300")
        self.assertEqual(r.data["tickets_nuevos"], ["N-000003"])  # el 2 no se vuelve a usar

    def test_permisos(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.validar().status_code, 401)
        cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=cafe)
        cliente = Usuario.objects.create_user("c@x.bo", password="x", rol=Usuario.Rol.CLIENTE)
        for persona in (caja, cliente):
            self.client.force_authenticate(persona)
            self.assertEqual(self.validar().status_code, 403, persona.rol)

    def test_fecha_de_la_factura_dentro_de_la_campania(self):
        r = self.validar("1", "300", fecha=HOY - timedelta(days=5))  # antes del inicio
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "factura_fuera_de_campania"))
        r = self.validar("1", "300", fecha=HOY + timedelta(days=1))
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "fecha_invalida"))
        r = self.post(self.RUTA, {"codigo": self.tarjeta["codigo"], "comprobante": "1", "monto": "300",
                                  "nit_emisor": "1020304025", "clave": str(uuid.uuid4())})
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "fecha_requerida"))
        r = self.validar("1", "300", fecha=HOY - timedelta(days=4))  # el día del inicio vale
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["fecha_factura"], (HOY - timedelta(days=4)).isoformat())

    def test_la_caja_de_un_local_ya_no_registra_salvo_que_se_active(self):
        cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=cafe)
        self.client.force_authenticate(caja)
        datos = {"codigo": self.tarjeta["codigo"], "comprobante": "C1", "monto": "300", "clave": str(uuid.uuid4())}
        r = self.post("negocio/compras/", datos)
        self.assertEqual((r.status_code, r.data["codigo"]), (403, "canje_en_recepcion"))
        self.assertEqual(self.get("negocio/compras/").status_code, 200)  # su historial lo sigue viendo
        with self.settings(SORTEO_REGISTRO_EN_CAJA=True):
            self.assertEqual(self.post("negocio/compras/", datos).status_code, 201)

    def test_comando_cambia_bs_por_ticket_y_recalcula_los_tickets(self):
        from io import StringIO

        from django.core.management import call_command

        from sorteo.models import EventoCampania

        self.validar("1", "730")  # con 300: 2 tickets
        self.assertEqual(TicketSorteo.objects.filter(estado="VALIDO").count(), 2)
        salida = StringIO()
        call_command("cambiar_bs_por_ticket", "200", motivo="Prueba del cambio", stdout=salida)
        self.assertIn("No se cambió nada", salida.getvalue())
        self.campania.refresh_from_db()
        self.assertEqual(self.campania.bs_por_punto, 300)
        with self.captureOnCommitCallbacks(execute=True):
            call_command("cambiar_bs_por_ticket", "200", "--minimo", "60", motivo="Prueba del cambio",
                         confirmar=True, stdout=StringIO())
        self.campania.refresh_from_db()
        self.assertEqual((self.campania.bs_por_punto, self.campania.monto_minimo_compra), (200, 60))
        self.assertEqual(TicketSorteo.objects.filter(estado="VALIDO").count(), 3)  # 730 / 200
        self.assertTrue(EventoCampania.objects.filter(tipo="REGLA_CAMBIADA").exists())
        call_command("cambiar_bs_por_ticket", "300", motivo="Volver a 300", confirmar=True, stdout=StringIO())
        validos = TicketSorteo.objects.filter(estado="VALIDO").order_by("numero")
        self.assertEqual([t.numero for t in validos], [1, 2])  # el 3 queda anulado y no se reusa
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):  # ya hay tickets con la letra N
            call_command("cambiar_bs_por_ticket", "300", "--prefijo", "X", motivo="Cambio letra", confirmar=True,
                         stdout=StringIO())

    def test_pantallas_del_admin_con_facturas_de_recepcion(self):
        """Revisión de Alan en el #67: una compra de recepción no tiene local y daba 500 en estas tres."""
        self.validar("1001", "300", nit="1020304025")
        admin = Usuario.objects.create_user("admin@x.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(admin)
        ficha = self.get(f"admin/participantes/{self.cuenta.pk}/")
        self.assertEqual(ficha.status_code, 200)
        self.assertIn("Recepción · NIT 1020304025", str(ficha.data))
        csv = self.get("admin/exportar/compras/")
        self.assertEqual(csv.status_code, 200)
        contenido = b"".join(csv.streaming_content) if csv.streaming else csv.content
        self.assertIn("Recepción · NIT 1020304025", contenido.decode("utf-8-sig"))
        pdf = self.get(f"admin/participantes/{self.cuenta.pk}/pdf/")
        self.assertEqual(pdf.status_code, 200)
        cuerpo = b"".join(pdf.streaming_content) if pdf.streaming else pdf.content
        self.assertTrue(cuerpo.startswith(b"%PDF"))

    def test_un_local_no_ve_ni_anula_facturas_de_recepcion(self):
        compra_id = self.validar("1", "300").data["id"]
        cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=cafe)
        self.client.force_authenticate(caja)
        self.assertEqual(self.get("negocio/compras/").data["results"], [])
        r = self.post(f"compras/{compra_id}/devolver/", {"motivo": "No es mía pero lo intento"})
        self.assertEqual(r.status_code, 404)
        # Y recepción no ve las compras de los locales.
        with self.settings(SORTEO_REGISTRO_EN_CAJA=True):
            self.post("negocio/compras/", {"codigo": self.tarjeta["codigo"], "comprobante": "X1", "monto": "100",
                                           "clave": str(uuid.uuid4())})
        self.client.force_authenticate(self.validador)
        self.assertEqual([c["comprobante"] for c in self.get(self.RUTA).data["results"]], ["1"])


@skipUnlessDBFeature("has_select_for_update")
class TicketsConcurrenciaTests(TransactionTestCase):
    """Dos aprobaciones a la vez nunca toman el mismo número (solo en bases con bloqueo de filas)."""

    def test_numeros_sin_repetir(self):
        campania = Campania.objects.create(nombre="N", estado=Campania.Estado.ACTIVA, bs_por_punto=300,
                                           prefijo_ticket="N", inicio=HOY, cierre=HOY + timedelta(days=5))
        validador = Usuario.objects.create_user("v@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR)
        cuentas = [CuentaFidelizacion.objects.create(nombres=f"P{i}", apellidos="X", correo=f"p{i}@x.bo",
                                                     estado=CuentaFidelizacion.Estado.ACTIVA) for i in range(4)]
        codigos = [c.codigos.create(codigo=nuevo_codigo_tarjeta()).codigo for c in cuentas]
        errores = []

        def aprobar(codigo, i):
            try:
                compras.registrar(validador, codigo=codigo, comprobante=f"F{i}", monto="300",
                                  clave=uuid.uuid4(), nit_emisor="1020304025", fecha_factura=HOY)
            except Exception as exc:  # noqa: BLE001
                errores.append(exc)
            finally:
                connection.close()

        hilos = [threading.Thread(target=aprobar, args=(c, i)) for i, c in enumerate(codigos)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()
        self.assertEqual(errores, [])
        numeros = sorted(TicketSorteo.objects.filter(campania=campania).values_list("numero", flat=True))
        self.assertEqual(numeros, [1, 2, 3, 4])


VERIFICACION = "Paseo Aranjuez 360 <verificacion@ejemplo.com>"
TICKETS = "Paseo Aranjuez 360 <tickets@ejemplo.com>"
PRINCIPAL = "Paseo Aranjuez 360 <avisos@ejemplo.com>"


@override_settings(DEFAULT_FROM_EMAIL=PRINCIPAL, EMAIL_VERIFICACION_FROM=VERIFICACION, EMAIL_TICKETS_FROM=TICKETS)
class RemitentePorTipoTests(TicketsRecepcionTests):
    """Cada tipo de correo sale con su alias: verificacion@ los códigos y accesos, tickets@ los tickets."""

    def test_el_codigo_de_la_tarjeta_sale_de_verificacion(self):
        mail.outbox.clear()
        self.registrar(correo="otra@ejemplo.com", celular="71234567")
        self.assertEqual(mail.outbox[0].from_email, VERIFICACION)

    def test_el_codigo_del_panel_sale_de_verificacion(self):
        from usuarios.models import CodigoVerificacion
        from usuarios.verificacion import emitir_codigo

        usuario = Usuario.objects.create_user("caja1", email="caja1@ejemplo.com", password="x", rol=Usuario.Rol.CLIENTE)
        mail.outbox.clear()
        emitir_codigo(usuario, CodigoVerificacion.Proposito.LOGIN)
        self.assertEqual(mail.outbox[-1].from_email, VERIFICACION)

    def test_el_correo_de_tickets_sale_de_tickets(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.validar("1", "650")
        correo = [m for m in mail.outbox if "ticket" in m.subject.lower()]
        self.assertEqual(correo[0].from_email, TICKETS)

    def test_el_aviso_de_rechazo_sigue_saliendo_del_principal(self):
        from sorteo.envios import _avisar_rechazo

        mail.outbox.clear()
        _avisar_rechazo(self.cuenta, "F-1", "Foto borrosa")
        self.assertEqual(mail.outbox[0].from_email, PRINCIPAL)

    @override_settings(EMAIL_VERIFICACION_FROM="", EMAIL_TICKETS_FROM="")
    def test_sin_alias_todo_sale_del_principal(self):
        mail.outbox.clear()
        self.registrar(correo="otra@ejemplo.com", celular="71234567")
        with self.captureOnCommitCallbacks(execute=True):
            self.validar("1", "650")
        self.assertEqual({m.from_email for m in mail.outbox}, {PRINCIPAL})
