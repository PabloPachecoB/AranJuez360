import logging

from django.conf import settings
from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from fidelizacion.wallet_apple import TIPO_CONTENIDO as TIPO_PKPASS
from usuarios.models import Usuario
from usuarios.permissions import EsAdmin

from . import (
    campanias, canales, compras, exportar, facturas, historial_pdf, mensajes, pase, pases_admin, ranking, services,
)
from .errores import SorteoError
from .models import Campania, CuentaFidelizacion
from .permissions import EsCajaDelSorteo, EsRecepcionDelSorteo, EsTitular, PuedeDevolverCompra, PuedeResolverTarjeta
from .red import LimiteSorteo, LimiteTitular, ip_cliente
from .serializers import (
    AccionCampaniaSerializer,
    AprobarFacturaSerializer,
    CampaniaSerializer,
    CanjeSerializer,
    CompraSerializer,
    DesafioSerializer,
    DevolucionSerializer,
    FacturaClienteSerializer,
    RechazarFacturaSerializer,
    RecuperarSerializer,
    RegistroSerializer,
    RevocarSerializer,
    VerificarSerializer,
)
from .sesion import SesionTarjeta, emitir_sesion

logger = logging.getLogger(__name__)


class _SinCache(APIView):
    """Las respuestas del sorteo llevan datos de una persona o su sesión: ningún navegador ni proxy debe guardarlas."""

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


class _ConLimite(_SinCache):
    """Límite de peticiones por alcance (`throttle_scope`), con un aviso en español y código estable."""

    throttle_classes = [LimiteSorteo]

    def throttled(self, request, wait):
        segundos = max(1, int(wait or 1))
        error = SorteoError(
            "demasiadas_peticiones",
            f"Hay mucha gente ahora. Prueba en {segundos} segundos.", 429,
        )
        error.wait = segundos  # DRF lo convierte en la cabecera Retry-After
        raise error


class _Publica(_ConLimite):
    """Rutas abiertas: sin autenticación."""

    authentication_classes = []
    permission_classes = [AllowAny]


def _respuesta_desafio(desafio, codigo_http=status.HTTP_200_OK) -> Response:
    return Response({
        "desafio": str(desafio.desafio),
        "canal": desafio.canal,
        "destino": canales.enmascarar(desafio.canal, desafio.destino),
        "vence_en_minutos": settings.CODIGO_VERIFICACION_MINUTOS,
    }, status=codigo_http)


class CampaniaView(_Publica):
    """Reglas de la campaña activa y canales de verificación. Sin límite: solo lee y la carga cada visitante."""

    throttle_classes = []

    def get(self, request):
        return Response({
            **services.datos_campania(services.campania_activa()),
            "canales": canales.canales_disponibles(),
            "terminos_url": settings.SORTEO_TERMINOS_URL or None,
        })


class RegistroView(_Publica):
    throttle_scope = "sorteo_envio"

    def post(self, request):
        entrada = RegistroSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        desafio = services.registrar(**entrada.validated_data, ip=ip_cliente(request))
        return _respuesta_desafio(desafio, status.HTTP_201_CREATED)


class VerificarView(_Publica):
    throttle_scope = "sorteo_verificar"

    def post(self, request):
        entrada = VerificarSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        cuenta = services.verificar(entrada.validated_data["desafio"], entrada.validated_data["codigo"])
        return Response({"sesion": emitir_sesion(cuenta), "tarjeta": services.datos_tarjeta(cuenta)})


class ReenviarView(_Publica):
    throttle_scope = "sorteo_envio"

    def post(self, request):
        entrada = DesafioSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return _respuesta_desafio(services.reenviar(entrada.validated_data["desafio"], ip=ip_cliente(request)))


class RecuperarView(_Publica):
    throttle_scope = "sorteo_envio"

    def post(self, request):
        entrada = RecuperarSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return _respuesta_desafio(services.recuperar(entrada.validated_data["contacto"], ip=ip_cliente(request)))


class _Titular(_SinCache):
    authentication_classes = [SesionTarjeta]
    permission_classes = [EsTitular]


class MiTarjetaView(_Titular):
    def get(self, request):
        return Response(services.datos_tarjeta(request.user.cuenta))


class CerrarSesionView(_Titular):
    """Cierra la sesión del titular en todos sus dispositivos."""

    def post(self, request):
        services.cerrar_sesiones(request.user.cuenta)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DarDeBajaView(_Titular):
    """El titular da de baja su tarjeta: borra sus datos, anula el QR y el pase. Pide escribir «DAR DE BAJA»."""

    def post(self, request):
        services.dar_de_baja(request.user.cuenta.pk, request.data.get("confirmacion", ""))
        return Response(status=status.HTTP_204_NO_CONTENT)


class FacturasTitularView(_Titular):
    """GET: sus facturas enviadas y en qué quedó cada una. POST: adelanta una factura (foto y datos) para recepción."""

    throttle_classes = [LimiteTitular]
    throttle_scope = "sorteo_factura"

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []

    def throttled(self, request, wait):
        _ConLimite.throttled(self, request, wait)

    def get(self, request):
        lista = facturas.del_cliente(request.user.cuenta)
        return Response({"results": [facturas.datos_cliente(f) for f in lista],
                         "factura_minima": str(compras.factura_minima())})

    def post(self, request):
        entrada = FacturaClienteSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        factura = facturas.enviar(request.user.cuenta, **entrada.validated_data)
        return Response(facturas.datos_cliente(factura), status=status.HTTP_201_CREATED)


class FacturaTitularView(_Titular):
    """DELETE: el titular retira una factura que todavía no se validó (su foto se borra)."""

    def delete(self, request, pk):
        facturas.retirar(request.user.cuenta, pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class NegociosTitularView(_Titular):
    """Locales del Paseo para elegir de cuál es la factura (los mismos que ve recepción)."""

    def get(self, request):
        lista = compras.negocios_para_canje().values("id", "nombre")
        return Response({"results": list(lista)})


class GoogleWalletView(_Titular):
    def post(self, request):
        registro, url = pase.publicar_google(request.user.cuenta)
        return Response({"url": url, "estado": registro.estado_sync})


class AppleWalletView(_Titular):
    """Prepara el pase de Apple y devuelve la ruta (relativa al backend) para descargarlo en el iPhone."""

    def post(self, request):
        if not pase.apple_configurado():
            raise SorteoError("apple_pendiente", "Apple Wallet estará disponible pronto.",
                              status.HTTP_501_NOT_IMPLEMENTED)
        registro, token = pase.preparar_apple(request.user.cuenta)
        return Response({"ruta": reverse("sorteo-apple-wallet-descarga", args=[token]),
                         "estado": registro.estado_sync})


class DescargaPaseAppleView(_Publica):
    """El iPhone abre esta ruta y Safari ofrece «Agregar a Apple Wallet». El token vence en 5 minutos."""

    throttle_scope = "sorteo_verificar"
    renderer_classes = [JSONRenderer]  # errores en JSON, nunca la página navegable del API

    def get(self, request, token):
        respuesta = HttpResponse(pase.pkpass_por_token(token), content_type=TIPO_PKPASS)
        respuesta["Content-Disposition"] = 'attachment; filename="sorteo-paseo.pkpass"'
        return respuesta


class ResolverView(_ConLimite):
    """Caja o admin escanean la tarjeta: devuelve la cuenta del código (reducida salvo para el admin).

    Tiene límite por usuario y deja rastro: nadie puede probar códigos en masa sin que se note.
    """

    permission_classes = [PuedeResolverTarjeta]
    throttle_scope = "sorteo_resolver"

    def get(self, request, codigo):
        try:
            cuenta = services.resolver_codigo(codigo)
        except SorteoError:
            logger.warning("Tarjeta no válida consultada por el usuario %s (empresa %s)",
                           request.user.pk, request.user.empresa_id)
            raise
        services.registrar_resolucion(cuenta, request.user)
        datos = {
            "referencia": str(cuenta.referencia),
            "nombre": cuenta.nombre_reducido,
            "campania_activa": services.campania_activa() is not None,
        }
        if request.user.rol == Usuario.Rol.ADMIN:
            datos.update({
                "id": cuenta.pk,
                "nombres": cuenta.nombres,
                "apellidos": cuenta.apellidos,
                "correo": cuenta.correo,
                "correo_verificado": cuenta.correo_verificado_en is not None,
                "celular": cuenta.celular,
                "celular_verificado": cuenta.celular_verificado_en is not None,
                "estado": cuenta.estado,
                "posibles_duplicados": services.posibles_duplicados(cuenta),
            })
        return Response(datos)


# --- Caja del local: compras del sorteo ---------------------------------------------------------------

class ComprasNegocioView(_ConLimite):
    """GET: últimas compras del local (solo las suyas). POST: registra y aprueba una compra."""

    permission_classes = [EsCajaDelSorteo]
    throttle_scope = "sorteo_compra"

    def get(self, request):
        lista = compras.de_la_empresa(request.user)[:50]
        return Response({"results": [compras.datos(c) for c in lista]})

    def post(self, request):
        if not settings.SORTEO_REGISTRO_EN_CAJA:
            raise SorteoError("canje_en_recepcion",
                              "Las facturas ahora se canjean en la recepción del Paseo: la caja ya no suma puntos.", 403)
        entrada = CompraSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return _respuesta_compra(*compras.registrar(request.user, **entrada.validated_data))


def _respuesta_compra(compra, nueva: bool) -> Response:
    progreso = services.calcular_progreso(
        services.total_aprobado(compra.cuenta, compra.campania), compra.campania.bs_por_punto)
    return Response(
        {**compras.datos(compra), "progreso": progreso, "ya_registrada": not nueva},
        status=status.HTTP_201_CREATED if nueva else status.HTTP_200_OK,
    )


# --- Recepción del Paseo: canje de facturas por tickets -----------------------------------------------

class NegociosRecepcionView(_SinCache):
    """Locales del Paseo que emiten facturas (para elegir de cuál es cada una). Sin datos de contacto."""

    permission_classes = [EsRecepcionDelSorteo]

    def get(self, request):
        lista = compras.negocios_para_canje().values("id", "nombre")
        return Response({"results": list(lista), "factura_minima": str(compras.factura_minima())})


class ComprasRecepcionView(_ConLimite):
    """GET: últimos canjes (`?codigo=` los de un cliente). POST: valida y aprueba una factura de cualquier local."""

    permission_classes = [EsRecepcionDelSorteo]
    throttle_scope = "sorteo_compra"

    def get(self, request):
        codigo = request.query_params.get("codigo")
        cuenta = services.resolver_codigo(codigo) if codigo else None
        lista = compras.de_recepcion(cuenta)[:50]
        return Response({"results": [compras.datos(c) for c in lista]})

    def post(self, request):
        entrada = CanjeSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return _respuesta_compra(*compras.registrar(request.user, **entrada.validated_data))


class BandejaRecepcionView(_SinCache):
    """Clientes con facturas enviadas desde el celular que esperan validarse (los que esperan hace más primero)."""

    permission_classes = [EsRecepcionDelSorteo]

    def get(self, request):
        return Response({"results": facturas.bandeja()})


class FacturasClienteRecepcionView(_ConLimite):
    """Facturas pendientes del cliente cuya tarjeta se escaneó (`?codigo=`), para compararlas con el papel."""

    permission_classes = [EsRecepcionDelSorteo]
    throttle_scope = "sorteo_resolver"

    def get(self, request):
        cuenta = services.resolver_codigo(request.query_params.get("codigo", ""))
        services.registrar_resolucion(cuenta, request.user)
        lista = facturas.pendientes_de(cuenta)
        return Response({"nombre": cuenta.nombre_reducido,
                         "results": [facturas.datos_recepcion(f) for f in lista]})


class AprobarFacturaView(_ConLimite):
    """Aprueba una factura del cliente (con los datos corregidos si hizo falta): pasa a sumar en su tarjeta."""

    permission_classes = [EsRecepcionDelSorteo]
    throttle_scope = "sorteo_compra"

    def post(self, request, pk):
        entrada = AprobarFacturaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return _respuesta_compra(*facturas.aprobar(request.user, pk, **entrada.validated_data))


class RechazarFacturaView(_SinCache):
    """Rechaza una factura del cliente con un motivo que él verá en su tarjeta."""

    permission_classes = [EsRecepcionDelSorteo]

    def post(self, request, pk):
        entrada = RechazarFacturaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        factura = facturas.rechazar(request.user, pk, **entrada.validated_data)
        return Response(facturas.datos_recepcion(factura))


class FotoFacturaClienteView(_SinCache):
    """Foto de una factura pendiente: solo recepción o el admin. Nunca hay una URL pública."""

    permission_classes = [EsRecepcionDelSorteo]

    def get(self, request, pk):
        factura = facturas.para_ver_foto(pk)
        tipo = "image/png" if factura.foto.name.lower().endswith(".png") else "image/jpeg"
        respuesta = FileResponse(factura.foto.open("rb"), content_type=tipo)
        respuesta["X-Content-Type-Options"] = "nosniff"
        respuesta["Content-Disposition"] = "inline"
        return respuesta


class DevolverCompraView(_SinCache):
    """Devuelve una compra: deja de sumar. El local solo las suyas (otra empresa: 404); el admin, cualquiera."""

    permission_classes = [PuedeDevolverCompra]

    def post(self, request, pk):
        entrada = DevolucionSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        compra = compras.devolver(request.user, pk, entrada.validated_data.get("motivo", ""))
        return Response(compras.datos(compra))


class FotoCompraView(_SinCache):
    """Foto del ticket, solo para el admin o el local de la compra. Nunca hay una URL pública."""

    permission_classes = [PuedeDevolverCompra]

    def get(self, request, pk):
        compra = compras.para_ver_foto(request.user, pk)
        tipo = "image/png" if compra.foto.name.lower().endswith(".png") else "image/jpeg"
        respuesta = FileResponse(compra.foto.open("rb"), content_type=tipo)
        respuesta["X-Content-Type-Options"] = "nosniff"
        respuesta["Content-Disposition"] = "inline"
        return respuesta


# --- Panel del admin: campañas del sorteo y pases de Wallet ---------------------------------------------

def _panel_campanias() -> dict:
    lista = Campania.objects.select_related("lanzada_por").order_by("-creada_en", "-pk")
    return {
        "hoy": campanias.hoy().isoformat(),
        "campanias": [campanias.datos_admin(c) for c in lista],
        "pases": campanias.resumen_pases(),
        "pases_emitidos": campanias.pases_emitidos(),
    }


class CampaniasAdminView(_SinCache):
    """Lista de campañas con lo que se puede hacer con cada una, y alta de borradores. Solo admin del Paseo."""

    permission_classes = [EsAdmin]

    def get(self, request):
        return Response(_panel_campanias())

    def post(self, request):
        entrada = CampaniaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        campania = campanias.crear(entrada.validated_data, request.user)
        return Response(campanias.datos_admin(campania), status=status.HTTP_201_CREATED)


class CampaniaAdminView(_SinCache):
    permission_classes = [EsAdmin]

    def patch(self, request, pk):
        entrada = CampaniaSerializer(data=request.data, partial=True)
        entrada.is_valid(raise_exception=True)
        return Response(campanias.datos_admin(campanias.editar(pk, entrada.validated_data, request.user)))

    def delete(self, request, pk):
        campanias.eliminar(pk, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CampaniaAccionView(_SinCache):
    """lanzar · pausar · reanudar · extender · cerrar. Devuelve el panel completo (cambian varias campañas)."""

    permission_classes = [EsAdmin]
    ACCIONES = ("lanzar", "pausar", "reanudar", "extender", "cerrar")

    def post(self, request, pk, accion):
        if accion not in self.ACCIONES:
            raise SorteoError("accion_desconocida", "Acción no válida.", 404)
        entrada = AccionCampaniaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        if accion == "lanzar":
            campanias.lanzar(pk, request.user)
        elif accion == "pausar":
            campanias.pausar(pk, request.user, d.get("motivo"))
        elif accion == "reanudar":
            campanias.reanudar(pk, request.user)
        elif accion == "extender":
            campanias.extender(pk, request.user, d.get("motivo"), d.get("cierre"), d.get("fecha_sorteo"))
        else:
            campanias.cerrar(pk, request.user, d.get("motivo"))
        return Response(_panel_campanias())


class RankingAdminView(_SinCache):
    """Ranking de participantes de una campaña (más puntos primero). El primero es el ganador."""

    permission_classes = [EsAdmin]

    def get(self, request):
        p = request.query_params
        return Response(ranking.ranking(p.get("campania"), p.get("q", "")[:80], p.get("pagina", 1)))


class ParticipanteAdminView(_SinCache):
    """Ficha de un participante en una campaña, con todas sus compras."""

    permission_classes = [EsAdmin]

    def get(self, request, pk):
        return Response(ranking.ficha(pk, request.query_params.get("campania")))


class _ExportarCsvView(_SinCache):
    """Descarga CSV (ranking o compras) de una campaña. Contactos enmascarados; cada descarga queda auditada."""

    permission_classes = [EsAdmin]
    generar = None

    def get(self, request):
        lineas, nombre = type(self).generar(request.user, request.query_params.get("campania"))
        respuesta = StreamingHttpResponse(lineas, content_type="text/csv; charset=utf-8")
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
        respuesta["X-Content-Type-Options"] = "nosniff"
        return respuesta


class ExportarRankingView(_ExportarCsvView):
    generar = staticmethod(exportar.ranking_csv)


class ExportarComprasView(_ExportarCsvView):
    generar = staticmethod(exportar.compras_csv)


class HistorialPdfAdminView(_SinCache):
    """Historial de un participante en PDF (compras y fotos de los tickets). Cada descarga queda auditada."""

    permission_classes = [EsAdmin]

    def get(self, request, pk):
        contenido, nombre = historial_pdf.generar(request.user, pk, request.query_params.get("campania"))
        respuesta = HttpResponse(contenido, content_type="application/pdf")
        respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
        respuesta["X-Content-Type-Options"] = "nosniff"
        return respuesta


class PasesAdminView(_SinCache):
    """Lista de pases de Wallet (Google/Apple) con su estado: al día, en cola o con error."""

    permission_classes = [EsAdmin]

    def get(self, request):
        p = request.query_params
        pagina = int(p.get("pagina", "1")) if str(p.get("pagina", "1")).isdigit() else 1
        return Response(pases_admin.listar(p.get("estado", ""), p.get("plataforma", ""), p.get("q", ""), pagina))


class PaseReintentarView(_SinCache):
    """Vuelve a poner en la cola un pase con error; lo publica el trabajador, no esta petición."""

    permission_classes = [EsAdmin]

    def post(self, request, pk):
        return Response({"estado": pases_admin.reintentar(pk)})


class PasesReintentarView(_SinCache):
    permission_classes = [EsAdmin]

    def post(self, request):
        return Response({"reintentados": campanias.reintentar_pases_con_error(), "pases": campanias.resumen_pases()})


class MensajesClientesView(_SinCache):
    """Mensajes del Paseo a las tarjetas con Wallet: historial y alcance (GET) y uno nuevo a la cola (POST)."""

    permission_classes = [EsAdmin]

    def get(self, request):
        return Response(mensajes.listar())

    def post(self, request):
        mensaje = mensajes.crear(request.user, request.data.get("titulo"), request.data.get("texto"))
        return Response(mensajes.a_dict(mensaje), status=status.HTTP_201_CREATED)


class BloqueoCuentaView(_SinCache):
    """Bloquear o desbloquear una tarjeta desde el panel del Paseo, con motivo (queda en la auditoría)."""

    permission_classes = [EsAdmin]

    def post(self, request, pk):
        bloquear = request.data.get("bloquear")
        if not isinstance(bloquear, bool):
            return Response({"bloquear": "Indica true para bloquear o false para desbloquear."}, status=400)
        cuenta = services.cambiar_bloqueo(pk, request.user, str(request.data.get("motivo", "")), bloquear)
        # Una sola cuenta y, si es fraude, el pase debe apagarse ya: se publica al confirmar (tope de 12 s); si Google
        # falla, queda PENDIENTE y el trabajador sincronizar_pases lo reintenta.
        pase.resincronizar_si_existe(cuenta)
        return Response({"estado": cuenta.estado, "pases": services.estado_pases(cuenta)})


class RevocarCodigoView(_SinCache):
    permission_classes = [EsAdmin]

    def post(self, request, pk):
        entrada = RevocarSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        cuenta = get_object_or_404(CuentaFidelizacion, pk=pk)
        nuevo = services.revocar_codigo(cuenta.pk, request.user, entrada.validated_data["motivo"])
        pase.resincronizar_si_existe(cuenta)
        return Response({"codigo": nuevo.codigo, "pases": services.estado_pases(cuenta)})
