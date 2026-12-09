"""Configuración del admin y límites efectivos en las dos vías de aprobación."""
import shutil
import tempfile
import uuid
from datetime import datetime, time, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import override_settings
from django.utils import timezone

from empresas.models import Empresa
from sorteo import horarios
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, FacturaEnviada, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase
from .test_envios import _png

FRANJAS = [{"desde": "10:00", "hasta": "12:00"}, {"desde": "14:00", "hasta": "23:00"}]
HOY = timezone.localdate()


class HorariosTests(SorteoBase):
    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(
            inicio=HOY - timedelta(days=2), cierre=HOY + timedelta(days=2), fecha_sorteo=HOY + timedelta(days=3),
            bs_por_punto=300, horarios_validacion=FRANJAS, hora_cierre_validacion=time(19))
        self.campania.refresh_from_db()
        registro = self.activar().data
        self.codigo = registro["tarjeta"]["codigo"]
        self.sesion = registro["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        self.admin = Usuario.objects.create_user("admin@ejemplo.com", password="x", rol=Usuario.Rol.ADMIN)
        self.recepcion = Usuario.objects.create_user("recepcion@ejemplo.com", password="x", rol=Usuario.Rol.VALIDADOR)
        empresa = Empresa.objects.create(nombre="Otro local", email_contacto="otro@ejemplo.com")
        self.caja = Usuario.objects.create_user("caja@ejemplo.com", password="x", rol=Usuario.Rol.CAJERO, empresa=empresa)
        self.ruta = f"admin/campanias/{self.campania.pk}/horarios/"

    def reloj(self, valor, dia=HOY):
        return mock.patch("sorteo.horarios.ahora", return_value=datetime.combine(
            dia, time.fromisoformat(valor), tzinfo=ZoneInfo("America/La_Paz")))

    def configurar(self, **cambios):
        return self.post(self.ruta, {"horarios_validacion": FRANJAS, "hora_cierre_validacion": "19:00",
                                    "motivo": "Horario de atención de recepción", **cambios})

    def comprar(self, numero, clave=None, ruta="recepcion/compras/"):
        return self.post(ruta, {"codigo": self.codigo, "nit_emisor": "1020304025", "comprobante": numero,
                               "monto": "300", "clave": str(clave or uuid.uuid4()), "fecha_factura": HOY.isoformat()})

    def pendiente(self):
        return FacturaEnviada.objects.create(cuenta=self.cuenta, campania=self.campania, nit_emisor="1020304025",
            comprobante="PENDIENTE", monto="300", fecha_factura=HOY, foto="envios/prueba.png",
            clave_idempotencia=uuid.uuid4())

    def test_solo_admin_configura_y_otra_empresa_no_puede(self):
        self.assertIn(self.configurar().status_code, (401, 403))
        for usuario in (self.recepcion, self.caja):
            self.client.force_authenticate(usuario)
            self.assertEqual(self.configurar().status_code, 403)
        self.client.force_authenticate(None)
        respuesta = self.client.post(self.URL + self.ruta, {}, format="json", **self.auth(self.sesion))
        self.assertIn(respuesta.status_code, (401, 403))
        self.assertFalse(self.campania.eventos.exists())

    def test_admin_guarda_con_auditoria_sin_cambiar_reglas(self):
        self.client.force_authenticate(self.admin)
        respuesta = self.configurar(hora_cierre_validacion="18:30", bs_por_punto="1", fecha_sorteo="2030-01-01")
        self.assertEqual(respuesta.status_code, 200, respuesta.data)
        self.campania.refresh_from_db()
        self.assertEqual(self.campania.hora_cierre_validacion, time(18, 30))
        self.assertEqual(self.campania.bs_por_punto, 300)
        self.assertEqual(self.campania.fecha_sorteo, HOY + timedelta(days=3))
        evento = self.campania.eventos.get()
        self.assertEqual(evento.actor, self.admin)
        self.assertIn("18:30", evento.detalle)
        self.assertIn("Horario de atención", evento.detalle)

    def test_rechaza_franjas_invalidas_y_cambios_sin_motivo(self):
        self.client.force_authenticate(self.admin)
        for franjas in (None, {}, "10:00", [{"desde": "12:00", "hasta": "10:00"}],
                        [{"desde": "10:00", "hasta": "12:00"}, {"desde": "11:00", "hasta": "14:00"}],
                        [{"desde": "10:00", "hasta": "24:00"}], FRANJAS * 3,
                        [{"desde": "10:00", "hasta": "12:00", "otro": True}]):
            with self.subTest(franjas=franjas):
                self.assertEqual(self.configurar(horarios_validacion=franjas).status_code, 400)
        self.assertEqual(self.configurar(motivo=" ").status_code, 400)
        self.assertEqual(self.configurar(hora_cierre_validacion="25:00").status_code, 400)
        self.assertFalse(self.campania.eventos.exists())

    def test_franjas_del_mostrador_incluyen_inicio_y_excluyen_fin(self):
        self.client.force_authenticate(self.recepcion)
        for i, (hora, estado) in enumerate((('09:59', 409), ('10:00', 201), ('11:59:59', 201), ('12:00', 409),
                                            ('13:59', 409), ('14:00', 201), ('22:59:59', 201), ('23:00', 409))):
            with self.subTest(hora=hora), self.reloj(hora):
                respuesta = self.comprar(f"HORARIO-{i}")
                self.assertEqual(respuesta.status_code, estado, respuesta.data)
                if estado == 409:
                    self.assertEqual(respuesta.data["codigo"], "fuera_de_horario")
        self.assertEqual(CompraSorteo.objects.count(), 4)
        self.assertEqual(TicketSorteo.objects.count(), 4)

    def test_bandeja_no_aprueba_fuera_de_horario_y_reintento_no_duplica(self):
        envio = self.pendiente()
        self.client.force_authenticate(self.recepcion)
        ruta = f"recepcion/bandeja/{envio.pk}/aprobar/"
        with self.reloj("12:00"):
            respuesta = self.post(ruta)
        self.assertEqual((respuesta.status_code, respuesta.data["codigo"]), (409, "fuera_de_horario"))
        self.assertFalse(CompraSorteo.objects.exists())
        envio.refresh_from_db()
        self.assertEqual(envio.estado, "PENDIENTE")
        with self.reloj("14:00"):
            self.assertEqual(self.post(ruta).status_code, 200)
        with self.reloj("23:00"):
            self.assertEqual(self.post(ruta).status_code, 200)
        self.assertEqual(CompraSorteo.objects.count(), 1)
        self.assertEqual(TicketSorteo.objects.count(), 1)

    @override_settings(SORTEO_REGISTRO_EN_CAJA=True)
    def test_la_caja_de_un_local_no_elude_el_horario(self):
        self.client.force_authenticate(self.caja)
        with self.reloj("12:30"):
            respuesta = self.comprar("OTRO-CANAL", ruta="negocio/compras/")
        self.assertEqual((respuesta.status_code, respuesta.data["codigo"]), (409, "fuera_de_horario"))
        self.assertFalse(CompraSorteo.objects.exists())

    def test_corte_definitivo_de_19_horas_con_campania_activa_o_cerrada(self):
        envio = self.pendiente()
        self.client.force_authenticate(self.recepcion)
        for estado in (Campania.Estado.ACTIVA, Campania.Estado.CERRADA):
            Campania.objects.filter(pk=self.campania.pk).update(estado=estado)
            with self.reloj("19:00", self.campania.fecha_sorteo):
                respuesta = self.post(f"recepcion/bandeja/{envio.pk}/aprobar/")
            self.assertEqual((respuesta.status_code, respuesta.data["codigo"]), (409, "revision_finalizada"))
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        with self.reloj("18:59:59", self.campania.fecha_sorteo):
            self.assertEqual(self.post(f"recepcion/bandeja/{envio.pk}/aprobar/").status_code, 200)
        self.assertEqual(TicketSorteo.objects.count(), 1)

    def test_el_corte_final_tambien_impide_compras_nuevas(self):
        self.client.force_authenticate(self.recepcion)
        Campania.objects.filter(pk=self.campania.pk).update(fecha_sorteo=HOY)
        with self.reloj("19:00"):
            respuesta = self.comprar("DESPUES-DEL-SORTEO")
        self.assertEqual((respuesta.status_code, respuesta.data["codigo"]), (409, "revision_finalizada"))
        self.assertFalse(TicketSorteo.objects.exists())

    def test_no_reabre_el_corte_ni_por_horarios_ni_por_extender_fechas(self):
        self.client.force_authenticate(self.admin)
        with self.reloj("19:00", self.campania.fecha_sorteo):
            respuesta = self.configurar(hora_cierre_validacion="23:00")
            extender = self.post(f"admin/campanias/{self.campania.pk}/extender/", {
                "motivo": "No debe reabrir la lista", "cierre": (HOY + timedelta(days=8)).isoformat(),
                "fecha_sorteo": (HOY + timedelta(days=9)).isoformat()})
        self.assertEqual((respuesta.status_code, respuesta.data["codigo"]), (409, "revision_finalizada"))
        self.assertEqual((extender.status_code, extender.data["codigo"]), (409, "revision_finalizada"))
        self.assertFalse(self.campania.eventos.exists())

    def test_zona_horaria_de_bolivia_aunque_el_servidor_use_otra(self):
        # 03:00 UTC del día siguiente son las 23:00 en Bolivia: recepción está cerrada.
        instante = datetime.combine(HOY + timedelta(days=1), time(3), tzinfo=ZoneInfo("UTC"))
        self.client.force_authenticate(self.recepcion)
        with timezone.override("Asia/Tokyo"), mock.patch("django.utils.timezone.now", return_value=instante):
            respuesta = self.comprar("ZONA-HORARIA")
        self.assertEqual((respuesta.status_code, respuesta.data["codigo"]), (409, "fuera_de_horario"))

    def test_tarjeta_y_subida_siguen_disponibles_con_recepcion_cerrada(self):
        carpeta = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, carpeta, ignore_errors=True)
        with self.reloj("23:30"), override_settings(SORTEO_COMPROBANTES_DIR=carpeta):
            tarjeta = self.client.get(self.URL + "mi-tarjeta/", **self.auth(self.sesion))
            subida = self.client.post(self.URL + "mi-tarjeta/facturas/", {
                "nit_emisor": "1020304025", "comprobante": "FUERA-HORARIO", "monto": "300",
                "fecha_factura": HOY.isoformat(), "clave": str(uuid.uuid4()), "foto": _png(),
            }, format="multipart", **self.auth(self.sesion))
        self.assertEqual(tarjeta.status_code, 200)
        self.assertEqual(subida.status_code, 201, subida.data)
        self.assertFalse(TicketSorteo.objects.exists())

    def test_sin_franjas_se_puede_validar_de_noche_antes_del_corte(self):
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.configurar(horarios_validacion=[]).status_code, 200)
        self.client.force_authenticate(self.recepcion)
        with self.reloj("23:30"):
            self.assertEqual(self.comprar("SIN-RESTRICCION").status_code, 201)
