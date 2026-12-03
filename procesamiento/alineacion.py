"""Registro de bandas con findTransformECC, modelo homográfico [REG25].

No se usan puntos clave: entre visible e infrarrojo fallan. La correlación ECC se
devuelve como calidad; bajo el umbral el disparo es "no confiable" y no se fuerza.

Convención: la matriz W lleva coordenadas de la referencia a coordenadas de la banda,
es decir banda(W·x) ≈ referencia(x). Se aplica con WARP_INVERSE_MAP.
"""

from dataclasses import dataclass

import numpy as np

from .lectura import numero
from .texto import decimal


@dataclass
class Registro:
    matriz: np.ndarray       # 3x3, referencia -> banda
    correlacion: float       # ECC (-1 a 1); nan si no convergió
    confiable: bool
    motivo: str = ""


def _preparar(imagen, escala, representacion="gradiente"):
    """Imagen normalizada para la ECC.

    Con "gradiente" se usa la magnitud del gradiente: entre R y NIR la vegetación tiene
    contraste invertido (oscura en R, clara en NIR) y la correlación de intensidades sería
    negativa; la magnitud del gradiente conserva los bordes sin importar el signo.
    """
    import cv2

    imagen = imagen.astype(np.float32)
    validos = np.isfinite(imagen)
    hay_bordes = not validos.all()
    # El borde sin dato (p. ej. tras CalibratedHMatrix) se rellena con la mediana y luego se anula:
    # rellenarlo con 0 crearía un borde falso que domina la correlación de gradientes.
    relleno = np.float32(np.median(imagen[validos])) if hay_bordes and validos.any() else np.float32(0)
    imagen = np.where(validos, imagen, relleno).astype(np.float32)
    if escala != 1:
        imagen = cv2.resize(imagen, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    if representacion == "gradiente":
        suave = cv2.GaussianBlur(imagen, (0, 0), 1.0)
        gx = cv2.Sobel(suave, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(suave, cv2.CV_32F, 0, 1, ksize=3)
        imagen = cv2.magnitude(gx, gy)
    desviacion = float(imagen.std())
    imagen = ((imagen - imagen.mean()) / (desviacion or 1.0)).astype(np.float32)
    if hay_bordes:
        dentro = validos.astype(np.uint8)
        if escala != 1:
            dentro = cv2.resize(dentro, (imagen.shape[1], imagen.shape[0]), interpolation=cv2.INTER_NEAREST)
        dentro = cv2.erode(dentro, np.ones((5, 5), np.uint8)).astype(bool)
        imagen = np.where(dentro, imagen, 0).astype(np.float32)
    return imagen


def _a_escala(matriz, escala):
    s = np.diag([escala, escala, 1.0])
    return s @ matriz @ np.linalg.inv(s)


def _de_escala(matriz, escala):
    s = np.diag([escala, escala, 1.0])
    return np.linalg.inv(s) @ matriz @ s


def umbral_de(config, nombre_banda=None):
    """Umbral ECC de una banda: el propio (umbral_ecc_banda) o el general (umbral_ecc)."""
    propios = config.get("umbral_ecc_banda") or {}
    return float(propios.get(nombre_banda, config.get("umbral_ecc", 0.9)))


def correlacion(a, b, config):
    """Correlación (−1 a 1) entre dos imágenes ya en el mismo marco, con la misma representación que la ECC.
    Sirve de control cruzado entre bandas alineadas por separado."""
    escala = float(config.get("escala", 1.0))
    representacion = config.get("representacion", "gradiente")
    pa, pb = _preparar(a, escala, representacion), _preparar(b, escala, representacion)
    dentro = (pa != 0) & (pb != 0)
    if dentro.sum() < 100:
        return float("nan")
    x, y = pa[dentro] - pa[dentro].mean(), pb[dentro] - pb[dentro].mean()
    denominador = float(np.sqrt((x * x).sum() * (y * y).sum()))
    return float((x * y).sum() / denominador) if denominador else float("nan")


def registrar(referencia, banda, config, candidatos=None, nombre_banda=None):
    """Homografía que alinea `banda` con `referencia`.

    `candidatos` es una lista de matrices 3x3 de partida; se elige la de mayor
    correlación. Sin candidatos se parte de la identidad. `nombre_banda` elige el
    umbral propio de la banda, si lo tiene (umbral_ecc_banda).
    """
    import cv2

    umbral = umbral_de(config, nombre_banda)
    epsilon = float(config.get("epsilon", 1e-6))
    suavizado = int(config.get("suavizado", 5))
    representacion = config.get("representacion", "gradiente")
    if not candidatos:
        candidatos = [np.eye(3)]

    def ecc(escala, iteraciones, iniciales):
        plantilla = _preparar(referencia, escala, representacion)
        entrada = _preparar(banda, escala, representacion)
        criterio = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, iteraciones, epsilon)
        mejor_cc, mejor_w = float("nan"), None
        for candidato in iniciales:
            w = _a_escala(np.asarray(candidato, dtype=np.float64), escala).astype(np.float32)
            try:
                cc, w = cv2.findTransformECC(plantilla, entrada, w, cv2.MOTION_HOMOGRAPHY, criterio, None, suavizado)
            except cv2.error:
                continue
            if np.isnan(mejor_cc) or cc > mejor_cc:
                mejor_cc, mejor_w = float(cc), _de_escala(w.astype(np.float64), escala)
        return mejor_cc, mejor_w

    # Paso grueso: prueba todos los puntos de partida a baja resolución (rápido).
    gruesa = config.get("escala_gruesa")
    if gruesa and len(candidatos) > 1:
        _, w = ecc(float(gruesa), int(config.get("iteraciones_gruesa", 100)), candidatos)
        if w is not None:
            candidatos = [w]
    # Paso fino desde el mejor punto de partida.
    cc, w = ecc(float(config.get("escala", 1.0)), int(config.get("iteraciones", 200)), candidatos)
    mejor = Registro(np.eye(3), float("nan"), False, "la alineación ECC no convergió")
    if w is not None:
        mejor = Registro(w, cc, bool(cc >= umbral))
    if not np.isnan(mejor.correlacion):
        mejor.motivo = "" if mejor.confiable else (
            f"alineación no confiable (ECC {decimal(mejor.correlacion, 3)} < {decimal(umbral)})")
    return mejor


def traslacion(dx, dy):
    return np.array([[1, 0, dx], [0, 1, dy], [0, 0, 1]], dtype=np.float64)


def candidatos_centro_optico(delta_x, delta_y, signo="auto"):
    """Puntos de partida a partir de la diferencia de RelativeOpticalCenter (banda - referencia).

    SUPUESTO S2: la guía [DJI] define RelativeOpticalCenterX/Y como la disparidad del centro óptico
    "relativa a la banda NIR", sin decir el signo. Aquí la referencia es R, así que se usa la
    diferencia banda − R y, con signo "auto", se prueban ambos signos (y la identidad, porque tras
    CalibratedHMatrix la disparidad ya puede estar corregida) y gana la mayor correlación ECC."""
    if delta_x is None or delta_y is None:
        return [np.eye(3)]
    if signo == "auto":
        return [traslacion(delta_x, delta_y), traslacion(-delta_x, -delta_y)]
    s = float(signo)
    return [traslacion(s * delta_x, s * delta_y)]


def aplicar(imagen, matriz, forma):
    """Lleva `imagen` al marco de la referencia (forma = (alto, ancho)). Fuera de la imagen: nan."""
    import cv2

    alto, ancho = forma
    return cv2.warpPerspective(imagen.astype(np.float32), matriz.astype(np.float64), (ancho, alto),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=float("nan"))


def aplicar_rgb(imagen, matriz, forma):
    """Igual que `aplicar` para una imagen BGR uint8; devuelve también los píxeles válidos."""
    import cv2

    alto, ancho = forma
    salida = cv2.warpPerspective(imagen, matriz.astype(np.float64), (ancho, alto),
                                 flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                 borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
    unos = np.ones(imagen.shape[:2], dtype=np.uint8)
    validos = cv2.warpPerspective(unos, matriz.astype(np.float64), (ancho, alto),
                                  flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP,
                                  borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return salida, validos.astype(bool)


def inicial_ms_a_rgb(forma_rgb, forma_ms, xmp_rgb, xmp_ms):
    """Punto de partida MS -> RGB por la razón de focales y los centros ópticos (o por el ancho).

    SUPUESTO S3: la guía [DJI] solo alinea las bandas MS entre sí; no describe cómo llevar la RGB
    al marco MS. Este modelo (cámaras paralelas, escala por focales) más una ECC de luminancia
    contra la banda G es propio de este proyecto.

    La RGB es otra cámara, con otra resolución y otro campo de visión. Con las focales
    calibradas del XMP, un píxel MS a distancia d del centro corresponde a d·(f_rgb/f_ms)
    en la RGB.
    """
    alto_r, ancho_r = forma_rgb[:2]
    alto_m, ancho_m = forma_ms
    f_rgb, f_ms = numero(xmp_rgb, "CalibratedFocalLength"), numero(xmp_ms, "CalibratedFocalLength")
    escala = (f_rgb / f_ms) if f_rgb and f_ms else ancho_r / ancho_m
    cx_r = numero(xmp_rgb, "CalibratedOpticalCenterX", ancho_r / 2)
    cy_r = numero(xmp_rgb, "CalibratedOpticalCenterY", alto_r / 2)
    cx_m = numero(xmp_ms, "CalibratedOpticalCenterX", ancho_m / 2)
    cy_m = numero(xmp_ms, "CalibratedOpticalCenterY", alto_m / 2)
    # x_rgb = escala·(x_ms - cx_m) + cx_r
    return np.array([[escala, 0, cx_r - escala * cx_m], [0, escala, cy_r - escala * cy_m], [0, 0, 1]],
                    dtype=np.float64)


def transformar_recuadro(region, matriz, forma_destino):
    """Lleva un recuadro {x, y, w, h} en píxeles por `matriz` y lo normaliza a 0-1 en el destino."""
    x, y, w, h = region["x"], region["y"], region["w"], region["h"]
    esquinas = np.array([[x, y, 1], [x + w, y, 1], [x, y + h, 1], [x + w, y + h, 1]], dtype=np.float64).T
    p = matriz @ esquinas
    p = p[:2] / p[2]
    alto, ancho = forma_destino[:2]
    x0, x1 = np.clip([p[0].min() / ancho, p[0].max() / ancho], 0, 1)
    y0, y1 = np.clip([p[1].min() / alto, p[1].max() / alto], 0, 1)
    return {"x": round(float(x0), 4), "y": round(float(y0), 4),
            "w": round(float(x1 - x0), 4), "h": round(float(y1 - y0), 4)}
