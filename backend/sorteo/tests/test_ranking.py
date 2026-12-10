"""Ranking del sorteo: más puntos primero; el primero es el ganador. Solo el admin del Paseo lo ve."""

import uuid
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from empresas.models import Empresa
from sorteo.models import Campania, CodigoTarjeta, CompraSorteo, CuentaFidelizacion
from usuarios.models import Usuario

from .base import SorteoBase

AHORA = timezone.now()


class RankingTests(SorteoBase):
    RUTA = "admin/participantes/"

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

    def compra(self, cuenta, monto, minutos=0, campania=None, estado=CompraSorteo.Estado.APROBADA):
        self.n += 1
        compra = CompraSorteo.objects.create(
            cuenta=cuenta, campania=campania or self.campania, empresa=self.local, codigo_tarjeta="PA-X",
            comprobante=f"F-{self.n}", monto=Decimal(monto), clave_idempotencia=uuid.uuid4(), aprobada_por=self.caja,
            estado=estado)
        CompraSorteo.objects.filter(pk=compra.pk).update(aprobada_en=AHORA + timedelta(minutes=minutos))
        return compra

    def ranking(self, **params):
        resp = self.get(self.RUTA, data=params) if params else self.get(self.RUTA)
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.data

    def test_mas_puntos_primero_y_desempates(self):
        ana, beto, caro, dani = (self.cuenta(n) for n in ("Ana", "Beto", "Caro", "Dani"))
        self.compra(ana, "450")             # 2 puntos
        self.compra(beto, "250")            # 1 punto, más monto que Caro
        self.compra(caro, "200", minutos=5)  # 1 punto, llegó después que Dani
        self.compra(dani, "200", minutos=1)  # 1 punto
        datos = self.ranking()
        self.assertEqual([r["nombre"] for r in datos["resultados"]],
                         ["Ana Prueba", "Beto Prueba", "Dani Prueba", "Caro Prueba"])
        self.assertEqual([r["puesto"] for r in datos["resultados"]], [1, 2, 3, 4])
        self.assertEqual((datos["resultados"][0]["puntos"], datos["resultados"][0]["sobrante"]), (2, "50.00"))
        self.assertEqual(datos["resumen"], {"participantes": 4, "puntos": 5, "monto": "1100.00"})
        self.assertFalse(datos["empate_en_puntos"])
        self.assertIsNone(datos["ganador"])  # el sorteo sigue en curso: aún no hay ganador oficial

    def test_ganador_al_cerrar_y_aviso_de_empate(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto")
        self.compra(ana, "300")
        self.compra(beto, "250")  # mismo punto que Ana: decide el desempate
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        datos = self.ranking()
        self.assertEqual(datos["ganador"]["nombre"], "Ana Prueba")
        self.assertTrue(datos["empate_en_puntos"])
        self.assertIn("quien compró más", datos["desempate"])

    def test_sin_puntos_no_hay_ganador(self):
        self.compra(self.cuenta("Ana"), "150")  # 0 puntos: aparece en el ranking, pero no participa
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        datos = self.ranking()
        self.assertEqual(len(datos["resultados"]), 1)
        self.assertIsNone(datos["ganador"])

    def test_la_ficha_muestra_el_puesto_real(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto")
        self.compra(ana, "900")
        self.compra(beto, "300")
        resp = self.get(f"{self.RUTA}{beto.pk}/")
        self.assertEqual(resp.data["participante"]["puesto"], 2)

    def test_una_cuenta_bloqueada_no_compite_ni_gana(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto")
        self.compra(ana, "5000")
        self.compra(beto, "400")
        CuentaFidelizacion.objects.filter(pk=ana.pk).update(estado=CuentaFidelizacion.Estado.BLOQUEADA)
        Campania.objects.filter(pk=self.campania.pk).update(estado=Campania.Estado.CERRADA)
        datos = self.ranking()
        self.assertEqual([r["nombre"] for r in datos["resultados"]], ["Beto Prueba"])
        self.assertEqual(datos["ganador"]["nombre"], "Beto Prueba")
        self.assertEqual(self.get(f"{self.RUTA}{ana.pk}/").data["participante"]["puesto"], None)

    def test_un_ticket_ilegible_no_rompe_el_pdf(self):
        import tempfile

        from django.core.files.base import ContentFile
        from django.test import override_settings

        ana = self.cuenta("Ana")
        with tempfile.TemporaryDirectory() as carpeta, override_settings(SORTEO_COMPROBANTES_DIR=carpeta):
            compra = self.compra(ana, "250")
            compra.foto.save("ticket.jpg", ContentFile(b"\xff\xd8\xff\xe0 esto no es una foto"))
            resp = self.get(f"{self.RUTA}{ana.pk}/pdf/")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b"%PDF"))

    def test_devoluciones_y_otras_campanias_no_cuentan(self):
        ana, beto = self.cuenta("Ana"), self.cuenta("Beto")
        self.compra(ana, "1000", estado=CompraSorteo.Estado.DEVUELTA)
        self.compra(ana, "100")
        self.compra(beto, "200")
        anterior = Campania.objects.create(estado=Campania.Estado.CERRADA, nombre="Anterior")
        self.compra(ana, "5000", campania=anterior)
        datos = self.ranking()
        self.assertEqual([r["nombre"] for r in datos["resultados"]], ["Beto Prueba", "Ana Prueba"])
        self.assertEqual(datos["campania"]["id"], self.campania.pk)  # por defecto, el sorteo en curso
        otra = self.ranking(campania=anterior.pk)
        self.assertEqual([(r["nombre"], r["puntos"]) for r in otra["resultados"]], [("Ana Prueba", 25)])
        self.assertEqual({c["id"] for c in datos["campanias"]}, {self.campania.pk, anterior.pk})

    def test_buscar_conserva_el_puesto_real(self):
        for i, nombre in enumerate(("Ana", "Beto", "Caro")):
            self.compra(self.cuenta(nombre), str(900 - i * 100))
        datos = self.ranking(q="caro")
        self.assertEqual([(r["nombre"], r["puesto"]) for r in datos["resultados"]], [("Caro Prueba", 3)])
        self.assertEqual(datos["total"], 1)
        self.assertEqual(datos["resumen"]["participantes"], 3)  # el resumen es de toda la campaña
        codigo = CodigoTarjeta.objects.get(cuenta__nombres="Beto").codigo
        self.assertEqual(self.ranking(q=codigo.lower())["resultados"][0]["puesto"], 2)
        self.assertEqual(self.ranking(q="nadie")["resultados"], [])

    def test_paginas(self):
        for i in range(12):
            self.compra(self.cuenta(f"P{i:02d}"), str(1200 - i))
        segunda = self.ranking(pagina=2)
        self.assertEqual((segunda["pagina"], segunda["paginas"], segunda["total"]), (2, 2, 12))
        self.assertEqual([r["puesto"] for r in segunda["resultados"]], [11, 12])
        self.assertEqual(self.ranking(pagina=99)["pagina"], 2)

    def test_ficha_con_todas_sus_compras(self):
        ana = self.cuenta("Ana")
        self.compra(ana, "150")
        self.compra(ana, "80", estado=CompraSorteo.Estado.DEVUELTA)
        resp = self.get(f"{self.RUTA}{ana.pk}/")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual((resp.data["participante"]["puesto"], resp.data["participante"]["monto"]), (1, "150.00"))
        self.assertEqual([c["estado"] for c in resp.data["compras"]], ["DEVUELTA", "APROBADA"])
        self.assertEqual(resp.data["compras"][1]["local"], "Café X")
        sin_compras = self.cuenta("Beto")
        ficha = self.get(f"{self.RUTA}{sin_compras.pk}/")
        self.assertEqual(ficha.status_code, 200)
        self.assertEqual(ficha.data["participante"]["monto"], "0.00")
        self.assertEqual(ficha.data["compras"], [])

    def _jpeg(self, ancho=1200, alto=1600, orientacion=None):
        from io import BytesIO

        from django.core.files.uploadedfile import SimpleUploadedFile
        from PIL import Image

        salida = BytesIO()
        img = Image.new("RGB", (ancho, alto), "white")
        if orientacion:
            exif = Image.Exif()
            exif[0x0112] = orientacion
            img.save(salida, "JPEG", quality=90, exif=exif)
        else:
            img.save(salida, "JPEG", quality=90)
        return SimpleUploadedFile("ticket.jpg", salida.getvalue(), content_type="image/jpeg"), salida.getvalue()

    def test_pdf_del_historial_con_fotos_nitidas_y_auditado(self):
        import tempfile

        from django.test import override_settings

        from sorteo.models import EventoAuditoria

        ana = self.cuenta("Ana")
        with tempfile.TemporaryDirectory() as carpeta, override_settings(SORTEO_COMPROBANTES_DIR=carpeta):
            con_foto = self.compra(ana, "250")
            archivo, original = self._jpeg()
            con_foto.foto.save("ticket.jpg", archivo)
            girada = self.compra(ana, "100", minutos=1)
            girada.foto.save("ticket.jpg", self._jpeg(orientacion=6)[0])
            self.compra(ana, "80", minutos=2, estado=CompraSorteo.Estado.DEVUELTA)
            resp = self.get(f"{self.RUTA}{ana.pk}/pdf/")
            self.assertEqual(resp.status_code, 200)
            pdf = b"".join(resp.streaming_content) if resp.streaming else resp.content
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertIn('attachment; filename="historial-PA-AAAA', resp["Content-Disposition"])
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(pdf.count(b"/Type /Page\n") or pdf.count(b"/Type /Page "), 3)  # resumen + 2 fotos
        self.assertTrue(original in pdf, "la foto JPEG debe ir tal cual se subió (sin perder nitidez)")
        evento = EventoAuditoria.objects.get(cuenta=ana, tipo=EventoAuditoria.Tipo.HISTORIAL_DESCARGADO)
        self.assertEqual(evento.actor, self.admin)

    def test_pdf_solo_el_admin_y_sin_compras_404(self):
        ana = self.cuenta("Ana")
        self.compra(ana, "250")
        self.assertEqual(self.get(f"{self.RUTA}{self.cuenta('Beto').pk}/pdf/").status_code, 404)
        self.client.force_authenticate(self.caja)
        self.assertEqual(self.get(f"{self.RUTA}{ana.pk}/pdf/").status_code, 403)

    def test_solo_el_admin(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.get(self.RUTA).status_code, 401)
        for usuario in (self.caja, Usuario.objects.create_user("n@x.bo", password="x", rol=Usuario.Rol.NEGOCIO,
                                                               empresa=self.local)):
            self.client.force_authenticate(usuario)
            self.assertEqual(self.get(self.RUTA).status_code, 403)
            self.assertEqual(self.get(f"{self.RUTA}1/").status_code, 403)

    def test_sin_campanias(self):
        Campania.objects.all().delete()
        self.assertEqual(self.ranking()["resultados"], [])
        self.assertEqual(self.get(self.RUTA, data={"campania": "999"}).status_code, 404)
