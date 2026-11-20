"""Detector de roturas de la malla antiáfido (vuelos exteriores), sin entrenamiento.

La malla sana es una trama fina y regular de tono parejo (café claro por el polvo). Una rotura
abre un hueco por el que se ve el interior de la casa sombra, que en la mayoría de las fotos es
mucho más oscuro que la malla. El detector:

1. Reduce la foto (lado mayor `lado_analisis`), respeta la rotación EXIF y pasa a gris.
2. Difumina la trama (`sigma_trama`) y estima el fondo de la malla con una mediana amplia
   (`ventana_fondo`, fracción del lado mayor), para tolerar luz despareja y pliegues suaves.
3. Calcula un contraste robusto z = (gris − fondo) / MAD de toda la foto y segmenta lo que
   queda bajo `z_segmentar` (más oscuro que la malla).
4. Descarta: manchas fuera de `area_min`–`area_max`, figuras más delgadas que `grosor_min`
   (hilos sueltos), lo que toca el borde de la foto (suelo, marcos), los trazos alargados
   que siguen a otro en su mismo eje (puntadas de hilo negro de una costura o un parche) y lo
   que no llega a un contraste medio de `z_rotura`.
5. Sugiere la severidad por el área relativa (`area_moderada`, `area_grave`) y una confianza
   a partir del contraste medio.

Limitaciones (para la etapa con un modelo entrenado): no reporta roturas MÁS CLARAS que la malla
(p. ej. cielo detrás del techo), porque el fondo visto a través de la malla y la tela de los
parches dan el mismo contraste; no distingue parches; el área relativa depende de la distancia
de la foto. Todos los umbrales son PROVISIONALES, ajustados con 23 fotos de celular (nov. 2026);
se recalibran con `python manage.py evaluar_malla`.
"""

import math
from dataclasses import dataclass

import numpy as np

LEVE, MODERADA, GRAVE = "LEVE", "MODERADA", "GRAVE"


@dataclass
class Deteccion:
    region: dict                 # recuadro normalizado 0 a 1: {"x", "y", "w", "h"}
    confianza: float | None      # 0 a 1, si el detector la entrega
    severidad_sugerida: str      # LEVE, MODERADA o GRAVE


def _parametros(cfg):
    if cfg is None:
        from .config import cargar_config
        cfg = cargar_config()["malla"]
    return cfg


def cargar_gris(ruta_imagen, lado):
    """Foto en gris (float32), con la rotación EXIF aplicada y el lado mayor reducido a `lado`."""
    from PIL import Image, ImageOps

    with Image.open(ruta_imagen) as foto:
        foto = ImageOps.exif_transpose(foto).convert("L")
        foto.thumbnail((lado, lado))
        return np.asarray(foto, dtype=np.float32)


def contraste(gris, cfg):
    """Mapa z: cuántas desviaciones robustas se aparta cada píxel de la malla que lo rodea."""
    import cv2

    h, w = gris.shape
    suave = cv2.GaussianBlur(gris, (0, 0), float(cfg["sigma_trama"]))
    k = int(max(h, w) * float(cfg["ventana_fondo"])) | 1
    k = max(3, min(k, (min(h, w) - 1) | 1))
    fondo = cv2.medianBlur(np.clip(suave, 0, 255).astype(np.uint8), k).astype(np.float32)
    residuo = suave - fondo
    mad = float(np.median(np.abs(residuo - np.median(residuo)))) * 1.4826
    return residuo / (mad + 1.0)


def _dif_angulo(a, b):
    d = abs(a - b) % 180
    return min(d, 180 - d)


def _candidatas(z, cfg):
    """Manchas más oscuras que la malla que pasan los filtros de tamaño, grosor y borde."""
    import cv2

    h, w = z.shape
    lado = max(h, w)
    mascara = (z < -float(cfg["z_segmentar"])).astype(np.uint8)
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, etiquetas, stats, _ = cv2.connectedComponentsWithStats(mascara)
    distancia = cv2.distanceTransform(mascara, cv2.DIST_L2, 3)
    candidatas = []
    for i in range(1, n):
        x, y, bw, bh, area = (int(v) for v in stats[i])
        fraccion = area / (h * w)
        if not float(cfg["area_min"]) <= fraccion <= float(cfg["area_max"]):
            continue
        if x == 0 or y == 0 or x + bw == w or y + bh == h:
            continue
        sel = etiquetas == i
        if 2 * float(distancia[sel].max()) / lado < float(cfg["grosor_min"]):
            continue
        ys, xs = np.nonzero(sel)
        (cx, cy), (rw, rh), angulo = cv2.minAreaRect(np.column_stack([xs, ys]).astype(np.float32))
        if rw < rh:
            angulo += 90
        largo = max(rw, rh)
        candidatas.append({
            "x": x, "y": y, "w": bw, "h": bh, "fraccion": fraccion, "z": float(-z[sel].mean()),
            "cx": cx, "cy": cy, "largo": largo, "alargado": largo / max(1.0, min(rw, rh)),
            "angulo": angulo % 180,
        })
    return candidatas


def costuras(candidatas, cfg):
    """Índices de los trazos que forman una costura: alargados, de largo parecido, con la misma
    orientación y uno a continuación del otro sobre su propio eje (como una línea punteada)."""
    tolerancia = float(cfg["costura_angulo"])
    trazos = [i for i, c in enumerate(candidatas) if c["alargado"] >= float(cfg["costura_alargado"])]
    marcados = set()
    for posicion, a in enumerate(trazos):
        for b in trazos[posicion + 1:]:
            A, B = candidatas[a], candidatas[b]
            if _dif_angulo(A["angulo"], B["angulo"]) > tolerancia:
                continue
            if max(A["largo"], B["largo"]) > 2.5 * min(A["largo"], B["largo"]):
                continue
            dx, dy = B["cx"] - A["cx"], B["cy"] - A["cy"]
            if math.hypot(dx, dy) > float(cfg["costura_separacion"]) * max(A["largo"], B["largo"]):
                continue
            eje = math.degrees(math.atan2(dy, dx)) % 180
            if _dif_angulo(eje, A["angulo"]) <= tolerancia and _dif_angulo(eje, B["angulo"]) <= tolerancia:
                marcados.update((a, b))
    return marcados


def iou(a, b):
    """Intersección sobre unión de dos recuadros normalizados {"x", "y", "w", "h"}."""
    x1, y1 = max(a["x"], b["x"]), max(a["y"], b["y"])
    x2, y2 = min(a["x"] + a["w"], b["x"] + b["w"]), min(a["y"] + a["h"], b["y"] + b["h"])
    interseccion = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a["w"] * a["h"] + b["w"] * b["h"] - interseccion
    return interseccion / union if union > 0 else 0.0


def _centro_dentro(a, b):
    cx, cy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    return b["x"] <= cx <= b["x"] + b["w"] and b["y"] <= cy <= b["y"] + b["h"]


def coinciden(a, b, umbral_iou=0.1):
    """True si dos recuadros marcan la misma rotura: se superponen o el centro de uno cae en el otro."""
    return iou(a, b) >= umbral_iou or _centro_dentro(a, b) or _centro_dentro(b, a)


def severidad(fraccion, cfg):
    if fraccion >= float(cfg["area_grave"]):
        return GRAVE
    if fraccion >= float(cfg["area_moderada"]):
        return MODERADA
    return LEVE


def analizar(gris, cfg):
    """Detecciones sobre una imagen en gris ya cargada (la usan las pruebas y evaluar_malla)."""
    h, w = gris.shape
    candidatas = _candidatas(contraste(gris, cfg), cfg)
    descartadas = costuras(candidatas, cfg)
    detecciones = []
    for i, c in enumerate(candidatas):
        if i in descartadas or c["z"] < float(cfg["z_rotura"]):
            continue
        confianza = min(0.95, max(0.3, (c["z"] - 5.0) / 8.0))
        detecciones.append(Deteccion(
            region={"x": round(c["x"] / w, 4), "y": round(c["y"] / h, 4),
                    "w": round(c["w"] / w, 4), "h": round(c["h"] / h, 4)},
            confianza=round(confianza, 2),
            severidad_sugerida=severidad(c["fraccion"], cfg),
        ))
    detecciones.sort(key=lambda d: (d.region["y"], d.region["x"]))
    return detecciones


def detectar_roturas(ruta_imagen, cfg=None):
    """Posibles roturas en la foto, como recuadros normalizados (0 a 1) sobre la foto ya girada
    según su EXIF (la misma orientación que la miniatura del visor)."""
    cfg = _parametros(cfg)
    return analizar(cargar_gris(ruta_imagen, int(cfg["lado_analisis"])), cfg)
