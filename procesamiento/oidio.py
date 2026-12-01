"""Posibles manchas de oídio en la foto RGB de un disparo, solo por color (sin entrenamiento).

El oídio (polvillo blanco) deja en el haz de la hoja manchas blanquecinas o grisáceas: píxeles muy claros (V
alto) y casi sin color (S bajo). Se buscan solo dentro del dosel de la hilera central (con sus huecos
rellenos, porque la máscara de vegetación deja fuera justo lo que no es verde), así que el cielo, el suelo y
lo que hay entre hileras no cuentan. Los brillos de la luz sobre las hojas quedan fuera por ser casi blancos
puros (V sobre `v_max`) o por ser manchas más chicas que `area_minima_px`.

No distingue plagas (mosca blanca, cochinilla, etc.) ni confirma la enfermedad: es una pista para revisar en
terreno. Todo PROVISIONAL, ver la sección [oidio] de config.toml.
"""

from dataclasses import dataclass, field

import numpy as np

from .dano_foliar import _area, _escala, _px, _rellenar_huecos


@dataclass
class Oidio:
    porcentaje: float                       # % del área analizada (dosel de la hilera) con manchas blancas
    regiones: list = field(default_factory=list)   # recuadros {x, y, w, h, area} en px, de mayor a menor


def blanquecinos(bgr, config):
    """Píxeles blanquecinos o grisáceos: suavizado leve y luego V alto y S bajo (escala HSV de OpenCV)."""
    import cv2

    lado = _px(config, "desenfoque_px", 5, _escala(config, bgr.shape[1]))
    lado = max(1, lado + (lado % 2 == 0))   # el kernel gaussiano debe ser impar
    suave = cv2.GaussianBlur(bgr, (lado, lado), 0) if lado > 1 else bgr
    hsv = cv2.cvtColor(suave, cv2.COLOR_BGR2HSV)
    s, v = hsv[..., 1], hsv[..., 2]
    brillo = (v > int(config.get("v_max", 250))).astype(np.uint8)
    margen = _px(config, "margen_brillo_px", 3, _escala(config, bgr.shape[1]))
    if margen > 0 and brillo.any():
        # El borde de un brillo, suavizado, también queda claro y gris: se descarta junto con el brillo.
        brillo = cv2.dilate(brillo, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * margen + 1, 2 * margen + 1)))
    return (v >= int(config.get("v_min", 170))) & (s <= int(config.get("s_max", 40))) & ~brillo.astype(bool)


def medir(bgr, dosel, config, validos=None):
    """% del dosel de la hilera cubierto por manchas blanquecinas de al menos `area_minima_px`."""
    import cv2

    escala = _escala(config, bgr.shape[1])
    area_analizada = _rellenar_huecos(dosel.astype(bool), _area(config, "hueco_max_px", 4000, escala))
    if validos is not None:
        area_analizada &= validos
    total = int(area_analizada.sum())
    if total == 0:
        return Oidio(0.0)

    manchas = blanquecinos(bgr, config) & area_analizada
    area_minima = max(1, _area(config, "area_minima_px", 60, escala))
    n, etiquetas, stats, _ = cv2.connectedComponentsWithStats(manchas.astype(np.uint8), connectivity=8)
    grandes = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] >= area_minima]
    cubierto = int(sum(stats[i, cv2.CC_STAT_AREA] for i in grandes))
    regiones = sorted(({"x": int(stats[i, 0]), "y": int(stats[i, 1]), "w": int(stats[i, 2]), "h": int(stats[i, 3]),
                        "area": int(stats[i, 4])} for i in grandes), key=lambda r: -r["area"])
    return Oidio(round(100.0 * cubierto / total, 2), regiones[:int(config.get("max_regiones", 3))])
