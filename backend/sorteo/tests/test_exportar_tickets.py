"""Lista oficial de tickets para el sorteo final en otro sistema: solo con la campaña cerrada, solo tickets
válidos de cuentas activas, en orden de número, con cédula y celular, huella SHA-256 auditada y solo admin."""

import hashlib
from datetime import date

from sorteo.models import Campania, CuentaFidelizacion, EventoCampania, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase

RUTA = "admin/exportar/tickets/"


class ExportarTicketsTests(SorteoBase):
    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(prefijo_ticket="N")
        self.admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(self.admin)
        self.n = 0

    def cuenta(self, nombre, estado=CuentaFidelizacion.Estado.ACTIVA, cedula="1234567 LP",
               nacimiento=date(1990, 1, 1)):
        self.n += 1
        return CuentaFidelizacion.objects.create(
            nombres=nombre, apellidos="Prueba", correo=f"{nombre.lower()}@ejemplo.com",
            celular=f"7000000{self.n}", cedula=cedula, estado=estado, fecha_nacimiento=nacimiento)

    def ticket(self, cuenta, numero, estado=TicketSorteo.Estado.VALIDO):
        return TicketSorteo.objects.create(campania=self.campania, cuenta=cuenta, numero=numero, estado=estado)

    def cerrar(self):
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)

    def descargar(self):
        resp = self.get(RUTA)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("-tickets-", resp["Content-Disposition"])
        self.assertEqual(resp["Cache-Control"], "no-store")
        crudo = b"".join(resp.streaming_content)
        return resp, crudo

    def filas(self, crudo):
        texto = crudo.decode("utf-8")
        self.assertTrue(texto.startswith("﻿"))
        return [linea.split(";") for linea in texto[1:].strip().splitlines()]

    def test_con_la_campania_abierta_no_se_exporta(self):
        self.ticket(self.cuenta("Ana"), 1)
        for estado in (Campania.Estado.ACTIVA, Campania.Estado.PAUSADA):
            Campania.objects.filter(pk=self.campania.pk).update(estado=estado)
            resp = self.get(RUTA)
            self.assertEqual(resp.status_code, 409, estado)
            self.assertNotIn("Ana", resp.content.decode("utf-8"))
        self.assertFalse(EventoCampania.objects.filter(tipo=EventoCampania.Tipo.TICKETS_CSV).exists())

    def test_solo_validos_de_cuentas_activas_en_orden(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto", cedula="")
        bloqueada = self.cuenta("Carla", estado=CuentaFidelizacion.Estado.BLOQUEADA)
        baja = self.cuenta("Dani", estado=CuentaFidelizacion.Estado.BAJA)
        self.ticket(beto, 3)
        self.ticket(ana, 1)
        self.ticket(ana, 2, estado=TicketSorteo.Estado.ANULADO)
        self.ticket(bloqueada, 4)
        self.ticket(baja, 5)
        self.ticket(ana, 6)
        self.cerrar()
        _, crudo = self.descargar()
        filas = self.filas(crudo)
        self.assertEqual(filas[0], ["Ticket", "Número", "Nombres", "Apellidos", "Cédula", "Celular", "Emitido"])
        self.assertEqual([f[0] for f in filas[1:]], ["N-000001", "N-000003", "N-000006"])
        self.assertEqual(filas[1][1:6], ["1", "Ana", "Prueba", "1234567 LP", ana.celular])
        self.assertEqual(filas[2][4], "Sin registrar")
        texto = crudo.decode("utf-8")
        for fuera in ("Carla", "Dani", "N-000002", "@ejemplo.com"):
            self.assertNotIn(fuera, texto)

    def test_huella_coincide_y_queda_auditada(self):
        self.ticket(self.cuenta("Ana"), 1)
        self.cerrar()
        resp, crudo = self.descargar()
        sha = hashlib.sha256(crudo).hexdigest()
        self.assertEqual(resp["X-Huella-SHA256"], sha)
        evento = EventoCampania.objects.get(campania=self.campania, tipo=EventoCampania.Tipo.TICKETS_CSV)
        self.assertEqual(evento.actor, self.admin)
        self.assertIn("1 tickets", evento.detalle)
        self.assertIn(sha, evento.detalle)

    def test_misma_lista_misma_huella(self):
        self.ticket(self.cuenta("Ana"), 1)
        self.cerrar()
        primera = self.descargar()[0]["X-Huella-SHA256"]
        self.assertEqual(self.descargar()[0]["X-Huella-SHA256"], primera)

    def test_formulas_neutralizadas(self):
        self.ticket(self.cuenta("=HYPERLINK(1)"), 1)
        self.cerrar()
        fila = self.filas(self.descargar()[1])[1]
        self.assertTrue(fila[2].startswith("'="))

    def test_otra_campania_no_se_mezcla(self):
        ana = self.cuenta("Ana")
        self.ticket(ana, 1)
        self.cerrar()
        otra = Campania.objects.create(estado=Campania.Estado.CERRADA, prefijo_ticket="Z")
        TicketSorteo.objects.create(campania=otra, cuenta=ana, numero=1)
        resp = self.get(RUTA, data={"campania": self.campania.pk})
        texto = b"".join(resp.streaming_content).decode("utf-8")
        self.assertIn("N-000001", texto)
        self.assertNotIn("Z-000001", texto)

    def test_campania_inexistente(self):
        self.assertEqual(self.get(RUTA, data={"campania": 9999}).status_code, 404)

    def test_solo_el_admin(self):
        self.cerrar()
        self.client.force_authenticate(None)
        self.assertEqual(self.get(RUTA).status_code, 401)
        for rol in (Usuario.Rol.CAJERO, Usuario.Rol.NEGOCIO, Usuario.Rol.CLIENTE, Usuario.Rol.VALIDADOR, Usuario.Rol.OFICINA):
            self.client.force_authenticate(Usuario.objects.create_user(f"{rol}@y.bo", password="x", rol=rol))
            self.assertEqual(self.get(RUTA).status_code, 403, rol)


class EdadEnLaListaTests(ExportarTicketsTests):
    """La lista oficial deja fuera a quien no tiene la edad mínima de la campaña al día del sorteo."""

    def test_fuera_quien_no_cumple_la_edad_al_dia_del_sorteo_o_sin_fecha(self):
        Campania.objects.filter(pk=self.campania.pk).update(fecha_sorteo=date(2027, 1, 6), edad_minima=18)
        self.ticket(self.cuenta("Ana", nacimiento=date(2009, 1, 6)), 1)      # cumple 18 justo el día del sorteo
        self.ticket(self.cuenta("Beto", nacimiento=date(2009, 1, 7)), 2)     # le falta un día
        self.ticket(self.cuenta("Ceci", nacimiento=None), 3)                 # sin fecha: no se puede comprobar
        self.cerrar()
        texto = self.descargar()[1].decode("utf-8")
        self.assertIn("N-000001", texto)
        self.assertNotIn("N-000002", texto)
        self.assertNotIn("N-000003", texto)

    def test_sin_limite_entran_todos(self):
        Campania.objects.filter(pk=self.campania.pk).update(edad_minima=0)
        self.ticket(self.cuenta("Beto", nacimiento=date(2015, 1, 1)), 1)
        self.ticket(self.cuenta("Ceci", nacimiento=None), 2)
        self.cerrar()
        texto = self.descargar()[1].decode("utf-8")
        self.assertIn("N-000001", texto)
        self.assertIn("N-000002", texto)
