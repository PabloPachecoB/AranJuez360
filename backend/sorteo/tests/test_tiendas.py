"""Tiendas del Paseo: el CUF trae NIT y sucursal; recepción ve si la factura es de un local del Paseo."""
import uuid

from django.utils import timezone

from sorteo import cuf as lector_cuf
from sorteo import services, tiendas
from sorteo.cuf import _modulo11
from sorteo.models import CompraSorteo, CuentaFidelizacion, TiendaPaseo
from usuarios.models import Usuario

from .base import SorteoBase

HOY = timezone.localdate()
EJEMPLO_SIN = "8727F63A15F8976591FDDE5B387C5D015A29E06A1A19E23EF34124CD"  # ejemplo público del SIN


def armar_cuf(nit: str, sucursal: int, numero: int, punto_venta: int = 0, control: str = "A1B2C3D4E5F6") -> str:
    """CUF como lo arma el SIN (con la fecha de hoy) más un código de control inventado."""
    cuerpo = (nit.zfill(13) + "20261210091432123" + str(sucursal).zfill(4) + "1" + "1" + "1" + "01"
              + str(numero).zfill(10) + str(punto_venta).zfill(4))
    return format(int(cuerpo + _modulo11(cuerpo)), "X") + control


class LectorCufTests(SorteoBase):
    def test_lee_el_ejemplo_publico_del_sin(self):
        datos = lector_cuf.decodificar(EJEMPLO_SIN, nit="123456789", numero="1")
        self.assertEqual((datos.nit, datos.sucursal, datos.numero), ("123456789", 0, "1"))

    def test_lee_sucursal_y_punto_de_venta(self):
        datos = lector_cuf.decodificar(armar_cuf("178984029", 35, 11498, punto_venta=2), nit="178984029")
        self.assertEqual((datos.sucursal, datos.punto_venta, datos.numero), (35, 2, "11498"))

    def test_no_acepta_otro_nit_otro_numero_ni_basura(self):
        cuf = armar_cuf("178984029", 35, 11498)
        self.assertIsNone(lector_cuf.decodificar(cuf, nit="1020304025"))
        self.assertIsNone(lector_cuf.decodificar(cuf, nit="178984029", numero="999"))
        self.assertIsNone(lector_cuf.decodificar("ZZZ", nit="178984029"))
        self.assertIsNone(lector_cuf.decodificar("A" * 60, nit="178984029"))


class UbicacionTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.admin = Usuario.objects.create_user("admin@ejemplo.com", password="x", rol=Usuario.Rol.ADMIN)
        self.validador = Usuario.objects.create_user("recepcion@ejemplo.com", rol="VALIDADOR")

    def test_sin_lista_no_avisa_nada(self):
        self.assertEqual(tiendas.ubicacion("178984029", armar_cuf("178984029", 35, 1), "1")["estado"], "sin_lista")

    def test_tienda_del_paseo_otra_sucursal_y_desconocida(self):
        tiendas.crear(self.admin, nombre="Bold", nit="178984029", sucursal=35)
        paseo = tiendas.ubicacion("178984029", armar_cuf("178984029", 35, 7), "7")
        self.assertEqual((paseo["estado"], paseo["tienda"], paseo["sucursal"]), ("paseo", "Bold", 35))
        otra = tiendas.ubicacion("178984029", armar_cuf("178984029", 12, 7), "7")
        self.assertEqual(otra["estado"], "otra_sucursal")
        self.assertIn("sucursal 12", otra["texto"])
        self.assertEqual(tiendas.ubicacion("178984029", "", "7")["estado"], "paseo_sin_sucursal")
        self.assertEqual(tiendas.ubicacion("1020304025", "", "7")["estado"], "desconocida")

    def test_tienda_sin_sucursal_fija_vale_en_cualquier_sucursal(self):
        tiendas.crear(self.admin, nombre="Cine", nit="1020304025", sucursal=None)
        self.assertEqual(tiendas.ubicacion("1020304025", armar_cuf("1020304025", 4, 9), "9")["estado"], "paseo")

    def test_una_tienda_desactivada_no_cuenta(self):
        tienda = tiendas.crear(self.admin, nombre="Bold", nit="178984029", sucursal=35)
        tiendas.crear(self.admin, nombre="Cine", nit="1020304025", sucursal=None)
        tiendas.cambiar_activa(tienda.pk, False)
        self.assertEqual(tiendas.ubicacion("178984029", armar_cuf("178984029", 35, 7), "7")["estado"], "desconocida")

    def test_recepcion_consulta_la_ubicacion_y_otros_no(self):
        tiendas.crear(self.admin, nombre="Bold", nit="178984029", sucursal=35)
        ruta = f"recepcion/ubicacion/?nit=178984029&cuf={armar_cuf('178984029', 35, 7)}&numero=7"
        self.assertEqual(self.get(ruta).status_code, 401)
        self.client.force_authenticate(self.validador)
        self.assertEqual(self.get(ruta).data["estado"], "paseo")
        cajero = Usuario.objects.create_user("caja@ejemplo.com", password="x", rol=Usuario.Rol.CAJERO)
        self.client.force_authenticate(cajero)
        self.assertEqual(self.get(ruta).status_code, 403)


class TiendasAdminTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.admin = Usuario.objects.create_user("admin@ejemplo.com", password="x", rol=Usuario.Rol.ADMIN)

    def test_solo_el_admin_maneja_la_lista(self):
        self.assertEqual(self.get("admin/tiendas/").status_code, 401)
        self.client.force_authenticate(Usuario.objects.create_user("r@ejemplo.com", rol="VALIDADOR"))
        self.assertEqual(self.get("admin/tiendas/").status_code, 403)
        self.assertEqual(self.post("admin/tiendas/", {"nombre": "X", "nit": "178984029"}).status_code, 403)
        self.assertFalse(TiendaPaseo.objects.exists())

    def test_alta_repetida_baja_y_reactivacion(self):
        self.client.force_authenticate(self.admin)
        r = self.post("admin/tiendas/", {"nombre": " Bold  Paseo ", "nit": "178-984-029", "sucursal": 35})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["nombre"], r.data["nit"], r.data["sucursal"]), ("Bold Paseo", "178984029", 35))
        self.assertEqual(self.post("admin/tiendas/", {"nombre": "Bold", "nit": "178984029", "sucursal": 35}).status_code, 409)
        self.assertEqual(self.post("admin/tiendas/", {"nombre": "", "nit": "178984029"}).status_code, 400)
        self.assertEqual(self.post("admin/tiendas/", {"nombre": "X", "nit": "12"}).status_code, 400)
        pk = r.data["id"]
        self.assertFalse(self.client.patch(f"{self.URL}admin/tiendas/{pk}/", {"activa": False}, format="json").data["activa"])
        r = self.post("admin/tiendas/", {"nombre": "Bold", "nit": "178984029", "sucursal": 35})
        self.assertEqual((r.status_code, r.data["id"], r.data["activa"]), (201, pk, True))

    def test_muestra_los_nit_de_facturas_aprobadas_que_faltan_en_la_lista(self):
        self.activar()
        cuenta = CuentaFidelizacion.objects.get()
        validador = Usuario.objects.create_user("recepcion@ejemplo.com", rol="VALIDADOR")
        self.client.force_authenticate(validador)
        for numero, nit, sucursal in ((11, "178984029", 35), (12, "178984029", 35), (13, "1020304025", 2)):
            r = self.post("recepcion/compras/", {
                "codigo": services.asegurar_codigo(cuenta).codigo, "comprobante": str(numero), "monto": "300",
                "nit_emisor": nit, "cuf": armar_cuf(nit, sucursal, numero), "fecha_factura": HOY.isoformat(),
                "clave": str(uuid.uuid4())})
            self.assertEqual(r.status_code, 201, r.data)
        self.client.force_authenticate(self.admin)
        tiendas.crear(self.admin, nombre="Otra", nit="555555", sucursal=None)
        fuera = self.get("admin/tiendas/").data["fuera_de_lista"]
        self.assertEqual(fuera[0], {"nit": "178984029", "sucursal": 35, "facturas": 2})
        self.assertIn({"nit": "1020304025", "sucursal": 2, "facturas": 1}, fuera)
        tiendas.crear(self.admin, nombre="Bold", nit="178984029", sucursal=35)
        self.assertNotIn("178984029", [f["nit"] for f in self.get("admin/tiendas/").data["fuera_de_lista"]])
        self.assertEqual(CompraSorteo.objects.count(), 3)
