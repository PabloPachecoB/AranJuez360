"""Compras del sorteo (T1): la caja registra y aprueba; suma solo en el sorteo en curso y dentro de sus fechas."""

import uuid
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from empresas.models import Empresa
from sorteo import compras, services
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, EventoAuditoria, PaseWallet
from usuarios.models import Usuario

from .base import SorteoBase

HOY = timezone.localdate()


@override_settings(SORTEO_REGISTRO_EN_CAJA=True)  # estas pruebas cubren el registro por la caja de un local
class ComprasTests(SorteoBase):
    RUTA = "negocio/compras/"

    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(
            inicio=HOY - timedelta(days=5), cierre=HOY + timedelta(days=10), fecha_sorteo=HOY + timedelta(days=12))
        self.campania.refresh_from_db()
        self.tarjeta = self.activar().data["tarjeta"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        self.tienda = Empresa.objects.create(nombre="Tienda Y", email_contacto="tienda@y.bo")
        self.caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.cafe)
        self.caja_otra = Usuario.objects.create_user(
            "caja@y.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.tienda)
        self.client.force_authenticate(self.caja)

    def comprar(self, comprobante="F-0001", monto="150", clave=None, codigo=None):
        return self.post(self.RUTA, {"codigo": codigo or self.tarjeta["codigo"], "comprobante": comprobante,
                                     "monto": monto, "clave": str(clave or uuid.uuid4())})

    def progreso(self, campania=None):
        return services.calcular_progreso(
            services.total_aprobado(self.cuenta, campania or self.campania), (campania or self.campania).bs_por_punto)

    # --- el criterio de terminado de T1 ---
    def test_150_mas_80_dan_1_punto_y_30_de_sobrante(self):
        self.assertEqual(self.comprar("F-1", "150").status_code, 201)
        resp = self.comprar("F-2", "80")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual((resp.data["progreso"]["puntos"], resp.data["progreso"]["sobrante"]), (1, "30.00"))
        self.assertEqual(resp.data["progreso"]["participaciones"], 1)
        self.assertEqual(resp.data["nombre"], "María G. P.")  # la caja nunca ve correo ni celular
        self.assertNotIn("correo", resp.data)
        self.client.force_authenticate(None)  # el cliente ve el punto en su tarjeta
        tarjeta = self.get("mi-tarjeta/", **self.auth(self.activar_sesion())).data
        self.assertEqual(tarjeta["progreso"]["puntos"], 1)

    def activar_sesion(self):
        from sorteo.sesion import emitir_sesion
        return emitir_sesion(self.cuenta)

    def test_devolver_resta_y_anula_la_participacion(self):
        self.comprar("F-1", "150")
        compra = CompraSorteo.objects.get(pk=self.comprar("F-2", "80").data["id"])
        resp = self.post(f"compras/{compra.pk}/devolver/", {"motivo": "El cliente devolvió el producto"})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["estado"], "DEVUELTA")
        self.assertEqual((self.progreso()["puntos"], self.progreso()["total_aprobado"]), (0, "150.00"))
        self.assertTrue(EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.COMPRA_DEVUELTA).exists())
        # Devolver de nuevo no cambia nada; sin motivo no se puede.
        self.assertEqual(self.post(f"compras/{compra.pk}/devolver/", {"motivo": "otra vez"}).status_code, 200)
        nueva = self.comprar("F-3", "20").data["id"]
        self.assertEqual(self.post(f"compras/{nueva}/devolver/", {"motivo": ""}).status_code, 400)

    # --- pausa, fechas y cambio de sorteo ---
    def test_en_pausa_no_suma(self):
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.PAUSADA)
        resp = self.comprar()
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "sorteo_en_pausa"))
        self.assertIn("las facturas no suman tickets", str(resp.data["detail"]))
        self.assertFalse(CompraSorteo.objects.exists())

    def test_sin_sorteo_cerrado_no_suma(self):
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        resp = self.comprar()
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "sin_sorteo"))

    def test_fuera_de_fechas_no_suma(self):
        Campania.objects.filter(pk=self.campania.pk).update(cierre=HOY - timedelta(days=1))
        self.assertEqual(self.comprar().data["codigo"], "sorteo_vencido")  # aunque el trabajador aún no lo cerró
        Campania.objects.filter(pk=self.campania.pk).update(inicio=HOY + timedelta(days=1), cierre=None)
        self.assertEqual(self.comprar().data["codigo"], "sorteo_no_empezo")
        self.assertFalse(CompraSorteo.objects.exists())

    def test_el_sorteo_siguiente_empieza_en_cero_con_su_regla(self):
        self.comprar("F-1", "450")
        self.assertEqual(self.progreso()["puntos"], 2)
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        nuevo = Campania.objects.create(estado=Campania.Estado.ACTIVA, bs_por_punto=500)
        self.assertEqual(self.progreso(nuevo)["puntos"], 0)  # el sobrante no pasa al siguiente
        self.comprar("F-2", "600")
        self.assertEqual((self.progreso(nuevo)["puntos"], self.progreso(nuevo)["sobrante"]), (1, "100.00"))
        self.assertEqual(self.progreso()["puntos"], 2)  # el sorteo anterior queda igual para la auditoría
        self.assertEqual(CompraSorteo.objects.get(comprobante="F-2").campania, nuevo)

    def test_no_se_devuelve_una_compra_de_un_sorteo_cerrado(self):
        compra = self.comprar().data["id"]
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        resp = self.post(f"compras/{compra}/devolver/", {"motivo": "tarde"})
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "sorteo_cerrado"))

    # --- duplicados ---
    def test_misma_clave_cuenta_una_vez(self):
        clave = uuid.uuid4()
        primera = self.comprar(clave=clave)
        segunda = self.comprar(clave=clave)  # doble clic o reintento tras un corte de red
        self.assertEqual((primera.status_code, segunda.status_code), (201, 200))
        self.assertTrue(segunda.data["ya_registrada"])
        self.assertEqual(primera.data["id"], segunda.data["id"])
        self.assertEqual(CompraSorteo.objects.count(), 1)

    def test_mismo_comprobante_en_el_mismo_local(self):
        self.comprar(" f-0001 ")
        resp = self.comprar("F-0001")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "comprobante_repetido"))
        self.client.force_authenticate(self.caja_otra)  # otro local puede tener su propio F-0001
        self.assertEqual(self.comprar("F-0001").status_code, 201)

    def test_un_ticket_devuelto_se_puede_volver_a_registrar_bien(self):
        mal = self.comprar("F-0001", "150").data["id"]  # la caja escribió 150 en vez de 1500
        self.assertEqual(self.post(f"compras/{mal}/devolver/", {"motivo": "monto mal escrito"}).status_code, 200)
        resp = self.comprar("F-0001", "1500")
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(self.comprar("F-0001", "1500").data["codigo"], "comprobante_repetido")  # dos aprobadas, no

    def test_si_pausan_el_sorteo_mientras_la_caja_confirma_no_entra(self):
        real = compras.sorteo_que_acepta_compras
        llamadas = []

        def sorteo_viejo(dia=None):
            # La primera revisión ve el sorteo en curso; justo después el admin lo pausa.
            llamadas.append(1)
            if len(llamadas) == 1:
                campania = real(dia)
                Campania.objects.filter(pk=campania.pk).update(estado=Campania.Estado.PAUSADA)
                return campania
            return real(dia)

        with mock.patch.object(compras, "sorteo_que_acepta_compras", side_effect=sorteo_viejo):
            resp = self.comprar("F-0001")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "sorteo_en_pausa"))
        self.assertFalse(CompraSorteo.objects.exists())

    def test_si_bloquean_la_cuenta_mientras_la_caja_confirma_no_entra(self):
        real = services.resolver_codigo

        def cuenta_vieja(codigo):
            cuenta = real(codigo)
            CuentaFidelizacion.objects.filter(pk=cuenta.pk).update(estado=CuentaFidelizacion.Estado.BLOQUEADA)
            return cuenta

        with mock.patch.object(services, "resolver_codigo", side_effect=cuenta_vieja):
            resp = self.comprar("F-0001")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (404, "qr_invalido"))
        self.assertFalse(CompraSorteo.objects.exists())

    def test_dos_peticiones_a_la_vez_con_la_misma_clave(self):
        """La segunda pasa la revisión previa (la primera aún no se guardó) y choca con la restricción única."""
        clave = uuid.uuid4()
        self.comprar(clave=clave)
        real = compras._previa
        with mock.patch.object(compras, "_previa", side_effect=[None, real(clave)]):
            resp = self.comprar(clave=clave)
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(CompraSorteo.objects.count(), 1)
        self.assertEqual(self.progreso()["total_aprobado"], "150.00")

    def test_clave_de_otro_local_no_revela_su_compra(self):
        clave = uuid.uuid4()
        self.comprar(clave=clave)
        self.client.force_authenticate(self.caja_otra)
        resp = self.comprar("T-9", clave=clave)
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "clave_repetida"))
        self.assertNotIn("comprobante", resp.data)

    # --- datos inválidos ---
    def test_montos_invalidos(self):
        for monto in ("0", "-5", "abc", "100000.01", "10.555", "NaN", "Infinity"):
            resp = self.comprar(f"F-{monto}", monto)
            self.assertEqual((resp.status_code, resp.data["codigo"]), (400, "monto_invalido"), monto)
        self.assertEqual(self.comprar("F-coma", "80,50").data["monto"], "80.50")

    def test_tarjeta_revocada_o_inexistente(self):
        services.revocar_codigo(self.cuenta.pk, None, "perdida")
        resp = self.comprar()  # el código viejo
        self.assertEqual((resp.status_code, resp.data["codigo"]), (404, "qr_invalido"))
        self.assertEqual(self.comprar(codigo="PA-ZZZZZZ").status_code, 404)
        self.assertFalse(CompraSorteo.objects.exists())

    # --- permisos y aislamiento ---
    def test_quien_puede_registrar(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.comprar().status_code, 401)
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        cliente = Usuario.objects.create_user("c@x.bo", password="x", rol=Usuario.Rol.CLIENTE)
        sin_empresa = Usuario.objects.create_user("n@x.bo", password="x", rol=Usuario.Rol.NEGOCIO)
        oficina = Empresa.objects.create(nombre="Oficina", email_contacto="o@x.bo", tipo=Empresa.Tipo.OFICINA)
        de_oficina = Usuario.objects.create_user("o@x.bo", password="x", rol=Usuario.Rol.NEGOCIO, empresa=oficina)
        inactiva = Empresa.objects.create(nombre="Cerrada", email_contacto="z@x.bo", activo=False)
        de_inactiva = Usuario.objects.create_user("z@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=inactiva)
        for usuario in (admin, cliente, sin_empresa, de_oficina, de_inactiva):
            self.client.force_authenticate(usuario)
            self.assertEqual(self.comprar().status_code, 403, usuario.email)
        self.client.force_authenticate(None)
        # La sesión de una tarjeta (cliente) no sirve en la caja.
        self.assertIn(self.get(self.RUTA, **self.auth(self.activar_sesion())).status_code, (401, 403))

    def test_cada_local_ve_y_devuelve_solo_lo_suyo(self):
        propia = self.comprar("F-1").data["id"]
        self.client.force_authenticate(self.caja_otra)
        self.comprar("T-1", "40")
        self.assertEqual([c["comprobante"] for c in self.get(self.RUTA).data["results"]], ["T-1"])
        resp = self.post(f"compras/{propia}/devolver/", {"motivo": "intento ajeno"})
        self.assertEqual(resp.status_code, 404)  # ni siquiera confirma que existe
        self.assertEqual(CompraSorteo.objects.get(pk=propia).estado, CompraSorteo.Estado.APROBADA)

    def test_el_admin_puede_devolver_cualquiera(self):
        compra = self.comprar().data["id"]
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(admin)
        resp = self.post(f"compras/{compra}/devolver/", {"motivo": "Ticket anulado por el local"})
        self.assertEqual((resp.status_code, resp.data["estado"]), (200, "DEVUELTA"))

    # --- Wallet y auditoría ---
    def test_el_pase_se_marca_para_actualizar_fuera_de_la_peticion(self):
        pase = PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.GOOGLE,
                                         pase_id="pw-c1", estado_sync=PaseWallet.Sync.SINCRONIZADO)
        with mock.patch("sorteo.pase.publicar_google") as publicar, self.captureOnCommitCallbacks(execute=True):
            resp = self.comprar()
        publicar.assert_not_called()  # nunca se llama a Google dentro de la petición
        pase.refresh_from_db()
        self.assertEqual(pase.estado_sync, PaseWallet.Sync.PENDIENTE)
        self.assertEqual(resp.data["wallet"], "pendiente")  # el cambio y la cola se confirman juntos
        self.assertEqual(self.get(self.RUTA).data["results"][0]["wallet"], "pendiente")

    def test_el_pase_muestra_los_puntos_nuevos(self):
        from sorteo import pase
        self.comprar("F-1", "150")
        self.comprar("F-2", "80")
        estado = pase.estado_tarjeta(self.cuenta, self.campania, "pw-x")
        self.assertEqual((estado.puntos, estado.faltan_bs), (1, 170))

    # --- foto del ticket: carpeta privada, solo el admin o el local ---
    def _png(self, nombre="ticket.png", ancho=20):
        from io import BytesIO

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        datos = BytesIO()
        Image.new("RGB", (ancho, 20), "white").save(datos, "PNG")
        return SimpleUploadedFile(nombre, datos.getvalue(), content_type="image/png")

    def comprar_con_foto(self, foto, comprobante="F-FOTO"):
        return self.client.post(f"{self.URL}{self.RUTA}", {
            "codigo": self.tarjeta["codigo"], "comprobante": comprobante, "monto": "50",
            "clave": str(uuid.uuid4()), "foto": foto}, format="multipart")

    def test_foto_privada_del_comprobante(self):
        import tempfile

        from django.conf import settings
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as carpeta, override_settings(SORTEO_COMPROBANTES_DIR=carpeta):
            resp = self.comprar_con_foto(self._png())
            self.assertEqual(resp.status_code, 201, resp.data)
            self.assertTrue(resp.data["tiene_foto"])
            compra = CompraSorteo.objects.get()
            self.assertTrue(compra.foto.path.startswith(carpeta))  # fuera de la carpeta pública
            self.assertNotIn(str(settings.MEDIA_ROOT), compra.foto.path)
            self.assertNotIn("ticket", compra.foto.name)  # nombre imposible de adivinar
            ruta = f"compras/{compra.pk}/foto/"
            foto = self.get(ruta)
            self.assertEqual((foto.status_code, foto["Content-Type"]), (200, "image/png"))
            # Leerla entera (no .close()): cerrar sin leer dispara request_finished y en Postgres cierra la conexión de la prueba.
            b"".join(foto.streaming_content)
            self.client.force_authenticate(self.caja_otra)
            self.assertEqual(self.get(ruta).status_code, 404)  # otro local: ni confirma que existe
            self.client.force_authenticate(None)
            self.assertEqual(self.get(ruta).status_code, 401)
            self.client.force_authenticate(Usuario.objects.create_user("a@p.bo", password="x", rol=Usuario.Rol.ADMIN))
            b"".join(self.get(ruta).streaming_content)

    def test_foto_invalida(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        falsa = SimpleUploadedFile("ticket.png", b"esto no es una imagen", content_type="image/png")
        resp = self.comprar_con_foto(falsa)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("foto", resp.data)
        with mock.patch("paseo_erp.validadores.MAX_ANCHO", 10):
            self.assertEqual(self.comprar_con_foto(self._png(ancho=30), "F-GRANDE").status_code, 400)
        self.assertFalse(CompraSorteo.objects.exists())

    def test_auditoria_de_la_aprobacion(self):
        self.comprar("F-7", "99.90")
        evento = EventoAuditoria.objects.get(tipo=EventoAuditoria.Tipo.COMPRA_APROBADA)
        self.assertEqual(evento.actor, self.caja)
        self.assertIn("F-7", evento.detalle)
        compra = CompraSorteo.objects.get()
        self.assertEqual((compra.monto, compra.empresa, compra.aprobada_por), (Decimal("99.90"), self.cafe, self.caja))
