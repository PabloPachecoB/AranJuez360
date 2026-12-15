"""Lee los datos que el SIN pone dentro del CUF de una factura electrónica.

El CUF empieza con un número de 54 dígitos escrito en hexadecimal: NIT del emisor (13), fecha y hora (17),
sucursal (4), modalidad, tipo de emisión, tipo de factura, sector (2), número de factura (10), punto de venta (4)
y un dígito verificador (módulo 11). Le sigue el código de control del CUFD, de largo variable, por eso se prueba
cada largo posible y se acepta solo el que da un verificador correcto y el mismo NIT (y número) de la factura.
Leer el CUF no autentica la factura ante el SIN: solo dice qué sucursal la emitió.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class DatosCuf:
    nit: str
    fecha: str  # AAAAMMDDHHMMSSmmm, tal como la codifica el SIN
    sucursal: int
    punto_venta: int
    numero: str


def _modulo11(cadena: str) -> str:
    suma, peso = 0, 2
    for digito in reversed(cadena):
        suma += peso * int(digito)
        peso = peso + 1 if peso < 9 else 2
    resto = suma % 11
    return "1" if resto == 10 else "0" if resto == 11 else str(resto)


def decodificar(cuf: str, nit: str = "", numero: str = "") -> DatosCuf | None:
    """Datos del CUF, o None si no se puede leer o no corresponde a ese NIT (y número)."""
    cuf = (cuf or "").strip().upper()
    nit = (nit or "").lstrip("0")
    numero = (numero or "").strip().lstrip("0")
    for largo in range(30, min(len(cuf), 48) + 1):
        try:
            digitos = str(int(cuf[:largo], 16)).zfill(54)
        except ValueError:
            return None
        if len(digitos) != 54 or _modulo11(digitos[:53]) != digitos[53]:
            continue
        datos = DatosCuf(nit=digitos[:13].lstrip("0"), fecha=digitos[13:30], sucursal=int(digitos[30:34]),
                         punto_venta=int(digitos[49:53]), numero=digitos[39:49].lstrip("0"))
        if nit and datos.nit != nit:
            continue
        if numero.isdigit() and datos.numero != numero:
            continue
        return datos
    return None
