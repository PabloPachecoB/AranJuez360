"""Validación de imágenes subidas por los usuarios.

Las subidas de imágenes (logos, fotos de producto, ofertas, posters, recompensas) las procesa
Pillow al guardarlas. Para reducir la superficie de ataque (CVE de Pillow ante imágenes
manipuladas) y evitar imágenes gigantes que agoten memoria ("decompression bomb"), se limita el
tamaño del archivo y las dimensiones. Los límites se pueden ajustar por entorno.
"""

from django.conf import settings
from django.core.exceptions import ValidationError

# Límites por defecto (ajustables por settings/env).
MAX_BYTES = getattr(settings, "IMAGEN_MAX_BYTES", 5 * 1024 * 1024)        # 5 MB
MAX_ANCHO = getattr(settings, "IMAGEN_MAX_ANCHO", 6000)                    # px
MAX_ALTO = getattr(settings, "IMAGEN_MAX_ALTO", 6000)                     # px


def validar_imagen_subida(archivo):
    """Rechaza imágenes demasiado pesadas o con dimensiones desmesuradas."""
    tamano = getattr(archivo, "size", None)
    if tamano is not None and tamano > MAX_BYTES:
        mb = MAX_BYTES / (1024 * 1024)
        raise ValidationError("La imagen supera el máximo de %(mb).0f MB." % {"mb": mb})

    # Django ya validó que es una imagen (ImageField); aquí solo miramos las dimensiones.
    # Archivo ya guardado: width/height. Recién subido por un formulario o DRF: `image` (Pillow).
    ancho = getattr(archivo, "width", None)
    alto = getattr(archivo, "height", None)
    imagen = getattr(archivo, "image", None)
    if not (ancho and alto) and imagen is not None:
        ancho, alto = imagen.size
    if ancho and alto and (ancho > MAX_ANCHO or alto > MAX_ALTO):
        raise ValidationError(
            "La imagen es demasiado grande (máximo %(w)d×%(h)d px)." % {"w": MAX_ANCHO, "h": MAX_ALTO}
        )
