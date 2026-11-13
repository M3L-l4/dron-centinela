"""Registra un vuelo desde una carpeta copiada de la tarjeta SD, sin subir los archivos por el navegador.

    python manage.py importar_carpeta D:\\DCIM\\DJI_202609101521_004 --zona A-3 --hilera 15
    python manage.py importar_carpeta <ruta> --tipo exterior --sector TECHO-3

Por defecto los archivos se quedan donde están (cada vuelo puede pesar varios GB) y solo se
guardan sus rutas: si la carpeta se mueve o el disco se desconecta, el vuelo queda en ERROR al
reprocesarlo. Con --copiar los archivos se copian a MEDIA_ROOT/importados/ y el vuelo ya no
depende de la carpeta original. Después hay que ejecutar `procesar_vuelos`.
"""

import shutil
from datetime import date
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from interfaz.models import Carga, Hilera, SectorMalla, Vuelo, Zona
from interfaz.servicios.registro import archivos_de, registrar_vuelo
from procesamiento.config import cargar_config
from procesamiento.lectura import agrupar_disparos


class Command(BaseCommand):
    help = "Crea la Carga, el Vuelo (PENDIENTE) y sus Imagen a partir de una carpeta del dron."

    def add_arguments(self, parser):
        parser.add_argument("ruta", help="Carpeta con los archivos DJI_… del vuelo")
        parser.add_argument("--tipo", choices=["interior", "exterior"], default="interior")
        parser.add_argument("--zona", help="Zona del vuelo interior, p. ej. A-3")
        parser.add_argument("--hilera", type=int, help="Número de hilera (opcional; debe ser de la zona)")
        parser.add_argument("--sector", help="Sector de malla del vuelo exterior, p. ej. TECHO-3")
        parser.add_argument("--fecha", type=date.fromisoformat,
                            help="Fecha del vuelo AAAA-MM-DD (por defecto, la del primer disparo)")
        parser.add_argument("--forzar", action="store_true", help="Importar aunque la carpeta ya se haya importado")
        parser.add_argument("--copiar", action="store_true",
                            help="Copiar los archivos a media/importados/ en vez de dejarlos en la carpeta original")

    def handle(self, *args, ruta, tipo, zona, hilera, sector, fecha, forzar, copiar, **options):
        carpeta = Path(ruta).resolve()
        if not carpeta.is_dir():
            raise CommandError(f"La carpeta {carpeta} no existe.")
        zona_obj = hilera_obj = sector_obj = None
        if tipo == "interior":
            if not zona:
                raise CommandError("Un vuelo interior necesita --zona (por ejemplo --zona A-3).")
            if sector:
                raise CommandError("Un vuelo interior no lleva --sector.")
            zona_obj = Zona.objects.filter(nombre=zona).first()
            if zona_obj is None:
                raise CommandError(f"No existe la zona {zona}. ¿Ejecutaste python manage.py cargar_demo?")
            if hilera is not None:
                hilera_obj = Hilera.objects.filter(zona=zona_obj, numero=hilera).first()
                if hilera_obj is None:
                    raise CommandError(f"La hilera {hilera} no pertenece a la zona {zona}.")
        else:
            if zona or hilera:
                raise CommandError("Un vuelo exterior no lleva zona ni hilera.")
            if not sector:
                raise CommandError("Un vuelo exterior necesita --sector (por ejemplo --sector TECHO-3).")
            sector_obj = SectorMalla.objects.filter(codigo=sector).first()
            if sector_obj is None:
                raise CommandError(f"No existe el sector {sector}.")

        if not forzar and Vuelo.objects.filter(carpeta_origen=str(carpeta)).exists():
            raise CommandError(f"La carpeta {carpeta} ya se importó. Usa --forzar para importarla otra vez.")

        nombres = cargar_config()["nombres"]
        agrupacion = agrupar_disparos(archivos_de(carpeta), nombres)
        if not agrupacion.disparos:
            raise CommandError("La carpeta no tiene archivos con nombres DJI_AAAAMMDDHHMMSS_NNNN_….")
        if fecha is None:
            primera = min((d.tomada_en for d in agrupacion.disparos if d.tomada_en), default=None)
            fecha = primera.date() if primera else timezone.localdate()

        destino, carpeta_carga = carpeta, str(carpeta)
        if copiar:
            relativa = Path("importados") / f"{timezone.localtime():%Y%m%d-%H%M%S}-{carpeta.name}"
            destino = Path(settings.MEDIA_ROOT) / relativa
            if destino.exists():
                raise CommandError(f"La carpeta de destino {destino} ya existe. Espera un segundo y reintenta.")
            copiar_archivos(agrupacion, destino)
            carpeta_carga = relativa.as_posix()
            self.stdout.write(f"Archivos copiados a {destino}.")
        try:
            with transaction.atomic():
                carga = Carga.objects.create(
                    fecha_vuelo=fecha, tipo=tipo, carpeta=carpeta_carga,
                    n_imagenes=sum(len(d.archivos) for d in agrupacion.disparos),
                    zona=zona_obj, hilera=hilera_obj, sector=sector_obj,
                )
                vuelo = registrar_vuelo(carga, destino, nombres=nombres, origen=carpeta)
        except Exception:
            if copiar:
                shutil.rmtree(destino, ignore_errors=True)
            raise

        incompletos = sum(not d.completo for d in agrupacion.disparos)
        self.stdout.write(f"Vuelo {vuelo.pk} del {fecha:%d/%m/%Y}: {len(agrupacion.disparos)} disparos, "
                          f"{vuelo.imagenes.count()} archivos, {len(agrupacion.posicionamiento)} de posicionamiento.")
        if incompletos:
            self.stdout.write(self.style.WARNING(f"{incompletos} disparos no traen las 4 bandas y no se analizarán."))
        if agrupacion.ignorados:
            self.stdout.write(f"{len(agrupacion.ignorados)} archivos ignorados por no tener nombre del dron.")
        if not copiar:
            self.stdout.write("Los archivos quedan en la carpeta original: no la muevas ni la borres "
                              "(o usa --copiar).")
        self.stdout.write(self.style.SUCCESS("Vuelo registrado como PENDIENTE. Ejecuta python manage.py procesar_vuelos."))


def copiar_archivos(agrupacion, destino):
    """Copia los archivos reconocidos (disparos y posicionamiento); los ignorados no se copian."""
    destino.mkdir(parents=True)
    rutas = [r for d in agrupacion.disparos for r in d.archivos.values()]
    rutas += list(agrupacion.posicionamiento)
    try:
        for ruta in rutas:
            shutil.copy2(ruta, destino / Path(ruta).name)
    except OSError as error:
        shutil.rmtree(destino, ignore_errors=True)
        raise CommandError(f"No se pudieron copiar los archivos a {destino}: {error}") from error
