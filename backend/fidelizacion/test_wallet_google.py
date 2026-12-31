import json
import tempfile
from pathlib import Path
from unittest import mock

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import SimpleTestCase

from .wallet_google import (
    URL_GUARDAR,
    ClienteWallet,
    EstadoTarjeta,
    WalletErrorAPI,
    WalletNoConfigurado,
    cargar_config,
    clase_lealtad,
    enlace_guardar,
    enlace_guardar_existente,
    objeto_lealtad,
)

ESTADO = EstadoTarjeta(codigo="PA-TEST01", puntos=6, participaciones=6, faltan_bs=70,
                       pendientes=2, fecha_sorteo="20 dic")


class _Resp:
    def __init__(self, status, datos=None, headers=None):
        self.status_code, self._datos, self.text = status, datos or {}, json.dumps(datos or {})
        self.headers = headers or {}

    def json(self):
        return self._datos


class _SesionFalsa:
    """Imita a Google: guarda recursos en memoria y anota las llamadas."""

    def __init__(self):
        self.recursos, self.llamadas = {}, []

    def post(self, url, json=None, data=None, headers=None, timeout=None):
        self.llamadas.append(("POST", url))
        if url.endswith("/token"):
            return _Resp(200, {"access_token": "tok", "expires_in": 3600})
        self.recursos[json["id"]] = json
        return _Resp(200, json)

    def get(self, url, headers=None, timeout=None):
        self.llamadas.append(("GET", url))
        id_ = url.rsplit("/", 1)[1]
        return _Resp(200, self.recursos[id_]) if id_ in self.recursos else _Resp(404)

    def put(self, url, json=None, headers=None, timeout=None):
        self.llamadas.append(("PUT", url))
        self.recursos[json["id"]] = json
        return _Resp(200, json)


class WalletGoogleTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cls.publica = llave.public_key()
        pem = llave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()).decode()
        cls.dir = tempfile.TemporaryDirectory()
        cls.ruta = Path(cls.dir.name) / "llave.json"
        cls.ruta.write_text(json.dumps({"client_email": "prueba@proyecto.iam.gserviceaccount.com",
                                        "private_key": pem}), encoding="utf-8")
        cls.entorno = {"GOOGLE_WALLET_ISSUER_ID": "3388000000000000000",
                       "GOOGLE_WALLET_KEY_PATH": str(cls.ruta),
                       "GOOGLE_WALLET_LOGO_URL": "https://ejemplo.bo/logo.png",
                       "GOOGLE_WALLET_HERO_URL": "https://ejemplo.bo/banner.jpg",
                       "GOOGLE_WALLET_SITIO_URL": "https://ejemplo.bo"}

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()
        super().tearDownClass()

    def cfg(self, **extra):
        return cargar_config({**self.entorno, **extra})

    def decodificar(self, enlace):
        self.assertTrue(enlace.startswith(URL_GUARDAR))
        return jwt.decode(enlace[len(URL_GUARDAR):], self.publica, algorithms=["RS256"], audience="google")

    # --- configuración ---
    def test_faltan_variables(self):
        with self.assertRaisesMessage(WalletNoConfigurado, "GOOGLE_WALLET_ISSUER_ID"):
            cargar_config({})

    def test_urls_deben_ser_https(self):
        for var in ("GOOGLE_WALLET_LOGO_URL", "GOOGLE_WALLET_HERO_URL", "GOOGLE_WALLET_SITIO_URL"):
            with self.subTest(var=var), self.assertRaises(WalletNoConfigurado):
                self.cfg(**{var: "http://ejemplo.bo/x"})

    def test_llave_inexistente(self):
        with self.assertRaises(WalletNoConfigurado):
            self.cfg(GOOGLE_WALLET_KEY_PATH=str(self.ruta) + ".no")

    # --- contenido de la tarjeta ---
    def test_frente_muestra_faltan_pendientes_y_sorteo(self):
        filas = clase_lealtad(self.cfg())["classTemplateInfo"]["cardTemplateOverride"]["cardRowTemplateInfos"]
        ruta = lambda item: item["firstValue"]["fields"][0]["fieldPath"]  # noqa: E731
        self.assertEqual([ruta(filas[0]["twoItems"][k]) for k in ("startItem", "endItem")],
                         ["object.textModulesData['puntos']", "object.textModulesData['participaciones']"])
        self.assertEqual([ruta(filas[1]["threeItems"][k]) for k in ("startItem", "middleItem", "endItem")],
                         ["object.textModulesData['faltan']", "object.textModulesData['pendientes']",
                          "object.textModulesData['sorteo']"])
        textos = {m["id"]: m["body"] for m in objeto_lealtad(self.cfg(), ESTADO)["textModulesData"]}
        self.assertEqual({k: textos[k] for k in ("puntos", "participaciones", "faltan", "pendientes", "sorteo")},
                         {"puntos": "6", "participaciones": "Aún no", "faltan": "Bs 70",
                          "pendientes": "2 facturas", "sorteo": "20 dic"})

    def test_banner_y_enlaces_opcionales(self):
        clase = clase_lealtad(self.cfg())
        self.assertEqual(clase["heroImage"]["sourceUri"]["uri"], "https://ejemplo.bo/banner.jpg")
        self.assertEqual(clase["linksModuleData"]["uris"][0]["uri"], "https://ejemplo.bo")
        minima = clase_lealtad(self.cfg(GOOGLE_WALLET_HERO_URL="", GOOGLE_WALLET_SITIO_URL=""))
        self.assertNotIn("heroImage", minima)
        self.assertNotIn("linksModuleData", minima)
        self.assertNotIn("wideProgramLogo", minima)
        ancho = clase_lealtad(self.cfg(GOOGLE_WALLET_LOGO_ANCHO_URL="https://ejemplo.bo/ancho.png"))
        self.assertEqual(ancho["wideProgramLogo"]["sourceUri"]["uri"], "https://ejemplo.bo/ancho.png")

    def test_nombre_solo_si_se_da_y_solo_el_primero(self):
        self.assertNotIn("accountName", objeto_lealtad(self.cfg(), ESTADO))
        con_nombre = EstadoTarjeta(**{**ESTADO.__dict__, "primer_nombre": "María José"})
        self.assertEqual(objeto_lealtad(self.cfg(), con_nombre)["accountName"], "María")

    def test_singular_de_pendientes(self):
        una = EstadoTarjeta(**{**ESTADO.__dict__, "pendientes": 1})
        textos = {m["id"]: m["body"] for m in objeto_lealtad(self.cfg(), una)["textModulesData"]}
        self.assertEqual(textos["pendientes"], "1 factura")

    def test_pase_sin_datos_de_contacto(self):
        pase = json.dumps(objeto_lealtad(self.cfg(), ESTADO)).lower()
        for prohibido in ("@", "celular", "telefono", "email", "correo"):
            self.assertNotIn(prohibido, pase)

    def test_codigo_invalido(self):
        with self.assertRaises(ValueError):
            objeto_lealtad(self.cfg(), EstadoTarjeta("PA 1/2", 0, 0, 200, 0, "-"))

    # --- enlaces firmados ---
    def test_enlace_completo_firmado(self):
        datos = self.decodificar(enlace_guardar(self.cfg(), ESTADO, ahora=1_700_000_000))
        self.assertEqual(datos["typ"], "savetowallet")
        clase, pase = datos["payload"]["loyaltyClasses"][0], datos["payload"]["loyaltyObjects"][0]
        self.assertEqual(clase["issuerName"], "Paseo Aranjuez")
        self.assertEqual(pase["classId"], clase["id"])
        self.assertEqual(pase["barcode"], {"type": "QR_CODE", "value": "PA-TEST01", "alternateText": "PA-TEST01"})

    def test_enlace_corto_solo_referencia_el_pase(self):
        datos = self.decodificar(enlace_guardar_existente(self.cfg(), "PA-TEST01"))
        self.assertEqual(datos["payload"], {"loyaltyObjects": [
            {"id": "3388000000000000000.PA-TEST01", "classId": "3388000000000000000.paseo_sorteo"}]})

    # --- API de Google ---
    def test_publicar_crea_y_luego_actualiza(self):
        sesion = _SesionFalsa()
        cliente = ClienteWallet(self.cfg(), sesion)
        cliente.publicar_clase()
        cliente.publicar_pase(ESTADO)
        self.assertIn(("POST", "https://walletobjects.googleapis.com/walletobjects/v1/loyaltyObject"),
                      sesion.llamadas)
        cliente.publicar_pase(EstadoTarjeta(**{**ESTADO.__dict__, "puntos": 7}))
        self.assertEqual(sesion.llamadas[-1][0], "PUT")
        pase = sesion.recursos["3388000000000000000.PA-TEST01"]
        self.assertEqual(pase["loyaltyPoints"]["balance"]["int"], 7)
        # el token se pide una sola vez
        self.assertEqual(sum(1 for m, u in sesion.llamadas if u.endswith("/token")), 1)

    def test_avisar_pide_notificacion_solo_al_actualizar(self):
        sesion = _SesionFalsa()
        cuerpos = []
        put_real = sesion.put
        sesion.put = lambda url, json=None, **k: (cuerpos.append(json), put_real(url, json=json, **k))[1]
        cliente = ClienteWallet(self.cfg(), sesion)
        cliente.publicar_pase(ESTADO, avisar=True)  # pase nuevo (POST): no hay a quién avisar
        self.assertNotIn("notifyPreference", sesion.recursos["3388000000000000000.PA-TEST01"])
        cliente.publicar_pase(ESTADO, avisar=True)
        self.assertEqual(cuerpos[-1]["notifyPreference"], "NOTIFY_ON_UPDATE")
        self.assertFalse(cliente.aviso_rechazado)
        cliente.publicar_pase(ESTADO)
        self.assertNotIn("notifyPreference", cuerpos[-1])

    def test_si_google_rechaza_el_aviso_actualiza_igual_sin_el(self):
        sesion = _SesionFalsa()
        cliente = ClienteWallet(self.cfg(), sesion)
        cliente.publicar_pase(ESTADO)
        put_real = sesion.put
        sesion.put = lambda url, json=None, **k: (_Resp(400, {"error": "notifyPreference inválido"})
                                                  if "notifyPreference" in json else put_real(url, json=json, **k))
        cliente.publicar_pase(EstadoTarjeta(**{**ESTADO.__dict__, "puntos": 9}), avisar=True)
        self.assertTrue(cliente.aviso_rechazado)
        self.assertEqual(sesion.recursos["3388000000000000000.PA-TEST01"]["loyaltyPoints"]["balance"]["int"], 9)

    def test_agregar_mensaje_con_aviso(self):
        sesion = _SesionFalsa()
        enviados = []
        post_real = sesion.post
        sesion.post = lambda url, json=None, **k: (enviados.append((url, json)), _Resp(200, {}))[1] \
            if url.endswith("/addMessage") else post_real(url, json=json, **k)
        ClienteWallet(self.cfg(), sesion).agregar_mensaje("pw-1", "paseo-msg-7", "Hola", "Texto", avisar=True)
        url, cuerpo = enviados[0]
        self.assertTrue(url.endswith("/loyaltyObject/3388000000000000000.pw-1/addMessage"))
        self.assertEqual(cuerpo, {"message": {"id": "paseo-msg-7", "header": "Hola", "body": "Texto",
                                              "messageType": "TEXT_AND_NOTIFY"}})

    def test_mensaje_rechazado_es_error_con_su_estado(self):
        sesion = _SesionFalsa()
        post_real = sesion.post
        sesion.post = lambda url, json=None, **k: _Resp(404, {"error": "no existe"}) \
            if url.endswith("/addMessage") else post_real(url, json=json, **k)
        with self.assertRaises(WalletErrorAPI) as e:
            ClienteWallet(self.cfg(), sesion).agregar_mensaje("pw-1", "m", "t", "b", avisar=False)
        self.assertEqual(e.exception.estado, 404)

    def test_error_de_google(self):
        sesion = _SesionFalsa()
        sesion.post = lambda url, **k: _Resp(200, {"access_token": "t"}) if url.endswith("/token") \
            else _Resp(400, {"error": "mal"})
        with self.assertRaises(WalletErrorAPI):
            ClienteWallet(self.cfg(), sesion).publicar_pase(ESTADO)

    def test_reintenta_ante_429(self):
        """Un 429 transitorio (rate-limit) se reintenta con backoff y la operación igual sucede."""
        sesion = _SesionFalsa()
        get_real = sesion.get
        fallos = {"restantes": 1}

        def get_con_429(url, **k):
            if url.endswith("/token"):
                return get_real(url, **k)
            if fallos["restantes"] > 0:
                fallos["restantes"] -= 1
                sesion.llamadas.append(("GET", url))
                return _Resp(429, headers={"Retry-After": "0"})
            return get_real(url, **k)

        sesion.get = get_con_429
        cliente = ClienteWallet(self.cfg(), sesion)
        with mock.patch("fidelizacion.wallet_google.time.sleep") as dormir:
            cliente.publicar_pase(ESTADO)
        self.assertTrue(dormir.called)  # hubo espera de backoff
        self.assertIn("3388000000000000000.PA-TEST01", sesion.recursos)  # el pase se creó pese al 429

    def test_agota_reintentos_y_falla(self):
        """Si Google insiste con 5xx, tras agotar los reintentos se levanta WalletErrorAPI."""
        sesion = _SesionFalsa()
        sesion.get = lambda url, **k: _Resp(200, {"access_token": "t"}) if url.endswith("/token") else _Resp(503)
        sesion.post = lambda url, **k: _Resp(200, {"access_token": "t"})
        with mock.patch("fidelizacion.wallet_google.time.sleep"):
            with self.assertRaises(WalletErrorAPI):
                ClienteWallet(self.cfg(), sesion).publicar_pase(ESTADO)


    def test_el_plazo_corta_los_reintentos_y_no_bloquea_la_peticion(self):
        """Con Google pidiendo esperar 30 s, dentro de un plazo de 5 s no se espera: se falla rápido."""
        sesion = _SesionFalsa()
        sesion.get = lambda url, **k: _Resp(429, headers={"Retry-After": "30"})
        cliente = ClienteWallet(self.cfg(), sesion, reintentos_max=4, espera_max=30)
        with mock.patch("fidelizacion.wallet_google.time.sleep") as dormir:
            with cliente.plazo(5), self.assertRaises(WalletErrorAPI):
                cliente.publicar_pase(ESTADO)
        dormir.assert_not_called()

    def test_el_timeout_nunca_supera_lo_que_queda_del_plazo(self):
        sesion, timeouts = _SesionFalsa(), []
        get_real = sesion.get

        def get_anotando(url, headers=None, timeout=None):
            timeouts.append(timeout)
            return get_real(url, headers=headers, timeout=timeout)

        sesion.get = get_anotando
        cliente = ClienteWallet(self.cfg(), sesion, timeout=8)
        with cliente.plazo(3):
            cliente.publicar_pase(ESTADO)
        self.assertTrue(timeouts and all(t <= 3 for t in timeouts))
        cliente.publicar_pase(ESTADO)  # fuera del plazo vuelve al timeout normal
        self.assertEqual(timeouts[-1], 8)

    def test_plazo_vencido_no_llama_a_google(self):
        sesion = _SesionFalsa()
        cliente = ClienteWallet(self.cfg(), sesion)
        with cliente.plazo(0), self.assertRaisesMessage(WalletErrorAPI, "tardó demasiado"):
            cliente.publicar_pase(ESTADO)
        self.assertEqual(sesion.llamadas, [])

    def test_texto_como_sumar_usa_el_monto_de_la_campania(self):
        estado = EstadoTarjeta(**{**ESTADO.__dict__, "bs_por_punto": "150,50"})
        como = {m["id"]: m["body"] for m in objeto_lealtad(self.cfg(), estado)["textModulesData"]}["como"]
        self.assertIn("Cada Bs 150,50 en facturas aprobadas es 1 ticket", como)

    # --- campaña con tickets ---
    def test_tickets_en_el_pase(self):
        from dataclasses import replace

        from .wallet_google import texto_tickets

        estado = replace(ESTADO, puntos=2, tickets=("N-000003", "N-000007"), pendientes=1)
        objeto = objeto_lealtad(self.cfg(), estado)
        textos = {m["id"]: (m["header"], m["body"]) for m in objeto["textModulesData"]}
        self.assertEqual(objeto["loyaltyPoints"]["label"], "Tickets")
        self.assertNotIn("secondaryLoyaltyPoints", objeto)  # «Participaciones» repetía el mismo número
        self.assertEqual(textos["puntos"], ("Tickets", "2"))
        self.assertEqual(textos["participaciones"], ("Último ticket", "N-000007"))
        self.assertEqual(textos["tickets"], ("Tus tickets", "N-000003, N-000007"))
        self.assertEqual(textos["pendientes"], ("Por revisar", "1 factura"))
        visibles = " ".join(f"{h} {b}" for h, b in textos.values()).lower()
        self.assertNotIn("punto", visibles)
        # Aparecen todos: los seguidos se agrupan para que el pase siga liviano.
        cien = tuple(f"N-{n:06d}" for n in range(501, 601))
        self.assertEqual(texto_tickets(cien), "N-000501 al N-000600")
        mezcla = ("S-000003", "N-000501", "N-000502", "N-000510", "N-000511", "N-000512", "N-000520")
        self.assertEqual(texto_tickets(mezcla), "S-000003, N-000501, N-000502, N-000510 al N-000512, N-000520")
        sueltos = tuple(f"N-{n:06d}" for n in range(1, 401, 2))  # 200 tickets sin ninguno seguido
        texto = texto_tickets(sueltos)
        self.assertIn("N-000001, N-000003", texto)
        self.assertLessEqual(len(texto), 1600)
        self.assertTrue(texto.endswith("más (los ves todos en tu tarjeta web)."))
        self.assertEqual(texto_tickets(()), "Todavía no tienes tickets.")

    def test_el_boton_sube_tus_facturas_va_en_los_enlaces_del_pase(self):
        from dataclasses import replace
        objeto = objeto_lealtad(cargar_config(self.entorno), replace(ESTADO, enlace_subir="https://ejemplo.bo/tarjeta/entrar#k"))
        self.assertEqual(objeto["linksModuleData"]["uris"],
                         [{"id": "subir", "uri": "https://ejemplo.bo/tarjeta/entrar#k", "description": "Sube tus facturas"}])
        self.assertNotIn("linksModuleData", objeto_lealtad(cargar_config(self.entorno), ESTADO))



class BannerProgresoTests(SimpleTestCase):
    def test_tamano_recomendado_por_google(self):
        from io import BytesIO

        from PIL import Image

        from .wallet_banner import ALTO, ANCHO, generar_banner
        img = Image.open(BytesIO(generar_banner(6, 70, fecha_sorteo="20 dic")))
        self.assertEqual((img.format, img.size), ("PNG", (ANCHO, ALTO)))

    def test_casos_borde_no_fallan(self):
        from .wallet_banner import generar_banner
        for puntos, faltan in ((0, 200), (1, 0), (120, 1), (3, 999)):
            with self.subTest(puntos=puntos, faltan=faltan):
                self.assertTrue(generar_banner(puntos, faltan).startswith(b"\x89PNG"))

    def test_monto_por_punto_invalido(self):
        from .wallet_banner import generar_banner
        with self.assertRaises(ValueError):
            generar_banner(1, 10, monto_por_punto=0)

    def test_usa_el_valor_por_punto_de_la_campania(self):
        from .wallet_banner import _bs, generar_banner
        for monto in ("150", "150,50", "1000"):
            with self.subTest(monto=monto):
                self.assertTrue(generar_banner(2, 40, monto_por_punto=monto).startswith(b"\x89PNG"))
        from decimal import Decimal
        self.assertEqual((_bs(Decimal("150")), _bs(Decimal("150.5"))), ("150", "150,50"))

    def test_el_texto_del_banner_usa_la_campania(self):
        from unittest import mock

        from . import wallet_banner
        with mock.patch.object(wallet_banner, "_texto", wraps=wallet_banner._texto) as texto:
            wallet_banner.generar_banner(1, 50, monto_por_punto="150")
        escritos = [c.args[2] for c in texto.call_args_list]
        self.assertIn("Bs 100 / 150", escritos)
        self.assertIn("Bs 50", escritos)
        self.assertFalse(any("/ 200" in t for t in escritos))

    def test_recordatorio_del_minimo_conserva_meta_y_barra(self):
        from . import wallet_banner

        for minimo, esperado in (("50", "50"), ("75.50", "75,50")):
            with self.subTest(minimo=minimo), mock.patch.object(
                wallet_banner, "_texto", wraps=wallet_banner._texto,
            ) as texto:
                wallet_banner.generar_banner(2, 170, monto_por_punto="300", fecha_sorteo="6 ene",
                                             monto_minimo_compra=minimo)
                escritos = [c.args[2] for c in texto.call_args_list]
                self.assertIn("Bs 130 / 300", escritos)
                self.assertIn("Bs 170", escritos)
                self.assertIn("Sorteo del 6 ene", escritos)
                self.assertIn(f"Recuerda: tu factura debe ser de Bs {esperado} o más.", escritos)

    def test_campania_sin_minimo_no_muestra_recordatorio(self):
        from . import wallet_banner

        with mock.patch.object(wallet_banner, "_texto", wraps=wallet_banner._texto) as texto:
            wallet_banner.generar_banner(0, 300, monto_por_punto="300", monto_minimo_compra="0")
        self.assertFalse(any("Recuerda:" in c.args[2] for c in texto.call_args_list))


class BannerPorClienteTests(SimpleTestCase):
    """El pase de cada cliente lleva su banner de progreso servido por el backend."""

    BASE = "https://ejemplo.bo/api/v1/sorteo-paseo/wallet/banner"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        llave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = llave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()).decode()
        cls.dir = tempfile.TemporaryDirectory()
        ruta = Path(cls.dir.name) / "llave.json"
        ruta.write_text(json.dumps({"client_email": "prueba@proyecto.iam.gserviceaccount.com",
                                    "private_key": pem}), encoding="utf-8")
        cls.entorno = {"GOOGLE_WALLET_ISSUER_ID": "3388000000000000000",
                       "GOOGLE_WALLET_KEY_PATH": str(ruta),
                       "GOOGLE_WALLET_LOGO_URL": "https://ejemplo.bo/logo.png"}

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()
        super().tearDownClass()

    def test_sin_base_no_pone_banner_propio(self):
        self.assertNotIn("heroImage", objeto_lealtad(cargar_config(self.entorno), ESTADO))

    def test_base_debe_ser_https(self):
        with self.assertRaises(WalletNoConfigurado):
            cargar_config({**self.entorno, "GOOGLE_WALLET_BANNER_BASE_URL": "http://ejemplo.bo/b"})

    def test_pase_lleva_banner_firmado_sin_datos_del_cliente(self):
        cfg = cargar_config({**self.entorno, "GOOGLE_WALLET_BANNER_BASE_URL": self.BASE + "/"})
        url = objeto_lealtad(cfg, ESTADO)["heroImage"]["sourceUri"]["uri"]
        self.assertTrue(url.startswith(self.BASE + "/") and url.endswith(".png"))
        self.assertNotIn("PA-TEST01", url)

    def test_sin_sorteo_activo_no_pide_completar_otro_ticket(self):
        from dataclasses import replace

        from .wallet_banner import generar_banner
        cfg = cargar_config({**self.entorno, "GOOGLE_WALLET_BANNER_BASE_URL": self.BASE})
        for situacion in ("Terminado", "En pausa"):
            # No se dibuja el avance: lo que faltaba y el mínimo no cambian la imagen.
            self.assertEqual(generar_banner(3, 300, "300", 3, situacion, "50"),
                             generar_banner(3, 10, "300", 3, situacion, "0"))
            objeto = objeto_lealtad(cfg, replace(ESTADO, fecha_sorteo=situacion, aviso="Aviso del sorteo."))
            faltan = next(m["body"] for m in objeto["textModulesData"] if m["id"] == "faltan")
            self.assertEqual(faltan, "—")
            self.assertNotIn("te faltan", json.dumps(objeto["heroImage"]))
        self.assertIn("te faltan Bs", json.dumps(objeto_lealtad(cfg, ESTADO)["heroImage"]))

    def test_vista_sirve_el_png_del_estado(self):
        from .wallet_banner import firmar_banner
        token = firmar_banner(6, 70, 6, "20 dic")
        r = self.client.get(f"/api/v1/sorteo-paseo/wallet/banner/{token}.png")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"))
        self.assertTrue(r.content.startswith(b"\x89PNG"))

    def test_el_pase_firma_el_valor_por_punto_de_la_campania(self):
        from dataclasses import replace

        from .wallet_banner import leer_banner
        cfg = cargar_config({**self.entorno, "GOOGLE_WALLET_BANNER_BASE_URL": self.BASE})
        url = objeto_lealtad(cfg, replace(ESTADO, bs_por_punto="150,50"))["heroImage"]["sourceUri"]["uri"]
        token = url.rsplit("/", 1)[1].removesuffix(".png")
        self.assertEqual(leer_banner(token)["bs_por_punto"], "150,50")
        r = self.client.get(f"/api/v1/sorteo-paseo/wallet/banner/{token}.png")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "image/png"))

    def test_banners_ya_publicados_siguen_funcionando(self):
        from django.core import signing

        from .wallet_banner import _SAL_BANNER, leer_banner
        viejo = signing.dumps({"p": 6, "f": 70, "pa": 6, "s": "20 dic"}, salt=_SAL_BANNER, compress=True)
        self.assertEqual(leer_banner(viejo)["bs_por_punto"], "200")
        self.assertEqual(leer_banner(viejo)["monto_minimo_compra"], "0")
        self.assertEqual(self.client.get(f"/api/v1/sorteo-paseo/wallet/banner/{viejo}.png").status_code, 200)

    def test_minimo_de_la_campania_llega_al_banner_y_su_cache(self):
        from dataclasses import replace

        from . import wallet_banner, wallet_banner_views
        from .wallet_banner import leer_banner

        cfg = cargar_config({**self.entorno, "GOOGLE_WALLET_BANNER_BASE_URL": self.BASE})
        wallet_banner_views._banner_png.cache_clear()
        self.addCleanup(wallet_banner_views._banner_png.cache_clear)
        imagenes = []
        for minimo in ("50", "75"):
            estado = replace(ESTADO, bs_por_punto="300", monto_minimo_compra=minimo)
            url = objeto_lealtad(cfg, estado)["heroImage"]["sourceUri"]["uri"]
            token = url.rsplit("/", 1)[1].removesuffix(".png")
            self.assertEqual(leer_banner(token)["monto_minimo_compra"], minimo)
            with mock.patch.object(wallet_banner, "_texto", wraps=wallet_banner._texto) as texto:
                respuesta = self.client.get(f"/api/v1/sorteo-paseo/wallet/banner/{token}.png")
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn(f"Recuerda: tu factura debe ser de Bs {minimo} o más.",
                          [c.args[2] for c in texto.call_args_list])
            imagenes.append(respuesta.content)
        self.assertNotEqual(*imagenes)

    def test_vista_rechaza_token_alterado(self):
        from .wallet_banner import firmar_banner
        token = firmar_banner(6, 70, 6, "20 dic")
        r = self.client.get(f"/api/v1/sorteo-paseo/wallet/banner/{token[:-2]}xx.png")
        self.assertEqual(r.status_code, 404)


class LimiteBannerTests(SimpleTestCase):
    """El banner es público: repetir su URL no debe costar CPU sin límite."""

    def test_limite_por_ip_y_dibujo_en_cache(self):
        from django.core.cache import caches

        from . import wallet_banner_views as vista
        from .wallet_banner import firmar_banner

        caches["sorteo_throttle"].clear()
        self.addCleanup(caches["sorteo_throttle"].clear)
        vista._banner_png.cache_clear()
        token = firmar_banner(3, 120, 3, "20/12")
        url = f"/api/v1/sorteo-paseo/wallet/banner/{token}.png"
        with mock.patch.object(vista, "LIMITE_POR_MINUTO", 3), \
                mock.patch.object(vista, "generar_banner", wraps=vista.generar_banner) as dibujo:
            codigos = [self.client.get(url).status_code for _ in range(5)]
        self.assertEqual(codigos, [200, 200, 200, 429, 429])
        self.assertEqual(dibujo.call_count, 1)  # la misma imagen se dibuja una sola vez

