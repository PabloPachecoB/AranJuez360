"""Validación de los datos que rellenan el cupón; nunca se publican en Wallet."""

import re

from django.core.exceptions import ValidationError
from django.utils import timezone


def normalizar_cedula(valor: str) -> str:
    valor = " ".join(valor.strip().upper().split())
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9 .-]{2,23}", valor):
        raise ValidationError("Escribe tu cédula, incluido el complemento si corresponde.")
    return valor


# Las bases del sorteo: solo participan personas mayores de 18 años (decisión del 10/12/2026).
EDAD_MINIMA = 18


def cumple_edad_minima(nacimiento, hoy=None):
    """Día en que la persona cumple EDAD_MINIMA. Nacidos un 29 de febrero: el 1 de marzo de los años no bisiestos."""
    anio = nacimiento.year + EDAD_MINIMA
    try:
        return nacimiento.replace(year=anio)
    except ValueError:
        return nacimiento.replace(year=anio, month=3, day=1)


def validar_fecha_nacimiento(valor) -> None:
    hoy = timezone.localdate()  # hora de Bolivia
    if valor > hoy:
        raise ValidationError("La fecha de nacimiento no puede estar en el futuro.")
    if cumple_edad_minima(valor) > hoy:
        raise ValidationError(f"Para participar en el sorteo debes ser mayor de {EDAD_MINIMA} años.")
