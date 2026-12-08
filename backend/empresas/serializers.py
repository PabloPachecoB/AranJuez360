from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers

from usuarios import services as cuentas
from usuarios.models import Usuario

from .models import Categoria, Empresa, FotoEmpresa, Horario, InvitacionEmpresa, Oferta, Producto


class RegistroEmpresaSerializer(serializers.Serializer):
    """Autorregistro de negocio/emprendimiento (rama reto3-paseoya de Alan).

    Desactivado por defecto: en Paseo 360 las empresas entran por invitación del admin
    (ver PERMITIR_AUTORREGISTRO_EMPRESAS)."""

    TIPOS_PERMITIDOS = (Empresa.Tipo.NEGOCIO, Empresa.Tipo.EMPRENDIMIENTO)

    nombre = serializers.CharField(max_length=120)
    tipo = serializers.ChoiceField(choices=[(t, t) for t in TIPOS_PERMITIDOS])
    categoria = serializers.PrimaryKeyRelatedField(queryset=Categoria.objects.all())
    email = serializers.EmailField()
    telefono = serializers.CharField(max_length=20, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    password_confirmacion = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_email(self, value):
        value = value.strip().lower()
        if Usuario.objects.filter(username=value).exists():
            raise serializers.ValidationError("Ya existe una cuenta con este correo.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirmacion"]:
            raise serializers.ValidationError({"password_confirmacion": "Las contraseñas no coinciden."})
        candidato = Usuario(username=attrs["email"], email=attrs["email"])
        try:
            validate_password(attrs["password"], candidato)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs


class CategoriaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Categoria
        fields = ["id", "nombre"]


class HorarioSerializer(serializers.ModelSerializer):
    dia_nombre = serializers.CharField(source="get_dia_display", read_only=True)

    class Meta:
        model = Horario
        fields = ["dia", "dia_nombre", "abre", "cierra", "cerrado"]

    def validate(self, attrs):
        if not attrs.get("cerrado") and not (attrs.get("abre") and attrs.get("cierra")):
            raise serializers.ValidationError("Indica hora de apertura y cierre, o marca el día como cerrado.")
        return attrs


class ProductoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Producto
        fields = [
            "id", "nombre", "descripcion", "seccion", "precio", "foto", "stock",
            "en_promocion", "precio_promocion", "activo", "creado_en",
        ]
        read_only_fields = ["creado_en"]

    def validate_precio(self, value):
        if value <= 0:
            raise serializers.ValidationError("El precio debe ser mayor a 0.")
        return value

    def validate(self, attrs):
        en_promocion = attrs.get("en_promocion", getattr(self.instance, "en_promocion", False))
        precio_promocion = attrs.get("precio_promocion", getattr(self.instance, "precio_promocion", None))
        precio = attrs.get("precio", getattr(self.instance, "precio", None))
        if en_promocion:
            if precio_promocion is None:
                raise serializers.ValidationError(
                    {"precio_promocion": "Requerido cuando el producto está en promoción."}
                )
            if precio is not None and precio_promocion >= precio:
                raise serializers.ValidationError(
                    {"precio_promocion": "Debe ser menor al precio regular."}
                )
        return attrs


class OfertaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Oferta
        fields = [
            "id", "producto", "titulo", "descripcion", "precio_oferta",
            "imagen", "inicio", "fin", "activo", "creado_en",
        ]
        read_only_fields = ["creado_en"]

    def validate_producto(self, producto):
        empresa = self.context["request"].user.empresa
        if producto and producto.empresa_id != empresa.id:
            raise serializers.ValidationError("El producto no pertenece a tu empresa.")
        return producto

    def validate(self, attrs):
        inicio = attrs.get("inicio", getattr(self.instance, "inicio", None))
        fin = attrs.get("fin", getattr(self.instance, "fin", None))
        if inicio and fin and fin < inicio:
            raise serializers.ValidationError({"fin": "La fecha de fin no puede ser anterior al inicio."})
        return attrs


class FotoEmpresaSerializer(serializers.ModelSerializer):
    class Meta:
        model = FotoEmpresa
        fields = ["id", "imagen", "titulo", "orden"]


# --- Vista administrativa -----------------------------------------------------

class EmpresaAdminSerializer(serializers.ModelSerializer):
    """El admin crea la empresa solo con datos mínimos; el resto lo llena la empresa."""

    categoria_nombre = serializers.CharField(source="categoria.nombre", read_only=True, default=None)
    ficha_completa = serializers.SerializerMethodField()

    class Meta:
        model = Empresa
        fields = [
            "id", "nombre", "tipo", "categoria", "categoria_nombre", "email_contacto",
            "telefono", "piso", "local", "logo", "activo", "ficha_completa", "creado_en",
        ]
        read_only_fields = ["piso", "local", "logo", "creado_en"]

    def get_ficha_completa(self, obj):
        return bool(obj.logo and obj.piso and obj.local and obj.horarios.exists())

    def validate_email_contacto(self, value):
        value = value.lower()
        usuarios = Usuario.objects.filter(username=value)
        if self.instance:
            usuarios = usuarios.exclude(empresa=self.instance)
        if usuarios.exists():
            raise serializers.ValidationError("Ya existe una cuenta con este correo.")
        return value


# --- Panel de la empresa ------------------------------------------------------

class EmpresaPerfilSerializer(serializers.ModelSerializer):
    """Lo que la empresa puede completar y modificar de su propia ficha."""

    categoria_nombre = serializers.CharField(source="categoria.nombre", read_only=True, default=None)
    horarios = HorarioSerializer(many=True, read_only=True)
    fotos = serializers.SerializerMethodField()

    def get_fotos(self, obj):
        return FotoEmpresaSerializer(obj.fotos.all(), many=True, context=self.context).data

    class Meta:
        model = Empresa
        fields = [
            "id", "nombre", "tipo", "categoria_nombre", "email_contacto", "telefono",
            "descripcion", "piso", "local", "referencia", "logo", "activo", "horarios",
            "lema", "portada", "whatsapp", "facebook", "instagram", "sitio_web", "fotos",
        ]
        read_only_fields = ["nombre", "tipo", "email_contacto"]


class CajeroSerializer(serializers.ModelSerializer):
    """Cajero de la empresa logueada. Lo crea y desactiva la propia empresa, sin pasar
    por el admin de Django: la contraseña temporal se genera y se envía por correo
    (mismo mecanismo que usan las empresas al recibir su acceso, ver usuarios.services)."""

    class Meta:
        model = Usuario
        fields = ["id", "first_name", "last_name", "email", "is_active"]
        # El nombre es lo que se ve en «Registró» (ficha, PDF y CSV del sorteo): obligatorio al crear.
        extra_kwargs = {"first_name": {"required": True, "allow_blank": False},
                        "last_name": {"required": True, "allow_blank": False}}

    def validate_email(self, value):
        value = value.strip().lower()
        if self.instance is None and Usuario.objects.filter(username=value).exists():
            raise serializers.ValidationError("Ya existe una cuenta con este correo.")
        return value

    def create(self, validated_data):
        empresa = validated_data["empresa"]
        return cuentas.crear_cuenta_con_acceso(
            validated_data["email"],
            Usuario.Rol.CAJERO,
            empresa.nombre,
            empresa=empresa,
            first_name=validated_data.get("first_name", ""),
            last_name=validated_data.get("last_name", ""),
        )

    def update(self, instance, validated_data):
        validated_data.pop("email", None)  # cambiarlo desincronizaría el username; no se permite por ahora
        return super().update(instance, validated_data)


# --- Público (app y web) --------------------------------------------------------

class OfertaPublicaSerializer(OfertaSerializer):
    """Oferta vigente para la app: incluye el negocio y el precio normal del producto."""

    empresa_id = serializers.IntegerField(source="empresa.id", read_only=True)
    empresa_nombre = serializers.CharField(source="empresa.nombre", read_only=True)
    piso = serializers.CharField(source="empresa.piso", read_only=True)
    local = serializers.CharField(source="empresa.local", read_only=True)
    precio_normal = serializers.DecimalField(
        source="producto.precio", max_digits=10, decimal_places=2, read_only=True, default=None
    )

    class Meta(OfertaSerializer.Meta):
        fields = [
            "id", "titulo", "descripcion", "precio_oferta", "precio_normal", "imagen", "fin",
            "empresa_id", "empresa_nombre", "piso", "local",
        ]
        read_only_fields = fields


class ProductoPublicoSerializer(serializers.ModelSerializer):
    """Plato o producto para el marketplace de la app, con los datos del negocio que lo vende."""

    empresa_nombre = serializers.CharField(source="empresa.nombre", read_only=True)
    empresa_logo = serializers.ImageField(source="empresa.logo", read_only=True)
    piso = serializers.CharField(source="empresa.piso", read_only=True)
    local = serializers.CharField(source="empresa.local", read_only=True)

    class Meta:
        model = Producto
        fields = [
            "id", "nombre", "descripcion", "seccion", "precio", "en_promocion", "precio_promocion", "foto",
            "empresa", "empresa_nombre", "empresa_logo", "piso", "local",
        ]
        read_only_fields = fields


def abierto_ahora(empresa) -> bool | None:
    """Si está atendiendo ahora según sus horarios (None si no cargó horarios)."""
    horarios = list(empresa.horarios.all())
    if not horarios:
        return None
    ahora = timezone.localtime()
    hoy = next((h for h in horarios if h.dia == ahora.weekday()), None)
    if hoy is None or hoy.cerrado or not hoy.abre or not hoy.cierra:
        return False
    return hoy.abre <= ahora.time() < hoy.cierra


class EmpresaPublicaListSerializer(serializers.ModelSerializer):
    categoria_nombre = serializers.CharField(source="categoria.nombre", read_only=True, default=None)
    abierto_ahora = serializers.SerializerMethodField()
    ofertas_vigentes = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Empresa
        fields = [
            "id", "nombre", "tipo", "categoria", "categoria_nombre", "piso", "local", "logo",
            "lema", "portada", "abierto_ahora", "ofertas_vigentes",
        ]

    def get_abierto_ahora(self, obj):
        return abierto_ahora(obj)


class EmpresaPublicaDetalleSerializer(EmpresaPublicaListSerializer):
    horarios = HorarioSerializer(many=True, read_only=True)
    productos = serializers.SerializerMethodField()
    ofertas = serializers.SerializerMethodField()
    fotos = serializers.SerializerMethodField()
    recompensas = serializers.SerializerMethodField()

    class Meta(EmpresaPublicaListSerializer.Meta):
        fields = EmpresaPublicaListSerializer.Meta.fields + [
            "descripcion", "referencia", "telefono", "horarios", "productos", "ofertas",
            "whatsapp", "facebook", "instagram", "sitio_web", "fotos", "recompensas",
        ]

    def get_fotos(self, obj):
        return FotoEmpresaSerializer(obj.fotos.all(), many=True, context=self.context).data

    def get_recompensas(self, obj):
        """Premios que se canjean con monedas en este negocio (sin el valor en Bs)."""
        from fidelizacion.serializers import RecompensaClienteSerializer

        qs = obj.recompensas.filter(activo=True)
        return RecompensaClienteSerializer(qs, many=True, context=self.context).data

    def get_productos(self, obj):
        qs = obj.productos.filter(activo=True)
        return ProductoSerializer(qs, many=True, context=self.context).data

    def get_ofertas(self, obj):
        hoy = timezone.localdate()
        qs = obj.ofertas.filter(activo=True, inicio__lte=hoy, fin__gte=hoy)
        return OfertaSerializer(qs, many=True, context=self.context).data



# --- Alta por invitación ------------------------------------------------------------

class InvitacionEmpresaSerializer(serializers.ModelSerializer):
    tipo_nombre = serializers.CharField(source="get_tipo_display", read_only=True)
    categoria_nombre = serializers.CharField(source="categoria.nombre", read_only=True, default=None)
    empresa_nombre = serializers.CharField(source="empresa.nombre", read_only=True, default=None)
    estado_nombre = serializers.SerializerMethodField()
    aceptada_por_nombre = serializers.SerializerMethodField()

    class Meta:
        model = InvitacionEmpresa
        fields = [
            "id", "email", "tipo", "tipo_nombre", "nombre_sugerido", "categoria", "categoria_nombre",
            "empresa", "empresa_nombre", "mensaje", "estado", "estado_nombre", "expira_en", "creado_en",
            "aceptada_en", "aceptada_por_nombre",
        ]
        read_only_fields = fields

    def get_estado_nombre(self, obj):
        if obj.estado == InvitacionEmpresa.Estado.PENDIENTE and obj.expira_en < timezone.now():
            return "Vencida"
        return obj.get_estado_display()

    def get_aceptada_por_nombre(self, obj):
        return obj.aceptada_por and (obj.aceptada_por.get_full_name() or obj.aceptada_por.email)


class CrearInvitacionSerializer(serializers.Serializer):
    email = serializers.EmailField()
    tipo = serializers.ChoiceField(choices=Empresa.Tipo.choices, default=Empresa.Tipo.NEGOCIO)
    nombre_sugerido = serializers.CharField(max_length=120, required=False, allow_blank=True)
    categoria = serializers.PrimaryKeyRelatedField(queryset=Categoria.objects.all(), required=False, allow_null=True)
    empresa = serializers.PrimaryKeyRelatedField(queryset=Empresa.objects.all(), required=False, allow_null=True)
    mensaje = serializers.CharField(max_length=300, required=False, allow_blank=True)


class AceptarInvitacionSerializer(serializers.Serializer):
    """Lo que llena el invitado: su nombre, el de la empresa y su propia contraseña
    (validación de contraseña tomada del autorregistro de la rama reto3-paseoya)."""

    nombre_empresa = serializers.CharField(max_length=120, required=False, allow_blank=True)
    first_name = serializers.CharField(max_length=60)
    last_name = serializers.CharField(max_length=60)
    password = serializers.CharField(write_only=True)
    password_confirmacion = serializers.CharField(write_only=True)

    def validate(self, attrs):
        invitacion = self.context["invitacion"]
        if not invitacion.empresa and not (attrs.get("nombre_empresa") or invitacion.nombre_sugerido).strip():
            raise serializers.ValidationError({"nombre_empresa": "Escribe el nombre de tu empresa."})
        if attrs["password"] != attrs["password_confirmacion"]:
            raise serializers.ValidationError({"password_confirmacion": "Las contraseñas no coinciden."})
        try:
            validate_password(attrs["password"], Usuario(username=invitacion.email, email=invitacion.email))
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": list(exc.messages)})
        return attrs
