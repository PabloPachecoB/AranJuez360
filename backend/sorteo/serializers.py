from decimal import Decimal

from django.core.exceptions import ValidationError as DjangoValidationError
from django import forms
from django.core.validators import FileExtensionValidator
from rest_framework import serializers

from paseo_erp.validadores import validar_imagen_subida

from . import services
from .models import DesafioContacto
from .texto import limpiar_nombre
from .identidad import normalizar_cedula, validar_edad, validar_fecha_nacimiento

_DESAFIO_INVALIDO = "El código ya no es válido. Empieza de nuevo."

_FOTO_JPG_PNG = ("La foto debe ser JPG o PNG. En iPhone: Ajustes › Cámara › Formatos › «Más compatible», "
                 "o toma una captura de pantalla de la foto.")


class _FotoFactura(serializers.ImageField):
    """Como ImageField, pero sin el validador de extensión de Django, cuyo mensaje enumera decenas de formatos:
    la extensión la revisa el FileExtensionValidator con un mensaje claro (también para las fotos HEIC de iPhone)."""

    class _DjangoImageField(forms.ImageField):
        default_validators = []


class _Nombre(serializers.CharField):
    """Nombres o apellidos: solo letras, sin espacios de más y con mayúsculas ordenadas."""

    def __init__(self, **kw):
        super().__init__(
            min_length=2, max_length=80, trim_whitespace=True,
            error_messages={
                "blank": "Completa este campo.",
                "required": "Completa este campo.",
                "min_length": "Escribe al menos {min_length} letras.",
                "max_length": "Usa como máximo {max_length} caracteres.",
            },
            **kw,
        )

    def to_internal_value(self, data):
        try:
            return limpiar_nombre(super().to_internal_value(data))
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc


class RegistroSerializer(serializers.Serializer):
    nombres = _Nombre()
    apellidos = _Nombre()
    # Obligatorios: van impresos en el cupón y sirven para comprobar la identidad de quien gane.
    cedula = serializers.CharField(max_length=24, error_messages={
        "blank": "Escribe tu cédula.", "required": "Escribe tu cédula.", "max_length": "La cédula es demasiado larga."})
    fecha_nacimiento = serializers.DateField(validators=[validar_fecha_nacimiento], error_messages={
        "required": "Escribe tu fecha de nacimiento.", "null": "Escribe tu fecha de nacimiento.",
        "invalid": "Escribe tu fecha de nacimiento."})
    correo = serializers.CharField(max_length=254, error_messages={"blank": "Escribe tu correo.", "required": "Escribe tu correo."})
    celular = serializers.CharField(max_length=30, error_messages={"blank": "Escribe tu celular.", "required": "Escribe tu celular."})
    canal = serializers.ChoiceField(
        choices=DesafioContacto.Canal.choices,
        error_messages={"invalid_choice": "Elige correo o celular.", "required": "Elige correo o celular."},
    )
    acepta_terminos = serializers.BooleanField(
        error_messages={"required": "Debes aceptar los términos y condiciones.",
                        "invalid": "Debes aceptar los términos y condiciones."},
    )

    def validate_correo(self, valor):
        correo = services.normalizar_correo(valor)
        if correo is None:
            raise serializers.ValidationError(services.mensaje_correo(valor))
        return correo

    def validate_cedula(self, valor):
        return normalizar_cedula(valor)

    def validate_fecha_nacimiento(self, valor):
        _edad_de_la_campania(valor)
        return valor

    def validate_celular(self, valor):
        celular = services.normalizar_celular(valor)
        if celular is None:
            raise serializers.ValidationError(services.mensaje_celular(valor))
        return celular

    def validate_acepta_terminos(self, value):
        if not value:
            raise serializers.ValidationError("Debes aceptar los términos y condiciones.")
        return value


def _edad_de_la_campania(valor):
    """La edad mínima de la campaña en curso (sin campaña en curso no hay límite: se controla al aprobar)."""
    try:
        validar_edad(valor, services.campania_activa())
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.messages) from exc


class DatosCuponSerializer(serializers.Serializer):
    """Cédula y fecha de nacimiento del cupón, para completar tarjetas creadas antes de pedirlas."""

    cedula = serializers.CharField(max_length=24, error_messages={
        "blank": "Escribe la cédula.", "required": "Escribe la cédula.", "max_length": "La cédula es demasiado larga."})
    fecha_nacimiento = serializers.DateField(validators=[validar_fecha_nacimiento], error_messages={
        "required": "Escribe la fecha de nacimiento.", "null": "Escribe la fecha de nacimiento.",
        "invalid": "Escribe la fecha de nacimiento."})

    def validate_cedula(self, valor):
        return normalizar_cedula(valor)


    def validate_fecha_nacimiento(self, valor):
        _edad_de_la_campania(valor)
        return valor


class AltaPresencialSerializer(DatosCuponSerializer):
    """Recepción registra a quien no tiene correo ni maneja el celular, con su carnet delante."""

    nombres = _Nombre()
    apellidos = _Nombre()
    explico_terminos = serializers.BooleanField(error_messages={
        "required": "Marca que le explicaste los términos.", "invalid": "Marca que le explicaste los términos."})
    firmo_terminos = serializers.BooleanField(error_messages={
        "required": "Marca que firmó el papel de los términos.", "invalid": "Marca que firmó el papel de los términos."})

    def validate_explico_terminos(self, valor):
        if not valor:
            raise serializers.ValidationError("Explícale los términos y marca que los aceptó.")
        return valor

    def validate_firmo_terminos(self, valor):
        if not valor:
            raise serializers.ValidationError("El cliente debe firmar el papel de los términos.")
        return valor


class BuscarCedulaSerializer(serializers.Serializer):
    cedula = serializers.CharField(max_length=24, error_messages={
        "blank": "Escribe la cédula.", "required": "Escribe la cédula.", "max_length": "La cédula es demasiado larga."})

    def validate_cedula(self, valor):
        return normalizar_cedula(valor)


class DatosCuponRecepcionSerializer(DatosCuponSerializer):
    codigo = serializers.CharField(max_length=20, error_messages={
        "max_length": "Ese QR no es una tarjeta del sorteo: escanea el QR de la tarjeta del cliente."})


class DesafioSerializer(serializers.Serializer):
    desafio = serializers.UUIDField(error_messages={"invalid": _DESAFIO_INVALIDO, "required": _DESAFIO_INVALIDO})


class VerificarSerializer(DesafioSerializer):
    codigo = serializers.RegexField(
        r"^\d{6}$",
        error_messages={"invalid": "El código tiene 6 dígitos.", "blank": "Escribe el código.", "required": "Escribe el código."},
    )


class RecuperarSerializer(serializers.Serializer):
    contacto = serializers.CharField(
        max_length=254,
        error_messages={"blank": "Escribe tu correo o tu celular.", "required": "Escribe tu correo o tu celular."},
    )


class CampaniaSerializer(serializers.Serializer):
    """Datos de una campaña al crearla o editarla desde el panel del admin."""

    nombre = serializers.CharField(
        min_length=3, max_length=80, trim_whitespace=True,
        error_messages={"blank": "Ponle un nombre.", "required": "Ponle un nombre.",
                        "min_length": "El nombre es muy corto."},
    )
    bs_por_punto = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("1"), max_value=Decimal("100000"),
        error_messages={"min_value": "Debe ser al menos Bs 1.", "max_value": "Es demasiado alto.",
                        "invalid": "Escribe un monto, por ejemplo 200."},
    )
    inicio = serializers.DateField(required=False, allow_null=True)
    cierre = serializers.DateField(required=False, allow_null=True)
    fecha_sorteo = serializers.DateField(required=False, allow_null=True)
    # Sin valor por defecto aquí: si el panel no los manda, la campaña conserva los suyos.
    monto_minimo_compra = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0"), max_value=Decimal("100000"), required=False,
        error_messages={"min_value": "No puede ser negativo.", "invalid": "Escribe un monto, por ejemplo 50."},
    )
    prefijo_ticket = serializers.RegexField(
        r"^[A-Za-z]{1,3}$", required=False,
        error_messages={"invalid": "Usa de 1 a 3 letras, por ejemplo N."},
    )
    ganadores_distintos = serializers.BooleanField(required=False)
    edad_minima = serializers.IntegerField(
        required=False, min_value=0, max_value=99,
        error_messages={"min_value": "No puede ser negativa.", "max_value": "Es demasiado alta.",
                        "invalid": "Escribe una edad, por ejemplo 18 (0 = sin límite)."},
    )

    def validate_prefijo_ticket(self, valor):
        return valor.upper()


class AccionCampaniaSerializer(serializers.Serializer):
    motivo = serializers.CharField(required=False, allow_blank=True, max_length=250)
    cierre = serializers.DateField(required=False, allow_null=True)
    fecha_sorteo = serializers.DateField(required=False, allow_null=True)


class HorarioCampaniaSerializer(serializers.Serializer):
    horarios_validacion = serializers.JSONField()
    hora_cierre_validacion = serializers.TimeField(input_formats=["%H:%M"], format="%H:%M")
    motivo = serializers.CharField(min_length=5, max_length=100, trim_whitespace=True)

    def validate_horarios_validacion(self, valor):
        from django.core.exceptions import ValidationError
        from .horarios import validar_franjas
        try:
            validar_franjas(valor)
        except ValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return valor


class CompraSerializer(serializers.Serializer):
    """Compra que registra la caja. El monto se valida en `compras` (Decimal, Bs con hasta 2 decimales)."""

    codigo = serializers.CharField(max_length=20, error_messages={
        "blank": "Escanea la tarjeta del cliente.",
        "max_length": "Ese QR no es una tarjeta del sorteo: escanea el QR de la tarjeta del cliente."})
    comprobante = serializers.CharField(max_length=40, error_messages={
        "blank": "Escribe el número de factura o ticket.", "max_length": "El comprobante es demasiado largo."})
    monto = serializers.CharField(max_length=20, error_messages={"blank": "Escribe el monto del ticket."})
    clave = serializers.UUIDField(error_messages={"invalid": "Clave de la compra no válida."})
    # Recepción marca que revisó fecha, tienda del Paseo y apellido del cliente: sin eso no se aprueba.
    factura_revisada = serializers.BooleanField(required=False, default=False)
    # NIT de quien emitió la factura (recepción lo toma del QR de Impuestos). Opcional para la caja de un local.
    nit_emisor = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    cuf = serializers.CharField(max_length=128, required=False, allow_blank=True,
                                error_messages={"max_length": "El CUF es demasiado largo: revísalo."}, default="")
    # Fecha impresa en la factura: recepción la exige (solo valen las de la campaña).
    fecha_factura = serializers.DateField(required=False, allow_null=True, default=None,
                                          error_messages={"invalid": "Fecha de la factura no válida."})
    # Foto del ticket: JPG o PNG, con los mismos topes de tamaño que toda imagen subida.
    foto = _FotoFactura(
        required=False, allow_null=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"], message=_FOTO_JPG_PNG),
                    validar_imagen_subida],
        error_messages={"invalid_image": "La foto no es una imagen válida. Toma otra."},
    )


class FacturaEnviadaSerializer(serializers.Serializer):
    """Factura que sube el cliente desde su tarjeta. La foto es opcional solo si escaneó el QR (envios.enviar)."""

    nit_emisor = serializers.CharField(max_length=30, error_messages={"blank": "Escribe el NIT de quien emitió la factura."})
    cuf = serializers.CharField(max_length=128, required=False, allow_blank=True,
                                error_messages={"max_length": "El CUF es demasiado largo: revísalo."}, default="")
    comprobante = serializers.CharField(max_length=40, error_messages={
        "blank": "Escribe el número de la factura.", "max_length": "El número es demasiado largo."})
    monto = serializers.CharField(max_length=20, error_messages={"blank": "Escribe el monto total de la factura."})
    fecha_factura = serializers.DateField(error_messages={
        "required": "Escribe la fecha de la factura.", "invalid": "Fecha de la factura no válida."})
    clave = serializers.UUIDField(error_messages={"invalid": "Clave no válida."})
    foto = _FotoFactura(
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"], message=_FOTO_JPG_PNG),
                    validar_imagen_subida],
        required=False, allow_null=True, default=None,
        error_messages={"required": "Sube una foto de la factura.", "invalid_image": "La foto no es una imagen válida."},
    )


class AprobarEnvioSerializer(serializers.Serializer):
    """Recepción puede corregir lo que el cliente escribió mal, mirando la foto."""

    # Recepción marca que revisó fecha, tienda del Paseo y apellido del cliente: sin eso no se aprueba.
    factura_revisada = serializers.BooleanField(required=False, default=False)
    # Obligatorio si el cliente no subió foto (escaneó el QR): recepción abrió la factura en el SIN y coincide.
    verificada_en_sin = serializers.BooleanField(required=False, default=False)

    nit_emisor = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    cuf = serializers.CharField(max_length=128, required=False, allow_blank=True,
                                error_messages={"max_length": "El CUF es demasiado largo: revísalo."})
    comprobante = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    monto = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    fecha_factura = serializers.DateField(required=False, allow_null=True, default=None)


class RechazarEnvioSerializer(serializers.Serializer):
    motivo = serializers.CharField(max_length=250, error_messages={"blank": "Escribe el motivo."})


class DevolucionSerializer(serializers.Serializer):
    motivo = serializers.CharField(max_length=250, required=False, allow_blank=True)


class RevocarSerializer(serializers.Serializer):
    motivo = serializers.CharField(
        min_length=3, max_length=200,
        error_messages={"blank": "Indica el motivo.", "required": "Indica el motivo.", "min_length": "Indica el motivo."},
    )


class TiendaSerializer(serializers.Serializer):
    nombre = serializers.CharField(max_length=120, error_messages={"blank": "Escribe el nombre de la tienda."})
    nit = serializers.CharField(max_length=30, error_messages={"blank": "Escribe el NIT de la tienda."})
    sucursal = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=0, max_value=9999,
                                        error_messages={"invalid": "La sucursal es un número (0 = casa matriz)."})


class TiendaActivaSerializer(serializers.Serializer):
    activa = serializers.BooleanField()
