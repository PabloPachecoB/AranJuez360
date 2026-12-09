"""Canje de facturas en recepción: recepción del Paseo valida cada factura (local, número, fecha y monto).

Reglas de la campaña navideña: Bs 300 por ticket, facturas acumulables desde Bs 50, solo las de la campaña,
una cuenta por persona de recepción y la caja de los locales ya no registra.
"""

import uuid
from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import CommandError, call_command
from django.utils import timezone

from empresas.models import Empresa
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, EventoCampania, PaseWallet
from sorteo.sesion import emitir_sesion
from usuarios.models import Usuario

from .base import SorteoBase

HOY = timezone.localdate()


class RecepcionBase(SorteoBase):
    RUTA = "recepcion/compras/"

    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(
            bs_por_punto=300, inicio=HOY - timedelta(days=5), cierre=HOY + timedelta(days=10),
            fecha_sorteo=HOY + timedelta(days=12))
        self.campania.refresh_from_db()
        self.tarjeta = self.activar().data["tarjeta"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        self.tienda = Empresa.objects.create(nombre="Tienda Y", email_contacto="tienda@y.bo")
        self.recepcion = Usuario.objects.create_user(
            "ana@paseo.bo", email="ana@paseo.bo", password="x", rol=Usuario.Rol.RECEPCION, first_name="Ana", last_name="Rojas")
        self.recepcion_tarde = Usuario.objects.create_user(
            "luis@paseo.bo", email="luis@paseo.bo", password="x", rol=Usuario.Rol.RECEPCION, first_name="Luis", last_name="Paz")
        self.client.force_authenticate(self.recepcion)

    def canjear(self, comprobante="001-123", monto="100", negocio=None, fecha=None, clave=None, codigo=None,
                **extra):
        datos = {"codigo": codigo or self.tarjeta["codigo"], "comprobante": comprobante, "monto": monto,
                 "negocio": (negocio or self.cafe).pk, "fecha_factura": (fecha or HOY).isoformat(),
                 "clave": str(clave or uuid.uuid4()), **extra}
        return self.post(self.RUTA, {k: v for k, v in datos.items() if v is not None})


class CanjeTests(RecepcionBase):
    # --- el ejemplo acordado ---
    def test_bs_300_por_ticket_con_saldo_a_favor(self):
        """Bs 730 en tres facturas → 2 tickets y Bs 130 a favor; con 2 facturas más (Bs 340) → 3 y Bs 170."""
        for comprobante, monto in (("A-1", "400"), ("A-2", "200"), ("A-3", "130")):
            self.assertEqual(self.canjear(comprobante, monto).status_code, 201)
        self.assertEqual(self.canjear("001-123", "100").status_code, 201)
        resp = self.canjear("554", "240", negocio=self.tienda)
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual((resp.data["progreso"]["puntos"], resp.data["progreso"]["sobrante"]), (3, "170.00"))
        self.assertEqual(resp.data["progreso"]["faltan"], "130.00")

    def test_queda_el_local_la_fecha_y_quien_lo_valido(self):
        ayer = HOY - timedelta(days=1)
        resp = self.canjear("f-0001 ", "150", negocio=self.tienda, fecha=ayer)
        self.assertEqual(resp.status_code, 201, resp.data)
        compra = CompraSorteo.objects.get()
        self.assertEqual((compra.empresa, compra.fecha_factura, compra.aprobada_por, compra.comprobante),
                         (self.tienda, ayer, self.recepcion, "F-0001"))
        self.assertEqual((resp.data["negocio"], resp.data["fecha_factura"], resp.data["registrada_por"]),
                         ("Tienda Y", ayer.isoformat(), "Ana Rojas"))
        self.assertEqual(resp.data["nombre"], "María G. P.")  # recepción no ve correo ni celular
        self.assertNotIn("correo", resp.data)
        self.assertNotIn("celular", resp.data)

    # --- reglas de la factura ---
    def test_monto_minimo_de_50(self):
        resp = self.canjear("M-1", "49.99")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (400, "monto_minimo"))
        self.assertIn("Bs 50", resp.data["detail"])
        self.assertEqual(self.canjear("M-2", "50").status_code, 201)

    def test_minimo_configurable(self):
        with self.settings(SORTEO_FACTURA_MINIMA="80"):
            self.assertEqual(self.canjear("M-1", "79").data["codigo"], "monto_minimo")
        with self.settings(SORTEO_FACTURA_MINIMA="roto"):  # un valor mal escrito vuelve a 50, nunca a 0
            self.assertEqual(self.canjear("M-2", "10").data["codigo"], "monto_minimo")

    def test_solo_facturas_de_la_campania(self):
        antes = self.canjear("F-1", fecha=self.campania.inicio - timedelta(days=1))
        self.assertEqual((antes.status_code, antes.data["codigo"]), (400, "factura_fuera_de_campania"))
        futura = self.canjear("F-2", fecha=HOY + timedelta(days=1))
        self.assertEqual((futura.status_code, futura.data["codigo"]), (400, "fecha_invalida"))
        self.assertEqual(self.canjear("F-3", fecha=self.campania.inicio).status_code, 201)
        self.assertEqual(CompraSorteo.objects.count(), 1)

    def test_fecha_y_local_son_obligatorios(self):
        sin_fecha = self.post(self.RUTA, {"codigo": self.tarjeta["codigo"], "comprobante": "X-1", "monto": "100",
                                          "negocio": self.cafe.pk, "clave": str(uuid.uuid4())})
        self.assertEqual(sin_fecha.status_code, 400)
        self.assertIn("fecha_factura", str(sin_fecha.data))
        sin_local = self.post(self.RUTA, {"codigo": self.tarjeta["codigo"], "comprobante": "X-1", "monto": "100",
                                          "fecha_factura": HOY.isoformat(), "clave": str(uuid.uuid4())})
        self.assertEqual(sin_local.status_code, 400)
        self.assertFalse(CompraSorteo.objects.exists())

    def test_local_que_no_emite_facturas(self):
        oficina = Empresa.objects.create(nombre="Oficina", email_contacto="o@x.bo", tipo=Empresa.Tipo.OFICINA)
        cerrada = Empresa.objects.create(nombre="Cerrada", email_contacto="z@x.bo", activo=False)
        for empresa in (oficina, cerrada):
            resp = self.canjear(negocio=empresa)
            self.assertEqual((resp.status_code, resp.data["codigo"]), (400, "negocio_invalido"), empresa.nombre)
        resp = self.post(self.RUTA, {"codigo": self.tarjeta["codigo"], "comprobante": "X", "monto": "100",
                                     "negocio": 99999, "fecha_factura": HOY.isoformat(), "clave": str(uuid.uuid4())})
        self.assertEqual(resp.data["codigo"], "negocio_invalido")

    # --- la misma factura no se usa dos veces ---
    def test_misma_factura_del_mismo_local_no_se_canjea_dos_veces(self):
        self.assertEqual(self.canjear("001-123").status_code, 201)
        self.client.force_authenticate(self.recepcion_tarde)  # aunque la atienda otra persona
        resp = self.canjear("001-123 ")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "comprobante_repetido"))
        self.assertIn("Café X", resp.data["detail"])
        # El mismo número en otro local es otra factura.
        self.assertEqual(self.canjear("001-123", negocio=self.tienda).status_code, 201)

    def test_misma_clave_cuenta_una_vez_y_no_se_revela_a_otra_persona(self):
        clave = uuid.uuid4()
        self.assertEqual(self.canjear(clave=clave).status_code, 201)
        otra_vez = self.canjear(clave=clave)
        self.assertEqual((otra_vez.status_code, otra_vez.data["ya_registrada"]), (200, True))
        self.client.force_authenticate(self.recepcion_tarde)
        ajena = self.canjear("Z-9", clave=clave)
        self.assertEqual((ajena.status_code, ajena.data["codigo"]), (409, "clave_repetida"))
        self.assertNotIn("comprobante", ajena.data)
        self.assertEqual(CompraSorteo.objects.count(), 1)

    # --- anular ---
    def test_recepcion_anula_cualquier_factura(self):
        compra = self.canjear("A-1", "300").data["id"]
        self.client.force_authenticate(self.recepcion_tarde)
        resp = self.post(f"compras/{compra}/devolver/", {"motivo": "Monto mal escrito"})
        self.assertEqual((resp.status_code, resp.data["estado"]), (200, "DEVUELTA"))
        compra = CompraSorteo.objects.get(pk=compra)
        self.assertEqual(compra.devuelta_por, self.recepcion_tarde)
        # Anulada, la misma factura se puede volver a canjear bien.
        self.assertEqual(self.canjear("A-1", "300").status_code, 201)

    def test_el_pase_se_pone_en_cola(self):
        pase = PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.GOOGLE,
                                         pase_id="x.1", estado_sync=PaseWallet.Sync.SINCRONIZADO)
        with self.captureOnCommitCallbacks(execute=True):
            self.canjear()
        pase.refresh_from_db()
        self.assertEqual(pase.estado_sync, PaseWallet.Sync.PENDIENTE)

    # --- lo que ve recepción ---
    def test_lista_de_canjes_y_filtro_por_cliente(self):
        self.canjear("C-1")
        otro = self.activar(correo="otro@ejemplo.com", celular="71234568").data["tarjeta"]["codigo"]
        self.canjear("C-2", codigo=otro)
        self.assertEqual([c["comprobante"] for c in self.get(self.RUTA).data["results"]], ["C-2", "C-1"])
        resp = self.get(f"{self.RUTA}?codigo={self.tarjeta['codigo']}")
        self.assertEqual([c["comprobante"] for c in resp.data["results"]], ["C-1"])

    def test_lista_de_locales_sin_oficinas_ni_cerrados(self):
        Empresa.objects.create(nombre="Oficina", email_contacto="o@x.bo", tipo=Empresa.Tipo.OFICINA)
        Empresa.objects.create(nombre="Cerrada", email_contacto="z@x.bo", activo=False)
        resp = self.get("recepcion/negocios/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([n["nombre"] for n in resp.data["results"]], ["Café X", "Tienda Y"])
        self.assertEqual(set(resp.data["results"][0]), {"id", "nombre"})  # sin correos ni datos de contacto
        self.assertEqual(resp.data["factura_minima"], "50")
        self.assertEqual(resp["Cache-Control"], "no-store")


class PermisosRecepcionTests(RecepcionBase):
    def test_quien_puede_canjear(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.canjear().status_code, 401)
        self.assertEqual(self.get("recepcion/negocios/").status_code, 401)
        otros = [
            Usuario.objects.create_user("c@x.bo", password="x", rol=Usuario.Rol.CLIENTE),
            Usuario.objects.create_user("p@x.bo", password="x", rol=Usuario.Rol.PORTERO),
            Usuario.objects.create_user("n@x.bo", password="x", rol=Usuario.Rol.NEGOCIO, empresa=self.cafe),
            Usuario.objects.create_user("k@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.cafe),
        ]
        for usuario in otros:
            self.client.force_authenticate(usuario)
            self.assertEqual(self.canjear().status_code, 403, usuario.email)
            self.assertEqual(self.get("recepcion/negocios/").status_code, 403, usuario.email)
            self.assertEqual(self.get(self.RUTA).status_code, 403, usuario.email)
        self.assertFalse(CompraSorteo.objects.exists())
        # La sesión de una tarjeta (cliente) no sirve en recepción.
        self.client.force_authenticate(None)
        self.assertIn(self.get(self.RUTA, **self.auth(emitir_sesion(self.cuenta))).status_code, (401, 403))

    def test_el_admin_tambien_puede(self):
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(admin)
        self.assertEqual(self.canjear().status_code, 201)

    def test_la_caja_del_local_ya_no_registra(self):
        caja = Usuario.objects.create_user("k@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.cafe)
        self.canjear("R-1")  # canje de recepción a nombre del Café
        self.client.force_authenticate(caja)
        resp = self.post("negocio/compras/", {"codigo": self.tarjeta["codigo"], "comprobante": "K-1",
                                              "monto": "100", "clave": str(uuid.uuid4())})
        self.assertEqual((resp.status_code, resp.data["codigo"]), (403, "canje_en_recepcion"))
        self.assertEqual(CompraSorteo.objects.count(), 1)
        # Pero sigue viendo las facturas de su local que canjeó recepción.
        self.assertEqual([c["comprobante"] for c in self.get("negocio/compras/").data["results"]], ["R-1"])

    def test_otro_local_no_ve_ni_anula_las_facturas_ajenas(self):
        compra = self.canjear("R-1", negocio=self.cafe).data["id"]
        caja_tienda = Usuario.objects.create_user("t@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.tienda)
        self.client.force_authenticate(caja_tienda)
        self.assertEqual(self.get("negocio/compras/").data["results"], [])
        self.assertEqual(self.post(f"compras/{compra}/devolver/", {"motivo": "intento ajeno"}).status_code, 404)

    def test_resolver_tarjeta(self):
        resp = self.get(f"resolver/{self.tarjeta['codigo']}/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["nombre"], "María G. P.")
        self.assertNotIn("correo", resp.data)


class CuentasRecepcionTests(RecepcionBase):
    URL_ADMIN = "/api/v1/admin/recepcion/"

    def test_el_admin_crea_una_cuenta_por_persona(self):
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(admin)
        mail.outbox.clear()  # el código de verificación del cliente de setUp
        resp = self.client.post(self.URL_ADMIN, {"first_name": "Carla", "last_name": "Mena",
                                                 "email": "Carla@Paseo.bo"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.data)
        nueva = Usuario.objects.get(email="carla@paseo.bo")
        self.assertEqual((nueva.rol, nueva.debe_cambiar_password), (Usuario.Rol.RECEPCION, True))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("tickets del sorteo", mail.outbox[0].body)
        lista = self.client.get(self.URL_ADMIN).data
        filas = lista["results"] if isinstance(lista, dict) else lista
        self.assertEqual(sorted(u["email"] for u in filas), ["ana@paseo.bo", "carla@paseo.bo", "luis@paseo.bo"])

    def test_solo_el_admin(self):
        self.assertEqual(self.client.get(self.URL_ADMIN).status_code, 403)  # recepción no crea cuentas
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.URL_ADMIN).status_code, 401)


class CambiarBsPorTicketTests(RecepcionBase):
    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(bs_por_punto=200)
        self.campania.refresh_from_db()
        self.canjear("A-1", "730")
        self.pase = PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.GOOGLE,
                                              pase_id="x.1", estado_sync=PaseWallet.Sync.SINCRONIZADO)

    def cambiar(self, *args):
        salida = StringIO()
        call_command("cambiar_bs_por_ticket", *args, stdout=salida)
        return salida.getvalue()

    def test_sin_confirmar_no_cambia_nada(self):
        salida = self.cambiar("300", "--motivo", "Campaña navideña")
        self.assertIn("1 cliente", salida)
        self.campania.refresh_from_db()
        self.assertEqual(self.campania.bs_por_punto, 200)
        self.assertFalse(EventoCampania.objects.filter(tipo=EventoCampania.Tipo.REGLA_CAMBIADA).exists())

    def test_confirmado_recalcula_y_deja_rastro(self):
        self.assertEqual(self.tarjeta_progreso()["puntos"], 3)  # Bs 730 con 200
        self.cambiar("300", "--motivo", "Reunión campaña navideña", "--confirmar")
        self.campania.refresh_from_db()
        self.assertEqual(self.campania.bs_por_punto, 300)
        progreso = self.tarjeta_progreso()
        self.assertEqual((progreso["puntos"], progreso["sobrante"]), (2, "130.00"))
        evento = EventoCampania.objects.get(tipo=EventoCampania.Tipo.REGLA_CAMBIADA)
        self.assertIn("Reunión campaña navideña", evento.detalle)
        self.assertIn("300", evento.detalle)
        self.pase.refresh_from_db()
        self.assertEqual(self.pase.estado_sync, PaseWallet.Sync.PENDIENTE)
        self.assertEqual(CompraSorteo.objects.count(), 1)  # las compras se conservan

    def tarjeta_progreso(self):
        self.client.force_authenticate(None)
        return self.get("mi-tarjeta/", **self.auth(emitir_sesion(self.cuenta))).data["progreso"]

    def test_errores(self):
        for args in (["0", "--motivo", "algo largo"], ["abc", "--motivo", "algo largo"],
                     ["300", "--motivo", "no"]):
            with self.assertRaises(CommandError):
                self.cambiar(*args)
        Campania.objects.update(estado=Campania.Estado.CERRADA)
        with self.assertRaises(CommandError):
            self.cambiar("300", "--motivo", "Campaña navideña", "--confirmar")
