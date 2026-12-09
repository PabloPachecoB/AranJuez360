"""Compras del Sorteo Paseo: recepción escanea la tarjeta, revisa cada factura y la aprueba.

Reglas (docs/TAREAS_AGENTES.md, T1, y el canje en recepción):
- Solo suma si hay un sorteo EN CURSO (no en pausa, no cerrado) y hoy está entre su inicio y su cierre.
- Recepción anota el local que emitió la factura, su número, su fecha (dentro de la campaña) y su monto
  (desde `SORTEO_FACTURA_MINIMA`, Bs 50). Las cajas de los locales ya no registran (`SORTEO_REGISTRO_EN_CAJA`).
- Cada compra queda ligada a ese sorteo: el siguiente empieza en 0 aunque cambie la regla de Bs por punto.
- La misma compra no cuenta dos veces: ni con la misma clave (doble clic, corte de red) ni con el mismo
  comprobante en el mismo local, tampoco con dos peticiones a la vez.
- Un local solo ve y devuelve sus compras; recepción y el admin del Paseo pueden anular cualquiera.
- El pase de Wallet se actualiza fuera de la petición (lo marca PENDIENTE; lo publica `sincronizar_pases`).
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from empresas.models import Empresa
from usuarios.models import Usuario

from . import services
from .campanias import hoy
from .codigos import normalizar_codigo_tarjeta
from .errores import SorteoError
from .models import Campania, CompraSorteo, CuentaFidelizacion, EventoAuditoria, PaseWallet
from .ranking import _persona

MONTO_MAXIMO = Decimal("100000")
E = CompraSorteo.Estado
_DEL_PASEO = (Usuario.Rol.ADMIN, Usuario.Rol.RECEPCION)


def es_del_paseo(usuario: Usuario) -> bool:
    """Recepción o admin del Paseo: canjean facturas de cualquier local (no están atados a una empresa)."""
    return usuario.rol in _DEL_PASEO


def _bs(valor: Decimal) -> str:
    return f"{valor:.0f}" if valor == valor.to_integral_value() else f"{valor:.2f}"


def factura_minima() -> Decimal:
    """Monto mínimo de cada factura (`SORTEO_FACTURA_MINIMA`). Un valor roto vuelve a Bs 50, nunca a cero."""
    try:
        minimo = Decimal(str(settings.SORTEO_FACTURA_MINIMA).replace(",", "."))
    except (InvalidOperation, ValueError):
        return Decimal("50")
    return minimo if minimo.is_finite() and minimo > 0 else Decimal("50")


def normalizar_comprobante(valor: str) -> str:
    """«f-0001 » y «F-0001» son el mismo ticket."""
    return " ".join((valor or "").split()).upper()


def _monto(valor) -> Decimal:
    try:
        monto = Decimal(str(valor).replace(",", "."))
    except (InvalidOperation, ValueError):
        monto = Decimal("NaN")
    if not monto.is_finite() or monto <= 0 or monto > MONTO_MAXIMO or monto != monto.quantize(Decimal("0.01")):
        raise SorteoError("monto_invalido", "Escribe el monto del ticket en Bs (por ejemplo 150 o 80,50).", 400)
    minimo = factura_minima()
    if monto < minimo:
        raise SorteoError("monto_minimo", f"Cada factura debe ser de Bs {_bs(minimo)} o más.", 400)
    return monto


def negocio_para_canje(empresa_id) -> Empresa:
    """Local del Paseo que emitió la factura: activo y que vende (las oficinas no emiten facturas de compra)."""
    try:
        empresa_id = int(empresa_id)
    except (TypeError, ValueError):
        empresa_id = None
    empresa = (Empresa.objects.filter(pk=empresa_id, activo=True).exclude(tipo=Empresa.Tipo.OFICINA).first()
               if empresa_id else None)
    if empresa is None:
        raise SorteoError("negocio_invalido", "Elige el local del Paseo que emitió la factura.", 400)
    return empresa


def negocios_para_canje():
    return Empresa.objects.filter(activo=True).exclude(tipo=Empresa.Tipo.OFICINA).order_by("nombre")


def _validar_fecha(fecha: date | None, campania: Campania) -> None:
    """La factura tiene que ser de la campaña: entre su inicio y su cierre, y nunca de un día futuro."""
    if fecha is None:
        raise SorteoError("fecha_requerida", "Escribe la fecha de la factura.", 400)
    if fecha > hoy():
        raise SorteoError("fecha_invalida", "La fecha de la factura no puede ser futura.", 400)
    fuera = (campania.inicio and fecha < campania.inicio) or (campania.cierre and fecha > campania.cierre)
    if fuera:
        periodo = " del %s al %s" % (
            campania.inicio.strftime("%d/%m/%Y") if campania.inicio else "inicio",
            campania.cierre.strftime("%d/%m/%Y") if campania.cierre else "cierre",
        )
        raise SorteoError("factura_fuera_de_campania",
                          f"La factura es del {fecha.strftime('%d/%m/%Y')}: solo valen las de la campaña{periodo}.",
                          400)


def sorteo_que_acepta_compras() -> Campania:
    """El sorteo en curso, si hoy acepta compras. Si no, un error que la caja puede mostrar tal cual."""
    campania = services.campania_activa()
    if campania is None:
        pausada = Campania.objects.filter(estado=Campania.Estado.PAUSADA).exists()
        if pausada:
            raise SorteoError("sorteo_en_pausa", "El sorteo está en pausa: por ahora las compras no suman puntos.", 409)
        raise SorteoError("sin_sorteo", "No hay un sorteo en curso: esta compra no suma puntos.", 409)
    return _en_fechas(campania)


def _en_fechas(campania: Campania) -> Campania:
    dia = hoy()
    if campania.inicio and dia < campania.inicio:
        raise SorteoError("sorteo_no_empezo", "El sorteo empieza el %s: todavía no suma compras."
                          % campania.inicio.strftime("%d/%m/%Y"), 409)
    if campania.cierre and dia > campania.cierre:
        raise SorteoError("sorteo_vencido", "El sorteo ya cerró: esta compra no suma puntos.", 409)
    return campania


def _marcar_pases(cuenta_id: int) -> None:
    PaseWallet.objects.filter(cuenta_id=cuenta_id).exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR).update(
        estado_sync=PaseWallet.Sync.PENDIENTE)


def _previa(clave) -> CompraSorteo | None:
    return CompraSorteo.objects.filter(clave_idempotencia=clave).first()


def registrar(usuario: Usuario, *, codigo: str, comprobante: str, monto, clave,
              foto=None, negocio=None, fecha_factura: date | None = None) -> tuple[CompraSorteo, bool]:
    """Registra y aprueba la compra. Devuelve (compra, nueva). Reintentar con la misma clave devuelve la misma.

    Recepción (o el admin) indica el local que emitió la factura (`negocio`, su id) y su fecha; la caja de un
    local registra siempre a nombre de su propio local.
    """
    previa = _previa(clave)
    if previa is not None:
        return _misma_compra(previa, usuario), False

    del_paseo = es_del_paseo(usuario)
    empresa = negocio_para_canje(negocio) if del_paseo else usuario.empresa
    comprobante = normalizar_comprobante(comprobante)
    if not comprobante:
        raise SorteoError("comprobante_requerido", "Escribe el número de factura o ticket.", 400)
    monto = _monto(monto)
    if del_paseo and fecha_factura is None:
        raise SorteoError("fecha_requerida", "Escribe la fecha de la factura.", 400)
    cuenta = services.resolver_codigo(codigo)
    campania = sorteo_que_acepta_compras()
    if fecha_factura is not None:
        _validar_fecha(fecha_factura, campania)

    try:
        with transaction.atomic():
            # Se vuelve a revisar con las filas bloqueadas: si el admin pausó o cerró el sorteo, o bloqueó la
            # cuenta, mientras la caja confirmaba, la compra no entra (pausar/cerrar bloquean la misma campaña).
            vigente = Campania.objects.select_for_update().filter(pk=campania.pk).first()
            if vigente is None or vigente.estado != Campania.Estado.ACTIVA:
                sorteo_que_acepta_compras()  # lanza el error que corresponde (pausa o sin sorteo)
                raise SorteoError("sin_sorteo", "No hay un sorteo en curso: esta compra no suma puntos.", 409)
            _en_fechas(vigente)
            if fecha_factura is not None:
                _validar_fecha(fecha_factura, vigente)
            # Serializa las compras del mismo cliente (dos cajas a la vez no pisan su saldo).
            estado_cuenta = (CuentaFidelizacion.objects.select_for_update().filter(pk=cuenta.pk)
                             .values_list("estado", flat=True).first())
            if estado_cuenta != CuentaFidelizacion.Estado.ACTIVA:
                raise SorteoError("qr_invalido", "Esta tarjeta no es válida. Pide al cliente que abra su tarjeta de nuevo.",
                                  404)
            compra = CompraSorteo.objects.create(
                cuenta=cuenta, campania=campania, empresa=empresa,
                codigo_tarjeta=normalizar_codigo_tarjeta(codigo) or "",
                comprobante=comprobante, monto=monto, fecha_factura=fecha_factura,
                clave_idempotencia=clave, aprobada_por=usuario, foto=foto or "",
            )
            services._auditar(cuenta, EventoAuditoria.Tipo.COMPRA_APROBADA, actor=usuario,
                              detalle=f"Empresa {empresa.pk} · {comprobante} · Bs {monto}")
            transaction.on_commit(lambda: _marcar_pases(cuenta.pk))
    except IntegrityError:
        # Otra petición ganó la carrera: con la misma clave es la misma compra; si no, el ticket ya se usó.
        previa = _previa(clave)
        if previa is not None:
            return _misma_compra(previa, usuario), False
        if del_paseo:
            raise SorteoError("comprobante_repetido",
                              f"La factura {comprobante} de {empresa.nombre} ya fue canjeada.", 409)
        raise SorteoError("comprobante_repetido", f"El comprobante {comprobante} ya fue registrado en este local.", 409)
    return compra, True


def _misma_compra(compra: CompraSorteo, usuario: Usuario) -> CompraSorteo:
    # Una clave ajena (de otro local u otra persona de recepción) no revela nada de esa compra.
    propia = (compra.aprobada_por_id == usuario.pk if es_del_paseo(usuario)
              else compra.empresa_id == usuario.empresa_id)
    if not propia:
        raise SorteoError("clave_repetida", "No se pudo registrar la compra. Vuelve a intentarlo.", 409)
    return compra


def de_la_empresa(usuario: Usuario):
    return (CompraSorteo.objects.filter(empresa_id=usuario.empresa_id)
            .select_related("cuenta", "empresa", "aprobada_por__empresa").prefetch_related("cuenta__pases"))


def de_recepcion(cuenta: CuentaFidelizacion | None = None):
    """Lo que ve recepción: los canjes de todos los locales (o los de un cliente, al escanear su tarjeta)."""
    qs = CompraSorteo.objects.select_related("cuenta", "empresa", "aprobada_por__empresa").prefetch_related(
        "cuenta__pases")
    return qs.filter(cuenta=cuenta) if cuenta is not None else qs


def devolver(usuario: Usuario, pk: int, motivo: str) -> CompraSorteo:
    """Marca la compra como devuelta (anulada): deja de sumar. Un local solo las suyas; recepción y el admin, cualquiera."""
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise SorteoError("motivo_requerido", "Escribe el motivo de la devolución.", 400)
    with transaction.atomic():
        filtro = {} if es_del_paseo(usuario) else {"empresa_id": usuario.empresa_id}
        compra = CompraSorteo.objects.select_for_update().select_related("campania").filter(pk=pk, **filtro).first()
        if compra is None:
            raise SorteoError("compra_no_existe", "No se encontró esa compra.", 404)
        if compra.estado == E.DEVUELTA:
            return compra
        if compra.campania.estado == Campania.Estado.CERRADA:
            raise SorteoError("sorteo_cerrado", "Ese sorteo ya cerró: sus compras no se pueden cambiar.", 409)
        compra.estado = E.DEVUELTA
        compra.devuelta_por = usuario
        compra.devuelta_en = timezone.now()
        compra.motivo_devolucion = motivo[:250]
        compra.save(update_fields=["estado", "devuelta_por", "devuelta_en", "motivo_devolucion"])
        services._auditar(compra.cuenta, EventoAuditoria.Tipo.COMPRA_DEVUELTA, actor=usuario,
                          detalle=f"{compra.comprobante} · Bs {compra.monto}: {motivo}"[:300])
        cuenta_id = compra.cuenta_id
        transaction.on_commit(lambda: _marcar_pases(cuenta_id))
    return compra


def estado_wallet(cuenta: CuentaFidelizacion) -> str:
    """«sin_wallet» si no guardó la tarjeta; «pendiente» mientras el pase no muestra lo último; si no, «sincronizado»."""
    estados = {p.estado_sync for p in cuenta.pases.all()} - {PaseWallet.Sync.SIN_EMITIR}
    if not estados:
        return "sin_wallet"
    if estados & {PaseWallet.Sync.PENDIENTE, PaseWallet.Sync.ERROR}:
        return "pendiente"
    return "sincronizado"


def datos(compra: CompraSorteo) -> dict:
    """Lo que ve la caja: nunca correo ni celular, solo el nombre reducido del cliente."""
    return {
        "id": compra.pk,
        "codigo": compra.codigo_tarjeta,
        "nombre": compra.cuenta.nombre_reducido,
        "negocio": compra.empresa.nombre,
        "comprobante": compra.comprobante,
        "monto": str(compra.monto),
        "fecha_factura": compra.fecha_factura.isoformat() if compra.fecha_factura else None,
        "registrada_por": _persona(compra.aprobada_por),
        "fecha": compra.aprobada_en.isoformat(),
        "estado": compra.estado,
        "motivo_devolucion": compra.motivo_devolucion,
        "wallet": estado_wallet(compra.cuenta),
        "tiene_foto": bool(compra.foto),
    }


def para_ver_foto(usuario: Usuario, pk: int) -> CompraSorteo:
    """La foto del ticket: recepción y el admin ven cualquiera; un local, solo las suyas (otra: 404, no revela que existe)."""
    filtro = {} if es_del_paseo(usuario) else {"empresa_id": usuario.empresa_id}
    compra = CompraSorteo.objects.filter(pk=pk, **filtro).exclude(foto="").first()
    if compra is None:
        raise SorteoError("foto_no_existe", "No se encontró la foto de esa compra.", 404)
    return compra
