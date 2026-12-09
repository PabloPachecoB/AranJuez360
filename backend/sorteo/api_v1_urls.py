from django.urls import path

from . import apple_servicio, views

# Servicio de actualización de Apple Wallet: APPLE_WALLET_WEB_SERVICE_URL = https://<dominio>/api/v1/sorteo/apple
_APPLE = "apple/v1/"

urlpatterns = [
    path(f"{_APPLE}devices/<str:dispositivo>/registrations/<str:pass_type>/<str:serial>",
         apple_servicio.RegistroDispositivoView.as_view(), name="sorteo-apple-registro"),
    path(f"{_APPLE}devices/<str:dispositivo>/registrations/<str:pass_type>",
         apple_servicio.PasesCambiadosView.as_view(), name="sorteo-apple-cambiados"),
    path(f"{_APPLE}passes/<str:pass_type>/<str:serial>",
         apple_servicio.PaseActualizadoView.as_view(), name="sorteo-apple-pase"),
    path(f"{_APPLE}log", apple_servicio.LogAppleView.as_view(), name="sorteo-apple-log"),
    path("campania/", views.CampaniaView.as_view(), name="sorteo-campania"),
    path("registro/", views.RegistroView.as_view(), name="sorteo-registro"),
    path("verificar/", views.VerificarView.as_view(), name="sorteo-verificar"),
    path("reenviar/", views.ReenviarView.as_view(), name="sorteo-reenviar"),
    path("recuperar/", views.RecuperarView.as_view(), name="sorteo-recuperar"),
    path("mi-tarjeta/", views.MiTarjetaView.as_view(), name="sorteo-mi-tarjeta"),
    path("mi-tarjeta/cerrar-sesion/", views.CerrarSesionView.as_view(), name="sorteo-cerrar-sesion"),
    path("mi-tarjeta/dar-de-baja/", views.DarDeBajaView.as_view(), name="sorteo-dar-de-baja"),
    path("mi-tarjeta/google-wallet/", views.GoogleWalletView.as_view(), name="sorteo-google-wallet"),
    path("mi-tarjeta/apple-wallet/", views.AppleWalletView.as_view(), name="sorteo-apple-wallet"),
    path("pase-apple/<str:token>/", views.DescargaPaseAppleView.as_view(), name="sorteo-apple-wallet-descarga"),
    path("resolver/<str:codigo>/", views.ResolverView.as_view(), name="sorteo-resolver"),
    path("negocio/compras/", views.ComprasNegocioView.as_view(), name="sorteo-negocio-compras"),
    path("recepcion/negocios/", views.NegociosRecepcionView.as_view(), name="sorteo-recepcion-negocios"),
    path("recepcion/compras/", views.ComprasRecepcionView.as_view(), name="sorteo-recepcion-compras"),
    path("compras/<int:pk>/foto/", views.FotoCompraView.as_view(), name="sorteo-compra-foto"),
    path("compras/<int:pk>/devolver/", views.DevolverCompraView.as_view(), name="sorteo-compra-devolver"),
    path("admin/cuentas/<int:pk>/revocar-codigo/", views.RevocarCodigoView.as_view(), name="sorteo-revocar-codigo"),
    path("admin/cuentas/<int:pk>/bloqueo/", views.BloqueoCuentaView.as_view(), name="sorteo-admin-bloqueo"),
    path("admin/campanias/", views.CampaniasAdminView.as_view(), name="sorteo-admin-campanias"),
    path("admin/campanias/<int:pk>/", views.CampaniaAdminView.as_view(), name="sorteo-admin-campania"),
    path("admin/campanias/<int:pk>/<str:accion>/", views.CampaniaAccionView.as_view(),
         name="sorteo-admin-campania-accion"),
    path("admin/participantes/", views.RankingAdminView.as_view(), name="sorteo-admin-ranking"),
    path("admin/exportar/ranking/", views.ExportarRankingView.as_view(), name="sorteo-admin-exportar-ranking"),
    path("admin/exportar/compras/", views.ExportarComprasView.as_view(), name="sorteo-admin-exportar-compras"),
    path("admin/participantes/<int:pk>/", views.ParticipanteAdminView.as_view(), name="sorteo-admin-participante"),
    path("admin/participantes/<int:pk>/pdf/", views.HistorialPdfAdminView.as_view(),
         name="sorteo-admin-participante-pdf"),
    path("admin/pases/", views.PasesAdminView.as_view(), name="sorteo-admin-pases"),
    path("admin/mensajes/", views.MensajesClientesView.as_view(), name="sorteo-admin-mensajes"),
    path("admin/pases/reintentar/", views.PasesReintentarView.as_view(), name="sorteo-admin-pases-reintentar"),
    path("admin/pases/<int:pk>/reintentar/", views.PaseReintentarView.as_view(), name="sorteo-admin-pase-reintentar"),
]
