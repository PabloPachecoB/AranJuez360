from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views
from . import wallet_android_views
from . import wallet_banner_views

router = DefaultRouter()
# App del cliente
router.register(r"puntos/solicitudes", views.MisSolicitudesViewSet, basename="mis-solicitudes")
router.register(r"puntos/movimientos", views.MisMovimientosViewSet, basename="mis-movimientos")
router.register(r"puntos/recompensas", views.RecompensasClienteViewSet, basename="recompensas")
router.register(r"puntos/canjes", views.MisCanjesViewSet, basename="mis-canjes")
router.register(r"mi-empresa/recompensas", views.MisRecompensasViewSet, basename="mis-recompensas")
router.register(r"mi-empresa/canjes", views.CanjesRecibidosViewSet, basename="canjes-recibidos")
# Portería
router.register(r"porteria/visitas", views.PorteriaVisitasViewSet, basename="porteria-visitas")
# Caja del establecimiento
router.register(r"caja/solicitudes", views.CajaSolicitudesViewSet, basename="caja-solicitudes")
# Vista administrativa
router.register(r"admin/solicitudes", views.SolicitudesAdminViewSet, basename="admin-solicitudes")
router.register(r"admin/visitas", views.VisitasAdminViewSet, basename="admin-visitas")
router.register(r"admin/recompensas", views.RecompensasAdminViewSet, basename="admin-recompensas")
router.register(r"admin/puntos-escaneo", views.PuntosEscaneoAdminViewSet, basename="admin-puntos-escaneo")
router.register(r"admin/rangos-compra", views.RangosCompraAdminViewSet, basename="admin-rangos-compra")

urlpatterns = [
    path("puntos/monedero/", views.mi_monedero, name="puntos-monedero"),
    path("puntos/mi-qr/", views.mi_qr, name="puntos-mi-qr"),
    path("puntos/empresa/<str:codigo>/", views.empresa_escaneada, name="puntos-empresa"),
    path("puntos/codigo/<str:codigo>/", views.resolver_codigo, name="puntos-codigo"),
    path("puntos/escanear/", views.escanear, name="puntos-escanear"),
    path("puntos/conversion/", views.conversion, name="puntos-conversion"),
    path("billetera/cotizaciones/", views.cotizaciones_dolar, name="billetera-cotizaciones"),
    path("canjes/validar/<str:codigo>/", views.validar_canje, name="validar-canje"),
    path("admin/configuracion-puntos/", views.configuracion_puntos, name="admin-configuracion-puntos"),
    # Sorteo Paseo (Wallet Android, issue #42): puente mínimo hacia Google Wallet real.
    path("sorteo-paseo/wallet/publicar/", wallet_android_views.publicar_tarjeta, name="sorteo-paseo-wallet-publicar"),
    path("sorteo-paseo/wallet/banner/<str:token>.png", wallet_banner_views.banner_pase,
         name="sorteo-paseo-wallet-banner"),
] + router.urls
