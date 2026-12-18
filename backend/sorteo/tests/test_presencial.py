"""Atención en persona: recepción registra con el carnet y encuentra la tarjeta por la cédula."""

import uuid
from datetime import timedelta

from django.core import mail
from django.utils import timezone

from sorteo.models import Campania, CuentaFidelizacion, EventoAuditoria, TicketSorteo
from usuarios.models import Usuario

from .base import SorteoBase

HOY = timezone.localdate()
ROSA = {
    "nombres": "rosa", "apellidos": "quispe mamani", "cedula": "3456789 CB", "fecha_nacimiento": "1954-03-02",
    "explico_terminos": True, "firmo_terminos": True,
}


class AltaPresencialTests(SorteoBase):
    def setUp(self):
        super().setUp()
        Campania.objects.filter(pk=self.campania.pk).update(
            nombre="Navidad Paseo", bs_por_punto=200, monto_minimo_compra=50, prefijo_ticket="N",
            inicio=HOY - timedelta(days=4), cierre=HOY + timedelta(days=20), fecha_sorteo=HOY + timedelta(days=21))
        self.validador = Usuario.objects.create_user("recepcion@paseo.bo", password="x", rol=Usuario.Rol.VALIDADOR)
        self.client.force_authenticate(self.validador)

    def alta(self, **cambios):
        return self.post("recepcion/alta-presencial/", {**ROSA, **cambios})

    def test_crea_la_tarjeta_activa_sin_correo_ni_celular_y_sin_enviar_nada(self):
        r = self.alta()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["existente"], r.data["sin_contacto"], r.data["nombre"]), (False, True, "Rosa Q. M."))
        cuenta = CuentaFidelizacion.objects.get()
        self.assertEqual(cuenta.estado, CuentaFidelizacion.Estado.ACTIVA)
        self.assertEqual((cuenta.correo, cuenta.celular, cuenta.cedula), ("", "", "3456789 CB"))
        self.assertIsNotNone(cuenta.acepto_terminos_en)
        self.assertEqual(cuenta.codigos.get(activo=True).codigo, r.data["codigo"])
        self.assertEqual(len(mail.outbox), 0)
        registro = cuenta.eventos.get(tipo=EventoAuditoria.Tipo.REGISTRO)
        self.assertEqual(registro.actor, self.validador)
        self.assertIn("firmados en papel", registro.detalle)

    def test_sin_terminos_explicados_y_firmados_no_se_registra(self):
        for campo in ("explico_terminos", "firmo_terminos"):
            r = self.alta(**{campo: False})
            self.assertEqual(r.status_code, 400)
            self.assertIn(campo, r.data)
        self.assertFalse(CuentaFidelizacion.objects.exists())

    def test_el_mismo_carnet_usa_la_tarjeta_que_ya_tiene(self):
        primera = self.alta().data
        # Otra forma de escribir el mismo carnet (sin el lugar): es la misma persona.
        r = self.alta(cedula="3456789", nombres="Rosa Elena")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual((r.data["existente"], r.data["codigo"]), (True, primera["codigo"]))
        self.assertEqual(CuentaFidelizacion.objects.count(), 1)
        self.assertEqual(CuentaFidelizacion.objects.get().nombres, "Rosa")  # no se tocan los datos de la cuenta

    def test_si_un_familiar_ya_la_registro_por_internet_se_usa_esa(self):
        self.client.force_authenticate(None)
        en_linea = self.activar(cedula="3456789").data["tarjeta"]
        self.client.force_authenticate(self.validador)
        r = self.alta()
        self.assertEqual((r.status_code, r.data["existente"], r.data["sin_contacto"]), (200, True, False))
        self.assertEqual(r.data["codigo"], en_linea["codigo"])

    def test_una_tarjeta_bloqueada_no_se_reutiliza_ni_se_duplica(self):
        self.alta()
        CuentaFidelizacion.objects.update(estado=CuentaFidelizacion.Estado.BLOQUEADA)
        r = self.alta()
        self.assertEqual((r.status_code, r.data["codigo"]), (403, "cuenta_bloqueada"))
        self.assertEqual(CuentaFidelizacion.objects.count(), 1)

    def test_respeta_la_edad_minima_de_la_campania(self):
        r = self.alta(fecha_nacimiento=(HOY - timedelta(days=365 * 15)).isoformat())
        self.assertEqual(r.status_code, 400)
        self.assertIn("fecha_nacimiento", r.data)

    def test_buscar_por_cedula(self):
        codigo = self.alta().data["codigo"]
        r = self.post("recepcion/buscar-cedula/", {"cedula": "3456789"})
        self.assertEqual((r.status_code, r.data["codigo"], r.data["nombre"]), (200, codigo, "Rosa Q. M."))
        cuenta = CuentaFidelizacion.objects.get()
        self.assertTrue(cuenta.eventos.filter(tipo=EventoAuditoria.Tipo.RESOLUCION, actor=self.validador).exists())
        r = self.post("recepcion/buscar-cedula/", {"cedula": "7654321"})
        self.assertEqual((r.status_code, r.data["codigo"]), (404, "sin_tarjeta"))

    def test_registra_la_factura_y_entrega_los_tickets_para_imprimir(self):
        codigo = self.alta().data["codigo"]
        r = self.post("recepcion/compras/", {"codigo": codigo, "comprobante": "1", "monto": "450",
                                             "nit_emisor": "1020304025", "clave": str(uuid.uuid4()),
                                             "fecha_factura": HOY.isoformat()})
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(len(r.data["tickets_nuevos"]), 2)  # Bs 450 con Bs 200 por ticket
        self.assertEqual(TicketSorteo.objects.count(), 2)
        self.assertEqual(len(mail.outbox), 0)  # sin correo: los tickets se imprimen en recepción

    def test_solo_recepcion_o_admin(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.alta().status_code, 401)
        self.assertEqual(self.post("recepcion/buscar-cedula/", {"cedula": "3456789"}).status_code, 401)
        for rol in (Usuario.Rol.CLIENTE, Usuario.Rol.NEGOCIO, Usuario.Rol.PORTERO):
            self.client.force_authenticate(Usuario.objects.create_user(f"{rol}@x.bo", password="x", rol=rol))
            self.assertEqual(self.alta().status_code, 403, rol)
            self.assertEqual(self.post("recepcion/buscar-cedula/", {"cedula": "3456789"}).status_code, 403, rol)
        self.assertFalse(CuentaFidelizacion.objects.exists())

    def test_al_escanear_su_tarjeta_recepcion_sabe_que_no_tiene_correo(self):
        codigo = self.alta().data["codigo"]
        r = self.get(f"resolver/{codigo}/")
        self.assertEqual((r.status_code, r.data["sin_correo"]), (200, True))
