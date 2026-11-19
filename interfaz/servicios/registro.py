"""Registro de un vuelo: cada Carga crea su Vuelo PENDIENTE y sus Imagen agrupadas por disparo.

Fotos del dron: se agrupan por el nombre DJI (una Imagen por banda). Fotos que no son del dron
(celular o cámara común): cada imagen JPG o PNG es su propio disparo, con banda RGB."""

from datetime import datetime
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from procesamiento.config import cargar_config
from procesamiento.lectura import Disparo, agrupar_disparos

from ..models import Carga, Imagen, Vuelo

EXTENSIONES_COMUNES = {".jpg", ".jpeg", ".png"}
EXIF_FECHA_ORIGINAL, EXIF_FECHA = 36867, 306  # DateTimeOriginal (sub-IFD Exif) y DateTime

TIPO_VUELO = {Carga.Tipo.INTERIOR: Vuelo.Tipo.INTERIOR, Carga.Tipo.EXTERIOR: Vuelo.Tipo.EXTERIOR}


def archivos_de(carpeta):
    """Archivos de la carpeta (sin subcarpetas), como rutas absolutas."""
    return [p for p in Path(carpeta).iterdir() if p.is_file()]


def fecha_exif(ruta):
    """Fecha de toma guardada en la foto (EXIF), o None si no la trae o no se puede leer."""
    from PIL import Image as PilImage

    try:
        with PilImage.open(ruta) as foto:
            exif = foto.getexif()
            texto = exif.get_ifd(0x8769).get(EXIF_FECHA_ORIGINAL) or exif.get(EXIF_FECHA)
        return datetime.strptime(str(texto).strip(), "%Y:%m:%d %H:%M:%S") if texto else None
    except (OSError, ValueError, SyntaxError):
        return None


def disparos_comunes(rutas):
    """Un Disparo RGB por foto JPG o PNG, ordenados por fecha de toma (EXIF) y luego por nombre."""
    fotos = [(fecha_exif(r), r) for r in sorted(map(Path, rutas)) if r.suffix.lower() in EXTENSIONES_COMUNES]
    fotos.sort(key=lambda f: (f[0] is None, f[0] or datetime.min, f[1].name.lower()))
    return [Disparo(num=i, tomada_en=fecha, archivos={"RGB": str(ruta)})
            for i, (fecha, ruta) in enumerate(fotos, start=1)]


@transaction.atomic
def registrar_vuelo(carga, carpeta, sintetico=False, nombres=None, origen=None, es_captura_dron=True):
    """Crea el Vuelo de la Carga y una Imagen por archivo reconocido. No copia los archivos.

    `origen` = carpeta de donde vinieron los archivos si `carpeta` es una copia (importar_carpeta --copiar).
    `es_captura_dron=False`: cada JPG o PNG se registra como un disparo RGB, sin exigir el nombre DJI."""
    carpeta = Path(carpeta).resolve()
    if es_captura_dron:
        agrupacion = agrupar_disparos(archivos_de(carpeta), nombres or cargar_config()["nombres"])
        disparos, posicionamiento = agrupacion.disparos, agrupacion.posicionamiento
    else:
        disparos, posicionamiento = disparos_comunes(archivos_de(carpeta)), []
    vuelo = Vuelo.objects.create(
        carga=carga,
        fecha=carga.fecha_vuelo,
        tipo=TIPO_VUELO[carga.tipo],
        carpeta_origen=str(origen or carpeta),
        archivos_posicionamiento=posicionamiento,
        sintetico=sintetico,
        es_captura_dron=es_captura_dron,
    )
    disparos = sorted(disparos, key=lambda d: (d.tomada_en or datetime.min, d.num))
    if len({d.num for d in disparos}) < len(disparos):
        # Varias misiones en la misma carpeta repiten números: se numeran en orden de toma.
        for i, disparo in enumerate(disparos, start=1):
            disparo.num = i
    imagenes = []
    for disparo in disparos:
        tomada = timezone.make_aware(disparo.tomada_en) if disparo.tomada_en else None
        for banda, ruta in disparo.archivos.items():
            imagenes.append(Imagen(
                vuelo=vuelo, num_disparo=disparo.num, banda=banda, tomada_en=tomada,
                ruta_original=ruta, zona=carga.zona, hilera=carga.hilera, sector=carga.sector,
            ))
    Imagen.objects.bulk_create(imagenes)
    return vuelo
