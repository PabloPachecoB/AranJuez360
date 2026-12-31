"""Ciclo de vida de las campañas del Sorteo Paseo. Lo usan el panel web del admin y el admin de Django.

    BORRADOR ──lanzar──▶ ACTIVA ◀──reanudar── PAUSADA
       │                   │  └────pausar────▶   │
    eliminar               └──────cerrar──────┬──┘
                                              ▼
                                           CERRADA (final: se conserva para la auditoría)

Reglas (todas en el servidor, el panel solo las muestra):
- Un borrador se edita y se borra libremente. Al lanzarlo, sus reglas quedan fijas: Bs por punto e inicio no
  cambian nunca; cierre y fecha del sorteo solo se pueden *alargar* («extender», con motivo).
- Solo un sorteo en curso (activo o en pausa). Para otra regla —p. ej. Bs 500 = 1 punto— se cierra el actual y se
  lanza otra campaña: los puntos se cuentan por campaña, así que todos empiezan en 0.
- Pausar y cerrar antes de tiempo piden motivo. Al vencer la fecha de cierre, la campaña se cierra sola.
- Cada cambio queda en `EventoCampania` y marca todos los pases de Wallet para actualizarse en segundo plano.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from . import horarios, pase
from .errores import SorteoError
from .models import Campania, EventoCampania, PaseWallet

E = Campania.Estado
T = EventoCampania.Tipo
EN_CURSO = (E.ACTIVA, E.PAUSADA)
MOTIVO_MINIMO = 5


def hoy():
    return timezone.localdate()


def _fecha(valor) -> str:
    return valor.strftime("%d/%m/%Y") if valor else "sin fecha"


def _registrar(campania, tipo, actor, detalle=""):
    EventoCampania.objects.create(campania=campania, tipo=tipo, actor=actor, detalle=(detalle or "")[:300])


def _bloquear(pk) -> Campania:
    campania = Campania.objects.select_for_update().filter(pk=pk).first()
    if campania is None:
        raise SorteoError("campania_no_existe", "La campaña no existe.", 404)
    return campania


def _motivo(motivo, obligatorio=True) -> str:
    motivo = (motivo or "").strip()
    if obligatorio and len(motivo) < MOTIVO_MINIMO:
        raise ValidationError({"motivo": "Escribe el motivo (queda en el historial)."})
    return motivo[:250]


def _validar(campania):
    try:
        campania.full_clean(exclude=["lanzada_por"])
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict) from exc


def _actualizar_pases():
    """Todos los pases cambian (estado, regla o fechas): el trabajador `sincronizar_pases` los publica."""
    transaction.on_commit(pase.marcar_pases_pendientes)


def pases_emitidos() -> int:
    return PaseWallet.objects.exclude(estado_sync=PaseWallet.Sync.SIN_EMITIR).count()


# --- Lo que se puede hacer con cada campaña (el panel solo pinta lo que dice el servidor) ---------------

def faltan_para_lanzar(campania) -> list[str]:
    faltan = []
    if not campania.cierre:
        faltan.append("Falta la fecha de cierre.")
    elif campania.cierre < hoy():
        faltan.append("La fecha de cierre ya pasó.")
    if not campania.fecha_sorteo:
        faltan.append("Falta la fecha del sorteo.")
    if campania.inicio and campania.inicio > hoy():
        faltan.append(f"Empieza el {_fecha(campania.inicio)}: lánzala ese día.")
    otra = Campania.objects.exclude(pk=campania.pk).filter(estado__in=EN_CURSO).first()
    if otra:
        faltan.append(f"Primero cierra «{otra.nombre}»: solo puede haber un sorteo en curso.")
    return faltan


def acciones(campania) -> list[str]:
    if campania.estado == E.BORRADOR:
        return ["editar", "eliminar"] + ([] if faltan_para_lanzar(campania) else ["lanzar"])
    if campania.estado == E.ACTIVA:
        return ["renombrar", "pausar", "extender", "cerrar"]
    if campania.estado == E.PAUSADA:
        reanudar = ["reanudar"] if not campania.cierre or campania.cierre >= hoy() else []
        return ["renombrar", *reanudar, "extender", "cerrar"]
    return []


def cierre_anticipado(campania) -> bool:
    return campania.cierre is None or campania.cierre >= hoy()


# --- Acciones ------------------------------------------------------------------------------------------

def crear(datos: dict, actor) -> Campania:
    with transaction.atomic():
        campania = Campania(**datos, estado=E.BORRADOR)
        _validar(campania)
        campania.save()
        _registrar(campania, T.CREADA, actor)
    return campania


def editar(pk, datos: dict, actor) -> Campania:
    with transaction.atomic():
        campania = _bloquear(pk)
        if campania.estado != E.BORRADOR:
            cambia_reglas = [c for c, v in datos.items() if c != "nombre" and getattr(campania, c) != v]
            if cambia_reglas:
                raise SorteoError(
                    "reglas_fijas",
                    "Las reglas de un sorteo lanzado no se cambian. Para alargarlo usa «Extender fechas»; "
                    "para otra regla, ciérralo y crea una campaña nueva.", 409,
                )
            if campania.estado == E.CERRADA:
                raise SorteoError("campania_cerrada", "Una campaña cerrada ya no se modifica.", 409)
            from .tickets_pdf import usa_cupon_navidad

            if "nombre" in datos and usa_cupon_navidad(datos["nombre"]) != usa_cupon_navidad(campania.nombre):
                # El nombre decide el diseño del cupón PDF: los tickets de un mismo sorteo salen todos iguales.
                raise SorteoError(
                    "cambia_el_cupon",
                    "Con ese nombre cambiaría el diseño del cupón de los tickets (las palabras «Santa» o «Navidad» "
                    "deciden el cupón navideño). En un sorteo lanzado conserva esa palabra.", 409)
        antes = campania.nombre
        for campo, valor in datos.items():
            setattr(campania, campo, valor)
        _validar(campania)
        campania.save()
        detalle = f"«{antes}» → «{campania.nombre}»" if antes != campania.nombre else ""
        _registrar(campania, T.EDITADA, actor, detalle)
        if campania.estado != E.BORRADOR and antes != campania.nombre:
            _actualizar_pases()
    return campania


def eliminar(pk, actor) -> None:
    with transaction.atomic():
        campania = _bloquear(pk)
        if campania.estado != E.BORRADOR:
            raise SorteoError("solo_borradores",
                              "Solo se borran borradores. Un sorteo lanzado queda en el historial.", 409)
        campania.delete()


def configurar_horarios(pk, datos, actor) -> Campania:
    """Solo admin; guarda con el mismo bloqueo usado al aprobar y deja constancia del cambio."""
    from usuarios.models import Usuario
    if actor.rol != Usuario.Rol.ADMIN:
        raise SorteoError("sin_permiso", "Solo administración puede configurar los horarios.", 403)
    motivo = _motivo(datos.get("motivo"))
    with transaction.atomic():
        campania = _bloquear(pk)
        corte = horarios.limite(campania)
        if campania.estado != E.BORRADOR and (corte is None or horarios.ahora() >= corte):
            raise SorteoError("revision_finalizada", "El plazo de revisión terminó y no se puede reabrir.", 409)
        antes = _texto_horario(campania)
        campania.horarios_validacion = datos["horarios_validacion"]
        campania.hora_cierre_validacion = datos["hora_cierre_validacion"]
        _validar(campania)
        campania.save(update_fields=["horarios_validacion", "hora_cierre_validacion"])
        _registrar(campania, T.EDITADA, actor,
                   f"Horarios: {motivo[:100]} · {antes} → {_texto_horario(campania)}")
    return campania


def _texto_horario(campania):
    franjas = ", ".join(f'{f["desde"]}-{f["hasta"]}' for f in campania.horarios_validacion) or "24 h"
    return f"{franjas}; corte {campania.hora_cierre_validacion:%H:%M}"


def lanzar(pk, actor) -> Campania:
    with transaction.atomic():
        campania = _bloquear(pk)
        if campania.estado != E.BORRADOR:
            raise SorteoError("no_es_borrador", "Solo se lanza un borrador.", 409)
        faltan = faltan_para_lanzar(campania)
        if faltan:
            raise SorteoError("no_se_puede_lanzar", " ".join(faltan), 409)
        campania.inicio = campania.inicio or hoy()
        campania.estado = E.ACTIVA
        campania.lanzada_por, campania.lanzada_en = actor, timezone.now()
        try:
            with transaction.atomic():
                campania.save()
        except IntegrityError as exc:
            raise SorteoError("otra_activa", "Ya hay otro sorteo activo.", 409) from exc
        _registrar(campania, T.LANZADA, actor, f"Bs {campania.bs_por_punto} = 1 punto")
        _actualizar_pases()
    return campania


def pausar(pk, actor, motivo) -> Campania:
    motivo = _motivo(motivo)
    with transaction.atomic():
        campania = _bloquear(pk)
        if campania.estado != E.ACTIVA:
            raise SorteoError("no_esta_activa", "Solo se pausa un sorteo activo.", 409)
        campania.estado = E.PAUSADA
        campania.save()
        _registrar(campania, T.PAUSADA, actor, motivo)
        _actualizar_pases()
    return campania


def reanudar(pk, actor) -> Campania:
    with transaction.atomic():
        campania = _bloquear(pk)
        if campania.estado != E.PAUSADA:
            raise SorteoError("no_esta_en_pausa", "Solo se reanuda un sorteo en pausa.", 409)
        if campania.cierre and campania.cierre < hoy():
            raise SorteoError("cierre_vencido",
                              "La fecha de cierre ya pasó: ciérralo o extiende sus fechas antes de reanudar.", 409)
        campania.estado = E.ACTIVA
        try:
            with transaction.atomic():
                campania.save()
        except IntegrityError as exc:
            raise SorteoError("otra_activa", "Ya hay otro sorteo activo.", 409) from exc
        _registrar(campania, T.REANUDADA, actor)
        _actualizar_pases()
    return campania


def extender(pk, actor, motivo, cierre=None, fecha_sorteo=None) -> Campania:
    """Alarga el cierre y/o la fecha del sorteo. Nunca los adelanta: sería injusto con quien ya participa."""
    motivo = _motivo(motivo)
    with transaction.atomic():
        campania = _bloquear(pk)
        if campania.estado not in EN_CURSO:
            raise SorteoError("no_en_curso", "Solo se extiende un sorteo activo o en pausa.", 409)
        corte = horarios.limite(campania)
        if corte is not None and horarios.ahora() >= corte:
            raise SorteoError("revision_finalizada", "El plazo de revisión terminó y no se puede reabrir.", 409)
        nuevo_cierre = cierre or campania.cierre
        nueva_fecha = fecha_sorteo or campania.fecha_sorteo
        errores = {}
        if campania.cierre and nuevo_cierre < campania.cierre:
            errores["cierre"] = "Solo se puede alargar: el cierre no se adelanta."
        if nuevo_cierre and nuevo_cierre < hoy():
            errores["cierre"] = "El nuevo cierre no puede estar en el pasado."
        if campania.fecha_sorteo and nueva_fecha < campania.fecha_sorteo:
            errores["fecha_sorteo"] = "Solo se puede postergar: el sorteo no se adelanta."
        if nueva_fecha and nuevo_cierre and nueva_fecha < nuevo_cierre:
            errores["fecha_sorteo"] = "El sorteo no puede ser antes del cierre."
        if errores:
            raise ValidationError(errores)
        if (nuevo_cierre, nueva_fecha) == (campania.cierre, campania.fecha_sorteo):
            raise ValidationError({"cierre": "Elige una fecha distinta de la actual."})
        detalle = []
        if nuevo_cierre != campania.cierre:
            detalle.append(f"cierre {_fecha(campania.cierre)} → {_fecha(nuevo_cierre)}")
        if nueva_fecha != campania.fecha_sorteo:
            detalle.append(f"sorteo {_fecha(campania.fecha_sorteo)} → {_fecha(nueva_fecha)}")
        # Las fechas de un sorteo lanzado están bloqueadas en el modelo; alargarlas es la única excepción.
        Campania.objects.filter(pk=campania.pk).update(cierre=nuevo_cierre, fecha_sorteo=nueva_fecha)
        campania.refresh_from_db()
        _registrar(campania, T.EXTENDIDA, actor, f"{'; '.join(detalle)}. Motivo: {motivo}")
        _actualizar_pases()
    return campania


def cerrar(pk, actor, motivo="") -> Campania:
    with transaction.atomic():
        campania = _bloquear(pk)
        if campania.estado not in EN_CURSO:
            raise SorteoError("no_en_curso", "Solo se cierra un sorteo activo o en pausa.", 409)
        motivo = _motivo(motivo, obligatorio=cierre_anticipado(campania))
        campania.estado = E.CERRADA
        campania.save()
        _registrar(campania, T.CERRADA, actor, motivo)
        _actualizar_pases()
    return campania


def cerrar_vencidas() -> int:
    """Cierra los sorteos cuya fecha de cierre ya pasó (lo llama el trabajador de Wallet en cada vuelta)."""
    cerradas = 0
    for pk in Campania.objects.filter(estado__in=EN_CURSO, cierre__lt=hoy()).values_list("pk", flat=True):
        with transaction.atomic():
            campania = _bloquear(pk)
            if campania.estado not in EN_CURSO or not campania.cierre or campania.cierre >= hoy():
                continue
            campania.estado = E.CERRADA
            campania.save()
            _registrar(campania, T.CERRADA_AUTO, None, f"Venció el {_fecha(campania.cierre)}.")
            _actualizar_pases()
            cerradas += 1
    return cerradas


# --- Para el panel ---------------------------------------------------------------------------------------

def _persona(usuario) -> str:
    if usuario is None:
        return "Sistema"
    return usuario.get_full_name() or usuario.email or usuario.get_username()


def datos_admin(campania) -> dict:
    eventos = list(campania.eventos.select_related("actor")[:20])
    dias = (campania.cierre - hoy()).days if campania.cierre and campania.estado in EN_CURSO else None
    return {
        "id": campania.pk,
        "nombre": campania.nombre,
        "estado": campania.estado,
        "bs_por_punto": str(campania.bs_por_punto),
        "monto_minimo_compra": str(campania.monto_minimo_compra),
        "prefijo_ticket": campania.prefijo_ticket,
        "ganadores_distintos": campania.ganadores_distintos,
        "edad_minima": campania.edad_minima,
        "tickets_emitidos": campania.ultimo_ticket,
        "inicio": campania.inicio.isoformat() if campania.inicio else None,
        "cierre": campania.cierre.isoformat() if campania.cierre else None,
        "fecha_sorteo": campania.fecha_sorteo.isoformat() if campania.fecha_sorteo else None,
        "horarios_validacion": campania.horarios_validacion,
        "hora_cierre_validacion": campania.hora_cierre_validacion.strftime("%H:%M"),
        "puede_configurar_horarios": campania.estado == E.BORRADOR or (
            horarios.limite(campania) is not None and horarios.ahora() < horarios.limite(campania)),
        "lanzada_en": campania.lanzada_en.isoformat() if campania.lanzada_en else None,
        "lanzada_por": _persona(campania.lanzada_por) if campania.lanzada_en else None,
        "dias_para_cierre": dias,
        "acciones": acciones(campania),
        "faltan_para_lanzar": faltan_para_lanzar(campania) if campania.estado == E.BORRADOR else [],
        "cierre_anticipado": campania.estado in EN_CURSO and cierre_anticipado(campania),
        "eventos": [{
            "tipo": e.tipo, "texto": e.get_tipo_display(), "actor": _persona(e.actor),
            "detalle": e.detalle, "creado_en": e.creado_en.isoformat(),
        } for e in eventos],
    }


# --- Pases de Wallet -----------------------------------------------------------------------------------

def resumen_pases() -> dict:
    conteo = {(p, s): 0 for p in PaseWallet.Plataforma.values for s in PaseWallet.Sync.values}
    # Contado en la base (antes traía todas las filas a Python: con millones de pases, lento y pesado).
    for fila in PaseWallet.objects.order_by().values("plataforma", "estado_sync").annotate(n=Count("pk")):
        conteo[(fila["plataforma"], fila["estado_sync"])] = fila["n"]
    return {
        plataforma.lower(): {estado.lower(): conteo[(plataforma, estado)] for estado in PaseWallet.Sync.values}
        for plataforma in PaseWallet.Plataforma.values
    }


def reintentar_pases_con_error() -> int:
    return PaseWallet.objects.filter(estado_sync=PaseWallet.Sync.ERROR).encolar(reiniciar_reintentos=True)
