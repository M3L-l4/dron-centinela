"""Imprime la correlación ECC de cada vuelo, disparo y banda, y el motivo de exclusión.

    python manage.py reporte_alineacion              # todos los vuelos procesados
    python manage.py reporte_alineacion --vuelo 9    # solo algunos vuelos

Sirve para recalibrar `umbral_ecc` (procesamiento/config.toml) con tomas cenitales reales:
muestra cuánto correlaciona cada banda y el resumen por banda. No cambia el umbral ni los datos.
Las tomas oblicuas de prueba se siguen excluyendo.
"""

import statistics

from django.core.management.base import BaseCommand

from interfaz.models import Vuelo
from procesamiento.alineacion import umbral_de
from procesamiento.config import cargar_config
from procesamiento.texto import decimal

ORDEN = ("G", "R", "RE", "NIR", "RGB")


def motivo_banda(banda, ecc, umbral, referencia, ms_excluido):
    if banda == referencia:
        return "banda de referencia"
    if ecc is None:
        if banda == "RGB" and ms_excluido:
            return "no evaluada: el disparo ya se excluyó por las bandas multiespectrales"
        return "sin dato: la alineación no convergió o la banda no se procesó"
    if ecc < umbral:
        return f"excluida: ECC {decimal(ecc, 3)} < {decimal(umbral)}"
    return "aceptada"


class Command(BaseCommand):
    help = "Correlación ECC por vuelo, disparo y banda, con el motivo de exclusión (para recalibrar umbral_ecc)."

    def add_arguments(self, parser):
        parser.add_argument("--vuelo", type=int, nargs="+", help="Id de los vuelos (por defecto, todos los procesados)")

    def handle(self, *args, vuelo, **options):
        cfg = cargar_config()["alineacion"]
        umbral = float(cfg["umbral_ecc"])
        umbrales = {b: umbral_de(cfg, b) for b in ORDEN}
        referencia = cfg.get("banda_referencia", "R")
        vuelos = Vuelo.objects.filter(pk__in=vuelo) if vuelo else Vuelo.objects.exclude(estado=Vuelo.Estado.PENDIENTE)
        vuelos = vuelos.order_by("fecha", "pk").prefetch_related("imagenes")
        propios = "; ".join(f"{b} {decimal(v)}" for b, v in umbrales.items() if b != referencia and v != umbral)
        self.stdout.write(f"Umbral ECC actual: {decimal(umbral)}" + (f" ({propios})" if propios else "")
                          + f" (PROVISIONAL, config.toml). Referencia: banda {referencia}.")
        por_banda = {b: [] for b in ORDEN}
        if not vuelos:
            self.stdout.write("No hay vuelos procesados.")
            return
        for v in vuelos:
            self.stdout.write("")
            self.stdout.write(f"Vuelo {v.pk} · {v.fecha:%d/%m/%Y} · {v.get_tipo_display()} · {v.get_estado_display()}"
                              + (" · sintético" if v.sintetico else ""))
            if v.estado == Vuelo.Estado.ERROR:
                self.stdout.write(f"  Error: {v.mensaje_error}")
            disparos = {}
            for imagen in v.imagenes.all():
                disparos.setdefault(imagen.num_disparo, {})[imagen.banda] = imagen
            for num in sorted(disparos):
                grupo = disparos[num]
                principal = grupo.get("RGB") or grupo.get("R")
                metricas = (principal.metricas if principal else None) or {}
                if not metricas:
                    self.stdout.write(f"  Disparo {num}: sin análisis (incompleto o vuelo no procesado)")
                    continue
                confiable = metricas.get("confiable")
                estado = "usado" if confiable else "excluido"
                motivo = metricas.get("motivo") or ""
                self.stdout.write(f"  Disparo {num}: {estado}" + (f" · {motivo}" if motivo else ""))
                ms_excluido = str(motivo).startswith("no confiable")
                for banda in ORDEN:
                    if banda not in grupo:
                        continue
                    ecc = grupo[banda].calidad_alineacion
                    if banda != referencia and ecc is not None:
                        por_banda[banda].append(ecc)
                    self.stdout.write(f"    {banda:<3} ECC {decimal(ecc, 3) if ecc is not None else '—':>6}  "
                                      f"{motivo_banda(banda, ecc, umbrales[banda], referencia, ms_excluido)}")

        self.stdout.write("")
        self.stdout.write("Resumen por banda (todas las tomas listadas):")
        for banda, valores in por_banda.items():
            if not valores:
                continue
            bajo = sum(v < umbrales[banda] for v in valores)
            self.stdout.write(f"  {banda:<3} n={len(valores)}  mín {decimal(min(valores), 3)}  "
                              f"mediana {decimal(statistics.median(valores), 3)}  máx {decimal(max(valores), 3)}  "
                              f"bajo el umbral: {bajo}")
        self.stdout.write("Para recalibrar, usa solo vuelos cenitales reales; las tomas oblicuas se siguen excluyendo.")
