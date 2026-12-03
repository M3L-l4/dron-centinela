"""Procesa a mano los vuelos PENDIENTE (respaldo: las cargas web se procesan solas al subirlas).

    python manage.py procesar_vuelos --una-vez              # procesa lo pendiente y termina
    python manage.py procesar_vuelos --intervalo 60         # revisa cada 60 s hasta Ctrl+C
    python manage.py procesar_vuelos --recuperar --una-vez  # antes, retoma los que quedaron en PROCESANDO
    python manage.py procesar_vuelos --reprocesar-malla --una-vez   # vuelve a detectar roturas

`--recuperar` supone que no hay otro análisis en curso (ni el servidor procesando una carga).
`--reprocesar-malla` vuelve a PENDIENTE los vuelos exteriores procesados (o con error) para pasarles
el detector actual. Solo se reemplazan las detecciones automáticas pendientes de revisar: las
roturas marcadas a mano y las ya confirmadas o descartadas se conservan.

Se puede ejecutar las veces que se quiera: solo toma vuelos PENDIENTE y no duplica resultados.
"""

import time

from django.core.management.base import BaseCommand

from interfaz.models import Vuelo
from interfaz.servicios.procesador import procesar_pendientes, recuperar_colgados
from procesamiento.config import cargar_config, cargar_umbrales


class Command(BaseCommand):
    help = "Analiza los vuelos PENDIENTE y guarda sus resultados (PROCESADO o ERROR)."

    def add_arguments(self, parser):
        parser.add_argument("--una-vez", action="store_true", help="Procesar lo pendiente y terminar")
        parser.add_argument("--intervalo", type=int, help="Segundos entre revisiones (por defecto, config.toml)")
        parser.add_argument("--recuperar", action="store_true",
                            help="Volver a PENDIENTE los vuelos que quedaron en PROCESANDO (p. ej. tras detener el servidor)")
        parser.add_argument("--reprocesar-malla", action="store_true",
                            help="Volver a pasar el detector de roturas a los vuelos exteriores ya procesados")

    def handle(self, *args, una_vez, intervalo, recuperar, reprocesar_malla, **options):
        if recuperar:
            self.stdout.write(f"Vuelos retomados: {recuperar_colgados()}.")
        if reprocesar_malla:
            n = (Vuelo.objects.filter(tipo=Vuelo.Tipo.EXTERIOR, estado__in=[Vuelo.Estado.PROCESADO, Vuelo.Estado.ERROR])
                 .update(estado=Vuelo.Estado.PENDIENTE))
            self.stdout.write(f"Vuelos exteriores por reprocesar: {n}.")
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
