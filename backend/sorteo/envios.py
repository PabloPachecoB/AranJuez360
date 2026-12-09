"""Facturas que el cliente sube desde su celular (QR del tótem → su tarjeta) y que recepción revisa.

- El cliente sube foto + NIT del emisor + número + monto. Queda PENDIENTE: todavía no suma.
- Recepción ve la bandeja con la foto, corrige lo que el cliente escribió mal y aprueba o rechaza.
- Aprobar = registrar la compra en recepción (compras.registrar): mismas reglas y tickets. Idempotente: la
  clave de la compra es la del envío, así que aprobar dos veces (doble clic, dos validadores) suma una vez.
- Rechazar pide un motivo y se avisa al cliente por correo.
"""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from usuarios.models import Usuario

from . import compras, services
from .errores import SorteoError
from .models import CompraSorteo, CuentaFidelizacion, EventoAuditoria, FacturaEnviada

logger = logging.getLogger(__name__)
E = FacturaEnviada.Estado

# Tope de facturas esperando revisión por cliente: suficiente para una tanda de compras, frena el abuso.
MAXIMO_PENDIENTES = 15


def _ya_aprobada(nit: str, comprobante: str) -> bool:
    return CompraSorteo.objects.filter(nit_emisor=nit, comprobante=comprobante,
                                       estado=CompraSorteo.Estado.APROBADA).exists()


def _ya_existe(nit: str, comprobante: str) -> SorteoError:
    return SorteoError("comprobante_repetido", f"La factura {comprobante} del NIT {nit} ya fue registrada.", 409)


def enviar(cuenta: CuentaFidelizacion, *, nit_emisor: str, comprobante: str, monto, foto, clave) -> tuple[FacturaEnviada, bool]:
    """El cliente sube una factura. Devuelve (envío, nuevo). Reintentar con la misma clave devuelve el mismo."""
    previo = FacturaEnviada.objects.filter(clave_idempotencia=clave, cuenta=cuenta).first()
    if previo is not None:
        return previo, False
    nit = compras.normalizar_nit(nit_emisor)
    if len(nit) < 5:
        raise SorteoError("nit_requerido", "Escribe el NIT de quien emitió la factura (está arriba, en la factura).", 400)
    comprobante = compras.normalizar_comprobante(comprobante)
    if not comprobante:
        raise SorteoError("comprobante_requerido", "Escribe el número de la factura.", 400)
    monto = compras._monto(monto)
    if not foto:
        raise SorteoError("foto_requerida", "Sube una foto de la factura donde se lea completa.", 400)
    campania = compras.sorteo_que_acepta_compras()
    if campania.monto_minimo_compra and monto < campania.monto_minimo_compra:
        raise SorteoError("monto_menor_al_minimo",
                          f"Cada factura debe ser de al menos Bs {campania.monto_minimo_compra:.2f} para participar.", 400)
    if _ya_aprobada(nit, comprobante):
        raise _ya_existe(nit, comprobante)
    try:
        with transaction.atomic():
            # Serializa los envíos del mismo cliente: el tope de pendientes no se pasa con dos a la vez.
            CuentaFidelizacion.objects.select_for_update().filter(pk=cuenta.pk).first()
            if FacturaEnviada.objects.filter(cuenta=cuenta, estado=E.PENDIENTE).count() >= MAXIMO_PENDIENTES:
                raise SorteoError("demasiadas_pendientes",
                                  "Ya tienes muchas facturas esperando revisión. Espera a que recepción las revise.", 429)
            envio = FacturaEnviada.objects.create(
                cuenta=cuenta, campania=campania, nit_emisor=nit, comprobante=comprobante, monto=monto,
                foto=foto, clave_idempotencia=clave,
            )
            services._auditar(cuenta, EventoAuditoria.Tipo.FACTURA_ENVIADA,
                              detalle=f"{nit} · {comprobante} · Bs {monto}")
    except IntegrityError:
        previo = FacturaEnviada.objects.filter(clave_idempotencia=clave, cuenta=cuenta).first()
        if previo is not None:
            return previo, False
        raise SorteoError("ya_en_revision", f"La factura {comprobante} del NIT {nit} ya está esperando revisión.", 409)
    return envio, True


def del_cliente(cuenta: CuentaFidelizacion):
    return FacturaEnviada.objects.filter(cuenta=cuenta).select_related("compra").order_by("-enviada_en", "-pk")[:30]


def bandeja():
    """Lo que recepción tiene por revisar, el más antiguo primero."""
    return (FacturaEnviada.objects.filter(estado=E.PENDIENTE)
            .select_related("cuenta", "campania").order_by("enviada_en", "pk"))


def _bloquear_pendiente(pk: int) -> FacturaEnviada:
    envio = FacturaEnviada.objects.select_for_update().filter(pk=pk).first()
    if envio is None:
        raise SorteoError("envio_no_existe", "No se encontró esa factura.", 404)
    return envio


def aprobar(usuario: Usuario, pk: int, *, nit_emisor: str = "", comprobante: str = "", monto=None) -> FacturaEnviada:
    """Recepción aprueba (puede corregir NIT, número y monto mirando la foto). Crea la compra y sus tickets."""
    with transaction.atomic():
        envio = _bloquear_pendiente(pk)
        if envio.estado == E.APROBADA:
            return envio  # otro validador (o un doble clic) ya la aprobó: misma respuesta
        if envio.estado != E.PENDIENTE:
            raise SorteoError("estado_invalido", "Esa factura ya fue rechazada.", 409)
        nit = compras.normalizar_nit(nit_emisor) or envio.nit_emisor
        numero = compras.normalizar_comprobante(comprobante) or envio.comprobante
        importe = compras._monto(monto) if monto not in (None, "") else envio.monto
        codigo = services.asegurar_codigo(envio.cuenta).codigo
        compra, _ = compras.registrar(
            usuario, codigo=codigo, comprobante=numero, monto=importe, clave=envio.clave_idempotencia,
            foto=envio.foto.name, nit_emisor=nit, dia=timezone.localtime(envio.enviada_en).date(),
        )
        envio.nit_emisor, envio.comprobante, envio.monto = nit, numero, importe
        envio.estado, envio.compra = E.APROBADA, compra
        envio.revisada_por, envio.revisada_en = usuario, timezone.now()
        envio.save(update_fields=["nit_emisor", "comprobante", "monto", "estado", "compra",
                                  "revisada_por", "revisada_en"])
    envio.tickets_nuevos = getattr(compra, "tickets_nuevos", [])
    return envio


def rechazar(usuario: Usuario, pk: int, motivo: str) -> FacturaEnviada:
    motivo = " ".join((motivo or "").split())
    if len(motivo) < 5:
        raise SorteoError("motivo_requerido", "Escribe por qué no se acepta (el cliente lo recibe por correo).", 400)
    with transaction.atomic():
        envio = _bloquear_pendiente(pk)
        if envio.estado == E.RECHAZADA:
            return envio
        if envio.estado != E.PENDIENTE:
            raise SorteoError("estado_invalido", "Esa factura ya fue aprobada: si hace falta, anula la compra.", 409)
        envio.estado, envio.motivo_rechazo = E.RECHAZADA, motivo[:250]
        envio.revisada_por, envio.revisada_en = usuario, timezone.now()
        envio.save(update_fields=["estado", "motivo_rechazo", "revisada_por", "revisada_en"])
        services._auditar(envio.cuenta, EventoAuditoria.Tipo.FACTURA_RECHAZADA, actor=usuario,
                          detalle=f"{envio.nit_emisor} · {envio.comprobante} · {envio.motivo_rechazo}")
        cuenta, comprobante = envio.cuenta, envio.comprobante
        transaction.on_commit(lambda: _avisar_rechazo(cuenta, comprobante, motivo))
    return envio


def _avisar_rechazo(cuenta: CuentaFidelizacion, comprobante: str, motivo: str) -> None:
    if not cuenta.correo or cuenta.estado != CuentaFidelizacion.Estado.ACTIVA:
        return
    try:
        send_mail(
            subject="Tu factura no fue aceptada - Paseo Aranjuez",
            message=(f"Hola, {cuenta.nombres}:\n\nRecepción del Paseo revisó tu factura {comprobante} "
                     f"y no pudo aceptarla:\n\n    {motivo}\n\n"
                     "Puedes volver a subirla desde tu tarjeta o llevarla a recepción del Paseo.\n"),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[cuenta.correo],
        )
    except Exception:  # el rechazo ya quedó guardado; el cliente también lo ve en su tarjeta
        logger.exception("No se pudo avisar el rechazo a la cuenta %s", cuenta.pk)


def para_ver_foto(pk: int) -> FacturaEnviada:
    envio = FacturaEnviada.objects.filter(pk=pk).exclude(foto="").first()
    if envio is None:
        raise SorteoError("foto_no_existe", "No se encontró la foto de esa factura.", 404)
    return envio


def datos_cliente(envio: FacturaEnviada) -> dict:
    """Lo que ve el cliente de su envío (sin quién lo revisó)."""
    return {
        "id": envio.pk,
        "nit_emisor": envio.nit_emisor,
        "comprobante": envio.comprobante,
        "monto": f"{envio.monto:.2f}",
        "estado": envio.estado,
        "motivo_rechazo": envio.motivo_rechazo,
        "enviada_en": envio.enviada_en.isoformat(),
    }


def datos_bandeja(envio: FacturaEnviada) -> dict:
    """Para recepción: sin correo ni celular del cliente, solo su nombre reducido (como en caja)."""
    return {
        **datos_cliente(envio),
        "cliente": envio.cuenta.nombre_reducido,
        "campania": envio.campania.nombre,
        "tickets_nuevos": getattr(envio, "tickets_nuevos", []),
    }


def descartar_pendientes(cuenta: CuentaFidelizacion) -> int:
    """Al dar de baja la tarjeta: las facturas que nadie revisó se borran con su foto (traen datos de la persona)."""
    pendientes = list(FacturaEnviada.objects.filter(cuenta=cuenta, estado=E.PENDIENTE))
    for envio in pendientes:
        nombre = envio.foto.name
        envio.delete()
        if nombre:
            transaction.on_commit(lambda n=nombre: FacturaEnviada._meta.get_field("foto").storage.delete(n))
    return len(pendientes)
