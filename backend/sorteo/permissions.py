from rest_framework.permissions import BasePermission

from usuarios.models import Usuario

from .sesion import TitularTarjeta


class EsTitular(BasePermission):
    """Persona con una sesión de tarjeta válida (no un usuario de los paneles)."""

    def has_permission(self, request, view):
        return isinstance(request.user, TitularTarjeta)


class PuedeResolverTarjeta(BasePermission):
    """Quien puede resolver un código de tarjeta: el admin o la caja de un negocio con empresa activa."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
            return False
        if user.rol == Usuario.Rol.ADMIN:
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


class PuedeDevolverCompra(BasePermission):
    """La caja de un local (solo sus compras, lo filtra el servicio) o el admin del Paseo."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
            return False
        return user.rol == Usuario.Rol.ADMIN or EsCajaDelSorteo().has_permission(request, view)
