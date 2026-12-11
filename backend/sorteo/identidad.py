"""Validación de los datos que rellenan el cupón; nunca se publican en Wallet."""

import re

from django.core.exceptions import ValidationError
from django.utils import timezone


def normalizar_cedula(valor: str) -> str:
    valor = " ".join(valor.strip().upper().split())
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9 .-]{2,23}", valor):
        raise ValidationError("Escribe tu cédula, incluido el complemento si corresponde.")
    return valor


# La edad mínima es una regla de cada campaña (`Campania.edad_minima`, 18 por defecto; 0 = sin límite).


def cumple_edad_minima(nacimiento, edad: int):
    """Día en que la persona cumple `edad` años. Nacidos un 29 de febrero: el 1 de marzo de los años no bisiestos."""
    anio = nacimiento.year + edad
    try:
        return nacimiento.replace(year=anio)
    except ValueError:
        return nacimiento.replace(year=anio, month=3, day=1)


def nacidos_hasta(edad: int, en):
    """Última fecha de nacimiento de quien ya tiene `edad` años el día `en` (para filtrar en la base)."""
    try:
        return en.replace(year=en.year - edad)
    except ValueError:  # `en` es 29/02 y ese año no es bisiesto
        return en.replace(year=en.year - edad, day=28)


def mensaje_edad(edad: int) -> str:
    return f"Este sorteo es solo para mayores de {edad} años."


def validar_fecha_nacimiento(valor) -> None:
    if valor > timezone.localdate():  # hora de Bolivia
        raise ValidationError("La fecha de nacimiento no puede estar en el futuro.")


def validar_edad(valor, campania, en=None) -> None:
    """Rechaza (ValidationError) a quien no tiene la edad mínima de esa campaña. Sin campaña o con 0, no hay límite."""
    edad = getattr(campania, "edad_minima", 0) or 0
    if edad and valor is not None and cumple_edad_minima(valor, edad) > (en or timezone.localdate()):
        raise ValidationError(mensaje_edad(edad))
