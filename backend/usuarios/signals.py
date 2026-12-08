"""Señales de la app usuarios: avisos cuando alguien gana o pierde el acceso de administración."""

from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from . import avisos
from .models import Usuario


def _es_admin_activo(usuario) -> bool:
    return usuario.rol == Usuario.Rol.ADMIN and usuario.is_active


@receiver(pre_save, sender=Usuario)
def _recordar_estado(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or instance.pk is None:
        instance._era_admin_activo = False
        return
    if update_fields is not None and not {"rol", "is_active"} & set(update_fields):
        # Guardado parcial que no toca el acceso (last_login, saldo...): sin consulta extra.
        instance._era_admin_activo = _es_admin_activo(instance)
        return
    anterior = Usuario.objects.filter(pk=instance.pk).values("rol", "is_active").first()
    instance._era_admin_activo = bool(anterior) and anterior["rol"] == Usuario.Rol.ADMIN and anterior["is_active"]


@receiver(post_save, sender=Usuario)
def _avisar_cambio_admin(sender, instance, raw=False, **kwargs):
    if raw:
        return
    antes = getattr(instance, "_era_admin_activo", False)
    ahora = _es_admin_activo(instance)
    if ahora and not antes:
        avisos.admin_nuevo(instance)
    elif antes and not ahora:
        avisos.admin_quitado(instance)
