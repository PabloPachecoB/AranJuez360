import os
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q

from paseo_erp.validadores import validar_imagen_subida

from .texto import correo_canonico, iniciales_apellidos


class Campania(models.Model):
    """Campaña del Sorteo Paseo. Sus reglas se fijan al lanzarla (para otra estrategia, otra campaña)."""

    class Estado(models.TextChoices):
        BORRADOR = "BORRADOR", "Borrador"
        ACTIVA = "ACTIVA", "Activa"
        PAUSADA = "PAUSADA", "Pausada"
        CERRADA = "CERRADA", "Cerrada"

    CAMPOS_BLOQUEADOS = ("bs_por_punto", "inicio", "cierre", "fecha_sorteo")

    nombre = models.CharField(max_length=80, default="Sorteo Paseo")
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.BORRADOR, db_index=True)
    bs_por_punto = models.DecimalField(
        "Bs por punto", max_digits=10, decimal_places=2, default=200,
        help_text="Cada tanto en compras aprobadas equivale a 1 punto y 1 participación.",
    )
    inicio = models.DateField(null=True, blank=True)
    cierre = models.DateField(null=True, blank=True)
    fecha_sorteo = models.DateField(null=True, blank=True)
    lanzada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    lanzada_en = models.DateTimeField(null=True, blank=True)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creada_en"]
        verbose_name = "campaña"
        constraints = [
            models.UniqueConstraint(
                fields=["estado"], condition=Q(estado="ACTIVA"), name="sorteo_una_campania_activa",
                violation_error_message="Ya hay otra campaña activa: páusala o ciérrala primero.",
            ),
            models.CheckConstraint(check=Q(bs_por_punto__gt=0), name="sorteo_bs_por_punto_positivo"),
        ]

    def __str__(self):
        return f"{self.nombre} ({self.get_estado_display()})"

    def _validar_reglas_bloqueadas(self):
        if not self.pk:
            return
        previa = Campania.objects.filter(pk=self.pk).first()
        if previa is None or previa.estado == self.Estado.BORRADOR:
            return
        cambiados = [c for c in self.CAMPOS_BLOQUEADOS if getattr(previa, c) != getattr(self, c)]
        if cambiados:
            raise ValidationError(
                "Las reglas de una campaña lanzada no se pueden cambiar (%s). Crea una campaña nueva."
                % ", ".join(cambiados)
            )

    def _validar_fechas(self):
        """El orden natural: inicio ≤ cierre ≤ sorteo (las que estén definidas)."""
        errores = {}
        if self.inicio and self.cierre and self.cierre < self.inicio:
            errores["cierre"] = "El cierre no puede ser anterior al inicio."
        limite = self.cierre or self.inicio
        if self.fecha_sorteo and limite and self.fecha_sorteo < limite:
            errores["fecha_sorteo"] = "El sorteo no puede ser anterior al %s de la campaña." % (
                "cierre" if self.cierre else "inicio"
            )
        if errores:
            raise ValidationError(errores)

    def clean(self):
        super().clean()
        self._validar_reglas_bloqueadas()
        self._validar_fechas()

    def save(self, *args, **kwargs):
        self._validar_reglas_bloqueadas()
        super().save(*args, **kwargs)


class CuentaFidelizacion(models.Model):
    """Cuenta del cliente en el sorteo. Es independiente de `Usuario`: la tarjeta se usa antes que la app."""

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente de verificar"
        ACTIVA = "ACTIVA", "Activa"
        BLOQUEADA = "BLOQUEADA", "Bloqueada"
        # El titular la dio de baja: datos de contacto borrados, QR y pase anulados; sus compras quedan sin
        # datos personales para la auditoría del sorteo. No se reactiva (puede registrarse de nuevo).
        BAJA = "BAJA", "Dada de baja por el titular"

    referencia = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    nombres = models.CharField(max_length=80)
    apellidos = models.CharField(max_length=80)
    correo = models.EmailField()
    # Correo sin «+etiqueta» (y sin puntos en Gmail): solo para señalar tarjetas repetidas con alias.
    correo_canonico = models.CharField(max_length=254, blank=True, db_index=True, editable=False)
    correo_verificado_en = models.DateTimeField(null=True, blank=True)
    # Bolivia: 8 dígitos sin prefijo. Otro país: «+» y los dígitos con su prefijo (E.164, hasta 15 dígitos).
    celular = models.CharField(
        max_length=16, help_text="Bolivia: 8 dígitos, sin +591. Otro país: con su prefijo, por ejemplo +5491123456789.",
    )
    celular_verificado_en = models.DateTimeField(null=True, blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True)
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="cuenta_fidelizacion", help_text="Vínculo opcional con la cuenta de la app.",
    )
    acepto_terminos_en = models.DateTimeField(null=True, blank=True)
    # Sube al recuperar la cuenta: cierra las sesiones anteriores.
    version_sesion = models.PositiveIntegerField(default=1)
    creada_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creada_en"]
        verbose_name = "cuenta de fidelización"
        verbose_name_plural = "cuentas de fidelización"
        constraints = [
            # Solo un contacto VERIFICADO identifica a una persona; uno sin verificar no bloquea a nadie.
            models.UniqueConstraint(
                fields=["correo"], condition=Q(correo_verificado_en__isnull=False),
                name="sorteo_correo_verificado_unico",
                violation_error_message="Ese correo ya está verificado en otra tarjeta.",
            ),
            models.UniqueConstraint(
                fields=["celular"], condition=Q(celular_verificado_en__isnull=False),
                name="sorteo_celular_verificado_unico",
                violation_error_message="Ese celular ya está verificado en otra tarjeta.",
            ),
        ]

    def __str__(self):
        return f"{self.nombres} {self.apellidos}"

    def save(self, *args, **kwargs):
        """Mantiene el correo canónico y quita la verificación de un contacto cuando este cambia.

        «Verificado» significa que la persona demostró que ese correo o celular es suyo. Si alguien lo edita (p. ej.
        desde el admin), el contacto nuevo no está comprobado: de seguir marcado, su dueño real recibiría códigos
        que abren esta tarjeta. Los contactos que perdieron la verificación quedan en `contactos_desverificados`.
        """
        self.correo_canonico = correo_canonico(self.correo)
        self.contactos_desverificados = []
        campos = kwargs.get("update_fields")
        extra = set()
        if self.pk and (campos is None or {"correo", "celular"} & set(campos)):
            previo = type(self).objects.filter(pk=self.pk).values("correo", "celular").first()
            for campo in ("correo", "celular"):
                marca = f"{campo}_verificado_en"
                if previo and previo[campo] != getattr(self, campo) and getattr(self, marca) is not None:
                    setattr(self, marca, None)
                    extra.add(marca)
                    self.contactos_desverificados.append(campo)
        if campos is not None:
            if "correo" in campos:
                extra.add("correo_canonico")
            kwargs["update_fields"] = {*campos, *extra}
        super().save(*args, **kwargs)

    @property
    def nombre_completo(self):
        return f"{self.nombres} {self.apellidos}".strip()

    @property
    def primer_nombre(self):
        return (self.nombres or "").strip().split(" ")[0]

    @property
    def nombre_reducido(self):
        """Primer nombre e iniciales de los apellidos, para mostrar a caja: «María G. P.»."""
        return f"{self.primer_nombre} {iniciales_apellidos(self.apellidos)}".strip()


class CodigoTarjeta(models.Model):
    """Código opaco y revocable del QR de la tarjeta. No contiene ningún dato de la persona."""

    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.CASCADE, related_name="codigos")
    codigo = models.CharField(max_length=12, unique=True)
    activo = models.BooleanField(default=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    revocado_en = models.DateTimeField(null=True, blank=True)
    revocado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    motivo = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-creado_en"]
        constraints = [
            models.UniqueConstraint(
                fields=["cuenta"], condition=Q(activo=True), name="sorteo_un_codigo_activo_por_cuenta",
            ),
        ]

    def __str__(self):
        return f"{self.codigo} ({'activo' if self.activo else 'revocado'})"


class PaseWallet(models.Model):
    """Estado del pase de una cuenta en Google o Apple Wallet. El `pase_id` no cambia al revocar el código."""

    class Plataforma(models.TextChoices):
        GOOGLE = "GOOGLE", "Google Wallet"
        APPLE = "APPLE", "Apple Wallet"

    class Sync(models.TextChoices):
        SIN_EMITIR = "SIN_EMITIR", "Sin emitir"
        PENDIENTE = "PENDIENTE", "Pendiente de actualizar"
        SINCRONIZADO = "SINCRONIZADO", "Sincronizado"
        ERROR = "ERROR", "Con error"

    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.CASCADE, related_name="pases")
    plataforma = models.CharField(max_length=10, choices=Plataforma.choices)
    pase_id = models.CharField(max_length=40, unique=True)
    estado_sync = models.CharField(max_length=12, choices=Sync.choices, default=Sync.SIN_EMITIR)
    sincronizado_en = models.DateTimeField(null=True, blank=True)
    intentos = models.PositiveIntegerField(default=0)
    ultimo_error = models.CharField(max_length=300, blank=True)
    # Fallos pasajeros de Google seguidos (429, 5xx, red): el pase sigue en la cola y espera más cada vez
    # (`proximo_intento`). Vuelven a 0 al publicarse bien. Pasado el tope, queda en ERROR.
    fallos_seguidos = models.PositiveSmallIntegerField(default=0)
    proximo_intento = models.DateTimeField(null=True, blank=True)
    # Cuándo cambió por última vez lo que muestra el pase (Apple lo usa para saber qué pases bajar de nuevo).
    actualizado_en = models.DateTimeField(null=True, blank=True)
    # Google: puntos de la última publicación (si suben, el teléfono avisa) y cuándo se mandaron los últimos
    # avisos con sonido. Google acepta como mucho 3 por pase cada 24 h; pasado eso, la actualización va en silencio.
    puntos_publicados = models.PositiveIntegerField(null=True, blank=True)
    avisos_google = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["cuenta", "plataforma"], name="sorteo_un_pase_por_plataforma"),
        ]
        # El trabajador busca los PENDIENTE y el panel filtra por estado: sin índice, con millones de pases cada
        # búsqueda recorrería la tabla entera.
        indexes = [
            models.Index(fields=["estado_sync", "plataforma"], name="sorteo_pase_estado_idx"),
            # La cola del trabajador: PENDIENTE cuyo próximo intento ya llegó.
            models.Index(fields=["estado_sync", "proximo_intento"], name="sorteo_pase_cola_idx"),
        ]

    def __str__(self):
        return f"{self.get_plataforma_display()} · {self.pase_id} · {self.estado_sync}"


class DispositivoApple(models.Model):
    """iPhone/Apple Watch que registró un pase para recibir avisos de actualización (servicio de PassKit)."""

    identificador = models.CharField(max_length=128, unique=True)  # deviceLibraryIdentifier
    push_token = models.CharField(max_length=200)
    creado_en = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Dispositivo {self.identificador[:8]}…"


class RegistroPaseApple(models.Model):
    """Qué pases de Apple tiene cada dispositivo (uno puede tener el pase en el iPhone y en el reloj)."""

    dispositivo = models.ForeignKey(DispositivoApple, on_delete=models.CASCADE, related_name="registros")
    pase = models.ForeignKey(PaseWallet, on_delete=models.CASCADE, related_name="registros_apple")
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["dispositivo", "pase"], name="sorteo_registro_apple_unico"),
        ]


class DesafioContacto(models.Model):
    """Código de 6 dígitos enviado a un contacto para verificarlo o recuperar la cuenta."""

    class Canal(models.TextChoices):
        CORREO = "CORREO", "Correo"
        CELULAR = "CELULAR", "Celular"

    class Proposito(models.TextChoices):
        REGISTRO = "REGISTRO", "Verificar contacto al registrarse"
        RECUPERAR = "RECUPERAR", "Recuperar la cuenta"

    desafio = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # Vacío cuando se pide recuperar un contacto que no existe: la respuesta no debe delatarlo.
    cuenta = models.ForeignKey(
        CuentaFidelizacion, null=True, blank=True, on_delete=models.CASCADE, related_name="desafios",
    )
    canal = models.CharField(max_length=8, choices=Canal.choices)
    destino = models.CharField(max_length=254, db_index=True)
    proposito = models.CharField(max_length=10, choices=Proposito.choices)
    codigo_hash = models.CharField(max_length=64)
    expira_en = models.DateTimeField()
    intentos = models.PositiveSmallIntegerField(default=0)
    usado = models.BooleanField(default=False)
    # Solo se llena cuando el código se acertó: un desafío agotado o vencido todavía permite pedir otro código.
    verificado_en = models.DateTimeField(null=True, blank=True)
    # Huella de la IP que lo pidió (no la dirección): topa los envíos por IP para un mismo contacto.
    ip_hash = models.CharField(max_length=64, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]

    def __str__(self):
        return f"{self.canal} {self.destino} ({self.proposito})"


class EventoCampania(models.Model):
    """Quién hizo qué con una campaña y por qué (crear, lanzar, pausar, extender, cerrar…). Se conserva siempre."""

    class Tipo(models.TextChoices):
        CREADA = "CREADA", "Creada como borrador"
        EDITADA = "EDITADA", "Editada"
        LANZADA = "LANZADA", "Lanzada"
        PAUSADA = "PAUSADA", "Puesta en pausa"
        REANUDADA = "REANUDADA", "Reanudada"
        EXTENDIDA = "EXTENDIDA", "Fechas extendidas"
        CERRADA = "CERRADA", "Cerrada"
        CERRADA_AUTO = "CERRADA_AUTO", "Cerrada automáticamente al vencer"
        RANKING_CSV = "RANKING_CSV", "Ranking exportado a CSV"
        COMPRAS_CSV = "COMPRAS_CSV", "Compras exportadas a CSV"
        REGLA_CAMBIADA = "REGLA_CAMBIADA", "Bs por ticket cambiados (con recálculo)"

    campania = models.ForeignKey(Campania, on_delete=models.CASCADE, related_name="eventos")
    tipo = models.CharField(max_length=15, choices=Tipo.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    detalle = models.CharField(max_length=300, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en", "-pk"]
        verbose_name = "evento de campaña"
        verbose_name_plural = "eventos de campaña"

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.campania_id}"


@deconstructible
class AlmacenComprobantes(FileSystemStorage):
    """Carpeta privada (no se sirve en /media): las fotos solo salen por la API, con permiso.

    Lee la carpeta en cada uso (no al arrancar), para que cada entorno y cada prueba usen la suya.
    """

    @property
    def base_location(self):
        return settings.SORTEO_COMPROBANTES_DIR

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    @property
    def base_url(self):
        return None


def almacen_comprobantes():
    return AlmacenComprobantes()


def ruta_comprobante(compra, nombre):
    """Nombre imposible de adivinar; la extensión ya viene validada (jpg/png)."""
    extension = nombre.rsplit(".", 1)[-1].lower() if "." in nombre else "jpg"
    return f"{compra.empresa_id}/{uuid.uuid4().hex}.{extension}"


class CompraSorteo(models.Model):
    """Factura que recepción del Paseo validó y aprobó para el sorteo. Suma solo en la campaña en la que se registró.

    Recepción la aprueba al registrarla (revisa la factura delante del cliente) y elige el local que la emitió.
    Antes la registraba la caja de cada local (`SORTEO_REGISTRO_EN_CAJA`). Una devolución no la borra:
    la marca DEVUELTA y deja de sumar, con quién y por qué. Montos siempre en Decimal.
    """

    class Estado(models.TextChoices):
        APROBADA = "APROBADA", "Aprobada"
        DEVUELTA = "DEVUELTA", "Devuelta"

    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.PROTECT, related_name="compras")
    campania = models.ForeignKey(Campania, on_delete=models.PROTECT, related_name="compras")
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, related_name="compras_sorteo")
    # Código de tarjeta escaneado (opaco, sin datos de la persona): para el historial del local.
    codigo_tarjeta = models.CharField(max_length=12)
    # Número de factura o ticket en mayúsculas y sin espacios sobrantes: único dentro del local.
    comprobante = models.CharField(max_length=40)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    # Fecha impresa en la factura: recepción la anota y debe caer dentro de la campaña. Vacía en las compras
    # que registraban las cajas antes del canje en recepción.
    fecha_factura = models.DateField(null=True, blank=True)
    foto = models.ImageField(
        upload_to=ruta_comprobante, storage=almacen_comprobantes, blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"]), validar_imagen_subida],
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.APROBADA, db_index=True)
    # La envía la caja: reintentar la misma compra (doble clic, corte de red) no la registra dos veces.
    clave_idempotencia = models.UUIDField(unique=True)
    aprobada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+",
    )
    aprobada_en = models.DateTimeField(auto_now_add=True)
    devuelta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    devuelta_en = models.DateTimeField(null=True, blank=True)
    motivo_devolucion = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-aprobada_en", "-pk"]
        verbose_name = "compra del sorteo"
        verbose_name_plural = "compras del sorteo"
        constraints = [
            # Solo entre compras APROBADAS: si la caja devolvió un ticket (p. ej. por un monto mal escrito),
            # puede volver a registrarlo bien. Dos aprobadas con el mismo ticket en un local, nunca.
            models.UniqueConstraint(
                fields=["empresa", "comprobante"], condition=Q(estado="APROBADA"),
                name="sorteo_comprobante_unico_por_local",
                violation_error_message="Ese comprobante ya fue registrado en este local.",
            ),
            models.CheckConstraint(check=Q(monto__gt=0), name="sorteo_compra_monto_positivo"),
        ]
        indexes = [models.Index(fields=["cuenta", "campania", "estado"], name="sorteo_compra_saldo_idx")]

    def __str__(self):
        return f"{self.comprobante} · Bs {self.monto} · {self.estado}"


def ruta_factura_cliente(factura, nombre):
    """Como `ruta_comprobante`, en una carpeta aparte: la sube el cliente, todavía sin validar."""
    extension = nombre.rsplit(".", 1)[-1].lower() if "." in nombre else "jpg"
    return f"clientes/{uuid.uuid4().hex}.{extension}"


class FacturaCliente(models.Model):
    """Factura que el cliente adelanta desde su celular (foto y datos) para canjearla en recepción.

    No suma nada por sí sola: el cliente va a recepción con la factura en papel, recepción escanea su tarjeta,
    compara la foto y los datos con el papel, los corrige si hace falta y la aprueba (crea la `CompraSorteo`) o la
    rechaza con un motivo. La foto vive en la carpeta privada de comprobantes y solo la ve recepción o el admin.
    """

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente de validar en recepción"
        APROBADA = "APROBADA", "Aprobada"
        RECHAZADA = "RECHAZADA", "Rechazada"
        RETIRADA = "RETIRADA", "Retirada por el cliente"

    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.CASCADE, related_name="facturas_enviadas")
    campania = models.ForeignKey(Campania, on_delete=models.PROTECT, related_name="facturas_enviadas")
    empresa = models.ForeignKey("empresas.Empresa", on_delete=models.PROTECT, related_name="facturas_enviadas")
    comprobante = models.CharField(max_length=40)
    fecha_factura = models.DateField()
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    foto = models.ImageField(
        upload_to=ruta_factura_cliente, storage=almacen_comprobantes, blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"]), validar_imagen_subida],
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True)
    enviada_en = models.DateTimeField(auto_now_add=True)
    resuelta_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    resuelta_en = models.DateTimeField(null=True, blank=True)
    motivo_rechazo = models.CharField(max_length=250, blank=True)
    compra = models.OneToOneField(
        CompraSorteo, null=True, blank=True, on_delete=models.SET_NULL, related_name="factura_cliente",
    )

    class Meta:
        ordering = ["enviada_en", "pk"]
        verbose_name = "factura enviada por el cliente"
        verbose_name_plural = "facturas enviadas por clientes"
        constraints = [
            # El mismo cliente no adelanta dos veces la misma factura (sí otro cliente: recepción lo ve marcado).
            models.UniqueConstraint(
                fields=["cuenta", "empresa", "comprobante"], condition=Q(estado="PENDIENTE"),
                name="sorteo_factura_cliente_pendiente_unica",
                violation_error_message="Ya enviaste esa factura: está esperando en recepción.",
            ),
            models.CheckConstraint(check=Q(monto__gt=0), name="sorteo_factura_cliente_monto_positivo"),
        ]
        indexes = [models.Index(fields=["estado", "cuenta"], name="sorteo_factura_cliente_idx")]

    def __str__(self):
        return f"{self.comprobante} · Bs {self.monto} · {self.estado}"


class EventoAuditoria(models.Model):
    class Tipo(models.TextChoices):
        REGISTRO = "REGISTRO", "Registro"
        VERIFICACION = "VERIFICACION", "Contacto verificado"
        RECUPERACION = "RECUPERACION", "Cuenta recuperada"
        CODIGO_EMITIDO = "CODIGO_EMITIDO", "Código de tarjeta emitido"
        CODIGO_REVOCADO = "CODIGO_REVOCADO", "Código de tarjeta revocado"
        WALLET_PUBLICADO = "WALLET_PUBLICADO", "Pase publicado en Wallet"
        WALLET_ERROR = "WALLET_ERROR", "Error al publicar el pase"
        RESOLUCION = "RESOLUCION", "Tarjeta consultada en caja"
        SESION_CERRADA = "SESION_CERRADA", "Sesión cerrada por el titular"
        ENVIOS_DESBLOQUEADOS = "ENVIOS_DESBLOQUEADOS", "Envíos de código desbloqueados"
        COMPRA_APROBADA = "COMPRA_APROBADA", "Compra aprobada"
        COMPRA_DEVUELTA = "COMPRA_DEVUELTA", "Compra devuelta"
        DATOS_CORREGIDOS = "DATOS_CORREGIDOS", "Datos del cliente corregidos"
        HISTORIAL_DESCARGADO = "HISTORIAL_PDF", "Historial descargado en PDF"
        CUENTA_BLOQUEADA = "CUENTA_BLOQUEADA", "Cuenta bloqueada"
        CUENTA_DESBLOQUEADA = "CUENTA_DESBLOQUEADA", "Cuenta desbloqueada"
        CUENTA_BAJA = "CUENTA_BAJA", "Tarjeta dada de baja por el titular"
        FACTURA_ENVIADA = "FACTURA_ENVIADA", "Factura enviada desde el celular"
        FACTURA_RECHAZADA = "FACTURA_RECHAZADA", "Factura rechazada en recepción"

    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.CASCADE, related_name="eventos")
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    detalle = models.CharField(max_length=300, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-creado_en"]

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.cuenta_id}"


class MensajeClientes(models.Model):
    """Mensaje del Paseo a todas las tarjetas con Wallet («Faltan 3 días para el sorteo»).

    Lo envía el trabajador de Wallet por tandas (nunca la petición del admin): `ultimo_pase_id` es hasta dónde
    llegó, así puede seguir tras una pausa o un reinicio sin repetir a nadie.
    """

    class Estado(models.TextChoices):
        EN_COLA = "EN_COLA", "En cola"
        ENVIANDO = "ENVIANDO", "Enviando"
        TERMINADO = "TERMINADO", "Enviado"

    titulo = models.CharField(max_length=40)
    texto = models.CharField(max_length=300)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.EN_COLA, db_index=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL,
                                   related_name="mensajes_wallet")
    creado_en = models.DateTimeField(auto_now_add=True)
    terminado_en = models.DateTimeField(null=True, blank=True)
    # Pases de Google a los que hay que llegar (al crearlo) y cómo va el envío.
    total = models.PositiveIntegerField(default=0)
    enviados = models.PositiveIntegerField(default=0)
    con_aviso = models.PositiveIntegerField(default=0)  # sonó en el teléfono (el resto: tope de Google)
    errores = models.PositiveIntegerField(default=0)
    ultimo_pase_id = models.PositiveBigIntegerField(default=0)

    class Meta:
        ordering = ["-creado_en"]
        verbose_name = "mensaje a los clientes"
        verbose_name_plural = "mensajes a los clientes"

    def __str__(self):
        return f"{self.titulo} ({self.get_estado_display()})"
