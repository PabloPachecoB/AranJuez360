"""Exportar a CSV el ranking y las compras: orden del ranking, contactos enmascarados, Excel en español,
sin fórmulas ejecutables, auditado y solo para el admin del Paseo."""

import uuid
from datetime import timedelta
from decimal import Decimal

from empresas.models import Empresa
from sorteo.models import CodigoTarjeta, CompraSorteo, CuentaFidelizacion, EventoCampania
from usuarios.models import Usuario

from .base import SorteoBase


class ExportarCsvTests(SorteoBase):
    def setUp(self):
        super().setUp()
        self.local = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        self.caja = Usuario.objects.create_user("caja@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=self.local)
        self.admin = Usuario.objects.create_user("admin@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.client.force_authenticate(self.admin)
        self.n = 0

    def cuenta(self, nombre):
        self.n += 1
        cuenta = CuentaFidelizacion.objects.create(
            nombres=nombre, apellidos="Prueba", correo=f"{nombre.lower()}@ejemplo.com", celular=f"7000000{self.n}",
            estado=CuentaFidelizacion.Estado.ACTIVA)
        CodigoTarjeta.objects.create(cuenta=cuenta, codigo=f"PA-AAAA{self.n:02d}")
        return cuenta

    def compra(self, cuenta, monto, minutos=0, estado=CompraSorteo.Estado.APROBADA):
        self.n += 1
        compra = CompraSorteo.objects.create(
            cuenta=cuenta, campania=self.campania, empresa=self.local, codigo_tarjeta="PA-X",
            comprobante=f"F-{self.n}", monto=Decimal(monto), clave_idempotencia=uuid.uuid4(), aprobada_por=self.caja,
            estado=estado)
        if minutos:
            CompraSorteo.objects.filter(pk=compra.pk).update(aprobada_en=compra.aprobada_en + timedelta(minutes=minutos))
        return compra

    def csv(self, tipo, **params):
        resp = self.get(f"admin/exportar/{tipo}/", data=params)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn(f"-{tipo}-", resp["Content-Disposition"])
        self.assertEqual(resp["Cache-Control"], "no-store")
        texto = b"".join(resp.streaming_content).decode("utf-8")
        self.assertTrue(texto.startswith("﻿"))  # BOM: Excel lee bien los acentos
        return [linea.split(";") for linea in texto[1:].strip().splitlines()]

    def test_ranking_en_orden_y_sin_contactos_completos(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto")
        self.compra(ana, "450.50")
        self.compra(beto, "250")
        filas = self.csv("ranking")
        self.assertEqual(filas[0][:3], ["Puesto", "Código", "Nombre"])
        self.assertEqual([f[2] for f in filas[1:]], ["Ana Prueba", "Beto Prueba"])
        primera = filas[1]
        self.assertEqual(primera[0], "1")
        self.assertEqual(primera[5], "2")         # 450,50 / 200 = 2 puntos
        self.assertEqual(primera[6], "450,50")    # coma decimal
        self.assertEqual(primera[7], "50,50")
        texto = ";".join(";".join(f) for f in filas)
        self.assertNotIn("ana@ejemplo.com", texto)
        self.assertNotIn("70000001", texto)
        self.assertEqual(primera[3], "a••••@ejemplo.com")

    def test_formulas_neutralizadas(self):
        malo = self.cuenta("=HYPERLINK(1)")
        self.compra(malo, "200")
        fila = self.csv("ranking")[1]
        self.assertTrue(fila[2].startswith("'="))

    def test_compras_con_devueltas_y_cajero(self):
        self.caja.first_name, self.caja.last_name = "Carla", "Caja"
        self.caja.save()
        ana = self.cuenta("Ana")
        self.compra(ana, "300")
        self.compra(ana, "100", minutos=2, estado=CompraSorteo.Estado.DEVUELTA)
        filas = self.csv("compras")
        self.assertEqual(filas[0][0], "Fecha")
        self.assertEqual([f[6] for f in filas[1:]], ["Aprobada", "Devuelta"])
        self.assertEqual(filas[1][7], "Carla Caja")
        self.assertEqual(filas[1][2], "Café X")

    def test_cada_descarga_queda_auditada(self):
        self.compra(self.cuenta("Ana"), "200")
        self.csv("ranking")
        self.csv("compras")
        eventos = EventoCampania.objects.filter(campania=self.campania, actor=self.admin)
        self.assertEqual(set(eventos.values_list("tipo", flat=True)),
                         {EventoCampania.Tipo.RANKING_CSV, EventoCampania.Tipo.COMPRAS_CSV})
        self.assertIn("1 participantes", eventos.get(tipo=EventoCampania.Tipo.RANKING_CSV).detalle)

    def test_campania_inexistente(self):
        self.assertEqual(self.get("admin/exportar/ranking/", data={"campania": 9999}).status_code, 404)

    def test_solo_el_admin(self):
        self.client.force_authenticate(None)
        for tipo in ("ranking", "compras"):
            self.assertEqual(self.get(f"admin/exportar/{tipo}/").status_code, 401)
        for rol in (Usuario.Rol.CAJERO, Usuario.Rol.NEGOCIO, Usuario.Rol.CLIENTE):
            self.client.force_authenticate(Usuario.objects.create_user(f"{rol}@y.bo", password="x", rol=rol))
            for tipo in ("ranking", "compras"):
                self.assertEqual(self.get(f"admin/exportar/{tipo}/").status_code, 403, rol)


class QuienRegistroTests(SorteoBase):
    """«Registró» muestra el nombre del cajero; sin nombre, el local; nunca el correo completo."""

    def test_nombre_local_o_correo_oculto(self):
        from sorteo.ranking import _persona
        local = Empresa.objects.create(nombre="Café X", email_contacto="cafe@x.bo")
        con_nombre = Usuario.objects.create_user("ana@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=local,
                                                 first_name="Ana", last_name="Caja")
        sin_nombre = Usuario.objects.create_user("beto@x.bo", password="x", rol=Usuario.Rol.CAJERO, empresa=local)
        admin = Usuario.objects.create_user("jefe@paseo.bo", password="x", rol=Usuario.Rol.ADMIN)
        self.assertEqual(_persona(con_nombre), "Ana Caja")
        self.assertEqual(_persona(sin_nombre), "Caja de Café X")
        self.assertEqual(_persona(admin), "j••••@paseo.bo")
        self.assertIsNone(_persona(None))

    def test_el_cajero_nuevo_necesita_nombre(self):
        dueno = Usuario.objects.create_user("dueno@x.bo", password="x", rol=Usuario.Rol.NEGOCIO,
                                            empresa=Empresa.objects.create(nombre="Tienda", email_contacto="t@x.bo"))
        self.client.force_authenticate(dueno)
        r = self.client.post("/api/v1/mi-empresa/cajeros/", {"email": "nuevo@x.bo"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("first_name", r.data)
