"""Contrato del detector de roturas de la malla antiáfido (vuelos exteriores).

El detector todavía no existe: `detectar_roturas` devuelve siempre una lista vacía.
`procesar_vuelos` ya la invoca y guarda cada detección como DanoMalla AUTOMATICO PENDIENTE,
para que un detector futuro solo tenga que implementar esta función.
"""

from dataclasses import dataclass

LEVE, MODERADA, GRAVE = "LEVE", "MODERADA", "GRAVE"


@dataclass
class Deteccion:
    region: dict                 # recuadro normalizado 0 a 1: {"x", "y", "w", "h"}
    confianza: float | None      # 0 a 1, si el detector la entrega
    severidad_sugerida: str      # LEVE, MODERADA o GRAVE


def detectar_roturas(ruta_imagen):
    """Posibles roturas en la imagen. Sin implementar: devuelve []."""
    return []
