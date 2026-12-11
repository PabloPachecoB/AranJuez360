"""Identidad compartida por mostrador y bandeja. Leer un CUF no autentica una factura ante el SIN."""
import hashlib
import re

from django.db import connection
from django.db.models import Q

from .errores import SorteoError

MIN_CUF = 20  # los CUF reales son mucho más largos; menos que esto es un dato mal copiado
MAX_CUF = 128  # Tope de almacenamiento/entrada; no presupone una longitud fiscal fija.


def normalizar_cuf(valor: str | None) -> str:
    cuf = "".join((valor or "").split()).upper()
    if cuf and (len(cuf) > MAX_CUF or not re.fullmatch(r"[0-9A-F]+", cuf)):
        raise SorteoError("cuf_invalido", "El CUF debe contener solo las letras A–F y números del identificador impreso.", 400)
    if cuf and len(cuf) < MIN_CUF:
        raise SorteoError("cuf_invalido", "El CUF está incompleto: escanea el QR de la factura o cópialo entero.", 400)
    return cuf


def bloquear(*identidades: tuple[str, str, str]) -> None:
    """Dentro de una transacción, antes de cuenta/envío. Orden: campaña → identidad → cuenta → envío.

    PostgreSQL: candados por CUF y por NIT/número, aun entre campañas distintas. Se toman todos ordenados
    para que corregir una identidad no invierta los bloqueos. SQLite serializa sus escrituras.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("La identidad de la factura requiere una transacción")
    if connection.vendor != "postgresql":
        return
    claves = set()
    for cuf, nit, numero in identidades:
        if cuf:
            claves.add(f"cuf:{cuf}")
        if nit:
            claves.add(f"nit:{nit}:{numero}")
    with connection.cursor() as cursor:
        for clave in sorted(claves):
            candado = int.from_bytes(hashlib.sha256(f"sorteo:factura:{clave}".encode()).digest()[:8], "big", signed=True)
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [candado])


def comprobar(cuf: str, nit: str, numero: str, *, envio_id: int | None = None) -> None:
    """No acredita una factura ya aprobada ni se salta otra factura pendiente cambiando de canal."""
    from .models import CompraSorteo, FacturaEnviada

    coincidencia = Q(pk__in=[])
    if cuf:
        coincidencia |= Q(cuf=cuf)
    if nit:
        coincidencia |= Q(nit_emisor=nit, comprobante=numero)
    if CompraSorteo.objects.filter(coincidencia, estado=CompraSorteo.Estado.APROBADA).exists():
        raise SorteoError("comprobante_repetido", "Esa factura ya fue registrada.", 409)
    pendientes = FacturaEnviada.objects.filter(coincidencia, estado=FacturaEnviada.Estado.PENDIENTE)
    if envio_id is not None:
        pendientes = pendientes.exclude(pk=envio_id)
    if pendientes.exists():
        raise SorteoError("ya_en_revision", "Esa factura ya está esperando revisión. Revísala en la bandeja de recepción.", 409)
