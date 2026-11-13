"""Crea una jornada SINTÉTICA de vuelos interiores para probar el análisis sin el dron.

    python manage.py generar_vuelo_sintetico
    python manage.py procesar_vuelos --una-vez

Genera una Carga y un Vuelo (marcado sintetico=True) por hilera, todos con la misma fecha:
hileras sanas, una con estrés de nutrición (NDRE bajo) y una con manchas en la RGB. Las
bandas G, RE y NIR van desplazadas una cantidad conocida y tienen ruido. Los archivos
quedan en MEDIA_ROOT/sinteticos/.
"""

from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from interfaz.models import Carga, Hilera
from interfaz.servicios.registro import registrar_vuelo
from procesamiento import sintetico

HILERAS = ["H13-N", "H14-N", "H15-N", "H16-N", "H17-N", "H18-N", "H19-N", "H20-N"]
ESTRES, MANCHAS = "H15-N", "H20-N"


def generar(fecha, semilla=0, disparos=2, ancho=480, alto=360, carpeta=None):
    """Devuelve los Vuelo creados. Una hilera con estrés (H15-N) y otra con manchas (H20-N)."""
    hileras = {h.codigo: h for h in Hilera.objects.filter(codigo__in=HILERAS).select_related("zona")}
    if len(hileras) < len(HILERAS):
        raise CommandError("Faltan hileras en la base de datos. Ejecuta antes python manage.py cargar_demo.")
    condiciones = [(c, "estres" if c == ESTRES else "manchas" if c == MANCHAS else "sana") for c in HILERAS]
    carpeta = Path(carpeta or Path(settings.MEDIA_ROOT) / "sinteticos" / f"{fecha:%Y%m%d}-{timezone.now():%H%M%S%f}")
    subcarpetas = sintetico.guardar_jornada(carpeta, fecha, condiciones, disparos, semilla, ancho=ancho, alto=alto)
    vuelos = []
    with transaction.atomic():
        for codigo, sub in subcarpetas.items():
            hilera = hileras[codigo]
            carga = Carga.objects.create(
                fecha_vuelo=fecha, tipo=Carga.Tipo.INTERIOR, n_imagenes=6 * disparos,
                carpeta=str(sub), zona=hilera.zona, hilera=hilera,
            )
            vuelos.append(registrar_vuelo(carga, sub, sintetico=True))
    return vuelos


class Command(BaseCommand):
    help = "Genera una jornada sintética (8 hileras, una con estrés y una con manchas) en estado PENDIENTE."

    def add_arguments(self, parser):
        parser.add_argument("--fecha", type=date.fromisoformat, help="AAAA-MM-DD (por defecto, hoy)")
        parser.add_argument("--semilla", type=int, default=0)
        parser.add_argument("--disparos", type=int, default=2, help="Disparos por hilera")

    def handle(self, *args, fecha, semilla, disparos, **options):
        fecha = fecha or timezone.localdate()
        vuelos = generar(fecha, semilla, disparos)
        self.stdout.write(f"{len(vuelos)} vuelos SINTÉTICOS del {fecha:%d/%m/%Y} en estado PENDIENTE "
                          f"(estrés en {ESTRES}, manchas en {MANCHAS}).")
        self.stdout.write(self.style.SUCCESS("Ejecuta python manage.py procesar_vuelos --una-vez para analizarlos."))
