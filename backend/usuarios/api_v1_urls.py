from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register(r"admin/porteros", views.PorteroAdminViewSet, basename="admin-porteros")
router.register(r"admin/validadores", views.ValidadorAdminViewSet, basename="admin-validadores")
router.register(r"admin/usuarios", views.UsuarioAdminViewSet, basename="admin-usuarios")

urlpatterns = [
    path("auth/registro/", views.registro, name="registro"),
    path("auth/login/", views.login, name="login"),
    path("auth/verificar-codigo/", views.verificar_codigo, name="verificar-codigo"),
    path("auth/reenviar-codigo/", views.reenviar_codigo, name="reenviar-codigo"),
    path("auth/salir/", views.salir, name="salir"),
    path("auth/yo/", views.yo, name="yo"),
    path("auth/procedencias/", views.procedencias, name="procedencias"),
    path("auth/cambiar-password/", views.cambiar_password, name="cambiar-password"),
    path("auth/recuperar-password/", views.recuperar_password, name="recuperar-password"),
    path("auth/restablecer-password/", views.restablecer_password, name="restablecer-password"),
    path("auth/eliminar-cuenta/", views.eliminar_cuenta, name="eliminar-cuenta"),
] + router.urls
