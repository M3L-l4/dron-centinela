"""Análisis completo de un disparo y agregación por hilera (sin Django).

Pasos: lectura -> calibración -> alineación de G, RE y NIR con R -> alineación de la RGB
con G -> máscara -> región de hilera -> índices -> daño foliar. Todo ocurre en el marco de
la banda R; las regiones de daño se devuelven normalizadas al marco de la RGB, que es la
imagen que se muestra en la interfaz.
"""

import statistics

import numpy as np

from . import alineacion, calibracion, dano_foliar, filas, indices, mascara, oidio
from .lectura import leer_banda, leer_rgb, leer_xmp, numero
from .texto import decimal

BANDAS_MS = ("G", "R", "RE", "NIR")


def analizar_disparo(archivos, config):
    """Analiza un disparo. `archivos` = {banda: ruta}. Devuelve un dict serializable a JSON.

    Claves: confiable, motivo, calidad {banda: ecc}, calibracion, pasos, cobertura,
    indices {ndvi: {p10, p50, p90}, ...}, dano {porcentaje, regiones, etiqueta, metodo},
    hilera_detectada {angulo, periodo, relacion_pico} o None.
    """
    cfg_al = config["alineacion"]
    referencia = cfg_al.get("banda_referencia", "R")
    resultado = {"confiable": False, "motivo": "", "calidad": {}, "pasos": {},
                 "calibracion": calibracion.tipo_calibracion(config["calibracion"]),
                 "cobertura": None, "indices": None, "dano": None, "hilera_detectada": None}
    faltan = [b for b in BANDAS_MS if b not in archivos]
    if faltan:
        resultado["motivo"] = "disparo incompleto: falta " + ", ".join(faltan)
        return resultado

    panel = config["calibracion"].get("panel") or {}
    xmp, cal = {}, {}
    for banda in BANDAS_MS:
        xmp[banda] = leer_xmp(archivos[banda])
        calibrada = calibracion.calibrar_banda(leer_banda(archivos[banda]), xmp[banda], panel.get(banda))
        cal[banda] = calibrada.datos
        resultado["pasos"][banda] = calibrada.pasos
    forma = cal[referencia].shape

    # Alineación de cada banda con la referencia, partiendo del centro óptico relativo.
    alineadas = {referencia: cal[referencia]}
    matrices = {referencia: np.eye(3)}
    motivos = []
    cx_ref = numero(xmp[referencia], "RelativeOpticalCenterX")
    cy_ref = numero(xmp[referencia], "RelativeOpticalCenterY")
    for banda in BANDAS_MS:
        if banda == referencia:
            continue
        cx, cy = numero(xmp[banda], "RelativeOpticalCenterX"), numero(xmp[banda], "RelativeOpticalCenterY")
        delta = (cx - cx_ref, cy - cy_ref) if None not in (cx, cy, cx_ref, cy_ref) else (None, None)
        candidatos = alineacion.candidatos_centro_optico(*delta, cfg_al.get("signo_centro_optico", "auto"))
        if delta != (None, None) and cfg_al.get("signo_centro_optico", "auto") == "auto":
            candidatos.append(np.eye(3))
        registro = alineacion.registrar(cal[referencia], cal[banda], cfg_al, candidatos, nombre_banda=banda)
        resultado["calidad"][banda] = None if np.isnan(registro.correlacion) else round(registro.correlacion, 4)
        matrices[banda] = registro.matriz
        if not registro.confiable:
            motivos.append(f"{banda}: {registro.motivo}")
        alineadas[banda] = alineacion.aplicar(cal[banda], registro.matriz, forma)

    # Control cruzado: RE y NIR se alinean por separado contra R; si las dos quedaron bien, coinciden entre sí.
    umbral_cruce = cfg_al.get("umbral_cruce_re_nir")
    if not motivos and umbral_cruce is not None and {"RE", "NIR"} <= set(alineadas) and referencia not in ("RE", "NIR"):
        cruce = alineacion.correlacion(alineadas["RE"], alineadas["NIR"], cfg_al)
        resultado["cruce_re_nir"] = None if np.isnan(cruce) else round(cruce, 4)
        if np.isnan(cruce) or cruce < float(umbral_cruce):
            motivos.append(f"RE y NIR no coinciden entre sí tras alinearlas "
                           f"({'sin dato' if np.isnan(cruce) else decimal(cruce, 3)} < {decimal(float(umbral_cruce))})")

    if motivos:
        resultado["motivo"] = "no confiable · " + "; ".join(motivos)
        return resultado

    validos = np.logical_and.reduce([np.isfinite(alineadas[b]) for b in BANDAS_MS])
    mapas = indices.mapas(alineadas, float(config["indices"].get("epsilon", 1e-6)))

    # RGB en el marco de R: RGB(M·x), con M = (G -> RGB) · (R -> G).
    bgr, matriz_rgb, notas = None, None, []
    if "RGB" in archivos:
        rgb = leer_rgb(archivos["RGB"])
        xmp_rgb = leer_xmp(archivos["RGB"])
        inicial = alineacion.inicial_ms_a_rgb(rgb.shape, forma, xmp_rgb, xmp["G"])
        previa, _ = alineacion.aplicar_rgb(rgb, inicial, forma)
        # SUPUESTO S3 (no está en la guía DJI): luminancia de la RGB contra la banda G,
        # visible contra visible.
        import cv2

        gris = cv2.cvtColor(previa, cv2.COLOR_BGR2GRAY).astype(np.float32)
        registro = alineacion.registrar(cal["G"], gris, cfg_al, [np.eye(3)], nombre_banda="RGB")
        resultado["calidad"]["RGB"] = None if np.isnan(registro.correlacion) else round(registro.correlacion, 4)
        if registro.confiable:
            matriz_rgb = inicial @ registro.matriz @ matrices["G"]
            bgr, validos_rgb = alineacion.aplicar_rgb(rgb, matriz_rgb, forma)
            validos &= validos_rgb
        else:
            notas.append(f"RGB: {registro.motivo}; se usa la máscara Otsu sobre NDVI y no se mide daño foliar")
    else:
        notas.append("sin RGB: se usa la máscara Otsu sobre NDVI y no se mide daño foliar")

    cfg_m = config["mascara"]
    if bgr is not None and cfg_m.get("metodo", "exg_exr") == "exg_exr":
        veg = mascara.mascara_exg_exr(bgr, cfg_m, validos)
        resultado["mascara"] = "exg_exr"
    else:
        veg = mascara.mascara_otsu_ndvi(mapas["ndvi"], cfg_m, bgr, validos)
        resultado["mascara"] = "otsu_ndvi"

    region, orientacion, motivo_fila = filas.region_central(veg, config["filas"])
    if orientacion is not None and orientacion.detectada:
        resultado["hilera_detectada"] = {"angulo": round(orientacion.angulo_grados, 1),
                                         "periodo_px": round(orientacion.periodo_px, 1),
                                         "relacion_pico": round(orientacion.relacion_pico, 1)}
    if region is None:
        resultado["motivo"] = "; ".join([motivo_fila, *notas])
        resultado["cobertura"] = round(100 * mascara.cobertura(veg, validos), 1)
        return resultado
    region &= validos
    cobertura = mascara.cobertura(veg, region)
    resultado["cobertura"] = round(100 * cobertura, 1)
    if cobertura < float(cfg_m.get("cobertura_minima", 0.2)):
        resultado["motivo"] = "; ".join([f"datos insuficientes (cobertura {100 * cobertura:.0f} %)", *notas])
        return resultado

    resultado["indices"] = indices.resumen(mapas, veg & region)
    if bgr is not None:
        dosel = mascara.dosel(veg, cfg_m) & region
        dano = dano_foliar.medir(bgr, dosel, config["dano_foliar"], validos,
                                 vegetacion=veg if resultado["mascara"] == "exg_exr" else None)
        regiones = [alineacion.transformar_recuadro(r, matriz_rgb, rgb.shape) | {"etiqueta": dano.etiqueta}
                    for r in dano.regiones]
        resultado["dano"] = {"porcentaje": dano.porcentaje, "regiones": regiones,
                             "etiqueta": dano.etiqueta, "metodo": dano.metodo}
        if "oidio" in config:
            blancas = oidio.medir(bgr, dosel, config["oidio"], validos)
            resultado["oidio"] = {"porcentaje": blancas.porcentaje, "manchas": len(blancas.regiones)}
    resultado["confiable"] = True
    resultado["motivo"] = "; ".join(notas)
    return resultado


def agregar_hilera(analisis):
    """Resume los disparos válidos de una hilera (mediana de las medianas por disparo)."""
    validos = [a for a in analisis if a.get("confiable") and a.get("indices")]
    salida = {"n_disparos": len(validos), "valida": bool(validos)}
    if not validos:
        motivos = sorted({a.get("motivo") or "sin datos" for a in analisis})
        salida["motivo_invalida"] = "datos insuficientes: " + " | ".join(motivos) if motivos else "datos insuficientes"
        coberturas = [a["cobertura"] for a in analisis if a.get("cobertura") is not None]
        salida["cobertura"] = round(statistics.mean(coberturas), 1) if coberturas else None
        return salida
    for indice in ("ndvi", "ndre", "gndvi", "ndre_ndvi"):
        medianas = [a["indices"][indice]["p50"] for a in validos if a["indices"].get(indice)]
        salida[indice] = round(statistics.median(medianas), 4) if medianas else None
    salida["cobertura"] = round(statistics.mean(a["cobertura"] for a in validos), 1)
    danos = [a["dano"]["porcentaje"] for a in validos if a.get("dano")]
    salida["dano"] = round(statistics.mean(danos), 2) if danos else None
    salida["manchas"] = any(a.get("dano") and a["dano"]["regiones"] for a in validos)
    blancas = [a["oidio"]["porcentaje"] for a in validos if a.get("oidio")]
    salida["oidio"] = round(statistics.mean(blancas), 2) if blancas else None
    return salida
