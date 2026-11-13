"""Índices de vegetación por disparo, solo sobre los píxeles seleccionados [P15, G19, SENS24].

NDVI = (NIR - R)/(NIR + R), NDRE = (NIR - RE)/(NIR + RE), GNDVI = (NIR - G)/(NIR + G)
y el cociente NDRE/NDVI. Nunca se promedia la foto completa.
"""

import numpy as np

NOMBRES = ("ndvi", "ndre", "gndvi", "ndre_ndvi")


def normalizado(a, b, epsilon=1e-6):
    """(a - b)/(a + b) protegido: nan donde el denominador es menor que epsilon."""
    a = a.astype(np.float32)
    b = b.astype(np.float32)
    denominador = a + b
    with np.errstate(divide="ignore", invalid="ignore"):
        valor = (a - b) / denominador
    valor[~np.isfinite(denominador) | (np.abs(denominador) < epsilon)] = np.nan
    return valor


def cociente(a, b, epsilon=1e-6):
    with np.errstate(divide="ignore", invalid="ignore"):
        valor = a / b
    valor[~np.isfinite(b) | (np.abs(b) < epsilon)] = np.nan
    return valor


def mapas(bandas, epsilon=1e-6):
    """Mapas por píxel de cada índice. `bandas` = {"G", "R", "RE", "NIR"} alineadas."""
    ndvi = normalizado(bandas["NIR"], bandas["R"], epsilon)
    ndre = normalizado(bandas["NIR"], bandas["RE"], epsilon)
    gndvi = normalizado(bandas["NIR"], bandas["G"], epsilon)
    return {"ndvi": ndvi, "ndre": ndre, "gndvi": gndvi, "ndre_ndvi": cociente(ndre, ndvi, epsilon)}


def resumen(mapas_indices, seleccion):
    """Mediana y percentiles 10 y 90 de cada índice dentro de `seleccion` (máscara booleana)."""
    salida = {"n_pixeles": int(seleccion.sum())}
    for nombre in NOMBRES:
        valores = mapas_indices[nombre][seleccion]
        valores = valores[np.isfinite(valores)]
        if valores.size == 0:
            salida[nombre] = None
            continue
        p10, p50, p90 = np.percentile(valores, [10, 50, 90])
        salida[nombre] = {"p10": round(float(p10), 4), "p50": round(float(p50), 4), "p90": round(float(p90), 4)}
    return salida
