"""Cupones de papel: carga desde CSV (revisión, todo o nada), contador y lista oficial junto con los digitales."""

import io
from datetime import date
from unittest import mock

from django.core.management import CommandError, call_command

from sorteo import fisicos
from sorteo.models import Campania, EventoCampania, TicketFisico, TicketSorteo
from sorteo.tickets import verificar_integridad

from .test_exportar_tickets import _BaseExportar

ENCABEZADO = "Nro;Nombre;Apellido;CI;Fecha de nacimiento;Teléfono\n"


def csv_(*filas, encabezado=ENCABEZADO, codificacion="utf-8"):
    return (encabezado + "".join(";".join(f) + "\n" for f in filas)).encode(codificacion)


FILA_1 = ("1", "Ana", "Rojas", "1234567 LP", "17/05/1990", "71234567")
FILA_2 = ("2", "Luis", "Paz", "7654321", "1985-01-02", "")


class CargaTicketsFisicosTests(_BaseExportar):
    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(ultimo_ticket=552)
        self.campania.refresh_from_db()

    def test_revisar_no_guarda_y_cargar_guarda_todo(self):
        r = fisicos.revisar(self.campania, csv_(FILA_1, FILA_2))
        self.assertTrue(r.ok, r.errores)
        self.assertEqual(len(r.filas), 2)
        self.assertFalse(TicketFisico.objects.exists())
        r = fisicos.cargar(self.campania.pk, csv_(FILA_1, FILA_2))
        self.assertTrue(r.ok)
        ana = TicketFisico.objects.get(numero=1)
        self.assertEqual((ana.nombres, ana.cedula, ana.fecha_nacimiento, ana.celular),
                         ("Ana", "1234567 LP", date(1990, 5, 17), "71234567"))
        self.assertEqual(ana.codigo, "N-000001")
        self.assertTrue(EventoCampania.objects.filter(tipo=EventoCampania.Tipo.TICKETS_FISICOS).exists())

    def test_un_error_y_no_se_guarda_nada(self):
        malo = ("3", "Sin", "Cedula", "abc", "01/01/1990", "")
        r = fisicos.cargar(self.campania.pk, csv_(FILA_1, malo))
        self.assertFalse(r.ok)
        self.assertIn("Fila 3", r.errores[0])
        self.assertFalse(TicketFisico.objects.exists())

    def test_numero_repetido_en_el_archivo(self):
        r = fisicos.revisar(self.campania, csv_(FILA_1, ("1", "Otra", "Persona", "1111111", "01/01/1990", "")))
        self.assertIn("repetido", r.errores[0])

    def test_numero_mayor_que_el_contador_o_de_un_digital(self):
        self.ticket(self.cuenta("Dig"), 10)
        r = fisicos.revisar(self.campania, csv_(("553",) + FILA_1[1:], ("10",) + FILA_2[1:]))
        self.assertEqual(len(r.errores), 2)
        self.assertIn("mayor que el contador", r.errores[0])
        self.assertIn("ticket digital", r.errores[1])

    def test_volver_a_cargar_lo_mismo_no_duplica_y_con_otros_datos_es_error(self):
        fisicos.cargar(self.campania.pk, csv_(FILA_1))
        r = fisicos.cargar(self.campania.pk, csv_(FILA_1, FILA_2))
        self.assertEqual((r.ok, r.ya_cargados, len(r.filas)), (True, 1, 1))
        self.assertEqual(TicketFisico.objects.count(), 2)
        r = fisicos.revisar(self.campania, csv_(("1", "Otra", "Persona", "1111111", "01/01/1990", "")))
        self.assertIn("otros datos", r.errores[0])

    def test_volver_a_cargar_completa_la_fecha_y_entra_a_la_lista(self):
        Campania.objects.filter(pk=self.campania.pk).update(edad_minima=18)
        self.campania.refresh_from_db()
        fisicos.cargar(self.campania.pk, csv_(FILA_1[:4] + ("", "")))
        self.assertEqual(fisicos.en_la_lista(self.campania).count(), 0)
        r = fisicos.revisar(self.campania, csv_(FILA_1))
        self.assertEqual((len(r.completar), r.ya_cargados, r.sin_fecha), (1, 0, 0))
        self.assertIsNone(TicketFisico.objects.get().fecha_nacimiento)  # revisar no guarda
        fisicos.cargar(self.campania.pk, csv_(FILA_1))
        t = TicketFisico.objects.get()
        self.assertEqual((t.fecha_nacimiento, t.celular), (date(1990, 5, 17), "71234567"))
        self.assertEqual(fisicos.en_la_lista(self.campania).count(), 1)
        # Un archivo con la fecha vacía no borra la guardada; con otra fecha es un error, no se ignora.
        self.assertEqual(fisicos.cargar(self.campania.pk, csv_(FILA_1[:4] + ("", ""))).ya_cargados, 1)
        self.assertEqual(TicketFisico.objects.get().fecha_nacimiento, date(1990, 5, 17))
        r = fisicos.revisar(self.campania, csv_(FILA_1[:4] + ("18/05/1990", "")))
        self.assertIn("otros datos", r.errores[0])

    def test_un_anulado_se_carga_corregido_pero_no_revive_con_el_mismo_archivo(self):
        fisicos.cargar(self.campania.pk, csv_(FILA_1))
        TicketFisico.objects.update(anulado=True, motivo_anulacion="Datos equivocados")
        r = fisicos.cargar(self.campania.pk, csv_(FILA_1))
        self.assertEqual((r.ok, r.anulados, len(r.filas)), (True, 1, 0))
        r = fisicos.cargar(self.campania.pk, csv_(("1", "Ana", "Rojas", "7777777", "17/05/1990", "71234567")))
        self.assertTrue(r.ok, r.errores)
        self.assertEqual(TicketFisico.objects.get(anulado=False).cedula, "7777777")
        self.assertEqual(TicketFisico.objects.filter(anulado=True).count(), 1)  # queda el registro
        self.assertEqual(fisicos.en_la_lista(self.campania).count(), 1)
        self.assertTrue(verificar_integridad(self.campania)["ok"])

    def test_admin_pide_motivo_y_no_reactiva_un_numero_ya_corregido(self):
        from sorteo.admin import TicketFisicoForm
        from django.forms import modelform_factory

        Form = modelform_factory(TicketFisico, form=TicketFisicoForm, fields=("anulado", "motivo_anulacion"))
        fisicos.cargar(self.campania.pk, csv_(FILA_1))
        viejo = TicketFisico.objects.get()
        self.assertIn("motivo_anulacion", Form({"anulado": "on", "motivo_anulacion": " "}, instance=viejo).errors)
        TicketFisico.objects.update(anulado=True, motivo_anulacion="Datos equivocados")
        fisicos.cargar(self.campania.pk, csv_(("1",) + FILA_2[1:]))
        viejo.refresh_from_db()
        self.assertIn("anulado", Form({"motivo_anulacion": ""}, instance=viejo).errors)

    def test_avisa_numeros_faltantes_y_edad(self):
        Campania.objects.filter(pk=self.campania.pk).update(fecha_sorteo=date(2027, 1, 6), edad_minima=18)
        self.campania.refresh_from_db()
        menor = ("4", "Nino", "Chico", "5555555", "01/01/2015", "")
        sin_fecha = ("5", "Sin", "Fecha", "6666666", "", "")
        r = fisicos.revisar(self.campania, csv_(FILA_1, menor, sin_fecha))
        self.assertTrue(r.ok)
        self.assertEqual(r.faltantes, [2, 3])
        self.assertEqual((r.menores, r.sin_fecha), (1, 1))

    def test_excel_en_windows_con_comas_y_acentos(self):
        crudo = csv_(("7", "José", "Núñez", "2345678", "02/03/1980", "70000000"),
                     encabezado="Número de cupón,Nombres,Apellidos,Cédula,Fecha nacimiento,Celular\n",
                     codificacion="cp1252").replace(b";", b",")
        r = fisicos.cargar(self.campania.pk, crudo)
        self.assertTrue(r.ok, r.errores)
        self.assertEqual(TicketFisico.objects.get().apellidos, "Núñez")

    def test_faltan_columnas(self):
        with self.assertRaises(Exception) as e:
            fisicos.revisar(self.campania, b"Nombre;Apellido\nAna;Rojas\n")
        self.assertIn("Faltan columnas", str(e.exception.detail["detail"]))

    def test_despues_de_exportar_la_lista_no_se_carga_mas(self):
        EventoCampania.objects.create(campania=self.campania, tipo=EventoCampania.Tipo.TICKETS_CSV)
        r = fisicos.revisar(self.campania, csv_(FILA_1))
        self.assertIn("ya se exportó", r.errores[0])

    def test_comando_revisa_y_confirma(self):
        salida = io.StringIO()
        with mock.patch("sys.stdin", mock.Mock(buffer=io.BytesIO(csv_(FILA_1)))):
            call_command("importar_tickets_fisicos", "-", campania=self.campania.pk, stdout=salida)
        self.assertIn("repite con --confirmar", salida.getvalue())
        self.assertFalse(TicketFisico.objects.exists())
        with mock.patch("sys.stdin", mock.Mock(buffer=io.BytesIO(csv_(FILA_1)))):
            call_command("importar_tickets_fisicos", "-", campania=self.campania.pk, confirmar=True, stdout=salida)
        self.assertEqual(TicketFisico.objects.count(), 1)
        with mock.patch("sys.stdin", mock.Mock(buffer=io.BytesIO(csv_(("x",) + FILA_2[1:])))), \
                self.assertRaises(CommandError):
            call_command("importar_tickets_fisicos", "-", campania=self.campania.pk, confirmar=True, stdout=salida)

    def test_lista_oficial_con_fisicos_y_digitales_en_orden(self):
        Campania.objects.filter(pk=self.campania.pk).update(edad_minima=18)
        fisicos.cargar(self.campania.pk, csv_(FILA_1, FILA_2, ("3", "Nino", "Chico", "5555555", "01/01/2015", "")))
        TicketFisico.objects.filter(numero=2).update(anulado=True, motivo_anulacion="Cupón duplicado")
        dig = self.cuenta("Dig")
        self.ticket(dig, 553)
        self.ticket(dig, 554)
        self.cerrar()
        _, crudo = self.descargar()
        filas = self.filas(crudo)
        self.assertEqual([(f[0], f[7]) for f in filas[1:]],
                         [("N-000001", "Físico"), ("N-000553", "Digital"), ("N-000554", "Digital")])
        evento = EventoCampania.objects.get(tipo=EventoCampania.Tipo.TICKETS_CSV)
        self.assertIn("3 tickets", evento.detalle)
        self.assertIn("cupones de papel: 0 sin fecha de nacimiento y 1 de menores", evento.detalle)

    def test_integridad_cuenta_los_fisicos(self):
        fisicos.cargar(self.campania.pk, csv_(FILA_1))
        r = verificar_integridad(self.campania)
        self.assertEqual(r["fisicos"], 1)
        self.assertTrue(r["ok"])
        TicketSorteo.objects.create(campania=self.campania, cuenta=self.cuenta("Dig"), numero=1)  # choque forzado
        r = verificar_integridad(self.campania)
        self.assertEqual(r["numeros_fisicos_usados_por_digitales"], [1])
        self.assertFalse(r["ok"])


class FijarContadorTests(_BaseExportar):
    def test_fija_el_contador_y_el_primer_digital_sigue(self):
        salida = io.StringIO()
        call_command("fijar_contador_tickets", campania=self.campania.pk, ultimo=552, stdout=salida)
        self.assertIn("N-000553", salida.getvalue())
        self.campania.refresh_from_db()
        self.assertEqual(self.campania.ultimo_ticket, 552)
        self.assertTrue(EventoCampania.objects.filter(detalle__contains="fijado en 552").exists())

    def test_no_con_tickets_digitales_ni_por_debajo_del_papel(self):
        Campania.objects.filter(pk=self.campania.pk).update(ultimo_ticket=10)
        fisicos.cargar(self.campania.pk, csv_(("8",) + FILA_1[1:]))
        with self.assertRaises(CommandError):
            call_command("fijar_contador_tickets", campania=self.campania.pk, ultimo=5, stdout=io.StringIO())
        self.ticket(self.cuenta("Dig"), 11)
        with self.assertRaises(CommandError):
            call_command("fijar_contador_tickets", campania=self.campania.pk, ultimo=600, stdout=io.StringIO())


class NumeracionTrasElPapelTests(_BaseExportar):
    """De punta a punta: contador en 552 y la primera compra con ticket da el 553."""

    def test_el_primer_ticket_digital_es_el_553(self):
        from datetime import timedelta
        from django.utils import timezone

        from sorteo.models import CuentaFidelizacion
        from usuarios.models import Usuario

        hoy = timezone.localdate()
        Campania.objects.filter(pk=self.campania.pk).update(
            nombre="Viaje con Santa", bs_por_punto=300, monto_minimo_compra=50, inicio=hoy - timedelta(days=1),
            cierre=hoy + timedelta(days=20), fecha_sorteo=hoy + timedelta(days=21))
        call_command("fijar_contador_tickets", campania=self.campania.pk, ultimo=552, stdout=io.StringIO())
        tarjeta = self.activar().data["tarjeta"]
        self.client.force_authenticate(
            Usuario.objects.create_user("recepcion@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR))
        r = self.post("recepcion/compras/", {"codigo": tarjeta["codigo"], "comprobante": "1", "monto": "650",
                                             "nit_emisor": "1020304025", "clave": "22222222-2222-2222-2222-222222222222",
                                             "fecha_factura": hoy.isoformat()})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["tickets_nuevos"], ["N-000553", "N-000554"])
        self.assertTrue(CuentaFidelizacion.objects.exists())


class CuponViajeConSantaTests(_BaseExportar):
    """El correo del primer ticket digital del sorteo oficial: número 553 y PDF con el cupón de «Viaje con Santa»."""

    def test_pdf_del_553_con_el_cupon_de_santa(self):
        from datetime import timedelta

        from django.core import mail
        from django.utils import timezone

        from sorteo import tickets_pdf
        from usuarios.models import Usuario

        hoy = timezone.localdate()
        Campania.objects.filter(pk=self.campania.pk).update(
            nombre="Viaje con Santa", prefijo_ticket="S", bs_por_punto=300, monto_minimo_compra=50,
            inicio=hoy - timedelta(days=1), cierre=hoy + timedelta(days=20), fecha_sorteo=hoy + timedelta(days=21))
        call_command("fijar_contador_tickets", campania=self.campania.pk, ultimo=552, stdout=io.StringIO())
        tarjeta = self.activar().data["tarjeta"]
        self.client.force_authenticate(
            Usuario.objects.create_user("recepcion@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR))
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post("recepcion/compras/", {"codigo": tarjeta["codigo"], "comprobante": "1", "monto": "300",
                                                 "nit_emisor": "1020304025",
                                                 "clave": "33333333-3333-3333-3333-333333333333",
                                                 "fecha_factura": hoy.isoformat()})
        self.assertEqual(r.data["tickets_nuevos"], ["S-000553"])
        correo = [m for m in mail.outbox if "ticket" in m.subject.lower()][0]
        self.assertIn("S-000553", correo.body)
        nombre, pdf, tipo = correo.attachments[0]
        self.assertEqual((nombre, tipo), (f"tickets-campania-{self.campania.pk}-553-553.pdf", "application/pdf"))
        # El cupón de Santa es la imagen de fondo: el PDF la lleva incrustada (el cupón neutro no tiene imágenes).
        self.assertIn(b"/Subtype /Image", pdf)
        self.assertGreater(len(pdf), tickets_pdf._FONDO.stat().st_size // 2)

    def test_otro_nombre_no_lleva_el_cupon_de_santa(self):
        from decimal import Decimal

        from sorteo import tickets_pdf
        from sorteo.models import CuentaFidelizacion

        Campania.objects.filter(pk=self.campania.pk).update(nombre="VIAJA CON ALAN")
        self.campania.refresh_from_db()
        cuenta = self.cuenta("Ana")
        t = self.ticket(cuenta, 1)
        pdf, _ = tickets_pdf.generar(cuenta, self.campania, [t], {"total_aprobado": Decimal(300), "puntos": 1,
                                                                   "sobrante": Decimal(0), "faltan": Decimal(300)})
        self.assertNotIn(b"/Subtype /Image", pdf)
        self.assertTrue(CuentaFidelizacion.objects.exists())


class NombreYCuponTests(_BaseExportar):
    RUTA = "admin/campanias/{}/"

    def test_un_sorteo_lanzado_no_pierde_el_cupon_de_santa_al_renombrarlo(self):
        Campania.objects.filter(pk=self.campania.pk).update(nombre="Viaje con Santa")
        ruta = f"{self.URL}admin/campanias/{self.campania.pk}/"
        r = self.client.patch(ruta, {"nombre": "VIAJA CON ALAN"}, format="json")
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "cambia_el_cupon"))
        r = self.client.patch(ruta, {"nombre": "Viaje con Santa 2026"}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
