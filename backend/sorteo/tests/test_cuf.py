import tempfile
import threading
import uuid
from datetime import timedelta
from unittest import mock, skipUnless

from django.db import IntegrityError, connection, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from sorteo import compras, envios, identidad_factura, services, tickets
from sorteo.errores import SorteoError
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, FacturaEnviada, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase
from .test_envios import _png

CUF = "8727F63A15F8976591FDDE5B387C5D015A29E06A1A19E23EF34124CD"  # Ejemplo público del SIN.
OTRO_CUF = "A" + CUF[1:]
HOY = timezone.localdate()


class CufTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.almacen = tempfile.TemporaryDirectory()
        self.addCleanup(self.almacen.cleanup)
        self.ajuste = override_settings(SORTEO_COMPROBANTES_DIR=self.almacen.name, SORTEO_CORREO_RECEPCION=())
        self.ajuste.enable()
        self.addCleanup(self.ajuste.disable)
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.otra_sesion = self.activar(correo="otra@ejemplo.com", celular="72345678").data["sesion"]
        self.otra = CuentaFidelizacion.objects.exclude(pk=self.cuenta.pk).get()
        self.validador = Usuario.objects.create_user("recepcion@ejemplo.com", rol="VALIDADOR")

    def subir(self, cuf=CUF, nit="123456789", numero="100", sesion=None, clave=None):
        self.client.force_authenticate(None)
        return self.client.post(self.URL + "mi-tarjeta/facturas/", {
            "cuf": cuf, "nit_emisor": nit, "comprobante": numero, "monto": "300",
            "fecha_factura": HOY.isoformat(), "clave": str(clave or uuid.uuid4()), "foto": _png(),
        }, format="multipart", **self.auth(sesion or self.sesion))

    def mostrador(self, cuf=CUF, nit="123456789", numero="100", cuenta=None, clave=None):
        self.client.force_authenticate(self.validador)
        return self.post("recepcion/compras/", {
            "cuf": cuf, "nit_emisor": nit, "comprobante": numero, "monto": "300",
            "fecha_factura": HOY.isoformat(), "clave": str(clave or uuid.uuid4()),
            "codigo": services.asegurar_codigo(cuenta or self.cuenta).codigo,
        })

    def aprobar(self, pk, **datos):
        self.client.force_authenticate(self.validador)
        return self.post(f"recepcion/bandeja/{pk}/aprobar/", datos)

    def test_lectura_canonica_se_conserva_en_envio_compra_y_respuesta_sin_duplicar_reintentos(self):
        clave = uuid.uuid4()
        r = self.subir(cuf=CUF.lower()[:20] + " \n" + CUF.lower()[20:], clave=clave)
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["cuf"], CUF)
        self.assertEqual(self.subir(clave=clave).status_code, 200)
        for _ in range(2):
            self.assertEqual(self.aprobar(r.data["id"]).status_code, 200)
        self.assertEqual(CompraSorteo.objects.get().cuf, CUF)
        self.assertEqual(FacturaEnviada.objects.get().cuf, CUF)
        self.assertEqual(TicketSorteo.objects.count(), 1)

    def test_mismo_cuf_pendiente_no_cambia_de_cliente_nit_numero_o_canal(self):
        self.assertEqual(self.subir().status_code, 201)
        r = self.subir(cuf=CUF.lower(), nit="999999999", numero="200", sesion=self.otra_sesion)
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "ya_en_revision"))
        r = self.mostrador(nit="999999999", numero="300", cuenta=self.otra)
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "ya_en_revision"))
        self.assertEqual(FacturaEnviada.objects.count(), 1)
        self.assertFalse(CompraSorteo.objects.exists())

    def test_mismo_cuf_aprobado_no_cambia_de_cliente_nit_numero_o_campania(self):
        clave = uuid.uuid4()
        self.assertEqual(self.mostrador(clave=clave).status_code, 201)
        self.assertEqual(self.mostrador(clave=clave).status_code, 200)
        Campania.objects.filter(pk=self.campania.pk).update(estado="CERRADA")
        Campania.objects.create(estado="ACTIVA", fecha_sorteo=HOY + timedelta(days=20))
        r = self.mostrador(nit="999999999", numero="200", cuenta=self.otra)
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "comprobante_repetido"))
        r = self.subir(nit="999999999", numero="300", sesion=self.otra_sesion)
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "comprobante_repetido"))
        self.assertEqual(CompraSorteo.objects.count(), 1)
        self.assertEqual(TicketSorteo.objects.count(), 1)

    def test_el_cuf_no_sustituye_el_control_nit_numero_ni_permite_borrar_una_lectura(self):
        pk = self.subir().data["id"]
        self.assertEqual(self.aprobar(pk, cuf="").status_code, 200)
        self.assertEqual(CompraSorteo.objects.get().cuf, CUF)
        self.assertEqual(self.mostrador(cuf=OTRO_CUF).status_code, 409)

    def test_corregir_un_cuf_por_otro_ya_usado_no_acredita_y_conserva_el_envio(self):
        pk = self.subir().data["id"]
        self.assertEqual(self.mostrador(cuf=OTRO_CUF, nit="999999999", numero="200").status_code, 201)
        r = self.aprobar(pk, cuf=OTRO_CUF)
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "comprobante_repetido"))
        envio = FacturaEnviada.objects.get(pk=pk)
        self.assertEqual((envio.cuf, envio.estado, envio.compra_id), (CUF, "PENDIENTE", None))
        self.assertEqual(CompraSorteo.objects.count(), 1)

    def test_facturas_sin_cuf_conservan_el_flujo_manual_y_no_saltan_la_bandeja(self):
        pk = self.subir(cuf="").data["id"]
        r = self.mostrador(cuf="")
        self.assertEqual((r.status_code, r.data["codigo"]), (409, "ya_en_revision"))
        self.assertEqual(self.aprobar(pk).status_code, 200)
        self.assertEqual(CompraSorteo.objects.get().cuf, "")

    def test_identificadores_mal_formados_no_crean_compras_o_envios(self):
        for cuf in ("https://otro.test", "<script>", "NO-ES-CUF", "A" * 129):
            self.assertEqual(self.subir(cuf=cuf).status_code, 400)
            self.assertEqual(self.mostrador(cuf=cuf).status_code, 400)
        self.assertFalse(FacturaEnviada.objects.exists())
        self.assertFalse(CompraSorteo.objects.exists())

    def test_la_base_impide_cuf_aprobados_repetidos_y_valores_sin_normalizar(self):
        self.assertEqual(self.mostrador().status_code, 201)
        for cuf in (CUF, CUF.lower(), " " + CUF):
            with self.subTest(cuf=cuf), self.assertRaises(IntegrityError), transaction.atomic():
                CompraSorteo.objects.create(cuenta=self.otra, campania=self.campania, cuf=cuf,
                    comprobante=uuid.uuid4().hex, monto="300", clave_idempotencia=uuid.uuid4())


@skipUnless(connection.vendor == "postgresql", "Requiere bloqueos de PostgreSQL real")
@override_settings(SORTEO_CORREO_RECEPCION=(), EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class CufConcurrenciaTests(TransactionTestCase):
    def setUp(self):
        self.campania = Campania.objects.create(estado="ACTIVA", fecha_sorteo=HOY + timedelta(days=20))
        self.validador = Usuario.objects.create_user("recepcion@ejemplo.com", rol="VALIDADOR")
        self.cuentas = [CuentaFidelizacion.objects.create(nombres=f"Cliente{i}", apellidos="Prueba",
            correo=f"cliente{i}@ejemplo.com", estado="ACTIVA") for i in range(2)]
        self.codigos = [services.asegurar_codigo(c).codigo for c in self.cuentas]

    def en_hilos(self, trabajo):
        barrera = threading.Barrier(2)
        resultados = []
        def ejecutar(i):
            try:
                barrera.wait(timeout=5)
                trabajo(i)
                resultados.append("ok")
            except SorteoError as exc:
                resultados.append(exc.codigo)
            except Exception as exc:
                resultados.append(type(exc).__name__)
            finally:
                connection.close()
        hilos = [threading.Thread(target=ejecutar, args=(i,)) for i in range(2)]
        for hilo in hilos: hilo.start()
        for hilo in hilos:
            hilo.join(timeout=15)
            self.assertFalse(hilo.is_alive(), "La operación quedó esperando un bloqueo")
        return sorted(resultados)

    def test_dos_clientes_no_acreditan_el_mismo_cuf_a_la_vez(self):
        def trabajo(i):
            compras.registrar(self.validador, codigo=self.codigos[i], comprobante=f"F{i}", monto="300",
                clave=uuid.uuid4(), nit_emisor=str(123456789 + i), cuf=CUF, fecha_factura=HOY)
        self.assertEqual(self.en_hilos(trabajo), ["comprobante_repetido", "ok"])
        self.assertEqual(CompraSorteo.objects.count(), 1)
        self.assertEqual(TicketSorteo.objects.count(), 1)

    def test_dos_clientes_no_envian_el_mismo_cuf_a_la_vez(self):
        def trabajo(i):
            envios.enviar(self.cuentas[i], comprobante=f"F{i}", monto="300", foto="envios/prueba.png",
                clave=uuid.uuid4(), nit_emisor=str(123456789 + i), cuf=CUF, fecha_factura=HOY)
        self.assertEqual(self.en_hilos(trabajo), ["ok", "ya_en_revision"])
        self.assertEqual(FacturaEnviada.objects.count(), 1)
        self.assertFalse(CompraSorteo.objects.exists())

    def test_aprobar_campania_anterior_y_subir_en_la_nueva_comparten_candado(self):
        original = FacturaEnviada.objects.create(cuenta=self.cuentas[0], campania=self.campania, cuf=CUF,
            comprobante="100", monto="300", foto="envios/prueba.png", nit_emisor="123456789",
            fecha_factura=HOY, clave_idempotencia=uuid.uuid4())
        Campania.objects.filter(pk=self.campania.pk).update(estado="CERRADA")
        Campania.objects.create(estado="ACTIVA", fecha_sorteo=HOY + timedelta(days=20))
        dentro = threading.Event()
        continuar = threading.Event()
        intentando = threading.Event()
        comprobando = threading.Event()
        resultados = []
        sincronizar, bloquear, comprobar = tickets.sincronizar, identidad_factura.bloquear, identidad_factura.comprobar

        def pausar(*args, **kwargs):
            dentro.set()
            if not continuar.wait(timeout=10): raise RuntimeError("La prueba no liberó la aprobación")
            return sincronizar(*args, **kwargs)
        def candado(*args, **kwargs):
            if threading.current_thread().name == "envio_nuevo": intentando.set()
            return bloquear(*args, **kwargs)
        def consulta(*args, **kwargs):
            if threading.current_thread().name == "envio_nuevo": comprobando.set()
            return comprobar(*args, **kwargs)
        def ejecutar(funcion):
            try:
                funcion()
                resultados.append("ok")
            except SorteoError as exc:
                resultados.append(exc.codigo)
            except Exception as exc:
                resultados.append(type(exc).__name__)
            finally:
                connection.close()
        antigua = threading.Thread(target=ejecutar, args=(lambda: envios.aprobar(self.validador, original.pk),))
        nueva = threading.Thread(name="envio_nuevo", target=ejecutar, args=(lambda: envios.enviar(self.cuentas[1],
            comprobante="200", monto="300", foto="envios/otra.png", clave=uuid.uuid4(), nit_emisor="999999999",
            cuf=CUF, fecha_factura=HOY),))
        with mock.patch("sorteo.tickets.sincronizar", side_effect=pausar), \
             mock.patch("sorteo.identidad_factura.bloquear", side_effect=candado), \
             mock.patch("sorteo.identidad_factura.comprobar", side_effect=consulta):
            try:
                antigua.start()
                self.assertTrue(dentro.wait(timeout=5))
                nueva.start()
                self.assertTrue(intentando.wait(timeout=5))
                self.assertFalse(comprobando.wait(timeout=0.25), "El envío saltó el candado de la factura")
            finally:
                continuar.set()
                for hilo in (antigua, nueva):
                    if hilo.ident is not None: hilo.join(timeout=15)
            self.assertFalse(antigua.is_alive() or nueva.is_alive())
        self.assertEqual(sorted(resultados), ["comprobante_repetido", "ok"])
        self.assertEqual(CompraSorteo.objects.count(), 1)
        self.assertEqual(FacturaEnviada.objects.count(), 1)
        original.refresh_from_db()
        self.assertEqual(original.estado, "APROBADA")
