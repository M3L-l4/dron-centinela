"""Corrección radiométrica y geométrica de cada banda según la DJI Mavic 3M Image Processing Guide
(v1.0, 2023-08) [DJI]. Las fórmulas, con su número de ecuación y página, están en
docs/metadatos_dron.md.

Cada paso se aplica solo si el XMP trae sus etiquetas, y el resultado dice qué pasos se
aplicaron. La guía expresa la reflectancia como ρ = (I_cam × pCam) / Irradiance × ρ_NIR
(Ec. 4–6); ρ_NIR es un factor de conversión que no viene en los metadatos, y sin panel de
reflectancia no se puede obtener. Por eso el resultado es siempre RELATIVO: comparable entre
bandas y disparos, y suficiente para índices normalizados, pero no reflectancia absoluta.
"""

from dataclasses import dataclass, field

import numpy as np

from .lectura import lista_numeros, numero

RELATIVA = "RELATIVA"
COMPLETA = "COMPLETA"


@dataclass
class BandaCalibrada:
    datos: np.ndarray          # float32
    pasos: list = field(default_factory=list)
    faltantes: list = field(default_factory=list)


def corregir_vineteo(imagen, xmp):
    """[DJI] Ec. 7 y 8 (pág. 8): I(x, y) × (k5·r⁶ + k4·r⁵ + … + k0·r + 1,0),
    con r = √((x − CenterX)² + (y − CenterY)²) y Center = CalibratedOpticalCenterX/Y.
    VignettingData = k[0] … k[5]."""
    k = lista_numeros(xmp, "VignettingData")
    cx, cy = numero(xmp, "CalibratedOpticalCenterX"), numero(xmp, "CalibratedOpticalCenterY")
    if len(k) < 6 or cx is None or cy is None:
        return imagen, False
    alto, ancho = imagen.shape
    y, x = np.mgrid[0:alto, 0:ancho].astype(np.float32)
    r = np.hypot(x - np.float32(cx), y - np.float32(cy))
    factor = np.ones_like(r)
    potencia = np.ones_like(r)
    for coef in k[:6]:          # k0·r + k1·r² + … + k5·r⁶
        potencia = potencia * r
        factor = factor + np.float32(coef) * potencia
    return imagen * factor, True


def corregir_distorsion(imagen, xmp):
    """[DJI] Paso 2 (pág. 9): cv2.undistort con la matriz de cámara
    [(fx, 0, CenterX + cx), (0, fy, CenterY + cy), (0, 0, 1)] y [k1, k2, p1, p2, k3] de DewarpData
    ("yyyy-mm-dd; fx, fy, cx, cy, k1, k2, p1, p2, k3"; cx, cy con origen en el centro de la foto).
    La guía pide no cambiar la matriz con newcameramtx."""
    import cv2

    texto = xmp.get("DewarpData", "")
    parametros = texto.split(";", 1)[-1] if ";" in texto else texto
    d = lista_numeros({"d": parametros}, "d")
    centro_x, centro_y = numero(xmp, "CalibratedOpticalCenterX"), numero(xmp, "CalibratedOpticalCenterY")
    if len(d) < 9 or centro_x is None or centro_y is None:
        return imagen, False
    fx, fy, cx, cy, k1, k2, p1, p2, k3 = d[-9:]
    matriz = np.array([[fx, 0, centro_x + cx], [0, fy, centro_y + cy], [0, 0, 1]], dtype=np.float64)
    coeficientes = np.array([k1, k2, p1, p2, k3], dtype=np.float64)
    return cv2.undistort(imagen, matriz, coeficientes), True


def matriz_xmp(xmp, clave):
    valores = lista_numeros(xmp, clave)
    return np.array(valores[:9], dtype=np.float64).reshape(3, 3) if len(valores) >= 9 else None


def plano_disenado(imagen, xmp):
    """[DJI] Paso 3 (pág. 9): warpPerspective con CalibratedHMatrix, que lleva la imagen del plano
    físico de cada cámara al plano ideal de diseño (corrige posición y rotación entre bandas en
    vuelo estacionario). Fuera de la imagen queda nan."""
    import cv2

    h = matriz_xmp(xmp, "CalibratedHMatrix")
    if h is None:
        return imagen, False
    alto, ancho = imagen.shape
    salida = cv2.warpPerspective(imagen.astype(np.float32), h, (ancho, alto), flags=cv2.INTER_LINEAR,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=float("nan"))
    return salida, True


def calibrar_banda(dn, xmp, panel=None):
    """DN crudo -> valor relativo en el plano de diseño. `panel` es el factor de panel de la banda."""
    # [DJI] Ec. 9 (pág. 10): (I − I_BL) / (g × t/10⁶), con I e I_BL normalizados por 2^bits
    # (BitsPerSample; aquí se toma del tipo de dato de la TIFF: uint16 -> 16 bits).
    bits = dn.dtype.itemsize * 8 if np.issubdtype(dn.dtype, np.integer) else 16
    escala = np.float32(2 ** bits)
    banda = BandaCalibrada(dn.astype(np.float32) / escala)
    negro = numero(xmp, "BlackLevel")
    # SUPUESTO S1: la guía aplica el viñeteo a la "imagen de entrada" (Paso 1) y resta el nivel de
    # negro en la Ec. 9, sin decir el orden. Se resta primero el negro, porque el viñeteo es una
    # atenuación multiplicativa de la señal y el negro es un desplazamiento del sensor.
    if negro is not None:
        banda.datos = np.clip(banda.datos - np.float32(negro) / escala, 0, None)
        banda.pasos.append("nivel de negro")
    else:
        banda.faltantes.append("BlackLevel")

    # VignettingFlag / DewarpFlag = 0: la cámara no lo corrigió ("Fixed 0", tabla XMP, pág. 4–5).
    if xmp.get("VignettingFlag", "0") in ("0", ""):
        banda.datos, hecho = corregir_vineteo(banda.datos, xmp)
        _anotar(banda, hecho, "viñeteo", "VignettingData")
    if xmp.get("DewarpFlag", "0") in ("0", ""):
        banda.datos, hecho = corregir_distorsion(banda.datos, xmp)
        _anotar(banda, hecho, "distorsión", "DewarpData")
    banda.datos, hecho = plano_disenado(banda.datos, xmp)
    _anotar(banda, hecho, "plano de diseño (CalibratedHMatrix)", "CalibratedHMatrix")

    ganancia, exposicion = numero(xmp, "SensorGain"), numero(xmp, "ExposureTime")
    if ganancia and exposicion:
        banda.datos /= np.float32(ganancia * exposicion / 1e6)  # Ec. 9: ExposureTime en µs
        banda.pasos.append("ganancia y exposición")
    else:
        banda.faltantes.append("SensorGain/ExposureTime")

    # [DJI] Ec. 4–6 (pág. 8): ρ = I_cam × pCam / (I_LS × pLS) × ρ_NIR. pCam = SensorGainAdjustment
    # (pág. 6 y 10) e Irradiance = I_LS × pLS (pág. 10). ρ_NIR no está en los metadatos: se omite.
    ajuste, irradiancia = numero(xmp, "SensorGainAdjustment"), numero(xmp, "Irradiance")
    if ajuste and irradiancia:
        banda.datos *= np.float32(ajuste / irradiancia)
        banda.pasos.append("sensor de luz solar")
    else:
        banda.faltantes.append("SensorGainAdjustment/Irradiance")

    if panel is not None:
        banda.datos *= np.float32(panel)
        banda.pasos.append("panel de reflectancia")
    return banda


def _anotar(banda, hecho, paso, etiqueta):
    if hecho:
        banda.pasos.append(paso)
    else:
        banda.faltantes.append(etiqueta)


def tipo_calibracion(config_calibracion):
    """COMPLETA solo con factores de panel para las cuatro bandas; si no, RELATIVA.
    Sin panel no se conoce ρ_NIR (Ec. 4–6), así que hoy siempre es RELATIVA."""
    panel = config_calibracion.get("panel") or {}
    return COMPLETA if all(b in panel for b in ("G", "R", "RE", "NIR")) else RELATIVA
