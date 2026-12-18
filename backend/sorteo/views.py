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

from . import campanias, canales, compras, cuentas_admin, envios, exportar, historial_pdf, mensajes, pase, pases_admin, presencial, ranking, services, tickets, tiendas
from .errores import SorteoError
from .models import Campania, CuentaFidelizacion, FacturaEnviada
from .permissions import EsCajaDelSorteo, EsTitular, EsValidador, PuedeDevolverCompra, PuedeResolverTarjeta, PuedeVerFacturaEnviada
from .red import LimiteDiarioPorTarjeta, LimitePorTarjeta, LimiteSorteo, ip_cliente
from .serializers import (
    TiendaActivaSerializer,
    TiendaSerializer,
    AprobarEnvioSerializer,
    AltaPresencialSerializer,
    BuscarCedulaSerializer,
    DatosCuponRecepcionSerializer,
    DatosCuponSerializer,
    FacturaEnviadaSerializer,
    RechazarEnvioSerializer,
    AccionCampaniaSerializer,
    CampaniaSerializer,
    HorarioCampaniaSerializer,
    CompraSerializer,
    DesafioSerializer,
    DevolucionSerializer,
    RecuperarSerializer,
    RegistroSerializer,
    RevocarSerializer,
    VerificarSerializer,
)
from .sesion import ALCANCE_FACTURAS, SesionTarjeta, cuenta_de_llave_wallet, emitir_sesion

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
        "reenviar_en_segundos": services.espera_tras(desafio),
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


class EntrarWalletView(_Publica):
    """Botón «Sube tus facturas» del pase: cambia la llave del pase por una sesión que solo ve y sube facturas."""

    throttle_scope = "sorteo_verificar"

    def post(self, request):
        cuenta = cuenta_de_llave_wallet(str(request.data.get("llave", ""))[:400])
        if cuenta is None:
            raise SorteoError("enlace_vencido", "Este enlace ya no sirve. Entra a tu tarjeta con tu correo.", 400)
        return Response({"sesion": emitir_sesion(cuenta, ALCANCE_FACTURAS), "alcance": "facturas"})


class _Titular(_SinCache):
    authentication_classes = [SesionTarjeta]
    permission_classes = [EsTitular]


class MiTarjetaView(_Titular):
    acepta_sesion_wallet = True

    def get(self, request):
        return Response(services.datos_tarjeta(request.user.cuenta))


class DatosCuponTitularView(_Titular):
    """El titular completa la cédula y la fecha de nacimiento de su cupón (solo lo que falta)."""

    def post(self, request):
        entrada = DatosCuponSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        cuenta = services.completar_datos_cupon(request.user.cuenta.pk, **entrada.validated_data,
                                                quien="titular", puede_corregir=False)
        return Response({"faltan_datos_cupon": services.faltan_datos_cupon(cuenta)})


class CerrarSesionView(_Titular):
    """Cierra la sesión del titular en todos sus dispositivos.

    Con la sesión limitada del Wallet no cierra nada en el servidor (si no, quien vea el pase podría sacar al dueño
    de todos sus celulares): la web solo la borra de ese celular.
    """

    acepta_sesion_wallet = True

    def post(self, request):
        if request.user.alcance:
            return Response(status=status.HTTP_204_NO_CONTENT)
        services.cerrar_sesiones(request.user.cuenta)
        return Response(status=status.HTTP_204_NO_CONTENT)


class DarDeBajaView(_Titular):
    """El titular da de baja su tarjeta: borra sus datos, anula el QR y el pase. Pide escribir «DAR DE BAJA»."""

    def post(self, request):
        services.dar_de_baja(request.user.cuenta.pk, request.data.get("confirmacion", ""))
        return Response(status=status.HTTP_204_NO_CONTENT)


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
        if request.user.rol in (Usuario.Rol.ADMIN, Usuario.Rol.VALIDADOR):
            # Recepción ve si al cupón le faltan datos (no cuáles son) para pedírselos al cliente.
            datos["faltan_datos_cupon"] = services.faltan_datos_cupon(cuenta)
            # La factura debe estar a nombre del cliente (mismo apellido): recepción necesita verlo completo.
            datos["apellidos"] = cuenta.apellidos
            # Sin correo verificado los tickets no le llegan por correo: recepción se los imprime.
            datos["sin_correo"] = cuenta.correo_verificado_en is None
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


class DatosCuponRecepcionView(_ConLimite):
    """Recepción carga o corrige la cédula y la fecha de nacimiento con el cliente delante (por su código).
    Comparte el límite de consultas de tarjetas: no sirve para probar códigos en masa."""

    permission_classes = [EsValidador]
    throttle_scope = "sorteo_resolver"

    def post(self, request):
        entrada = DatosCuponRecepcionSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        datos = dict(entrada.validated_data)
        cuenta = services.resolver_codigo(datos.pop("codigo"))
        cuenta = services.completar_datos_cupon(cuenta.pk, **datos, actor=request.user, quien="recepción",
                                                puede_corregir=True)
        return Response({"faltan_datos_cupon": services.faltan_datos_cupon(cuenta)})


class AltaPresencialView(_ConLimite):
    """Recepción da de alta, con el carnet delante, a quien no tiene correo ni maneja el celular.
    Si ese carnet ya tiene tarjeta, devuelve esa. Comparte el límite de consultas de tarjetas."""

    permission_classes = [EsValidador]
    throttle_scope = "sorteo_resolver"

    def post(self, request):
        entrada = AltaPresencialSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        d = entrada.validated_data
        datos = presencial.alta(nombres=d["nombres"], apellidos=d["apellidos"], cedula=d["cedula"],
                                fecha_nacimiento=d["fecha_nacimiento"], actor=request.user)
        return Response(datos, status=status.HTTP_200_OK if datos["existente"] else status.HTTP_201_CREATED)


class BuscarCedulaView(_ConLimite):
    """Recepción encuentra la tarjeta por el carnet del cliente (olvidó su tarjeta física). Queda auditado."""

    permission_classes = [EsValidador]
    throttle_scope = "sorteo_resolver"

    def post(self, request):
        entrada = BuscarCedulaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return Response(presencial.buscar(entrada.validated_data["cedula"], request.user))


class DatosCuponAdminView(_SinCache):
    """El admin del Paseo carga o corrige la cédula y la fecha de nacimiento desde el panel."""

    permission_classes = [EsAdmin]

    def post(self, request, pk):
        entrada = DatosCuponSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        cuenta = services.completar_datos_cupon(pk, **entrada.validated_data, actor=request.user,
                                                quien="administración", puede_corregir=True, es_admin=True)
        return Response({"faltan_datos_cupon": services.faltan_datos_cupon(cuenta)})


# --- Caja del local: compras del sorteo ---------------------------------------------------------------

class ComprasNegocioView(_ConLimite):
    """GET: últimas compras del local (solo las suyas). POST: registra y aprueba una compra."""

    permission_classes = [EsCajaDelSorteo]
    throttle_scope = "sorteo_compra"

    def get(self, request):
        lista = compras.de_la_empresa(request.user)[:50]
        return Response({"results": [compras.datos(c) for c in lista]})

    def post(self, request):
        if not settings.SORTEO_REGISTRO_EN_CAJA and request.user.rol != Usuario.Rol.ADMIN:
            raise SorteoError("canje_en_recepcion",
                              "Las facturas del sorteo ahora se canjean en recepción del Paseo. "
                              "Indica al cliente que pase por recepción.", 403)
        entrada = CompraSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        entrada.validated_data.pop("factura_revisada", None)  # la caja vende y factura al mismo cliente
        compra, nueva = compras.registrar(request.user, **entrada.validated_data)
        return _respuesta_compra(compra, nueva)


def _respuesta_compra(compra, nueva: bool) -> Response:
    progreso = services.calcular_progreso(
        services.total_aprobado(compra.cuenta, compra.campania), compra.campania.bs_por_punto)
    return Response(
        {
            **compras.datos(compra), "progreso": progreso, "ya_registrada": not nueva,
            "tickets_nuevos": getattr(compra, "tickets_nuevos", []),
            "tickets": tickets.de_la_cuenta(compra.cuenta, compra.campania),
        },
        status=status.HTTP_201_CREATED if nueva else status.HTTP_200_OK,
    )


class ComprasRecepcionView(_ConLimite):
    """Recepción del Paseo. GET: últimas facturas validadas en recepción. POST: valida una factura
    (NIT del emisor + número, de cualquier local) y entrega los tickets que correspondan."""

    permission_classes = [EsValidador]
    throttle_scope = "sorteo_compra"

    def get(self, request):
        lista = compras.de_la_empresa(request.user)[:50]
        return Response({"results": [compras.datos(c) for c in lista]})

    def post(self, request):
        entrada = CompraSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        _exigir_revision(entrada.validated_data)
        compra, nueva = compras.registrar(request.user, **entrada.validated_data)
        return _respuesta_compra(compra, nueva)


def _exigir_revision(datos: dict) -> None:
    """Recepción marca que revisó la factura: fecha y tienda del Paseo (el apellido es opcional desde 2026-12-15).

    El QR no trae al comprador ni la ubicación: lo verifica una persona. Si algo no coincide, recepción
    aplica su política y se lo explica al cliente (el sistema no decide por ella).
    """
    if not datos.pop("factura_revisada", False):
        raise SorteoError("factura_sin_revisar",
                          "Marca la revisión de la factura: fecha y tienda del Paseo.", 400)


# --- Facturas que sube el cliente (fase 2) ------------------------------------------------------------

class MisFacturasView(_ConLimite):
    """El titular sube una factura (queda por revisar) y ve las que subió con su estado."""

    acepta_sesion_wallet = True
    authentication_classes = [SesionTarjeta]
    permission_classes = [EsTitular]
    throttle_classes = [LimitePorTarjeta, LimiteDiarioPorTarjeta]
    throttle_scope = "sorteo_factura"

    def get_throttles(self):
        return super().get_throttles() if self.request.method == "POST" else []

    def get(self, request):
        return Response({"results": [envios.datos_cliente(e) for e in envios.del_cliente(request.user.cuenta)]})

    def post(self, request):
        entrada = FacturaEnviadaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        envio, nuevo = envios.enviar(request.user.cuenta, **entrada.validated_data)
        return Response({**envios.datos_cliente(envio), "ya_enviada": not nuevo},
                        status=status.HTTP_201_CREATED if nuevo else status.HTTP_200_OK)


class RetirarFacturaView(_SinCache):
    """El titular retira una factura suya que todavía nadie revisó."""

    acepta_sesion_wallet = True
    authentication_classes = [SesionTarjeta]
    permission_classes = [EsTitular]

    def delete(self, request, pk):
        envios.retirar(request.user.cuenta, pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class BandejaRecepcionView(_SinCache):
    """Recepción: facturas que subieron los clientes y esperan revisión (la más antigua primero)."""

    permission_classes = [EsValidador]

    def get(self, request):
        pendientes = envios.bandeja()
        return Response({"total": pendientes.count(),
                         "results": [envios.datos_bandeja(e) for e in pendientes[:30]]})


class AprobarEnvioView(_ConLimite):
    permission_classes = [EsValidador]
    throttle_scope = "sorteo_compra"

    def post(self, request, pk):
        entrada = AprobarEnvioSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        _exigir_revision(entrada.validated_data)
        # Sin foto, lo único que prueba que la factura existe es la consulta del SIN (el CUF se puede calcular
        # sin tenerla): recepción tiene que confirmar que la abrió y coincide.
        verificada_en_sin = entrada.validated_data.pop("verificada_en_sin", False)
        sin_foto = FacturaEnviada.objects.filter(pk=pk, foto="").exists()
        if sin_foto and not verificada_en_sin:
            raise SorteoError("verifica_en_sin", "Esta factura no tiene foto: ábrela en Impuestos (SIN), "
                              "revisa que coincida y marca que la verificaste.", 400)
        return Response(envios.datos_bandeja(envios.aprobar(request.user, pk, **entrada.validated_data)))


class RechazarEnvioView(_SinCache):
    permission_classes = [EsValidador]

    def post(self, request, pk):
        entrada = RechazarEnvioSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return Response(envios.datos_bandeja(envios.rechazar(request.user, pk, entrada.validated_data["motivo"])))


class FotoEnvioView(_SinCache):
    """Evidencia privada para recepción y administración. Nunca hay una URL pública."""

    permission_classes = [PuedeVerFacturaEnviada]

    def get(self, request, pk):
        envio = envios.para_ver_foto(pk)
        tipo = "image/png" if envio.foto.name.lower().endswith(".png") else "image/jpeg"
        respuesta = FileResponse(envio.foto.open("rb"), content_type=tipo)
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
    ACCIONES = ("lanzar", "pausar", "reanudar", "extender", "cerrar", "horarios")

    def post(self, request, pk, accion):
        if accion not in self.ACCIONES:
            raise SorteoError("accion_desconocida", "Acción no válida.", 404)
        if accion == "horarios":
            entrada = HorarioCampaniaSerializer(data=request.data)
            entrada.is_valid(raise_exception=True)
            campanias.configurar_horarios(pk, entrada.validated_data, request.user)
            return Response(_panel_campanias())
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


class CuentasAdminView(_SinCache):
    """Cuentas desde el registro, incluidas las que todavía no tienen compras. Solo ADMIN."""

    permission_classes = [EsAdmin]

    def get(self, request):
        p = request.query_params
        return Response(cuentas_admin.listar(campania_id=p.get("campania"), q=p.get("q", ""),
                                            estado=p.get("estado", ""), pagina=p.get("pagina", 1)))


class RankingAdminView(_SinCache):
    """Participantes de una campaña (más tickets primero). Solo una lista: el ganador sale al azar en el sorteo."""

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


class IntegridadTicketsView(_SinCache):
    """Revisión de los tickets de una campaña (números repetidos, fuera del contador, cuentas desfasadas)."""

    permission_classes = [EsAdmin]

    def get(self, request):
        campania = ranking.elegir_campania(request.query_params.get("campania"))
        if campania is None:
            raise SorteoError("sin_campania", "Todavía no hay campañas lanzadas.", 404)
        return Response(tickets.verificar_integridad(campania))


class ExportarRankingView(_ExportarCsvView):
    generar = staticmethod(exportar.ranking_csv)


class ExportarComprasView(_ExportarCsvView):
    generar = staticmethod(exportar.compras_csv)


class ExportarTicketsView(_SinCache):
    """Lista oficial de tickets válidos (campaña cerrada) para el sorteo en otro sistema. Lleva cédula y
    celular completos; cada descarga queda auditada con su huella SHA-256, que también va en la cabecera."""

    permission_classes = [EsAdmin]

    def get(self, request):
        archivo, nombre, sha, _ = exportar.tickets_csv(request.user, request.query_params.get("campania"))
        respuesta = FileResponse(archivo, as_attachment=True, filename=nombre, content_type="text/csv; charset=utf-8")
        respuesta["X-Content-Type-Options"] = "nosniff"
        respuesta["X-Huella-SHA256"] = sha
        return respuesta


class TicketsFueraView(_SinCache):
    """Antes de exportar: cuántos tickets válidos quedarían fuera de la lista oficial por la edad mínima."""

    permission_classes = [EsAdmin]

    def get(self, request):
        from .ranking import elegir_campania

        campania = elegir_campania(request.query_params.get("campania"))
        if campania is None:
            raise SorteoError("sin_campania", "Todavía no hay campañas lanzadas.", 404)
        return Response(exportar.fuera_de_la_lista(campania))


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


class QuitarCedulaView(_SinCache):
    """Admin: quita la cédula de una tarjeta para que su dueño real pueda usarla (con motivo, queda auditado)."""

    permission_classes = [EsAdmin]

    def post(self, request, pk):
        cuenta = services.quitar_cedula(pk, request.user, str(request.data.get("motivo", "")))
        return Response({"cedula": cuenta.cedula})


class RevocarCodigoView(_SinCache):
    permission_classes = [EsAdmin]

    def post(self, request, pk):
        entrada = RevocarSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        cuenta = get_object_or_404(CuentaFidelizacion, pk=pk)
        nuevo = services.revocar_codigo(cuenta.pk, request.user, entrada.validated_data["motivo"])
        pase.resincronizar_si_existe(cuenta)
        return Response({"codigo": nuevo.codigo, "pases": services.estado_pases(cuenta)})


# --- Tiendas del Paseo (NIT y sucursal) ------------------------------------------------------------------

class UbicacionFacturaView(_ConLimite):
    """Recepción: ¿la factura es de una tienda del Paseo? Con el NIT y el CUF del QR. Solo un aviso."""

    permission_classes = [EsValidador]
    throttle_scope = "sorteo_resolver"

    def get(self, request):
        p = request.query_params
        return Response(tiendas.ubicacion(p.get("nit", "")[:30], p.get("cuf", "")[:128], p.get("numero", "")[:40]))


class TiendasAdminView(_SinCache):
    """Admin del Paseo: lista de tiendas (NIT y sucursal) y NIT vistos en facturas que aún no están en ella."""

    permission_classes = [EsAdmin]

    def get(self, request):
        return Response({"results": tiendas.lista(), "fuera_de_lista": tiendas.vistas_fuera_de_lista()})

    def post(self, request):
        entrada = TiendaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        tienda = tiendas.crear(request.user, **entrada.validated_data)
        return Response(tiendas.datos(tienda), status=status.HTTP_201_CREATED)


class TiendaAdminView(_SinCache):
    permission_classes = [EsAdmin]

    def patch(self, request, pk):
        entrada = TiendaActivaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        return Response(tiendas.datos(tiendas.cambiar_activa(pk, entrada.validated_data["activa"])))
