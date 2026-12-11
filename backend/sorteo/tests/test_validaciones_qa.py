"""Fallas encontradas probando el registro y las facturas con datos mal escritos (QA del 2026-12-11)."""
import uuid
from datetime import date

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from sorteo import compras, identidad_factura
from sorteo.errores import SorteoError
from sorteo.identidad import clave_cedula, normalizar_cedula
from sorteo.models import CuentaFidelizacion, EventoAuditoria
from sorteo.services import normalizar_correo, sugerencia_correo

from .base import CODIGO_FIJO, SorteoBase


class CedulaTests(SimpleTestCase):
    def test_formas_validas_quedan_iguales(self):
        casos = {
            "1234567": "1234567", " 1234567 lp ": "1234567 LP", "1234567LP": "1234567 LP",
            "1234567-1b": "1234567-1B", "1234567 1B SC": "1234567-1B SC", "1.234.567": "1234567",
            "e-1234567": "E-1234567", "E1234567": "E-1234567",
        }
        for crudo, esperado in casos.items():
            with self.subTest(crudo=crudo):
                self.assertEqual(normalizar_cedula(crudo), esperado)

    def test_basura_no_se_acepta(self):
        for malo in ("ABC", "000", "123", "1 2 3 4 5 6 7", "1234567 SANTA CRUZ", "12345678901", "LP 1234567"):
            with self.subTest(malo=malo), self.assertRaises(ValidationError):
                normalizar_cedula(malo)

    def test_la_clave_ignora_lugar_y_separadores(self):
        self.assertEqual(clave_cedula("1234567 LP"), clave_cedula("1234567"))
        self.assertEqual(clave_cedula("1234567LP"), "1234567")
        self.assertEqual(clave_cedula("1234567-1B"), "12345671B")
        self.assertNotEqual(clave_cedula("1234567-1B"), clave_cedula("1234567"))
        self.assertEqual(clave_cedula(""), "")


class MontoYNitTests(SimpleTestCase):
    def test_puntos_de_miles_no_cambian_el_monto(self):
        for texto in ("1.500", "50.000", "1.500,00", "1,500.00", "12.345.678"):
            with self.subTest(texto=texto), self.assertRaises(SorteoError) as e:
                compras._monto(texto)
            self.assertEqual(e.exception.codigo, "monto_invalido")

    def test_montos_validos(self):
        for texto, esperado in (("300", "300"), ("80,50", "80.50"), ("80.5", "80.50"), ("1500", "1500"), (" 75 ", "75")):
            with self.subTest(texto=texto):
                self.assertEqual(compras._monto(texto), compras._monto(esperado))

    def test_notacion_cientifica_y_texto_no(self):
        for texto in ("1e3", "Bs 300", "abc", "", "-50", "300.123"):
            with self.subTest(texto=texto), self.assertRaises(SorteoError):
                compras._monto(texto)

    def test_nit_con_letras_o_ceros_no_se_acepta(self):
        for malo in ("ABC123456", "0000000000", "1" * 21):
            with self.subTest(malo=malo), self.assertRaises(SorteoError) as e:
                compras.normalizar_nit(malo)
            self.assertEqual(e.exception.codigo, "nit_invalido")
        self.assertEqual(compras.normalizar_nit(" 1020-304.025 "), "1020304025")

    def test_cuf_corto_no_se_acepta(self):
        with self.assertRaises(SorteoError):
            identidad_factura.normalizar_cuf("ABC")
        self.assertEqual(identidad_factura.normalizar_cuf(""), "")
        self.assertEqual(identidad_factura.normalizar_cuf("4f2a" * 10), "4F2A" * 10)


class CorreoMalEscritoTests(SimpleTestCase):
    def test_dominios_comunes_mal_escritos(self):
        self.assertIsNone(normalizar_correo("ana@gmial.com"))
        self.assertIsNone(normalizar_correo("ana@hotmail.con"))
        self.assertEqual(sugerencia_correo("Ana@GMIAL.com"), "ana@gmail.com")
        self.assertEqual(normalizar_correo("ana@gmail.com"), "ana@gmail.com")


class UnaTarjetaPorCedulaTests(SorteoBase):
    def test_otra_tarjeta_con_la_misma_cedula_no_se_puede(self):
        self.activar()  # cédula 1234567 LP
        for cedula in ("1234567 LP", "1234567LP", "1234567", "1234567 SC"):
            with self.subTest(cedula=cedula):
                r = self.registrar(correo=f"otra.{uuid.uuid4().hex[:6]}@ejemplo.com", celular="71111111", cedula=cedula)
                self.assertEqual((r.status_code, r.data["codigo"]), (409, "cedula_registrada"))
        self.assertEqual(CuentaFidelizacion.objects.count(), 1)

    def test_con_complemento_distinto_es_otra_persona(self):
        self.activar(cedula="1234567-1A")
        r = self.registrar(correo="otra@ejemplo.com", celular="71111111", cedula="1234567-1B")
        self.assertEqual(r.status_code, 201, r.data)

    def test_dos_pendientes_con_la_misma_cedula_solo_activa_la_primera(self):
        a = self.registrar(correo="a@ejemplo.com", celular="71111111", cedula="7654321")
        b = self.registrar(correo="b@ejemplo.com", celular="72222222", cedula="7654321")
        self.assertEqual((a.status_code, b.status_code), (201, 201))
        ok = self.post("verificar/", {"desafio": a.data["desafio"], "codigo": CODIGO_FIJO})
        self.assertEqual(ok.status_code, 200)
        r = self.post("verificar/", {"desafio": b.data["desafio"], "codigo": CODIGO_FIJO})
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "cedula_registrada"))
        self.assertEqual(CuentaFidelizacion.objects.filter(estado="ACTIVA").count(), 1)

    def test_baja_libera_la_cedula(self):
        self.activar()
        CuentaFidelizacion.objects.update(estado=CuentaFidelizacion.Estado.BAJA)
        r = self.registrar(correo="nueva@ejemplo.com", celular="71111111")
        self.assertEqual(r.status_code, 201, r.data)

    def test_fecha_de_nacimiento_imposible(self):
        for fecha in ("1800-01-01", "0001-01-01", f"{date.today().year - 115}-01-01"):
            with self.subTest(fecha=fecha):
                r = self.registrar(fecha_nacimiento=fecha)
                self.assertEqual(r.status_code, 400)
                self.assertIn("fecha_nacimiento", r.data)

    def test_recuperar_sin_tarjeta_lo_dice_claro(self):
        r = self.post("recuperar/", {"contacto": "nadie@ejemplo.com"})
        self.assertEqual(r.status_code, 404)
        self.assertIn("No encontramos una tarjeta", r.data["detail"])

    def test_correo_mal_escrito_sugiere_el_correcto(self):
        r = self.registrar(correo="maria@gmial.com")
        self.assertEqual(r.status_code, 400)
        self.assertIn("maria@gmail.com", str(r.data))


# --- Revisión de Alan en el PR #88 ---------------------------------------------------------------------------

class CedulaAjenaTests(SorteoBase):
    """Alguien registró (por error o a propósito) la cédula de otra persona: el admin la libera."""

    def setUp(self):
        super().setUp()
        self.activar()  # María, cédula 1234567 LP
        self.intrusa = CuentaFidelizacion.objects.get()
        otra = self.activar(correo="duena@ejemplo.com", celular="72222222", cedula="9999999")
        self.duena = CuentaFidelizacion.objects.get(correo="duena@ejemplo.com")
        self.codigo_duena = otra.data["tarjeta"]["codigo"]

    def como(self, rol):
        from usuarios.models import Usuario

        usuario = Usuario.objects.create_user(f"{rol.lower()}@paseo.bo", password="x", rol=rol)
        self.client.force_authenticate(usuario)
        return usuario

    def corregir_por_recepcion(self):
        return self.post("recepcion/datos-cupon/", {"codigo": self.codigo_duena, "cedula": "1234567",
                                                    "fecha_nacimiento": "1990-05-17"})

    def test_mensajes_segun_quien_corrige(self):
        from usuarios.models import Usuario

        self.como(Usuario.Rol.VALIDADOR)
        r = self.corregir_por_recepcion()
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "cedula_registrada"))
        self.assertIn("complemento", r.data["detail"])
        self.assertNotIn(self.intrusa.nombres, r.data["detail"])  # recepción no ve de quién es
        self.como(Usuario.Rol.ADMIN)
        r = self.post(f"admin/cuentas/{self.duena.pk}/datos-cupon/", {"cedula": "1234567", "fecha_nacimiento": "1990-05-17"})
        self.assertEqual(r.status_code, 409)
        self.assertIn(f"cuenta #{self.intrusa.pk}", r.data["detail"])
        self.assertIn("Quitar cédula", r.data["detail"])

    def test_el_admin_quita_la_cedula_y_la_duena_la_registra(self):
        from usuarios.models import Usuario

        admin = self.como(Usuario.Rol.ADMIN)
        r = self.post(f"admin/cuentas/{self.intrusa.pk}/quitar-cedula/", {"motivo": "Cédula de otra persona"})
        self.assertEqual(r.status_code, 200, r.data)
        self.intrusa.refresh_from_db()
        self.assertEqual((self.intrusa.cedula, self.intrusa.cedula_clave, self.intrusa.estado), ("", "", "ACTIVA"))
        evento = EventoAuditoria.objects.filter(cuenta=self.intrusa, tipo=EventoAuditoria.Tipo.DATOS_CORREGIDOS).last()
        self.assertEqual(evento.actor, admin)
        self.assertIn("Cédula de otra persona", evento.detalle)
        self.assertIn("···567", evento.detalle)
        self.assertNotIn("1234567", evento.detalle)  # el valor completo no queda en la auditoría
        self.como(Usuario.Rol.VALIDADOR)
        self.assertEqual(self.corregir_por_recepcion().status_code, 200)

    def test_solo_el_admin_y_con_motivo(self):
        from usuarios.models import Usuario

        url = f"admin/cuentas/{self.intrusa.pk}/quitar-cedula/"
        self.assertEqual(self.post(url, {"motivo": "prueba larga"}).status_code, 401)
        for rol in (Usuario.Rol.VALIDADOR, Usuario.Rol.CLIENTE):
            self.como(rol)
            self.assertEqual(self.post(url, {"motivo": "prueba larga"}).status_code, 403, rol)
        self.como(Usuario.Rol.ADMIN)
        self.assertEqual(self.post(url, {"motivo": "x"}).status_code, 400)
        self.assertEqual(self.post("admin/cuentas/999999/quitar-cedula/", {"motivo": "prueba larga"}).status_code, 404)
        self.intrusa.refresh_from_db()
        self.assertEqual(self.intrusa.cedula, "1234567 LP")

    def test_el_registro_sugiere_el_complemento(self):
        self.client.force_authenticate(None)
        r = self.registrar(correo="tercera@ejemplo.com", celular="73333333", cedula="9999999")
        self.assertEqual(r.status_code, 409)
        self.assertIn("complemento", r.data["detail"])


class AvisoEnBandejaTests(SorteoBase):
    def test_envio_viejo_con_cuf_corto_avisa_a_recepcion(self):
        import uuid as _uuid
        from decimal import Decimal

        from sorteo import envios
        from sorteo.models import Campania, FacturaEnviada

        self.activar()
        cuenta = CuentaFidelizacion.objects.get()
        datos = dict(cuenta=cuenta, campania=Campania.objects.get(), comprobante="1", fecha_factura=date.today(),
                     monto=Decimal("300"), clave_idempotencia=_uuid.uuid4())
        malo = FacturaEnviada.objects.create(nit_emisor="1020304025", cuf="ABC", **datos)
        self.assertIn("Corrige antes de aprobar", envios.datos_bandeja(malo)["aviso"])
        datos.update(comprobante="2", clave_idempotencia=_uuid.uuid4())
        bueno = FacturaEnviada.objects.create(nit_emisor="1020304025", cuf="", **datos)
        self.assertEqual(envios.datos_bandeja(bueno)["aviso"], "")
