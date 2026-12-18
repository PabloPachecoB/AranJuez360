"""Atención en persona: recepción da de alta y encuentra la tarjeta de quien no tiene correo ni maneja el celular.

- La identidad la comprueba recepción con el carnet en la mano: no hay código por correo ni por SMS.
- Una tarjeta por persona: si el carnet ya tiene una (por ejemplo, la creó un familiar por internet), se usa esa.
- Los términos se explican en voz alta y el cliente firma el papel: recepción marca las dos cosas y queda auditado.
- La cuenta queda ACTIVA, sin correo ni celular. Sus tickets se imprimen en recepción (no hay a quién enviarlos).
- Solo el titular, en persona: recepción no registra facturas traídas por otra persona (lo hace cumplir recepción).
"""

from django.db import transaction
from django.utils import timezone

from .errores import SorteoError
from .identidad import clave_cedula
from .models import CuentaFidelizacion, EventoAuditoria
from .services import _auditar, _bloquear_contacto, asegurar_codigo, registrar_resolucion

E = CuentaFidelizacion.Estado

_BLOQUEADA = "Esa tarjeta está bloqueada. Pide a la administración del Paseo que la revise."


def _de_la_cedula(cedula: str):
    """La tarjeta activa o bloqueada de esa persona (las pendientes y las dadas de baja no cuentan)."""
    clave = clave_cedula(cedula)
    if not clave:
        return None
    return (CuentaFidelizacion.objects.select_for_update()
            .filter(cedula_clave=clave, estado__in=[E.ACTIVA, E.BLOQUEADA]).order_by("pk").first())


def _respuesta(cuenta: CuentaFidelizacion, *, existente: bool) -> dict:
    return {
        "codigo": asegurar_codigo(cuenta).codigo,
        "nombre": cuenta.nombre_reducido,
        "existente": existente,
        "sin_contacto": not cuenta.correo and not cuenta.celular,
    }


def alta(*, nombres: str, apellidos: str, cedula: str, fecha_nacimiento, actor) -> dict:
    """Crea la tarjeta con el carnet delante, o devuelve la que ya tiene esa cédula (`existente`)."""
    with transaction.atomic():
        _bloquear_contacto(f"cedula:{clave_cedula(cedula)}")  # dos altas a la vez con el mismo carnet: una sola
        cuenta = _de_la_cedula(cedula)
        if cuenta is not None:
            if cuenta.estado == E.BLOQUEADA:
                raise SorteoError("cuenta_bloqueada", _BLOQUEADA, 403)
            registrar_resolucion(cuenta, actor)
            return _respuesta(cuenta, existente=True)
        cuenta = CuentaFidelizacion.objects.create(
            nombres=nombres, apellidos=apellidos, cedula=cedula, fecha_nacimiento=fecha_nacimiento,
            correo="", celular="", estado=E.ACTIVA, acepto_terminos_en=timezone.now(),
        )
        _auditar(cuenta, EventoAuditoria.Tipo.REGISTRO, actor,
                 "En persona en recepción, con carnet; términos explicados y firmados en papel")
        return _respuesta(cuenta, existente=False)


def buscar(cedula: str, actor) -> dict:
    """La tarjeta de quien olvidó su tarjeta física: recepción la busca por el carnet que tiene delante."""
    with transaction.atomic():
        cuenta = _de_la_cedula(cedula)
        if cuenta is None:
            raise SorteoError("sin_tarjeta", "No hay una tarjeta con esa cédula. Puedes registrarla aquí.", 404)
        if cuenta.estado == E.BLOQUEADA:
            raise SorteoError("cuenta_bloqueada", _BLOQUEADA, 403)
        registrar_resolucion(cuenta, actor)
        return _respuesta(cuenta, existente=True)
