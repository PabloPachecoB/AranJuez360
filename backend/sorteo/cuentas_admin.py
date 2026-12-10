"""Directorio administrativo: el alta es visible aunque aún no tenga compras aprobadas."""
from decimal import Decimal

from django.core.paginator import Paginator
from django.db.models import Count, DecimalField, IntegerField, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from . import ranking
from .models import CodigoTarjeta, CompraSorteo, CuentaFidelizacion, FacturaEnviada, TicketSorteo


def identidad(cuenta):
    return {
        "cedula": cuenta.cedula,
        "fecha_nacimiento": cuenta.fecha_nacimiento.isoformat() if cuenta.fecha_nacimiento else None,
        "correo_verificado": cuenta.correo_verificado_en is not None,
        "celular_verificado": cuenta.celular_verificado_en is not None,
        "registrada_en": cuenta.creada_en.isoformat(),
        "estado": cuenta.estado,
    }


def listar(*, campania_id=None, q="", estado="", pagina=1):
    campania = ranking.elegir_campania(campania_id)
    base = CuentaFidelizacion.objects.exclude(estado=CuentaFidelizacion.Estado.BAJA)
    if estado in CuentaFidelizacion.Estado.values:
        base = base.filter(estado=estado)
    if q := (q or "").strip()[:80]:
        base = base.filter(
            Q(nombres__icontains=q) | Q(apellidos__icontains=q) | Q(correo__icontains=q)
            | Q(celular__icontains=q) | Q(cedula__icontains=q)
            | Q(codigos__codigo=q.upper(), codigos__activo=True)
        ).distinct()

    # Subconsultas independientes: varios envíos/tickets no multiplican el SUM de compras.
    def agregado(modelo, campo, operacion, **filtro):
        return modelo.objects.filter(cuenta_id=OuterRef("pk"), campania=campania, **filtro).order_by().values(
            "cuenta_id").annotate(valor=operacion(campo)).values("valor")[:1]

    dinero = DecimalField(max_digits=18, decimal_places=2)
    base = base.annotate(
        monto_aprobado=Coalesce(Subquery(agregado(CompraSorteo, "monto", Sum,
            estado=CompraSorteo.Estado.APROBADA), output_field=dinero), Value(Decimal("0")), output_field=dinero),
        pendientes=Coalesce(Subquery(agregado(FacturaEnviada, "pk", Count,
            estado=FacturaEnviada.Estado.PENDIENTE), output_field=IntegerField()), 0),
        tickets_validos=Coalesce(Subquery(agregado(TicketSorteo, "pk", Count,
            estado=TicketSorteo.Estado.VALIDO), output_field=IntegerField()), 0),
        codigo=Subquery(CodigoTarjeta.objects.filter(cuenta_id=OuterRef("pk"), activo=True).values("codigo")[:1]),
    ).order_by("-creada_en", "-pk")
    page = Paginator(base, 20).get_page(pagina)
    return {
        "campania": ranking.datos_campania(campania) if campania else None,
        "campanias": [ranking.datos_campania(c) for c in ranking.campanias_con_ranking()],
        "total": page.paginator.count, "pagina": page.number, "paginas": page.paginator.num_pages,
        "resultados": [{
            "id": c.pk, "nombre": c.nombre_completo, "correo": c.correo, "celular": c.celular,
            **identidad(c), "codigo": c.codigo or "", "monto": f"{c.monto_aprobado:.2f}",
            "tickets": c.tickets_validos, "pendientes": c.pendientes,
        } for c in page],
    }
