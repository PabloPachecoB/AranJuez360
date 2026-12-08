"""Pantalla «Pases Wallet» del admin: lista con estado, filtros y reintentar sin llamar a Google en la petición."""

from unittest import mock

from sorteo.models import CodigoTarjeta, CuentaFidelizacion, PaseWallet
from usuarios.models import Usuario

from .base import SorteoBase

S = PaseWallet.Sync
P = PaseWallet.Plataforma


class PasesAdminTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(self.admin)
        self.n = 0
        self.ok = self.pase("Ana", P.GOOGLE, S.SINCRONIZADO)
        self.mal = self.pase("Beto", P.GOOGLE, S.ERROR, error="404 class not found")
        self.cola = self.pase("Caro", P.APPLE, S.PENDIENTE)
        self.pase("Dani", P.GOOGLE, S.SIN_EMITIR)  # nunca la guardó: no se lista

    def pase(self, nombre, plataforma, estado, error=""):
        self.n += 1
        cuenta = CuentaFidelizacion.objects.create(
            nombres=nombre, apellidos="Prueba", correo=f"{nombre.lower()}@ejemplo.com", celular=f"7000000{self.n}",
            estado=CuentaFidelizacion.Estado.ACTIVA)
        CodigoTarjeta.objects.create(cuenta=cuenta, codigo=f"PA-AAAA{self.n:02d}")
        return PaseWallet.objects.create(cuenta=cuenta, plataforma=plataforma, pase_id=f"x.{self.n}",
                                         estado_sync=estado, ultimo_error=error)

    def test_lista_con_estado_y_resumen(self):
        datos = self.get("admin/pases/").data
        self.assertEqual(datos["total"], 3)
        self.assertEqual({r["nombre"] for r in datos["resultados"]}, {"Ana Prueba", "Beto Prueba", "Caro Prueba"})
        error = next(r for r in datos["resultados"] if r["estado"] == S.ERROR)
        self.assertEqual(error["error"], "404 class not found")
        self.assertEqual(datos["resumen"]["google"]["error"], 1)
        self.assertEqual(datos["resumen"]["apple"]["pendiente"], 1)

    def test_filtros(self):
        self.assertEqual([r["nombre"] for r in self.get("admin/pases/", data={"estado": "ERROR"}).data["resultados"]],
                         ["Beto Prueba"])
        self.assertEqual(self.get("admin/pases/", data={"plataforma": "APPLE"}).data["total"], 1)
        self.assertEqual(self.get("admin/pases/", data={"q": "PA-AAAA01"}).data["total"], 1)
        self.assertEqual(self.get("admin/pases/", data={"q": "ana"}).data["total"], 1)

    def test_reintentar_pone_en_cola_sin_llamar_a_google(self):
        with mock.patch("sorteo.pase.publicar_google") as publicar:
            r = self.post(f"admin/pases/{self.mal.pk}/reintentar/")
        self.assertEqual(r.data["estado"], S.PENDIENTE)
        publicar.assert_not_called()
        self.mal.refresh_from_db()
        self.assertEqual(self.mal.estado_sync, S.PENDIENTE)
        # Uno al día no cambia.
        self.assertEqual(self.post(f"admin/pases/{self.ok.pk}/reintentar/").data["estado"], S.SINCRONIZADO)

    def test_solo_el_admin(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.get("admin/pases/").status_code, 401)
        for rol in (Usuario.Rol.CAJERO, Usuario.Rol.NEGOCIO, Usuario.Rol.CLIENTE):
            self.client.force_authenticate(Usuario.objects.create_user(f"{rol}@x.bo", password="x", rol=rol))
            self.assertEqual(self.get("admin/pases/").status_code, 403, rol)
            self.assertEqual(self.post(f"admin/pases/{self.mal.pk}/reintentar/").status_code, 403, rol)
