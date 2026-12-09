from rest_framework.permissions import BasePermission

from usuarios.models import Usuario

from .sesion import TitularTarjeta


class EsTitular(BasePermission):
    """Persona con una sesión de tarjeta válida (no un usuario de los paneles)."""

    def has_permission(self, request, view):
        return isinstance(request.user, TitularTarjeta)


def _del_paseo(user) -> bool:
    """Admin o recepción del Paseo (no un negocio): canjean facturas de cualquier local."""
    if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
        return False
    return user.rol in (Usuario.Rol.ADMIN, Usuario.Rol.RECEPCION)


class EsRecepcionDelSorteo(BasePermission):
    """Recepción del Paseo (o el admin): canjea las facturas de cualquier local por tickets del sorteo."""

    def has_permission(self, request, view):
        return _del_paseo(request.user)


class PuedeResolverTarjeta(BasePermission):
    """Quien puede resolver un código de tarjeta: admin, recepción o la caja de un negocio con empresa activa."""

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated) or isinstance(user, TitularTarjeta):
            return False
        if _del_paseo(user):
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
    """La caja de un local (solo sus compras, lo filtra el servicio), recepción o el admin del Paseo."""

    def has_permission(self, request, view):
        return _del_paseo(request.user) or EsCajaDelSorteo().has_permission(request, view)
