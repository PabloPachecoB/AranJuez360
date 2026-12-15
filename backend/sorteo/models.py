import os
import uuid
from datetime import time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q

from paseo_erp.validadores import validar_imagen_subida

from .texto import correo_canonico, iniciales_apellidos
from .horarios import validar_franjas
from .identidad import validar_fecha_nacimiento


class Campania(models.Model):
    """Campaña del Sorteo Paseo. Sus reglas se fijan al lanzarla (para otra estrategia, otra campaña)."""

    class Estado(models.TextChoices):
        BORRADOR = "BORRADOR", "Borrador"
        ACTIVA = "ACTIVA", "Activa"
        PAUSADA = "PAUSADA", "Pausada"
        CERRADA = "CERRADA", "Cerrada"

    CAMPOS_BLOQUEADOS = ("bs_por_punto", "inicio", "cierre", "fecha_sorteo", "monto_minimo_compra", "prefijo_ticket",
                         "edad_minima")

    nombre = models.CharField(max_length=80, default="Sorteo Paseo")
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.BORRADOR, db_index=True)
    bs_por_punto = models.DecimalField(
        "Bs por punto", max_digits=10, decimal_places=2, default=200,
        help_text="Cada tanto en compras aprobadas equivale a 1 punto y 1 participación.",
    )
    inicio = models.DateField(null=True, blank=True)
    cierre = models.DateField(null=True, blank=True)
    fecha_sorteo = models.DateField(null=True, blank=True)
    horarios_validacion = models.JSONField(default=list, blank=True, validators=[validar_franjas])
    hora_cierre_validacion = models.TimeField(default=time(0, 0),
        help_text="Corte definitivo el día del sorteo, hora de Bolivia. Configurar desde el panel de campañas.")
    # Cada factura debe ser de al menos este monto para sumar (0 = sin mínimo). Las facturas se acumulan.
    monto_minimo_compra = models.DecimalField(
        "monto mínimo por factura", max_digits=10, decimal_places=2, default=0,
        help_text="Una factura menor a este monto no suma. 0 = sin mínimo.",
    )
    # Cada «Bs por punto» aprobados = 1 ticket numerado (p. ej. N-000001) que entra al sorteo final.
    prefijo_ticket = models.CharField("letra de los tickets", max_length=3, default="T")
    ultimo_ticket = models.PositiveIntegerField(default=0, editable=False)
    # Edad mínima para participar (la fijan las bases de cada sorteo). 0 = sin límite.
    edad_minima = models.PositiveSmallIntegerField(
        "edad mínima", default=18,
        help_text="Solo participa quien ya cumplió esta edad. 0 = sin límite de edad.",
    )
    # En el sorteo final, ¿una misma persona puede ganar más de un lugar? (lo dicen las bases del sorteo)
    ganadores_distintos = models.BooleanField(
        "un premio por persona", default=False,
        help_text="Si sale otro ticket de alguien que ya ganó, se vuelve a sortear.",
    )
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
            models.CheckConstraint(check=Q(monto_minimo_compra__gte=0), name="sorteo_monto_minimo_no_negativo"),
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
    cedula = models.CharField(max_length=24, blank=True, default="")
    # Número + complemento normalizados (identidad.clave_cedula): una sola tarjeta activa por persona.
    cedula_clave = models.CharField(max_length=24, blank=True, default="", db_index=True, editable=False)
    fecha_nacimiento = models.DateField(null=True, blank=True, validators=[validar_fecha_nacimiento])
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
        from .identidad import clave_cedula

        self.correo_canonico = correo_canonico(self.correo)
        self.cedula_clave = clave_cedula(self.cedula)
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
            if "cedula" in campos:
                extra.add("cedula_clave")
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


class PasesWalletQuerySet(models.QuerySet):
    def encolar(self, *, reiniciar_reintentos=False):
        """Marca cambios sin perder los que llegan mientras se publica un pase."""
        campos = {"estado_sync": "PENDIENTE", "version_cambios": models.F("version_cambios") + 1}
        if reiniciar_reintentos:
            campos.update(fallos_seguidos=0, proximo_intento=None)
        return self.exclude(estado_sync="SIN_EMITIR").update(**campos)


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
    # Cada cambio encolado incrementa esta versión; publicar una anterior no vacía la cola.
    version_cambios = models.PositiveBigIntegerField(default=0, editable=False)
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

    objects = PasesWalletQuerySet.as_manager()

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
        TICKETS_CSV = "TICKETS_CSV", "Lista oficial de tickets exportada"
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
    return f"{compra.empresa_id or 'recepcion'}/{uuid.uuid4().hex}.{extension}"


class CompraSorteo(models.Model):
    """Compra que un local verificó y aprobó para el sorteo. Suma solo en la campaña en la que se registró.

    El negocio la aprueba al registrarla (revisa el ticket delante del cliente). Una devolución no la borra:
    la marca DEVUELTA y deja de sumar, con quién y por qué. Montos siempre en Decimal.
    """

    class Estado(models.TextChoices):
        APROBADA = "APROBADA", "Aprobada"
        DEVUELTA = "DEVUELTA", "Devuelta"

    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.PROTECT, related_name="compras")
    campania = models.ForeignKey(Campania, on_delete=models.PROTECT, related_name="compras")
    # Vacía cuando la registró un validador del Paseo en recepción (no una caja de un local).
    empresa = models.ForeignKey(
        "empresas.Empresa", null=True, blank=True, on_delete=models.PROTECT, related_name="compras_sorteo",
    )
    # NIT de quien emitió la factura (viene en su QR de Impuestos). Con el número, identifica la factura en todo el
    # Paseo: la misma factura no suma dos veces, la suba quien la suba.
    nit_emisor = models.CharField(max_length=20, blank=True, default="")
    cuf = models.CharField("CUF de factura", max_length=128, blank=True, default="")
    # Código de tarjeta escaneado (opaco, sin datos de la persona): para el historial del local.
    codigo_tarjeta = models.CharField(max_length=12)
    # Número de factura o ticket en mayúsculas y sin espacios sobrantes: único dentro del local.
    comprobante = models.CharField(max_length=40)
    # Fecha impresa en la factura (recepción la exige: solo valen las de la campaña). Vacía en compras de caja viejas.
    fecha_factura = models.DateField(null=True, blank=True)
    monto = models.DecimalField(max_digits=10, decimal_places=2)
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
            models.UniqueConstraint(
                fields=["nit_emisor", "comprobante"], condition=Q(estado="APROBADA") & ~Q(nit_emisor=""),
                name="sorteo_factura_unica_por_nit",
                violation_error_message="Esa factura ya fue registrada.",
            ),
            models.CheckConstraint(check=Q(monto__gt=0), name="sorteo_compra_monto_positivo"),
            models.UniqueConstraint(fields=["cuf"], condition=Q(estado="APROBADA") & ~Q(cuf=""),
                                    name="sorteo_compra_cuf_unico"),
            models.CheckConstraint(condition=Q(cuf="") | Q(cuf__regex=r"^[0-9A-F]+$"),
                                   name="sorteo_compra_cuf_canonico"),
        ]
        indexes = [models.Index(fields=["cuenta", "campania", "estado"], name="sorteo_compra_saldo_idx")]

    def __str__(self):
        return f"{self.comprobante} · Bs {self.monto} · {self.estado}"

    @property
    def origen(self) -> str:
        """Dónde se validó, para el admin: el local o, si la validó recepción, «Recepción · NIT …»."""
        if self.empresa_id:
            return self.empresa.nombre
        return f"Recepción · NIT {self.nit_emisor}" if self.nit_emisor else "Recepción del Paseo"


class TicketSorteo(models.Model):
    """Participación numerada en el sorteo final: cada «Bs por punto» aprobados de una cuenta = 1 ticket.

    El número es correlativo dentro de la campaña (N-000001, N-000002...) y nunca se reutiliza. Si una
    devolución baja el total, los últimos tickets de esa cuenta quedan ANULADOS (no entran al sorteo).
    """

    class Estado(models.TextChoices):
        VALIDO = "VALIDO", "Válido"
        ANULADO = "ANULADO", "Anulado"

    campania = models.ForeignKey(Campania, on_delete=models.PROTECT, related_name="tickets")
    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.PROTECT, related_name="tickets")
    numero = models.PositiveIntegerField()
    estado = models.CharField(max_length=8, choices=Estado.choices, default=Estado.VALIDO, db_index=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    anulado_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["campania", "numero"]
        verbose_name = "ticket del sorteo"
        verbose_name_plural = "tickets del sorteo"
        constraints = [
            models.UniqueConstraint(fields=["campania", "numero"], name="sorteo_ticket_numero_unico"),
        ]
        indexes = [models.Index(fields=["cuenta", "campania", "estado"], name="sorteo_ticket_cuenta_idx")]

    @property
    def codigo(self) -> str:
        return f"{self.campania.prefijo_ticket}-{self.numero:06d}"

    def __str__(self):
        return f"{self.codigo} · {self.estado}"


def ruta_factura_enviada(envio, nombre):
    """Fotos que sube el cliente: carpeta aparte, nombre imposible de adivinar."""
    extension = nombre.rsplit(".", 1)[-1].lower() if "." in nombre else "jpg"
    return f"envios/{uuid.uuid4().hex}.{extension}"


class FacturaEnviada(models.Model):
    """Factura que el cliente sube desde su celular; recepción la revisa con la foto y la aprueba o rechaza.

    Aprobarla crea la CompraSorteo (con sus tickets) como si recepción la hubiera validado en el mostrador:
    mismas reglas (NIT + número únicos en el Paseo, monto mínimo, campaña en curso). Si el cliente la subió
    dentro de las fechas de la campaña, se puede aprobar aunque recepción la revise después del cierre.
    """

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Por revisar"
        APROBADA = "APROBADA", "Aprobada"
        RECHAZADA = "RECHAZADA", "Rechazada"

    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.CASCADE, related_name="facturas_enviadas")
    campania = models.ForeignKey(Campania, on_delete=models.PROTECT, related_name="facturas_enviadas")
    nit_emisor = models.CharField(max_length=20)
    cuf = models.CharField("CUF de factura", max_length=128, blank=True, default="")
    comprobante = models.CharField(max_length=40)
    fecha_factura = models.DateField()
    monto = models.DecimalField(max_digits=10, decimal_places=2)
    foto = models.ImageField(
        upload_to=ruta_factura_enviada, storage=almacen_comprobantes,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"]), validar_imagen_subida],
    )
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE, db_index=True)
    # La envía el celular del cliente: reintentar (corte de red, doble toque) no la sube dos veces.
    clave_idempotencia = models.UUIDField(unique=True)
    enviada_en = models.DateTimeField(auto_now_add=True)
    revisada_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    revisada_en = models.DateTimeField(null=True, blank=True)
    motivo_rechazo = models.CharField(max_length=250, blank=True)
    compra = models.OneToOneField(
        CompraSorteo, null=True, blank=True, on_delete=models.SET_NULL, related_name="envio",
    )

    class Meta:
        ordering = ["enviada_en", "pk"]
        verbose_name = "factura enviada por el cliente"
        verbose_name_plural = "facturas enviadas por clientes"
        constraints = [
            # La misma factura no espera dos veces en la bandeja (aunque la suban dos personas).
            models.UniqueConstraint(
                fields=["nit_emisor", "comprobante"], condition=Q(estado="PENDIENTE"),
                name="sorteo_envio_pendiente_unico",
                violation_error_message="Esa factura ya está esperando revisión.",
            ),
            models.CheckConstraint(check=Q(monto__gt=0), name="sorteo_envio_monto_positivo"),
            models.UniqueConstraint(fields=["cuf"], condition=Q(estado="PENDIENTE") & ~Q(cuf=""),
                                    name="sorteo_envio_cuf_unico"),
            models.CheckConstraint(condition=Q(cuf="") | Q(cuf__regex=r"^[0-9A-F]+$"),
                                   name="sorteo_envio_cuf_canonico"),
        ]
        indexes = [models.Index(fields=["estado", "enviada_en"], name="sorteo_envio_bandeja_idx")]

    def __str__(self):
        return f"{self.nit_emisor} · {self.comprobante} · {self.estado}"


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
        FACTURA_ENVIADA = "FACTURA_ENVIADA", "Factura enviada por el cliente"
        FACTURA_RECHAZADA = "FACTURA_RECHAZADA", "Factura enviada rechazada"
        HISTORIAL_DESCARGADO = "HISTORIAL_PDF", "Historial descargado en PDF"
        CUENTA_BLOQUEADA = "CUENTA_BLOQUEADA", "Cuenta bloqueada"
        CUENTA_DESBLOQUEADA = "CUENTA_DESBLOQUEADA", "Cuenta desbloqueada"
        CUENTA_BAJA = "CUENTA_BAJA", "Tarjeta dada de baja por el titular"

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


class TiendaPaseo(models.Model):
    """Tienda del Paseo que emite facturas: su NIT y, si se conoce, la sucursal del SIN que corresponde al Paseo.

    Recepción ve si una factura es de una de estas tiendas (el CUF trae NIT y sucursal). Es una ayuda para la
    revisión: quien decide es la persona de recepción.
    """

    nombre = models.CharField(max_length=120)
    nit = models.CharField("NIT", max_length=20, db_index=True)
    # Número de sucursal del SIN (0 = casa matriz). Vacío: cualquier sucursal de ese NIT cuenta como del Paseo.
    sucursal = models.PositiveIntegerField(null=True, blank=True)
    empresa = models.ForeignKey("empresas.Empresa", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="tiendas_sorteo")
    activa = models.BooleanField(default=True)
    creada_en = models.DateTimeField(auto_now_add=True)
    creada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["nombre", "sucursal"]
        verbose_name = "tienda del Paseo"
        verbose_name_plural = "tiendas del Paseo"
        constraints = [
            models.UniqueConstraint(fields=["nit", "sucursal"], name="sorteo_tienda_nit_sucursal_unica"),
        ]

    def __str__(self):
        return f"{self.nombre} (NIT {self.nit}" + (f", sucursal {self.sucursal})" if self.sucursal is not None else ")")


class PapelCargado(models.Model):
    """Lo que dice un ticket de papel del sorteo (llenado a mano), pasado por el Paseo desde la foto.

    Sirve para comparar con quien reclama ese número desde su tarjeta, y para confirmarlo solo cuando el
    correo o el celular escritos en el papel son los que esa persona verificó.
    """

    campania = models.ForeignKey(Campania, on_delete=models.PROTECT, related_name="papeles_cargados")
    numero = models.CharField(max_length=20)
    nombre = models.CharField(max_length=160, blank=True, default="")
    correo = models.CharField(max_length=254, blank=True, default="")
    celular = models.CharField(max_length=20, blank=True, default="")
    cargado_en = models.DateTimeField(auto_now=True)
    cargado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")

    class Meta:
        ordering = ["campania", "numero"]
        verbose_name = "ticket de papel cargado"
        verbose_name_plural = "tickets de papel cargados"
        constraints = [
            models.UniqueConstraint(fields=["campania", "numero"], name="sorteo_papel_cargado_unico"),
        ]

    def __str__(self):
        return f"Papel {self.numero}"


class TicketPapel(models.Model):
    """Un cliente dice que un ticket de papel es suyo (o pide ayuda porque no recuerda el número).

    Queda POR_CONFIRMAR hasta que el Paseo lo compara con el papel; se confirma solo si el papel cargado trae
    el correo o el celular que la cuenta verificó. Un número confirmado es de una sola cuenta por campaña.
    Es aparte de TicketSorteo (S-000001...): no cambia la numeración ni la revisión de integridad.
    """

    class Estado(models.TextChoices):
        POR_CONFIRMAR = "POR_CONFIRMAR", "Por confirmar"
        CONFIRMADO = "CONFIRMADO", "Confirmado"
        RECHAZADO = "RECHAZADO", "Rechazado"

    campania = models.ForeignKey(Campania, on_delete=models.PROTECT, related_name="tickets_papel")
    cuenta = models.ForeignKey(CuentaFidelizacion, on_delete=models.PROTECT, related_name="tickets_papel")
    # Vacío: el cliente no recuerda su número y dejó un mensaje; el Paseo lo completa al confirmar.
    numero = models.CharField(max_length=20, blank=True, default="")
    mensaje = models.CharField(max_length=500, blank=True, default="")
    estado = models.CharField(max_length=14, choices=Estado.choices, default=Estado.POR_CONFIRMAR, db_index=True)
    motivo = models.CharField(max_length=200, blank=True, default="")
    confirmado_solo = models.BooleanField(default=False, help_text="Coincidió con el correo o celular del papel.")
    creado_en = models.DateTimeField(auto_now_add=True)
    revisado_en = models.DateTimeField(null=True, blank=True)
    revisado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="+")

    class Meta:
        ordering = ["creado_en"]
        verbose_name = "ticket de papel"
        verbose_name_plural = "tickets de papel"
        constraints = [
            models.UniqueConstraint(fields=["campania", "numero"], condition=Q(estado="CONFIRMADO"),
                                    name="sorteo_papel_confirmado_unico",
                                    violation_error_message="Ese ticket de papel ya está confirmado a otra persona."),
        ]

    def __str__(self):
        return f"Papel {self.numero or '¿?'} · {self.estado}"
