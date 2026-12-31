"""Carga los cupones de papel desde un CSV (ver sorteo/fisicos.py).

Uso (en el VPS, el archivo entra por la entrada estándar; no queda dentro del contenedor):
    cat cupones.csv | docker compose exec -T backend python manage.py importar_tickets_fisicos - --campania 3
    cat cupones.csv | docker compose exec -T backend python manage.py importar_tickets_fisicos - --campania 3 --confirmar

Sin --confirmar solo revisa y muestra el resumen: no guarda nada.
"""

import sys

from django.core.management.base import BaseCommand, CommandError

from sorteo import fisicos
from sorteo.errores import SorteoError
from sorteo.models import Campania


class Command(BaseCommand):
    help = "Revisa (y con --confirmar carga) los tickets físicos de una campaña desde un CSV."

    def add_arguments(self, parser):
        parser.add_argument("archivo", help="Ruta del CSV, o - para leerlo de la entrada estándar.")
        parser.add_argument("--campania", type=int, required=True, help="Número (id) de la campaña.")
        parser.add_argument("--confirmar", action="store_true", help="Guarda los cupones si no hay errores.")

    def handle(self, *args, archivo, campania, confirmar=False, **opciones):
        crudo = sys.stdin.buffer.read() if archivo == "-" else open(archivo, "rb").read()
        try:
            if confirmar:
                r = fisicos.cargar(campania, crudo)
            else:
                c = Campania.objects.filter(pk=campania).first()
                if c is None:
                    raise CommandError("La campaña no existe.")
                r = fisicos.revisar(c, crudo)
        except SorteoError as exc:
            raise CommandError(exc.mensaje) from exc
        c = Campania.objects.get(pk=campania)
        self.stdout.write(f"Campaña {c.pk} «{c.nombre}» · contador {c.ultimo_ticket} · archivo SHA-256 {r.huella}")
        self.stdout.write(f"Filas en el archivo: {r.total} · nuevos: {len(r.filas)} · "
                          f"a completar: {len(r.completar)} · ya cargados: {r.ya_cargados} · anulados: {r.anulados}")
        if r.faltantes:
            muestra = ", ".join(map(str, r.faltantes[:30])) + (" …" if len(r.faltantes) > 30 else "")
            self.stdout.write(self.style.WARNING(f"Números sin cupón ({len(r.faltantes)}): {muestra}"))
        if r.sin_fecha or r.menores:
            self.stdout.write(self.style.WARNING(
                f"No entrarán a la lista oficial por la edad mínima ({c.edad_minima}): "
                f"{r.sin_fecha} sin fecha de nacimiento y {r.menores} de menores."))
        if r.errores:
            for e in r.errores:
                self.stdout.write(self.style.ERROR(e))
            raise CommandError(f"{len(r.errores)} error(es): no se guardó nada. Corrige el archivo y vuelve a revisar.")
        if confirmar:
            self.stdout.write(self.style.SUCCESS(f"Listo: {len(r.filas)} tickets físicos guardados y "
                                                 f"{len(r.completar)} completados."))
        else:
            self.stdout.write(self.style.SUCCESS("Revisión sin errores. Para guardar, repite con --confirmar."))
