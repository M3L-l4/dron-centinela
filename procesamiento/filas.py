"""Separación de las bandas de hilera en tomas cenitales.

La orientación y el período de las líneas de cultivo salen del pico de la FFT 2D de la
máscara de vegetación. Cada píxel recibe el número de banda según la fase de esa onda:
las bandas van de un entresurco al siguiente, centradas en la línea de plantas.

Regla por defecto "central" (SUPUESTO ABIERTO): la banda que cruza el centro de la imagen
es la hilera indicada en la Carga. "imagen_completa" usa toda la imagen (solo para pruebas).
"""

from dataclasses import dataclass

import numpy as np

from .texto import decimal


@dataclass
class Orientacion:
    detectada: bool
    angulo_grados: float | None = None   # dirección de las hileras, 0 = horizontal
    periodo_px: float | None = None
    relacion_pico: float = 0.0
    frecuencia: tuple | None = None      # ciclos por píxel (fx, fy) a resolución completa
    fase: float | None = None
    motivo: str = ""


def detectar_orientacion(mascara, config):
    import cv2

    alto, ancho = mascara.shape
    lado = int(config.get("lado_fft", 512))
    escala = min(1.0, lado / max(alto, ancho))
    reducida = cv2.resize(mascara.astype(np.float32), None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    h, w = reducida.shape
    if reducida.std() == 0:
        return Orientacion(False, motivo="máscara vacía o uniforme: orientación no detectada")
    ventana = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    espectro = np.fft.fft2((reducida - reducida.mean()) * ventana)
    magnitud = np.abs(espectro)

    fy = np.fft.fftfreq(h)[:, None]   # ciclos por píxel reducido
    fx = np.fft.fftfreq(w)[None, :]
    radio = np.hypot(fx, fy)
    lado_min = min(h, w)
    periodo_min = float(config.get("periodo_min_frac", 0.04)) * lado_min
    periodo_max = float(config.get("periodo_max_frac", 0.70)) * lado_min
    banda = (radio >= 1 / periodo_max) & (radio <= 1 / max(periodo_min, 2.0))
    if not banda.any():
        return Orientacion(False, motivo="imagen demasiado pequeña: orientación no detectada")
    candidata = np.where(banda, magnitud, 0)
    iy, ix = np.unravel_index(np.argmax(candidata), candidata.shape)
    fondo = float(np.median(magnitud[banda])) or 1e-9
    relacion = float(candidata[iy, ix] / fondo)
    minima = float(config.get("relacion_pico_minima", 6.0))
    if relacion < minima:
        return Orientacion(False, relacion_pico=relacion,
                           motivo=f"orientación de hileras no detectada (pico {decimal(relacion, 1)} < {decimal(minima, 1)})")
    f_x, f_y = float(fx[0, ix]) * escala, float(fy[iy, 0]) * escala  # a ciclos por píxel completo
    periodo = 1 / float(np.hypot(f_x, f_y))
    # Las hileras son perpendiculares al vector de frecuencia.
    angulo = (np.degrees(np.arctan2(f_y, f_x)) + 90) % 180
    return Orientacion(True, float(angulo), periodo, relacion, (f_x, f_y), float(np.angle(espectro[iy, ix])))


def numerar_bandas(forma, orientacion):
    """Número de banda de cada píxel (enteros; las líneas de plantas en la fase 0)."""
    alto, ancho = forma
    y, x = np.mgrid[0:alto, 0:ancho].astype(np.float64)
    f_x, f_y = orientacion.frecuencia
    # La fase de la ventana de Hanning se mide respecto del origen de la imagen reducida,
    # que coincide con el de la imagen completa salvo medio píxel.
    fase = 2 * np.pi * (f_x * x + f_y * y) + orientacion.fase
    return np.floor(fase / (2 * np.pi) + 0.5).astype(np.int32)


def region_central(mascara, config):
    """Región de la hilera según la regla configurada. Devuelve (region, orientacion, motivo)."""
    regla = config.get("regla", "central")
    if regla == "imagen_completa":
        return np.ones(mascara.shape, dtype=bool), None, ""
    orientacion = detectar_orientacion(mascara, config)
    if not orientacion.detectada:
        return None, orientacion, orientacion.motivo
    bandas = numerar_bandas(mascara.shape, orientacion)
    alto, ancho = mascara.shape
    central = bandas[alto // 2, ancho // 2]
    return bandas == central, orientacion, ""
