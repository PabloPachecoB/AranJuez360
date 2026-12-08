"""Bloquear y desbloquear una tarjeta desde el panel del Paseo: motivo obligatorio, auditoría, pase INACTIVE y
fuera del ranking. Solo el admin."""

import uuid
from decimal import Decimal
from unittest import mock

from empresas.models import Empresa
from sorteo.models import CodigoTarjeta, CompraSorteo, CuentaFidelizacion, EventoAuditoria, PaseWallet
from usuarios.models import Usuario

from .base import SorteoBase

E = CuentaFidelizacion.Estado


class BloqueoPanelTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.local = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        self.caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.local)
        self.admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.cuenta = CuentaFidelizacion.objects.create(
            nombres="Ana", apellidos="Prueba", correo="ana@ejemplo.com", celular="70000001", estado=E.ACTIVA)
        CodigoTarjeta.objects.create(cuenta=self.cuenta, codigo="PA-AAAA01")
        CompraSorteo.objects.create(
            cuenta=self.cuenta, campania=self.campania, empresa=self.local, codigo_tarjeta="PA-AAAA01",
            comprobante="F-1", monto=Decimal("400"), clave_idempotencia=uuid.uuid4(), aprobada_por=self.caja)
        PaseWallet.objects.create(cuenta=self.cuenta, plataforma=PaseWallet.Plataforma.GOOGLE, pase_id="x.1",
                                  estado_sync=PaseWallet.Sync.SINCRONIZADO)
        self.ruta = f"admin/cuentas/{self.cuenta.pk}/bloqueo/"
        publicar = mock.patch("sorteo.views.pase.resincronizar_si_existe")
        self.publicar = publicar.start()
        self.addCleanup(publicar.stop)

    def bloquear(self, bloquear=True, motivo="Cuenta duplicada de otra persona", usuario=None):
        self.client.force_authenticate(usuario or self.admin)
        return self.post(self.ruta, {"bloquear": bloquear, "motivo": motivo})

    def test_bloquear_audita_saca_del_ranking_y_actualiza_el_pase(self):
        r = self.bloquear()
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(r.data["estado"], E.BLOQUEADA)
        self.cuenta.refresh_from_db()
        self.assertEqual(self.cuenta.estado, E.BLOQUEADA)
        evento = EventoAuditoria.objects.get(cuenta=self.cuenta, tipo=EventoAuditoria.Tipo.CUENTA_BLOQUEADA)
        self.assertEqual((evento.actor, evento.detalle), (self.admin, "Cuenta duplicada de otra persona"))
        self.assertEqual(self.cuenta.pases.get().estado_sync, PaseWallet.Sync.PENDIENTE)  # el trabajador reintenta
        self.publicar.assert_called_once()
        ranking = self.get("admin/participantes/").data
        self.assertEqual(ranking["resultados"], [])
        # La ficha muestra el estado y la auditoría.
        ficha = self.get(f"admin/participantes/{self.cuenta.pk}/").data
        self.assertEqual(ficha["cuenta"]["estado"], E.BLOQUEADA)
        self.assertEqual(ficha["cuenta"]["auditoria"][0]["tipo"], EventoAuditoria.Tipo.CUENTA_BLOQUEADA)

    def test_desbloquear_vuelve_al_ranking(self):
        self.bloquear()
        r = self.bloquear(False, motivo="Se verificó con su carnet")
        self.assertEqual(r.data["estado"], E.ACTIVA)
        self.assertTrue(EventoAuditoria.objects.filter(
            cuenta=self.cuenta, tipo=EventoAuditoria.Tipo.CUENTA_DESBLOQUEADA).exists())
        self.assertEqual(len(self.get("admin/participantes/").data["resultados"]), 1)

    def test_motivo_obligatorio(self):
        r = self.bloquear(motivo="")
        self.assertEqual(r.status_code, 400)
        self.cuenta.refresh_from_db()
        self.assertEqual(self.cuenta.estado, E.ACTIVA)

    def test_bloquear_dos_veces_no_duplica_la_auditoria(self):
        self.bloquear()
        self.assertEqual(self.bloquear().status_code, 200)
        self.assertEqual(EventoAuditoria.objects.filter(tipo=EventoAuditoria.Tipo.CUENTA_BLOQUEADA).count(), 1)

    def test_cuenta_pendiente_no_se_bloquea(self):
        CuentaFidelizacion.objects.filter(pk=self.cuenta.pk).update(estado=E.PENDIENTE)
        self.assertEqual(self.bloquear().status_code, 409)

    def test_solo_el_admin(self):
        self.assertEqual(self.post(self.ruta, {"bloquear": True, "motivo": "fraude claro"}).status_code, 401)
        for rol in (Usuario.Rol.CAJERO, Usuario.Rol.NEGOCIO, Usuario.Rol.CLIENTE):
            otro = Usuario.objects.create_user(f"{rol}@x.bo", password="x", rol=rol, empresa=self.local)
            self.assertEqual(self.bloquear(usuario=otro).status_code, 403, rol)
        self.cuenta.refresh_from_db()
        self.assertEqual(self.cuenta.estado, E.ACTIVA)

    def test_bloquear_requiere_booleano(self):
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.post(self.ruta, {"bloquear": "si", "motivo": "fraude claro"}).status_code, 400)
