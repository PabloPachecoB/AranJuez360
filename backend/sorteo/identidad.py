"""Validación de los datos que rellenan el cupón; nunca se publican en Wallet."""

import re

from django.core.exceptions import ValidationError
from django.utils import timezone


# Carnet boliviano: número (4 a 10 dígitos), complemento opcional (un dígito y una letra, «1B») y
# lugar de expedición opcional. «E-» al inicio para extranjeros. Se aceptan espacios, puntos y guiones de más.
_CEDULA = re.compile(
    r"(E-?)?(\d{4,10})(?:[ -]*([0-9][A-Z]))?(?:[ -]*(LP|CB|SC|OR|PT|CH|TJ|BE|BN|PD|PA))?")
MENSAJE_CEDULA = ("Escribe tu cédula como está en tu carnet: el número, el complemento si tiene (ej. 1234567-1B) "
                  "y, si quieres, el lugar (LP, SC, CB…).")


def _partes_cedula(valor: str):
    texto = " ".join((valor or "").strip().upper().replace(".", "").split())
    return _CEDULA.fullmatch(texto)


def normalizar_cedula(valor: str) -> str:
    """Forma única de guardarla: «1234567», «1234567-1B», «1234567 LP», «E-1234567»."""
    m = _partes_cedula(valor)
    if m is None:
        raise ValidationError(MENSAJE_CEDULA)
    extranjero, numero, complemento, lugar = m.groups()
    return (f"{'E-' if extranjero else ''}{numero}{'-' + complemento if complemento else ''}"
            f"{' ' + lugar if lugar else ''}")


def clave_cedula(valor: str) -> str:
    """Lo que identifica a la persona: número y complemento (sin el lugar ni los separadores).

    «1234567 LP», «1234567LP» y «1234567» son la misma persona. Para cédulas guardadas antes de esta regla se
    usan solo sus letras y números.
    """
    if not valor:
        return ""
    m = _partes_cedula(valor)
    if m is None:
        return re.sub(r"[^0-9A-Z]", "", valor.upper())
    extranjero, numero, complemento, _ = m.groups()
    return f"{'E' if extranjero else ''}{numero}{complemento or ''}"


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


EDAD_MAXIMA = 110  # más que esto es un año mal escrito (p. ej. 0199 o 1800)


def validar_fecha_nacimiento(valor) -> None:
    hoy = timezone.localdate()  # hora de Bolivia
    if valor > hoy:
        raise ValidationError("La fecha de nacimiento no puede estar en el futuro.")
    if valor < nacidos_hasta(EDAD_MAXIMA, hoy):
        raise ValidationError("Revisa el año de tu fecha de nacimiento.")


def validar_edad(valor, campania, en=None) -> None:
    """Rechaza (ValidationError) a quien no tiene la edad mínima de esa campaña. Sin campaña o con 0, no hay límite."""
    edad = getattr(campania, "edad_minima", 0) or 0
    if edad and valor is not None and cumple_edad_minima(valor, edad) > (en or timezone.localdate()):
        raise ValidationError(mensaje_edad(edad))
