"""Tickets de papel: el cliente registra el suyo desde su tarjeta y el Paseo lo confirma (o se confirma solo)."""
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile

from sorteo import papel
from sorteo.models import CuentaFidelizacion, PapelCargado, TicketPapel
from usuarios.models import Usuario

from .base import SorteoBase


class PapelBase(SorteoBase):
    def setUp(self):
        super().setUp()
        self.admin = Usuario.objects.create_user("admin@ejemplo.com", password="x", rol=Usuario.Rol.ADMIN)
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get(correo="maria@ejemplo.com")

    def pedir(self, sesion=None, **datos):
        self.client.force_authenticate(None)
        with self.captureOnCommitCallbacks(execute=True):
            return self.post("mi-tarjeta/papel/", datos, **self.auth(sesion or self.sesion))

    def como_admin(self):
        self.client.force_authenticate(self.admin)

    def csv(self, texto, nombre="papeles.csv", codificacion="utf-8"):
        self.como_admin()
        archivo = SimpleUploadedFile(nombre, texto.encode(codificacion), content_type="text/csv")
        return self.client.post(f"{self.URL}admin/papel/cargar/", {"archivo": archivo}, format="multipart")


class TitularTests(PapelBase):
    def test_registra_su_numero_y_lo_ve_en_su_tarjeta(self):
        r = self.pedir(numero=" 00123 ")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["numero"], r.data["estado"]), ("123", "POR_CONFIRMAR"))
        tarjeta = self.get("mi-tarjeta/", **self.auth(self.sesion)).data
        self.assertEqual([p["numero"] for p in tarjeta["papel"]], ["123"])

    def test_el_mismo_numero_dos_veces_no_duplica(self):
        self.pedir(numero="123")
        self.pedir(numero="0123")
        self.assertEqual(TicketPapel.objects.count(), 1)

    def test_sin_numero_deja_su_duda(self):
        r = self.pedir(mensaje="No me acuerdo, lo llené el sábado en la entrada")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["numero"], "")
        self.assertEqual(self.pedir().status_code, 400)

    def test_sin_sesion_401_y_tope_por_cuenta(self):
        self.assertEqual(self.post("mi-tarjeta/papel/", {"numero": "1"}).status_code, 401)
        for n in range(papel.MAX_POR_CUENTA):
            TicketPapel.objects.create(campania=self.campania, cuenta=self.cuenta, numero=str(900 + n))
        self.assertEqual(self.pedir(numero="5").data["codigo"], "papel_tope")

    def test_se_confirma_solo_si_el_papel_trae_su_correo_verificado(self):
        PapelCargado.objects.create(campania=self.campania, numero="77", correo="Maria@Ejemplo.com")
        mail.outbox.clear()
        r = self.pedir(numero="77")
        self.assertEqual(r.data["estado"], "CONFIRMADO")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("77", mail.outbox[-1].subject)
        self.assertEqual(mail.outbox[-1].to, ["maria@ejemplo.com"])

    def test_no_se_confirma_solo_con_otro_correo_ni_con_celular_sin_verificar(self):
        PapelCargado.objects.create(campania=self.campania, numero="78", correo="otra@ejemplo.com",
                                    celular="71234567")  # el celular de la cuenta, pero no lo verificó
        self.assertEqual(self.pedir(numero="78").data["estado"], "POR_CONFIRMAR")

    def test_otro_no_se_queda_con_un_numero_confirmado(self):
        PapelCargado.objects.create(campania=self.campania, numero="79", correo="maria@ejemplo.com")
        self.pedir(numero="79")
        otra = self.activar(correo="pedro@ejemplo.com", celular="71234500").data["sesion"]
        r = self.pedir(otra, numero="79")
        self.assertEqual(r.data["estado"], "POR_CONFIRMAR")
        self.como_admin()
        fila = next(f for f in self.get("admin/papel/?estado=POR_CONFIRMAR").data["results"] if f["numero"] == "79")
        self.assertTrue(fila["confirmado_a_otra"])
        self.assertEqual(self.post(f"admin/papel/{fila['id']}/confirmar/").status_code, 409)


class AdminTests(PapelBase):
    def test_solo_el_admin(self):
        t = TicketPapel.objects.create(campania=self.campania, cuenta=self.cuenta, numero="5")
        self.assertEqual(self.get("admin/papel/").status_code, 401)
        self.client.force_authenticate(Usuario.objects.create_user("r@ejemplo.com", rol="VALIDADOR"))
        self.assertEqual(self.get("admin/papel/").status_code, 403)
        self.assertEqual(self.post(f"admin/papel/{t.pk}/confirmar/").status_code, 403)
        self.assertEqual(self.post("admin/papel/cargar/").status_code, 403)
        # El titular, con su sesión de tarjeta, tampoco.
        self.client.force_authenticate(None)
        self.assertEqual(self.get("admin/papel/", **self.auth(self.sesion)).status_code, 401)

    def test_compara_con_el_papel_y_confirma_con_aviso(self):
        self.pedir(numero="123")
        PapelCargado.objects.create(campania=self.campania, numero="123", nombre="Maria Gomez",
                                    correo="mar1a@ejemp1o.com", celular="71234567")
        self.como_admin()
        datos = self.get("admin/papel/?estado=POR_CONFIRMAR").data
        fila = datos["results"][0]
        self.assertEqual(fila["papel"]["nombre"], "Maria Gomez")
        self.assertEqual(fila["cuenta"]["nombre"], "María José Gómez Pérez")
        self.assertEqual(datos["conteos"]["POR_CONFIRMAR"], 1)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post(f"admin/papel/{fila['id']}/confirmar/")
        self.assertEqual(r.data["estado"], "CONFIRMADO")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(self.post(f"admin/papel/{fila['id']}/confirmar/").status_code, 409)  # ya revisado

    def test_sin_numero_el_admin_lo_completa_o_rechaza(self):
        duda = self.pedir(mensaje="No recuerdo el número").data
        self.como_admin()
        self.assertEqual(self.post(f"admin/papel/{duda['id']}/confirmar/").data["codigo"], "papel_sin_numero")
        r = self.post(f"admin/papel/{duda['id']}/confirmar/", {"numero": "0456"})
        self.assertEqual((r.data["estado"], r.data["numero"]), ("CONFIRMADO", "456"))
        otro = self.pedir(numero="999").data
        self.como_admin()
        r = self.post(f"admin/papel/{otro['id']}/rechazar/", {"motivo": "Ese número es de otra persona"})
        self.assertEqual(r.data["estado"], "RECHAZADO")
        self.client.force_authenticate(None)
        tarjeta = self.get("mi-tarjeta/", **self.auth(self.sesion)).data
        rechazado = next(p for p in tarjeta["papel"] if p["numero"] == "999")
        self.assertEqual(rechazado["motivo"], "Ese número es de otra persona")

    def test_cargar_csv_de_excel_y_confirmar_solos(self):
        self.pedir(numero="10")
        texto = ("Número;Nombres;Apellidos;Correo;Celular\n"
                 "0010;María;Gómez;maria@ejemplo.com;\n"
                 "11;Pedro;Paz;;7123 4500\n"
                 ";Sin;Número;;\n"
                 "11;Repetido;;;\n")
        r = self.csv(texto, codificacion="cp1252")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["cargados"], r.data["total_errores"], r.data["confirmados_solos"]), (2, 2, 1))
        self.assertEqual(PapelCargado.objects.get(numero="10").nombre, "María Gómez")
        self.assertEqual(TicketPapel.objects.get(numero="10").estado, "CONFIRMADO")
        # Volver a subir actualiza, no duplica.
        self.assertEqual(self.csv("numero,nombre\n10,María G.\n").data["cargados"], 1)
        self.assertEqual(PapelCargado.objects.filter(numero="10").count(), 1)

    def test_csv_sin_columna_numero(self):
        self.assertEqual(self.csv("nombre,correo\nAna,a@b.com\n").data["codigo"], "csv_sin_numero")
