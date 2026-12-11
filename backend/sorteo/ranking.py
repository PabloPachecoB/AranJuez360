"""Ranking del sorteo: quién tiene más puntos en una campaña. El primero del ranking es el ganador.

Orden (en la base, estable):
1. Más puntos. Como puntos = floor(monto / Bs por punto), ordenar por monto aprobado de mayor a menor ya deja
   primero a quien tiene más puntos y, con los mismos puntos, a quien compró más.
2. Mismo monto: gana quien llegó primero (su última compra aprobada es la más antigua).
3. Por último, la cuenta más antigua (orden fijo; nunca cambia entre recargas).

Solo cuentan compras APROBADAS de esa campaña (las devueltas no). Solo para el admin del Paseo.
"""
from decimal import ROUND_FLOOR, Decimal

from django.db.models import Count, F, IntegerField, Max, OuterRef, Q, Subquery, Sum, Value, Window
from django.db.models.functions import Coalesce, RowNumber

from .errores import SorteoError
from .identidad import clave_cedula
from .models import (Campania, CodigoTarjeta, CompraSorteo, CuentaFidelizacion, EventoAuditoria, FacturaEnviada,
                     TicketSorteo)

TAMANO_PAGINA = 10
DESEMPATE = ("Gana quien tiene más puntos. Con los mismos puntos, quien compró más; con el mismo monto, "
             "quien llegó primero.")


def campanias_con_ranking():
    """Campañas lanzadas (las que pueden tener compras), la más reciente primero."""
    return Campania.objects.exclude(estado=Campania.Estado.BORRADOR).order_by(
        F("lanzada_en").desc(nulls_last=True), "-creada_en", "-pk")


def elegir_campania(valor) -> Campania | None:
    lista = campanias_con_ranking()
    if valor:
        try:
            return lista.get(pk=int(valor))
        except (ValueError, Campania.DoesNotExist):
            raise SorteoError("campania_no_existe", "Esa campaña no existe o todavía es un borrador.", 404) from None
    en_curso = lista.filter(estado__in=[Campania.Estado.ACTIVA, Campania.Estado.PAUSADA]).first()
    return en_curso or lista.first()


def _base(campania: Campania):
    aprobadas = Q(compras__campania=campania, compras__estado=CompraSorteo.Estado.APROBADA)
    codigo = CodigoTarjeta.objects.filter(cuenta=OuterRef("pk"), activo=True).values("codigo")[:1]
    # Tickets VÁLIDOS guardados (no calculados): así el ranking muestra lo que de verdad entra al sorteo.
    tickets = (TicketSorteo.objects.filter(cuenta=OuterRef("pk"), campania=campania, estado=TicketSorteo.Estado.VALIDO)
               .order_by().values("cuenta").annotate(n=Count("pk")).values("n")[:1])
    orden = [F("total").desc(), F("ultima").asc(), F("pk").asc()]
    # Una cuenta bloqueada (p. ej. por fraude) no compite: no aparece ni puede salir ganadora.
    # Una dada de baja deja los sorteos en curso; en uno ya cerrado el resultado no cambia (sale sin sus datos).
    fuera = [CuentaFidelizacion.Estado.BLOQUEADA]
    if campania.estado != Campania.Estado.CERRADA:
        fuera.append(CuentaFidelizacion.Estado.BAJA)
    return (CuentaFidelizacion.objects.exclude(estado__in=fuera)
            .annotate(total=Sum("compras__monto", filter=aprobadas), ultima=Max("compras__aprobada_en", filter=aprobadas))
            .filter(total__gt=0)
            .annotate(puesto=Window(RowNumber(), order_by=orden), codigo=Subquery(codigo),
                      tickets_validos=Coalesce(Subquery(tickets, output_field=IntegerField()), Value(0)))
            .order_by(*orden))


def _bs(valor: Decimal) -> str:
    return str(Decimal(valor).quantize(Decimal("0.01")))


def _puntos(total: Decimal, bs: Decimal) -> tuple[int, Decimal]:
    puntos = int((total / bs).to_integral_value(rounding=ROUND_FLOOR))
    return puntos, total - bs * puntos


def _buscar(base, q: str) -> list[tuple[int, int]]:
    """(cuenta, puesto real) de quienes coinciden con la búsqueda, en el orden del ranking."""
    # Sin tope: con un tope, una búsqueda común («gmail») dejaba fuera a gente al azar, incluso al primero.
    coinciden = set(CuentaFidelizacion.objects.filter(
        Q(nombres__icontains=q) | Q(apellidos__icontains=q) | Q(correo__icontains=q) | Q(celular__icontains=q)
        | Q(codigos__codigo=q.upper(), codigos__activo=True) | Q(cedula_clave=clave_cedula(q) or "-"),
    ).values_list("pk", flat=True).distinct())
    if not coinciden:
        return []
    return [(pk, puesto) for puesto, pk in enumerate(base.values_list("pk", flat=True).iterator(), start=1)
            if pk in coinciden]


def _puesto_real(base, cuenta_id: int) -> int | None:
    """Puesto en toda la campaña. Filtrar `base` por una cuenta recalcula la ventana y siempre daría 1."""
    for puesto, pk in enumerate(base.values_list("pk", flat=True).iterator(), start=1):
        if pk == cuenta_id:
            return puesto
    return None


def fila(cuenta, campania: Campania) -> dict:
    puntos, sobrante = _puntos(cuenta.total, campania.bs_por_punto)
    return {
        "id": cuenta.pk,
        "puesto": cuenta.puesto,
        "nombre": cuenta.nombre_completo,
        "correo": cuenta.correo,
        "celular": cuenta.celular,
        "codigo": cuenta.codigo or "",
        "puntos": puntos,
        "participaciones": puntos,
        # Tickets válidos guardados. Si no coinciden con los puntos, algo quedó sin sincronizar: se señala.
        "tickets": getattr(cuenta, "tickets_validos", puntos),
        "monto": _bs(cuenta.total),
        "sobrante": _bs(sobrante),
        "ultima_compra": cuenta.ultima.isoformat() if cuenta.ultima else None,
    }


def datos_campania(c: Campania) -> dict:
    return {"id": c.pk, "nombre": c.nombre, "estado": c.estado, "bs_por_punto": str(c.bs_por_punto),
            "fecha_sorteo": c.fecha_sorteo.isoformat() if c.fecha_sorteo else None}


def ranking(campania_id=None, q: str = "", pagina=1) -> dict:
    campania = elegir_campania(campania_id)
    campanias = [datos_campania(c) for c in campanias_con_ranking()]
    if campania is None:
        return {"campanias": [], "campania": None, "resultados": [], "total": 0, "pagina": 1, "paginas": 1,
                "resumen": {"participantes": 0, "puntos": 0, "monto": "0"}, "ganador": None,
                "empate_en_puntos": False, "desempate": DESEMPATE}

    base = _base(campania)
    # Resumen de toda la campaña (no de la búsqueda): participantes, puntos y monto.
    participantes, puntos_totales, monto = 0, 0, Decimal("0")
    for total in base.values_list("total", flat=True).iterator():
        participantes += 1
        puntos_totales += _puntos(total, campania.bs_por_punto)[0]
        monto += total
    primeros = [fila(c, campania) for c in base[:2]]

    q = (q or "").strip()
    encontrados = _buscar(base, q) if q else None
    total = len(encontrados) if q else participantes
    paginas = max(1, -(-total // TAMANO_PAGINA))
    try:
        pagina = min(max(1, int(pagina)), paginas)
    except (TypeError, ValueError):
        pagina = 1
    inicio = (pagina - 1) * TAMANO_PAGINA
    if q:
        pagina_actual = encontrados[inicio:inicio + TAMANO_PAGINA]
        por_id = {c.pk: c for c in base.filter(pk__in=[pk for pk, _ in pagina_actual])}
        resultados = []
        for pk, puesto in pagina_actual:
            cuenta = por_id[pk]
            cuenta.puesto = puesto  # el filtro recalcula la ventana: se usa el puesto real de toda la campaña
            resultados.append(fila(cuenta, campania))
    else:
        resultados = [fila(c, campania) for c in base[inicio:inicio + TAMANO_PAGINA]]
    return {
        "campanias": campanias,
        "campania": datos_campania(campania),
        "resultados": resultados,
        "total": total,
        "pagina": pagina,
        "paginas": paginas,
        "resumen": {"participantes": participantes, "puntos": puntos_totales, "monto": _bs(monto)},
        # El ganador es oficial cuando el sorteo cerró; mientras tanto es quien va primero.
        # Sin puntos no hay participación: con 0 puntos nadie gana.
        "ganador": (primeros[0] if primeros and primeros[0]["puntos"] >= 1
                    and campania.estado == Campania.Estado.CERRADA else None),
        "empate_en_puntos": len(primeros) == 2 and primeros[0]["puntos"] == primeros[1]["puntos"],
        "desempate": DESEMPATE,
    }


def ficha(cuenta_id: int, campania_id=None) -> dict:
    """Participante en una campaña: sus datos, su puesto y todas sus compras (también las devueltas)."""
    campania = elegir_campania(campania_id)
    cuenta = CuentaFidelizacion.objects.filter(pk=cuenta_id).first()
    if campania is None or cuenta is None:
        raise SorteoError("participante_no_existe", "No se encontró ese participante.", 404)
    base = _base(campania)
    en_ranking = base.filter(pk=cuenta.pk).first()
    if en_ranking is not None:
        en_ranking.puesto = _puesto_real(base, cuenta.pk)
        participante = fila(en_ranking, campania)
    else:  # participó, pero todas sus compras se devolvieron: puntos 0, sin puesto
        codigo = cuenta.codigos.filter(activo=True).values_list("codigo", flat=True).first() or ""
        participante = {"id": cuenta.pk, "puesto": None, "nombre": cuenta.nombre_completo, "correo": cuenta.correo,
                        "celular": cuenta.celular, "codigo": codigo, "puntos": 0, "participaciones": 0,
                        "tickets": TicketSorteo.objects.filter(cuenta=cuenta, campania=campania,
                                                               estado=TicketSorteo.Estado.VALIDO).count(),
                        "monto": "0.00", "sobrante": "0.00", "ultima_compra": None}
    compras = (CompraSorteo.objects.filter(cuenta=cuenta, campania=campania)
               .select_related("empresa", "aprobada_por__empresa", "devuelta_por__empresa").order_by("-aprobada_en", "-pk"))
    if cuenta.estado == CuentaFidelizacion.Estado.BAJA and not compras:
        raise SorteoError("participante_no_existe", "No se encontró ese participante.", 404)
    from .cuentas_admin import identidad
    participante.update(identidad(cuenta))
    from .services import estado_pases  # evita la importación circular services ↔ ranking
    from .tickets import de_la_cuenta

    eventos = cuenta.eventos.exclude(tipo=EventoAuditoria.Tipo.RESOLUCION).select_related("actor__empresa")[:30]
    return {
        "campania": datos_campania(campania),
        "participante": participante,
        "tickets": de_la_cuenta(cuenta, campania),
        "envios": [{
            "id": e.pk, "nit_emisor": e.nit_emisor, "cuf": e.cuf, "comprobante": e.comprobante,
            "monto": str(e.monto), "fecha_factura": e.fecha_factura.isoformat(), "estado": e.estado,
            "enviada_en": e.enviada_en.isoformat(), "revisada_por": _persona(e.revisada_por),
            "motivo_rechazo": e.motivo_rechazo, "tiene_foto": bool(e.foto),
        } for e in FacturaEnviada.objects.filter(cuenta=cuenta, campania=campania)
          .select_related("revisada_por__empresa").order_by("-enviada_en", "-pk")[:100]],
        "cuenta": {
            "estado": cuenta.estado,
            "pases": estado_pases(cuenta),
            # Lo que se hizo con esta tarjeta (sin las consultas en caja, que son muchas): para el admin y el sorteo.
            "auditoria": [{"tipo": e.tipo, "texto": e.get_tipo_display(), "detalle": e.detalle,
                           "actor": _persona(e.actor), "fecha": e.creado_en.isoformat()} for e in eventos],
        },
        "compras": [{
            "id": c.pk,
            "local": c.origen,
            "fecha": c.aprobada_en.isoformat(),
            "comprobante": c.comprobante,
            "nit_emisor": c.nit_emisor,
            "cuf": c.cuf,
            "fecha_factura": c.fecha_factura.isoformat() if c.fecha_factura else None,
            "monto": str(c.monto),
            "estado": c.estado,
            "tiene_foto": bool(c.foto),
            "aprobada_por": _persona(c.aprobada_por),
            "devuelta_por": _persona(c.devuelta_por),
            "motivo_devolucion": c.motivo_devolucion,
        } for c in compras],
    }


def _persona(usuario) -> str | None:
    """Quién registró o devolvió: su nombre. Sin nombre cargado, «Caja de <local>»; nunca el correo completo."""
    if usuario is None:
        return None
    nombre = usuario.get_full_name().strip()
    if nombre:
        return nombre
    empresa = getattr(usuario, "empresa", None)
    if empresa is not None:
        return f"Caja de {empresa.nombre}"
    usuario_correo, _, dominio = (usuario.email or usuario.get_username() or "").partition("@")
    return f"{usuario_correo[:1]}••••@{dominio}" if dominio else "Usuario del Paseo"
