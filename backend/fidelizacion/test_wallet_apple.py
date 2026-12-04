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

from .wallet_apple import (
    TIPO_CONTENIDO,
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
        self.assertIn("icon.png", cfg.imagenes)  # sin carpeta de imágenes se genera el ícono
        self.assertTrue(cfg.imagenes["icon.png"].startswith(b"\x89PNG"))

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
        self.assertEqual(tarjeta["primaryFields"][0]["value"], 6)
        self.assertEqual([c["value"] for c in tarjeta["secondaryFields"]], ["Bs 70", "2 compras", "20 dic"])
        self.assertEqual(tarjeta["auxiliaryFields"][0]["value"], "María")  # solo el primer nombre
        como = next(c["value"] for c in tarjeta["backFields"] if c["key"] == "como")
        self.assertIn("Cada Bs 200 en compras", como)
        self.assertTrue(pase["sharingProhibited"])

    def test_sin_datos_de_contacto(self):
        # «%@» es el marcador de iOS para el número de puntos, no un correo
        texto = json.dumps(contenido_pase(config_de_prueba(), ESTADO), ensure_ascii=False).lower().replace("%@", "")
        for prohibido in ("@", "celular", "telefono", "teléfono", "email", "correo", "josé"):
            self.assertNotIn(prohibido, texto)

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
        self.assertEqual(set(archivos), {"pass.json", "icon.png", "manifest.json", "signature"})
        manifiesto = json.loads(archivos["manifest.json"])
        for nombre in ("pass.json", "icon.png"):
            self.assertEqual(manifiesto[nombre], hashlib.sha1(archivos[nombre]).hexdigest())
        self.assertNotIn("signature", manifiesto)
        self.assertEqual(json.loads(archivos["pass.json"])["passTypeIdentifier"], "pass.bo.prueba.sorteo")

    def test_firma_incluye_certificado_del_pase_y_wwdr(self):
        firma = _abrir(generar_pkpass(config_de_prueba(), ESTADO))["signature"]
        certificados = pkcs7.load_der_pkcs7_certificates(firma)
        self.assertEqual({c.subject for c in certificados}, {_CERT.subject, _WWDR.subject})

    def test_tipo_de_contenido(self):
        self.assertEqual(TIPO_CONTENIDO, "application/vnd.apple.pkpass")
