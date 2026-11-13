"""Disparos sintéticos para pruebas: hileras de tomate vistas desde arriba (SINTÉTICO).

Cada disparo tiene varias hileras paralelas, levemente giradas; la que cruza el centro
de la imagen lleva la condición pedida ("sana", "estres" de nutrición o "manchas") y las
demás son sanas. Las bandas G, RE y NIR se desplazan una cantidad conocida respecto de R,
y se agrega ruido. Los TIFF no traen XMP, así que la calibración queda en DN relativos.

Los valores de reflectancia son inventados para tener contrastes plausibles; no
representan mediciones de este cultivo.
"""

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

# Reflectancias inventadas (G, R, RE, NIR) y color RGB (B, G, R para OpenCV).
SUELO = {"G": 0.16, "R": 0.20, "RE": 0.12, "NIR": 0.24, "bgr": (150, 155, 160)}
HOJA = {"G": 0.08, "R": 0.04, "RE": 0.25, "NIR": 0.50, "bgr": (50, 130, 60)}
HOJA_ESTRES = {"G": 0.10, "R": 0.05, "RE": 0.32, "NIR": 0.45, "bgr": (55, 135, 75)}
MANCHA = {"G": 0.10, "R": 0.12, "RE": 0.20, "NIR": 0.25, "bgr": (30, 80, 140)}

DESPLAZAMIENTOS = {"G": (3.5, -2.25), "RE": (-4.0, 1.5), "NIR": (2.75, 3.25)}


def _campo(rng, forma, sigma):
    import cv2

    ruido = rng.standard_normal(forma).astype(np.float32)
    campo = cv2.GaussianBlur(ruido, (0, 0), sigma)
    return (campo - campo.mean()) / (campo.std() or 1)


def escena(ancho=480, alto=360, condicion="sana", angulo=8.0, periodo=72.0, margen=24, semilla=0):
    """Mapas de reflectancia por banda y RGB en un lienzo con margen (para poder desplazar)."""
    rng = np.random.default_rng(semilla)
    forma = (alto + 2 * margen, ancho + 2 * margen)
    y, x = np.mgrid[0:forma[0], 0:forma[1]].astype(np.float32)
    cx, cy = forma[1] / 2, forma[0] / 2
    a = np.radians(angulo)
    u = -np.sin(a) * (x - cx) + np.cos(a) * (y - cy)   # perpendicular a las hileras
    v = np.cos(a) * (x - cx) + np.sin(a) * (y - cy)    # a lo largo de la hilera
    k = np.round(u / periodo)
    distancia = np.abs(u - k * periodo)
    textura = _campo(rng, forma, 3.0)
    planta = (distancia < 0.3 * periodo) & (textura > -0.5)
    central = k == 0

    clase = np.zeros(forma, dtype=np.uint8)            # 0 suelo, 1 hoja, 2 estrés, 3 mancha
    clase[planta] = 1
    if condicion == "estres":
        clase[planta & central] = 2
    if condicion == "manchas":
        radio = 7
        for i in range(12):
            pv = (i - 5.5) * (ancho / 13)
            px = cx + np.cos(a) * pv
            py = cy + np.sin(a) * pv
            anillo = np.hypot(x - px, y - py)
            clase[anillo <= radio + 6] = 1            # follaje alrededor de la mancha
            clase[anillo <= radio] = 3

    brillo = 1 + 0.15 * _campo(rng, forma, 6.0)        # variación compartida por todas las bandas
    tablas = [SUELO, HOJA, HOJA_ESTRES, MANCHA]
    bandas = {}
    for b in ("G", "R", "RE", "NIR"):
        valores = np.array([t[b] for t in tablas], dtype=np.float32)
        bandas[b] = valores[clase] * brillo + rng.normal(0, 0.004, forma).astype(np.float32)
    colores = np.array([t["bgr"] for t in tablas], dtype=np.float32)
    bgr = colores[clase] * brillo[..., None] + rng.normal(0, 3, forma + (3,)).astype(np.float32)
    return bandas, np.clip(bgr, 0, 255).astype(np.uint8), margen


def _recortar(imagen, margen, ancho, alto, desplazamiento=(0.0, 0.0)):
    """banda(x) = escena(x + d): la banda queda desplazada en d respecto de R."""
    import cv2

    dx, dy = desplazamiento
    matriz = np.array([[1, 0, margen + dx], [0, 1, margen + dy]], dtype=np.float64)
    return cv2.warpAffine(imagen, matriz, (ancho, alto), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def disparo(ancho=480, alto=360, condicion="sana", desplazamientos=None, semilla=0, **kwargs):
    """Bandas (float, ya desplazadas) y RGB de un disparo, en memoria."""
    desplazamientos = DESPLAZAMIENTOS if desplazamientos is None else desplazamientos
    bandas, bgr, margen = escena(ancho, alto, condicion, semilla=semilla, **kwargs)
    salida = {b: _recortar(bandas[b], margen, ancho, alto, desplazamientos.get(b, (0.0, 0.0)))
              for b in bandas}
    return salida, _recortar(bgr, margen, ancho, alto)


def guardar_disparo(carpeta, num, tomada_en, condicion="sana", semilla=0, ancho=480, alto=360, desplazamientos=None):
    """Escribe los 6 archivos del disparo con los nombres del dron. Devuelve sus rutas."""
    import warnings

    import cv2
    import rasterio
    from rasterio.errors import NotGeoreferencedWarning

    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    bandas, bgr = disparo(ancho, alto, condicion, desplazamientos, semilla)
    base = f"DJI_{tomada_en:%Y%m%d%H%M%S}_{num:04d}"
    rutas = []
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        for banda, datos in bandas.items():
            ruta = carpeta / f"{base}_MS_{banda}.TIF"
            dn = np.clip(datos * 50000, 0, 65535).astype(np.uint16)
            with rasterio.open(ruta, "w", driver="GTiff", width=ancho, height=alto, count=1, dtype="uint16") as destino:
                destino.write(dn, 1)
            rutas.append(ruta)
    ok, jpg = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    for sufijo in ("D", "F"):
        ruta = carpeta / f"{base}_{sufijo}.JPG"
        jpg.tofile(ruta)
        rutas.append(ruta)
    return rutas


def guardar_jornada(carpeta, fecha, condiciones, disparos_por_hilera=2, semilla=0, **kwargs):
    """Una subcarpeta por hilera, con sus disparos. `condiciones` = [(clave, condicion), ...]."""
    carpetas = {}
    hora = datetime(fecha.year, fecha.month, fecha.day, 10, 0, 0)
    num = 1
    for i, (clave, condicion) in enumerate(condiciones):
        sub = Path(carpeta) / f"hilera_{clave}"
        for _ in range(disparos_por_hilera):
            guardar_disparo(sub, num, hora, condicion, semilla=semilla * 1000 + num, **kwargs)
            hora += timedelta(seconds=3)
            num += 1
        carpetas[clave] = sub
    return carpetas
