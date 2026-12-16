"""El cliente escanea el QR de la factura (foto opcional) y entra a subir facturas con el botón del Wallet."""
import shutil
import tempfile
import uuid
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from django.test import override_settings
from django.utils import timezone

from sorteo import pase, services
from sorteo.models import Campania, CuentaFidelizacion, FacturaEnviada
from sorteo.sesion import llave_wallet
from usuarios.models import Usuario

from .base import SorteoBase
from .test_envios import _png
from .test_tiendas import armar_cuf

HOY = timezone.localdate()
NIT = "1020304025"


class Base(SorteoBase):
    def setUp(self):
        super().setUp()
        carpeta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        ajuste = override_settings(SORTEO_COMPROBANTES_DIR=carpeta)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        Campania.objects.filter(pk=self.campania.pk).update(
            inicio=HOY - timedelta(days=4), cierre=HOY + timedelta(days=20), fecha_sorteo=HOY + timedelta(days=21))
        self.campania.refresh_from_db()
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()

    def subir(self, numero="1001", cuf="", foto=False, sesion=None):
        datos = {"nit_emisor": NIT, "comprobante": numero, "monto": "350", "clave": str(uuid.uuid4()),
                 "fecha_factura": HOY.isoformat(), "cuf": cuf}
        if foto:
            datos["foto"] = _png()
        return self.client.post(f"{self.URL}mi-tarjeta/facturas/", datos, format="multipart",
                                **self.auth(sesion or self.sesion))


class SinFotoTests(Base):
    def test_con_el_qr_escaneado_no_hace_falta_foto(self):
        r = self.subir(numero="1001", cuf=armar_cuf(NIT, 0, 1001))
        self.assertEqual(r.status_code, 201, r.data)
        self.assertFalse(r.data["tiene_foto"])
        self.assertFalse(FacturaEnviada.objects.get().foto)

    def test_a_mano_o_con_un_cuf_que_no_cuadra_la_foto_sigue_siendo_obligatoria(self):
        self.assertEqual(self.subir(numero="1002").data["codigo"], "foto_requerida")
        otro = self.subir(numero="1003", cuf=armar_cuf(NIT, 0, 9999))  # CUF de otra factura
        self.assertEqual(otro.data["codigo"], "foto_requerida")
        self.assertEqual(self.subir(numero="1004", foto=True).status_code, 201)

    def test_recepcion_ve_la_factura_en_impuestos_y_la_aprueba_sin_foto(self):
        cuf = armar_cuf(NIT, 0, 1005)
        self.subir(numero="1005", cuf=cuf)
        validador = Usuario.objects.create_user("recepcion@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR)
        self.client.force_authenticate(validador)
        fila = self.client.get(f"{self.URL}recepcion/bandeja/").data["results"][0]
        enlace = urlparse(fila["enlace_sin"])
        self.assertEqual(enlace.netloc, "siat.impuestos.gob.bo")
        self.assertEqual(parse_qs(enlace.query)["cuf"], [cuf])
        self.assertEqual(self.client.get(f"{self.URL}recepcion/bandeja/{fila['id']}/foto/").status_code, 404)
        # Sin foto, recepción tiene que confirmar que la abrió en el SIN (el CUF se puede calcular sin la factura).
        r = self.post(f"recepcion/bandeja/{fila['id']}/aprobar/")
        self.assertEqual(r.data["codigo"], "verifica_en_sin")
        self.assertEqual(FacturaEnviada.objects.get().estado, "PENDIENTE")
        r = self.post(f"recepcion/bandeja/{fila['id']}/aprobar/", {"verificada_en_sin": True})
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(FacturaEnviada.objects.get().estado, "APROBADA")


class BotonWalletTests(Base):
    def llave(self):
        return llave_wallet(self.cuenta, services.asegurar_codigo(self.cuenta).codigo)

    def entrar(self, llave):
        self.client.force_authenticate(None)
        return self.post("entrar-wallet/", {"llave": llave})

    def test_el_pase_trae_el_boton_y_entra_directo_a_subir_facturas(self):
        estado = pase.estado_tarjeta(self.cuenta, self.campania, "pase-1")
        self.assertIn("/tarjeta/entrar#", estado.enlace_subir)
        llave = estado.enlace_subir.split("#", 1)[1]
        r = self.entrar(llave)
        self.assertEqual(r.status_code, 200, r.data)
        sesion = r.data["sesion"]
        self.assertEqual(self.subir(numero="2001", foto=True, sesion=sesion).status_code, 201)
        self.assertEqual(self.get("mi-tarjeta/", **self.auth(sesion)).status_code, 200)

    def test_con_el_boton_no_cambia_datos_ni_da_de_baja(self):
        sesion = self.entrar(self.llave()).data["sesion"]
        self.assertEqual(self.post("mi-tarjeta/dar-de-baja/", {"confirmacion": "DAR DE BAJA"}, **self.auth(sesion)).status_code, 403)
        self.assertEqual(self.post("mi-tarjeta/datos-cupon/", {"cedula": "999"}, **self.auth(sesion)).status_code, 403)
        self.assertEqual(CuentaFidelizacion.objects.get().estado, "ACTIVA")

    def test_con_el_boton_no_cierra_la_sesion_del_dueno_ni_toca_el_wallet(self):
        sesion = self.entrar(self.llave()).data["sesion"]
        self.assertEqual(self.post("mi-tarjeta/cerrar-sesion/", **self.auth(sesion)).status_code, 204)
        self.assertEqual(self.get("mi-tarjeta/", **self.auth(self.sesion)).status_code, 200)  # el dueño sigue
        self.assertEqual(self.get("mi-tarjeta/", **self.auth(sesion)).status_code, 200)
        self.assertEqual(self.post("mi-tarjeta/google-wallet/", **self.auth(sesion)).status_code, 403)
        self.assertEqual(self.post("mi-tarjeta/apple-wallet/", **self.auth(sesion)).status_code, 403)
        # La sesión completa sí puede cerrar todas.
        self.assertEqual(self.post("mi-tarjeta/cerrar-sesion/", **self.auth(self.sesion)).status_code, 204)
        self.assertEqual(self.get("mi-tarjeta/", **self.auth(self.sesion)).status_code, 401)

    def test_toda_vista_de_titular_rechaza_la_sesion_limitada_salvo_las_marcadas(self):
        from django.urls import get_resolver

        from sorteo.permissions import EsTitular
        abiertas = set()

        def recorrer(patrones):
            for p in patrones:
                if hasattr(p, "url_patterns"):
                    recorrer(p.url_patterns)
                    continue
                vista = getattr(p.callback, "view_class", None)
                if vista and EsTitular in getattr(vista, "permission_classes", []) and getattr(vista, "acepta_sesion_wallet", False):
                    abiertas.add(vista.__name__)
        recorrer(get_resolver().url_patterns)
        self.assertEqual(abiertas, {"MiTarjetaView", "MisFacturasView", "RetirarFacturaView", "CerrarSesionView"})

    def test_la_sesion_del_boton_dura_un_dia(self):
        import time
        from unittest import mock
        sesion = self.entrar(self.llave()).data["sesion"]
        ahora = time.time()
        with mock.patch("django.core.signing.time.time", return_value=ahora + 25 * 3600):
            self.assertEqual(self.get("mi-tarjeta/", **self.auth(sesion)).status_code, 401)
            self.assertEqual(self.get("mi-tarjeta/", **self.auth(self.sesion)).status_code, 200)

    def test_revocar_el_codigo_anula_la_llave_y_una_llave_falsa_no_sirve(self):
        llave = self.llave()
        admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        services.revocar_codigo(self.cuenta.pk, admin, "perdió el celular")
        self.assertEqual(self.entrar(llave).data["codigo"], "enlace_vencido")
        self.assertEqual(self.entrar(llave[:-2] + "xx").data["codigo"], "enlace_vencido")
        self.assertEqual(self.entrar("").data["codigo"], "enlace_vencido")

    def test_cuenta_bloqueada_no_entra(self):
        llave = self.llave()
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(estado="BLOQUEADA")
        self.assertEqual(self.entrar(llave).status_code, 400)

    def test_sin_sorteo_activo_no_hay_boton(self):
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.PAUSADA)
        self.campania.refresh_from_db()
        self.assertEqual(pase.estado_tarjeta(self.cuenta, self.campania, "pase1").enlace_subir, "")
