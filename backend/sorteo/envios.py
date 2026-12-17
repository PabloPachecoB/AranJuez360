"""Facturas que el cliente sube desde su celular (QR del tótem → su tarjeta) y que recepción revisa.

- El cliente sube foto + NIT del emisor + número + monto. Queda PENDIENTE: todavía no suma.
- Recepción ve la bandeja con la foto, corrige lo que el cliente escribió mal y aprueba o rechaza.
- Aprobar = registrar la compra en recepción (compras.registrar): mismas reglas y tickets. Idempotente: la
  clave de la compra es la del envío, así que aprobar dos veces (doble clic, dos validadores) suma una vez.
- Rechazar pide un motivo y se avisa al cliente por correo.
"""
import logging
from datetime import date
from urllib.parse import urlencode

from django.conf import settings
from django.core.cache import caches
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from usuarios.models import Usuario

from . import compras, identidad_factura, services
from . import cuf as lector_cuf
from .errores import SorteoError
from .models import Campania, CompraSorteo, CuentaFidelizacion, EventoAuditoria, FacturaEnviada

logger = logging.getLogger(__name__)
E = FacturaEnviada.Estado

# Tope de facturas esperando revisión por cliente: suficiente para una tanda de compras, frena el abuso.
MAXIMO_PENDIENTES = 15
_AVISO_CLAVE = "sorteo-aviso-recepcion"


def _ya_aprobada(nit: str, comprobante: str) -> bool:
    return CompraSorteo.objects.filter(nit_emisor=nit, comprobante=comprobante,
                                       estado=CompraSorteo.Estado.APROBADA).exists()


def _ya_existe(nit: str, comprobante: str) -> SorteoError:
    return SorteoError("comprobante_repetido", f"La factura {comprobante} del NIT {nit} ya fue registrada.", 409)


def enviar(cuenta: CuentaFidelizacion, *, nit_emisor: str, comprobante: str, monto, foto, clave,
           fecha_factura: date, cuf: str = "") -> tuple[FacturaEnviada, bool]:
    """El cliente sube una factura. Devuelve (envío, nuevo). Reintentar con la misma clave devuelve el mismo."""
    previo = FacturaEnviada.objects.filter(clave_idempotencia=clave, cuenta=cuenta).first()
    if previo is not None:
        return previo, False
    nit = compras.normalizar_nit(nit_emisor)
    if len(nit) < 5:
        raise SorteoError("nit_requerido", "Escribe el NIT de quien emitió la factura (está arriba, en la factura).", 400)
    comprobante = compras.normalizar_comprobante(comprobante)
    cuf = identidad_factura.normalizar_cuf(cuf)
    if not comprobante:
        raise SorteoError("comprobante_requerido", "Escribe el número de la factura.", 400)
    monto = compras._monto(monto)
    if not foto and not (cuf and lector_cuf.decodificar(cuf, nit=nit, numero=comprobante)):
        # Sin foto solo con el QR escaneado: el CUF cuadra con el NIT y el número, y recepción la ve en Impuestos.
        raise SorteoError("foto_requerida", "Escanea el QR de la factura o sube una foto donde se lea completa.", 400)
    campania = compras.sorteo_que_acepta_compras()
    compras.validar_fecha_factura(fecha_factura, campania)
    if campania.monto_minimo_compra and monto < campania.monto_minimo_compra:
        raise SorteoError("monto_menor_al_minimo",
                          f"Cada factura debe ser de al menos Bs {campania.monto_minimo_compra:.2f} para participar.", 400)
    compras.exigir_edad(cuenta.fecha_nacimiento, campania, para_cliente=True)
    if _ya_aprobada(nit, comprobante):
        raise _ya_existe(nit, comprobante)
    try:
        with transaction.atomic():
            # Orden común con mostrador/aprobación, también para un CUF usado entre campañas.
            campania = Campania.objects.select_for_update().get(pk=campania.pk)
            previo = FacturaEnviada.objects.filter(clave_idempotencia=clave, cuenta=cuenta).first()
            if previo is not None:
                return previo, False
            if campania.estado != Campania.Estado.ACTIVA:
                raise SorteoError("sin_sorteo", "El sorteo ya no acepta facturas nuevas.", 409)
            compras._en_fechas(campania)
            identidad_factura.bloquear((cuf, nit, comprobante))
            identidad_factura.comprobar(cuf, nit, comprobante)
            # Serializa los envíos del mismo cliente: el tope de pendientes no se pasa con dos a la vez.
            cuenta = CuentaFidelizacion.objects.select_for_update().filter(
                pk=cuenta.pk, estado=CuentaFidelizacion.Estado.ACTIVA).first()
            if cuenta is None:
                raise SorteoError("cuenta_no_activa", "Esta tarjeta ya no permite enviar facturas.", 403)
            if FacturaEnviada.objects.filter(cuenta=cuenta, estado=E.PENDIENTE).count() >= MAXIMO_PENDIENTES:
                raise SorteoError("demasiadas_pendientes",
                                  "Ya tienes muchas facturas esperando revisión. Espera a que recepción las revise.", 429)
            envio = FacturaEnviada.objects.create(
                cuenta=cuenta, campania=campania, nit_emisor=nit, cuf=cuf, comprobante=comprobante, monto=monto,
                fecha_factura=fecha_factura, foto=foto or "", clave_idempotencia=clave,
            )
            cuenta.pases.encolar()
            transaction.on_commit(avisar_a_recepcion)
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
    # Mismo orden que dar_de_baja: cuenta antes que envío. Evita cruzar bloqueos con su borrado.
    cuenta_id = FacturaEnviada.objects.filter(pk=pk).values_list("cuenta_id", flat=True).first()
    cuenta = CuentaFidelizacion.objects.select_for_update().filter(pk=cuenta_id).first()
    if cuenta is None:
        raise SorteoError("envio_no_existe", "No se encontró esa factura.", 404)
    envio = FacturaEnviada.objects.select_for_update().filter(pk=pk).first()
    if envio is None:
        raise SorteoError("envio_no_existe", "No se encontró esa factura.", 404)
    envio.cuenta = cuenta
    return envio


def aprobar(usuario: Usuario, pk: int, *, nit_emisor: str = "", comprobante: str = "", monto=None,
            fecha_factura: date | None = None, cuf: str | None = None) -> FacturaEnviada:
    """Recepción aprueba (puede corregir NIT y número mirando la foto). Crea la compra y sus tickets.

    El monto no se corrige: se acredita el que escribió el cliente. Si no coincide con la factura, recepción la
    rechaza («El monto no coincide con la factura»). Un monto distinto en la petición se responde con 400.
    """
    with transaction.atomic():
        # Campaña -> cuenta -> envío: la campaña original se fija y bloquea antes de revisar los datos.
        original = FacturaEnviada.objects.filter(pk=pk).values("campania_id", "cuf", "nit_emisor", "comprobante").first()
        campania = Campania.objects.select_for_update().filter(pk=original["campania_id"] if original else None).first()
        if campania is None:
            raise SorteoError("envio_no_existe", "No se encontró esa factura.", 404)
        cuf_revisado = identidad_factura.normalizar_cuf(cuf) or original["cuf"]
        nit = compras.normalizar_nit(nit_emisor) or original["nit_emisor"]
        numero = compras.normalizar_comprobante(comprobante) or original["comprobante"]
        identidad_factura.bloquear((original["cuf"], original["nit_emisor"], original["comprobante"]),
                                  (cuf_revisado, nit, numero))
        envio = _bloquear_pendiente(pk)
        envio.campania = campania
        if envio.estado == E.APROBADA:
            return envio  # otro validador (o un doble clic) ya la aprobó: misma respuesta
        if envio.estado != E.PENDIENTE:
            raise SorteoError("estado_invalido", "Esa factura ya fue rechazada.", 409)
        nit = compras.normalizar_nit(nit_emisor) or envio.nit_emisor
        numero = compras.normalizar_comprobante(comprobante) or envio.comprobante
        importe = envio.monto
        if monto not in (None, "") and compras._monto(monto) != envio.monto:
            raise SorteoError("monto_no_editable",
                              "El monto no se puede cambiar. Si no coincide con la factura, recházala.", 400)
        fecha = fecha_factura or envio.fecha_factura
        compra, _ = compras.registrar_envio(
            usuario, envio, comprobante=numero, monto=importe, nit_emisor=nit, cuf=cuf_revisado, fecha_factura=fecha,
        )
        envio.cuf = cuf_revisado
        envio.nit_emisor, envio.comprobante, envio.monto, envio.fecha_factura = nit, numero, importe, fecha
        envio.estado, envio.compra = E.APROBADA, compra
        envio.revisada_por, envio.revisada_en = usuario, timezone.now()
        envio.save(update_fields=["nit_emisor", "cuf", "comprobante", "monto", "fecha_factura", "estado", "compra",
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
        envio.cuenta.pases.encolar()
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
        "cuf": envio.cuf,
        "comprobante": envio.comprobante,
        "monto": f"{envio.monto:.2f}",
        "fecha_factura": envio.fecha_factura.isoformat(),
        "estado": envio.estado,
        "motivo_rechazo": envio.motivo_rechazo,
        "enviada_en": envio.enviada_en.isoformat(),
        "tiene_foto": bool(envio.foto),
    }


def datos_bandeja(envio: FacturaEnviada) -> dict:
    """Para recepción: sin correo ni celular del cliente, solo su nombre reducido (como en caja)."""
    return {
        **datos_cliente(envio),
        "cliente": envio.cuenta.nombre_reducido,
        "apellidos": envio.cuenta.apellidos,  # para comparar con el nombre de la factura
        "campania": envio.campania.nombre,
        "tickets_nuevos": getattr(envio, "tickets_nuevos", []),
        "aviso": _aviso_datos(envio),
        # La factura oficial en Impuestos (muestra nombre del cliente, fecha, tienda y monto): sirve aunque no haya foto.
        "enlace_sin": enlace_sin(envio.nit_emisor, envio.cuf, envio.comprobante),
    }


def enlace_sin(nit: str, cuf: str, numero: str) -> str:
    """Consulta pública de la factura en el SIAT, la misma dirección que trae su QR. Vacío sin CUF."""
    if not (nit and cuf and numero):
        return ""
    return f"https://siat.impuestos.gob.bo/consulta/QR?{urlencode({'nit': nit, 'cuf': cuf, 'numero': numero, 't': 1})}"


def _aviso_datos(envio: FacturaEnviada) -> str:
    """Facturas subidas antes de las reglas nuevas de NIT y CUF: no se aprueban hasta corregir el dato."""
    for revisar in (lambda: compras.normalizar_nit(envio.nit_emisor),
                    lambda: identidad_factura.normalizar_cuf(envio.cuf)):
        try:
            revisar()
        except SorteoError as exc:
            return f"Corrige antes de aprobar: {exc.mensaje} (si el CUF no se puede leer, bórralo)."
    return ""


def _borrar_foto_al_confirmar(nombre: str) -> None:
    if nombre:
        transaction.on_commit(lambda: FacturaEnviada._meta.get_field("foto").storage.delete(nombre))


def retirar(cuenta: CuentaFidelizacion, pk: int) -> None:
    """El cliente retira una factura que todavía nadie revisó (la subió mal): se borra con su foto.

    Idea del PR #68 (Alan). Una aprobada o rechazada no se retira; la de otra tarjeta, 404 (no revela que existe).
    """
    with transaction.atomic():
        envio = FacturaEnviada.objects.select_for_update().filter(pk=pk, cuenta=cuenta).first()
        if envio is None:
            raise SorteoError("envio_no_existe", "No se encontró esa factura.", 404)
        if envio.estado != E.PENDIENTE:
            raise SorteoError("estado_invalido", "Esa factura ya fue revisada: no se puede retirar.", 409)
        nombre = envio.foto.name
        envio.delete()
        cuenta.pases.encolar()
        _borrar_foto_al_confirmar(nombre)


def avisar_a_recepcion() -> None:
    """Correo corto a recepción: «hay facturas por revisar». Uno cada `SORTEO_AVISO_RECEPCION_MINUTOS` como mucho.

    Sin fotos, nombres ni montos (los datos se ven en el panel, con permiso). Si el correo falla, la factura igual
    queda en la bandeja. Basado en el aviso del PR #68 (Alan).
    """
    destinos = settings.SORTEO_CORREO_RECEPCION
    if not destinos:
        return
    if not caches["sorteo_throttle"].add(_AVISO_CLAVE, 1, timeout=max(settings.SORTEO_AVISO_RECEPCION_MINUTOS, 1) * 60):
        return
    pendientes = FacturaEnviada.objects.filter(estado=E.PENDIENTE).count()
    try:
        send_mail(
            subject="Sorteo Paseo: hay facturas por revisar en recepción",
            message=(f"Hay {pendientes} factura(s) que los clientes subieron desde su celular esperando revisión.\n\n"
                     f"Revísalas en el panel, pestaña «Subidas por clientes»: {settings.WEB_PANEL_URL}\n"),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=list(destinos),
        )
    except Exception as exc:  # el correo nunca rompe el envío del cliente
        logger.warning("No se pudo avisar a recepción por correo (%s).", type(exc).__name__)


def descartar_pendientes(cuenta: CuentaFidelizacion) -> int:
    """Al dar de baja la tarjeta: las facturas que nadie revisó se borran con su foto (traen datos de la persona)."""
    pendientes = list(FacturaEnviada.objects.filter(cuenta=cuenta, estado=E.PENDIENTE))
    for envio in pendientes:
        nombre = envio.foto.name
        envio.delete()
        _borrar_foto_al_confirmar(nombre)
    return len(pendientes)
