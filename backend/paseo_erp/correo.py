"""Backend de correo SMTP que no envía a los dominios de las cuentas de demo.

Las cuentas de `cargar_demo` usan correos inventados (@paseo.bo). Si se les envía
de verdad, Gmail devuelve un rebote "dominio no encontrado" al remitente. Esos
correos se omiten o, si EMAIL_DEMO_REDIRIGIR tiene un correo, se le reenvían a él
(con la cuenta original en el asunto) para poder entrar con las cuentas de demo.
"""

import logging
from datetime import timedelta
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import get_connection
from django.core.mail.backends.smtp import EmailBackend
from django.utils import timezone

logger = logging.getLogger(__name__)


def _es_demo(direccion: str) -> bool:
    dominio = direccion.rsplit("@", 1)[-1].strip(" >").lower()
    # También los subdominios (cliente1@demo.paseo.bo de cargar_actividad_demo).
    return any(dominio == d or dominio.endswith(f".{d}") for d in settings.EMAIL_DOMINIOS_DEMO)


class CupoCorreoAgotado(SMTPException):
    """El buzón llegó al tope que la app se puso (EMAIL_CUPO_24H / EMAIL_CUPO_HORA): no se envió.

    Hereda de SMTPException: quien ya maneja un correo que no salió (p. ej. el envío de accesos) lo trata igual.
    """


def _uso_actual():
    from usuarios.models import EnvioCorreo

    ahora = timezone.now()
    envios = EnvioCorreo.objects.filter(enviado_en__gte=ahora - timedelta(hours=24))
    return envios.count(), envios.filter(enviado_en__gte=ahora - timedelta(hours=1)).count()


def cupo_activo() -> bool:
    """Sin EMAIL_CUPO_24H ni EMAIL_CUPO_HORA no se cuenta ni se frena nada (como antes)."""
    return bool(settings.EMAIL_CUPO_24H or settings.EMAIL_CUPO_HORA)


def hay_cupo(prioritario: bool) -> bool:
    """Los correos que pueden esperar (tickets, avisos) se frenan al llegar al EMAIL_CUPO_RESERVA % del tope;
    lo que queda es solo para los prioritarios (códigos y accesos), que pueden usar el 100 %."""
    tope_dia, tope_hora = settings.EMAIL_CUPO_24H, settings.EMAIL_CUPO_HORA
    if not cupo_activo():
        return True
    usados_dia, usados_hora = _uso_actual()
    fraccion = 1 if prioritario else (100 - settings.EMAIL_CUPO_RESERVA) / 100
    return not ((tope_dia and usados_dia >= tope_dia * fraccion) or (tope_hora and usados_hora >= tope_hora * fraccion))


def _registrar_envios(cantidad: int, prioritario: bool) -> None:
    from usuarios.models import EnvioCorreo

    if cantidad <= 0:
        return
    EnvioCorreo.objects.bulk_create([EnvioCorreo(prioritario=prioritario) for _ in range(cantidad)])
    EnvioCorreo.objects.filter(enviado_en__lt=timezone.now() - timedelta(days=2)).delete()


class ConCupoMixin:
    """Cuenta cada correo enviado y no manda más del cupo configurado.

    `get_connection(prioritario=True)` marca la conexión de los correos que no pueden esperar.
    Si no hay cupo lanza CupoCorreoAgotado (o devuelve 0 con fail_silently), así quien llama se entera
    igual que si el servidor hubiera rechazado el correo.
    """

    def __init__(self, *args, prioritario: bool = False, **kwargs):
        self.prioritario = prioritario
        super().__init__(*args, **kwargs)

    def send_messages(self, email_messages):
        if not email_messages or not cupo_activo():
            return super().send_messages(email_messages)
        if not hay_cupo(self.prioritario):
            logger.warning("Cupo de correo agotado: no se envió un correo %s",
                           "prioritario" if self.prioritario else "que puede esperar")
            if self.fail_silently:
                return 0
            raise CupoCorreoAgotado("Se alcanzó el tope de envíos de correo configurado.")
        enviados = super().send_messages(email_messages) or 0
        _registrar_envios(enviados, self.prioritario)
        return enviados


def conexion_prioritaria(**opciones):
    """Conexión para códigos y accesos: sigue enviando con el cupo reservado."""
    return get_connection(prioritario=True, **opciones)


class SmtpSinDemoBackend(ConCupoMixin, EmailBackend):
    def send_messages(self, email_messages):
        redirigir = settings.EMAIL_DEMO_REDIRIGIR
        reales = []
        for mensaje in email_messages:
            demo = [d for d in mensaje.to + mensaje.cc + mensaje.bcc if _es_demo(d)]
            mensaje.to = [d for d in mensaje.to if not _es_demo(d)]
            mensaje.cc = [d for d in mensaje.cc if not _es_demo(d)]
            mensaje.bcc = [d for d in mensaje.bcc if not _es_demo(d)]
            if demo and redirigir and not (mensaje.to or mensaje.cc or mensaje.bcc):
                mensaje.to = [redirigir]
                mensaje.subject = f"[Demo: {', '.join(demo)}] {mensaje.subject}"
            elif demo:
                logger.info("Correo no enviado a cuentas de demo: %s", ", ".join(demo))
            if mensaje.to or mensaje.cc or mensaje.bcc:
                reales.append(mensaje)
        if not reales:
            return 0
        return super().send_messages(reales)


# --- Remitentes por tipo de correo --------------------------------------------------------------
# Todos salen por el mismo buzón (EMAIL_HOST_USER); cambia solo la dirección que ve el cliente, que
# debe ser un alias de ese buzón (p. ej. verificacion@ y tickets@). Vacías = DEFAULT_FROM_EMAIL.

def remitente_verificacion() -> str:
    """Códigos de la tarjeta y del panel, avisos de seguridad, accesos e invitaciones."""
    return settings.EMAIL_VERIFICACION_FROM or settings.DEFAULT_FROM_EMAIL


def remitente_tickets() -> str:
    """Correos con los tickets del sorteo."""
    return settings.EMAIL_TICKETS_FROM or settings.DEFAULT_FROM_EMAIL
