"""Cupones privados: datos reales de la cuenta y números ya emitidos en la base."""

from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.utils import timezone
from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

from .models import TicketSorteo

MAX_TICKETS_POR_PDF = 50
_BASE = Path(__file__).resolve().parent
_FONDO = _BASE / "recursos" / "cupon_navidad.jpg"
_FUENTES = _BASE.parent / "fidelizacion" / "fuentes"
_TINTA, _ORO = HexColor("#47391F"), HexColor("#B98C36")
_TENUE, _AZUL = HexColor("#756A56"), HexColor("#00324B")


def usa_cupon_navidad(nombre: str) -> bool:
    """Las campañas con «Santa» o «Navidad» en el nombre usan el cupón de papel (recursos/cupon_navidad.jpg)."""
    return any(palabra in (nombre or "").casefold() for palabra in ("santa", "navidad"))


def monto(valor) -> str:
    valor = Decimal(valor)
    return str(int(valor)) if valor == valor.to_integral_value() else f"{valor:.2f}".replace(".", ",")


def generar(cuenta, campania, tickets, progreso) -> tuple[bytes, str]:
    """Una página por ticket de esta cuenta/campaña; no crea ni renumera registros.

    El llamador selecciona los tickets válidos de la base. Se vuelven a comprobar
    aquí las relaciones para evitar adjuntar por error los datos de otra persona.
    """
    tickets = list(tickets)
    if not tickets or len(tickets) > MAX_TICKETS_POR_PDF:
        raise ValueError("Cantidad de tickets no válida para el PDF.")
    if any(t.pk is None or t.cuenta_id != cuenta.pk or t.campania_id != campania.pk
           or t.estado != TicketSorteo.Estado.VALIDO for t in tickets):
        raise ValueError("Los tickets no pertenecen a esta cuenta y campaña.")
    if len({t.pk for t in tickets}) != len(tickets):
        raise ValueError("El mismo ticket no puede aparecer dos veces en el PDF.")
    # registerFont sustituye por la misma fuente: permite varios workers sin archivos temporales.
    pdfmetrics.registerFont(TTFont("CuponManrope", str(_FUENTES / "Manrope_500Medium.ttf")))
    pdfmetrics.registerFont(TTFont("CuponManropeBold", str(_FUENTES / "Manrope_800ExtraBold.ttf")))
    salida = BytesIO()
    c = canvas.Canvas(salida, pagesize=(612, 792), pageCompression=1)
    c.setTitle(f"Tickets — {campania.nombre}")
    c.setAuthor("Paseo Aranjuez 360")
    navidad = usa_cupon_navidad(campania.nombre)
    fecha = timezone.localtime().strftime("%d/%m/%Y %H:%M")

    def texto(x, y, valor, tam=10, negrita=False, color=_TINTA, ancho=None):
        nombre_fuente = "CuponManropeBold" if negrita else "CuponManrope"
        valor = str(valor)
        if ancho is not None:
            while tam > 6 and pdfmetrics.stringWidth(valor, nombre_fuente, tam) > ancho:
                tam -= 0.5
            if pdfmetrics.stringWidth(valor, nombre_fuente, tam) > ancho:
                while valor and pdfmetrics.stringWidth(valor + "…", nombre_fuente, tam) > ancho:
                    valor = valor[:-1]
                valor += "…"
        c.setFillColor(color)
        c.setFont(nombre_fuente, tam)
        c.drawString(x, y, valor)

    for i, ticket in enumerate(tickets, 1):
        c.setFillColor(HexColor("#FBF8F1"))
        c.rect(0, 0, 612, 792, fill=1, stroke=0)
        texto(20, 760, "PASEO ARANJUEZ 360", 10, True, _ORO)
        texto(455, 760, fecha, 8, color=_TENUE)
        texto(20, 719, "¡Ya tienes tu ticket!", 28, True)
        texto(20, 694, campania.nombre, 14, True, ancho=572)
        texto(20, 670, f"Campaña {campania.pk} · {ticket.codigo} · {i} de {len(tickets)}", 10, color=_TENUE)

        x, y, escala = 20, 454, 572 / 584
        if navidad:
            c.drawImage(str(_FONDO), x, y, 572, 190 * escala)
        else:
            c.setFillColor(HexColor("#FFFFFF"))
            c.setStrokeColor(HexColor("#E2D5BA"))
            c.roundRect(x, y, 572, 190 * escala, 9, fill=1, stroke=1)
            texto(x + 20, y + 155, "CUPÓN", 24, True)
            texto(x + 400, y + 155, "TU COMPROBANTE", 10, True)
            c.setDash(3, 3)
            c.line(x + 395, y + 10, x + 395, y + 180)
            c.setDash()
            for etiqueta, py in (("NOMBRE Y APELLIDO:", 101), ("CÉDULA:", 80),
                                 ("FECHA DE NACIMIENTO:", 59), ("TELÉFONO:", 38)):
                texto(x + 20, y + py * escala, etiqueta, 8, True)

        posiciones = ((58, 158), (438, 158)) if navidad else ((150, 158), (410, 130))
        for px, py in posiciones:
            texto(x + px * escala, y + py * escala, ticket.codigo, 12, True, ancho=128 * escala)
        nacimiento = cuenta.fecha_nacimiento.strftime("%d/%m/%Y") if cuenta.fecha_nacimiento else "Sin registrar"
        for valor, py in ((cuenta.nombre_completo, 101), (cuenta.cedula or "Sin registrar", 80),
                          (nacimiento, 59), (cuenta.celular or "Sin registrar", 38)):
            texto(x + 206 * escala, y + py * escala, valor, 9, True, ancho=170 * escala)

        estilo = ParagraphStyle("titular", fontName="CuponManrope", fontSize=10, leading=14, textColor=_TINTA)
        titular = Paragraph(f"<b>Titular:</b> {escape(cuenta.nombre_completo)}", estilo)
        _, alto = titular.wrap(572, 50)
        titular.drawOn(c, 20, 434 - alto)
        texto(20, 380, "Resumen de tu cuenta en esta campaña", 15, True)
        columnas = (("Total aprobado", f"Bs {monto(progreso['total_aprobado'])}"),
                    ("Tickets acumulados", str(progreso["puntos"])),
                    ("Sobrante acumulado", f"Bs {monto(progreso['sobrante'])}"))
        for n, (etiqueta, valor) in enumerate(columnas):
            px = 20 + n * 194
            c.setFillColor(HexColor("#FFFFFF"))
            c.setStrokeColor(HexColor("#E2D5BA"))
            c.roundRect(px, 294, 184, 66, 9, fill=1, stroke=1)
            texto(px + 12, 338, etiqueta, 9, color=_TENUE)
            texto(px + 12, 312, valor, 21, True, _AZUL, ancho=160)

        texto(20, 268, "Hacia tu próximo ticket", 12, True)
        texto(408, 268, f"Bs {monto(progreso['sobrante'])} / {monto(campania.bs_por_punto)}", 11, True, ancho=184)
        c.setFillColor(HexColor("#E6DECC"))
        c.roundRect(20, 244, 572, 12, 6, fill=1, stroke=0)
        avance = Decimal(progreso["sobrante"]) / campania.bs_por_punto
        if avance:
            c.setFillColor(_ORO)
            c.roundRect(20, 244, float(Decimal(572) * avance), 12, 6, fill=1, stroke=0)
        texto(20, 220, f"Te faltan Bs {monto(progreso['faltan'])} para conseguir otro ticket.", 12, True)
        texto(20, 186, f"Cada Bs {monto(campania.bs_por_punto)} acumulados = 1 ticket.", 11, True)
        if campania.monto_minimo_compra:
            texto(20, 166, f"Recuerda: cada factura debe ser de Bs {monto(campania.monto_minimo_compra)} o más.", 10)
        if campania.fecha_sorteo:
            texto(20, 132, f"Sorteo: {campania.fecha_sorteo:%d/%m/%Y} · Paseo Aranjuez", 10, True)
        texto(20, 100, "Conserva este PDF. Una copia no genera otra participación.", 10)
        c.setStrokeColor(HexColor("#E2D5BA"))
        c.line(20, 60, 592, 60)
        texto(20, 42, f"Referencia única: campaña {campania.pk} / {ticket.codigo}", 9, True)
        texto(20, 26, "La participación queda sujeta al estado del ticket y a las bases de su campaña.", 8, color=_TENUE)
        c.showPage()
    c.save()
    return salida.getvalue(), f"tickets-campania-{campania.pk}-{tickets[0].numero}-{tickets[-1].numero}.pdf"
