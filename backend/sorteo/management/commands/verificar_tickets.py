"""Revisa los tickets de una campaña: números repetidos, fuera del contador y cuentas con tickets de más o de menos.

Uso: python manage.py verificar_tickets [--campania ID]. Sale con código 1 si encuentra algo, para usarlo en un
cron o antes de exportar la lista oficial. Solo lee; no imprime datos personales (solo ids de cuenta).
"""
from django.core.management.base import BaseCommand, CommandError

from sorteo.ranking import elegir_campania
from sorteo.tickets import verificar_integridad


class Command(BaseCommand):
    help = "Revisa que los tickets de una campaña no se repitan y coincidan con las compras aprobadas."

    def add_arguments(self, parser):
        parser.add_argument("--campania", type=int, help="Id de la campaña (por defecto, la que está en curso).")

    def handle(self, *args, **opciones):
        campania = elegir_campania(opciones.get("campania"))
        if campania is None:
            raise CommandError("No hay campañas lanzadas.")
        r = verificar_integridad(campania)
        self.stdout.write(f"Campaña {campania.pk} «{campania.nombre}»: {r['validos']} válidos, {r['anulados']} anulados, "
                          f"último número {r['ultimo_numero']}.")
        if r["fisicos"] or r["fisicos_anulados"]:
            self.stdout.write(f"Tickets físicos (papel): {r['fisicos']} válidos, {r['fisicos_anulados']} anulados.")
        if r["validos_de_cuentas_no_activas"]:
            self.stdout.write(f"Informativo: {r['validos_de_cuentas_no_activas']} tickets válidos de cuentas bloqueadas "
                              "o dadas de baja (no entran a la lista oficial).")
        if r["ok"]:
            self.stdout.write(self.style.SUCCESS("OK: ningún número repetido y cada cuenta tiene los tickets que le corresponden."))
            return
        if r["numeros_repetidos"]:
            self.stdout.write(self.style.ERROR(f"Números repetidos: {r['numeros_repetidos']}"))
        if r["numeros_fuera_de_rango"]:
            self.stdout.write(self.style.ERROR(f"Números fuera del contador: {r['numeros_fuera_de_rango']}"))
        if r["numeros_fisicos_usados_por_digitales"]:
            self.stdout.write(self.style.ERROR(
                f"Números de papel que también usa un ticket digital: {r['numeros_fisicos_usados_por_digitales']}"))
        if r["numeros_fisicos_fuera_de_rango"]:
            self.stdout.write(self.style.ERROR(
                f"Números de papel mayores que el contador: {r['numeros_fisicos_fuera_de_rango']}"))
        for d in r["cuentas_desfasadas"]:
            self.stdout.write(self.style.ERROR(
                f"Cuenta {d['cuenta']}: tiene {d['tiene']} tickets, le corresponden {d['le_corresponden']}."))
        raise CommandError("La revisión de tickets encontró problemas.")
