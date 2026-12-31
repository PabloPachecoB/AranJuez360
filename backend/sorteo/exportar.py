"""Exportar a CSV el ranking y las compras de una campaña (respaldo y auditoría del día del sorteo).

- Sin datos de contacto completos: correo y celular salen enmascarados (a•••@gmail.com, ••••••89). Para
  contactar al ganador está su ficha en el panel; un CSV termina copiado en muchos lugares.
- Para Excel en español (Bolivia): separador «;», coma decimal y BOM UTF-8 para que lea bien los acentos.
- Contra «inyección de fórmulas»: una celda que empieza con = + - @ (p. ej. un nombre escrito por el
  cliente) se antepone con ' para que Excel no la ejecute.
- Se genera en partes (streaming) y con .iterator(): sirve igual con 1.000 o 1.000.000 de filas.
- Cada descarga queda en el historial de la campaña: quién, cuándo y cuántas filas.

La lista oficial de tickets (`tickets_csv`) es la excepción a los contactos enmascarados: el sorteo final se
hace en otro sistema y ese sistema necesita identificar a quien gane. Por eso solo se exporta con la campaña
CERRADA (la lista ya no cambia) y queda auditada con su huella SHA-256.
"""
import csv
import hashlib
import heapq
import tempfile
from datetime import datetime
from decimal import ROUND_FLOOR, Decimal

from django.utils import timezone

from .campanias import _registrar
from .canales import enmascarar
from .models import Campania, CompraSorteo, CuentaFidelizacion, DesafioContacto, EventoCampania, TicketSorteo
from .errores import SorteoError
from . import fisicos, horarios, ranking
from .identidad import nacidos_hasta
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
    return ranking._persona(usuario) or ""


def _nombre_archivo(tipo, campania):
    return f"sorteo-{campania.pk}-{tipo}-{timezone.localdate():%Y-%m-%d}.csv"


# Hasta este tamaño el archivo se arma en memoria; más grande, en un temporal del disco que se borra solo.
_MEMORIA_MAX = 8 * 1024 * 1024


def ranking_csv(actor, campania_id):
    """(generador de líneas, nombre del archivo). El orden es el de la lista de participantes (más tickets primero)."""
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
               .select_related("cuenta", "empresa", "aprobada_por__empresa", "devuelta_por__empresa")
               .order_by("aprobada_en", "pk"))
    total = compras.count()
    _registrar(campania, EventoCampania.Tipo.COMPRAS_CSV, actor, f"Compras exportadas a CSV ({total} compras).")

    def filas():
        for c in compras.iterator(chunk_size=2000):
            yield [c.aprobada_en, c.comprobante, c.origen, c.codigo_tarjeta, c.cuenta.nombre_completo,
                   c.monto, _ESTADO_COMPRA.get(c.estado, c.estado), _persona(c.aprobada_por),
                   c.devuelta_en, _persona(c.devuelta_por), c.motivo_devolucion]

    encabezado = ["Fecha", "Comprobante", "Local", "Código de tarjeta", "Cliente", "Monto Bs", "Estado",
                  "Registró", "Devuelta el", "Devolvió", "Motivo de la devolución"]
    return _filas(encabezado, filas()), _nombre_archivo("compras", campania)



def _validos(campania):
    return TicketSorteo.objects.filter(campania=campania, estado=TicketSorteo.Estado.VALIDO,
                                       cuenta__estado=CuentaFidelizacion.Estado.ACTIVA)


def _referencia_edad(campania):
    # Edad cumplida al día del sorteo (o hoy si no tiene fecha).
    return nacidos_hasta(campania.edad_minima, campania.fecha_sorteo or timezone.localdate())


def _en_la_lista(campania):
    """Los tickets que entran a la lista oficial: válidos, con cédula (para comprobar al ganador) y, si la campaña
    tiene edad mínima, de quien ya la cumplió el día del sorteo (sin fecha de nacimiento no se puede comprobar)."""
    tickets = _validos(campania).exclude(cuenta__cedula="")
    if campania.edad_minima:
        tickets = tickets.filter(cuenta__fecha_nacimiento__lte=_referencia_edad(campania))
    return tickets


def fuera_de_la_lista(campania) -> dict:
    """Tickets válidos que la lista oficial deja fuera, y por qué. Para avisar antes del sorteo.

    Cada ticket se cuenta en un solo motivo, en este orden: sin cédula, sin fecha de nacimiento, menor de edad.
    """
    validos = _validos(campania)
    sin_cedula = validos.filter(cuenta__cedula="")
    con_cedula = validos.exclude(cuenta__cedula="")
    if campania.edad_minima:
        sin_fecha = con_cedula.filter(cuenta__fecha_nacimiento__isnull=True)
        menores = con_cedula.filter(cuenta__fecha_nacimiento__gt=_referencia_edad(campania))
    else:
        sin_fecha = menores = con_cedula.none()
    return {
        "edad_minima": campania.edad_minima,
        "sin_cedula": sin_cedula.count(),
        "sin_fecha_nacimiento": sin_fecha.count(),
        "menores": menores.count(),
        "cuentas": (sin_cedula | sin_fecha | menores).values("cuenta").distinct().count(),
    }


def tickets_csv(actor, campania_id):
    """Lista oficial de tickets válidos para hacer el sorteo final en otro sistema.

    Devuelve (archivo listo para leer, nombre, huella SHA-256, cantidad de tickets). Entran solo los tickets
    VÁLIDOS de cuentas ACTIVAS: los anulados por devolución, las cuentas bloqueadas y las dadas de baja quedan
    fuera. El archivo se arma completo antes de enviarlo para que la huella sea la de los bytes descargados.
    """
    campania = elegir_campania(campania_id)
    if campania is None:
        raise SorteoError("sin_campania", "Todavía no hay campañas lanzadas para exportar.", 404)
    if campania.estado != Campania.Estado.CERRADA:
        raise SorteoError(
            "campania_abierta",
            "La lista oficial de tickets se exporta con la campaña cerrada, para que no cambie después.", 409)
    # Cerrada, recepción todavía revisa envíos pendientes hasta la hora de corte del día del sorteo
    # (compras._registrar + horarios.validar_momento): antes de esa hora aún pueden emitirse tickets.
    # Sin fecha de sorteo no hay revisión posible (exige la fecha), así que no hay que esperar.
    corte = horarios.limite(campania)
    if corte is not None and horarios.ahora() < corte:
        raise SorteoError(
            "revision_en_curso",
            f"Recepción todavía puede aprobar facturas pendientes hasta el {corte:%d/%m/%Y} a las {corte:%H:%M}. "
            "Exporta la lista oficial después de esa hora, para que no cambie.", 409)
    # Sin cédula, sin fecha de nacimiento o menor de edad: fuera de la lista (y contado en `fuera`).
    fuera = fuera_de_la_lista(campania)
    fuera_fisicos = fisicos.fuera_de_la_lista(campania)
    tickets = (_en_la_lista(campania)
               .select_related("cuenta")
               .order_by("numero"))
    de_papel = fisicos.en_la_lista(campania).order_by("numero")
    prefijo = campania.prefijo_ticket
    cantidad = 0

    def digitales():
        for t in tickets.iterator(chunk_size=2000):
            c = t.cuenta
            yield [f"{prefijo}-{t.numero:06d}", t.numero, c.nombres, c.apellidos, c.cedula,
                   c.celular, t.creado_en, "Digital"]

    def fisicos_():
        for t in de_papel.iterator(chunk_size=2000):
            yield [f"{prefijo}-{t.numero:06d}", t.numero, t.nombres, t.apellidos, t.cedula,
                   t.celular, t.cargado_en, "Físico"]

    def filas():
        # Un solo orden por número: los cupones de papel y los digitales nunca comparten número.
        nonlocal cantidad
        for fila in heapq.merge(fisicos_(), digitales(), key=lambda f: f[1]):
            cantidad += 1
            yield fila

    encabezado = ["Ticket", "Número", "Nombres", "Apellidos", "Cédula", "Celular", "Emitido", "Origen"]
    archivo = tempfile.SpooledTemporaryFile(max_size=_MEMORIA_MAX, mode="w+b")
    huella = hashlib.sha256()
    for linea in _filas(encabezado, filas()):
        datos = linea.encode("utf-8")
        huella.update(datos)
        archivo.write(datos)
    archivo.seek(0)
    sha = huella.hexdigest()
    excluidos = ""
    motivos = [f"{n} sin cédula" for n in [fuera["sin_cedula"]] if n]
    if fuera["sin_fecha_nacimiento"] or fuera["menores"]:
        motivos.append(f"por la edad mínima ({fuera['edad_minima']}): {fuera['sin_fecha_nacimiento']} sin fecha de "
                       f"nacimiento y {fuera['menores']} de menores")
    if fuera_fisicos["sin_fecha_nacimiento"] or fuera_fisicos["menores"]:
        motivos.append(f"cupones de papel: {fuera_fisicos['sin_fecha_nacimiento']} sin fecha de nacimiento y "
                       f"{fuera_fisicos['menores']} de menores")
    if motivos:
        excluidos = f" Fuera de la lista: {'; '.join(motivos)}."
    _registrar(campania, EventoCampania.Tipo.TICKETS_CSV, actor,
               f"Lista oficial de tickets exportada ({cantidad} tickets).{excluidos} SHA-256: {sha}")
    return archivo, _nombre_archivo("tickets", campania), sha, cantidad
