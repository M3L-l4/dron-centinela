"""Registro de un vuelo: cada Carga crea su Vuelo PENDIENTE y sus Imagen agrupadas por disparo."""

from datetime import datetime
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from procesamiento.config import cargar_config
from procesamiento.lectura import agrupar_disparos

from ..models import Carga, Imagen, Vuelo

TIPO_VUELO = {Carga.Tipo.INTERIOR: Vuelo.Tipo.INTERIOR, Carga.Tipo.EXTERIOR: Vuelo.Tipo.EXTERIOR}


def archivos_de(carpeta):
    """Archivos de la carpeta (sin subcarpetas), como rutas absolutas."""
    return [p for p in Path(carpeta).iterdir() if p.is_file()]


@transaction.atomic
def registrar_vuelo(carga, carpeta, sintetico=False, nombres=None, origen=None):
    """Crea el Vuelo de la Carga y una Imagen por archivo reconocido. No copia los archivos.

    `origen` = carpeta de donde vinieron los archivos si `carpeta` es una copia (importar_carpeta --copiar)."""
    nombres = nombres or cargar_config()["nombres"]
    carpeta = Path(carpeta).resolve()
    agrupacion = agrupar_disparos(archivos_de(carpeta), nombres)
    vuelo = Vuelo.objects.create(
        carga=carga,
        fecha=carga.fecha_vuelo,
        tipo=TIPO_VUELO[carga.tipo],
        carpeta_origen=str(origen or carpeta),
        archivos_posicionamiento=agrupacion.posicionamiento,
        sintetico=sintetico,
    )
    disparos = sorted(agrupacion.disparos, key=lambda d: (d.tomada_en or datetime.min, d.num))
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
