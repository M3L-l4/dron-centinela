"""Daño foliar visible en la RGB: % del dosel con color de clorosis o necrosis.

Dos métodos (config.toml, [dano_foliar] metodo):
- "hsv": rangos fijos en HSV de OpenCV (valores PROVISIONALES).
- "kmeans_lab": K-means en Lab dentro del dosel; un grupo es daño si su centro cae en
  esos rangos. En estudios con OpenCV, el umbral fijo da más falsos positivos que
  K-means [REDALYC].
El resultado es una "anomalía detectada", nunca un diagnóstico.
"""

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Dano:
    porcentaje: float
    regiones: list = field(default_factory=list)   # recuadros en píxeles {x, y, w, h, area}
    etiqueta: str = "Anomalía detectada"
    metodo: str = "hsv"


def _en_rango(h, s, v, rango):
    return ((h >= rango["h_min"]) & (h <= rango["h_max"]) & (s >= rango["s_min"])
            & (v >= rango["v_min"]) & (v <= rango.get("v_max", 255)))


def _pixeles_hsv(hsv, config):
    h, s, v = (hsv[..., i].astype(np.int32) for i in range(3))
    return _en_rango(h, s, v, config["clorosis"]) | _en_rango(h, s, v, config["necrosis"])


def _pixeles_kmeans(bgr, hsv, dominio, config):
    import cv2

    k = int(config.get("k", 4))
    n = int(dominio.sum())
    if n < k:
        return np.zeros(dominio.shape, dtype=bool)
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)[dominio].astype(np.float32)
    criterio = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
    cv2.setRNGSeed(0)
    _, etiquetas, centros = cv2.kmeans(lab, k, None, criterio, 3, cv2.KMEANS_PP_CENTERS)
    centros_bgr = cv2.cvtColor(centros.reshape(1, -1, 3).clip(0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    centros_hsv = cv2.cvtColor(centros_bgr, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(np.int32)
    danados = _pixeles_hsv(centros_hsv.reshape(1, -1, 3), config).reshape(-1)
    salida = np.zeros(dominio.shape, dtype=bool)
    salida[dominio] = danados[etiquetas.reshape(-1)]
    return salida


def regiones_principales(danados, config):
    import cv2

    n, _, stats, _ = cv2.connectedComponentsWithStats(danados.astype(np.uint8), connectivity=8)
    minima = int(config.get("area_minima_px", 30))
    regiones = [
        {"x": int(x), "y": int(y), "w": int(w), "h": int(h), "area": int(area)}
        for x, y, w, h, area in stats[1:n]
        if area >= minima
    ]
    regiones.sort(key=lambda r: r["area"], reverse=True)
    return regiones[: int(config.get("max_regiones", 3))]


def medir(bgr, dosel, config, validos=None):
    """% del dosel con daño y sus regiones principales."""
    import cv2

    dominio = dosel.copy()
    if validos is not None:
        dominio &= validos
    total = int(dominio.sum())
    metodo = config.get("metodo", "hsv")
    if total == 0:
        return Dano(0.0, [], config.get("etiqueta", "Anomalía detectada"), metodo)
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    if metodo == "kmeans_lab":
        danados = _pixeles_kmeans(bgr, hsv, dominio, config)
    else:
        danados = _pixeles_hsv(hsv, config) & dominio
    porcentaje = 100.0 * float(danados.sum()) / total
    return Dano(round(porcentaje, 2), regiones_principales(danados, config),
                config.get("etiqueta", "Anomalía detectada"), metodo)
