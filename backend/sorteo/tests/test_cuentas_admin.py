import uuid
from datetime import date
from decimal import Decimal

from django.utils import timezone

from empresas.models import Empresa
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, FacturaEnviada, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase


class CuentasAdminTests(SorteoBase):
    RUTA = "admin/cuentas/"

    def setUp(self):
        super().setUp()
        self.admin = Usuario.objects.create_user("admin@ejemplo.com", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(self.admin)

    def cuenta(self, **cambios):
        return CuentaFidelizacion.objects.create(nombres="Ana", apellidos="Prueba",
            correo=f"{uuid.uuid4().hex}@ejemplo.com", celular="71234567", **cambios)

    def compra(self, cuenta, monto="250.55", **cambios):
        return CompraSorteo.objects.create(cuenta=cuenta, campania=self.campania,
            comprobante=uuid.uuid4().hex, monto=Decimal(monto), clave_idempotencia=uuid.uuid4(),
            aprobada_por=self.admin, **cambios)

    def envio(self, cuenta, **cambios):
        return FacturaEnviada.objects.create(cuenta=cuenta, campania=self.campania,
            nit_emisor="123456789", comprobante=uuid.uuid4().hex, fecha_factura=date.today(),
            monto=Decimal("999"), clave_idempotencia=uuid.uuid4(), **cambios)

    def test_el_alta_aparece_antes_de_tener_compras_y_despues_de_verificar(self):
        self.client.force_authenticate(None)
        r = self.registrar(cedula="1234567 1A", fecha_nacimiento="1995-01-01")
        self.assertEqual(r.status_code, 201)
        self.client.force_authenticate(self.admin)
        fila = self.get(self.RUTA).data["resultados"][0]
        self.assertEqual((fila["nombre"], fila["estado"], fila["monto"], fila["tickets"]),
                         ("María José Gómez Pérez", "PENDIENTE", "0.00", 0))
        self.assertFalse(fila["correo_verificado"])
        self.client.force_authenticate(None)
        self.assertEqual(self.post("verificar/", {"desafio": r.data["desafio"], "codigo": "654321"}).status_code, 200)
        self.client.force_authenticate(self.admin)
        fila = self.get(self.RUTA).data["resultados"][0]
        self.assertEqual((fila["estado"], fila["cedula"], fila["fecha_nacimiento"]),
                         ("ACTIVA", "1234567 1A", "1995-01-01"))
        self.assertTrue(fila["correo_verificado"])
        self.assertEqual(self.get(f"admin/participantes/{fila['id']}/").status_code, 200)

    def test_sumas_no_se_multiplican_por_tickets_o_envios_y_separan_estados_y_campanias(self):
        cuenta = self.cuenta(estado="ACTIVA")
        self.compra(cuenta)
        self.compra(cuenta, "10.10")
        self.compra(cuenta, "900", estado="DEVUELTA")
        for n in (1, 2):
            TicketSorteo.objects.create(cuenta=cuenta, campania=self.campania, numero=n)
            self.envio(cuenta)
        TicketSorteo.objects.create(cuenta=cuenta, campania=self.campania, numero=3, estado="ANULADO")
        self.envio(cuenta, estado="RECHAZADA")
        otra = Campania.objects.create(estado="CERRADA")
        CompraSorteo.objects.filter(pk=self.compra(cuenta, "1000").pk).update(campania=otra)
        datos = self.get(self.RUTA).data
        fila = datos["resultados"][0]
        self.assertEqual((fila["monto"], fila["tickets"], fila["pendientes"]), ("260.65", 2, 2))
        self.assertEqual(self.get(self.RUTA, data={"campania": otra.pk}).data["resultados"][0]["monto"], "1000.00")
        ficha = self.get(f"admin/participantes/{cuenta.pk}/").data
        self.assertEqual(len(ficha["tickets"]), 2)
        self.assertEqual(len(ficha["envios"]), 3)
        self.assertEqual(ficha["compras"][0]["aprobada_por"], "a••••@ejemplo.com")

    def test_busqueda_estado_paginacion_y_bajas(self):
        buscada = self.cuenta(cedula="4444444 LP", estado="BLOQUEADA")
        for _ in range(21):
            self.cuenta()
        self.cuenta(estado="BAJA")
        lista = self.get(self.RUTA).data
        self.assertEqual((lista["total"], len(lista["resultados"]), lista["paginas"]), (22, 20, 2))
        self.assertEqual(len(self.get(self.RUTA, data={"pagina": 2}).data["resultados"]), 2)
        for q in ("4444444", buscada.correo):
            self.assertEqual(self.get(self.RUTA, data={"q": q}).data["resultados"][0]["id"], buscada.pk)
        self.assertEqual(self.get(self.RUTA, data={"estado": "BLOQUEADA"}).data["total"], 1)

    def test_directorio_sin_campania_pero_no_una_campania_inexistente(self):
        self.campania.delete()
        self.cuenta()
        datos = self.get(self.RUTA).data
        self.assertIsNone(datos["campania"])
        self.assertEqual(datos["resultados"][0]["monto"], "0.00")
        self.assertEqual(self.get(self.RUTA, data={"campania": "999"}).status_code, 404)

    def test_contactos_y_evidencia_solo_administracion(self):
        cuenta = self.cuenta(correo_verificado_en=timezone.now())
        self.envio(cuenta)
        self.client.force_authenticate(None)
        self.assertEqual(self.get(self.RUTA).status_code, 401)
        local = Empresa.objects.create(nombre="Local", email_contacto="local@ejemplo.com")
        for rol in ("CLIENTE", "VALIDADOR", "CAJERO", "NEGOCIO", "OFICINA", "PORTERO"):
            usuario = Usuario.objects.create_user(f"{rol}@ejemplo.com", rol=rol, empresa=local)
            self.client.force_authenticate(usuario)
            self.assertEqual(self.get(self.RUTA).status_code, 403)
            self.assertEqual(self.get(f"admin/participantes/{cuenta.pk}/").status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertIn("no-store", self.get(self.RUTA)["Cache-Control"])
