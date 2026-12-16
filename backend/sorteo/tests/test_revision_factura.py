"""Recepción revisa cada factura antes de aprobarla: fecha, que sea de una tienda del Paseo y que el apellido
coincida con la cuenta del cliente. Si algo no coincide, aplica su política y se lo explica al cliente.

El QR no trae al comprador ni la ubicación, así que el servidor exige que recepción marque la revisión
(`factura_revisada`) y le muestra los apellidos completos de la cuenta para comparar. La caja de un local
no ve apellidos completos ni necesita confirmar (vende y factura al mismo cliente).
"""
import tempfile
import uuid

from django.test import override_settings
from django.utils import timezone

from empresas.models import Empresa
from sorteo import services
from sorteo.models import CompraSorteo, CuentaFidelizacion, FacturaEnviada
from usuarios.models import Usuario

from .base import SorteoBase
from .test_envios import _png

HOY = timezone.localdate()


class RevisionFacturaTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.almacen = tempfile.TemporaryDirectory()
        self.addCleanup(self.almacen.cleanup)
        ajuste = override_settings(SORTEO_COMPROBANTES_DIR=self.almacen.name, SORTEO_CORREO_RECEPCION=())
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.validador = Usuario.objects.create_user("recepcion@ejemplo.com", rol="VALIDADOR")

    def sin_revisar(self, ruta, datos):
        # self.post confirma solo; aquí se llama directo para probar el rechazo.
        return self.client.post(f"{self.URL}{ruta}", datos, format="json")

    def datos_mostrador(self, **extra):
        return {"codigo": services.asegurar_codigo(self.cuenta).codigo, "comprobante": "501", "monto": "300",
                "nit_emisor": "123456789", "fecha_factura": HOY.isoformat(), "clave": str(uuid.uuid4()), **extra}

    def test_recepcion_no_aprueba_en_mostrador_sin_marcar_la_revision(self):
        self.client.force_authenticate(self.validador)
        for datos in (self.datos_mostrador(), self.datos_mostrador(factura_revisada=False)):
            r = self.sin_revisar("recepcion/compras/", datos)
            self.assertEqual(r.status_code, 400, r.data)
            self.assertEqual(r.data["codigo"], "factura_sin_revisar")
            self.assertIn("fecha", r.data["detail"])  # el apellido es opcional desde 2026-12-15
            self.assertIn("tienda del Paseo", r.data["detail"])
        self.assertFalse(CompraSorteo.objects.exists())
        r = self.sin_revisar("recepcion/compras/", self.datos_mostrador(factura_revisada=True))
        self.assertEqual(r.status_code, 201, r.data)

    def test_recepcion_no_aprueba_una_factura_subida_sin_marcar_la_revision(self):
        self.client.force_authenticate(None)
        r = self.client.post(self.URL + "mi-tarjeta/facturas/", {
            "nit_emisor": "123456789", "comprobante": "502", "monto": "300", "fecha_factura": HOY.isoformat(),
            "clave": str(uuid.uuid4()), "foto": _png()}, format="multipart", **self.auth(self.sesion))
        self.assertEqual(r.status_code, 201, r.data)
        envio = FacturaEnviada.objects.get()
        self.client.force_authenticate(self.validador)
        r = self.sin_revisar(f"recepcion/bandeja/{envio.pk}/aprobar/", {})
        self.assertEqual(r.status_code, 400, r.data)
        self.assertEqual(r.data["codigo"], "factura_sin_revisar")
        envio.refresh_from_db()
        self.assertEqual(envio.estado, FacturaEnviada.Estado.PENDIENTE)
        # La bandeja muestra los apellidos completos para comparar con la factura.
        bandeja = self.get("recepcion/bandeja/").data["results"][0]
        self.assertEqual(bandeja["apellidos"], self.cuenta.apellidos)
        r = self.sin_revisar(f"recepcion/bandeja/{envio.pk}/aprobar/", {"factura_revisada": True})
        self.assertEqual(r.status_code, 200, r.data)

    def test_solo_recepcion_ve_los_apellidos_completos_al_escanear(self):
        codigo = services.asegurar_codigo(self.cuenta).codigo
        self.client.force_authenticate(self.validador)
        self.assertEqual(self.get(f"resolver/{codigo}/").data["apellidos"], self.cuenta.apellidos)
        local = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=local)
        self.client.force_authenticate(caja)
        r = self.get(f"resolver/{codigo}/")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertNotIn("apellidos", r.data)  # la caja de un local sigue viendo solo «María G. P.»
