"""Compras del Sorteo Paseo: el local escanea la tarjeta, revisa el ticket y aprueba la compra.

Reglas (docs/TAREAS_AGENTES.md, T1):
- Una compra nueva solo suma en el sorteo EN CURSO y dentro de sus fechas. La excepción son las facturas
  pendientes enviadas a tiempo: recepción termina su revisión en la campaña original, aunque ya esté cerrada.
- Cada compra queda ligada a ese sorteo: el siguiente empieza en 0 aunque cambie la regla de Bs por punto.
- La misma compra no cuenta dos veces: ni con la misma clave (doble clic, corte de red) ni con el mismo
  comprobante en el mismo local, tampoco con dos peticiones a la vez.
- Un local solo ve y devuelve sus compras; el admin del Paseo puede devolver cualquiera.
- El pase de Wallet se actualiza fuera de la petición (lo marca PENDIENTE; lo publica `sincronizar_pases`).
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from usuarios.models import Usuario

from . import horarios, identidad_factura, services, tickets
from .campanias import hoy
from .codigos import normalizar_codigo_tarjeta
from .errores import SorteoError
from .models import Campania, CompraSorteo, CuentaFidelizacion, EventoAuditoria, PaseWallet

MONTO_MAXIMO = Decimal("100000")
E = CompraSorteo.Estado


def normalizar_comprobante(valor: str) -> str:
    """«f-0001 » y «F-0001» son el mismo ticket."""
    return " ".join((valor or "").split()).upper()


def normalizar_nit(valor: str) -> str:
    """Solo dígitos: «1020-304 » y «1020304» son el mismo NIT. Letras o un NIT de ceros no se aceptan en silencio."""
    texto = (valor or "").strip()
    if re.search(r"[^0-9 .\-]", texto):
        raise SorteoError("nit_invalido", "El NIT solo lleva números: cópialo de la parte de arriba de la factura.", 400)
    nit = "".join(c for c in texto if c.isdigit())
    if len(nit) > 20 or (nit and not nit.strip("0")):
        raise SorteoError("nit_invalido", "Revisa el NIT: cópialo de la parte de arriba de la factura.", 400)
    return nit


def _filtro_de(usuario: Usuario) -> dict:
    """Qué compras puede ver o cambiar: el admin todas; recepción las que registró el Paseo; un local las suyas."""
    if usuario.rol == Usuario.Rol.ADMIN:
        return {}
    if usuario.rol == Usuario.Rol.VALIDADOR:
        return {"empresa__isnull": True}
    return {"empresa_id": usuario.empresa_id}


_MONTO = re.compile(r"\d+(?:[.,]\d{1,2})?")
_CON_MILES = re.compile(r"\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?")


def _monto(valor) -> Decimal:
    texto = str(valor if valor is not None else "").strip()
    if _CON_MILES.fullmatch(texto) and not _MONTO.fullmatch(texto):
        # «1.500», «50.000» o «1.500,00»: el punto de miles cambiaría el monto (1,5 o 50).
        raise SorteoError("monto_invalido", "Escribe el monto sin puntos de miles: por ejemplo 1500 o 80,50.", 400)
    if not _MONTO.fullmatch(texto):
        texto = "NaN"  # «1e3», «Bs 300», «abc»: solo números con hasta 2 decimales
    try:
        monto = Decimal(texto.replace(",", "."))
    except (InvalidOperation, ValueError):
        monto = Decimal("NaN")
    if not monto.is_finite() or monto <= 0 or monto > MONTO_MAXIMO or monto != monto.quantize(Decimal("0.01")):
        raise SorteoError("monto_invalido", "Escribe el monto del ticket en Bs (por ejemplo 150 o 80,50).", 400)
    return monto


def validar_fecha_factura(fecha: date | None, campania: Campania) -> None:
    """La factura tiene que ser de la campaña (entre su inicio y su cierre) y nunca de un día futuro.

    Idea y textos del PR #66 (Alan): las facturas desde el inicio de la campaña valen aunque las traigan después.
    """
    if fecha is None:
        raise SorteoError("fecha_requerida", "Escribe la fecha de la factura.", 400)
    if fecha > hoy():
        raise SorteoError("fecha_invalida", "La fecha de la factura no puede ser futura.", 400)
    if (campania.inicio and fecha < campania.inicio) or (campania.cierre and fecha > campania.cierre):
        periodo = " del %s al %s" % (
            campania.inicio.strftime("%d/%m/%Y") if campania.inicio else "inicio",
            campania.cierre.strftime("%d/%m/%Y") if campania.cierre else "cierre",
        )
        raise SorteoError("factura_fuera_de_campania",
                          f"La factura es del {fecha.strftime('%d/%m/%Y')}: solo valen las de la campaña{periodo}.", 400)


def sorteo_que_acepta_compras(dia=None) -> Campania:
    """El sorteo en curso, si hoy acepta compras. Si no, un error que la caja puede mostrar tal cual."""
    campania = services.campania_activa()
    if campania is None:
        pausada = Campania.objects.filter(estado=Campania.Estado.PAUSADA).exists()
        if pausada:
            raise SorteoError("sorteo_en_pausa", "El sorteo está en pausa: por ahora las facturas no suman tickets.", 409)
        raise SorteoError("sin_sorteo", "No hay un sorteo en curso: esta compra no suma puntos.", 409)
    return _en_fechas(campania, dia)


def _en_fechas(campania: Campania, dia=None) -> Campania:
    """`dia`: el de la compra. Una factura que el cliente subió a tiempo cuenta aunque recepción la revise después."""
    dia = dia or hoy()
    if campania.inicio and dia < campania.inicio:
        raise SorteoError("sorteo_no_empezo", "El sorteo empieza el %s: todavía no suma compras."
                          % campania.inicio.strftime("%d/%m/%Y"), 409)
    if campania.cierre and dia > campania.cierre:
        raise SorteoError("sorteo_vencido", "El sorteo ya cerró: esta compra no suma puntos.", 409)
    return campania


def _marcar_pases(cuenta_id: int) -> None:
    PaseWallet.objects.filter(cuenta_id=cuenta_id).encolar()


def _previa(clave) -> CompraSorteo | None:
    return CompraSorteo.objects.filter(clave_idempotencia=clave).first()


def exigir_edad(nacimiento, campania, *, para_cliente: bool = False) -> None:
    """La edad mínima de la campaña: sin fecha de nacimiento no se puede comprobar, así que tampoco suma.

    `para_cliente`: el mensaje se lo lee el titular (al subir su factura), no la caja ni recepción.
    """
    from django.core.exceptions import ValidationError

    from .identidad import validar_edad

    if not campania.edad_minima:
        return
    if nacimiento is None:
        if para_cliente:
            mensaje = (f"Este sorteo es solo para mayores de {campania.edad_minima} años: completa tu fecha de "
                       "nacimiento arriba, en «Completa tus datos del cupón», y vuelve a subir la factura.")
        else:
            mensaje = (f"Falta la fecha de nacimiento del cliente y este sorteo es solo para mayores de "
                       f"{campania.edad_minima} años. Puede completarla en su tarjeta («Mi tarjeta») o en recepción; "
                       "después vuelve a intentarlo.")
        raise SorteoError("falta_fecha_nacimiento", mensaje, 409)
    try:
        validar_edad(nacimiento, campania)
    except ValidationError as exc:
        raise SorteoError("edad_minima", exc.messages[0], 409) from exc


def registrar(usuario: Usuario, *, codigo: str, comprobante: str, monto, clave,
              foto=None, nit_emisor: str = "", cuf: str = "", dia=None, fecha_factura: date | None = None) -> tuple[CompraSorteo, bool]:
    """Compra nueva en caja/recepción: siempre requiere una campaña activa."""
    return _registrar(usuario, codigo=codigo, comprobante=comprobante, monto=monto, clave=clave, foto=foto,
                      nit_emisor=nit_emisor, cuf=cuf, dia=dia, fecha_factura=fecha_factura)


def registrar_envio(usuario: Usuario, envio, *, comprobante: str, monto, nit_emisor: str,
                    fecha_factura: date, cuf: str = "") -> tuple[CompraSorteo, bool]:
    """Solo para la revisión de un envío bloqueado por envios.aprobar; la campaña nunca viene del formulario."""
    if usuario.rol != Usuario.Rol.VALIDADOR:
        raise SorteoError("sin_permiso", "Solo recepción puede revisar esta factura.", 403)
    codigo = services.asegurar_codigo(envio.cuenta).codigo
    return _registrar(
        usuario, codigo=codigo, comprobante=comprobante, monto=monto, clave=envio.clave_idempotencia,
        foto=envio.foto.name, nit_emisor=nit_emisor, cuf=cuf, dia=timezone.localtime(envio.enviada_en).date(),
        fecha_factura=fecha_factura, envio=envio,
    )


def _registrar(usuario: Usuario, *, codigo: str, comprobante: str, monto, clave,
               foto=None, nit_emisor: str = "", cuf: str = "", dia=None, fecha_factura: date | None = None,
               envio=None) -> tuple[CompraSorteo, bool]:
    """Registra y aprueba la compra. Devuelve (compra, nueva). Reintentar con la misma clave devuelve la misma.

    En recepción (VALIDADOR) la factura se identifica por NIT del emisor + número, en todo el Paseo.
    """
    previa = _previa(clave)
    if previa is not None:
        return _misma_compra(previa, usuario, envio), False

    recepcion = usuario.rol == Usuario.Rol.VALIDADOR
    comprobante = normalizar_comprobante(comprobante)
    if not comprobante:
        raise SorteoError("comprobante_requerido", "Escribe el número de factura o ticket.", 400)
    nit_emisor = normalizar_nit(nit_emisor)
    cuf = identidad_factura.normalizar_cuf(cuf)
    if recepcion and len(nit_emisor) < 5:
        raise SorteoError("nit_requerido", "Escanea el QR de la factura o escribe el NIT de quien la emitió.", 400)
    monto = _monto(monto)
    cuenta = services.resolver_codigo(codigo)
    campania = envio.campania if envio is not None else sorteo_que_acepta_compras(dia)
    if recepcion or fecha_factura is not None:
        validar_fecha_factura(fecha_factura, campania)

    try:
        with transaction.atomic():
            # Se vuelve a revisar con las filas bloqueadas: si el admin pausó o cerró el sorteo, o bloqueó la
            # cuenta, mientras la caja confirmaba, la compra no entra (pausar/cerrar bloquean la misma campaña).
            vigente = Campania.objects.select_for_update().filter(pk=campania.pk).first()
            previa = _previa(clave)
            if previa is not None:
                return _misma_compra(previa, usuario, envio), False
            if envio is not None:
                # Una campaña cerrada no recibe compras nuevas: solo se termina un envío registrado a tiempo.
                # La pausa sí detiene también las revisiones; no se busca otro sorteo como alternativa.
                if vigente is not None and vigente.estado == Campania.Estado.PAUSADA:
                    raise SorteoError("sorteo_en_pausa", "El sorteo está en pausa: por ahora las facturas no suman tickets.", 409)
                if vigente is None or vigente.estado not in (Campania.Estado.ACTIVA, Campania.Estado.CERRADA):
                    raise SorteoError("sin_sorteo", "No hay un sorteo válido para esta factura.", 409)
                validar_fecha_factura(fecha_factura, vigente)
            elif vigente is None or vigente.estado != Campania.Estado.ACTIVA:
                sorteo_que_acepta_compras(dia)  # lanza el error que corresponde (pausa o sin sorteo)
                raise SorteoError("sin_sorteo", "No hay un sorteo en curso: esta compra no suma puntos.", 409)
            _en_fechas(vigente, dia)
            horarios.validar_momento(vigente, exigir_fecha=envio is not None)
            if vigente.monto_minimo_compra and monto < vigente.monto_minimo_compra:
                raise SorteoError(
                    "monto_menor_al_minimo",
                    f"Cada factura debe ser de al menos Bs {vigente.monto_minimo_compra:.2f} para participar.", 400)
            identidad_factura.bloquear((cuf, nit_emisor, comprobante))
            identidad_factura.comprobar(cuf, nit_emisor, comprobante,
                                       envio_id=envio.pk if envio is not None else None)
            # Serializa las compras del mismo cliente (dos cajas a la vez no pisan su saldo).
            estado_cuenta, nacimiento = (CuentaFidelizacion.objects.select_for_update().filter(pk=cuenta.pk)
                                         .values_list("estado", "fecha_nacimiento").first() or (None, None))
            if estado_cuenta != CuentaFidelizacion.Estado.ACTIVA:
                raise SorteoError("qr_invalido", "Esta tarjeta no es válida. Pide al cliente que abra su tarjeta de nuevo.",
                                  404)
            exigir_edad(nacimiento, vigente)
            compra = CompraSorteo.objects.create(
                cuenta=cuenta, campania=vigente, empresa_id=None if recepcion else usuario.empresa_id,
                nit_emisor=nit_emisor, cuf=cuf,
                codigo_tarjeta=normalizar_codigo_tarjeta(codigo) or "",
                comprobante=comprobante, monto=monto, fecha_factura=fecha_factura,
                clave_idempotencia=clave, aprobada_por=usuario,
                foto=foto or "",
            )
            origen = "Recepción" if recepcion else f"Empresa {usuario.empresa_id}"
            services._auditar(cuenta, EventoAuditoria.Tipo.COMPRA_APROBADA, actor=usuario,
                              detalle=f"{origen} · {nit_emisor + ' · ' if nit_emisor else ''}{comprobante} · Bs {monto}")
            compra.tickets_nuevos = [t.codigo for t in tickets.sincronizar(cuenta, vigente)]
            _marcar_pases(cuenta.pk)
    except IntegrityError:
        # Otra petición ganó la carrera: con la misma clave es la misma compra; si no, el ticket ya se usó.
        previa = _previa(clave)
        if previa is not None:
            return _misma_compra(previa, usuario, envio), False
        if nit_emisor:
            raise SorteoError("comprobante_repetido",
                              f"La factura {comprobante} del NIT {nit_emisor} ya fue registrada.", 409)
        raise SorteoError("comprobante_repetido", f"El comprobante {comprobante} ya fue registrado en este local.", 409)
    return compra, True


def _misma_compra(compra: CompraSorteo, usuario: Usuario, envio=None) -> CompraSorteo:
    # Una clave ajena (de otro local, o de recepción) no revela nada de esa compra.
    coincide_envio = (envio is None or (compra.cuenta_id == envio.cuenta_id and compra.campania_id == envio.campania_id))
    if not coincide_envio or not CompraSorteo.objects.filter(pk=compra.pk, **_filtro_de(usuario)).exists():
        raise SorteoError("clave_repetida", "No se pudo registrar la compra. Vuelve a intentarlo.", 409)
    return compra


def de_la_empresa(usuario: Usuario):
    return (CompraSorteo.objects.filter(**_filtro_de(usuario))
            .select_related("cuenta").prefetch_related("cuenta__pases"))


def devolver(usuario: Usuario, pk: int, motivo: str) -> CompraSorteo:
    """Marca la compra como devuelta: deja de sumar. Un local solo devuelve las suyas; el admin, cualquiera."""
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise SorteoError("motivo_requerido", "Escribe el motivo de la devolución.", 400)
    with transaction.atomic():
        compra = CompraSorteo.objects.select_for_update().select_related("campania").filter(
            pk=pk, **_filtro_de(usuario)).first()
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
        # Bloquea la campaña (contador de tickets) y anula los tickets que ya no alcanzan.
        campania = Campania.objects.select_for_update().get(pk=compra.campania_id)
        tickets.sincronizar(compra.cuenta, campania)
        cuenta_id = compra.cuenta_id
        _marcar_pases(cuenta_id)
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
        "comprobante": compra.comprobante,
        "nit_emisor": compra.nit_emisor,
        "cuf": compra.cuf,
        "fecha_factura": compra.fecha_factura.isoformat() if compra.fecha_factura else None,
        "monto": str(compra.monto),
        "fecha": compra.aprobada_en.isoformat(),
        "estado": compra.estado,
        "motivo_devolucion": compra.motivo_devolucion,
        "wallet": estado_wallet(compra.cuenta),
        "tiene_foto": bool(compra.foto),
    }


def para_ver_foto(usuario: Usuario, pk: int) -> CompraSorteo:
    """La foto del ticket: el admin ve cualquiera; un local, solo las suyas (otra: 404, no revela que existe)."""
    compra = CompraSorteo.objects.filter(pk=pk, **_filtro_de(usuario)).exclude(foto="").first()
    if compra is None:
        raise SorteoError("foto_no_existe", "No se encontró la foto de esa compra.", 404)
    return compra
