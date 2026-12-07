"""«Eliminar mi cuenta» (exigido por Apple App Store y Google Play para apps que crean cuentas).

La fila del usuario no se borra: pedidos, movimientos de puntos, canjes y reservas la referencian con PROTECT y
deben quedar para la contabilidad y los reportes. Se ANONIMIZA: se borran los datos personales, la cuenta queda
inactiva y sin contraseña usable, se cierran todas sus sesiones y se borran sus conversaciones con Jarvis.

Solo clientes: una cuenta de negocio, cajero, oficina, portero o admin la da de baja el Paseo (afecta a otros).
"""
import logging

from django.db import transaction
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from .models import Usuario

log = logging.getLogger(__name__)

DOMINIO_ELIMINADO = "cuenta-eliminada.invalid"  # .invalid es un dominio reservado: nunca recibe correo


class NoSePuedeEliminar(Exception):
    def __init__(self, codigo: str, mensaje: str, status: int):
        super().__init__(mensaje)
        self.codigo, self.mensaje, self.status = codigo, mensaje, status


def _pedidos_en_curso(usuario) -> bool:
    from pedidos.models import Pedido

    return usuario.pedidos.exclude(estado__in=[Pedido.Estado.ENTREGADO, Pedido.Estado.CANCELADO]).exists()


def eliminar(usuario: Usuario, password: str) -> None:
    if usuario.rol != Usuario.Rol.CLIENTE:
        raise NoSePuedeEliminar(
            "no_es_cliente",
            "Las cuentas de negocios y del personal del Paseo se dan de baja con la administración del Paseo.",
            403,
        )
    if not usuario.check_password(password or ""):
        raise NoSePuedeEliminar("password_incorrecta", "La contraseña no es correcta.", 400)

    with transaction.atomic():
        u = Usuario.objects.select_for_update().get(pk=usuario.pk)
        if not u.is_active:
            return  # ya eliminada (doble toque): nada más que hacer
        if _pedidos_en_curso(u):
            raise NoSePuedeEliminar(
                "pedido_en_curso",
                "Tienes un pedido en curso. Espera a recogerlo (o a que se cancele) y luego elimina tu cuenta.",
                409,
            )

        u.username = f"eliminado-{u.pk}"
        u.email = f"eliminado-{u.pk}@{DOMINIO_ELIMINADO}"
        u.first_name, u.last_name = "Cuenta", "eliminada"
        u.celular = u.nit = u.ciudad_otra = u.procedencia = u.ocupacion = ""
        u.ci = None  # único: None libera el carnet por si la persona vuelve a registrarse
        u.fecha_nacimiento = None
        u.email_verificado = False
        u.is_active = False
        u.set_unusable_password()
        u.save()

        u.codigos.all().delete()
        # Lo que conversó con Jarvis es texto libre y puede tener datos personales.
        from agente.models import ConversacionJarvis

        ConversacionJarvis.objects.filter(usuario=u).delete()
        # Todas sus sesiones (app y web) dejan de servir, también en otros teléfonos.
        for token in OutstandingToken.objects.filter(user=u):
            BlacklistedToken.objects.get_or_create(token=token)

    log.info("Cuenta de cliente eliminada (anonimizada): id=%s", usuario.pk)  # sin datos personales en el log
