from decimal import Decimal

from django.core.validators import FileExtensionValidator
from rest_framework import serializers

from paseo_erp.validadores import validar_imagen_subida

from . import services
from .models import DesafioContacto
from .texto import limpiar_nombre

_DESAFIO_INVALIDO = "El código ya no es válido. Empieza de nuevo."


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
    correo = serializers.CharField(max_length=254, error_messages={"blank": "Escribe tu correo.", "required": "Escribe tu correo."})
    celular = serializers.CharField(max_length=30, error_messages={"blank": "Escribe tu celular.", "required": "Escribe tu celular."})
    canal = serializers.ChoiceField(
        choices=DesafioContacto.Canal.choices,
        error_messages={"invalid_choice": "Elige correo o celular.", "required": "Elige correo o celular."},
    )
    acepta_terminos = serializers.BooleanField(
        error_messages={"required": "Debes aceptar los términos y condiciones."},
    )

    def validate_correo(self, valor):
        correo = services.normalizar_correo(valor)
        if correo is None:
            raise serializers.ValidationError(services.mensaje_correo(valor))
        return correo

    def validate_celular(self, valor):
        celular = services.normalizar_celular(valor)
        if celular is None:
            raise serializers.ValidationError(services.mensaje_celular(valor))
        return celular

    def validate_acepta_terminos(self, value):
        if not value:
            raise serializers.ValidationError("Debes aceptar los términos y condiciones.")
        return value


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


class AccionCampaniaSerializer(serializers.Serializer):
    motivo = serializers.CharField(required=False, allow_blank=True, max_length=250)
    cierre = serializers.DateField(required=False, allow_null=True)
    fecha_sorteo = serializers.DateField(required=False, allow_null=True)


class CompraSerializer(serializers.Serializer):
    """Compra que registra la caja. El monto se valida en `compras` (Decimal, Bs con hasta 2 decimales)."""

    codigo = serializers.CharField(max_length=20, error_messages={"blank": "Escanea la tarjeta del cliente."})
    comprobante = serializers.CharField(max_length=40, error_messages={
        "blank": "Escribe el número de factura o ticket.", "max_length": "El comprobante es demasiado largo."})
    monto = serializers.CharField(max_length=20, error_messages={"blank": "Escribe el monto del ticket."})
    clave = serializers.UUIDField(error_messages={"invalid": "Clave de la compra no válida."})
    # Foto del ticket: JPG o PNG, con los mismos topes de tamaño que toda imagen subida.
    foto = serializers.ImageField(
        required=False, allow_null=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"], message="La foto debe ser JPG o PNG."),
                    validar_imagen_subida],
        error_messages={"invalid_image": "La foto no es una imagen válida. Toma otra."},
    )


class CanjeSerializer(CompraSerializer):
    """Factura que valida recepción: además, el local que la emitió y su fecha (dentro de la campaña)."""

    negocio = serializers.IntegerField(error_messages={
        "required": "Elige el local que emitió la factura.", "null": "Elige el local que emitió la factura.",
        "invalid": "Elige el local que emitió la factura."})
    fecha_factura = serializers.DateField(error_messages={
        "required": "Escribe la fecha de la factura.", "null": "Escribe la fecha de la factura.",
        "invalid": "La fecha de la factura no es válida (usa AAAA-MM-DD)."})


_MSJ_NEGOCIO = "Elige el local que emitió la factura."
_MSJ_FECHA = "La fecha de la factura no es válida (usa AAAA-MM-DD)."


class FacturaClienteSerializer(serializers.Serializer):
    """Factura que el cliente adelanta desde su celular: foto obligatoria y los datos impresos en ella."""

    negocio = serializers.IntegerField(error_messages={"required": _MSJ_NEGOCIO, "invalid": _MSJ_NEGOCIO})
    comprobante = serializers.CharField(max_length=40, error_messages={
        "blank": "Escribe el número de la factura.", "required": "Escribe el número de la factura.",
        "max_length": "El número de factura es demasiado largo."})
    fecha_factura = serializers.DateField(error_messages={
        "required": "Escribe la fecha de la factura.", "invalid": _MSJ_FECHA})
    monto = serializers.CharField(max_length=20, error_messages={
        "blank": "Escribe el monto de la factura.", "required": "Escribe el monto de la factura."})
    foto = serializers.ImageField(
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"], message="La foto debe ser JPG o PNG."),
                    validar_imagen_subida],
        error_messages={"required": "Sube una foto de la factura.", "invalid_image": "La foto no es una imagen válida. Toma otra."},
    )


class AprobarFacturaSerializer(serializers.Serializer):
    """Recepción aprueba con la tarjeta del cliente delante; puede corregir los datos que no coinciden con el papel."""

    codigo = serializers.CharField(max_length=20, error_messages={"blank": "Escanea la tarjeta del cliente.",
                                                                   "required": "Escanea la tarjeta del cliente."})
    negocio = serializers.IntegerField(required=False, error_messages={"invalid": _MSJ_NEGOCIO})
    comprobante = serializers.CharField(max_length=40, required=False)
    fecha_factura = serializers.DateField(required=False, error_messages={"invalid": _MSJ_FECHA})
    monto = serializers.CharField(max_length=20, required=False)


class RechazarFacturaSerializer(serializers.Serializer):
    codigo = serializers.CharField(max_length=20, error_messages={"blank": "Escanea la tarjeta del cliente.",
                                                                   "required": "Escanea la tarjeta del cliente."})
    motivo = serializers.CharField(max_length=250, required=False, allow_blank=True)


class DevolucionSerializer(serializers.Serializer):
    motivo = serializers.CharField(max_length=250, required=False, allow_blank=True)


class RevocarSerializer(serializers.Serializer):
    motivo = serializers.CharField(
        min_length=3, max_length=200,
        error_messages={"blank": "Indica el motivo.", "required": "Indica el motivo.", "min_length": "Indica el motivo."},
    )
