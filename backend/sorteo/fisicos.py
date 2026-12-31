"""Carga de los cupones de papel (tickets físicos) desde la hoja de registro, para la lista oficial del sorteo.

El archivo es un CSV guardado desde Excel, con una fila por cupón y estas columnas (en cualquier orden):
número, nombres, apellidos, cédula, fecha de nacimiento y teléfono. Separador «;» o «,».

- Primero se revisa todo y no se guarda nada si hay un solo error (todo o nada).
- Un número solo se carga si es menor o igual al contador de la campaña y ningún ticket digital lo usa:
  los digitales siguen desde el contador (p. ej. físicos 1 a 552, digitales desde 553).
- Volver a cargar el mismo cupón con los mismos datos no lo duplica. Si le faltaba la fecha de nacimiento o el
  teléfono y el archivo los trae, se completan. Con otros datos es un error: se corrige anulando el anterior en el
  admin y cargando de nuevo.
- Un cupón anulado no revive al volver a cargar el mismo archivo: solo entra si trae datos distintos.
- Después de exportar la lista oficial ya no se cargan más: la lista no debe cambiar.
"""

import csv
import hashlib
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

from django.core.exceptions import ValidationError
from django.db import transaction

from .campanias import _registrar
from .errores import SorteoError
from .identidad import clave_cedula, nacidos_hasta, normalizar_cedula
from .models import Campania, EventoCampania, TicketFisico, TicketSorteo

COLUMNAS = {
    "numero": ("numero", "nro", "n", "no", "ticket", "cupon", "numero de ticket", "numero de cupon", "n cupon"),
    "nombres": ("nombres", "nombre"),
    "apellidos": ("apellidos", "apellido"),
    "cedula": ("cedula", "ci", "c i", "carnet", "cedula de identidad", "nro de cedula de identidad",
               "nro de cedula", "documento"),
    "fecha_nacimiento": ("fecha de nacimiento", "fecha nacimiento", "fecha_nacimiento", "nacimiento",
                         "fecha nac"),
    "celular": ("telefono", "celular", "cel", "telf", "tel"),
}
OBLIGATORIAS = ("numero", "nombres", "apellidos", "cedula")
MAX_ERRORES = 50


@dataclass
class Revision:
    filas: list = field(default_factory=list)  # dicts listos para guardar (solo los nuevos)
    completar: list = field(default_factory=list)  # (cupón ya cargado, {campo vacío: valor del archivo})
    ya_cargados: int = 0
    anulados: int = 0  # filas iguales a un cupón anulado: no se cargan
    errores: list = field(default_factory=list)
    faltantes: list = field(default_factory=list)  # números sin cupón entre 1 y el mayor del archivo
    sin_fecha: int = 0
    menores: int = 0
    huella: str = ""
    total: int = 0

    @property
    def ok(self) -> bool:
        return not self.errores


def _clave(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", texto).split())


def _decodificar(crudo: bytes) -> str:
    for codificacion in ("utf-8-sig", "cp1252"):  # Excel en Windows guarda en cp1252 si no se elige UTF-8
        try:
            return crudo.decode(codificacion)
        except UnicodeDecodeError:
            continue
    raise SorteoError("archivo_invalido", "No se pudo leer el archivo: guárdalo como CSV (UTF-8).", 400)


def _fecha(valor: str):
    valor = (valor or "").strip()
    if not valor:
        return None
    valor = valor.split(" ")[0]  # Excel a veces agrega la hora
    for formato in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y", "%d/%m/%y"):
        try:
            fecha = datetime.strptime(valor, formato).date()
        except ValueError:
            continue
        if fecha.year < 1900 or fecha > date.today():
            raise ValueError
        return fecha
    raise ValueError


def _numero(valor: str) -> int:
    digitos = re.sub(r"\D", "", valor or "")
    if not digitos or int(digitos) < 1:
        raise ValueError
    return int(digitos)


def _misma_persona(t: TicketFisico, datos: dict) -> bool:
    return (t.nombres.casefold() == datos["nombres"].casefold()
            and t.apellidos.casefold() == datos["apellidos"].casefold()
            and clave_cedula(t.cedula) == clave_cedula(datos["cedula"]))


OPCIONALES = ("fecha_nacimiento", "celular")


def _contradice(t: TicketFisico, datos: dict) -> bool:
    """Otra persona, u otra fecha o teléfono que los guardados (un dato vacío no contradice)."""
    return not _misma_persona(t, datos) or any(
        getattr(t, c) and datos[c] and getattr(t, c) != datos[c] for c in OPCIONALES)


def leer(crudo: bytes) -> tuple[list[tuple[int, dict]], str]:
    """Filas del archivo como (línea, {columna: texto}). Lanza SorteoError si faltan columnas."""
    texto = _decodificar(crudo)
    primera = texto.splitlines()[0] if texto.strip() else ""
    separador = ";" if primera.count(";") >= primera.count(",") else ","
    lector = csv.reader(io.StringIO(texto), delimiter=separador)
    encabezado = next(lector, None) or []
    indices = {}
    for i, nombre in enumerate(encabezado):
        clave = _clave(nombre)
        for columna, alias in COLUMNAS.items():
            if clave in alias and columna not in indices:
                indices[columna] = i
    faltan = [c for c in OBLIGATORIAS if c not in indices]
    if faltan:
        raise SorteoError("columnas_faltantes",
                          "Faltan columnas en el archivo: " + ", ".join(faltan) +
                          ". La primera fila debe tener: número; nombres; apellidos; cédula; fecha de nacimiento; "
                          "teléfono.", 400)
    filas = []
    for linea, valores in enumerate(lector, start=2):
        if not any(v.strip() for v in valores):
            continue
        filas.append((linea, {c: (valores[i].strip() if i < len(valores) else "") for c, i in indices.items()}))
    return filas, hashlib.sha256(crudo).hexdigest()


def revisar(campania: Campania, crudo: bytes) -> Revision:
    """Revisa el archivo contra la campaña sin guardar nada."""
    filas, huella = leer(crudo)
    r = Revision(huella=huella, total=len(filas))

    def error(linea, texto):
        if len(r.errores) < MAX_ERRORES:
            r.errores.append(f"Fila {linea}: {texto}")

    if not filas:
        r.errores.append("El archivo no tiene cupones.")
        return r
    if campania.eventos.filter(tipo=EventoCampania.Tipo.TICKETS_CSV).exists():
        r.errores.append("La lista oficial de esta campaña ya se exportó: no se cargan más cupones.")
        return r
    digitales = set(TicketSorteo.objects.filter(campania=campania).values_list("numero", flat=True))
    cargados, anulados = {}, {}
    for t in TicketFisico.objects.filter(campania=campania):
        if t.anulado:
            anulados.setdefault(t.numero, []).append(t)
        else:
            cargados[t.numero] = t
    vistos = {}
    referencia = nacidos_hasta(campania.edad_minima, campania.fecha_sorteo or date.today())
    for linea, f in filas:
        try:
            numero = _numero(f["numero"])
        except ValueError:
            error(linea, f"número de cupón inválido «{f['numero']}».")
            continue
        if numero in vistos:
            error(linea, f"el cupón {numero} está repetido (también en la fila {vistos[numero]}).")
            continue
        vistos[numero] = linea
        if numero > campania.ultimo_ticket:
            error(linea, f"el cupón {numero} es mayor que el contador de la campaña ({campania.ultimo_ticket}). "
                         "Primero fija el contador en el último número de papel.")
            continue
        if numero in digitales:
            error(linea, f"el número {numero} ya es de un ticket digital.")
            continue
        nombres, apellidos = " ".join(f["nombres"].split()), " ".join(f["apellidos"].split())
        if not nombres or not apellidos:
            error(linea, f"al cupón {numero} le falta el nombre o el apellido.")
            continue
        if len(nombres) > 80 or len(apellidos) > 80:
            error(linea, f"el nombre o el apellido del cupón {numero} es demasiado largo.")
            continue
        try:
            cedula = normalizar_cedula(f["cedula"])
        except ValidationError:
            error(linea, f"la cédula «{f['cedula']}» del cupón {numero} no es válida.")
            continue
        try:
            nacimiento = _fecha(f.get("fecha_nacimiento", ""))
        except ValueError:
            error(linea, f"la fecha de nacimiento «{f.get('fecha_nacimiento')}» del cupón {numero} no es válida "
                         "(usa día/mes/año).")
            continue
        celular = re.sub(r"[^\d+]", "", f.get("celular", ""))[:30]
        datos = {"numero": numero, "nombres": nombres, "apellidos": apellidos, "cedula": cedula,
                 "fecha_nacimiento": nacimiento, "celular": celular}
        previo = cargados.get(numero)
        if previo is not None:
            if _contradice(previo, datos):
                error(linea, f"el cupón {numero} ya está cargado con otros datos. Si hay que corregirlo, anúlalo "
                             "en el admin y vuelve a cargarlo.")
                continue
            nuevos = {c: datos[c] for c in OPCIONALES if datos[c] and not getattr(previo, c)}
            if nuevos:
                r.completar.append((previo, nuevos))
            else:
                r.ya_cargados += 1
            nacimiento = nacimiento or previo.fecha_nacimiento
        elif any(_misma_persona(t, datos) and all(not datos[c] or getattr(t, c) == datos[c] for c in OPCIONALES)
                 for t in anulados.get(numero, ())):
            r.anulados += 1
            continue
        else:
            r.filas.append(datos)
        if campania.edad_minima:
            if nacimiento is None:
                r.sin_fecha += 1
            elif nacimiento > referencia:
                r.menores += 1
    if vistos:
        tiene = set(vistos) | set(cargados) | set(anulados)
        r.faltantes = [n for n in range(1, max(tiene) + 1) if n not in tiene]
    return r


def cargar(campania_id: int, crudo: bytes) -> Revision:
    """Revisa y, si no hay errores, guarda los cupones nuevos (todo o nada) y lo deja en el historial."""
    with transaction.atomic():
        campania = Campania.objects.select_for_update().filter(pk=campania_id).first()
        if campania is None:
            raise SorteoError("campania_no_existe", "La campaña no existe.", 404)
        r = revisar(campania, crudo)
        if not r.ok:
            return r
        TicketFisico.objects.bulk_create([TicketFisico(campania=campania, lote=r.huella, **d) for d in r.filas])
        for ticket, nuevos in r.completar:
            for campo, valor in nuevos.items():
                setattr(ticket, campo, valor)
            ticket.save(update_fields=list(nuevos))
        if r.filas or r.completar:
            _registrar(campania, EventoCampania.Tipo.TICKETS_FISICOS, None,
                       f"{len(r.filas)} tickets físicos cargados y {len(r.completar)} completados "
                       f"({r.ya_cargados} ya estaban, {r.anulados} anulados). "
                       f"Archivo SHA-256: {r.huella}")
    return r


def en_la_lista(campania: Campania):
    """Cupones de papel que entran a la lista oficial: no anulados, con cédula y con la edad mínima cumplida."""
    fisicos = TicketFisico.objects.filter(campania=campania, anulado=False).exclude(cedula="")
    if campania.edad_minima:
        fisicos = fisicos.filter(fecha_nacimiento__lte=nacidos_hasta(campania.edad_minima,
                                                                     campania.fecha_sorteo or date.today()))
    return fisicos


def fuera_de_la_lista(campania: Campania) -> dict:
    validos = TicketFisico.objects.filter(campania=campania, anulado=False)
    if not campania.edad_minima:
        return {"sin_fecha_nacimiento": 0, "menores": 0}
    referencia = nacidos_hasta(campania.edad_minima, campania.fecha_sorteo or date.today())
    return {"sin_fecha_nacimiento": validos.filter(fecha_nacimiento__isnull=True).count(),
            "menores": validos.filter(fecha_nacimiento__gt=referencia).count()}
