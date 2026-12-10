"""Validación de los datos que rellenan el cupón; nunca se publican en Wallet."""

import re

from django.core.exceptions import ValidationError
from django.utils import timezone


def normalizar_cedula(valor: str) -> str:
    valor = " ".join(valor.strip().upper().split())
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9 .-]{2,23}", valor):
        raise ValidationError("Escribe tu cédula, incluido el complemento si corresponde.")
    return valor


def validar_fecha_nacimiento(valor) -> None:
    if valor > timezone.localdate():
        raise ValidationError("La fecha de nacimiento no puede estar en el futuro.")
