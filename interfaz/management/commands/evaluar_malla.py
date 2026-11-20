"""Compara el detector de roturas con lo que marcó el operador en la pestaña Malla.

    python manage.py evaluar_malla                      # todos los vuelos exteriores procesados
    python manage.py evaluar_malla --fecha 2026-11-19 --sector LATERAL-E
    python manage.py evaluar_malla --detalle            # una línea por foto

Referencia (lo que "debería" detectar) de cada foto:
- las roturas MANUAL no descartadas y las AUTOMATICO confirmadas;
- si la foto no tiene ninguna, cuenta como "sin roturas" solo si fue revisada (por ejemplo con
  "Marcar sector sin daños"); si no, se omite porque no se sabe qué tiene.

El detector se corre de nuevo con la configuración actual de config.toml ([malla]), así que sirve
para probar umbrales sin tocar la base de datos. Una detección acierta si su recuadro se superpone
con uno de referencia (IoU ≥ --iou, o el centro de uno cae dentro del otro).
"""

from datetime import date
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from interfaz.models import DanoMalla, Imagen, Vuelo
from procesamiento import malla
from procesamiento.config import cargar_config
from procesamiento.malla import coinciden, iou


def emparejar(detectadas, referencia, umbral):
    """(aciertos, no detectadas, falsos positivos), emparejando cada referencia con una detección."""
    libres = list(range(len(detectadas)))
    aciertos = 0
    for ref in referencia:
        candidata = max(libres, key=lambda i: iou(detectadas[i], ref), default=None)
        if candidata is not None and coinciden(detectadas[candidata], ref, umbral):
            libres.remove(candidata)
            aciertos += 1
    return aciertos, len(referencia) - aciertos, len(libres)


def referencia_de(imagen):
    danos = [d for d in imagen.danos_malla.all() if d.estado != DanoMalla.Estado.DESCARTADO
             and (d.origen == DanoMalla.Origen.MANUAL or d.estado == DanoMalla.Estado.CONFIRMADO)]
    return [d.region for d in danos]


class Command(BaseCommand):
    help = "Mide aciertos, roturas no detectadas y falsos positivos del detector de la malla."

    def add_arguments(self, parser):
        parser.add_argument("--fecha", type=date.fromisoformat, help="Solo los vuelos exteriores de esta fecha")
        parser.add_argument("--sector", help="Solo este sector, p. ej. LATERAL-E")
        parser.add_argument("--iou", dest="umbral_iou", type=float, default=0.1, help="Superposición mínima para un acierto (0,1)")
        parser.add_argument("--detalle", action="store_true", help="Mostrar el resultado de cada foto")

    def handle(self, *args, fecha, sector, umbral_iou, detalle, **options):
        cfg = cargar_config()["malla"]
        imagenes = (Imagen.objects.filter(vuelo__tipo=Vuelo.Tipo.EXTERIOR, vuelo__estado=Vuelo.Estado.PROCESADO,
                                          banda=Imagen.Banda.RGB)
                    .select_related("sector", "vuelo").prefetch_related("danos_malla")
                    .order_by("vuelo__fecha", "sector__codigo", "num_disparo"))
        if fecha:
            imagenes = imagenes.filter(vuelo__fecha=fecha)
        if sector:
            imagenes = imagenes.filter(sector__codigo=sector)
        if not imagenes.exists():
            raise CommandError("No hay fotos de vuelos exteriores procesados con esos filtros.")

        total = {"fotos": 0, "omitidas": 0, "aciertos": 0, "no_detectadas": 0, "falsos": 0, "referencia": 0}
        for imagen in imagenes:
            referencia = referencia_de(imagen)
            if not referencia and imagen.revisada_en is None:
                total["omitidas"] += 1
                continue
            if not Path(imagen.ruta_original).is_file():
                self.stdout.write(self.style.WARNING(f"Falta el archivo {imagen.ruta_original}; se omite."))
                total["omitidas"] += 1
                continue
            detectadas = [d.region for d in malla.detectar_roturas(imagen.ruta_original, cfg)]
            aciertos, no_detectadas, falsos = emparejar(detectadas, referencia, umbral_iou)
            total["fotos"] += 1
            total["referencia"] += len(referencia)
            total["aciertos"] += aciertos
            total["no_detectadas"] += no_detectadas
            total["falsos"] += falsos
            if detalle:
                codigo = imagen.sector.codigo if imagen.sector_id else "-"
                self.stdout.write(f"{imagen.vuelo.fecha:%d/%m/%Y} {codigo:<10} {Path(imagen.ruta_original).name:<28} "
                                  f"marcadas {len(referencia)} · detectadas {len(detectadas)} · aciertos {aciertos} · "
                                  f"no detectadas {no_detectadas} · falsos positivos {falsos}")

        if not total["fotos"]:
            raise CommandError(f"Ninguna foto tiene referencia ({total['omitidas']} sin marcar ni revisar). "
                               "Marca las roturas a mano en la pestaña Malla o marca los sectores sin daños.")
        detectadas = total["aciertos"] + total["falsos"]
        precision = total["aciertos"] / detectadas if detectadas else None
        sensibilidad = total["aciertos"] / total["referencia"] if total["referencia"] else None
        self.stdout.write("")
        self.stdout.write(f"Fotos evaluadas: {total['fotos']} (omitidas sin referencia: {total['omitidas']})")
        self.stdout.write(f"Roturas marcadas: {total['referencia']} · aciertos: {total['aciertos']} · "
                          f"no detectadas: {total['no_detectadas']} · falsos positivos: {total['falsos']}")
        self.stdout.write("Precisión (detecciones correctas): "
                          + (f"{precision:.0%}" if precision is not None else "sin detecciones"))
        self.stdout.write("Sensibilidad (roturas encontradas): "
                          + (f"{sensibilidad:.0%}" if sensibilidad is not None else "sin roturas marcadas"))
