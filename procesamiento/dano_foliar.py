"""Daño foliar visible en la RGB: % del dosel con color de clorosis o necrosis.

Dos métodos (config.toml, [dano_foliar] metodo):
- "hsv": rangos fijos en HSV de OpenCV (valores PROVISIONALES).
- "kmeans_lab": K-means en Lab dentro del dosel; un grupo es daño si su centro cae en
  esos rangos. En estudios con OpenCV, el umbral fijo da más falsos positivos que
  K-means [REDALYC].
El resultado es una "anomalía detectada", nunca un diagnóstico.

Solo cuenta lo que está en las hojas (láminas foliares). Con fotos reales a ~3 m, tallos, pecíolos,
bordes de hoja contra el sol y frutos tienen los mismos colores que la clorosis; por eso, si se entrega
la máscara de vegetación, el daño se busca en las hojas (la vegetación sin lo delgado) y se descartan
los trazos delgados y los objetos redondos grandes (frutos). Los tamaños están en config.toml.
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


def _elipse(lado):
    import cv2

    lado = max(int(lado), 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (lado, lado))


def _abrir(mascara, lado):
    import cv2

    if int(lado) <= 1:
        return mascara
    return cv2.morphologyEx(mascara.astype(np.uint8), cv2.MORPH_OPEN, _elipse(lado)).astype(bool)


def _escala(config, ancho):
    """Las medidas en píxeles de la configuración son para el marco de `ancho_referencia_px`; en una foto
    de otro ancho se escalan en proporción (las áreas, al cuadrado)."""
    return ancho / float(config.get("ancho_referencia_px", 2592))


def _px(config, clave, defecto, escala):
    return int(round(float(config.get(clave, defecto)) * escala))


def _area(config, clave, defecto, escala):
    return int(round(float(config.get(clave, defecto)) * escala ** 2))


def _rellenar_huecos(mascara, area_max):
    """Rellena los huecos encerrados de hasta `area_max` píxeles (una mancha café o amarilla dentro de la
    hoja no es vegetación verde, pero es parte de la hoja)."""
    import cv2

    huecos = (~mascara).astype(np.uint8)
    n, etiquetas, stats, _ = cv2.connectedComponentsWithStats(huecos, connectivity=4)
    alto, ancho = mascara.shape
    salida = mascara.copy()
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        toca_borde = x == 0 or y == 0 or x + w == ancho or y + h == alto
        if area <= area_max and not toca_borde:
            salida[etiquetas == i] = True
    return salida


def laminas(vegetacion, dosel, config):
    """Hojas: la vegetación sin lo más delgado que `apertura_hoja_px` (tallos, pecíolos, guías), con sus
    manchas interiores y un margen para incluir el borde amarillento de la hoja, dentro del dosel."""
    import cv2

    escala = _escala(config, vegetacion.shape[1])
    hojas = _abrir(vegetacion, _px(config, "apertura_hoja_px", 21, escala))
    hojas = _rellenar_huecos(hojas, _area(config, "hueco_hoja_max_px", 4000, escala)).astype(np.uint8)
    margen = _px(config, "margen_hoja_px", 3, escala)
    if margen > 1:
        hojas = cv2.dilate(hojas, _elipse(margen))
    return hojas.astype(bool) & dosel


def _sin_frutos(danados, config, hsv=None):
    """Quita los frutos: manchas amarillas de color muy saturado (el tomate amarillo es mucho más intenso
    que una hoja amarillenta) o grandes y redondas o lisas. Las manchas cafés (necrosis) se conservan
    siempre: las del tizón son redondas, y el tomate naranjo o rojo maduro es más brillante que el rango
    de necrosis."""
    import cv2

    saturacion_min = float(config.get("fruto_saturacion_min", 155))
    h_amarillo = float(config.get("clorosis", {}).get("h_min", 20))
    area_min = _area(config, "fruto_area_min_px", 1500, _escala(config, danados.shape[1]))
    redondez_min = float(config.get("fruto_redondez_min", 0.85))
    n, etiquetas, stats, _ = cv2.connectedComponentsWithStats(danados.astype(np.uint8), connectivity=8)
    salida = danados.copy()
    for i in range(1, n):
        componente = etiquetas == i
        if hsv is not None:
            if float(np.median(hsv[..., 0][componente])) < h_amarillo:
                continue                                    # café: necrosis, no fruto
            if float(np.median(hsv[..., 1][componente])) >= saturacion_min:
                salida[componente] = False
                continue
        if stats[i, cv2.CC_STAT_AREA] < area_min:
            continue
        contornos, _ = cv2.findContours(componente.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        contorno = max(contornos, key=cv2.contourArea)
        casco = cv2.convexHull(contorno)
        area_casco, perimetro = cv2.contourArea(casco), cv2.arcLength(casco, True)
        redondo = perimetro and 4 * np.pi * area_casco / perimetro ** 2 >= redondez_min
        # Un fruto cortado por el borde de la foto ya no es redondo, pero sigue siendo liso y convexo.
        liso = area_casco and stats[i, cv2.CC_STAT_AREA] / area_casco >= float(config.get("fruto_solidez_min", 0.9))
        if redondo or liso:
            salida[componente] = False
    return salida


def medir(bgr, dosel, config, validos=None, vegetacion=None):
    """% de las hojas con daño y sus regiones principales.

    Con `vegetacion` (máscara ExG − ExR) se mide solo en las hojas y sin tallos ni frutos; sin ella, en
    todo el dosel (comportamiento anterior)."""
    import cv2

    dominio = dosel.copy()
    if validos is not None:
        dominio &= validos
    metodo = config.get("metodo", "hsv")
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    crudos = None
    if vegetacion is not None:
        crudos = _pixeles_hsv(hsv, config) & dominio
        # Solo dentro de las hojas: los tallos pálidos tienen color de clorosis y el suelo que se ve entre
        # las hojas tiene color de necrosis.
        dominio = laminas(vegetacion, dominio, config)
    total = int(dominio.sum())
    if total == 0:
        return Dano(0.0, [], config.get("etiqueta", "Anomalía detectada"), metodo)
    if metodo == "kmeans_lab":
        danados = _pixeles_kmeans(bgr, hsv, dominio, config)
    else:
        danados = (crudos if crudos is not None else _pixeles_hsv(hsv, config)) & dominio
    if vegetacion is not None:
        apertura = _px(config, "apertura_dano_px", 5, _escala(config, danados.shape[1]))
        danados = _sin_frutos(_abrir(danados, apertura), config, hsv)
    porcentaje = 100.0 * float(danados.sum()) / total
    return Dano(round(porcentaje, 2), regiones_principales(danados, config),
                config.get("etiqueta", "Anomalía detectada"), metodo)
