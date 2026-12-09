"""Facturas que el cliente adelanta desde su celular para canjearlas en recepción.

Flujo (reunión de la campaña navideña):
1. El cliente abre su tarjeta (QR del tótem), y por cada factura sube la foto y escribe el local, el número, la fecha
   y el monto. Se validan al momento las mismas reglas que en recepción (campaña, fecha, mínimo, factura ya canjeada)
   para que no espere en vano.
2. A recepción le llega un aviso corto por correo («hay facturas nuevas», sin fotos ni datos) y las ve en su bandeja.
3. El cliente va a recepción con el papel: recepción escanea su tarjeta, compara cada foto con la factura, corrige
   lo que haga falta y la aprueba (se crea la `CompraSorteo` con quien validó) o la rechaza con un motivo.

Nada suma sin pasar por recepción: aprobar exige el código del QR que la persona muestra en ese momento.
"""

import logging
import uuid
from datetime import date

from django.conf import settings
from django.core.cache import caches
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Count, Min
from django.utils import timezone

from usuarios.models import Usuario

from . import compras, services
from .errores import SorteoError
from .models import CompraSorteo, CuentaFidelizacion, EventoAuditoria, FacturaCliente

logger = logging.getLogger(__name__)
F = FacturaCliente.Estado
# Clave de idempotencia de la compra que nace de una factura: aprobarla dos veces (doble clic, dos recepcionistas
# a la vez) devuelve la misma compra.
_ESPACIO_CLAVES = uuid.UUID("6f1d3c2a-9b0e-4c55-8a51-0c8f2d7e4b19")
_AVISO_CLAVE = "sorteo-aviso-recepcion"


def _clave(factura: FacturaCliente) -> uuid.UUID:
    return uuid.uuid5(_ESPACIO_CLAVES, f"factura-{factura.pk}")


def _ya_canjeada(empresa_id: int, comprobante: str) -> bool:
    return CompraSorteo.objects.filter(
        empresa_id=empresa_id, comprobante=comprobante, estado=CompraSorteo.Estado.APROBADA).exists()


# --- el cliente --------------------------------------------------------------------------------

def enviar(cuenta: CuentaFidelizacion, *, negocio, comprobante: str, fecha_factura: date, monto, foto) -> FacturaCliente:
    """El cliente adelanta una factura. Falla al momento si recepción igual la rechazaría."""
    if not foto:
        raise SorteoError("foto_requerida", "Sube una foto de la factura.", 400)
    campania = compras.sorteo_que_acepta_compras()
    empresa = compras.negocio_para_canje(negocio)
    comprobante = compras.normalizar_comprobante(comprobante)
    if not comprobante:
        raise SorteoError("comprobante_requerido", "Escribe el número de la factura.", 400)
    monto = compras._monto(monto)
    compras._validar_fecha(fecha_factura, campania)
    if _ya_canjeada(empresa.pk, comprobante):
        raise SorteoError("comprobante_repetido", f"La factura {comprobante} de {empresa.nombre} ya fue canjeada.", 409)
    try:
        with transaction.atomic():
            # Serializa los envíos del mismo cliente: el tope de pendientes no se pasa con dos a la vez.
            CuentaFidelizacion.objects.select_for_update().filter(pk=cuenta.pk).first()
            pendientes = FacturaCliente.objects.filter(cuenta=cuenta, estado=F.PENDIENTE).count()
            if pendientes >= settings.SORTEO_FACTURAS_PENDIENTES_MAX:
                raise SorteoError("demasiadas_pendientes",
                                  "Tienes muchas facturas esperando: canjéalas en recepción antes de subir más.", 409)
            factura = FacturaCliente.objects.create(
                cuenta=cuenta, campania=campania, empresa=empresa, comprobante=comprobante,
                fecha_factura=fecha_factura, monto=monto, foto=foto,
            )
            services._auditar(cuenta, EventoAuditoria.Tipo.FACTURA_ENVIADA,
                              detalle=f"Empresa {empresa.pk} · {comprobante} · Bs {monto}")
            transaction.on_commit(avisar_a_recepcion)
    except IntegrityError:
        raise SorteoError("factura_repetida", "Ya enviaste esa factura: está esperando en recepción.", 409)
    return factura


def del_cliente(cuenta: CuentaFidelizacion):
    """Sus facturas de las campañas abiertas (las pendientes primero), para seguir en qué quedó cada una."""
    return (FacturaCliente.objects.filter(cuenta=cuenta).exclude(estado=F.RETIRADA)
            .select_related("empresa").order_by("-enviada_en", "-pk")[:50])


def retirar(cuenta: CuentaFidelizacion, pk: int) -> None:
    """El cliente quita una factura que aún no se validó (se equivocó de foto o de datos). Su foto se borra."""
    with transaction.atomic():
        factura = FacturaCliente.objects.select_for_update().filter(pk=pk, cuenta=cuenta).first()
        if factura is None:
            raise SorteoError("factura_no_existe", "No se encontró esa factura.", 404)
        if factura.estado != F.PENDIENTE:
            raise SorteoError("factura_resuelta", "Esa factura ya se revisó en recepción.", 409)
        factura.estado = F.RETIRADA
        factura.resuelta_en = timezone.now()
        _borrar_foto(factura)
        factura.save(update_fields=["estado", "resuelta_en", "foto"])


def _borrar_foto(factura: FacturaCliente) -> None:
    """Borra el archivo (fuera de la transacción) y deja el campo vacío. Una foto aprobada pasa a la compra."""
    nombre = factura.foto.name
    factura.foto = ""
    if nombre:
        almacen = FacturaCliente._meta.get_field("foto").storage
        transaction.on_commit(lambda: almacen.delete(nombre))


def al_dar_de_baja(cuenta_id: int) -> None:
    """Quien da de baja su tarjeta no deja fotos de facturas sin canjear (pueden llevar su nombre o NIT)."""
    for factura in FacturaCliente.objects.select_for_update().filter(cuenta_id=cuenta_id, estado=F.PENDIENTE):
        factura.estado = F.RETIRADA
        factura.resuelta_en = timezone.now()
        _borrar_foto(factura)
        factura.save(update_fields=["estado", "resuelta_en", "foto"])


def datos_cliente(factura: FacturaCliente) -> dict:
    """Lo que ve el cliente de su factura (sin quién la validó)."""
    return {
        "id": factura.pk,
        "negocio": factura.empresa.nombre,
        "comprobante": factura.comprobante,
        "fecha_factura": factura.fecha_factura.isoformat(),
        "monto": str(factura.monto),
        "estado": factura.estado,
        "motivo_rechazo": factura.motivo_rechazo,
        "enviada_en": factura.enviada_en.isoformat(),
    }


# --- aviso a recepción -----------------------------------------------------------------------

def avisar_a_recepcion() -> None:
    """Correo corto a recepción: «hay facturas nuevas». Uno cada `SORTEO_AVISO_RECEPCION_MINUTOS` como mucho.

    No lleva fotos, nombres ni montos (los datos se ven en el panel, con permiso). Si el correo falla, la factura
    igual queda en la bandeja: solo se registra el error.
    """
    destinos = settings.SORTEO_CORREO_RECEPCION
    if not destinos:
        return
    if not caches["sorteo_throttle"].add(_AVISO_CLAVE, 1, timeout=max(settings.SORTEO_AVISO_RECEPCION_MINUTOS, 1) * 60):
        return
    pendientes = FacturaCliente.objects.filter(estado=F.PENDIENTE).count()
    try:
        send_mail(
            subject="Sorteo Paseo: hay facturas por validar en recepción",
            message=(
                f"Hay {pendientes} factura(s) enviadas desde el celular esperando en la bandeja de recepción.\n\n"
                f"Revísalas en el panel: {settings.WEB_PANEL_URL}\n\n"
                "Recuerda: solo se aprueban con el cliente delante y la factura en papel.\n"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=list(destinos),
        )
    except Exception as exc:  # el correo nunca debe romper el envío del cliente
        logger.warning("No se pudo avisar a recepción por correo (%s).", type(exc).__name__)


# --- recepción ---------------------------------------------------------------------------------

def bandeja() -> list[dict]:
    """Clientes con facturas pendientes (los que esperan hace más primero). Solo nombre reducido y código."""
    filas = (FacturaCliente.objects.filter(estado=F.PENDIENTE)
             .values("cuenta").annotate(n=Count("pk"), desde=Min("enviada_en")).order_by("desde"))
    cuentas = {c.pk: c for c in CuentaFidelizacion.objects.filter(pk__in=[f["cuenta"] for f in filas])}
    return [{
        "nombre": cuentas[f["cuenta"]].nombre_reducido,
        "facturas": f["n"],
        "desde": f["desde"].isoformat(),
    } for f in filas if f["cuenta"] in cuentas]


def pendientes_de(cuenta: CuentaFidelizacion):
    return (FacturaCliente.objects.filter(cuenta=cuenta, estado=F.PENDIENTE)
            .select_related("empresa").order_by("enviada_en", "pk"))


def datos_recepcion(factura: FacturaCliente) -> dict:
    """Lo que ve recepción para comparar con el papel. Avisa si otra tarjeta adelantó la misma factura."""
    otra_tarjeta = (FacturaCliente.objects.filter(empresa_id=factura.empresa_id, comprobante=factura.comprobante,
                                                  estado=F.PENDIENTE).exclude(cuenta_id=factura.cuenta_id).exists())
    return {
        **datos_cliente(factura),
        "negocio_id": factura.empresa_id,
        "tiene_foto": bool(factura.foto),
        "ya_canjeada": _ya_canjeada(factura.empresa_id, factura.comprobante),
        "en_otra_tarjeta": otra_tarjeta,
    }


def _de_la_tarjeta(pk: int, codigo: str) -> FacturaCliente:
    """La factura, solo si es de la tarjeta que el cliente muestra ahora (aprobar exige tenerlo delante)."""
    cuenta = services.resolver_codigo(codigo)
    factura = FacturaCliente.objects.select_for_update().filter(pk=pk, cuenta=cuenta).first()
    if factura is None:
        raise SorteoError("factura_no_existe", "No se encontró esa factura en esta tarjeta.", 404)
    return factura


def aprobar(usuario: Usuario, pk: int, *, codigo: str, negocio=None, comprobante=None, fecha_factura=None,
            monto=None) -> tuple[CompraSorteo, bool]:
    """Recepción aprueba la factura (con los datos corregidos, si hizo falta): crea la compra que suma."""
    with transaction.atomic():
        factura = _de_la_tarjeta(pk, codigo)
        if factura.estado == F.APROBADA and factura.compra_id:
            return factura.compra, False
        if factura.estado != F.PENDIENTE:
            raise SorteoError("factura_resuelta", "Esa factura ya no está pendiente.", 409)
        compra, nueva = compras.registrar(
            usuario, codigo=codigo, clave=_clave(factura),
            negocio=negocio if negocio is not None else factura.empresa_id,
            comprobante=comprobante if comprobante is not None else factura.comprobante,
            fecha_factura=fecha_factura if fecha_factura is not None else factura.fecha_factura,
            monto=monto if monto is not None else factura.monto,
        )
        if nueva and factura.foto:
            # La foto sigue siendo la misma imagen: pasa a la compra (la ve el local y el admin, como antes).
            CompraSorteo.objects.filter(pk=compra.pk).update(foto=factura.foto.name)
        factura.estado = F.APROBADA
        factura.compra = compra
        factura.resuelta_por = usuario
        factura.resuelta_en = timezone.now()
        factura.save(update_fields=["estado", "compra", "resuelta_por", "resuelta_en"])
    return compra, nueva


def rechazar(usuario: Usuario, pk: int, *, codigo: str, motivo: str) -> FacturaCliente:
    """Recepción la rechaza (no coincide con el papel, no es del Paseo…). El cliente ve el motivo; su foto se borra."""
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise SorteoError("motivo_requerido", "Escribe el motivo del rechazo (lo verá el cliente).", 400)
    with transaction.atomic():
        factura = _de_la_tarjeta(pk, codigo)
        if factura.estado != F.PENDIENTE:
            raise SorteoError("factura_resuelta", "Esa factura ya no está pendiente.", 409)
        factura.estado = F.RECHAZADA
        factura.motivo_rechazo = motivo[:250]
        factura.resuelta_por = usuario
        factura.resuelta_en = timezone.now()
        _borrar_foto(factura)
        factura.save(update_fields=["estado", "motivo_rechazo", "resuelta_por", "resuelta_en", "foto"])
        services._auditar(factura.cuenta, EventoAuditoria.Tipo.FACTURA_RECHAZADA, actor=usuario,
                          detalle=f"{factura.comprobante} · Bs {factura.monto}: {motivo}"[:300])
    return factura


def para_ver_foto(pk: int) -> FacturaCliente:
    """Foto de una factura pendiente, solo para recepción o el admin (lo controla la vista)."""
    factura = FacturaCliente.objects.filter(pk=pk, estado=F.PENDIENTE).exclude(foto="").first()
    if factura is None:
        raise SorteoError("foto_no_existe", "No se encontró la foto de esa factura.", 404)
    return factura
