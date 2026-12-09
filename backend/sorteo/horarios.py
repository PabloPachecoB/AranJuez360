"""Horarios de validación en recepción; no restringen consultar la tarjeta o guardar Wallet."""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.utils import timezone

from .errores import SorteoError

ZONA = ZoneInfo("America/La_Paz")


def ahora():
    return timezone.localtime(timezone.now(), ZONA)


def validar_franjas(valor):
    if not isinstance(valor, list) or len(valor) > 4:
        raise ValidationError("Define hasta cuatro franjas diarias; vacío significa sin restricción diaria.")
    fin_anterior = ""
    for franja in valor:
        if not isinstance(franja, dict) or set(franja) != {"desde", "hasta"}:
            raise ValidationError("Cada franja necesita desde y hasta.")
        desde, hasta = franja["desde"], franja["hasta"]
        if not all(isinstance(v, str) and re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", v)
                   for v in (desde, hasta)):
            raise ValidationError("Usa horas de 00:00 a 23:59, con formato HH:MM.")
        if desde >= hasta or desde < fin_anterior:
            raise ValidationError("Las franjas deben estar ordenadas, sin solaparse, y terminar después de empezar.")
        fin_anterior = hasta


def limite(campania):
    if not campania.fecha_sorteo:
        return None
    return datetime.combine(campania.fecha_sorteo, campania.hora_cierre_validacion, tzinfo=ZONA)


def validar_momento(campania, *, exigir_fecha=False):
    instante = ahora()
    corte = limite(campania)
    if corte is None and exigir_fecha:
        raise SorteoError("fecha_sorteo_requerida", "El sorteo necesita una fecha antes de revisar facturas.", 409)
    if corte is not None and instante >= corte:
        raise SorteoError("revision_finalizada", "La revisión de este sorteo terminó. Ya no se pueden emitir tickets.", 409)
    franjas = campania.horarios_validacion
    hora = instante.strftime("%H:%M")
    if franjas and not any(f["desde"] <= hora < f["hasta"] for f in franjas):
        texto = " y ".join(f'{f["desde"]}–{f["hasta"]}' for f in franjas)
        raise SorteoError("fuera_de_horario", f"Recepción valida facturas de {texto} (hora de Bolivia).", 409)
