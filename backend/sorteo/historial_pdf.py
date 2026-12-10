"""PDF del historial de un participante: sus datos, sus compras (día, hora, local, quién la registró) y la foto de
cada ticket a página completa. Solo para el admin del Paseo; cada descarga queda en la auditoría.

Las fotos JPEG se insertan tal como se subieron (sin volver a comprimir) para que el ticket se lea igual que en
el original. Solo si la foto viene girada (EXIF del celular) se endereza y se guarda en calidad alta.
"""
import io
from decimal import Decimal
from xml.sax.saxutils import escape

from django.utils import timezone
from PIL import Image as Pil
from PIL import ImageOps
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from . import ranking
from .errores import SorteoError
from .models import CompraSorteo, EventoAuditoria

AZUL = colors.HexColor("#0B1F3A")
GRIS = colors.HexColor("#53647a")
LINEA = colors.HexColor("#c4d2e3")
# Sin ASCII85: la foto JPEG va en binario tal cual (si no, el archivo pesa un 25 % más sin ganar nada).
rl_config.useA85 = 0
MAX_FOTOS = 50  # tope de páginas con foto: el PDF se arma en memoria durante la petición

_titulo = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=AZUL)
_sub = ParagraphStyle("s", fontName="Helvetica", fontSize=10, leading=14, textColor=GRIS)
_h2 = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=12, leading=16, textColor=AZUL, spaceBefore=8)
_celda = ParagraphStyle("c", fontName="Helvetica", fontSize=8.5, leading=11)
_celda_b = ParagraphStyle("cb", parent=_celda, fontName="Helvetica-Bold")


def _p(texto, estilo=_celda) -> Paragraph:
    # Todo dato del usuario va escapado: Paragraph interpreta etiquetas y no debe recibir marcado ajeno.
    return Paragraph(escape(str(texto)), estilo)


def _local(dt):
    return timezone.localtime(dt) if dt else None


def _bs(valor) -> str:
    # Siempre Decimal (regla del proyecto: el dinero nunca pasa por float).
    entero, _, dec = f"{Decimal(str(valor)).quantize(Decimal('0.01')):,}".partition(".")
    return f"Bs {entero.replace(',', '.')},{dec}"


def _foto(compra: CompraSorteo, ancho: float, alto: float) -> Image | None:
    """La foto del ticket ajustada a la página, sin perder nitidez."""
    try:
        with compra.foto.open("rb") as f:
            datos = f.read()
        with Pil.open(io.BytesIO(datos)) as img:
            img.load()  # decodifica todo ahora: una foto dañada falla aquí y no tumba el PDF entero después
            girada = img.getexif().get(0x0112, 1) not in (1, None)
            if girada:
                img = ImageOps.exif_transpose(img).convert("RGB")
                salida = io.BytesIO()
                img.save(salida, "JPEG", quality=95, subsampling=0)
                datos = salida.getvalue()
            w, h = img.size
        ImageReader(io.BytesIO(datos)).getSize()  # que reportlab también la pueda leer
    except Exception:  # noqa: BLE001 — cualquier foto ilegible se reemplaza por un aviso, no rompe el PDF
        return None
    escala = min(ancho / w, alto / h)
    return Image(io.BytesIO(datos), width=w * escala, height=h * escala)


def generar(usuario, cuenta_id: int, campania_id=None) -> tuple[bytes, str]:
    datos = ranking.ficha(cuenta_id, campania_id)
    if not datos["compras"]:
        raise SorteoError("sin_compras", "Esta cuenta todavía no tiene compras para el historial.", 404)
    p, c = datos["participante"], datos["campania"]
    compras = list(CompraSorteo.objects.filter(cuenta_id=cuenta_id, campania_id=c["id"])
                   .select_related("empresa", "aprobada_por__empresa", "devuelta_por__empresa").order_by("aprobada_en", "pk"))

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm,
                            bottomMargin=15 * mm, title=f"Historial {p['codigo']}", author="Paseo Aranjuez")
    ahora = timezone.localtime()
    partes = [
        _p("Paseo Aranjuez · Sorteo", _sub),
        _p(p["nombre"], _titulo),
        _p(f"{c['nombre']} · generado el {ahora:%d/%m/%Y %H:%M} por {ranking._persona(usuario)}", _sub),
        Spacer(1, 6 * mm),
    ]
    resumen = [
        ["Correo", p["correo"], "Código", p["codigo"] or "—"],
        ["Celular", p["celular"], "Puesto", f"{p['puesto']}.º" if p["puesto"] else "Sin puesto"],
        ["Puntos", str(p["puntos"]), "Monto aprobado", _bs(p["monto"])],
        ["Bs por punto", _bs(c["bs_por_punto"]), "Sobrante", _bs(p["sobrante"])],
    ]
    tabla = Table([[_p(a, _celda_b), _p(b), _p(x, _celda_b), _p(y)] for a, b, x, y in resumen],
                  colWidths=[24 * mm, 76 * mm, 30 * mm, 50 * mm])
    tabla.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.4, LINEA), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    partes += [tabla, Spacer(1, 6 * mm), _p(f"Compras ({len(compras)})", _h2), Spacer(1, 2 * mm)]

    filas = [[_p(t, _celda_b) for t in ("Día", "Hora", "Local", "Comprobante", "Monto", "Estado", "Registró")]]
    for compra in compras:
        cuando = _local(compra.aprobada_en)
        estado = "Aprobada" if compra.estado == CompraSorteo.Estado.APROBADA else "Devuelta"
        if compra.estado == CompraSorteo.Estado.DEVUELTA and compra.motivo_devolucion:
            estado += f": {compra.motivo_devolucion}"
        filas.append([_p(f"{cuando:%d/%m/%Y}"), _p(f"{cuando:%H:%M}"), _p(compra.origen),
                      _p(compra.comprobante), _p(_bs(compra.monto)), _p(estado),
                      _p(ranking._persona(compra.aprobada_por) or "—")])
    lista = Table(filas, colWidths=[19 * mm, 12 * mm, 30 * mm, 25 * mm, 22 * mm, 30 * mm, 42 * mm], repeatRows=1)
    lista.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf3fc")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINEA),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    partes.append(lista)

    con_foto = [x for x in compras if x.foto][:MAX_FOTOS]
    ancho, alto = doc.width, doc.height - 18 * mm  # espacio para el título de cada foto
    for compra in con_foto:
        cuando = _local(compra.aprobada_en)
        partes += [PageBreak(), _p(f"Comprobante {compra.comprobante} · {compra.origen}", _h2),
                   _p(f"{cuando:%d/%m/%Y %H:%M} · {_bs(compra.monto)}", _sub), Spacer(1, 3 * mm)]
        imagen = _foto(compra, ancho, alto)
        partes.append(imagen if imagen else _p("No se pudo leer la foto de este comprobante.", _sub))
    if len([x for x in compras if x.foto]) > MAX_FOTOS:
        partes.append(_p(f"Solo se incluyen las primeras {MAX_FOTOS} fotos.", _sub))

    doc.build(partes)
    EventoAuditoria.objects.create(cuenta_id=cuenta_id, tipo=EventoAuditoria.Tipo.HISTORIAL_DESCARGADO,
                                   actor=usuario, detalle=f"PDF del historial · {c['nombre']}"[:300])
    return buffer.getvalue(), f"historial-{p['codigo'] or cuenta_id}.pdf"

