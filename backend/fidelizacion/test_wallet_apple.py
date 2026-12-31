import datetime
import hashlib
import io
import json
import tempfile
import zipfile
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
from django.test import SimpleTestCase
from PIL import Image

from .wallet_apple import (
    IMAGENES,
    TIPO_CONTENIDO,
    ClienteAPNs,
    ConfigApple,
    cargar_config,
    contenido_pase,
    generar_pkpass,
    token_autenticacion,
)
from .wallet_google import EstadoTarjeta, WalletNoConfigurado

ESTADO = EstadoTarjeta(codigo="PA-TEST01", puntos=6, participaciones=6, faltan_bs=70, pendientes=2,
                       fecha_sorteo="20 dic", primer_nombre="María José", pase_id="pw-abc123",
                       bs_por_punto="200")


def _certificado(nombre: str, llave, emisor_llave=None, emisor_nombre=None) -> x509.Certificate:
    sujeto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nombre)])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    return (x509.CertificateBuilder()
            .subject_name(sujeto).issuer_name(emisor_nombre or sujeto)
            .public_key(llave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(ahora - datetime.timedelta(days=1))
            .not_valid_after(ahora + datetime.timedelta(days=30))
            .sign(emisor_llave or llave, hashes.SHA256()))


def material_de_prueba():
    """Llave + certificado del pase firmado por un «WWDR» de prueba (no son certificados de Apple)."""
    llave_wwdr = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    wwdr = _certificado("WWDR de prueba", llave_wwdr)
    llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    cert = _certificado("Pass Type ID: pass.bo.prueba.sorteo", llave, llave_wwdr, wwdr.subject)
    return llave, cert, wwdr


_LLAVE, _CERT, _WWDR = material_de_prueba()


def config_de_prueba(**extra) -> ConfigApple:
    datos = dict(pass_type_id="pass.bo.prueba.sorteo", team_id="ABCDE12345", certificado=_CERT, llave=_LLAVE,
                 wwdr=_WWDR, imagenes={"icon.png": b"\x89PNG-prueba"}, secreto_tokens=b"secreto-de-prueba")
    datos.update(extra)
    return ConfigApple(**datos)


def _abrir(pkpass: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(pkpass)) as z:
        return {n: z.read(n) for n in z.namelist()}


class ConfigAppleTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.dir = tempfile.TemporaryDirectory()
        base = Path(cls.dir.name)
        (base / "pass.cer").write_bytes(_CERT.public_bytes(serialization.Encoding.DER))  # como lo da Apple
        (base / "wwdr.pem").write_bytes(_WWDR.public_bytes(serialization.Encoding.PEM))
        (base / "llave.pem").write_bytes(_LLAVE.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        otra = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        (base / "otra.pem").write_bytes(otra.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        cls.entorno = {"APPLE_WALLET_PASS_TYPE_ID": "pass.bo.prueba.sorteo", "APPLE_WALLET_TEAM_ID": "ABCDE12345",
                       "APPLE_WALLET_CERT_PATH": str(base / "pass.cer"),
                       "APPLE_WALLET_KEY_PATH": str(base / "llave.pem"),
                       "APPLE_WALLET_WWDR_PATH": str(base / "wwdr.pem")}
        cls.base = base

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()
        super().tearDownClass()

    def test_carga_certificado_der_y_pem(self):
        cfg = cargar_config(self.entorno, secreto="s")
        self.assertEqual((cfg.pass_type_id, cfg.team_id), ("pass.bo.prueba.sorteo", "ABCDE12345"))
        self.assertEqual(set(cfg.imagenes), set(IMAGENES))  # ícono y logo del Paseo sin configurar nada
        self.assertTrue(all(d.startswith(b"\x89PNG") for d in cfg.imagenes.values()))

    def test_carpeta_propia_reemplaza_todos_los_tamanos_del_logo(self):
        with tempfile.TemporaryDirectory() as carpeta:
            (Path(carpeta) / "logo.png").write_bytes(b"propio")
            cfg = cargar_config({**self.entorno, "APPLE_WALLET_IMAGENES_DIR": carpeta}, secreto="s")
        self.assertEqual(cfg.imagenes["logo.png"], b"propio")
        self.assertNotIn("logo@3x.png", cfg.imagenes)
        self.assertIn("icon@3x.png", cfg.imagenes)

    def test_faltan_variables(self):
        with self.assertRaisesMessage(WalletNoConfigurado, "APPLE_WALLET_TEAM_ID"):
            cargar_config({**self.entorno, "APPLE_WALLET_TEAM_ID": ""})

    def test_identificadores_invalidos(self):
        for var, valor in (("APPLE_WALLET_PASS_TYPE_ID", "bo.prueba"), ("APPLE_WALLET_TEAM_ID", "abc")):
            with self.subTest(var=var), self.assertRaises(WalletNoConfigurado):
                cargar_config({**self.entorno, var: valor})

    def test_llave_que_no_corresponde_al_certificado(self):
        with self.assertRaisesMessage(WalletNoConfigurado, "no corresponde"):
            cargar_config({**self.entorno, "APPLE_WALLET_KEY_PATH": str(self.base / "otra.pem")})

    def test_servicio_de_actualizacion_solo_https(self):
        with self.assertRaises(WalletNoConfigurado):
            cargar_config({**self.entorno, "APPLE_WALLET_WEB_SERVICE_URL": "http://ejemplo.bo/pases"})


class PaseAppleTests(SimpleTestCase):
    def test_frente_y_reverso(self):
        pase = contenido_pase(config_de_prueba(), ESTADO)
        tarjeta = pase["storeCard"]
        self.assertEqual(pase["serialNumber"], "pw-abc123")  # estable: revocar el QR no cambia el pase
        self.assertEqual(pase["barcodes"][0]["message"], "PA-TEST01")
        self.assertEqual(pase["barcodes"][0]["format"], "PKBarcodeFormatQR")
        self.assertEqual(tarjeta["headerFields"][0]["value"], 6)
        self.assertNotIn("primaryFields", tarjeta)  # irían encima de la barra de progreso
        self.assertEqual(tarjeta["headerFields"][0]["label"], "TICKETS")
        self.assertEqual([c["value"] for c in tarjeta["secondaryFields"]], ["Aún no", "2 facturas", "20 dic"])
        self.assertEqual(tarjeta["auxiliaryFields"][0]["value"], "María")  # solo el primer nombre
        como = next(c["value"] for c in tarjeta["backFields"] if c["key"] == "como")
        self.assertIn("Cada Bs 200 en facturas aprobadas es 1 ticket", como)
        self.assertTrue(pase["sharingProhibited"])

    def test_sin_datos_de_contacto(self):
        # «%@» es el marcador de iOS para el número de puntos, no un correo
        texto = json.dumps(contenido_pase(config_de_prueba(), ESTADO), ensure_ascii=False).lower().replace("%@", "")
        for prohibido in ("@", "celular", "telefono", "teléfono", "email", "correo", "josé"):
            self.assertNotIn(prohibido, texto)

    def test_cuenta_bloqueada_anula_el_pase(self):
        self.assertNotIn("voided", contenido_pase(config_de_prueba(), ESTADO))
        bloqueada = EstadoTarjeta(**{**ESTADO.__dict__, "activo": False})
        self.assertIs(contenido_pase(config_de_prueba(), bloqueada)["voided"], True)

    def test_entre_sorteos_el_iphone_muestra_el_aviso(self):
        self.assertNotIn("aviso", json.dumps(contenido_pase(config_de_prueba(), ESTADO)))
        terminado = EstadoTarjeta(**{**ESTADO.__dict__, "fecha_sorteo": "Terminado", "aviso": "Este sorteo terminó."})
        pase = contenido_pase(config_de_prueba(), terminado)
        reverso = pase["storeCard"]["backFields"]
        self.assertEqual((reverso[0]["key"], reverso[0]["value"]), ("aviso", "Este sorteo terminó."))
        self.assertNotIn("progreso", [c["key"] for c in reverso])  # ya no hay ticket que completar
        sorteo = {c["key"]: c for c in pase["storeCard"]["secondaryFields"]}["sorteo"]
        # El iPhone avisa en la pantalla bloqueada al cambiar de sorteo.
        self.assertEqual((sorteo["value"], sorteo["changeMessage"]), ("Terminado", "Sorteo: %@"))
        self.assertNotIn("voided", pase)  # la tarjeta sigue sirviendo para el próximo sorteo

    def test_sin_nombre_no_hay_campo_titular(self):
        sin = EstadoTarjeta(**{**ESTADO.__dict__, "primer_nombre": ""})
        self.assertNotIn("auxiliaryFields", contenido_pase(config_de_prueba(), sin)["storeCard"])

    def test_servicio_de_actualizacion_opcional(self):
        self.assertNotIn("webServiceURL", contenido_pase(config_de_prueba(), ESTADO))
        cfg = config_de_prueba(web_service_url="https://ejemplo.bo/api/v1/sorteo/apple")
        pase = contenido_pase(cfg, ESTADO)
        self.assertEqual(pase["webServiceURL"], "https://ejemplo.bo/api/v1/sorteo/apple")
        self.assertEqual(pase["authenticationToken"], token_autenticacion(cfg, "pw-abc123"))
        self.assertGreaterEqual(len(pase["authenticationToken"]), 16)  # mínimo que pide Apple
        self.assertNotEqual(token_autenticacion(cfg, "pw-abc123"), token_autenticacion(cfg, "pw-otro"))

    def test_serial_invalido(self):
        with self.assertRaises(ValueError):
            contenido_pase(config_de_prueba(), EstadoTarjeta(**{**ESTADO.__dict__, "pase_id": "pw 1/2"}))

    def test_pkpass_completo_y_manifiesto_correcto(self):
        archivos = _abrir(generar_pkpass(config_de_prueba(), ESTADO))
        self.assertEqual(set(archivos), {
            "pass.json", "icon.png", "strip.png", "strip@2x.png", "strip@3x.png", "manifest.json", "signature"})
        manifiesto = json.loads(archivos["manifest.json"])
        for nombre in ("pass.json", "icon.png", "strip@3x.png"):
            self.assertEqual(manifiesto[nombre], hashlib.sha1(archivos[nombre]).hexdigest())
        self.assertNotIn("signature", manifiesto)
        self.assertEqual(json.loads(archivos["pass.json"])["passTypeIdentifier"], "pass.bo.prueba.sorteo")

    def test_la_franja_cambia_con_el_progreso_y_el_estado_del_sorteo(self):
        def franja(**cambios):
            estado = EstadoTarjeta(**{**ESTADO.__dict__, **cambios})
            return _abrir(generar_pkpass(config_de_prueba(), estado))["strip@3x.png"]

        base = franja()
        for escala, nombre in ((1, "strip.png"), (2, "strip@2x.png"), (3, "strip@3x.png")):
            imagen = Image.open(io.BytesIO(_abrir(generar_pkpass(config_de_prueba(), ESTADO))[nombre]))
            self.assertEqual(imagen.size, (375 * escala, 144 * escala))
        self.assertEqual(base, franja(primer_nombre="Otra", codigo="PA-OTRO01"))  # sin datos del cliente
        for cambios in ({"faltan_bs": 10}, {"puntos": 7}, {"monto_minimo_compra": "50"},
                        {"fecha_sorteo": "Terminado", "aviso": "Este sorteo terminó."}):
            self.assertNotEqual(base, franja(**cambios), cambios)
        # Terminado: no se dibuja el avance, así que lo que faltaba no cambia la imagen.
        terminado = {"fecha_sorteo": "Terminado", "aviso": "Este sorteo terminó."}
        self.assertEqual(franja(**terminado), franja(**terminado, faltan_bs=10))

    def test_el_reverso_dice_lo_que_falta_y_el_minimo_por_factura(self):
        def progreso(**cambios):
            estado = EstadoTarjeta(**{**ESTADO.__dict__, **cambios})
            return {c["key"]: c["value"] for c in
                    contenido_pase(config_de_prueba(), estado)["storeCard"]["backFields"]}["progreso"]

        self.assertEqual(progreso(), "Te faltan Bs 70 para tu siguiente ticket.")
        self.assertIn("Cada factura debe ser de Bs 50,50 o más.", progreso(monto_minimo_compra="50,50"))

    def test_firma_incluye_certificado_del_pase_y_wwdr(self):
        firma = _abrir(generar_pkpass(config_de_prueba(), ESTADO))["signature"]
        certificados = pkcs7.load_der_pkcs7_certificates(firma)
        self.assertEqual({c.subject for c in certificados}, {_CERT.subject, _WWDR.subject})

    def test_tipo_de_contenido(self):
        self.assertEqual(TIPO_CONTENIDO, "application/vnd.apple.pkpass")


class ClienteAPNsTests(SimpleTestCase):
    def cliente(self, respuestas):
        import httpx

        llamadas = []

        def responder(peticion):
            llamadas.append(peticion)
            token = peticion.url.path.rsplit("/", 1)[1]
            codigo, motivo = respuestas[token]
            return httpx.Response(codigo, json={"reason": motivo} if motivo else None)

        return ClienteAPNs(config_de_prueba(), cliente_http=httpx.Client(transport=httpx.MockTransport(responder))), llamadas

    def test_avisa_y_detecta_tokens_muertos(self):
        cliente, llamadas = self.cliente({"aa": (200, ""), "bb": (410, "Unregistered"),
                                          "cc": (400, "BadDeviceToken")})
        self.assertEqual(cliente.avisar(["aa", "bb", "cc"]), ["bb", "cc"])
        primera = llamadas[0]
        self.assertEqual(str(primera.url), "https://api.push.apple.com/3/device/aa")
        self.assertEqual(primera.headers["apns-topic"], "pass.bo.prueba.sorteo")
        self.assertEqual(primera.content, b"{}")  # Apple Wallet: aviso vacío

    def test_un_fallo_de_red_no_frena_a_los_demas(self):
        import httpx
        from .wallet_apple import APNsError

        tokens = []
        def responder(peticion):
            tokens.append(peticion.url.path.rsplit("/", 1)[1])
            if peticion.url.path.endswith("/caido"):
                raise httpx.ConnectError("sin red")
            return httpx.Response(200)

        cliente = ClienteAPNs(config_de_prueba(), cliente_http=httpx.Client(transport=httpx.MockTransport(responder)))
        with self.assertRaises(APNsError) as ctx:
            cliente.avisar(["caido", "bien"])
        self.assertTrue(ctx.exception.transitorio)
        self.assertEqual(tokens, ["caido", "bien"])

    def test_errores_http_conservan_los_tokens_muertos_y_no_exponen_datos(self):
        from .wallet_apple import APNsError

        for codigo, pasajero in ((429, True), (503, True), (403, False), (400, False)):
            with self.subTest(codigo=codigo):
                cliente, llamadas = self.cliente({"muerto": (410, "Unregistered"),
                                                 "privado": (codigo, "BadPriority"), "bien": (200, "")})
                with self.assertRaises(APNsError) as ctx:
                    cliente.avisar(["muerto", "privado", "bien"])
                self.assertEqual(ctx.exception.transitorio, pasajero)
                self.assertEqual(ctx.exception.muertos, ("muerto",))
                self.assertEqual(len(llamadas), 3)
                self.assertNotIn("privado", str(ctx.exception))

    def test_arma_la_conexion_tls_http2_con_el_certificado(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "llave.pem"
            ruta.write_bytes(_LLAVE.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
            cliente = ClienteAPNs(config_de_prueba(ruta_llave=str(ruta)))
        self.assertTrue(cliente._http._transport._pool._http2)  # APNs exige HTTP/2
        cliente._http.close()

    def test_sin_llave_no_crea_conexion(self):
        with self.assertRaises(WalletNoConfigurado):
            ClienteAPNs(config_de_prueba())  # sin ruta_llave


class PaseAppleTicketsTests(SimpleTestCase):
    def test_muestra_el_ultimo_ticket_y_la_lista(self):
        from dataclasses import replace

        estado = replace(ESTADO, puntos=2, tickets=("N-000003", "N-000007"))
        tarjeta = contenido_pase(config_de_prueba(), estado)["storeCard"]
        self.assertEqual(tarjeta["secondaryFields"][0]["value"], "N-000007")
        reverso = {c["key"]: c["value"] for c in tarjeta["backFields"]}
        self.assertEqual(reverso["tickets"], "N-000003, N-000007")
        self.assertIn("tickets para el sorteo", tarjeta["headerFields"][0]["changeMessage"])


class BotonSubirFacturasAppleTests(SimpleTestCase):
    def test_el_boton_va_primero_en_el_reverso_como_enlace(self):
        from dataclasses import replace
        reverso = contenido_pase(config_de_prueba(), replace(ESTADO, enlace_subir="https://ejemplo.bo/tarjeta/entrar#k"))["storeCard"]["backFields"]
        self.assertEqual(reverso[0]["key"], "subir")
        self.assertIn('href="https://ejemplo.bo/tarjeta/entrar#k"', reverso[0]["attributedValue"])
        sin = contenido_pase(config_de_prueba(), ESTADO)["storeCard"]["backFields"]
        self.assertNotIn("subir", [c["key"] for c in sin])

