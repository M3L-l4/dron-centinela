from django import template

from ..datos_demo import NIVELES

register = template.Library()


@register.filter
def texto_nivel(nivel):
    """"warn" -> "Observación"."""
    return NIVELES.get(nivel, nivel)
