"""Pantalla «Pases Wallet» del admin del Paseo: el estado de cada tarjeta guardada en Google/Apple Wallet y
reintentar las que fallaron. Nunca llama a Google en la petición: reintentar solo las devuelve a la cola, y el
trabajador `sincronizar_pases --continuo` las publica (regla 6)."""
from django.db.models import Q

from . import campanias
from .errores import SorteoError
from .models import PaseWallet

POR_PAGINA = 50
ESTADOS = set(PaseWallet.Sync.values) - {PaseWallet.Sync.SIN_EMITIR}


def listar(estado: str = "", plataforma: str = "", q: str = "", pagina: int = 1) -> dict:
    pases = PaseWallet.objects.exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR).select_related("cuenta")
    if estado in ESTADOS:
        pases = pases.filter(estado_sync=estado)
    if plataforma in PaseWallet.Plataforma.values:
        pases = pases.filter(plataforma=plataforma)
    q = (q or "").strip()[:80]
    if q:
        pases = pases.filter(Q(cuenta__nombres__icontains=q) | Q(cuenta__apellidos__icontains=q)
                             | Q(cuenta__correo__icontains=q) | Q(cuenta__codigos__codigo__iexact=q)).distinct()
    total = pases.count()
    paginas = max(1, -(-total // POR_PAGINA))
    pagina = min(max(1, pagina), paginas)
    filas = pases.order_by("-actualizado_en", "-pk")[(pagina - 1) * POR_PAGINA: pagina * POR_PAGINA]
    return {
        "resumen": campanias.resumen_pases(),
        "total": total,
        "pagina": pagina,
        "paginas": paginas,
        "resultados": [{
            "id": p.pk,
            "cuenta_id": p.cuenta_id,
            "nombre": p.cuenta.nombre_completo,
            "plataforma": p.plataforma,
            "estado": p.estado_sync,
            "sincronizado_en": p.sincronizado_en.isoformat() if p.sincronizado_en else None,
            "intentos": p.intentos,
            # El error que respondió Google/Apple, recortado: sirve para saber si es un dato o una caída de ellos.
            "error": p.ultimo_error[:160] if p.estado_sync == PaseWallet.Sync.ERROR else "",
            # En cola tras un fallo pasajero de Google: a qué hora se reintenta solo.
            "proximo_intento": (p.proximo_intento.isoformat()
                                if p.estado_sync == PaseWallet.Sync.PENDIENTE and p.proximo_intento else None),
        } for p in filas],
    }


def reintentar(pase_id: int) -> str:
    """Devuelve a la cola un pase con error (o pendiente que se quedó). Uno al día no se toca."""
    pase = PaseWallet.objects.filter(pk=pase_id).exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR).first()
    if pase is None:
        raise SorteoError("pase_no_existe", "No se encontró ese pase.", 404)
    if pase.estado_sync == PaseWallet.Sync.ERROR:
        PaseWallet.objects.filter(pk=pase.pk).update(estado_sync=PaseWallet.Sync.PENDIENTE, fallos_seguidos=0,
                                                     proximo_intento=None)
        return PaseWallet.Sync.PENDIENTE
    return pase.estado_sync
