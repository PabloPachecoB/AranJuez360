"""Códigos de 6 dígitos por correo: verificación de correo y segundo factor de login.

- Solo se guarda un HMAC del código (nunca el código en claro).
- Vencen a los CODIGO_VERIFICACION_MINUTOS y admiten CODIGO_VERIFICACION_INTENTOS intentos.
- Reenviar un código invalida los anteriores del mismo propósito.
"""

import hashlib
import hmac
import secrets
from datetime import timedelta
from smtplib import SMTPException

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape
from rest_framework.exceptions import APIException

from paseo_erp.correo import conexion_prioritaria, remitente_verificacion

from .models import CodigoVerificacion, Usuario

REENVIO_ESPERA_SEGUNDOS = 60


class CodigoError(Exception):
    """Error de verificación que se devuelve al cliente como 400."""


class CodigoNoEnviado(APIException):
    """El correo con el código no salió (servidor de correo caído o cupo de envíos agotado)."""

    status_code = 503
    default_detail = "No pudimos enviarte el código por correo. Intenta de nuevo en unos minutos."
    default_code = "codigo_no_enviado"


def _hash(codigo: str) -> str:
    return hmac.new(settings.SECRET_KEY.encode(), codigo.encode(), hashlib.sha256).hexdigest()


def _html_codigo(nombre: str, intro: str, codigo: str) -> str:
    return f"""
<div style="font-family:Arial,Helvetica,sans-serif;background:#f7f9ff;padding:24px">
  <div style="max-width:440px;margin:auto;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e5e8ee">
    <div style="background:#00324b;padding:20px 24px">
      <span style="color:#f6be3b;font-weight:800;font-size:18px">PASEO ARANJUEZ 360</span>
    </div>
    <div style="padding:24px">
      <p style="color:#181c20;font-size:16px;margin:0 0 8px">Hola, <b>{escape(nombre)}</b>:</p>
      <p style="color:#41474d;font-size:15px;margin:0 0 20px">{escape(intro)}</p>
      <div style="background:#f1f4f9;border-radius:12px;padding:18px;text-align:center;
                  font-size:34px;letter-spacing:10px;font-weight:800;color:#00324b">{codigo}</div>
      <p style="color:#72787e;font-size:13px;margin:20px 0 0">
        Vence en {settings.CODIGO_VERIFICACION_MINUTOS} minutos.
        Si no fuiste tú, ignora este correo y cambia tu contraseña.
      </p>
    </div>
  </div>
</div>"""


def _enviar(usuario: Usuario, codigo: str, proposito: str):
    if proposito == CodigoVerificacion.Proposito.VERIFICAR_EMAIL:
        asunto = "Verifica tu correo - Paseo Aranjuez 360"
        intro = "Usa este código para verificar tu correo y activar tu cuenta:"
    elif proposito == CodigoVerificacion.Proposito.RECUPERAR:
        asunto = "Recupera tu contraseña - Paseo Aranjuez 360"
        intro = "Usa este código para crear una contraseña nueva:"
    else:
        asunto = "Tu código de acceso - Paseo Aranjuez 360"
        intro = "Usa este código para terminar de iniciar sesión:"
    send_mail(
        subject=asunto,
        message=(
            f"Hola, {usuario.first_name or usuario.username}:\n\n{intro}\n\n    {codigo}\n\n"
            f"Vence en {settings.CODIGO_VERIFICACION_MINUTOS} minutos. "
            "Si no fuiste tú, ignora este correo y cambia tu contraseña.\n"
        ),
        # Versión con diseño; los clientes de correo que no la soportan muestran el texto.
        html_message=_html_codigo(usuario.first_name or usuario.username, intro, codigo),
        from_email=remitente_verificacion(),
        connection=conexion_prioritaria(),
        recipient_list=[usuario.email],
    )
    from paseo_erp.correo import _es_demo

    es_demo = _es_demo(usuario.email)
    if settings.DEBUG or (es_demo and settings.CODIGOS_DEMO_EN_LOG):
        # Las cuentas de demo tienen correos que no existen: su código se ve en la terminal / logs.
        print(f"\n===== CÓDIGO DE VERIFICACIÓN para {usuario.email}: {codigo} =====\n", flush=True)


@transaction.atomic
def emitir_codigo(usuario: Usuario, proposito: str) -> CodigoVerificacion:
    usuario.codigos.filter(proposito=proposito, usado=False).update(usado=True)
    codigo = f"{secrets.randbelow(1_000_000):06d}"
    registro = CodigoVerificacion.objects.create(
        usuario=usuario,
        proposito=proposito,
        codigo_hash=_hash(codigo),
        expira_en=timezone.now() + timedelta(minutes=settings.CODIGO_VERIFICACION_MINUTOS),
    )
    try:
        _enviar(usuario, codigo, proposito)
    except (SMTPException, OSError):
        # La transacción revierte el código nuevo (y lo que la vista creó con él, como un registro): sin detalles
        # del proveedor en la respuesta. Los códigos anteriores siguen valiendo.
        raise CodigoNoEnviado() from None
    return registro


# Cada endpoint acepta solo sus propios códigos: un código para recuperar la contraseña no abre sesión.
PROPOSITOS_SESION = (CodigoVerificacion.Proposito.VERIFICAR_EMAIL, CodigoVerificacion.Proposito.LOGIN)


def _pendiente(desafio, propositos=None) -> CodigoVerificacion:
    consulta = CodigoVerificacion.objects.select_for_update().select_related("usuario").filter(
        desafio=desafio, usado=False
    )
    if propositos is not None:
        consulta = consulta.filter(proposito__in=propositos)
    registro = consulta.first()
    if registro is None or not registro.usuario.is_active:
        raise CodigoError("El código ya no es válido. Solicita uno nuevo.")
    return registro


@transaction.atomic
def reenviar_codigo(desafio) -> CodigoVerificacion:
    registro = _pendiente(desafio)
    espera = (registro.creado_en + timedelta(seconds=REENVIO_ESPERA_SEGUNDOS)) - timezone.now()
    if espera.total_seconds() > 0:
        raise CodigoError(f"Espera {int(espera.total_seconds()) + 1} segundos para pedir otro código.")
    return emitir_codigo(registro.usuario, registro.proposito)


def verificar_codigo(desafio, codigo: str, propositos=PROPOSITOS_SESION) -> Usuario:
    """Valida el código. Si es correcto lo consume y marca el correo como verificado
    (recibir el código prueba que el usuario controla ese correo)."""
    with transaction.atomic():
        registro = _pendiente(desafio, propositos)
        if registro.expira_en < timezone.now():
            registro.usado = True
            registro.save(update_fields=["usado"])
            raise CodigoError("El código venció. Solicita uno nuevo.")

        if not hmac.compare_digest(registro.codigo_hash, _hash(codigo)):
            registro.intentos += 1
            agotado = registro.intentos >= settings.CODIGO_VERIFICACION_INTENTOS
            registro.usado = agotado
            registro.save(update_fields=["intentos", "usado"])
            if agotado:
                mensaje = "Demasiados intentos. Solicita un código nuevo."
            else:
                restantes = settings.CODIGO_VERIFICACION_INTENTOS - registro.intentos
                mensaje = f"Código incorrecto. Te quedan {restantes} intento(s)."
            # El intento fallido debe quedar guardado: se lanza fuera del atomic.
            error = CodigoError(mensaje)
        else:
            error = None
            registro.usado = True
            registro.save(update_fields=["usado"])
            usuario = registro.usuario
            if not usuario.email_verificado:
                usuario.email_verificado = True
                usuario.save(update_fields=["email_verificado"])
    if error:
        raise error
    return usuario


def usuario_del_desafio(desafio, proposito) -> Usuario | None:
    """Dueño de un código pendiente (sin consumirlo), p. ej. para validar la contraseña nueva antes de gastar el código."""
    registro = CodigoVerificacion.objects.select_related("usuario").filter(
        desafio=desafio, usado=False, proposito=proposito
    ).first()
    return registro.usuario if registro else None
