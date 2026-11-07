"""Carga en la base de datos las zonas, hileras y sectores de malla de la casa sombra.

Se puede ejecutar las veces que se quiera: lo que ya existe no se duplica.

    python manage.py cargar_demo
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from interfaz.models import Hilera, SectorMalla, Zona

HILERAS_POR_ZONA = 6

# A-1 a A-4 cubren el tramo norte y B-1 a B-4 el tramo sur. Zonas con el mismo
# número cubren las mismas hileras: A-1 y B-1 las 1 a 6, A-2 y B-2 las 7 a 12…
ZONAS = ["A-1", "A-2", "A-3", "A-4", "B-1", "B-2", "B-3", "B-4"]

SECTORES = [
    *[(f"TECHO-{n}", SectorMalla.Tipo.TECHO, f"Paño {n} del techo") for n in range(1, 7)],
    ("LATERAL-N", SectorMalla.Tipo.LATERAL, "Lateral norte"),
    ("LATERAL-S", SectorMalla.Tipo.LATERAL, "Lateral sur"),
    ("LATERAL-E", SectorMalla.Tipo.LATERAL, "Lateral este"),
    ("LATERAL-O", SectorMalla.Tipo.LATERAL, "Lateral oeste"),
]


class Command(BaseCommand):
    help = "Crea las 8 zonas, las 48 hileras (24 por tramo) y 10 sectores de malla de ejemplo."

    @transaction.atomic
    def handle(self, *args, **options):
        creadas = {"zonas": 0, "hileras": 0, "sectores": 0}

        for numero, nombre in enumerate(ZONAS, start=1):
            zona, nueva = Zona.objects.get_or_create(nombre=nombre, defaults={"numero": numero})
            creadas["zonas"] += nueva
            tramo = Hilera.Tramo.NORTE if nombre.startswith("A") else Hilera.Tramo.SUR
            primera = (int(nombre[-1]) - 1) * HILERAS_POR_ZONA + 1
            for n in range(primera, primera + HILERAS_POR_ZONA):
                _, nueva = Hilera.objects.get_or_create(
                    codigo=f"H{n:02d}-{tramo}",
                    defaults={"numero": n, "tramo": tramo, "zona": zona},
                )
                creadas["hileras"] += nueva

        for codigo, tipo, descripcion in SECTORES:
            _, nuevo = SectorMalla.objects.get_or_create(
                codigo=codigo, defaults={"tipo": tipo, "descripcion": descripcion},
            )
            creadas["sectores"] += nuevo

        totales = {
            "zonas": Zona.objects.count(),
            "hileras": Hilera.objects.count(),
            "sectores": SectorMalla.objects.count(),
        }
        for clave in creadas:
            participio = "creados" if clave == "sectores" else "creadas"
            self.stdout.write(f"{clave.capitalize()}: {creadas[clave]} {participio}, {totales[clave]} en total.")
        self.stdout.write(self.style.SUCCESS("Datos de ejemplo listos."))
