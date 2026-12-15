"""El titular da de baja su tarjeta del sorteo: borra sus datos, anula QR, sesión y pase; las compras quedan sin
datos personales; puede volver a registrarse; el resultado de un sorteo cerrado no cambia."""

import uuid
from decimal import Decimal

from empresas.models import Empresa
from sorteo import pase, ranking, services
from sorteo.errores import SorteoError
from sorteo.models import (
    Campania,
    CompraSorteo,
    CuentaFidelizacion,
    DesafioContacto,
    EventoAuditoria,
    PaseWallet,
)
from usuarios.models import Usuario

from .base import SorteoBase

RUTA = "mi-tarjeta/dar-de-baja/"


class DarDeBajaTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.codigo = services.asegurar_codigo(self.cuenta).codigo
        self.pase = PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.GOOGLE,
                                              pase_id="pw-baja-1", estado_sync=PaseWallet.Sync.SINCRONIZADO)

    def baja(self, confirmacion="DAR DE BAJA", sesion=None):
        return self.post(RUTA, {"confirmacion": confirmacion}, **self.auth(sesion or self.sesion))

    def compra(self, monto="400", campania=None):
        local = Empresa.objects.get_or_create(nombre="Café X", defaults={"email_contacto": "cafe@x.bo"})[0]
        return CompraSorteo.objects.create(
            cuenta=self.cuenta, campania=campania or self.campania, empresa=local, codigo_tarjeta=self.codigo,
            comprobante=f"F-{uuid.uuid4().hex[:6]}", monto=Decimal(monto), clave_idempotencia=uuid.uuid4())

    def test_pide_escribir_la_confirmacion(self):
        r = self.baja("si")
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "confirmacion_requerida"))
        self.cuenta.refresh_from_db()
        self.assertEqual(self.cuenta.estado, CuentaFidelizacion.Estado.ACTIVA)

    def test_borra_los_datos_y_anula_qr_sesion_y_pase(self):
        self.assertEqual(self.baja("dar de baja").status_code, 204)  # sin importar mayúsculas
        c = CuentaFidelizacion.objects.get(pk=self.cuenta.pk)
        self.assertEqual(c.estado, CuentaFidelizacion.Estado.BAJA)
        self.assertEqual((c.nombres, c.celular, c.correo_verificado_en, c.celular_verificado_en),
                         ("Tarjeta", "", None, None))
        self.assertNotIn("maria", c.correo)
        self.assertFalse(c.codigos.filter(activo=True).exists())
        self.assertFalse(DesafioContacto.objects.filter(cuenta=c).exists())
        self.assertTrue(c.eventos.filter(tipo=EventoAuditoria.Tipo.CUENTA_BAJA).exists())
        # La sesión ya no vale en ningún dispositivo.
        self.assertEqual(self.get("mi-tarjeta/", **self.auth(self.sesion)).status_code, 401)
        # La caja rechaza el QR.
        with self.assertRaises(SorteoError):
            services.resolver_codigo(self.codigo)
        # El pase se vuelve a publicar INACTIVE (trabajador).
        self.pase.refresh_from_db()
        self.assertEqual(self.pase.estado_sync, PaseWallet.Sync.PENDIENTE)
        self.assertFalse(pase.estado_tarjeta(c, self.campania, self.pase.pase_id).activo)

    def test_puede_volver_a_registrarse_con_el_mismo_correo(self):
        self.baja()
        self.assertEqual(self.registrar().status_code, 201)
        self.assertEqual(CuentaFidelizacion.objects.filter(correo=self.DATOS["correo"]).count(), 1)

    def test_las_compras_quedan_sin_datos_personales(self):
        self.compra()
        self.baja()
        compra = CompraSorteo.objects.get()
        self.assertEqual(compra.cuenta.nombre_completo, "Tarjeta dada de baja")

    def test_sale_del_sorteo_en_curso(self):
        self.compra()
        self.assertEqual(ranking.ranking()["total"], 1)
        self.baja()
        self.assertEqual(ranking.ranking()["total"], 0)

    def test_en_un_sorteo_cerrado_el_resultado_no_cambia(self):
        self.compra()
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        self.baja()
        datos = ranking.ranking(self.campania.pk)
        self.assertEqual(datos["total"], 1)
        self.assertEqual(datos["resultados"][0]["nombre"], "Tarjeta dada de baja")
        self.assertNotIn("maria", datos["resultados"][0]["correo"])

    def test_solo_el_titular_con_sesion(self):
        self.assertEqual(self.client.post(f"{self.URL}{RUTA}", {"confirmacion": "DAR DE BAJA"},
                                          format="json").status_code, 401)
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(admin)
        self.assertIn(self.client.post(f"{self.URL}{RUTA}", {"confirmacion": "DAR DE BAJA"},
                                       format="json").status_code, (401, 403))
        self.cuenta.refresh_from_db()
        self.assertEqual(self.cuenta.estado, CuentaFidelizacion.Estado.ACTIVA)

    def test_el_admin_no_puede_reactivarla(self):
        self.baja()
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        with self.assertRaises(SorteoError):
            services.cambiar_bloqueo(self.cuenta.pk, admin, "intento de reactivar", bloquear=False)
