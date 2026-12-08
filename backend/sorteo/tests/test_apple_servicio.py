"""Servicio de actualización de Apple Wallet: lo que hace un iPhone con el pase guardado."""

import io
import json
import zipfile
from datetime import timedelta
from unittest import mock

from django.utils import timezone
from django.utils.http import http_date

from fidelizacion.test_wallet_apple import config_de_prueba
from fidelizacion.wallet_apple import token_autenticacion
from sorteo import pase, services
from sorteo.models import CuentaFidelizacion, DispositivoApple, PaseWallet, RegistroPaseApple
from usuarios.models import Usuario

from .base import SorteoBase

PASS_TYPE = "pass.bo.prueba.sorteo"
DISPOSITIVO = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
PUSH = "ab" * 32


class _APNsFalso:
    """Imita a ClienteAPNs: anota a quién se avisó; los tokens de `muertos` responden «ya no existe»."""

    avisados: list = []
    muertos: set = set()

    def __init__(self, cfg, cliente_http=None):
        pass

    def avisar(self, tokens):
        type(self).avisados.extend(tokens)
        return [t for t in tokens if t in type(self).muertos]


class ServicioAppleTests(SorteoBase):
    def setUp(self):
        super().setUp()
        pase.olvidar_estado_proceso()
        self.addCleanup(pase.olvidar_estado_proceso)
        self.cfg = config_de_prueba(web_service_url="https://ejemplo.bo/api/v1/sorteo/apple")
        _APNsFalso.avisados, _APNsFalso.muertos = [], set()
        for destino, valor in (("sorteo.pase.apple_configurado", mock.Mock(return_value=True)),
                               ("sorteo.pase.wallet_apple.cargar_config", mock.Mock(return_value=self.cfg)),
                               ("sorteo.pase.wallet_apple.ClienteAPNs", _APNsFalso)):
            parche = mock.patch(destino, valor)
            parche.start()
            self.addCleanup(parche.stop)
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.assertEqual(self.post("mi-tarjeta/apple-wallet/", **self.auth(self.sesion)).status_code, 200)
        self.registro = PaseWallet.objects.get(plataforma="APPLE")
        self.serial = self.registro.pase_id

    # --- ayudas -------------------------------------------------------------------------------
    def cabecera(self, serial=None):
        return {"HTTP_AUTHORIZATION": f"ApplePass {token_autenticacion(self.cfg, serial or self.serial)}"}

    def ruta_registro(self, serial=None, pass_type=PASS_TYPE):
        return f"{self.URL}apple/v1/devices/{DISPOSITIVO}/registrations/{pass_type}/{serial or self.serial}"

    def registrar_dispositivo(self, push=PUSH, **extra):
        return self.client.post(self.ruta_registro(), {"pushToken": push}, format="json",
                                **(extra or self.cabecera()))

    def cambiados(self, desde=""):
        consulta = f"?passesUpdatedSince={desde}" if desde else ""
        return self.client.get(f"{self.URL}apple/v1/devices/{DISPOSITIVO}/registrations/{PASS_TYPE}{consulta}")

    def bajar_pase(self, **extra):
        return self.client.get(f"{self.URL}apple/v1/passes/{PASS_TYPE}/{self.serial}", **{**self.cabecera(), **extra})

    # --- registro -----------------------------------------------------------------------------
    def test_el_pase_lleva_la_url_del_servicio_y_su_token(self):
        with zipfile.ZipFile(io.BytesIO(self.bajar_pase().content)) as z:
            datos = json.loads(z.read("pass.json"))
        self.assertEqual(datos["webServiceURL"], "https://ejemplo.bo/api/v1/sorteo/apple")
        self.assertEqual(datos["authenticationToken"], token_autenticacion(self.cfg, self.serial))

    def test_registrar_y_volver_a_registrar(self):
        self.assertEqual(self.registrar_dispositivo().status_code, 201)
        self.assertEqual(self.registrar_dispositivo().status_code, 200)
        self.assertEqual(RegistroPaseApple.objects.count(), 1)
        nuevo = "cd" * 32
        self.assertEqual(self.registrar_dispositivo(push=nuevo).status_code, 200)  # el iPhone renovó su token
        self.assertEqual(DispositivoApple.objects.get().push_token, nuevo)

    def test_sin_token_o_token_ajeno_es_401(self):
        self.assertEqual(self.registrar_dispositivo(HTTP_X_NADA="1").status_code, 401)
        self.assertEqual(self.registrar_dispositivo(HTTP_AUTHORIZATION="ApplePass no-es-el-token").status_code, 401)
        self.assertEqual(self.registrar_dispositivo(**self.cabecera(serial="pw-otro")).status_code, 401)
        self.assertEqual(self.registrar_dispositivo(HTTP_AUTHORIZATION=f"Tarjeta {self.sesion}").status_code, 401)
        self.assertEqual(RegistroPaseApple.objects.count(), 0)

    def test_otro_pass_type_es_404(self):
        resp = self.client.post(self.ruta_registro(pass_type="pass.otro.emisor"), {"pushToken": PUSH},
                                format="json", **self.cabecera())
        self.assertEqual(resp.status_code, 404)

    def test_push_token_invalido_es_400(self):
        self.assertEqual(self.registrar_dispositivo(push="no-hex").status_code, 400)

    def test_cuenta_bloqueada_no_registra_y_recibe_el_pase_anulado(self):
        CuentaFidelizacion.objects.update(estado=CuentaFidelizacion.Estado.BLOQUEADA)
        self.assertEqual(self.registrar_dispositivo().status_code, 401)
        resp = self.bajar_pase()
        self.assertEqual(resp.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(resp.content)) as archivo:
            self.assertIs(json.loads(archivo.read("pass.json"))["voided"], True)

    def test_cuenta_pendiente_no_baja_el_pase(self):
        CuentaFidelizacion.objects.update(estado=CuentaFidelizacion.Estado.PENDIENTE)
        self.assertEqual(self.bajar_pase().status_code, 401)

    def test_olvidar_el_registro(self):
        self.registrar_dispositivo()
        resp = self.client.delete(self.ruta_registro(), **self.cabecera())
        self.assertEqual(resp.status_code, 200)
        self.assertEqual((RegistroPaseApple.objects.count(), DispositivoApple.objects.count()), (0, 0))

    # --- qué cambió y el pase nuevo -----------------------------------------------------------
    def test_lista_de_pases_cambiados(self):
        self.assertEqual(self.cambiados().status_code, 204)  # sin registrar no hay nada
        self.registrar_dispositivo()
        primera = self.cambiados()
        self.assertEqual(primera.status_code, 200)
        self.assertEqual(primera.json()["serialNumbers"], [self.serial])
        marca = primera.json()["lastUpdated"]
        self.assertEqual(self.cambiados(marca).status_code, 204)  # nada nuevo desde entonces
        pase.notificar_cambio_apple(self.cuenta)
        self.assertEqual(self.cambiados(marca).json()["serialNumbers"], [self.serial])
        self.assertEqual(self.cambiados("basura").status_code, 200)  # marca ilegible = todo

    def test_bajar_el_pase_y_304_si_no_cambio(self):
        primera = self.bajar_pase()
        self.assertEqual(primera.status_code, 200)
        self.assertEqual(primera["Content-Type"], "application/vnd.apple.pkpass")
        self.assertEqual(self.bajar_pase(HTTP_IF_MODIFIED_SINCE=primera["Last-Modified"]).status_code, 304)
        PaseWallet.objects.filter(pk=self.registro.pk).update(
            actualizado_en=self.registro.actualizado_en.replace(year=self.registro.actualizado_en.year + 1))
        self.assertEqual(self.bajar_pase(HTTP_IF_MODIFIED_SINCE=primera["Last-Modified"]).status_code, 200)

    def test_bajar_el_pase_sin_token_es_401(self):
        resp = self.client.get(f"{self.URL}apple/v1/passes/{PASS_TYPE}/{self.serial}")
        self.assertEqual(resp.status_code, 401)

    # --- avisos push --------------------------------------------------------------------------
    def test_notificar_avisa_a_los_dispositivos_y_olvida_los_muertos(self):
        self.registrar_dispositivo()
        # Hora anterior fija: en Windows dos timezone.now() seguidos pueden dar el mismo valor.
        antes = timezone.now() - timedelta(seconds=1)
        PaseWallet.objects.filter(pk=self.registro.pk).update(actualizado_en=antes)
        _APNsFalso.muertos = {PUSH}
        pase.notificar_cambio_apple(self.cuenta)
        self.assertEqual(_APNsFalso.avisados, [PUSH])
        self.assertGreater(PaseWallet.objects.get(pk=self.registro.pk).actualizado_en, antes)
        self.assertEqual(DispositivoApple.objects.count(), 0)  # token muerto: se borra

    def test_revocar_el_codigo_avisa_al_iphone_con_el_qr_nuevo(self):
        self.registrar_dispositivo()
        admin = Usuario.objects.create_user("admin", password="x", rol=Usuario.Rol.ADMIN)
        nuevo = services.revocar_codigo(self.cuenta.pk, admin, "prueba")
        pase.resincronizar_si_existe(self.cuenta)
        self.assertEqual(_APNsFalso.avisados, [PUSH])
        with zipfile.ZipFile(io.BytesIO(self.bajar_pase().content)) as z:
            self.assertEqual(json.loads(z.read("pass.json"))["barcodes"][0]["message"], nuevo.codigo)

    def test_sin_dispositivos_no_llama_a_apple(self):
        pase.notificar_cambio_apple(self.cuenta)
        self.assertEqual(_APNsFalso.avisados, [])

    def test_log_del_dispositivo(self):
        resp = self.client.post(f"{self.URL}apple/v1/log", {"logs": ["error de prueba"] * 50}, format="json")
        self.assertEqual(resp.status_code, 200)

    def test_last_modified_es_fecha_http(self):
        self.assertEqual(self.bajar_pase()["Last-Modified"],
                         http_date(PaseWallet.objects.get(pk=self.registro.pk).actualizado_en.timestamp()))
