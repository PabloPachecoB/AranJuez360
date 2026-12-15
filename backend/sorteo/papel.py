"""Tickets de papel del sorteo: los que la gente llenó a mano antes de tener la tarjeta digital.

1. El cliente entra con el enlace que le llega por WhatsApp (/sorteo/papel), crea o abre su tarjeta (así su correo
   o celular queda verificado) y escribe el número de su ticket de papel. Si no lo recuerda, deja un mensaje.
2. El Paseo puede cargar lo que dicen los papeles (planilla CSV hecha con las fotos). Si el papel trae el correo o el
   celular que esa cuenta verificó, el ticket se confirma solo; si no, queda para que el Paseo lo compare con la foto.
3. Al confirmarlo le llega un correo al cliente. Un número confirmado es de una sola persona por campaña.

Son aparte de los tickets S-000001...: no cambian su numeración ni la revisión de integridad.
"""

import csv
import io
import logging
import re

from django.conf import settings
from django.core.mail import EmailMultiAlternatives, get_connection
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.html import escape

from . import services
from .errores import SorteoError
from .models import Campania, CuentaFidelizacion, PapelCargado, TicketPapel
from .texto import correo_canonico

logger = logging.getLogger(__name__)

MAX_POR_CUENTA = 10  # pedidos por cuenta y campaña (una familia puede tener varios papeles)
MAX_FILAS_CSV = 5000
MAX_BYTES_CSV = 1024 * 1024
LISTA_ADMIN = 300
ENLACE_TARJETA = "https://paseoaranjuez360.tech/tarjeta/mi"


def normalizar_numero(valor: str) -> str:
    """El número tal como se compara: sin espacios ni signos, en mayúsculas y sin ceros a la izquierda."""
    limpio = re.sub(r"[^0-9A-Za-z]", "", valor or "").upper()
    if limpio.isdigit():
        limpio = limpio.lstrip("0") or "0"
    return limpio[:20]


def _campania_activa() -> Campania:
    campania = services.campania_activa()
    if campania is None:
        raise SorteoError("sin_campania", "No hay un sorteo activo en este momento.", 409)
    return campania


def datos_cliente(t: TicketPapel) -> dict:
    return {"id": t.pk, "numero": t.numero, "estado": t.estado, "mensaje": t.mensaje,
            "motivo": t.motivo if t.estado == TicketPapel.Estado.RECHAZADO else "", "creado_en": t.creado_en}


def de_la_cuenta(cuenta: CuentaFidelizacion, campania: Campania | None = None) -> list[TicketPapel]:
    campania = campania or services.campania_activa()
    if campania is None:
        return []
    return list(TicketPapel.objects.filter(cuenta=cuenta, campania=campania).order_by("creado_en"))


def _coincide(cuenta: CuentaFidelizacion, papel: PapelCargado | None) -> bool:
    """El papel trae un contacto que esta cuenta demostró que es suyo."""
    if papel is None:
        return False
    if papel.correo and cuenta.correo_verificado_en and correo_canonico(papel.correo) == cuenta.correo_canonico:
        return True
    celular = services.normalizar_celular(papel.celular) if papel.celular else None
    return bool(celular and cuenta.celular_verificado_en and celular == cuenta.celular)


def _confirmar(ticket: TicketPapel, *, actor=None, solo: bool = False) -> None:
    """Confirma dentro de la transacción del llamador (con la fila bloqueada) y avisa al confirmar."""
    ocupado = (TicketPapel.objects.filter(campania=ticket.campania, numero=ticket.numero,
                                          estado=TicketPapel.Estado.CONFIRMADO).exclude(pk=ticket.pk).exists())
    if ocupado:
        raise SorteoError("papel_ocupado", f"El ticket de papel {ticket.numero} ya está confirmado a otra persona.", 409)
    ticket.estado, ticket.motivo = TicketPapel.Estado.CONFIRMADO, ""
    ticket.revisado_en, ticket.revisado_por, ticket.confirmado_solo = timezone.now(), actor, solo
    try:
        with transaction.atomic():
            ticket.save(update_fields=["numero", "estado", "motivo", "revisado_en", "revisado_por", "confirmado_solo"])
    except IntegrityError:  # otra confirmación del mismo número ganó por milisegundos
        raise SorteoError("papel_ocupado", f"El ticket de papel {ticket.numero} ya está confirmado a otra persona.", 409)
    pk = ticket.pk
    transaction.on_commit(lambda: enviar_correo(pk))


def registrar(cuenta: CuentaFidelizacion, *, numero: str, mensaje: str) -> TicketPapel:
    """El titular dice que un ticket de papel es suyo, o deja un mensaje si no recuerda el número."""
    campania = _campania_activa()
    numero = normalizar_numero(numero)
    mensaje = " ".join((mensaje or "").split())[:500]
    if not numero and not mensaje:
        raise SorteoError("papel_vacio", "Escribe el número de tu ticket de papel o cuéntanos tu duda.", 400)
    with transaction.atomic():
        cuenta = CuentaFidelizacion.objects.select_for_update().get(pk=cuenta.pk)
        suyos = TicketPapel.objects.filter(cuenta=cuenta, campania=campania)
        if numero:
            previo = suyos.filter(numero=numero).exclude(estado=TicketPapel.Estado.RECHAZADO).first()
            if previo:
                return previo
        if suyos.count() >= MAX_POR_CUENTA:
            raise SorteoError("papel_tope", "Ya registraste muchos tickets de papel. Escríbenos en el Paseo.", 409)
        ticket = TicketPapel.objects.create(campania=campania, cuenta=cuenta, numero=numero, mensaje=mensaje)
        if numero:
            papel = PapelCargado.objects.filter(campania=campania, numero=numero).first()
            ajeno = (TicketPapel.objects.filter(campania=campania, numero=numero,
                                                estado=TicketPapel.Estado.CONFIRMADO).exclude(cuenta=cuenta).exists())
            if not ajeno and _coincide(cuenta, papel):
                _confirmar(ticket, solo=True)
    return ticket


# --- Panel del admin ---------------------------------------------------------------------------------------------

def _datos_papel(p: PapelCargado | None) -> dict | None:
    if p is None:
        return None
    return {"numero": p.numero, "nombre": p.nombre, "correo": p.correo, "celular": p.celular}


def datos_admin(t: TicketPapel, papeles: dict, ocupados: dict) -> dict:
    c = t.cuenta
    otro = ocupados.get(t.numero)
    return {
        **datos_cliente(t),
        "motivo": t.motivo,
        "confirmado_solo": t.confirmado_solo,
        "revisado_en": t.revisado_en,
        "cuenta": {"id": c.pk, "nombre": c.nombre_completo, "correo": c.correo, "celular": c.celular,
                   "correo_verificado": c.correo_verificado_en is not None,
                   "celular_verificado": c.celular_verificado_en is not None},
        # Lo que dice el papel (si se cargó), para compararlo con la persona.
        "papel": _datos_papel(papeles.get(t.numero)),
        # El número ya está confirmado a otra cuenta.
        "confirmado_a_otra": bool(otro and otro != c.pk),
    }


def lista_admin(estado: str | None) -> dict:
    campania = services.campania_activa()
    if campania is None:
        return {"results": [], "conteos": {}, "cargados": 0}
    qs = TicketPapel.objects.filter(campania=campania).select_related("cuenta")
    if estado in TicketPapel.Estado.values:
        qs = qs.filter(estado=estado)
    filas = list(qs.order_by("creado_en" if estado == TicketPapel.Estado.POR_CONFIRMAR else "-revisado_en")[:LISTA_ADMIN])
    numeros = {t.numero for t in filas if t.numero}
    papeles = {p.numero: p for p in PapelCargado.objects.filter(campania=campania, numero__in=numeros)}
    ocupados = dict(TicketPapel.objects.filter(campania=campania, numero__in=numeros,
                                               estado=TicketPapel.Estado.CONFIRMADO).values_list("numero", "cuenta"))
    conteos = {e: TicketPapel.objects.filter(campania=campania, estado=e).count() for e in TicketPapel.Estado.values}
    return {"results": [datos_admin(t, papeles, ocupados) for t in filas], "conteos": conteos,
            "cargados": PapelCargado.objects.filter(campania=campania).count()}


def confirmar(actor, pk: int, numero: str | None = None) -> TicketPapel:
    campania = _campania_activa()
    with transaction.atomic():
        ticket = (TicketPapel.objects.select_for_update().select_related("cuenta", "campania")
                  .filter(pk=pk, campania=campania).first())
        if ticket is None:
            raise SorteoError("no_encontrado", "Ese pedido ya no está.", 404)
        if ticket.estado != TicketPapel.Estado.POR_CONFIRMAR:
            raise SorteoError("papel_revisado", "Ese pedido ya fue revisado.", 409)
        if numero is not None and normalizar_numero(numero):
            ticket.numero = normalizar_numero(numero)
        if not ticket.numero:
            raise SorteoError("papel_sin_numero", "Escribe el número del ticket de papel para confirmarlo.", 400)
        _confirmar(ticket, actor=actor)
    return ticket


def rechazar(actor, pk: int, motivo: str) -> TicketPapel:
    campania = _campania_activa()
    with transaction.atomic():
        ticket = TicketPapel.objects.select_for_update().filter(pk=pk, campania=campania).first()
        if ticket is None:
            raise SorteoError("no_encontrado", "Ese pedido ya no está.", 404)
        if ticket.estado != TicketPapel.Estado.POR_CONFIRMAR:
            raise SorteoError("papel_revisado", "Ese pedido ya fue revisado.", 409)
        ticket.estado, ticket.motivo = TicketPapel.Estado.RECHAZADO, motivo[:200]
        ticket.revisado_en, ticket.revisado_por = timezone.now(), actor
        ticket.save(update_fields=["estado", "motivo", "revisado_en", "revisado_por"])
    return ticket


_COLUMNAS = {
    "numero": ("numero", "número", "nro", "n", "ticket", "numero de ticket", "número de ticket"),
    "nombre": ("nombre", "nombres", "nombre completo"),
    "apellidos": ("apellido", "apellidos"),
    "correo": ("correo", "email", "e-mail", "mail", "correo electronico", "correo electrónico"),
    "celular": ("celular", "telefono", "teléfono", "cel", "whatsapp"),
}


def _texto_csv(contenido: bytes) -> str:
    for codificacion in ("utf-8-sig", "cp1252"):  # Excel en Windows guarda en cp1252 si no se elige UTF-8
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            continue
    raise SorteoError("csv_invalido", "No pudimos leer el archivo. Guárdalo como «CSV UTF-8».", 400)


def cargar_csv(actor, archivo) -> dict:
    """Carga (o actualiza) lo que dicen los papeles. Columnas: número, nombre, apellidos, correo, celular.

    Después confirma solos los pedidos pendientes cuyo papel trae el contacto verificado de esa cuenta.
    """
    campania = _campania_activa()
    if archivo is None:
        raise SorteoError("csv_falta", "Elige el archivo CSV.", 400)
    if archivo.size > MAX_BYTES_CSV:
        raise SorteoError("csv_grande", "El archivo es muy grande (máximo 1 MB).", 400)
    texto = _texto_csv(archivo.read())
    primera = texto.splitlines()[0] if texto.strip() else ""
    separador = ";" if primera.count(";") > primera.count(",") else ","  # Excel en español usa «;»
    lector = csv.reader(io.StringIO(texto), delimiter=separador)
    encabezado = [(c or "").strip().lower() for c in next(lector, [])]
    indice = {}
    for campo, nombres in _COLUMNAS.items():
        for i, titulo in enumerate(encabezado):
            if titulo in nombres:
                indice[campo] = i
                break
    if "numero" not in indice:
        raise SorteoError("csv_sin_numero", "Falta la columna «numero» en la primera fila.", 400)

    def celda(fila, campo):
        i = indice.get(campo)
        return (fila[i] if i is not None and i < len(fila) else "").strip()

    cargados, errores, vistos = 0, [], set()
    with transaction.atomic():
        for linea, fila in enumerate(lector, start=2):
            if linea - 1 > MAX_FILAS_CSV:
                raise SorteoError("csv_largo", f"Máximo {MAX_FILAS_CSV} filas por archivo.", 400)
            if not any((c or "").strip() for c in fila):
                continue
            numero = normalizar_numero(celda(fila, "numero"))
            if not numero:
                errores.append({"fila": linea, "error": "Sin número de ticket."})
                continue
            if numero in vistos:
                errores.append({"fila": linea, "error": f"El número {numero} está repetido en el archivo."})
                continue
            vistos.add(numero)
            nombre = " ".join(f"{celda(fila, 'nombre')} {celda(fila, 'apellidos')}".split())[:160]
            PapelCargado.objects.update_or_create(
                campania=campania, numero=numero,
                defaults={"nombre": nombre, "correo": celda(fila, "correo")[:254],
                          "celular": celda(fila, "celular")[:20], "cargado_por": actor},
            )
            cargados += 1
        confirmados = 0
        pendientes = (TicketPapel.objects.select_for_update().select_related("cuenta", "campania")
                      .filter(campania=campania, estado=TicketPapel.Estado.POR_CONFIRMAR, numero__in=vistos))
        papeles = {p.numero: p for p in PapelCargado.objects.filter(campania=campania, numero__in=vistos)}
        for ticket in pendientes:
            ajeno = (TicketPapel.objects.filter(campania=campania, numero=ticket.numero,
                                                estado=TicketPapel.Estado.CONFIRMADO).exists())
            if not ajeno and _coincide(ticket.cuenta, papeles.get(ticket.numero)):
                _confirmar(ticket, solo=True)
                confirmados += 1
    return {"cargados": cargados, "errores": errores[:100], "total_errores": len(errores),
            "confirmados_solos": confirmados}


# --- Correo al cliente -------------------------------------------------------------------------------------------

def _html(nombre: str, campania: Campania, numero: str, enlace: str) -> str:
    return f"""
<div style="font-family:Arial,Helvetica,sans-serif;background:#f7f9ff;padding:24px">
  <div style="max-width:440px;margin:auto;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid #e5e8ee">
    <div style="background:#00324b;padding:20px 24px">
      <span style="color:#f6be3b;font-weight:800;font-size:18px">PASEO ARANJUEZ 360</span>
    </div>
    <div style="padding:24px">
      <p style="color:#181c20;font-size:16px;margin:0 0 8px">Hola, <b>{escape(nombre)}</b>:</p>
      <p style="color:#41474d;font-size:15px;margin:0 0 16px">
        Confirmamos tu ticket de papel para <b>{escape(campania.nombre)}</b>:
      </p>
      <div style="text-align:center">
        <div style="display:inline-block;padding:10px 14px;border-radius:10px;background:#f1f4f9;
          font-family:monospace;font-size:20px;font-weight:800;color:#00324b">Papel N° {escape(numero)}</div>
      </div>
      <p style="color:#41474d;font-size:15px;margin:20px 0 0">
        Ya está registrado a tu nombre. Guarda también tu ticket de papel.
        Desde tu tarjeta digital puedes sumar más tickets con tus compras y guardarla en Google o Apple Wallet.
      </p>
      <p style="text-align:center;margin:20px 0 0">
        <a href="{escape(enlace)}" style="display:inline-block;background:#00324b;color:#ffffff;text-decoration:none;
          padding:12px 20px;border-radius:10px;font-weight:700">Ver mi tarjeta</a>
      </p>
    </div>
  </div>
</div>"""


def enviar_correo(pk: int) -> None:
    """Aviso al cliente: solo a un correo verificado por su titular, y solo si sigue confirmado."""
    ticket = (TicketPapel.objects.select_related("cuenta", "campania")
              .filter(pk=pk, estado=TicketPapel.Estado.CONFIRMADO,
                      cuenta__estado=CuentaFidelizacion.Estado.ACTIVA, cuenta__correo_verificado_en__isnull=False)
              .first())
    if ticket is None or not ticket.cuenta.correo:
        return
    cuenta, campania = ticket.cuenta, ticket.campania
    enlace = ENLACE_TARJETA
    try:
        correo = EmailMultiAlternatives(
            subject=f"Tu ticket de papel N° {ticket.numero} está confirmado - Paseo Aranjuez",
            body=(f"Hola, {cuenta.primer_nombre}:\n\nConfirmamos tu ticket de papel N° {ticket.numero} para "
                  f"{campania.nombre}. Ya está registrado a tu nombre.\n\nGuarda también tu ticket de papel. "
                  f"Tu tarjeta digital: {enlace}\n"),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[cuenta.correo],
            connection=get_connection(timeout=12),
        )
        correo.attach_alternative(_html(cuenta.primer_nombre, campania, ticket.numero, enlace), "text/html")
        correo.send(fail_silently=False)
    except Exception as exc:  # el ticket ya está confirmado: un correo que no sale no lo cambia
        logger.warning("No se pudo enviar el correo del ticket de papel %s (%s)", pk, type(exc).__name__)
