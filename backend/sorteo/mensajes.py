"""Mensajes del Paseo a todas las tarjetas con Wallet («Faltan 3 días para el sorteo»).

- El admin lo escribe en el panel; la petición solo lo deja en cola. Lo envía el trabajador de Wallet
  (`sincronizar_pases --continuo`) por tandas, al ritmo de WALLET_GOOGLE_POR_SEGUNDO y respetando los 429.
- Google: se agrega al pase con aviso en el teléfono si al pase le queda cupo hoy (3 cada 24 h); si no, llega
  igual pero en silencio. Apple: va en el reverso del pase y el iPhone lo muestra al actualizarlo.
- Un mensaje a la vez: así nadie recibe dos avisos seguidos por error y el cupo de Google rinde.
"""

import logging
import re
import time

from django.db import transaction
from django.utils import timezone
from requests import RequestException

from fidelizacion.wallet_google import WalletErrorAPI, WalletNoConfigurado, cargar_config

from . import pase as pases
from .errores import SorteoError
from .models import CuentaFidelizacion, MensajeClientes, PaseWallet

logger = logging.getLogger(__name__)

TITULO_MIN, TITULO_MAX = 3, 40
TEXTO_MIN, TEXTO_MAX = 5, 300
HISTORIAL = 20
_EN_CURSO = (MensajeClientes.Estado.EN_COLA, MensajeClientes.Estado.ENVIANDO)


def _pases(plataforma):
    """Pases emitidos de tarjetas activas (una bloqueada o dada de baja no recibe mensajes)."""
    return (PaseWallet.objects.filter(plataforma=plataforma, cuenta__estado=CuentaFidelizacion.Estado.ACTIVA)
            .exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR))


def alcance() -> dict:
    """A cuántas tarjetas llegaría un mensaje ahora."""
    return {"google": _pases(PaseWallet.Plataforma.GOOGLE).count(),
            "apple": _pases(PaseWallet.Plataforma.APPLE).count()}


def _limpio(valor, minimo: int, maximo: int, nombre: str) -> str:
    texto = re.sub(r"\s+", " ", str(valor or "")).strip()
    if len(texto) < minimo:
        raise SorteoError("mensaje_invalido", f"Escribe {nombre} (al menos {minimo} letras).", 400)
    if len(texto) > maximo:
        raise SorteoError("mensaje_invalido", f"{nombre.capitalize()}: como mucho {maximo} letras.", 400)
    if "<" in texto or ">" in texto:
        raise SorteoError("mensaje_invalido", "Escribe solo texto, sin los signos < y >.", 400)
    return texto


def crear(actor, titulo, texto) -> MensajeClientes:
    titulo = _limpio(titulo, TITULO_MIN, TITULO_MAX, "el título")
    texto = _limpio(texto, TEXTO_MIN, TEXTO_MAX, "el mensaje")
    with transaction.atomic():
        # Doble clic: la segunda petición espera a la primera (bloqueo de la fila del admin) y ya ve su mensaje.
        if actor is not None and getattr(actor, "pk", None):
            type(actor).objects.select_for_update().filter(pk=actor.pk).first()
        if MensajeClientes.objects.filter(estado__in=_EN_CURSO).exists():
            raise SorteoError("mensaje_en_curso", "Hay un mensaje enviándose. Espera a que termine para mandar otro.",
                              409)
        cuantos = alcance()
        if not cuantos["google"] and not cuantos["apple"]:
            raise SorteoError("sin_tarjetas", "Todavía nadie guardó su tarjeta en Wallet.", 409)
        mensaje = MensajeClientes.objects.create(titulo=titulo, texto=texto, creado_por=actor,
                                                 total=cuantos["google"])
        # Apple: el mensaje va en el pase; la cola avisa a cada iPhone que lo baje de nuevo.
        _pases(PaseWallet.Plataforma.APPLE).update(estado_sync=PaseWallet.Sync.PENDIENTE, proximo_intento=None)
        if not cuantos["google"]:
            mensaje.estado, mensaje.terminado_en = MensajeClientes.Estado.TERMINADO, timezone.now()
            mensaje.save(update_fields=["estado", "terminado_en"])
    return mensaje


def a_dict(m: MensajeClientes) -> dict:
    return {
        "id": m.pk, "titulo": m.titulo, "texto": m.texto, "estado": m.estado,
        "creado_en": m.creado_en.isoformat(), "terminado_en": m.terminado_en.isoformat() if m.terminado_en else None,
        "creado_por": (m.creado_por.get_full_name().strip() or "Administración") if m.creado_por else "",
        "total": m.total, "enviados": m.enviados, "con_aviso": m.con_aviso, "errores": m.errores,
    }


def listar() -> dict:
    historial = MensajeClientes.objects.select_related("creado_por").order_by("-creado_en")[:HISTORIAL]
    return {"alcance": alcance(), "limites": {"titulo": TITULO_MAX, "texto": TEXTO_MAX},
            "mensajes": [a_dict(m) for m in historial]}


def _agregar(cliente, pase: PaseWallet, mensaje: MensajeClientes, avisar: bool) -> None:
    cliente.agregar_mensaje(pase.pase_id, pases.mensaje_id_google(mensaje), mensaje.titulo, mensaje.texto,
                            avisar=avisar)


def procesar(lote: int = 100, por_segundo: float = 0) -> int:
    """Envía el mensaje en curso a la siguiente tanda de pases de Google. Devuelve cuántos pases recorrió.

    Si Google pide esperar (429) guarda hasta dónde llegó y lanza GoogleSaturado: el trabajador pausa y sigue.
    """
    mensaje = MensajeClientes.objects.filter(estado__in=_EN_CURSO).order_by("creado_en").first()
    if mensaje is None:
        return 0
    if mensaje.estado == MensajeClientes.Estado.EN_COLA:
        mensaje.estado = MensajeClientes.Estado.ENVIANDO
        mensaje.save(update_fields=["estado"])
    tanda = list(_pases(PaseWallet.Plataforma.GOOGLE).filter(pk__gt=mensaje.ultimo_pase_id).order_by("pk")[:lote])
    if not tanda:
        mensaje.estado, mensaje.terminado_en = MensajeClientes.Estado.TERMINADO, timezone.now()
        mensaje.save(update_fields=["estado", "terminado_en"])
        return 0
    try:
        cliente = pases._cliente(cargar_config())
    except WalletNoConfigurado as exc:
        logger.warning("Mensaje %s en espera: Google Wallet sin configurar (%s)", mensaje.pk, exc)
        return 0

    intervalo = 1 / por_segundo if por_segundo > 0 else 0
    try:
        for p in tanda:
            inicio = time.monotonic()
            ahora = timezone.now()
            avisos = pases.avisos_recientes(p, ahora)
            avisar = len(avisos) < pases.AVISOS_GOOGLE_POR_DIA
            try:
                try:
                    _agregar(cliente, p, mensaje, avisar)
                except WalletErrorAPI as exc:
                    if not (exc.limite_de_google and avisar):
                        raise
                    avisar = False  # quizá era el cupo de avisos de ese pase: va sin sonido
                    _agregar(cliente, p, mensaje, avisar)
            except WalletErrorAPI as exc:
                if exc.limite_de_google:
                    raise pases.GoogleSaturado(pases._espera_cola(1, exc.reintentar_en)) from exc
                logger.warning("Mensaje %s no llegó al pase %s: %s", mensaje.pk, p.pase_id, exc)
                mensaje.errores += 1
            except RequestException as exc:
                logger.warning("Mensaje %s no llegó al pase %s: %s", mensaje.pk, p.pase_id, exc)
                mensaje.errores += 1
            else:
                mensaje.enviados += 1
                if avisar:
                    mensaje.con_aviso += 1
                    avisos.append(ahora.isoformat())
                    PaseWallet.objects.filter(pk=p.pk).update(avisos_google=avisos)
            mensaje.ultimo_pase_id = p.pk
            if intervalo:
                time.sleep(max(0.0, intervalo - (time.monotonic() - inicio)))
    finally:
        # También si Google pidió esperar: el siguiente turno sigue desde aquí, sin repetir a nadie.
        mensaje.save(update_fields=["enviados", "con_aviso", "errores", "ultimo_pase_id"])
    return len(tanda)
