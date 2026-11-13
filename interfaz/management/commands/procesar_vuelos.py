"""Procesa en segundo plano los vuelos PENDIENTE.

    python manage.py procesar_vuelos --una-vez        # procesa lo pendiente y termina
    python manage.py procesar_vuelos --intervalo 60   # revisa cada 60 s hasta Ctrl+C

Se puede ejecutar las veces que se quiera: solo toma vuelos PENDIENTE y no duplica resultados.
"""

import time

from django.core.management.base import BaseCommand

from interfaz.models import Vuelo
from interfaz.servicios.procesador import procesar_pendientes
from procesamiento.config import cargar_config, cargar_umbrales


class Command(BaseCommand):
    help = "Analiza los vuelos PENDIENTE y guarda sus resultados (PROCESADO o ERROR)."

    def add_arguments(self, parser):
        parser.add_argument("--una-vez", action="store_true", help="Procesar lo pendiente y terminar")
        parser.add_argument("--intervalo", type=int, help="Segundos entre revisiones (por defecto, config.toml)")

    def handle(self, *args, una_vez, intervalo, **options):
        config = cargar_config()
        umbrales = cargar_umbrales()
        intervalo = intervalo or int(config["proceso"]["intervalo_segundos"])
        while True:
            for vuelo, estado in procesar_pendientes(config, umbrales, salida=self.stdout.write):
                if estado == Vuelo.Estado.ERROR:
                    vuelo.refresh_from_db()
                    self.stdout.write(self.style.ERROR(f"  Vuelo {vuelo.pk}: error. {vuelo.mensaje_error}"))
                else:
                    self.stdout.write(self.style.SUCCESS(f"  Vuelo {vuelo.pk}: procesado."))
            if una_vez:
                break
            try:
                time.sleep(intervalo)
            except KeyboardInterrupt:
                break
        self.stdout.write("Sin vuelos pendientes.")
