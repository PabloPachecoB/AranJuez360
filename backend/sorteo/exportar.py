"""Exportar a CSV el ranking y las compras de una campaña (respaldo y auditoría del día del sorteo).

- Sin datos de contacto completos: correo y celular salen enmascarados (a•••@gmail.com, ••••••89). Para
  contactar al ganador está su ficha en el panel; un CSV termina copiado en muchos lugares.
- Para Excel en español (Bolivia): separador «;», coma decimal y BOM UTF-8 para que lea bien los acentos.
- Contra «inyección de fórmulas»: una celda que empieza con = + - @ (p. ej. un nombre escrito por el
  cliente) se antepone con ' para que Excel no la ejecute.
- Se genera en partes (streaming) y con .iterator(): sirve igual con 1.000 o 1.000.000 de filas.
- Cada descarga queda en el historial de la campaña: quién, cuándo y cuántas filas.
"""
import csv
from datetime import datetime
from decimal import ROUND_FLOOR, Decimal

from django.utils import timezone

from .campanias import _registrar
from .canales import enmascarar
from .models import CompraSorteo, DesafioContacto, EventoCampania
from .errores import SorteoError
from .ranking import _base, elegir_campania

_PELIGROSOS = ("=", "+", "-", "@", "\t", "\r")
_ESTADO_COMPRA = {CompraSorteo.Estado.APROBADA: "Aprobada", CompraSorteo.Estado.DEVUELTA: "Devuelta"}


class _Linea:
    """csv.writer escribe en esto y devuelve la línea: así se arma el archivo de a una fila."""

    def write(self, valor):
        return valor


def _celda(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, Decimal):
        return str(valor.quantize(Decimal("0.01"))).replace(".", ",")
    if isinstance(valor, datetime):
        return timezone.localtime(valor).strftime("%d/%m/%Y %H:%M")
    texto = str(valor)
    return f"'{texto}" if texto.startswith(_PELIGROSOS) else texto


def _filas(encabezado, filas):
    escritor = csv.writer(_Linea(), delimiter=";")
    yield "﻿" + escritor.writerow(encabezado)
    for fila in filas:
        yield escritor.writerow([_celda(v) for v in fila])


def _correo(valor):
    return enmascarar(DesafioContacto.Canal.CORREO, valor) if valor else ""


def _celular(valor):
    return enmascarar(DesafioContacto.Canal.CELULAR, valor) if valor else ""


def _persona(usuario):
    if usuario is None:
        return ""
    return usuario.get_full_name() or _correo(usuario.email)


def _nombre_archivo(tipo, campania):
    return f"sorteo-{campania.pk}-{tipo}-{timezone.localdate():%Y-%m-%d}.csv"


def ranking_csv(actor, campania_id):
    """(generador de líneas, nombre del archivo). El orden es el del ranking: el primero es el ganador."""
    campania = elegir_campania(campania_id)
    if campania is None:
        raise SorteoError("sin_campania", "Todavía no hay campañas lanzadas para exportar.", 404)
    base = _base(campania)
    total = base.count()
    _registrar(campania, EventoCampania.Tipo.RANKING_CSV, actor, f"Ranking exportado a CSV ({total} participantes).")
    bs = campania.bs_por_punto

    def filas():
        for puesto, c in enumerate(base.iterator(chunk_size=2000), start=1):
            puntos = int((c.total / bs).to_integral_value(rounding=ROUND_FLOOR))
            yield [puesto, c.codigo or "", c.nombre_completo, _correo(c.correo), _celular(c.celular),
                   puntos, c.total, c.total - bs * puntos, c.ultima]

    encabezado = ["Puesto", "Código", "Nombre", "Correo", "Celular", "Puntos (participaciones)",
                  "Monto aprobado Bs", "Sobrante Bs", "Última compra"]
    return _filas(encabezado, filas()), _nombre_archivo("ranking", campania)


def compras_csv(actor, campania_id):
    """Todas las compras de la campaña (aprobadas y devueltas), de la más antigua a la más nueva."""
    campania = elegir_campania(campania_id)
    if campania is None:
        raise SorteoError("sin_campania", "Todavía no hay campañas lanzadas para exportar.", 404)
    compras = (CompraSorteo.objects.filter(campania=campania)
               .select_related("cuenta", "empresa", "aprobada_por", "devuelta_por")
               .order_by("aprobada_en", "pk"))
    total = compras.count()
    _registrar(campania, EventoCampania.Tipo.COMPRAS_CSV, actor, f"Compras exportadas a CSV ({total} compras).")

    def filas():
        for c in compras.iterator(chunk_size=2000):
            yield [c.aprobada_en, c.comprobante, c.empresa.nombre, c.codigo_tarjeta, c.cuenta.nombre_completo,
                   c.monto, _ESTADO_COMPRA.get(c.estado, c.estado), _persona(c.aprobada_por),
                   c.devuelta_en, _persona(c.devuelta_por), c.motivo_devolucion]

    encabezado = ["Fecha", "Comprobante", "Local", "Código de tarjeta", "Cliente", "Monto Bs", "Estado",
                  "Registró", "Devuelta el", "Devolvió", "Motivo de la devolución"]
    return _filas(encabezado, filas()), _nombre_archivo("compras", campania)

