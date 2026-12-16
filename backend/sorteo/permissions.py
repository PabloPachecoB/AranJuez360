from rest_framework.permissions import BasePermission

from usuarios.models import Usuario

from .sesion import TitularTarjeta


class EsTitular(BasePermission):
    """Persona con una sesión de tarjeta válida (no un usuario de los paneles).

    La sesión limitada del botón «Sube tus facturas» del Wallet queda fuera por defecto: solo entra a las vistas
    que la aceptan a propósito (`acepta_sesion_wallet = True`: ver la tarjeta y subir, listar o retirar facturas).
    Así una vista nueva queda cerrada para ella sin tener que acordarse.
    """

    message = "Para esto entra a tu tarjeta con tu correo."

    def has_permission(self, request, view):
        if not isinstance(request.user, TitularTarjeta):
            return False
        return not request.user.alcance or getattr(view, "acepta_sesion_wallet", False)


class PuedeResolverTarjeta(BasePermission):
    """Quien puede resolver un código de tarjeta: el admin o la caja de un negocio con empresa activa."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
            return False
        if user.rol in (Usuario.Rol.ADMIN, Usuario.Rol.VALIDADOR):
            return True
        if user.rol in (Usuario.Rol.NEGOCIO, Usuario.Rol.CAJERO):
            return user.empresa_id is not None and bool(user.empresa.activo)
        return False


class EsCajaDelSorteo(BasePermission):
    """Caja de un local activo que vende (las oficinas no tienen caja): registra y ve solo sus compras."""

    def has_permission(self, request, view):
        from empresas.models import Empresa

        user = request.user
        if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
            return False
        if user.rol not in (Usuario.Rol.NEGOCIO, Usuario.Rol.CAJERO) or user.empresa_id is None:
            return False
        return bool(user.empresa.activo) and user.empresa.tipo != Empresa.Tipo.OFICINA


class EsValidador(BasePermission):
    """Personal del Paseo en recepción: valida facturas de cualquier local para el sorteo."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
            return False
        return user.rol == Usuario.Rol.VALIDADOR


class PuedeDevolverCompra(BasePermission):
    """La caja de un local o recepción (solo sus compras, lo filtra el servicio) o el admin del Paseo."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
            return False
        return (user.rol in (Usuario.Rol.ADMIN, Usuario.Rol.VALIDADOR)
                or EsCajaDelSorteo().has_permission(request, view))


class PuedeVerFacturaEnviada(BasePermission):
    """Lectura privada de evidencia para recepción y administración; no otorga aprobación."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and not isinstance(user, TitularTarjeta)
                    and user.rol in (Usuario.Rol.ADMIN, Usuario.Rol.VALIDADOR))
