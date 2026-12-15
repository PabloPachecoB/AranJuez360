"""Tiendas del Paseo (NIT y sucursal) y si una factura es de una de ellas.

El QR de una factura electrónica trae el NIT del emisor y el CUF, y el CUF trae la sucursal del SIN que la emitió.
Con la lista de tiendas del Paseo, recepción ve al instante si la factura es de un local del Paseo o de otra
sucursal de la misma marca. Es un aviso: la decisión es de recepción.
"""
from django.db import transaction

from . import cuf as lector_cuf
from .compras import normalizar_nit
from .errores import SorteoError
from .models import CompraSorteo, TiendaPaseo


def datos(tienda: TiendaPaseo) -> dict:
    return {"id": tienda.pk, "nombre": tienda.nombre, "nit": tienda.nit, "sucursal": tienda.sucursal,
            "activa": tienda.activa}


def ubicacion(nit: str, cuf: str = "", numero: str = "") -> dict:
    """Dónde se emitió la factura, comparando con la lista. `estado`:

    - `sin_lista`: todavía no se cargó ninguna tienda (no se muestra nada);
    - `paseo`: NIT y sucursal de una tienda del Paseo (o NIT de una tienda sin sucursal fija);
    - `paseo_sin_sucursal`: el NIT es de una tienda del Paseo, pero sin CUF no se sabe la sucursal;
    - `otra_sucursal`: la marca está en el Paseo, pero la factura es de otra sucursal;
    - `desconocida`: el NIT no está en la lista.
    """
    try:
        nit = normalizar_nit(nit)
    except SorteoError:
        nit = ""
    activas = TiendaPaseo.objects.filter(activa=True)
    if not activas.exists():
        return {"estado": "sin_lista"}
    leido = lector_cuf.decodificar(cuf, nit=nit, numero=numero) if cuf else None
    sucursal = leido.sucursal if leido else None
    del_nit = list(activas.filter(nit=nit)) if nit else []
    base = {"sucursal": sucursal}
    if not del_nit:
        return {**base, "estado": "desconocida", "texto": "Este NIT no está en la lista de tiendas del Paseo."}
    nombre = del_nit[0].nombre
    if any(t.sucursal is None for t in del_nit):
        return {**base, "estado": "paseo", "tienda": nombre, "texto": f"Tienda del Paseo: {nombre}."}
    if sucursal is None:
        return {**base, "estado": "paseo_sin_sucursal", "tienda": nombre,
                "texto": f"El NIT es de {nombre} (tienda del Paseo). Sin CUF no se sabe la sucursal: mira la dirección."}
    for t in del_nit:
        if t.sucursal == sucursal:
            return {**base, "estado": "paseo", "tienda": t.nombre,
                    "texto": f"Tienda del Paseo: {t.nombre} (sucursal {sucursal})."}
    return {**base, "estado": "otra_sucursal", "tienda": nombre,
            "texto": f"Es de {nombre}, pero de la sucursal {sucursal}: no es la del Paseo."}


def lista() -> list[dict]:
    return [datos(t) for t in TiendaPaseo.objects.all()]


def crear(usuario, *, nombre: str, nit: str, sucursal: int | None) -> TiendaPaseo:
    nombre = " ".join((nombre or "").split())
    if not nombre:
        raise SorteoError("tienda_sin_nombre", "Escribe el nombre de la tienda.", 400)
    nit = normalizar_nit(nit)
    if len(nit) < 5:
        raise SorteoError("nit_invalido", "Revisa el NIT de la tienda.", 400)
    if sucursal is not None and not (0 <= sucursal <= 9999):
        raise SorteoError("sucursal_invalida", "La sucursal es un número de 0 a 9999.", 400)
    with transaction.atomic():
        existente = TiendaPaseo.objects.select_for_update().filter(nit=nit, sucursal=sucursal).first()
        if existente:
            if existente.activa:
                raise SorteoError("tienda_repetida", f"Ese NIT y sucursal ya están en la lista ({existente.nombre}).", 409)
            existente.nombre, existente.activa = nombre, True
            existente.save(update_fields=["nombre", "activa"])
            return existente
        return TiendaPaseo.objects.create(nombre=nombre, nit=nit, sucursal=sucursal, creada_por=usuario)


def cambiar_activa(pk: int, activa: bool) -> TiendaPaseo:
    tienda = TiendaPaseo.objects.filter(pk=pk).first()
    if tienda is None:
        raise SorteoError("no_encontrada", "No encontramos esa tienda.", 404)
    tienda.activa = activa
    tienda.save(update_fields=["activa"])
    return tienda


def vistas_fuera_de_lista(limite: int = 50) -> list[dict]:
    """NIT y sucursales de facturas aprobadas que no están en la lista: para cargarla rápido (o detectar abusos)."""
    activas = {(t.nit, t.sucursal) for t in TiendaPaseo.objects.filter(activa=True)}
    nits_libres = {nit for nit, suc in activas if suc is None}
    nits_conocidos = {nit for nit, _ in activas}
    conteo: dict[tuple[str, int | None], dict] = {}
    # Las últimas 5000 aprobadas alcanzan para ver qué tiendas faltan, sin recorrer toda la historia.
    filas = (CompraSorteo.objects.filter(estado=CompraSorteo.Estado.APROBADA).exclude(nit_emisor="")
             .order_by("-pk").values("nit_emisor", "cuf", "comprobante")[:5000])
    for fila in filas:
        nit = fila["nit_emisor"]
        if nit in nits_libres:
            continue
        leido = lector_cuf.decodificar(fila["cuf"], nit=nit, numero=fila["comprobante"]) if fila["cuf"] else None
        clave = (nit, leido.sucursal if leido else None)
        if clave in activas or (leido is None and nit in nits_conocidos):
            continue
        item = conteo.setdefault(clave, {"nit": nit, "sucursal": clave[1], "facturas": 0})
        item["facturas"] += 1
    return sorted(conteo.values(), key=lambda i: -i["facturas"])[:limite]
