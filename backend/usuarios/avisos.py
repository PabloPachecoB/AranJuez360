"""Avisos de seguridad por correo (cambios sensibles en cuentas, sobre todo de administradores).

Se envían al confirmar la transacción y nunca rompen la petición: si el correo falla, queda en el log.
No llevan contraseñas, códigos ni enlaces de acceso: solo qué pasó, cuándo y desde dónde.
"""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from sorteo.red import ip_cliente

from .models import Usuario

logger = logging.getLogger(__name__)


def _html(nombre: str, titulo: str, lineas: list[str]) -> str:
    filas = "".join(f'<p style="color:#41474d;font-size:15px;margin:0 0 10px">{escape(t)}</p>' for t in lineas)
    return f"""
<div style="font-family:Arial,Helvetica,sans-serif;background:#f7f9ff;padding:24px">
  <div style="max-width:440px;margin:auto;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e5e8ee">
    <div style="background:#00324b;padding:20px 24px">
      <span style="color:#f6be3b;font-weight:800;font-size:18px">PASEO ARANJUEZ 360</span>
    </div>
    <div style="padding:24px">
      <p style="color:#181c20;font-size:16px;margin:0 0 8px">Hola, <b>{escape(nombre)}</b>:</p>
      <p style="color:#181c20;font-size:16px;font-weight:700;margin:0 0 14px">{escape(titulo)}</p>
      {filas}
      <p style="color:#72787e;font-size:13px;margin:20px 0 0">
        Si no fuiste tú, cambia tu contraseña y avisa a la administración del Paseo de inmediato.
      </p>
    </div>
  </div>
</div>"""


def _enviar(destinatarios: list[Usuario], titulo: str, lineas: list[str]):
    """Programa un correo por persona para cuando termine la transacción."""

    def mandar():
        for persona in destinatarios:
            nombre = persona.first_name or persona.username
            try:
                send_mail(
                    subject=f"Aviso de seguridad: {titulo} - Paseo Aranjuez 360",
                    message=f"Hola, {nombre}:\n\n{titulo}\n\n" + "\n".join(lineas)
                    + "\n\nSi no fuiste tú, cambia tu contraseña y avisa a la administración del Paseo de inmediato.\n",
                    html_message=_html(nombre, titulo, lineas),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[persona.email],
                )
            except Exception:  # un aviso que no sale no debe impedir el cambio
                logger.exception("No se pudo enviar el aviso de seguridad «%s» a la cuenta %s", titulo, persona.pk)

    destinatarios = [p for p in destinatarios if p.email]
    if destinatarios:
        transaction.on_commit(mandar)


def _cuando() -> str:
    return timezone.localtime().strftime("%d/%m/%Y a las %H:%M")


def _desde(request) -> list[str]:
    if request is None:
        return []
    navegador = (request.META.get("HTTP_USER_AGENT") or "desconocido")[:120]
    return [f"Desde la dirección IP {ip_cliente(request) or 'desconocida'}.", f"Navegador o app: {navegador}."]


def password_cambiada(usuario: Usuario, request=None):
    _enviar([usuario], "Tu contraseña cambió", [f"La contraseña de tu cuenta se cambió el {_cuando()}."] + _desde(request))


def mfa_activada(usuario: Usuario, request=None):
    _enviar([usuario], "Activaste la doble verificación",
            [f"Desde el {_cuando()} tu cuenta pide el código de tu app de autenticación para entrar.",
             "Guarda tus códigos de respaldo en un lugar seguro."] + _desde(request))


def inicio_admin(usuario: Usuario, request=None):
    _enviar([usuario], "Nuevo inicio de sesión en el panel",
            [f"Se inició sesión con tu cuenta de administración el {_cuando()}."] + _desde(request))


def admin_nuevo(nuevo: Usuario):
    """Todos los administradores activos se enteran de que hay uno más (incluido el nuevo)."""
    admins = list(Usuario.objects.filter(rol=Usuario.Rol.ADMIN, is_active=True))
    _enviar(admins, "Hay un nuevo administrador",
            [f"Se dio acceso de administración a {nuevo.get_full_name() or nuevo.username} ({nuevo.email}) el {_cuando()}."])


def admin_quitado(usuario: Usuario):
    admins = list(Usuario.objects.filter(rol=Usuario.Rol.ADMIN, is_active=True).exclude(pk=usuario.pk))
    _enviar(admins, "Se quitó un administrador",
            [f"La cuenta de administración de {usuario.get_full_name() or usuario.username} ({usuario.email}) "
             f"dejó de tener acceso el {_cuando()}."])
