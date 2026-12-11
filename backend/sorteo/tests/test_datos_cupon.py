"""Completar la cédula y la fecha de nacimiento del cupón en tarjetas creadas antes de pedirlas.

El titular solo completa lo que falta; recepción (por el código de la tarjeta) y el admin pueden cargar o
corregir. Todo queda auditado sin los valores, y nadie ajeno a esos roles puede hacerlo.
"""
from datetime import date

from sorteo.models import Campania, CodigoTarjeta, CuentaFidelizacion, EventoAuditoria
from usuarios.models import Usuario

from .base import SorteoBase

DATOS = {"cedula": "7654321-1b", "fecha_nacimiento": "1988-02-29"}


class DatosCuponTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        # Tarjeta creada antes de pedir los datos del cupón.
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(cedula="", fecha_nacimiento=None)
        self.codigo = CodigoTarjeta.objects.get(cuenta=self.cuenta, activo=True).codigo

    def recargar(self):
        self.cuenta.refresh_from_db()
        return self.cuenta

    def como(self, rol):
        usuario = Usuario.objects.create_user(f"{rol.lower()}@paseo.bo", password="x", rol=rol)
        self.client.force_authenticate(usuario)
        return usuario

    # --- titular ---
    def test_mi_tarjeta_avisa_que_faltan_sin_revelar_valores(self):
        datos = self.get("mi-tarjeta/", **self.auth(self.sesion)).data
        self.assertEqual(datos["faltan_datos_cupon"], ["cedula", "fecha_nacimiento"])
        self.assertNotIn("cedula", datos)

    def test_el_titular_completa_lo_que_falta_y_queda_auditado(self):
        resp = self.post("mi-tarjeta/datos-cupon/", DATOS, **self.auth(self.sesion))
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.data["faltan_datos_cupon"], [])
        cuenta = self.recargar()
        self.assertEqual((cuenta.cedula, cuenta.fecha_nacimiento), ("7654321-1B", date(1988, 2, 29)))
        evento = EventoAuditoria.objects.filter(cuenta=cuenta, tipo=EventoAuditoria.Tipo.DATOS_CORREGIDOS).get()
        self.assertIn("titular", evento.detalle)
        self.assertNotIn("7654321", evento.detalle)
        self.assertEqual(self.get("mi-tarjeta/", **self.auth(self.sesion)).data["faltan_datos_cupon"], [])

    def test_el_titular_no_cambia_datos_ya_registrados(self):
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(cedula="1111111")
        resp = self.post("mi-tarjeta/datos-cupon/", DATOS, **self.auth(self.sesion))
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["codigo"], "datos_cupon_registrados")
        cuenta = self.recargar()
        self.assertEqual((cuenta.cedula, cuenta.fecha_nacimiento), ("1111111", None))

    def test_el_titular_puede_repetir_la_cedula_que_ya_tiene_y_completar_la_fecha(self):
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(cedula="7654321-1B")
        resp = self.post("mi-tarjeta/datos-cupon/", DATOS, **self.auth(self.sesion))
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(self.recargar().fecha_nacimiento, date(1988, 2, 29))
        self.assertIn("Completó: fecha de nacimiento",
                      EventoAuditoria.objects.get(tipo=EventoAuditoria.Tipo.DATOS_CORREGIDOS).detalle)

    def test_datos_invalidos(self):
        for malo in ({"cedula": "#", "fecha_nacimiento": "1990-01-01"},
                     {"cedula": "1234567", "fecha_nacimiento": "2999-01-01"},
                     {"cedula": "1234567"}):
            resp = self.post("mi-tarjeta/datos-cupon/", malo, **self.auth(self.sesion))
            self.assertEqual(resp.status_code, 400, malo)
        self.assertEqual(self.recargar().cedula, "")

    def test_sin_sesion_de_tarjeta_no_se_puede(self):
        self.assertEqual(self.post("mi-tarjeta/datos-cupon/", DATOS).status_code, 401)
        self.como(Usuario.Rol.ADMIN)  # un usuario del panel no es titular
        self.assertIn(self.post("mi-tarjeta/datos-cupon/", DATOS).status_code, (401, 403))

    # --- recepción ---
    def test_recepcion_ve_que_faltan_al_escanear(self):
        self.como(Usuario.Rol.VALIDADOR)
        self.assertEqual(self.get(f"resolver/{self.codigo}/").data["faltan_datos_cupon"],
                         ["cedula", "fecha_nacimiento"])

    def test_la_caja_de_un_local_no_ve_ese_dato(self):
        from empresas.models import Empresa
        local = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        self.client.force_authenticate(Usuario.objects.create_user(
            "caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=local))
        self.assertNotIn("faltan_datos_cupon", self.get(f"resolver/{self.codigo}/").data)

    def test_recepcion_carga_y_corrige_por_el_codigo(self):
        validador = self.como(Usuario.Rol.VALIDADOR)
        resp = self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo.lower()})
        self.assertEqual(resp.status_code, 200, resp.data)
        resp = self.post("recepcion/datos-cupon/", {"cedula": "999999", "fecha_nacimiento": "1988-02-29",
                                                    "codigo": self.codigo})
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(self.recargar().cedula, "999999")
        eventos = EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.DATOS_CORREGIDOS, actor=validador)
        self.assertEqual(eventos.count(), 2)
        self.assertIn("Corrigió: cédula (recepción)", eventos.first().detalle)

    def test_recepcion_con_codigo_invalido_o_revocado(self):
        self.como(Usuario.Rol.VALIDADOR)
        self.assertEqual(self.post("recepcion/datos-cupon/", {**DATOS, "codigo": "PA-ZZZZZZ"}).status_code, 404)
        CodigoTarjeta.objects.filter(codigo=self.codigo).update(activo=False)
        self.assertEqual(self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo}).status_code, 404)
        self.assertEqual(self.recargar().cedula, "")

    def test_solo_recepcion_usa_su_ruta(self):
        for rol in (Usuario.Rol.CAJERO, Usuario.Rol.NEGOCIO, Usuario.Rol.CLIENTE, Usuario.Rol.ADMIN):
            self.como(rol)
            self.assertEqual(self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo}).status_code,
                             403, rol)
        self.client.force_authenticate(None)
        self.assertEqual(self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo}).status_code, 401)
        self.assertEqual(self.recargar().cedula, "")

    # --- admin ---
    def test_admin_carga_por_id_y_otros_roles_no(self):
        for rol in (Usuario.Rol.VALIDADOR, Usuario.Rol.CAJERO, Usuario.Rol.CLIENTE):
            self.como(rol)
            self.assertEqual(self.post(f"admin/cuentas/{self.cuenta.pk}/datos-cupon/", DATOS).status_code, 403, rol)
        admin = self.como(Usuario.Rol.ADMIN)
        self.assertEqual(self.post(f"admin/cuentas/{self.cuenta.pk}/datos-cupon/", DATOS).status_code, 200)
        self.assertEqual(self.recargar().cedula, "7654321-1B")
        self.assertTrue(EventoAuditoria.objects.filter(actor=admin, detalle__contains="administración").exists())
        self.assertEqual(self.post("admin/cuentas/999999/datos-cupon/", DATOS).status_code, 404)

    def test_una_tarjeta_dada_de_baja_no_se_completa(self):
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(estado=CuentaFidelizacion.Estado.BAJA)
        self.como(Usuario.Rol.ADMIN)
        self.assertEqual(self.post(f"admin/cuentas/{self.cuenta.pk}/datos-cupon/", DATOS).status_code, 404)


class MayoriaDeEdadTests(SorteoBase):
    """Solo participan mayores de 18 años: lo controla el registro y también completar los datos del cupón."""

    def hace_anios(self, anios, dias=0):
        from datetime import timedelta
        from django.utils import timezone
        hoy = timezone.localdate()
        try:
            fecha = hoy.replace(year=hoy.year - anios)
        except ValueError:  # hoy es 29/02
            fecha = hoy.replace(year=hoy.year - anios, day=28)
        return (fecha + timedelta(days=dias)).isoformat()

    def test_registro_rechaza_menores_de_18(self):
        resp = self.registrar(fecha_nacimiento=self.hace_anios(18, dias=1))  # cumple 18 mañana
        self.assertEqual(resp.status_code, 400)
        self.assertIn("mayores de 18", str(resp.data["fecha_nacimiento"]))
        self.assertFalse(CuentaFidelizacion.objects.exists())

    def test_registro_acepta_a_quien_cumple_18_hoy(self):
        self.assertEqual(self.registrar(fecha_nacimiento=self.hace_anios(18)).status_code, 201)

    def test_completar_datos_tambien_exige_18(self):
        sesion = self.activar().data["sesion"]
        CuentaFidelizacion.objects.update(cedula="", fecha_nacimiento=None)
        resp = self.post("mi-tarjeta/datos-cupon/", {"cedula": "1234567", "fecha_nacimiento": self.hace_anios(10)},
                         **self.auth(sesion))
        self.assertEqual(resp.status_code, 400)
        self.assertIsNone(CuentaFidelizacion.objects.get().fecha_nacimiento)


class CumpleEdadMinimaTests(SorteoBase):
    def test_29_de_febrero(self):
        from sorteo.identidad import cumple_edad_minima
        self.assertEqual(cumple_edad_minima(date(2008, 2, 29), 18), date(2026, 3, 1))
        self.assertEqual(cumple_edad_minima(date(2006, 2, 28), 18), date(2024, 2, 28))
        self.assertEqual(cumple_edad_minima(date(2004, 2, 29), 18), date(2022, 3, 1))


class EdadPorCampaniaTests(SorteoBase):
    """La edad mínima es de cada campaña: se aplica al registrarse, al subir una factura y al aprobarla."""

    def setUp(self):
        super().setUp()
        from django.utils import timezone
        from datetime import timedelta
        hoy = timezone.localdate()
        Campania.objects.filter(pk=self.campania.pk).update(
            inicio=hoy - timedelta(days=3), cierre=hoy + timedelta(days=20), fecha_sorteo=hoy + timedelta(days=21))
        self.campania.refresh_from_db()
        self.validador = Usuario.objects.create_user("rec@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR)

    def menor(self):
        from django.utils import timezone
        return date(timezone.localdate().year - 15, 1, 1).isoformat()

    def aprobar(self, codigo):
        import uuid
        from django.utils import timezone
        self.client.force_authenticate(self.validador)
        return self.post("recepcion/compras/", {"codigo": codigo, "comprobante": "77", "monto": "300",
                                                "nit_emisor": "1020304025", "clave": str(uuid.uuid4()),
                                                "fecha_factura": timezone.localdate().isoformat()})

    def test_campania_sin_limite_acepta_menores(self):
        Campania.objects.filter(pk=self.campania.pk).update(edad_minima=0)
        self.assertEqual(self.registrar(fecha_nacimiento=self.menor()).status_code, 201)

    def test_otra_edad_minima(self):
        Campania.objects.filter(pk=self.campania.pk).update(edad_minima=21)
        from django.utils import timezone
        veinte = date(timezone.localdate().year - 20, 1, 1).isoformat()
        resp = self.registrar(fecha_nacimiento=veinte)
        self.assertEqual(resp.status_code, 400)
        self.assertIn("mayores de 21", str(resp.data["fecha_nacimiento"]))

    def test_sin_campania_en_curso_se_registra_pero_no_suma_si_luego_exige_edad(self):
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.PAUSADA)
        sesion = self.activar(fecha_nacimiento=self.menor()).data
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.ACTIVA)
        resp = self.aprobar(sesion["tarjeta"]["codigo"])
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["codigo"], "edad_minima")
        from sorteo.models import CompraSorteo, TicketSorteo
        self.assertFalse(CompraSorteo.objects.exists())
        self.assertFalse(TicketSorteo.objects.exists())

    def test_sin_fecha_de_nacimiento_no_se_aprueba(self):
        codigo = self.activar().data["tarjeta"]["codigo"]
        CuentaFidelizacion.objects.update(fecha_nacimiento=None)
        resp = self.aprobar(codigo)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["codigo"], "falta_fecha_nacimiento")
        self.assertIn("en recepción", resp.data["detail"])

    def test_mayor_de_edad_se_aprueba(self):
        codigo = self.activar().data["tarjeta"]["codigo"]
        self.assertEqual(self.aprobar(codigo).status_code, 201)

    def test_la_edad_no_se_cambia_con_la_campania_lanzada(self):
        admin = Usuario.objects.create_user("jefe@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(admin)
        resp = self.client.patch(f"{self.URL}admin/campanias/{self.campania.pk}/",
                                 {"nombre": self.campania.nombre, "bs_por_punto": "200", "edad_minima": 0},
                                 format="json")
        self.assertEqual(resp.status_code, 409)
        self.campania.refresh_from_db()
        self.assertEqual(self.campania.edad_minima, 18)


class DatosCongeladosTrasElCorteTests(SorteoBase):
    """Revisión de Alan (#84): pasado el corte de la campaña cerrada, la lista oficial ya no cambia; los datos
    de quien tiene tickets en ella solo los corrige el admin, y queda el valor previo enmascarado."""

    def setUp(self):
        super().setUp()
        from datetime import timedelta
        from django.utils import timezone
        from sorteo.models import TicketSorteo
        self.sesion = self.activar().data["sesion"]
        self.cuenta = CuentaFidelizacion.objects.get()
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(cedula="1234567 LP")
        self.codigo = CodigoTarjeta.objects.get(cuenta=self.cuenta, activo=True).codigo
        TicketSorteo.objects.create(campania=self.campania, cuenta=self.cuenta, numero=1)
        Campania.objects.filter(pk=self.campania.pk).update(
            estado=Campania.Estado.CERRADA, fecha_sorteo=timezone.localdate() - timedelta(days=1))

    def como(self, rol):
        self.client.force_authenticate(Usuario.objects.create_user(f"{rol.lower()}@paseo.bo", password="x", rol=rol))

    def test_recepcion_no_corrige_ni_completa_tras_el_corte(self):
        self.como(Usuario.Rol.VALIDADOR)
        resp = self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo})
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["codigo"], "datos_cupon_congelados")
        self.cuenta.refresh_from_db()
        self.assertEqual(self.cuenta.cedula, "1234567 LP")

    def test_el_titular_tampoco_completa_lo_que_falta(self):
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(fecha_nacimiento=None)
        resp = self.post("mi-tarjeta/datos-cupon/", {"cedula": "1234567 LP", "fecha_nacimiento": "1990-05-17"},
                         **self.auth(self.sesion))
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.data["codigo"], "datos_cupon_congelados")

    def test_el_admin_corrige_y_queda_el_valor_previo_enmascarado(self):
        self.como(Usuario.Rol.ADMIN)
        resp = self.post(f"admin/cuentas/{self.cuenta.pk}/datos-cupon/", DATOS)
        self.assertEqual(resp.status_code, 200, resp.data)
        evento = EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.DATOS_CORREGIDOS).latest("pk")
        self.assertIn("cerrada; antes: cédula ···567", evento.detalle)
        self.assertIn("fecha de nacimiento año 1990", evento.detalle)
        self.assertNotIn("1234567", evento.detalle)
        self.assertNotIn("1990-05-17", evento.detalle)

    def test_antes_del_corte_recepcion_si_completa(self):
        from datetime import timedelta
        from django.utils import timezone
        Campania.objects.filter(pk=self.campania.pk).update(fecha_sorteo=timezone.localdate() + timedelta(days=1))
        self.como(Usuario.Rol.VALIDADOR)
        self.assertEqual(self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo}).status_code, 200)

    def test_con_una_campania_nueva_se_vuelve_a_corregir_en_recepcion(self):
        Campania.objects.create(nombre="Siguiente", estado=Campania.Estado.ACTIVA, prefijo_ticket="S")
        self.como(Usuario.Rol.VALIDADOR)
        self.assertEqual(self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo}).status_code, 200)

    def test_sin_tickets_en_la_cerrada_no_se_congela(self):
        from sorteo.models import TicketSorteo
        TicketSorteo.objects.all().delete()
        self.como(Usuario.Rol.VALIDADOR)
        self.assertEqual(self.post("recepcion/datos-cupon/", {**DATOS, "codigo": self.codigo}).status_code, 200)
