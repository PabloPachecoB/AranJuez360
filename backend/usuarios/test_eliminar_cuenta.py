from decimal import Decimal

from django.core.cache import cache, caches
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

from agente.models import ConversacionJarvis
from empresas.models import Categoria, Empresa
from pedidos.models import Pedido

from .models import Usuario

URL = "/api/v1/auth/eliminar-cuenta/"
CLAVE = "UnaClaveLarga-2026"


class EliminarCuentaTests(APITestCase):
    def setUp(self):
        cache.clear()
        caches["sorteo_throttle"].clear()
        self.ana = Usuario.objects.create_user(
            "ana@correo.com", "ana@correo.com", CLAVE, rol=Usuario.Rol.CLIENTE, first_name="Ana",
            last_name="Rojas", celular="71234567", ci="1234567", nit="99", procedencia="QUILLACOLLO",
        )
        self.empresa = Empresa.objects.create(
            nombre="Café", email_contacto="cafe@x.com", categoria=Categoria.objects.get_or_create(nombre="Comida")[0])

    def _eliminar(self, usuario=None, password=CLAVE, confirmacion="ELIMINAR"):
        self.client.force_authenticate(usuario or self.ana)
        return self.client.post(URL, {"password": password, "confirmacion": confirmacion}, format="json")

    def test_sin_sesion_401(self):
        self.assertEqual(self.client.post(URL, {"password": CLAVE, "confirmacion": "ELIMINAR"}).status_code, 401)

    def test_borra_datos_personales_y_desactiva(self):
        pedido = Pedido.objects.create(cliente=self.ana, empresa=self.empresa, total=Decimal("20.00"),
                                       estado=Pedido.Estado.ENTREGADO)
        ConversacionJarvis.objects.create(usuario=self.ana)
        r = self._eliminar()
        self.assertEqual(r.status_code, 200, r.data)
        self.ana.refresh_from_db()
        self.assertFalse(self.ana.is_active)
        self.assertFalse(self.ana.has_usable_password())
        self.assertNotIn("ana", self.ana.email + self.ana.username)
        self.assertEqual((self.ana.first_name, self.ana.celular, self.ana.ci, self.ana.nit, self.ana.procedencia),
                         ("Cuenta", "", None, "", ""))
        self.assertFalse(ConversacionJarvis.objects.filter(usuario=self.ana).exists())
        # Lo contable se queda (anonimizado): el pedido sigue existiendo.
        self.assertTrue(Pedido.objects.filter(pk=pedido.pk).exists())

    def test_cierra_todas_las_sesiones(self):
        refresh = RefreshToken.for_user(self.ana)
        self.assertEqual(self._eliminar().status_code, 200)
        self.client.force_authenticate(None)
        r = self.client.post("/auth/token/refresh/", {"refresh": str(refresh)}, format="json")
        self.assertEqual(r.status_code, 401)

    def test_el_mismo_correo_y_carnet_pueden_registrarse_otra_vez(self):
        self._eliminar()
        self.assertFalse(Usuario.objects.filter(email__iexact="ana@correo.com").exists())
        self.assertFalse(Usuario.objects.filter(ci="1234567").exists())

    def test_contrasena_incorrecta_no_borra(self):
        r = self._eliminar(password="otra")
        self.assertEqual(r.status_code, 400)
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.is_active)
        self.assertEqual(self.ana.email, "ana@correo.com")

    def test_sin_la_palabra_eliminar_no_borra(self):
        self.assertEqual(self._eliminar(confirmacion="si").status_code, 400)
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.is_active)

    def test_pedido_en_curso_bloquea(self):
        Pedido.objects.create(cliente=self.ana, empresa=self.empresa, total=Decimal("20.00"),
                              estado=Pedido.Estado.PREPARANDO)
        r = self._eliminar()
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.data["codigo"], "pedido_en_curso")
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.is_active)

    def test_negocio_no_puede_eliminarse_desde_aqui(self):
        duenio = Usuario.objects.create_user("cafe@x.com", "cafe@x.com", CLAVE, rol=Usuario.Rol.NEGOCIO,
                                             empresa=self.empresa)
        r = self._eliminar(usuario=duenio)
        self.assertEqual(r.status_code, 403)
        duenio.refresh_from_db()
        self.assertTrue(duenio.is_active)

    def test_otro_usuario_no_afecta_a_ana(self):
        luis = Usuario.objects.create_user("luis@correo.com", "luis@correo.com", CLAVE, rol=Usuario.Rol.CLIENTE)
        self.assertEqual(self._eliminar(usuario=luis).status_code, 200)
        self.ana.refresh_from_db()
        self.assertTrue(self.ana.is_active)
        self.assertEqual(self.ana.email, "ana@correo.com")
