"""Banner de progreso del pase: tickets acumulados y barra hacia el siguiente ticket.

Se genera una imagen por cliente y se cambia en cada compra validada, para que la
tarjeta «avance» sola en el Wallet. Solo lleva números: ni nombre, ni contacto,
ni locales. Tamaño recomendado por Google para el banner: 1032×336.
"""

from __future__ import annotations

from functools import lru_cache
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

# Manrope (SIL OFL 1.1, la misma de la app): tiene tildes, ñ y signos de apertura.
FUENTES = Path(__file__).resolve().parent / "fuentes"
NORMAL = FUENTES / "Manrope_500Medium.ttf"
NEGRITA = FUENTES / "Manrope_800ExtraBold.ttf"

ANCHO, ALTO = 1032, 336
MARINO = (0, 50, 75)        # --brand de la web (#00324B)
MARINO_OSCURO = (0, 28, 44)
DORADO = (218, 165, 32)     # --accent de la web (#DAA520)
BLANCO = (255, 255, 255)
GRIS = (176, 196, 210)
PISTA = (255, 255, 255, 46)


@lru_cache(maxsize=32)
def _fuente(tam: int, negrita: bool = False):
    return ImageFont.truetype(str(NEGRITA if negrita else NORMAL), tam)


def _texto(d: ImageDraw.ImageDraw, xy, texto: str, tam: int, color, ancla="la", negrita=False):
    d.text(xy, texto, font=_fuente(tam, negrita), fill=color, anchor=ancla)


def _monto(valor) -> Decimal:
    """«200», «150,50», 150.5 o Decimal → Decimal (el valor por punto viene de la campaña)."""
    try:
        return Decimal(str(valor).replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError(f"Monto inválido: {valor!r}") from exc


def _bs(valor: Decimal) -> str:
    """Bs sin decimales si es entero (200), con coma si no (150,50)."""
    return str(int(valor)) if valor == valor.to_integral_value() else f"{valor:.2f}".replace(".", ",")


def generar_banner(puntos: int, faltan_bs: int, monto_por_punto="200", participaciones: int | None = None,
                   fecha_sorteo: str = "", monto_minimo_compra="0") -> bytes:
    """PNG con los puntos acumulados y la barra hacia el siguiente punto (con el Bs por punto de la campaña)."""
    monto_por_punto = _monto(monto_por_punto)
    if monto_por_punto <= 0:
        raise ValueError("monto_por_punto debe ser mayor que 0.")
    minimo = _monto(monto_minimo_compra)
    if minimo < 0:
        raise ValueError("monto_minimo_compra no puede ser negativo.")
    faltan = max(Decimal(0), min(_monto(faltan_bs), monto_por_punto))
    avance = monto_por_punto - faltan
    participaciones = puntos if participaciones is None else participaciones

    img = Image.new("RGBA", (ANCHO, ALTO), MARINO)
    # Degradado suave de arriba hacia abajo.
    fondo = ImageDraw.Draw(img)
    for y in range(ALTO):
        t = y / (ALTO - 1)
        fondo.line([(0, y), (ANCHO, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(MARINO, MARINO_OSCURO)))

    capa = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(capa)

    # Izquierda: puntos acumulados, en grande.
    centro_izq = 190
    _texto(d, (centro_izq, 150), str(puntos), 150, DORADO, ancla="mm", negrita=True)
    _texto(d, (centro_izq, 250), "ticket" if puntos == 1 else "tickets", 30, BLANCO, ancla="mm")

    # Separador dorado.
    d.line([(380, 56), (380, ALTO - 56)], fill=DORADO + (160,), width=2)

    # Derecha: barra hacia el siguiente punto.
    x0, x1 = 424, ANCHO - 56
    _texto(d, (x0, 66), f"Hacia tu ticket {puntos + 1}", 30, GRIS)
    _texto(d, (x1, 66), f"Bs {_bs(avance)} / {_bs(monto_por_punto)}", 30, BLANCO, ancla="ra")
    y0, alto_barra = 126, 40
    d.rounded_rectangle([x0, y0, x1, y0 + alto_barra], radius=alto_barra // 2, fill=PISTA)
    lleno = x0 + round((x1 - x0) * float(avance / monto_por_punto))
    if avance > 0:
        d.rounded_rectangle([x0, y0, max(lleno, x0 + alto_barra), y0 + alto_barra],
                            radius=alto_barra // 2, fill=DORADO)
    # Marcas cada 25 %.
    for i in (1, 2, 3):
        x = x0 + (x1 - x0) * i // 4
        d.line([(x, y0 + 8), (x, y0 + alto_barra - 8)], fill=(255, 255, 255, 70), width=2)

    if faltan:
        _texto(d, (x0, 200), "Te faltan ", 34, BLANCO)
        ancho = d.textlength("Te faltan ", font=_fuente(34))
        _texto(d, (x0 + ancho, 200), f"Bs {_bs(faltan)}", 34, DORADO, negrita=True)
    else:
        _texto(d, (x0, 200), "¡Ticket completo!", 34, DORADO, negrita=True)

    pie = f"Sorteo del {fecha_sorteo}" if fecha_sorteo else "Cada ticket es una oportunidad de ganar"
    _texto(d, (x0, 246 if minimo else 262), pie, 26, GRIS)
    if minimo:
        recordatorio = f"Recuerda: tu factura debe ser de Bs {_bs(minimo)} o más."
        tam = 23
        while tam > 16 and d.textlength(recordatorio, font=_fuente(tam)) > x1 - x0:
            tam -= 1
        _texto(d, (x0, 288), recordatorio, tam, BLANCO)

    img = Image.alpha_composite(img, capa).convert("RGB")
    salida = BytesIO()
    img.save(salida, format="PNG", optimize=True)
    return salida.getvalue()


# --- Franja del pase de iPhone -----------------------------------------------
# Apple no acepta una URL: la imagen viaja dentro del .pkpass, en tres tamaños (375×144 puntos, storeCard).
FRANJA_ANCHO, FRANJA_ALTO = 1125, 432  # @3x
AZUL_PASE = (11, 31, 58)  # el mismo fondo del pase (#0B1F3A): la franja se funde con la tarjeta


@lru_cache(maxsize=256)
def generar_franja_apple(puntos: int, faltan_bs: int, monto_por_punto: str = "200",
                         monto_minimo_compra: str = "0", situacion: str = "") -> dict[str, bytes]:
    """strip.png en 1x, 2x y 3x: tickets en grande y barra hacia el siguiente. Solo números, sin datos del cliente.

    `situacion` («En pausa», «Terminado») reemplaza a la barra cuando el sorteo no está activo.
    """
    por_punto, minimo = _monto(monto_por_punto), _monto(monto_minimo_compra)
    if por_punto <= 0:
        raise ValueError("monto_por_punto debe ser mayor que 0.")
    faltan = max(Decimal(0), min(_monto(faltan_bs), por_punto))
    avance = por_punto - faltan

    img = Image.new("RGBA", (FRANJA_ANCHO, FRANJA_ALTO), AZUL_PASE)
    capa = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(capa)

    def ajustado(x, y, texto, tam, color, ancho, ancla="la", negrita=False):
        while tam > 24 and d.textlength(texto, font=_fuente(tam, negrita)) > ancho:
            tam -= 2
        _texto(d, (x, y), texto, tam, color, ancla=ancla, negrita=negrita)

    ajustado(195, 180, str(puntos), 200, DORADO, 290, ancla="mm", negrita=True)
    _texto(d, (195, 318), "ticket" if puntos == 1 else "tickets", 44, BLANCO, ancla="mm")
    d.line([(376, 64), (376, FRANJA_ALTO - 64)], fill=DORADO + (160,), width=3)

    x0, x1 = 424, FRANJA_ANCHO - 48
    if situacion:
        # En pausa o terminado: ni barra ni «te faltan», porque ahora las facturas no suman tickets.
        ajustado(x0, 122, "Sorteo", 44, GRIS, x1 - x0)
        ajustado(x0, 176, situacion, 84, DORADO, x1 - x0, negrita=True)
    else:
        ajustado(x0, 62, f"Hacia tu ticket {puntos + 1}", 40, GRIS, 350)
        ajustado(x1, 62, f"Bs {_bs(avance)} / {_bs(por_punto)}", 40, BLANCO, 280, ancla="ra")
        y0, alto = 136, 54
        d.rounded_rectangle([x0, y0, x1, y0 + alto], radius=alto // 2, fill=PISTA)
        if avance > 0:
            lleno = x0 + round((x1 - x0) * float(avance / por_punto))
            d.rounded_rectangle([x0, y0, max(lleno, x0 + alto), y0 + alto], radius=alto // 2, fill=DORADO)
        ajustado(x0, 226, f"Te faltan Bs {_bs(faltan)}" if faltan else "¡Ticket completo!", 54, DORADO, x1 - x0,
                 negrita=True)
        if minimo > 0:
            ajustado(x0, 322, f"Facturas de Bs {_bs(minimo)} o más", 38, BLANCO, x1 - x0)

    img = Image.alpha_composite(img, capa).convert("RGB")
    franja = {}
    for escala, nombre in ((1, "strip.png"), (2, "strip@2x.png"), (3, "strip@3x.png")):
        salida = BytesIO()
        img.resize((375 * escala, 144 * escala), Image.LANCZOS).save(salida, format="PNG", optimize=True)
        franja[nombre] = salida.getvalue()
    return franja


# --- URL pública del banner -------------------------------------------------
# Google Wallet descarga el banner desde una URL https pública. La URL lleva el
# estado firmado (solo números y la fecha del sorteo, nunca el código ni datos
# del cliente): no se puede adivinar ni forjar otro banner, y como cambia en
# cada compra validada, Google baja la imagen nueva sin problemas de caché.
from django.core import signing  # noqa: E402

_SAL_BANNER = "fidelizacion.wallet-banner"


def firmar_banner(puntos: int, faltan_bs: int, participaciones: int, fecha_sorteo: str = "",
                  bs_por_punto: str = "200", monto_minimo_compra: str = "0") -> str:
    # «v»: versión del dibujo. Cambia la URL cuando cambian los textos del banner, así Google no muestra la
    # imagen vieja guardada en su caché (v3: recordatorio del mínimo por factura).
    datos = {"p": int(puntos), "f": int(faltan_bs), "pa": int(participaciones), "s": fecha_sorteo,
             "b": str(bs_por_punto), "m": str(monto_minimo_compra), "v": 3}
    return signing.dumps(datos, salt=_SAL_BANNER, compress=True)


def leer_banner(token: str) -> dict:
    """Devuelve los argumentos de generar_banner; lanza signing.BadSignature si fue alterado.

    Los banners firmados antes de llevar el valor por punto («b») eran de Bs 200: siguen funcionando.
    """
    d = signing.loads(token, salt=_SAL_BANNER)
    bs_por_punto = str(d.get("b", "200"))
    if _monto(bs_por_punto) <= 0:
        raise ValueError("bs_por_punto inválido")
    monto_minimo_compra = str(d.get("m", "0"))
    if _monto(monto_minimo_compra) < 0:
        raise ValueError("monto_minimo_compra inválido")
    return {"puntos": int(d["p"]), "faltan_bs": int(d["f"]), "participaciones": int(d["pa"]),
            "fecha_sorteo": str(d.get("s", "")), "bs_por_punto": bs_por_punto,
            "monto_minimo_compra": monto_minimo_compra}
