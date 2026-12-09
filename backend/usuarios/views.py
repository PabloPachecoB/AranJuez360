import uuid

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

# Límite compartido por los workers e IP solo de SORTEO_IP_HEADER (nunca X-Forwarded-For).
from sorteo.red import LimiteSorteo

from . import eliminar_cuenta as borrar_cuenta
from . import avisos, services, verificacion
from .models import CodigoVerificacion, Usuario
from .permissions import EsAdmin
from .serializers import (
    ProcedenciaSerializer,
    CambiarPasswordSerializer,
    DesafioSerializer,
    LoginSerializer,
    RecuperarPasswordSerializer,
    RestablecerPasswordSerializer,
    VerificarCodigoSerializer,
    PorteroSerializer,
    UsuarioAdminSerializer,
    RegistroClienteSerializer,
    UsuarioSerializer,
)


def _paso_codigo(registro, paso: str):
    return {
        "paso": paso,
        "desafio": str(registro.desafio),
        "email": registro.usuario.email,
        "vence_en_minutos": settings.CODIGO_VERIFICACION_MINUTOS,
    }


def _codigo_error(fn, *args):
    try:
        return fn(*args)
    except verificacion.CodigoError as exc:
        raise ValidationError({"detail": str(exc)})


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LimiteSorteo])
def registro(request):
    """Alta de clientes desde la app. Envía un código al correo para verificarlo;
    la sesión se entrega recién al validar el código (verificar-codigo)."""
    serializer = RegistroClienteSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    with transaction.atomic():
        user = serializer.save()
        codigo = verificacion.emitir_codigo(user, CodigoVerificacion.Proposito.VERIFICAR_EMAIL)
    return Response(_paso_codigo(codigo, "verificar_correo"), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LimiteSorteo])
def login(request):
    """Paso 1: correo + contraseña. Si son correctos, envía un código al correo
    (doble autenticación). No revela si el correo existe."""
    entrada = LoginSerializer(data=request.data)
    entrada.is_valid(raise_exception=True)
    user = authenticate(
        request,
        username=entrada.validated_data["email"].strip().lower(),
        password=entrada.validated_data["password"],
    )
    if user is None:
        raise ValidationError({"detail": "Correo o contraseña incorrectos."})
    if user.email_verificado:
        codigo = verificacion.emitir_codigo(user, CodigoVerificacion.Proposito.LOGIN)
        return Response(_paso_codigo(codigo, "codigo_login"))
    codigo = verificacion.emitir_codigo(user, CodigoVerificacion.Proposito.VERIFICAR_EMAIL)
    return Response(_paso_codigo(codigo, "verificar_correo"))


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LimiteSorteo])
def verificar_codigo(request):
    """Paso 2: valida el código del correo y entrega los tokens de sesión."""
    entrada = VerificarCodigoSerializer(data=request.data)
    entrada.is_valid(raise_exception=True)
    user = _codigo_error(
        verificacion.verificar_codigo, entrada.validated_data["desafio"], entrada.validated_data["codigo"]
    )
    refresh = RefreshToken.for_user(user)
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])
    if user.rol == Usuario.Rol.ADMIN:
        avisos.inicio_admin(user, request)
    return Response({
        "access": str(refresh.access_token),
        "refresh": str(refresh),
        "usuario": UsuarioSerializer(user).data,
    })


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LimiteSorteo])
def reenviar_codigo(request):
    entrada = DesafioSerializer(data=request.data)
    entrada.is_valid(raise_exception=True)
    nuevo = _codigo_error(verificacion.reenviar_codigo, entrada.validated_data["desafio"])
    paso = {
        CodigoVerificacion.Proposito.VERIFICAR_EMAIL: "verificar_correo",
        CodigoVerificacion.Proposito.RECUPERAR: "codigo_recuperar",
    }.get(nuevo.proposito, "codigo_login")
    return Response(_paso_codigo(nuevo, paso))


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LimiteSorteo])
def recuperar_password(request):
    """¿Olvidaste tu contraseña? Manda un código al correo. La respuesta es igual exista o no la cuenta
    (no revela qué correos están registrados)."""
    entrada = RecuperarPasswordSerializer(data=request.data)
    entrada.is_valid(raise_exception=True)
    email = entrada.validated_data["email"].strip().lower()
    user = Usuario.objects.filter(username=email, is_active=True).first()
    if user is None:
        return Response({
            "paso": "codigo_recuperar", "desafio": str(uuid.uuid4()), "email": email,
            "vence_en_minutos": settings.CODIGO_VERIFICACION_MINUTOS,
        })
    codigo = verificacion.emitir_codigo(user, CodigoVerificacion.Proposito.RECUPERAR)
    return Response(_paso_codigo(codigo, "codigo_recuperar"))


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([LimiteSorteo])
def restablecer_password(request):
    """Código del correo + contraseña nueva. Cierra las sesiones abiertas; luego se entra con el login normal."""
    entrada = RestablecerPasswordSerializer(data=request.data)
    entrada.is_valid(raise_exception=True)
    datos = entrada.validated_data
    # La contraseña se valida antes de gastar el código: si es débil, la persona corrige sin pedir otro.
    dueno = verificacion.usuario_del_desafio(datos["desafio"], CodigoVerificacion.Proposito.RECUPERAR)
    if dueno is not None:
        try:
            validate_password(datos["password_nueva"], dueno)
        except DjangoValidationError as exc:
            raise ValidationError({"password_nueva": list(exc.messages)})
    user = _codigo_error(
        verificacion.verificar_codigo, datos["desafio"], datos["codigo"], (CodigoVerificacion.Proposito.RECUPERAR,)
    )
    with transaction.atomic():
        user.set_password(datos["password_nueva"])
        user.debe_cambiar_password = False
        user.save(update_fields=["password", "debe_cambiar_password"])
        # Quien tenía la contraseña anterior pierde su sesión.
        for token in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=token)
        avisos.password_cambiada(user, request)
    return Response({"status": "ok"})


for _vista in (registro, login, verificar_codigo, reenviar_codigo, recuperar_password, restablecer_password):
    _vista.cls.throttle_scope = "auth"


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def salir(request):
    """Cierra la sesión: invalida el refresh token para que no sirva aunque lo copien.
    El cliente igual debe borrar sus tokens locales."""
    token = (request.data or {}).get("refresh")
    if not token:
        raise ValidationError({"refresh": "Falta el token de sesión a cerrar."})
    try:
        RefreshToken(token).blacklist()
    except TokenError:
        # Token ya vencido o inválido: la sesión ya no existe, no es un error para el usuario.
        pass
    return Response({"status": "sesion cerrada"})


@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def yo(request):
    """GET: perfil. PATCH: el cliente completa de dónde es (procedencia y ciudad)."""
    if request.method == "PATCH":
        serializer = ProcedenciaSerializer(request.user, data=request.data, partial=False)
        serializer.is_valid(raise_exception=True)
        serializer.save()
    return Response(UsuarioSerializer(request.user).data)


@api_view(["GET"])
@permission_classes([AllowAny])
def procedencias(request):
    """Opciones de procedencia para el registro de la app: provincias de Cochabamba u Otro."""
    return Response([{"valor": v, "nombre": n} for v, n in Usuario.Procedencia.choices])


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def eliminar_cuenta(request):
    """El cliente elimina su cuenta (exigido por Apple y Google Play). Pide la contraseña otra vez y la palabra
    ELIMINAR, para que un teléfono prestado o un toque accidental no borre la cuenta."""
    datos = request.data or {}
    if str(datos.get("confirmacion", "")).strip().upper() != "ELIMINAR":
        raise ValidationError({"confirmacion": "Escribe ELIMINAR para confirmar."})
    try:
        borrar_cuenta.eliminar(request.user, datos.get("password", ""))
    except borrar_cuenta.NoSePuedeEliminar as exc:
        return Response({"codigo": exc.codigo, "detail": exc.mensaje}, status=exc.status)
    return Response({"status": "cuenta eliminada"})


eliminar_cuenta.cls.throttle_scope = "auth"  # adivinar la contraseña aquí tiene el mismo límite que en el login


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def cambiar_password(request):
    serializer = CambiarPasswordSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    user = request.user
    user.set_password(serializer.validated_data["password_nueva"])
    user.debe_cambiar_password = False
    user.save(update_fields=["password", "debe_cambiar_password"])
    avisos.password_cambiada(user, request)
    return Response({"status": "ok", "usuario": UsuarioSerializer(user).data})


class PorteroAdminViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Porteros del Paseo. No se borran: se desactivan (is_active=false)."""

    serializer_class = PorteroSerializer
    permission_classes = [EsAdmin]
    queryset = Usuario.objects.filter(rol=Usuario.Rol.PORTERO).order_by("first_name")

    def perform_create(self, serializer):
        datos = serializer.validated_data
        nombre = f"{datos['first_name']} {datos.get('last_name', '')}".strip()
        email = datos.pop("email")
        serializer.instance = services.crear_cuenta_con_acceso(
            email, Usuario.Rol.PORTERO, nombre, **datos
        )

    def perform_update(self, serializer):
        email = serializer.validated_data.get("email")
        if email:
            serializer.save(username=email)
        else:
            serializer.save()

    @action(detail=True, methods=["post"], url_path="reenviar-acceso")
    def reenviar_acceso(self, request, pk=None):
        portero = self.get_object()
        services.reenviar_acceso(portero, portero.get_full_name() or portero.username)
        return Response({"status": "enviado", "email": portero.email})



class ValidadorAdminViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """Validadores de facturas en recepción (sorteo). No se borran: se desactivan (is_active=false)."""

    serializer_class = PorteroSerializer
    permission_classes = [EsAdmin]
    queryset = Usuario.objects.filter(rol=Usuario.Rol.VALIDADOR).order_by("first_name")

    def perform_create(self, serializer):
        datos = serializer.validated_data
        nombre = f"{datos['first_name']} {datos.get('last_name', '')}".strip()
        email = datos.pop("email")
        serializer.instance = services.crear_cuenta_con_acceso(
            email, Usuario.Rol.VALIDADOR, nombre, **datos
        )

    def perform_update(self, serializer):
        email = serializer.validated_data.get("email")
        if email:
            serializer.save(username=email)
        else:
            serializer.save()

    @action(detail=True, methods=["post"], url_path="reenviar-acceso")
    def reenviar_acceso(self, request, pk=None):
        portero = self.get_object()  # mismo flujo que porteros
        services.reenviar_acceso(portero, portero.get_full_name() or portero.username)
        return Response({"status": "enviado", "email": portero.email})

class UsuarioAdminViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet
):
    """Todos los usuarios: filtros ?rol=&activo=true|false&sin_activar=true&buscar=."""

    serializer_class = UsuarioAdminSerializer
    permission_classes = [EsAdmin]
    http_method_names = ["get", "patch", "head", "options"]

    def get_queryset(self):
        qs = Usuario.objects.select_related("empresa").order_by("-date_joined")
        params = self.request.query_params
        if params.get("rol"):
            qs = qs.filter(rol__in=[r.strip().upper() for r in params["rol"].split(",") if r.strip()])
        if params.get("activo") in ("true", "false"):
            qs = qs.filter(is_active=params["activo"] == "true")
        if params.get("sin_activar") == "true":
            qs = qs.filter(debe_cambiar_password=True)
        if params.get("buscar"):
            b = params["buscar"]
            qs = qs.filter(
                Q(email__icontains=b) | Q(first_name__icontains=b) | Q(last_name__icontains=b)
            )
        return qs

    def perform_update(self, serializer):
        if serializer.instance == self.request.user and serializer.validated_data.get("is_active") is False:
            raise ValidationError({"is_active": "No puedes desactivar tu propia cuenta."})
        serializer.save()
