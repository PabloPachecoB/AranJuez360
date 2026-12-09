"""Facturas que el cliente adelanta desde el celular y recepción valida con el papel delante."""

import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.core import mail
from django.core.cache import caches
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from sorteo import services
from sorteo.models import CompraSorteo, EventoAuditoria, FacturaCliente, PaseWallet
from sorteo.sesion import emitir_sesion
from usuarios.models import Usuario

from .test_recepcion import HOY, RecepcionBase

CARPETA = tempfile.mkdtemp(prefix="facturas-cliente-")


def _png(nombre="factura.png", ancho=20):
    datos = BytesIO()
    Image.new("RGB", (ancho, 20), "white").save(datos, "PNG")
    return SimpleUploadedFile(nombre, datos.getvalue(), content_type="image/png")


@override_settings(SORTEO_COMPROBANTES_DIR=CARPETA, SORTEO_CORREO_RECEPCION=["recepcion@paseo.bo"])
class FacturasClienteBase(RecepcionBase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(CARPETA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        caches["sorteo_throttle"].clear()
        self.sesion = emitir_sesion(self.cuenta)
        mail.outbox.clear()

    def como_cliente(self):
        self.client.force_authenticate(None)
        return self.auth(self.sesion)

    def enviar(self, comprobante="001-123", monto="100", negocio=None, fecha=None, foto=True):
        datos = {"negocio": (negocio or self.cafe).pk, "comprobante": comprobante, "monto": monto,
                 "fecha_factura": (fecha or HOY).isoformat()}
        if foto:
            datos["foto"] = _png()
        return self.client.post(f"{self.URL}mi-tarjeta/facturas/", datos, format="multipart", **self.como_cliente())

    def como_recepcion(self, usuario=None):
        self.client.force_authenticate(usuario or self.recepcion)

    def aprobar(self, pk, codigo=None, **cambios):
        self.como_recepcion()
        return self.post(f"recepcion/facturas/{pk}/aprobar/", {"codigo": codigo or self.tarjeta["codigo"], **cambios})


class EnvioDelClienteTests(FacturasClienteBase):
    def test_envia_y_ve_su_factura_pendiente(self):
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.enviar("f-001 ", "150")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual((resp.data["estado"], resp.data["comprobante"], resp.data["negocio"]),
                         ("PENDIENTE", "F-001", "Café X"))
        lista = self.client.get(f"{self.URL}mi-tarjeta/facturas/", **self.como_cliente()).data
        self.assertEqual([f["comprobante"] for f in lista["results"]], ["F-001"])
        self.assertEqual(lista["factura_minima"], "50")
        # Todavía no suma: solo cuenta cuando recepción la aprueba.
        self.assertFalse(CompraSorteo.objects.exists())
        self.assertTrue(EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.FACTURA_ENVIADA).exists())

    def test_las_reglas_se_revisan_al_enviar(self):
        casos = [
            (dict(monto="40"), "monto_minimo"),
            (dict(fecha=self.campania.inicio - timedelta(days=1)), "factura_fuera_de_campania"),
            (dict(fecha=HOY + timedelta(days=1)), "fecha_invalida"),
        ]
        for cambios, codigo in casos:
            resp = self.enviar(**cambios)
            self.assertEqual((resp.status_code, resp.data["codigo"]), (400, codigo), cambios)
        self.assertEqual(self.enviar(foto=False).status_code, 400)
        self.assertFalse(FacturaCliente.objects.exists())

    def test_factura_ya_canjeada_o_repetida(self):
        self.canjear("001-123")  # recepción ya la canjeó (a cualquier cliente)
        resp = self.enviar("001-123")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "comprobante_repetido"))
        self.assertEqual(self.enviar("002").status_code, 201)
        resp = self.enviar("002")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "factura_repetida"))

    @override_settings(SORTEO_FACTURAS_PENDIENTES_MAX=2)
    def test_tope_de_pendientes(self):
        self.assertEqual(self.enviar("A").status_code, 201)
        self.assertEqual(self.enviar("B").status_code, 201)
        resp = self.enviar("C")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "demasiadas_pendientes"))

    def test_retirar_una_pendiente_borra_su_foto(self):
        factura_id = self.enviar().data["id"]
        foto = FacturaCliente.objects.get().foto
        almacen, nombre = foto.storage, foto.name
        self.assertTrue(almacen.exists(nombre))
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.delete(f"{self.URL}mi-tarjeta/facturas/{factura_id}/", **self.como_cliente())
        self.assertEqual(resp.status_code, 204)
        factura = FacturaCliente.objects.get()
        self.assertEqual((factura.estado, factura.foto.name), ("RETIRADA", ""))
        self.assertFalse(almacen.exists(nombre))
        # Ya no aparece en su lista y se puede volver a enviar.
        self.assertEqual(self.client.get(f"{self.URL}mi-tarjeta/facturas/", **self.como_cliente()).data["results"], [])
        self.assertEqual(self.enviar().status_code, 201)

    def test_aviso_a_recepcion_sin_datos_y_sin_repetir(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.enviar("A")
        with self.captureOnCommitCallbacks(execute=True):
            self.enviar("B")
        self.assertEqual(len(mail.outbox), 1)  # un aviso cada 10 minutos como mucho
        aviso = mail.outbox[0]
        self.assertEqual(aviso.to, ["recepcion@paseo.bo"])
        self.assertNotIn("María", aviso.body)
        self.assertNotIn("maria@ejemplo.com", aviso.body)
        self.assertNotIn("001", aviso.body)
        self.assertEqual(aviso.attachments, [])

    def test_si_el_correo_falla_la_factura_igual_queda(self):
        from unittest import mock

        with mock.patch("sorteo.facturas.send_mail", side_effect=OSError("smtp caído")):
            with self.captureOnCommitCallbacks(execute=True):
                resp = self.enviar()
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(FacturaCliente.objects.count(), 1)

    def test_sin_correo_configurado_no_se_envia_nada(self):
        with self.settings(SORTEO_CORREO_RECEPCION=[]):
            with self.captureOnCommitCallbacks(execute=True):
                self.enviar()
        self.assertEqual(mail.outbox, [])

    def test_locales_para_el_cliente(self):
        resp = self.client.get(f"{self.URL}mi-tarjeta/negocios/", **self.como_cliente())
        self.assertEqual([n["nombre"] for n in resp.data["results"]], ["Café X", "Tienda Y"])


class RecepcionValidaTests(FacturasClienteBase):
    def test_bandeja_y_facturas_del_cliente(self):
        self.enviar("A", "100")
        self.enviar("B", "250", negocio=self.tienda)
        self.como_recepcion()
        bandeja = self.get("recepcion/bandeja/").data["results"]
        self.assertEqual([(b["nombre"], b["facturas"]) for b in bandeja], [("María G. P.", 2)])
        self.assertNotIn("codigo", bandeja[0])  # sin el QR no se puede aprobar
        resp = self.get(f"recepcion/facturas/?codigo={self.tarjeta['codigo']}")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([f["comprobante"] for f in resp.data["results"]], ["A", "B"])
        self.assertTrue(resp.data["results"][0]["tiene_foto"])
        self.assertNotIn("correo", str(resp.data))

    def test_aprobar_suma_y_queda_quien_valido(self):
        pase = PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.GOOGLE,
                                         pase_id="x.1", estado_sync=PaseWallet.Sync.SINCRONIZADO)
        a = self.enviar("A", "200").data["id"]
        b = self.enviar("B", "250", negocio=self.tienda).data["id"]
        self.assertEqual(self.aprobar(a).status_code, 201)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.aprobar(b)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual((resp.data["progreso"]["puntos"], resp.data["progreso"]["sobrante"]), (1, "150.00"))
        compra = CompraSorteo.objects.get(comprobante="B")
        self.assertEqual((compra.empresa, compra.aprobada_por, compra.fecha_factura), (self.tienda, self.recepcion, HOY))
        self.assertTrue(compra.foto.name)  # la foto pasa a la compra
        factura = FacturaCliente.objects.get(pk=b)
        self.assertEqual((factura.estado, factura.compra, factura.resuelta_por), ("APROBADA", compra, self.recepcion))
        pase.refresh_from_db()
        self.assertEqual(pase.estado_sync, PaseWallet.Sync.PENDIENTE)
        self.assertEqual(self.get("recepcion/bandeja/").data["results"], [])

    def test_recepcion_corrige_los_datos_antes_de_aprobar(self):
        pk = self.enviar("A-1", "1500").data["id"]  # el cliente escribió un cero de más
        resp = self.aprobar(pk, monto="150", comprobante="A-01")
        self.assertEqual(resp.status_code, 201, resp.data)
        compra = CompraSorteo.objects.get()
        self.assertEqual((compra.monto, compra.comprobante), (150, "A-01"))

    def test_aprobar_dos_veces_cuenta_una(self):
        pk = self.enviar().data["id"]
        self.assertEqual(self.aprobar(pk).status_code, 201)
        otra = self.aprobar(pk)
        self.assertEqual((otra.status_code, otra.data["ya_registrada"]), (200, True))
        self.assertEqual(CompraSorteo.objects.count(), 1)

    def test_aprobar_exige_la_tarjeta_del_cliente_delante(self):
        pk = self.enviar().data["id"]
        otro = self.activar(correo="otro@ejemplo.com", celular="71234568").data["tarjeta"]["codigo"]
        resp = self.aprobar(pk, codigo=otro)  # QR de otra persona
        self.assertEqual(resp.status_code, 404)
        services.revocar_codigo(self.cuenta.pk, None, "perdida")
        self.assertEqual(self.aprobar(pk).status_code, 404)  # código viejo
        self.assertFalse(CompraSorteo.objects.exists())

    def test_si_la_factura_ya_se_canjeo_no_se_aprueba(self):
        pk = self.enviar("A").data["id"]
        self.como_recepcion()
        self.canjear("A")  # alguien la canjeó en persona mientras tanto
        resp = self.aprobar(pk)
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "comprobante_repetido"))
        self.assertEqual(FacturaCliente.objects.get().estado, "PENDIENTE")

    def test_rechazar_con_motivo_que_ve_el_cliente_y_borra_la_foto(self):
        pk = self.enviar().data["id"]
        foto = FacturaCliente.objects.get().foto
        almacen, nombre = foto.storage, foto.name
        self.como_recepcion()
        self.assertEqual(self.post(f"recepcion/facturas/{pk}/rechazar/",
                                   {"codigo": self.tarjeta["codigo"], "motivo": "no"}).status_code, 400)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.post(f"recepcion/facturas/{pk}/rechazar/",
                             {"codigo": self.tarjeta["codigo"], "motivo": "La factura no es de un local del Paseo"})
        self.assertEqual((resp.status_code, resp.data["estado"]), (200, "RECHAZADA"))
        self.assertFalse(almacen.exists(nombre))
        lista = self.client.get(f"{self.URL}mi-tarjeta/facturas/", **self.como_cliente()).data["results"]
        self.assertEqual((lista[0]["estado"], lista[0]["motivo_rechazo"]),
                         ("RECHAZADA", "La factura no es de un local del Paseo"))
        self.assertNotIn("resuelta_por", lista[0])
        self.assertEqual(self.aprobar(pk).status_code, 409)

    def test_foto_solo_para_recepcion(self):
        pk = self.enviar().data["id"]
        self.como_recepcion()
        resp = self.get(f"recepcion/facturas/{pk}/foto/")
        self.assertEqual((resp.status_code, resp["Content-Type"]), (200, "image/png"))
        resp.close()
        caja = Usuario.objects.create_user("k@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.cafe)
        self.client.force_authenticate(caja)
        self.assertEqual(self.get(f"recepcion/facturas/{pk}/foto/").status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.get(f"recepcion/facturas/{pk}/foto/", **self.auth(self.sesion)).status_code, (401, 403))

    def test_otra_tarjeta_con_la_misma_factura_se_marca(self):
        self.enviar("A")
        otra = self.activar(correo="otro@ejemplo.com", celular="71234568").data
        self.client.post(f"{self.URL}mi-tarjeta/facturas/",
                         {"negocio": self.cafe.pk, "comprobante": "A", "monto": "100",
                          "fecha_factura": HOY.isoformat(), "foto": _png()},
                         format="multipart", **self.auth(otra["sesion"]))
        self.como_recepcion()
        resp = self.get(f"recepcion/facturas/?codigo={self.tarjeta['codigo']}")
        self.assertTrue(resp.data["results"][0]["en_otra_tarjeta"])


class PermisosFacturasTests(FacturasClienteBase):
    def test_rutas_de_recepcion_cerradas_para_los_demas(self):
        pk = self.enviar().data["id"]
        otros = [
            Usuario.objects.create_user("c@x.bo", password="x", rol=Usuario.Rol.CLIENTE),
            Usuario.objects.create_user("k@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.cafe),
            Usuario.objects.create_user("n@x.bo", password="x", rol=Usuario.Rol.NEGOCIO, empresa=self.cafe),
        ]
        rutas = [("get", "recepcion/bandeja/"), ("get", f"recepcion/facturas/?codigo={self.tarjeta['codigo']}"),
                 ("post", f"recepcion/facturas/{pk}/aprobar/"), ("post", f"recepcion/facturas/{pk}/rechazar/")]
        for usuario in otros:
            self.client.force_authenticate(usuario)
            for metodo, ruta in rutas:
                resp = getattr(self, metodo)(ruta) if metodo == "get" else self.post(ruta, {"codigo": "x"})
                self.assertEqual(resp.status_code, 403, (usuario.email, ruta))
        self.client.force_authenticate(None)
        self.assertEqual(self.get("recepcion/bandeja/").status_code, 401)
        self.assertEqual(FacturaCliente.objects.get().estado, "PENDIENTE")

    def test_el_cliente_solo_ve_y_retira_lo_suyo(self):
        pk = self.enviar().data["id"]
        otra = self.activar(correo="otro@ejemplo.com", celular="71234568").data
        ajena = self.auth(otra["sesion"])
        self.assertEqual(self.client.get(f"{self.URL}mi-tarjeta/facturas/", **ajena).data["results"], [])
        self.assertEqual(self.client.delete(f"{self.URL}mi-tarjeta/facturas/{pk}/", **ajena).status_code, 404)
        self.assertEqual(FacturaCliente.objects.get().estado, "PENDIENTE")

    def test_sin_sesion_de_tarjeta_no_se_envia(self):
        self.client.force_authenticate(None)
        resp = self.client.post(f"{self.URL}mi-tarjeta/facturas/", {}, format="multipart")
        self.assertIn(resp.status_code, (401, 403))
        self.como_recepcion()  # un usuario del panel tampoco usa las rutas del titular
        self.assertIn(self.client.get(f"{self.URL}mi-tarjeta/facturas/").status_code, (401, 403))

    def test_dar_de_baja_borra_las_fotos_sin_canjear(self):
        self.enviar()
        foto = FacturaCliente.objects.get().foto
        almacen, nombre = foto.storage, foto.name
        with self.captureOnCommitCallbacks(execute=True):
            services.dar_de_baja(self.cuenta.pk, "DAR DE BAJA")
        factura = FacturaCliente.objects.get()
        self.assertEqual((factura.estado, factura.foto.name), ("RETIRADA", ""))
        self.assertFalse(almacen.exists(nombre))
