"""Cambia las reglas de tickets del sorteo en curso y recalcula lo acumulado. Se usa una sola vez por decisión.

    python manage.py cambiar_bs_por_ticket 300 --minimo 50 --prefijo N --motivo "Reunión campaña navideña"
    python manage.py cambiar_bs_por_ticket 300 --minimo 50 --prefijo N --motivo "..." --confirmar

Basado en el comando del PR #66 (Alan). Las reglas de un sorteo lanzado no se cambian desde el panel (para otra
estrategia, otro sorteo, que empieza en 0). Este comando es la excepción acordada: conserva las compras del sorteo
y, como los tickets salen de `total ÷ Bs por ticket` con el sobrante guardado, todo lo acumulado se recalcula
(Bs 730 con 300 = 2 tickets y Bs 130 a favor). También emite o anula los tickets numerados de cada cliente.
Queda en el historial del sorteo quién lo cambió, de cuánto a cuánto y por qué, y los pases de Wallet se ponen
en cola para mostrar la cifra nueva.

Sin `--confirmar` solo muestra qué cambiaría.
"""

import re
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Min

from sorteo import tickets
from sorteo.models import Campania, CompraSorteo, CuentaFidelizacion, EventoCampania, PaseWallet

_EN_CURSO = (Campania.Estado.ACTIVA, Campania.Estado.PAUSADA)


def _monto(valor, nombre: str, *, cero: bool = False) -> Decimal:
    try:
        monto = Decimal(str(valor).replace(",", "."))
    except (InvalidOperation, ValueError):
        raise CommandError(f"{nombre} debe ser un número, por ejemplo 300.")
    minimo_ok = monto >= 0 if cero else monto > 0
    if not monto.is_finite() or not minimo_ok or monto > Decimal("100000") or monto != monto.quantize(Decimal("0.01")):
        raise CommandError(f"{nombre} debe ser {'cero o más' if cero else 'mayor que cero'}, con hasta 2 decimales.")
    return monto


class Command(BaseCommand):
    help = "Cambia los Bs por ticket (y opcionalmente el mínimo y la letra) del sorteo en curso y recalcula todo."

    def add_arguments(self, parser):
        parser.add_argument("bs_por_ticket", help="Bs de compras por cada ticket, por ejemplo 300.")
        parser.add_argument("--minimo", help="Monto mínimo por factura, por ejemplo 50 (sin cambiar si se omite).")
        parser.add_argument("--prefijo", help="Letra de los tickets (1 a 3 letras), por ejemplo N.")
        parser.add_argument("--motivo", required=True, help="Por qué se cambia (queda en el historial del sorteo).")
        parser.add_argument("--sin-correo", action="store_true", help="No avisar por correo los tickets nuevos.")
        parser.add_argument("--confirmar", action="store_true", help="Aplicar el cambio (sin esto solo lo muestra).")

    def handle(self, *args, bs_por_ticket, minimo=None, prefijo=None, motivo, sin_correo=False, confirmar=False,
               **opciones):
        nuevo = _monto(bs_por_ticket, "Los Bs por ticket")
        minimo = _monto(minimo, "El mínimo por factura", cero=True) if minimo is not None else None
        if prefijo is not None:
            prefijo = prefijo.strip().upper()
            if not re.fullmatch(r"[A-Z]{1,3}", prefijo):
                raise CommandError("La letra de los tickets debe ser de 1 a 3 letras, por ejemplo N.")
        motivo = (motivo or "").strip()
        if len(motivo) < 5:
            raise CommandError("Escribe el motivo del cambio (al menos 5 letras).")
        with transaction.atomic():
            campania = Campania.objects.select_for_update().filter(estado__in=_EN_CURSO).order_by("-creada_en").first()
            if campania is None:
                raise CommandError("No hay un sorteo activo ni en pausa: crea uno nuevo con la regla que corresponda.")
            cambios = {"bs_por_punto": (campania.bs_por_punto, nuevo)}
            if minimo is not None:
                cambios["monto_minimo_compra"] = (campania.monto_minimo_compra, minimo)
            if prefijo is not None:
                if campania.ultimo_ticket and prefijo != campania.prefijo_ticket:
                    raise CommandError("Ya hay tickets emitidos con la letra "
                                       f"{campania.prefijo_ticket}: no se puede cambiar.")
                cambios["prefijo_ticket"] = (campania.prefijo_ticket, prefijo)
            cambios = {k: v for k, v in cambios.items() if v[0] != v[1]}
            clientes = list(
                CompraSorteo.objects.filter(campania=campania, estado=CompraSorteo.Estado.APROBADA)
                .values("cuenta").annotate(primera=Min("aprobada_en")).order_by("primera", "cuenta")
                .values_list("cuenta", flat=True)
            )
            texto = ", ".join(f"{k}: {a} → {b}" for k, (a, b) in cambios.items()) or "sin cambios de regla"
            self.stdout.write(f"Sorteo «{campania.nombre}»: {texto}. "
                              f"Se recalculan los tickets de {len(clientes)} cliente(s).")
            if not confirmar:
                self.stdout.write("No se cambió nada. Agrega --confirmar para aplicarlo.")
                return
            if cambios:
                # `update` a propósito: el modelo bloquea estos campos en un sorteo lanzado (ver Campania).
                Campania.objects.filter(pk=campania.pk).update(**{k: b for k, (_, b) in cambios.items()})
                for k, (_, b) in cambios.items():
                    setattr(campania, k, b)
                EventoCampania.objects.create(
                    campania=campania, tipo=EventoCampania.Tipo.REGLA_CAMBIADA, detalle=f"{texto}: {motivo}"[:300],
                )
            # Tickets numerados: en el orden en que cada cliente compró por primera vez.
            nuevos = 0
            cuentas = CuentaFidelizacion.objects.in_bulk(clientes)
            for pk in clientes:
                nuevos += len(tickets.sincronizar(cuentas[pk], campania, avisar=not sin_correo))
            # Todos los pases muestran «te faltan Bs X»: el trabajador de Wallet los republica por tandas.
            en_cola = (PaseWallet.objects.exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR)
                       .update(estado_sync=PaseWallet.Sync.PENDIENTE))
            validos = campania.tickets.filter(estado="VALIDO").aggregate(n=Count("pk"))["n"]
        self.stdout.write(self.style.SUCCESS(
            f"Listo. {nuevos} ticket(s) nuevo(s); {validos} válidos en total. "
            f"{en_cola} pase(s) de Wallet en cola para actualizarse."))
