"""Máscara de vegetación.

Por defecto ExG - ExR > 0 sobre la RGB [MN08], con ExG = 2g - r - b sobre coordenadas
cromáticas [W95] y ExR = 1,4r - g. Se excluyen sombras (V bajo) y superficies poco
saturadas (acolchado plástico, postes, suelo gris). Alternativa: Otsu sobre NDVI.
El fondo distorsiona los índices en tomate [G19]: por eso nunca se usa la foto completa.
"""

import numpy as np


def exg_exr(bgr):
    """ExG - ExR por píxel, con r, g, b cromáticos (cada canal dividido por la suma)."""
    b, g, r = (bgr[..., i].astype(np.float32) for i in range(3))
    suma = r + g + b
    suma[suma == 0] = 1.0
    r, g, b = r / suma, g / suma, b / suma
    return (2 * g - r - b) - (1.4 * r - g)


def _hsv(bgr):
    import cv2

    return cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)


def exclusiones(bgr, config):
    """Píxeles que nunca son vegetación: sombras y superficies poco saturadas."""
    hsv = _hsv(bgr)
    sombra = hsv[..., 2] < int(config.get("v_sombra", 45))
    gris = hsv[..., 1] < int(config.get("s_minima", 30))
    return sombra | gris


def _abrir(mascara, lado):
    import cv2

    if lado <= 1:
        return mascara
    nucleo = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (lado, lado))
    return cv2.morphologyEx(mascara.astype(np.uint8), cv2.MORPH_OPEN, nucleo).astype(bool)


def mascara_exg_exr(bgr, config, validos=None):
    mascara = (exg_exr(bgr) > 0) & ~exclusiones(bgr, config)
    if validos is not None:
        mascara &= validos
    return _abrir(mascara, int(config.get("apertura_px", 3)))


def mascara_otsu_ndvi(ndvi, config, bgr=None, validos=None):
    """Umbral de Otsu sobre el NDVI (alternativa configurable)."""
    import cv2

    finito = np.isfinite(ndvi)
    if validos is not None:
        finito &= validos
    if finito.sum() < 2:
        return np.zeros(ndvi.shape, dtype=bool)
    escalado = np.zeros(ndvi.shape, dtype=np.uint8)
    escalado[finito] = np.clip((ndvi[finito] + 1) * 127.5, 0, 255).astype(np.uint8)
    umbral, _ = cv2.threshold(escalado[finito].reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    mascara = finito & (escalado > umbral)
    if bgr is not None:
        mascara &= ~exclusiones(bgr, config)
    return _abrir(mascara, int(config.get("apertura_px", 3)))


def dosel(mascara, config):
    """Contorno del follaje: la máscara cerrada, para incluir hojas amarillas o cafés.

    Las hojas con clorosis o necrosis no pasan ExG - ExR > 0; para medir el daño foliar se
    buscan dentro del dosel (huecos de la máscara rodeados de follaje), no en el suelo.
    """
    import cv2

    lado = int(config.get("cierre_dosel_px", 25))
    if lado <= 1:
        return mascara.copy()
    nucleo = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (lado, lado))
    return cv2.morphologyEx(mascara.astype(np.uint8), cv2.MORPH_CLOSE, nucleo).astype(bool)


def cobertura(mascara, region=None):
    """Fracción (0-1) de la región cubierta por la máscara."""
    if region is None:
        region = np.ones(mascara.shape, dtype=bool)
    total = int(region.sum())
    return float((mascara & region).sum() / total) if total else 0.0
