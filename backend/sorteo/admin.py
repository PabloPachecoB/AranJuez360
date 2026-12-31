from django import forms
from django.contrib import admin, messages
from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from rest_framework.exceptions import ValidationError

from . import campanias, pase, services
from .errores import SorteoError
from .models import (
    Campania,
    CodigoTarjeta,
    CompraSorteo,
    CuentaFidelizacion,
    EventoAuditoria,
    EventoCampania,
    PaseWallet,
    TicketFisico,
    TiendaPaseo,
)
from .texto import limpiar_nombre
from .identidad import normalizar_cedula


class EventoCampaniaInline(admin.TabularInline):
    model = EventoCampania
    extra = 0
    can_delete = False
    readonly_fields = ("tipo", "actor", "detalle", "creado_en")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Campania)
class CampaniaAdmin(admin.ModelAdmin):
    """Admin técnico. El personal usa el panel web (Fidelización › Campañas); ambos pasan por `campanias.py`."""

    list_display = ("nombre", "estado", "bs_por_punto", "inicio", "cierre", "fecha_sorteo", "lanzada_en")
    list_filter = ("estado",)
    readonly_fields = ("estado", "lanzada_por", "lanzada_en", "horarios_validacion", "hora_cierre_validacion")
    inlines = [EventoCampaniaInline]
    actions = ["lanzar", "pausar", "reanudar", "cerrar"]
    MOTIVO = "Desde el admin técnico de Django"

    def get_inline_instances(self, request, obj=None):
        return super().get_inline_instances(request, obj) if obj else []  # una campaña nueva no tiene historial

    def _aplicar(self, request, queryset, accion, mensaje):
        hechas = 0
        for pk in queryset.values_list("pk", flat=True):
            try:
                accion(pk)
                hechas += 1
            except (SorteoError, ValidationError) as exc:
                self.message_user(request, getattr(exc, "mensaje", None) or str(exc.detail), messages.ERROR)
        if hechas:
            self.message_user(
                request,
                f"{mensaje} {campanias.pases_emitidos()} pase(s) de Wallet se actualizarán en los próximos minutos.",
                messages.SUCCESS,
            )

    @admin.action(description="Lanzar campaña (las reglas quedan fijas)")
    def lanzar(self, request, queryset):
        self._aplicar(request, queryset, lambda pk: campanias.lanzar(pk, request.user), "Campaña lanzada.")

    @admin.action(description="Pausar (deja de registrar compras nuevas)")
    def pausar(self, request, queryset):
        self._aplicar(request, queryset.filter(estado=Campania.Estado.ACTIVA),
                      lambda pk: campanias.pausar(pk, request.user, self.MOTIVO), "Campaña en pausa.")

    @admin.action(description="Reanudar una campaña en pausa")
    def reanudar(self, request, queryset):
        self._aplicar(request, queryset.filter(estado=Campania.Estado.PAUSADA),
                      lambda pk: campanias.reanudar(pk, request.user), "Campaña reanudada.")

    @admin.action(description="Cerrar campaña")
    def cerrar(self, request, queryset):
        self._aplicar(request, queryset.exclude(estado__in=[Campania.Estado.CERRADA, Campania.Estado.BORRADOR]),
                      lambda pk: campanias.cerrar(pk, request.user, self.MOTIVO), "Campaña cerrada.")


class CodigoInline(admin.TabularInline):
    model = CodigoTarjeta
    extra = 0
    can_delete = False
    readonly_fields = ("codigo", "activo", "creado_en", "revocado_en", "revocado_por", "motivo")

    def has_add_permission(self, request, obj=None):
        return False


def _a_la_cola(cuenta) -> None:
    """Marca sus pases para que sincronizar_pases --continuo los publique (regla 6: nada de Google en la petición)."""
    cuenta.pases.encolar()


class CuentaForm(forms.ModelForm):
    """Las mismas reglas del registro público: el admin no puede guardar datos que la página rechazaría."""

    class Meta:
        model = CuentaFidelizacion
        fields = "__all__"

    def _nombre(self, campo):
        try:
            return limpiar_nombre(self.cleaned_data[campo])
        except ValueError as exc:
            raise forms.ValidationError(str(exc)) from exc

    def clean_nombres(self):
        return self._nombre("nombres")

    def clean_apellidos(self):
        return self._nombre("apellidos")

    def clean_cedula(self):
        valor = self.cleaned_data.get("cedula", "")
        return normalizar_cedula(valor) if valor else ""

    def clean_correo(self):
        valor = self.cleaned_data["correo"]
        correo = services.normalizar_correo(valor)
        if correo is None:
            raise forms.ValidationError(services.mensaje_correo(valor))
        return correo

    def clean_celular(self):
        valor = self.cleaned_data["celular"]
        celular = services.normalizar_celular(valor)
        if celular is None:
            raise forms.ValidationError(services.mensaje_celular(valor))
        return celular

    def clean(self):
        datos = super().clean()
        cuenta = self.instance
        if datos.get("estado") == CuentaFidelizacion.Estado.PENDIENTE and cuenta.pk and (
            cuenta.correo_verificado_en or cuenta.celular_verificado_en
        ):
            self.add_error("estado", "Una cuenta con un contacto verificado no puede volver a «pendiente»: bloquéala si hace falta.")
        return datos


@admin.register(CuentaFidelizacion)
class CuentaAdmin(admin.ModelAdmin):
    """Corregir los datos personales de un cliente es solo del responsable técnico (superusuario), no del
    personal del Paseo: es la identidad de quien puede ganar el sorteo. Cada corrección queda auditada."""

    form = CuentaForm
    DATOS_PERSONALES = ("nombres", "apellidos", "correo", "celular", "cedula", "fecha_nacimiento")
    list_display = ("nombres", "apellidos", "correo", "celular", "estado", "duplicados", "creada_en")
    list_filter = ("estado",)
    search_fields = ("nombres", "apellidos", "correo", "celular", "codigos__codigo")
    readonly_fields = ("referencia", "correo_verificado_en", "celular_verificado_en", "version_sesion", "creada_en")
    inlines = [CodigoInline]
    actions = ["revocar_codigo", "desbloquear_envios"]

    def get_readonly_fields(self, request, obj=None):
        campos = super().get_readonly_fields(request, obj)
        if obj is not None and not request.user.is_superuser:
            return (*campos, *self.DATOS_PERSONALES)
        return campos

    def get_queryset(self, request):
        # «Posibles duplicados» en una sola consulta (antes, una por fila del listado).
        otras = (
            CuentaFidelizacion.objects.filter(Q(correo_canonico=OuterRef("correo_canonico")) | Q(celular=OuterRef("celular")))
            .exclude(pk=OuterRef("pk")).order_by().values(uno=Value(1)).annotate(n=Count("pk")).values("n")
        )
        return super().get_queryset(request).annotate(_duplicados=Coalesce(Subquery(otras), 0))

    @admin.display(description="Posibles duplicados", ordering="_duplicados")
    def duplicados(self, obj):
        """Otras cuentas con el mismo correo (o un alias) o el mismo celular: revisar antes de entregar un premio."""
        return f"⚠ {obj._duplicados}" if obj._duplicados else "—"

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        corregidos = [c for c in self.DATOS_PERSONALES if change and c in form.changed_data]
        if corregidos:
            # Solo qué campos cambiaron (no los valores): la auditoría no guarda datos personales de más.
            EventoAuditoria.objects.create(cuenta=obj, tipo=EventoAuditoria.Tipo.DATOS_CORREGIDOS, actor=request.user,
                                           detalle=f"Corrigió: {', '.join(corregidos)} (admin técnico)")
        if "nombres" in corregidos and "estado" not in form.changed_data and obj.pases.exists():
            # El pase muestra el primer nombre: lo vuelve a publicar el trabajador sincronizar_pases.
            _a_la_cola(obj)
            self.message_user(request, f"El pase de Wallet de {obj} se actualizará con el nombre corregido.", messages.INFO)
        if change and "estado" in form.changed_data and obj.pases.exists():
            # Bloquear o desbloquear cambia el estado del pase (INACTIVE / ACTIVE). Es una sola cuenta y, si es
            # fraude, el pase debe apagarse ya: se publica al confirmar el guardado (con el tope de 12 s de
            # publicar_google); si Google falla, el pase queda en ERROR/PENDIENTE y el trabajador lo reintenta.
            _a_la_cola(obj)
            transaction.on_commit(lambda: pase.resincronizar_si_existe(obj))
            bloqueada = obj.estado == CuentaFidelizacion.Estado.BLOQUEADA
            self.message_user(
                request,
                f"Se actualizará el pase de Wallet de {obj}: quedará {'INACTIVO' if bloqueada else 'ACTIVO'} en su teléfono.",
                messages.INFO,
            )
        quitados = getattr(obj, "contactos_desverificados", [])
        if quitados:
            self.message_user(
                request,
                f"Cambiaste el {' y el '.join(quitados)} de {obj}: quedó SIN verificar, porque nadie comprobó que el "
                "contacto nuevo sea de esta persona. No sirve para recuperar la tarjeta hasta que se verifique.",
                messages.WARNING,
            )

    @admin.action(description="Desbloquear los envíos de código (si alguien pidió códigos a su nombre)")
    def desbloquear_envios(self, request, queryset):
        for cuenta in queryset:
            n = services.desbloquear_envios(cuenta, request.user)
            self.message_user(request, f"{cuenta}: se borraron {n} códigos pedidos; ya puede pedir uno nuevo.", messages.SUCCESS)

    @admin.action(description="Revocar el código de la tarjeta y emitir uno nuevo")
    def revocar_codigo(self, request, queryset):
        for cuenta in queryset:
            nuevo = services.revocar_codigo(cuenta.pk, request.user, "Revocado desde el admin")
            _a_la_cola(cuenta)  # el QR cambió: el trabajador vuelve a publicar el pase (nunca en la petición)
            self.message_user(request, f"{cuenta}: nuevo código {nuevo.codigo}", messages.SUCCESS)


@admin.register(PaseWallet)
class PaseWalletAdmin(admin.ModelAdmin):
    list_display = ("pase_id", "cuenta", "plataforma", "estado_sync", "sincronizado_en", "intentos")
    list_filter = ("plataforma", "estado_sync")
    readonly_fields = ("pase_id", "ultimo_error")


@admin.register(CompraSorteo)
class CompraSorteoAdmin(admin.ModelAdmin):
    """Solo lectura: las compras las registra la caja y las devuelve la caja o el panel (con auditoría)."""

    list_display = ("aprobada_en", "comprobante", "monto", "estado", "empresa", "cuenta", "campania", "aprobada_por")
    list_filter = ("estado", "campania", "empresa")
    search_fields = ("comprobante", "codigo_tarjeta")
    list_select_related = ("empresa", "cuenta", "campania", "aprobada_por")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EventoAuditoria)
class EventoAuditoriaAdmin(admin.ModelAdmin):
    list_display = ("creado_en", "tipo", "cuenta", "actor", "detalle")
    list_filter = ("tipo",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False  # la auditoría no se borra


@admin.register(TiendaPaseo)
class TiendaPaseoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "nit", "sucursal", "activa")
    list_filter = ("activa",)
    search_fields = ("nombre", "nit")
    raw_id_fields = ("empresa",)
    readonly_fields = ("creada_en", "creada_por")


class TicketFisicoForm(forms.ModelForm):
    def clean(self):
        datos = super().clean()
        if datos.get("anulado") and not (datos.get("motivo_anulacion") or "").strip():
            self.add_error("motivo_anulacion", "Escribe por qué se anula.")
        if not datos.get("anulado") and TicketFisico.objects.filter(
                campania_id=self.instance.campania_id, numero=self.instance.numero, anulado=False,
        ).exclude(pk=self.instance.pk).exists():
            self.add_error("anulado", "Ya se cargó otro cupón con este número: este tiene que seguir anulado.")
        return datos


@admin.register(TicketFisico)
class TicketFisicoAdmin(admin.ModelAdmin):
    """Solo se anula (con motivo): los datos vienen de la hoja de registro y se cargan con importar_tickets_fisicos."""

    form = TicketFisicoForm
    list_display = ("numero", "campania", "nombres", "apellidos", "cedula", "anulado")
    list_filter = ("campania", "anulado")
    search_fields = ("=numero", "cedula", "apellidos")
    readonly_fields = ("campania", "numero", "nombres", "apellidos", "cedula", "fecha_nacimiento", "celular",
                       "lote", "cargado_en")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

