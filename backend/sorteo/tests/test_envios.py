"""Fase 2: el cliente sube facturas desde su tarjeta y recepción las revisa en la bandeja."""

import shutil
import tempfile
import uuid
from datetime import timedelta
from io import BytesIO

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import override_settings
from django.utils import timezone
from PIL import Image

from empresas.models import Empresa
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, FacturaEnviada, PaseWallet, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase

HOY = timezone.localdate()


def _png(nombre="factura.png"):
    datos = BytesIO()
    Image.new("RGB", (40, 40), "white").save(datos, "PNG")
    return SimpleUploadedFile(nombre, datos.getvalue(), content_type="image/png")


class EnviosTests(SorteoBase):
    def setUp(self):
        super().setUp()
        carpeta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        ajuste = override_settings(SORTEO_COMPROBANTES_DIR=carpeta)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        Campania.objects.filter(pk=self.campania.pk).update(
            nombre="Navidad Paseo", bs_por_punto=300, monto_minimo_compra=50, prefijo_ticket="N",
            inicio=HOY - timedelta(days=4), cierre=HOY + timedelta(days=20), fecha_sorteo=HOY + timedelta(days=21))
        self.campania.refresh_from_db()
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.validador = Usuario.objects.create_user("recepcion@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR)
        mail.outbox.clear()

    # --- ayudas ---
    def subir(self, numero="1001", monto="350", nit="1020304025", clave=None, sesion=None, foto=True):
        datos = {"nit_emisor": nit, "comprobante": numero, "monto": monto, "clave": str(clave or uuid.uuid4()),
                 "fecha_factura": HOY.isoformat()}
        if foto:
            datos["foto"] = _png()
        return self.client.post(f"{self.URL}mi-tarjeta/facturas/", datos, format="multipart",
                                **self.auth(sesion or self.sesion))

    def como(self, usuario):
        self.client.force_authenticate(usuario)

    # --- cliente ---
    def test_el_cliente_sube_una_factura_y_queda_por_revisar_sin_sumar(self):
        r = self.subir()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["estado"], "PENDIENTE")
        self.assertFalse(CompraSorteo.objects.exists())
        self.assertFalse(TicketSorteo.objects.exists())
        envio = FacturaEnviada.objects.get()
        self.assertTrue(envio.foto.name.startswith("envios/"))
        self.assertNotIn("factura", envio.foto.name)  # nombre imposible de adivinar
        lista = self.client.get(f"{self.URL}mi-tarjeta/facturas/", **self.auth(self.sesion))
        self.assertEqual([e["comprobante"] for e in lista.data["results"]], ["1001"])

    def test_reintento_con_la_misma_clave_no_duplica(self):
        clave = uuid.uuid4()
        self.assertEqual(self.subir(clave=clave).status_code, 201)
        r = self.subir(clave=clave)
        self.assertEqual((r.status_code, r.data["ya_enviada"]), (200, True))
        self.assertEqual(FacturaEnviada.objects.count(), 1)

    def test_reglas_al_subir(self):
        self.assertEqual(self.subir(foto=False).status_code, 400)  # sin foto no se puede revisar
        self.assertEqual(self.subir(monto="49").data["codigo"], "monto_menor_al_minimo")
        self.assertEqual(self.subir(nit="12").data["codigo"], "nit_requerido")
        self.assertEqual(self.subir("77").status_code, 201)
        r = self.subir("77")  # la misma factura ya espera revisión
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "ya_en_revision"))

    def test_factura_ya_aprobada_en_el_mostrador_no_se_puede_subir(self):
        codigo = self.client.get(f"{self.URL}mi-tarjeta/", **self.auth(self.sesion)).data["codigo"]
        self.como(self.validador)
        self.post("recepcion/compras/", {"codigo": codigo, "comprobante": "55", "monto": "100",
                                         "nit_emisor": "1020304025", "clave": str(uuid.uuid4()),
                                         "fecha_factura": HOY.isoformat()})
        self.como(None)
        r = self.subir("55")
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "comprobante_repetido"))

    def test_sin_sesion_de_tarjeta_no_sube(self):
        r = self.client.post(f"{self.URL}mi-tarjeta/facturas/", {}, format="multipart")
        self.assertEqual(r.status_code, 401)
        self.como(self.validador)  # un usuario del panel no es titular
        self.assertEqual(self.client.post(f"{self.URL}mi-tarjeta/facturas/", {}, format="multipart").status_code, 403)

    def test_cada_cliente_ve_solo_sus_facturas(self):
        self.subir("1")
        otra = self.activar(correo="otra@ejemplo.com", celular="72222222").data["sesion"]
        lista = self.client.get(f"{self.URL}mi-tarjeta/facturas/", **self.auth(otra))
        self.assertEqual(lista.data["results"], [])

    # --- recepción ---
    def test_recepcion_aprueba_crea_la_compra_y_los_tickets(self):
        envio_id = self.subir("1001", "650").data["id"]
        self.como(self.validador)
        bandeja = self.get("recepcion/bandeja/")
        self.assertEqual(bandeja.data["total"], 1)
        fila = bandeja.data["results"][0]
        self.assertEqual(fila["cliente"], "María G. P.")
        self.assertNotIn("correo", fila)
        self.assertNotIn("celular", fila)
        foto = self.get(f"recepcion/bandeja/{envio_id}/foto/")
        self.assertEqual((foto.status_code, foto["Content-Type"]), (200, "image/png"))
        b"".join(foto.streaming_content)  # leerla entera: .close() sin leer cierra la conexión en Postgres
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["estado"], r.data["tickets_nuevos"]), ("APROBADA", ["N-000001", "N-000002"]))
        compra = CompraSorteo.objects.get()
        self.assertEqual((compra.nit_emisor, compra.comprobante, compra.empresa_id), ("1020304025", "1001", None))
        self.assertEqual(compra.foto.name, FacturaEnviada.objects.get().foto.name)  # la misma foto, sin copiarla
        self.assertTrue([m for m in mail.outbox if "N-000001" in m.body])
        self.assertEqual(self.get("recepcion/bandeja/").data["total"], 0)

    def test_aprobar_dos_veces_suma_una_sola(self):
        envio_id = self.subir("1001", "300").data["id"]
        self.como(self.validador)
        self.assertEqual(self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {}).status_code, 200)
        self.assertEqual(self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {}).status_code, 200)
        self.assertEqual(CompraSorteo.objects.count(), 1)
        self.assertEqual(TicketSorteo.objects.count(), 1)

    def test_recepcion_corrige_el_monto_mirando_la_foto(self):
        envio_id = self.subir("1001", "3500").data["id"]  # el cliente escribió un cero de más
        self.como(self.validador)
        r = self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {"monto": "350"})
        self.assertEqual(r.data["monto"], "350.00")
        self.assertEqual(str(CompraSorteo.objects.get().monto), "350.00")

    def test_rechazo_con_motivo_avisa_al_cliente(self):
        envio_id = self.subir("1001").data["id"]
        self.como(self.validador)
        self.assertEqual(self.post(f"recepcion/bandeja/{envio_id}/rechazar/", {"motivo": "x"}).status_code, 400)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post(f"recepcion/bandeja/{envio_id}/rechazar/", {"motivo": "La foto no se lee"})
        self.assertEqual(r.data["estado"], "RECHAZADA")
        self.assertFalse(CompraSorteo.objects.exists())
        aviso = [m for m in mail.outbox if "no fue aceptada" in m.subject]
        self.assertEqual(aviso[0].to, [self.cuenta.correo])
        self.assertIn("La foto no se lee", aviso[0].body)
        # Una rechazada ya no se aprueba; el cliente puede volver a subirla.
        self.assertEqual(self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {}).status_code, 409)
        self.como(None)
        self.assertEqual(self.subir("1001").status_code, 201)

    def test_subida_a_tiempo_se_aprueba_aunque_la_campania_ya_haya_cerrado(self):
        envio_id = self.subir("1001", "300").data["id"]
        Campania.objects.filter(pk=self.campania.pk).update(cierre=HOY - timedelta(days=1))
        # La compró y la subió hace 2 días, antes del cierre.
        FacturaEnviada.objects.filter(pk=envio_id).update(enviada_en=timezone.now() - timedelta(days=2),
                                                         fecha_factura=HOY - timedelta(days=2))
        self.como(self.validador)
        r = self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {})
        self.assertEqual((r.status_code, r.data["estado"]), (200, "APROBADA"), r.data)
        # Después del cierre, el cliente ya no puede subir nuevas.
        self.como(None)
        self.assertEqual(self.subir("1002").data["codigo"], "sorteo_vencido")

    def test_solo_recepcion_ve_la_bandeja_y_las_fotos(self):
        envio_id = self.subir("1001").data["id"]
        rutas = ["recepcion/bandeja/", f"recepcion/bandeja/{envio_id}/foto/"]
        for ruta in rutas:
            self.como(None)
            self.assertEqual(self.get(ruta).status_code, 401)
            self.assertEqual(self.get(ruta, **self.auth(self.sesion)).status_code, 401)  # el titular tampoco
        cafe = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        for rol, empresa in ((Usuario.Rol.CAJERO, cafe), (Usuario.Rol.NEGOCIO, cafe), (Usuario.Rol.CLIENTE, None)):
            self.como(Usuario.objects.create_user(f"{rol}@x.bo", password="x", rol=rol, empresa=empresa))
            for ruta in rutas:
                self.assertEqual(self.get(ruta).status_code, 403, (rol, ruta))
            self.assertEqual(self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {}).status_code, 403)
        self.assertEqual(FacturaEnviada.objects.get().estado, "PENDIENTE")

    def test_dar_de_baja_borra_las_facturas_sin_revisar_y_su_foto(self):
        self.subir("1001")
        envio = FacturaEnviada.objects.get()
        almacen, nombre = envio.foto.storage, envio.foto.name
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"{self.URL}mi-tarjeta/dar-de-baja/", {"confirmacion": "DAR DE BAJA"},
                                 format="json", **self.auth(self.sesion))
        self.assertEqual(r.status_code, 204)
        self.assertFalse(FacturaEnviada.objects.exists())
        self.assertFalse(almacen.exists(nombre))

    def test_tope_de_facturas_pendientes(self):
        from unittest import mock
        parche = mock.patch("sorteo.envios.MAXIMO_PENDIENTES", 2)
        parche.start()
        self.addCleanup(parche.stop)
        self.subir("1")
        self.subir("2")
        r = self.subir("3")
        self.assertEqual((r.status_code, r.data["codigo"]), (429, "demasiadas_pendientes"))

    # --- integrado del PR #68 (Alan): fecha, retirar y aviso a recepción ---
    def test_la_fecha_de_la_factura_debe_ser_de_la_campania(self):
        datos = {"nit_emisor": "1020304025", "comprobante": "9", "monto": "300", "clave": str(uuid.uuid4()),
                 "fecha_factura": (HOY - timedelta(days=10)).isoformat(), "foto": _png()}
        r = self.client.post(f"{self.URL}mi-tarjeta/facturas/", datos, format="multipart", **self.auth(self.sesion))
        self.assertEqual((r.status_code, r.data["codigo"]), (400, "factura_fuera_de_campania"))

    def test_el_cliente_retira_una_pendiente_y_se_borra_la_foto(self):
        envio_id = self.subir("1001").data["id"]
        envio = FacturaEnviada.objects.get()
        almacen, nombre = envio.foto.storage, envio.foto.name
        otra = self.activar(correo="otra@ejemplo.com", celular="72222222").data["sesion"]
        ruta = f"{self.URL}mi-tarjeta/facturas/{envio_id}/"
        self.assertEqual(self.client.delete(ruta, **self.auth(otra)).status_code, 404)  # no es suya
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(ruta, **self.auth(self.sesion)).status_code, 204)
        self.assertFalse(FacturaEnviada.objects.exists())
        self.assertFalse(almacen.exists(nombre))

    def test_una_revisada_no_se_retira(self):
        envio_id = self.subir("1001").data["id"]
        self.como(self.validador)
        self.post(f"recepcion/bandeja/{envio_id}/aprobar/", {})
        self.como(None)
        r = self.client.delete(f"{self.URL}mi-tarjeta/facturas/{envio_id}/", **self.auth(self.sesion))
        self.assertEqual(r.status_code, 409)

    @override_settings(SORTEO_CORREO_RECEPCION=["recepcion@paseo.bo"], SORTEO_AVISO_RECEPCION_MINUTOS=10)
    def test_aviso_a_recepcion_sin_datos_y_sin_repetir(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.subir("1", "350")
        with self.captureOnCommitCallbacks(execute=True):
            self.subir("2", "777")
        avisos = [m for m in mail.outbox if m.to == ["recepcion@paseo.bo"]]
        self.assertEqual(len(avisos), 1)  # el segundo, dentro de los 10 minutos, no se repite
        self.assertNotIn("María", avisos[0].body)
        self.assertNotIn("350", avisos[0].body)
        self.assertNotIn(self.cuenta.correo, avisos[0].body)


    # --- el pase de Wallet muestra los tickets y las facturas por revisar ---
    def pases_del_cliente(self):
        for plataforma in PaseWallet.Plataforma:
            PaseWallet.objects.create(cuenta=self.cuenta, plataforma=plataforma,
                                      pase_id=f"pw-{plataforma}", estado_sync=PaseWallet.Sync.SINCRONIZADO)
        return self.cuenta.pases.all()

    def test_subir_factura_encola_ambos_pases_sin_publicar(self):
        from unittest import mock

        registros = self.pases_del_cliente()
        otra = CuentaFidelizacion.objects.create(nombres="Otra", apellidos="Persona", correo="otra@ejemplo.com")
        ajeno = PaseWallet.objects.create(cuenta=otra, plataforma="GOOGLE", pase_id="pw-ajeno",
                                         estado_sync=PaseWallet.Sync.SINCRONIZADO)
        clave = uuid.uuid4()
        with mock.patch("sorteo.pase.publicar_google") as google, mock.patch("sorteo.pase.notificar_cambio_apple") as apple:
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.subir(clave=clave).status_code, 201)
            google.assert_not_called()
            apple.assert_not_called()
        self.assertEqual(list(registros.values_list("estado_sync", "version_cambios")),
                         [("PENDIENTE", 1), ("PENDIENTE", 1)])
        # Reenviar la misma petición no crea otro cambio; un pase ajeno tampoco se toca.
        self.assertEqual(self.subir(clave=clave).status_code, 200)
        self.assertEqual(list(registros.values_list("version_cambios", flat=True)), [1, 1])
        ajeno.refresh_from_db()
        self.assertEqual((ajeno.estado_sync, ajeno.version_cambios), ("SINCRONIZADO", 0))

    def test_retirar_factura_encola_ambos_pases(self):
        envio_id = self.subir().data["id"]
        registros = self.pases_del_cliente()
        with self.captureOnCommitCallbacks(execute=True):
            respuesta = self.client.delete(f"{self.URL}mi-tarjeta/facturas/{envio_id}/", **self.auth(self.sesion))
        self.assertEqual(respuesta.status_code, 204)
        self.assertEqual(list(registros.values_list("estado_sync", "version_cambios")),
                         [("PENDIENTE", 1), ("PENDIENTE", 1)])

    def test_rechazar_factura_encola_ambos_pases_una_sola_vez(self):
        envio_id = self.subir().data["id"]
        registros = self.pases_del_cliente()
        self.como(self.validador)
        for _ in range(2):
            with self.captureOnCommitCallbacks(execute=True):
                respuesta = self.post(f"recepcion/bandeja/{envio_id}/rechazar/", {"motivo": "No se lee la foto"})
            self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(list(registros.values_list("estado_sync", "version_cambios")),
                         [("PENDIENTE", 1), ("PENDIENTE", 1)])

    def test_un_envio_revertido_no_deja_un_cambio_encolado(self):
        registros = self.pases_del_cliente()
        with self.assertRaisesMessage(ValueError, "revertir"):
            with transaction.atomic():
                self.assertEqual(self.subir().status_code, 201)
                raise ValueError("revertir")
        self.assertFalse(FacturaEnviada.objects.exists())
        self.assertEqual(list(registros.values_list("estado_sync", "version_cambios")),
                         [("SINCRONIZADO", 0), ("SINCRONIZADO", 0)])

    def test_el_pase_muestra_tickets_y_facturas_por_revisar(self):
        from sorteo import pase

        primera = self.subir("1001", "650").data["id"]
        self.subir("1002", "80")
        self.como(self.validador)
        self.post(f"recepcion/bandeja/{primera}/aprobar/", {})
        estado = pase.estado_tarjeta(self.cuenta, self.campania, "pw-prueba")
        self.assertEqual(estado.puntos, 2)
        self.assertEqual(estado.tickets, ("N-000001", "N-000002"))
        self.assertEqual(estado.pendientes, 1)  # la de Bs 80 sigue por revisar

    def test_republicar_todos_los_pases(self):
        from io import StringIO
        from unittest import mock

        from django.core.management import call_command

        from sorteo.models import PaseWallet

        PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.GOOGLE,
                                  estado_sync=PaseWallet.Sync.SINCRONIZADO)
        salida = StringIO()
        with mock.patch("sorteo.management.commands.sincronizar_pases.Command._vaciar_cola", return_value=0):
            call_command("sincronizar_pases", "--todos", stdout=salida)
        self.assertIn("1 pase(s) en cola", salida.getvalue())
        self.assertEqual(PaseWallet.objects.get().estado_sync, PaseWallet.Sync.PENDIENTE)
