"""Panel del admin: ciclo de vida de las campañas del sorteo (todos los casos) y permisos."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.utils import timezone

from sorteo import campanias
from sorteo.models import Campania, EventoCampania, PaseWallet
from usuarios.models import Usuario

from .base import SorteoBase

E = Campania.Estado
HOY = timezone.localdate()


def dias(n):
    return (HOY + timedelta(days=n)).isoformat()


class CampaniasAdminTests(SorteoBase):
    RUTA = "admin/campanias/"

    def setUp(self):
        super().setUp()
        self.admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(self.admin)
        # La campaña de la base está activa sin fechas: la dejamos como un sorteo real en curso.
        Campania.objects.filter(pk=self.campania.pk).update(
            nombre="Sorteo de diciembre", cierre=HOY + timedelta(days=10), fecha_sorteo=HOY + timedelta(days=14),
            lanzada_en=timezone.now(), inicio=HOY - timedelta(days=20))
        self.campania.refresh_from_db()

    def panel(self):
        resp = self.get(self.RUTA)
        self.assertEqual(resp.status_code, 200, resp.data)
        return {c["id"]: c for c in resp.data["campanias"]}

    def accion(self, campania_id, accion, **datos):
        return self.post(f"{self.RUTA}{campania_id}/{accion}/", datos)

    def borrador(self, **cambios):
        datos = {"nombre": "Sorteo de verano", "bs_por_punto": "500", "cierre": dias(60), "fecha_sorteo": dias(65),
                 **cambios}
        resp = self.post(self.RUTA, datos)
        self.assertEqual(resp.status_code, 201, resp.data)
        return resp.data

    # --- permisos ---
    def test_solo_el_admin_del_paseo(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.get(self.RUTA).status_code, 401)
        for rol in (Usuario.Rol.NEGOCIO, Usuario.Rol.CAJERO, Usuario.Rol.CLIENTE):
            usuario = Usuario.objects.create_user(f"{rol}@x.bo", password="x", rol=rol)
            self.client.force_authenticate(usuario)
            self.assertEqual(self.get(self.RUTA).status_code, 403, rol)
            self.assertEqual(self.accion(self.campania.pk, "cerrar", motivo="no autorizado").status_code, 403, rol)
            self.assertEqual(self.post("admin/pases/reintentar/").status_code, 403, rol)
        self.assertEqual(Campania.objects.get(pk=self.campania.pk).estado, E.ACTIVA)

    # --- borradores ---
    def test_crear_borrador_y_validaciones(self):
        datos = self.borrador()
        self.assertEqual((datos["estado"], datos["bs_por_punto"]), ("BORRADOR", "500.00"))
        self.assertIn("editar", datos["acciones"])
        self.assertNotIn("lanzar", datos["acciones"])  # hay otro sorteo en curso
        self.assertIn("Primero cierra «Sorteo de diciembre»", datos["faltan_para_lanzar"][0])
        mal = self.post(self.RUTA, {"nombre": "X", "bs_por_punto": "0", "cierre": dias(10), "fecha_sorteo": dias(5)})
        self.assertEqual(mal.status_code, 400)
        self.assertIn("nombre", mal.data)
        self.assertIn("bs_por_punto", mal.data)
        fechas = self.post(self.RUTA, {"nombre": "Fechas al revés", "bs_por_punto": "200",
                                       "cierre": dias(10), "fecha_sorteo": dias(5)})
        self.assertEqual(fechas.status_code, 400)
        self.assertIn("fecha_sorteo", fechas.data)

    def test_un_borrador_se_edita_y_se_borra(self):
        datos = self.borrador()
        resp = self.client.patch(f"{self.URL}{self.RUTA}{datos['id']}/", {"bs_por_punto": "300"}, format="json")
        self.assertEqual((resp.status_code, resp.data["bs_por_punto"]), (200, "300.00"))
        self.assertEqual(self.client.delete(f"{self.URL}{self.RUTA}{datos['id']}/").status_code, 204)
        self.assertFalse(Campania.objects.filter(pk=datos["id"]).exists())

    # --- sorteo en curso ---
    def test_las_reglas_de_un_sorteo_lanzado_no_cambian_pero_el_nombre_si(self):
        ruta = f"{self.URL}{self.RUTA}{self.campania.pk}/"
        resp = self.client.patch(ruta, {"bs_por_punto": "500"}, format="json")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "reglas_fijas"))
        self.assertEqual(self.client.delete(ruta).status_code, 409)  # un sorteo lanzado no se borra
        resp = self.client.patch(ruta, {"nombre": "Gran Sorteo Navideño"}, format="json")
        self.assertEqual((resp.status_code, resp.data["nombre"]), (200, "Gran Sorteo Navideño"))
        self.assertEqual(resp.data["eventos"][0]["tipo"], "EDITADA")

    def test_pausar_pide_motivo_y_reanudar_vuelve_a_activo(self):
        self.assertEqual(self.accion(self.campania.pk, "pausar").status_code, 400)
        resp = self.accion(self.campania.pk, "pausar", motivo="Revisión de comprobantes")
        self.assertEqual(resp.status_code, 200, resp.data)
        datos = {c["id"]: c for c in resp.data["campanias"]}[self.campania.pk]
        self.assertEqual(datos["estado"], "PAUSADA")
        self.assertEqual(datos["acciones"], ["renombrar", "reanudar", "extender", "cerrar"])
        self.assertEqual((datos["eventos"][0]["detalle"], datos["eventos"][0]["actor"]),
                         ("Revisión de comprobantes", "admin@paseo.bo"))
        self.assertEqual(self.accion(self.campania.pk, "reanudar").status_code, 200)
        self.assertEqual(Campania.objects.get(pk=self.campania.pk).estado, E.ACTIVA)

    def test_no_se_reanuda_si_el_cierre_ya_paso(self):
        self.accion(self.campania.pk, "pausar", motivo="Feriado largo")
        Campania.objects.filter(pk=self.campania.pk).update(cierre=HOY - timedelta(days=1))
        self.assertNotIn("reanudar", self.panel()[self.campania.pk]["acciones"])
        resp = self.accion(self.campania.pk, "reanudar")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "cierre_vencido"))

    def test_extender_solo_alarga_y_queda_en_el_historial(self):
        corto = self.accion(self.campania.pk, "extender", motivo="Pedido de locales", cierre=dias(5))
        self.assertEqual(corto.status_code, 400)
        self.assertIn("cierre", corto.data)
        sin_motivo = self.accion(self.campania.pk, "extender", cierre=dias(30))
        self.assertEqual(sin_motivo.status_code, 400)
        resp = self.accion(self.campania.pk, "extender", motivo="Pedido de locales",
                           cierre=dias(30), fecha_sorteo=dias(35))
        self.assertEqual(resp.status_code, 200, resp.data)
        campania = Campania.objects.get(pk=self.campania.pk)
        self.assertEqual((campania.cierre, campania.fecha_sorteo),
                         (HOY + timedelta(days=30), HOY + timedelta(days=35)))
        self.assertEqual(campania.bs_por_punto, Decimal("200"))  # la regla no se toca
        evento = campania.eventos.first()
        self.assertEqual(evento.tipo, EventoCampania.Tipo.EXTENDIDA)
        self.assertIn("Pedido de locales", evento.detalle)

    def test_cerrar_antes_de_tiempo_pide_motivo(self):
        self.assertTrue(self.panel()[self.campania.pk]["cierre_anticipado"])
        self.assertEqual(self.accion(self.campania.pk, "cerrar").status_code, 400)
        self.assertEqual(self.accion(self.campania.pk, "cerrar", motivo="Cambio de reglas").status_code, 200)
        datos = self.panel()[self.campania.pk]
        self.assertEqual((datos["estado"], datos["acciones"]), ("CERRADA", []))
        resp = self.accion(self.campania.pk, "reanudar")  # una campaña cerrada no vuelve
        self.assertEqual(resp.status_code, 409)

    # --- cambio de sorteo de punta a punta ---
    def test_cerrar_y_lanzar_el_siguiente_con_otra_regla(self):
        siguiente = self.borrador(bs_por_punto="500")
        resp = self.accion(siguiente["id"], "lanzar")
        self.assertEqual((resp.status_code, resp.data["codigo"]), (409, "no_se_puede_lanzar"))
        self.accion(self.campania.pk, "cerrar", motivo="Fin del sorteo de diciembre")
        self.assertIn("lanzar", self.panel()[siguiente["id"]]["acciones"])
        resp = self.accion(siguiente["id"], "lanzar")
        self.assertEqual(resp.status_code, 200, resp.data)
        nueva = Campania.objects.get(pk=siguiente["id"])
        self.assertEqual((nueva.estado, nueva.inicio, nueva.lanzada_por), (E.ACTIVA, HOY, self.admin))
        datos = {c["id"]: c for c in resp.data["campanias"]}[nueva.pk]
        self.assertEqual(datos["eventos"][0]["detalle"], "Bs 500.00 = 1 punto")

    def test_no_se_lanza_sin_fechas_ni_con_cierre_vencido(self):
        self.accion(self.campania.pk, "cerrar", motivo="Terminado antes")
        sin = Campania.objects.create(nombre="Sin fechas")
        resp = self.accion(sin.pk, "lanzar")
        self.assertEqual(resp.status_code, 409)
        self.assertIn("Falta la fecha de cierre", resp.data["detail"])
        self.assertIn("Falta la fecha del sorteo", resp.data["detail"])
        futura = self.borrador(nombre="Empieza en enero", inicio=dias(20))
        self.assertIn("lánzala ese día", self.panel()[futura["id"]]["faltan_para_lanzar"][0])

    def test_cada_cambio_marca_los_pases_para_actualizarse(self):
        cuenta_pase = PaseWallet.objects.create(
            cuenta=self._cuenta(), plataforma=PaseWallet.Plataforma.GOOGLE, pase_id="pw-1",
            estado_sync=PaseWallet.Sync.SINCRONIZADO)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.accion(self.campania.pk, "extender", motivo="Más tiempo", cierre=dias(12))
        self.assertEqual(resp.status_code, 200, resp.data)
        cuenta_pase.refresh_from_db()
        self.assertEqual(cuenta_pase.estado_sync, PaseWallet.Sync.PENDIENTE)
        self.assertEqual(self.get(self.RUTA).data["pases"]["google"]["pendiente"], 1)  # el panel lo muestra

    def _cuenta(self):
        from sorteo.models import CuentaFidelizacion
        return CuentaFidelizacion.objects.create(nombres="Ana", apellidos="Rojas", correo="ana@ejemplo.com")

    # --- cierre automático y pases con error ---
    def test_al_vencer_el_cierre_se_cierra_solo(self):
        Campania.objects.filter(pk=self.campania.pk).update(cierre=HOY - timedelta(days=1))
        salida = StringIO()
        call_command("sincronizar_pases", stdout=salida)
        self.assertIn("1 sorteo(s) cerrado(s)", salida.getvalue())
        campania = Campania.objects.get(pk=self.campania.pk)
        self.assertEqual(campania.estado, E.CERRADA)
        evento = campania.eventos.first()
        self.assertEqual((evento.tipo, evento.actor), (EventoCampania.Tipo.CERRADA_AUTO, None))
        self.assertEqual(campanias.cerrar_vencidas(), 0)  # no repite

    def test_reintentar_pases_con_error(self):
        PaseWallet.objects.create(cuenta=self._cuenta(), plataforma=PaseWallet.Plataforma.APPLE, pase_id="pw-2",
                                  estado_sync=PaseWallet.Sync.ERROR)
        self.assertEqual(self.get(self.RUTA).data["pases"]["apple"]["error"], 1)
        resp = self.post("admin/pases/reintentar/")
        self.assertEqual((resp.status_code, resp.data["reintentados"]), (200, 1))
        self.assertEqual(resp.data["pases"]["apple"]["pendiente"], 1)
