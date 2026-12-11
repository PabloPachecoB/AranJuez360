"""Tickets rigurosos: el ranking muestra los tickets guardados y una revisión detecta números repetidos,
fuera del contador o cuentas con tickets de más o de menos. Solo para el admin; sin datos personales."""

import uuid
from datetime import timedelta
from io import StringIO

from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.utils import timezone

from empresas.models import Empresa
from sorteo import tickets
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase

HOY = timezone.localdate()
RUTA = "admin/tickets/integridad/"


class IntegridadTicketsTests(SorteoBase):
    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(
            bs_por_punto=300, prefijo_ticket="N", inicio=HOY - timedelta(days=4), cierre=HOY + timedelta(days=20),
            fecha_sorteo=HOY + timedelta(days=21))
        self.campania.refresh_from_db()
        self.local = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        self.caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.local)
        self.admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(self.admin)
        self.n = 0

    def cuenta(self, nombre):
        self.n += 1
        return CuentaFidelizacion.objects.create(
            nombres=nombre, apellidos="Prueba", correo=f"{nombre.lower()}@ejemplo.com", celular=f"7000000{self.n}",
            estado=CuentaFidelizacion.Estado.ACTIVA)

    def comprar(self, cuenta, monto):
        """Compra aprobada y tickets sincronizados, como lo hace el flujo real."""
        self.n += 1
        CompraSorteo.objects.create(
            cuenta=cuenta, campania=self.campania, empresa=self.local, codigo_tarjeta="PA-X",
            comprobante=f"F-{self.n}", monto=monto, clave_idempotencia=uuid.uuid4(), aprobada_por=self.caja)
        tickets.sincronizar(cuenta, self.campania, avisar=False)

    def revision(self):
        resp = self.get(RUTA)
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def test_todo_en_orden(self):
        self.comprar(self.cuenta("Ana"), 950)
        self.comprar(self.cuenta("Beto"), 300)
        r = self.revision()
        self.assertTrue(r["ok"])
        self.assertEqual((r["validos"], r["ultimo_numero"]), (4, 4))
        self.assertEqual(r["numeros_repetidos"], [])
        self.assertEqual(r["cuentas_desfasadas"], [])

    def test_la_base_no_acepta_un_numero_repetido(self):
        ana = self.cuenta("Ana")
        self.comprar(ana, 300)
        with self.assertRaises(IntegrityError), transaction.atomic():
            TicketSorteo.objects.create(campania=self.campania, cuenta=self.cuenta("Beto"), numero=1)
        # En otra campaña el mismo número sí puede existir.
        otra = Campania.objects.create(estado=Campania.Estado.BORRADOR, prefijo_ticket="Z")
        TicketSorteo.objects.create(campania=otra, cuenta=ana, numero=1)
        self.assertTrue(self.revision()["ok"])

    def test_detecta_cuenta_con_tickets_de_mas_y_de_menos(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto")
        self.comprar(ana, 600)
        self.comprar(beto, 300)
        # Ticket metido a mano (sin compra que lo respalde) y otro borrado.
        Campania.objects.filter(pk=self.campania.pk).update(ultimo_ticket=4)
        TicketSorteo.objects.create(campania=self.campania, cuenta=beto, numero=4)
        TicketSorteo.objects.filter(cuenta=ana, numero=2).delete()
        r = self.revision()
        self.assertFalse(r["ok"])
        self.assertEqual(sorted((d["cuenta"], d["tiene"], d["le_corresponden"]) for d in r["cuentas_desfasadas"]),
                         [(ana.pk, 1, 2), (beto.pk, 2, 1)])
        self.assertNotIn("ana@ejemplo.com", str(r))

    def test_detecta_numero_fuera_del_contador(self):
        ana = self.cuenta("Ana")
        self.comprar(ana, 300)
        TicketSorteo.objects.filter(cuenta=ana).update(numero=99)
        r = self.revision()
        self.assertFalse(r["ok"])
        self.assertEqual(r["numeros_fuera_de_rango"], [99])

    def test_anulados_no_cuentan_y_no_se_reusan(self):
        ana = self.cuenta("Ana")
        self.comprar(ana, 600)
        CompraSorteo.objects.filter(cuenta=ana).update(estado=CompraSorteo.Estado.DEVUELTA)
        tickets.sincronizar(ana, self.campania, avisar=False)
        self.comprar(self.cuenta("Beto"), 300)
        r = self.revision()
        self.assertTrue(r["ok"])
        self.assertEqual((r["validos"], r["anulados"], r["ultimo_numero"]), (1, 2, 3))
        self.assertEqual(list(TicketSorteo.objects.filter(estado="VALIDO").values_list("numero", flat=True)), [3])

    def test_tickets_de_cuentas_bloqueadas_son_informativos(self):
        ana = self.cuenta("Ana")
        self.comprar(ana, 300)
        CuentaFidelizacion.objects.filter(pk=ana.pk).update(estado=CuentaFidelizacion.Estado.BLOQUEADA)
        r = self.revision()
        self.assertTrue(r["ok"])
        self.assertEqual(r["validos_de_cuentas_no_activas"], 1)

    def test_ranking_muestra_los_tickets_guardados(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto")
        self.comprar(ana, 950)
        self.comprar(beto, 300)
        TicketSorteo.objects.filter(cuenta=beto).delete()  # desfase: el ranking no lo esconde
        filas = {f["nombre"]: f for f in self.get("admin/participantes/").data["resultados"]}
        self.assertEqual((filas["Ana Prueba"]["tickets"], filas["Ana Prueba"]["puntos"]), (3, 3))
        self.assertEqual((filas["Beto Prueba"]["tickets"], filas["Beto Prueba"]["puntos"]), (0, 1))
        ficha = self.get(f"admin/participantes/{ana.pk}/").data
        self.assertEqual(ficha["tickets"], ["N-000001", "N-000002", "N-000003"])
        self.assertEqual(ficha["participante"]["tickets"], 3)

    def test_comando(self):
        self.comprar(self.cuenta("Ana"), 300)
        salida = StringIO()
        call_command("verificar_tickets", stdout=salida)
        self.assertIn("OK", salida.getvalue())
        TicketSorteo.objects.all().delete()
        with self.assertRaises(CommandError):
            call_command("verificar_tickets", stdout=StringIO())

    def test_solo_el_admin(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.get(RUTA).status_code, 401)
        for rol in (Usuario.Rol.CAJERO, Usuario.Rol.VALIDADOR, Usuario.Rol.NEGOCIO, Usuario.Rol.CLIENTE):
            self.client.force_authenticate(Usuario.objects.create_user(f"{rol}@y.bo", password="x", rol=rol))
            self.assertEqual(self.get(RUTA).status_code, 403, rol)
