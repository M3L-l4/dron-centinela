from pathlib import PureWindowsPath

from django import template

from ..datos_demo import NIVELES

register = template.Library()


@register.filter
def texto_nivel(nivel):
    """"warn" -> "Observación"."""
    return NIVELES.get(nivel, nivel)


@register.filter
def nombre_archivo(ruta):
    """"D:\\DCIM\\DJI_0001_D.JPG" o "cargas/x/DJI_0001_D.JPG" -> "DJI_0001_D.JPG"."""
    return PureWindowsPath(str(ruta or "")).name
