"""Crea un vuelo exterior de DEMOSTRACIÓN para probar la pestaña Malla sin el dron.

    python manage.py cargar_demo_malla                 # vuelo de hoy
    python manage.py cargar_demo_malla --fecha 2026-11-01   # otro (sirve para "Comparar con vuelo anterior")
    python manage.py cargar_demo_malla --borrar        # elimina todos los vuelos de demostración

Crea un Vuelo EXTERIOR ya PROCESADO, marcado sintetico=True (la pantalla lo muestra como DEMO), sin
Carga, con fotos generadas con Pillow en MEDIA_ROOT/demo_malla/: una malla cuadriculada con un
hueco dibujado, 2 fotos en cada uno de TECHO-2, TECHO-5 y LATERAL-N. Agrega una detección
AUTOMATICO PENDIENTE y una MANUAL CONFIRMADA. Nunca se ejecuta solo: solo a mano.
"""

import random
from math import cos, sin
import shutil
from datetime import date, datetime, time, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from interfaz.models import DanoMalla, Imagen, SectorMalla, Vuelo

CARPETA = "demo_malla"
SECTORES = ["TECHO-2", "TECHO-5", "LATERAL-N"]
FOTOS_POR_SECTOR = 2
ANCHO, ALTO = 960, 720


def _foto(destino, semilla):
    """Dibuja la malla cuadriculada con un hueco. Devuelve la región normalizada del hueco."""
    from PIL import Image as PilImage
    from PIL import ImageDraw, ImageFilter

    azar = random.Random(semilla)
    # Fondo: el cultivo visto a través de la malla (verdes y tierra).
    foto = PilImage.new("RGB", (ANCHO, ALTO), (88, 112, 74))
    dibujo = ImageDraw.Draw(foto)
    for _ in range(140):
        x, y, r = azar.randint(0, ANCHO), azar.randint(0, ALTO), azar.randint(18, 60)
        tono = azar.choice([(70, 104, 58), (104, 128, 80), (122, 108, 84), (60, 90, 52)])
        dibujo.ellipse((x - r, y - r, x + r, y + r), fill=tono)
    foto = foto.filter(ImageFilter.GaussianBlur(6))
    dibujo = ImageDraw.Draw(foto)

    # Hueco: polígono irregular donde no se dibujan los hilos.
    cx, cy = azar.randint(220, ANCHO - 220), azar.randint(180, ALTO - 180)
    radio = azar.randint(55, 95)
    puntos = []
    for i in range(11):
        angulo = i / 11 * 6.2832
        r = radio * azar.uniform(0.6, 1.15)
        puntos.append((cx + r * cos(angulo) * 1.3, cy + r * sin(angulo)))
    mascara = PilImage.new("L", (ANCHO, ALTO), 0)
    ImageDraw.Draw(mascara).polygon(puntos, fill=255)

    # Malla: hilos claros cada 12 px, sobre una capa que se recorta con el hueco.
    malla = PilImage.new("RGBA", (ANCHO, ALTO), (0, 0, 0, 0))
    hilos = ImageDraw.Draw(malla)
    paso, color = 12, (228, 232, 226, 235)
    for x in range(0, ANCHO, paso):
        hilos.line((x, 0, x, ALTO), fill=color, width=2)
    for y in range(0, ALTO, paso):
        hilos.line((0, y, ANCHO, y), fill=color, width=2)
    # Costura del paño.
    hilos.line((0, ALTO * 0.82, ANCHO, ALTO * 0.80), fill=(200, 204, 198, 255), width=7)
    transparente = PilImage.new("RGBA", (ANCHO, ALTO), (0, 0, 0, 0))
    malla = PilImage.composite(transparente, malla, mascara)
    foto = PilImage.alpha_composite(foto.convert("RGBA"), malla)
    # Bordes deshilachados del hueco.
    dibujo = ImageDraw.Draw(foto)
    for (x0, y0), (x1, y1) in zip(puntos, puntos[1:] + puntos[:1]):
        dibujo.line((x0, y0, x1, y1), fill=(236, 238, 232, 255), width=2)
        dibujo.line((x0, y0, x0 + azar.randint(-14, 14), y0 + azar.randint(-14, 14)), fill=(236, 238, 232, 255), width=2)

    destino.parent.mkdir(parents=True, exist_ok=True)
    foto.convert("RGB").save(destino, "JPEG", quality=86)
    xs, ys = [p[0] for p in puntos], [p[1] for p in puntos]
    margen = 10
    return {
        "x": round(max(min(xs) - margen, 0) / ANCHO, 4), "y": round(max(min(ys) - margen, 0) / ALTO, 4),
        "w": round((min(max(xs) + margen, ANCHO) - max(min(xs) - margen, 0)) / ANCHO, 4),
        "h": round((min(max(ys) + margen, ALTO) - max(min(ys) - margen, 0)) / ALTO, 4),
    }


def crear(fecha, semilla=0):
    sectores = {s.codigo: s for s in SectorMalla.objects.filter(codigo__in=SECTORES)}
    if len(sectores) < len(SECTORES):
        raise CommandError("Faltan los sectores de malla. Ejecuta antes python manage.py cargar_demo.")
    marca = f"{fecha:%Y%m%d}-{timezone.now():%H%M%S%f}"
    carpeta = Path(settings.MEDIA_ROOT) / CARPETA / marca
    archivos = []
    for i, codigo in enumerate(SECTORES):
        for j in range(FOTOS_POR_SECTOR):
            num = i * FOTOS_POR_SECTOR + j + 1
            nombre = f"DEMO_{fecha:%Y%m%d}_{num:04d}_D.JPG"
            region = _foto(carpeta / nombre, semilla * 100 + num + fecha.toordinal())
            archivos.append((num, codigo, nombre, region))
    hora = timezone.make_aware(datetime.combine(fecha, time(10, 0)))
    with transaction.atomic():
        vuelo = Vuelo.objects.create(
            fecha=fecha, tipo=Vuelo.Tipo.EXTERIOR, estado=Vuelo.Estado.PROCESADO, sintetico=True,
            carpeta_origen=str(carpeta), procesado_en=timezone.now(),
            mensaje_error="",
        )
        imagenes = {}
        for num, codigo, nombre, region in archivos:
            imagenes[num] = (Imagen.objects.create(
                vuelo=vuelo, sector=sectores[codigo], num_disparo=num, banda=Imagen.Banda.RGB,
                tomada_en=hora + timedelta(seconds=20 * num), ruta_original=str(carpeta / nombre),
                ruta_miniatura=f"{CARPETA}/{marca}/{nombre}",
            ), region)
        # TECHO-2, foto 1: lo que entregaría un detector futuro, por confirmar.
        imagen, region = imagenes[1]
        DanoMalla.objects.create(imagen=imagen, region=region, severidad=DanoMalla.Severidad.MODERADA,
                                 origen=DanoMalla.Origen.AUTOMATICO, confianza=0.82)
        # LATERAL-N, foto 2: rotura marcada por el operador.
        imagen, region = imagenes[6]
        DanoMalla.objects.create(imagen=imagen, region=region, severidad=DanoMalla.Severidad.GRAVE,
                                 origen=DanoMalla.Origen.MANUAL, estado=DanoMalla.Estado.CONFIRMADO,
                                 nota="DEMO · rotura junto a la costura")
    return vuelo


def borrar_demo():
    """Elimina los vuelos de demostración (y sus archivos dentro de MEDIA_ROOT/demo_malla)."""
    raiz = (Path(settings.MEDIA_ROOT) / CARPETA).resolve()
    vuelos = [v for v in Vuelo.objects.filter(tipo=Vuelo.Tipo.EXTERIOR, sintetico=True, carga__isnull=True)
              if Path(v.carpeta_origen).resolve().parent == raiz]
    for vuelo in vuelos:
        carpeta = Path(vuelo.carpeta_origen).resolve()
        vuelo.delete()
        shutil.rmtree(carpeta, ignore_errors=True)
    return len(vuelos)


class Command(BaseCommand):
    help = "Crea un vuelo exterior de DEMOSTRACIÓN (3 sectores, fotos generadas con Pillow) para la pestaña Malla."

    def add_arguments(self, parser):
        parser.add_argument("--fecha", type=date.fromisoformat, help="AAAA-MM-DD (por defecto, hoy)")
        parser.add_argument("--semilla", type=int, default=0)
        parser.add_argument("--borrar", action="store_true", help="Elimina los vuelos de demostración")

    def handle(self, *args, fecha, semilla, borrar: bool, **options):
        if borrar:
            n = borrar_demo()
            self.stdout.write(self.style.SUCCESS(f"Se eliminaron {n} vuelo{'s' if n != 1 else ''} de demostración."))
            return
        fecha = fecha or timezone.localdate()
        vuelo = crear(fecha, semilla)
        self.stdout.write(f"Vuelo exterior DEMO del {fecha:%d/%m/%Y} (id {vuelo.pk}): "
                          f"{len(SECTORES) * FOTOS_POR_SECTOR} fotos en {', '.join(SECTORES)}, "
                          "1 detección automática pendiente y 1 rotura manual confirmada.")
        self.stdout.write(self.style.SUCCESS("Ábrelo en /malla/. Para quitarlo: python manage.py cargar_demo_malla --borrar"))
