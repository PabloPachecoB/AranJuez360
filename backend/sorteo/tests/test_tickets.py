"""Campaña con tickets: recepción valida facturas (NIT + número), monto mínimo, tickets numerados y su correo."""

import threading
import uuid
from datetime import timedelta

from django.core import mail
from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature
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

    def validar(self, numero="1001", monto="150", nit="1020304025", clave=None):
        return self.post(self.RUTA, {"codigo": self.tarjeta["codigo"], "comprobante": numero, "monto": monto,
                                     "nit_emisor": nit, "clave": str(clave or uuid.uuid4())})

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
        r = self.post("negocio/compras/", {"codigo": self.tarjeta["codigo"], "comprobante": "1001", "monto": "300",
                                           "nit_emisor": "1020304025", "clave": str(uuid.uuid4())})
        self.assertEqual(r.status_code, 409)
        # Mismo número de otro NIT sí es otra factura.
        self.client.force_authenticate(self.validador)
        self.assertEqual(self.validar("1001", "300", nit="999888777").status_code, 201)

    def test_recepcion_exige_nit(self):
        r = self.validar("1", "100", nit="")
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "nit_requerido"))

    def test_reintento_con_la_misma_clave_no_duplica_tickets(self):
        clave = uuid.uuid4()
        self.assertEqual(self.validar("1", "600", clave=clave).status_code, 201)
        r = self.validar("1", "600", clave=clave)
        self.assertEqual((r.status_code, r.data["ya_registrada"]), (200, True))
        self.assertEqual(TicketSorteo.objects.count(), 2)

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

    def test_un_local_no_ve_ni_anula_facturas_de_recepcion(self):
        compra_id = self.validar("1", "300").data["id"]
        cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=cafe)
        self.client.force_authenticate(caja)
        self.assertEqual(self.get("negocio/compras/").data["results"], [])
        r = self.post(f"compras/{compra_id}/devolver/", {"motivo": "No es mía pero lo intento"})
        self.assertEqual(r.status_code, 404)
        # Y recepción no ve las compras de los locales.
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
                                  clave=uuid.uuid4(), nit_emisor="1020304025")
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
