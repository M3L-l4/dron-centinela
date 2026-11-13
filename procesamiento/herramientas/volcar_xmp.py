"""Genera docs/metadatos_dron.md con las etiquetas XMP que traen realmente las tomas.

    .venv\\Scripts\\python.exe -m procesamiento.herramientas.volcar_xmp datos_muestra docs\\metadatos_dron.md

Omite los identificadores del equipo (números de serie, DroneID, CaptureUUID).
"""

import sys
from collections import defaultdict
from pathlib import Path

from procesamiento.config import cargar_config
from procesamiento.lectura import agrupar_disparos, leer_xmp

OMITIR = {"CameraSerialNumber", "DroneSerialNumber", "DroneID", "CaptureUUID"}
# Ubicación exacta del cultivo: se indica que existe, sin su valor.
OCULTAR = {"GpsLatitude", "GpsLongitude"}

USO = {
    "BlackLevel": "Nivel de negro I_BL de la Ec. 9.",
    "VignettingFlag": "0 = sin corregir: se aplica la corrección de viñeteo.",
    "VignettingData": "Coeficientes k0…k5 del polinomio de viñeteo.",
    "CalibratedOpticalCenterX": "Centro del viñeteo (Ec. 8) y de la matriz de cámara (Paso 2).",
    "CalibratedOpticalCenterY": "Centro del viñeteo (Ec. 8) y de la matriz de cámara (Paso 2).",
    "DewarpFlag": "0 = sin corregir: se corrige la distorsión.",
    "DewarpData": "Fecha; fx, fy, cx, cy, k1, k2, p1, p2, k3 (Paso 2).",
    "SensorGain": "Ganancia g de la Ec. 9.",
    "ExposureTime": "Tiempo de exposición t en µs (Ec. 9).",
    "SensorGainAdjustment": "pCam de la Ec. 4–6.",
    "Irradiance": "I_LS × pLS de la Ec. 4–6.",
    "RelativeOpticalCenterX": "Disparidad respecto de NIR: punto de partida de la ECC (SUPUESTO S2).",
    "RelativeOpticalCenterY": "Disparidad respecto de NIR: punto de partida de la ECC (SUPUESTO S2).",
    "CalibratedFocalLength": "Focal en píxeles: escala inicial RGB→MS (SUPUESTO S3).",
    "GimbalPitchDegree": "Inclinación de la cámara (-90° = cenital). Se registra; no corrige.",
    "BandName": "Nombre de la banda.",
    "BandFreq": "Centro y ancho de la banda.",
    "ImageSource": "Cámara que tomó la imagen.",
    "UTCAtExposure": "Hora UTC de la exposición.",
    "DewarpHMatrix": "Leída, no se usa (la alineación se estima con ECC).",
    "CalibratedHMatrix": "Homografía al plano de diseño (Paso 3).",
}

FUENTE = ("DJI Mavic 3M Image Processing Guide, v1.0, 2023-08 [DJI], "
          "https://dl.djicdn.com/downloads/DJI_Mavic_3_Enterprise/20230829/Mavic_3M_Image_Processing_Guide_EN.pdf "
          "(página de descargas: https://ag.dji.com/mavic-3-m/downloads)")

# (paso, fórmula, fuente, implementación). Orden en que los aplica procesamiento/calibracion.py.
FORMULAS = [
    ("1. Normalización y nivel de negro",
     "I_n = DN / 2^bits ; I_BL,n = BlackLevel / 2^bits ; I_n − I_BL,n (negativos a 0)",
     "Ec. 9, pág. 10 (normalización por 2^BitsPerSample; BlackLevel 3200@16bit, tabla XMP pág. 6)",
     "`calibrar_banda`; bits = tipo de dato de la TIFF (uint16 → 16)."),
    ("2. Viñeteo",
     "I'(x, y) = I(x, y) × (k5·r⁶ + k4·r⁵ + k3·r⁴ + k2·r³ + k1·r² + k0·r + 1,0) ; "
     "r = √((x − CalibratedOpticalCenterX)² + (y − CalibratedOpticalCenterY)²)",
     "Ec. 7 y 8, Paso 1, pág. 8; k0…k5 = VignettingData",
     "`corregir_vineteo`, solo si VignettingFlag = 0."),
    ("3. Distorsión",
     "cv2.undistort(I, K, [k1, k2, p1, p2, k3]) ; "
     "K = [[fx, 0, CalibratedOpticalCenterX + cx], [0, fy, CalibratedOpticalCenterY + cy], [0, 0, 1]], sin newcameramtx",
     "Paso 2, pág. 9; fx, fy, cx, cy, k1, k2, p1, p2, k3 = DewarpData",
     "`corregir_distorsion`, solo si DewarpFlag = 0."),
    ("4. Plano de diseño",
     "cv2.warpPerspective(I, CalibratedHMatrix) ; fuera de la imagen = sin dato",
     "Paso 3, pág. 9",
     "`plano_disenado`."),
    ("5. Ganancia y exposición",
     "I_cam = (I_n − I_BL,n) / (SensorGain × ExposureTime / 10⁶)",
     "Ec. 9, pág. 10 (ExposureTime en µs)",
     "`calibrar_banda`."),
    ("6. Sensor de luz solar",
     "ρ = I_cam × pCam / (I_LS × pLS) × ρ_NIR ; pCam = SensorGainAdjustment ; I_LS × pLS = Irradiance. "
     "Se calcula I_cam × SensorGainAdjustment / Irradiance; ρ_NIR no se conoce sin panel → RELATIVA",
     "Ec. 4–6, pág. 8; etiquetas en pág. 6 y 10",
     "`calibrar_banda`. En NDVI, NDRE y GNDVI el factor ρ_NIR común se cancela."),
    ("7. Alineación entre bandas",
     "ECC (cv2.findTransformECC, homografía) sobre bordes: suavizado gaussiano + magnitud de Sobel; "
     "correlación < umbral_ecc → disparo no confiable, se excluye",
     "Paso 4, Método 1, pág. 9 (la guía no fija umbral)",
     "`alineacion.registrar`; umbral_ecc = 0,70 PROVISIONAL (config.toml)."),
]

SUPUESTOS = [
    ("S1", "Orden nivel de negro / viñeteo",
     "La guía aplica el viñeteo a la imagen de entrada (Paso 1) y resta el negro en la Ec. 9, sin fijar el "
     "orden. Se resta primero el negro, porque es un desplazamiento del sensor y el viñeteo una atenuación de la señal.",
     "`procesamiento/calibracion.py`, `calibrar_banda`"),
    ("S2", "Signo y banda de RelativeOpticalCenter",
     "La guía la define como disparidad \"relativa a la banda NIR\", sin signo. La referencia del proyecto es R: "
     "se usa la diferencia banda − R, se prueban ambos signos y la identidad, y gana la mayor correlación ECC.",
     "`procesamiento/alineacion.py`, `candidatos_centro_optico`"),
    ("S3", "Registro de la RGB con las bandas MS",
     "La guía solo alinea las bandas MS. Llevar la RGB al marco MS (escala por focales + ECC de luminancia "
     "contra G) es propio de este proyecto.",
     "`procesamiento/alineacion.py`, `inicial_ms_a_rgb`; `pipeline.py`"),
    ("S4", "Valor del umbral ECC",
     "La guía no da un umbral. 0,70 es PROVISIONAL y se recalibra con `reporte_alineacion` sobre tomas cenitales "
     "reales. Las tomas oblicuas se siguen excluyendo.",
     "`procesamiento/config.toml`, `[alineacion] umbral_ecc`"),
]


def main(carpeta, destino):
    nombres = cargar_config()["nombres"]
    grupo = agrupar_disparos(list(Path(carpeta).iterdir()), nombres)
    valores = defaultdict(dict)   # etiqueta -> banda -> lista de valores
    bandas = ["RGB", "G", "R", "RE", "NIR"]
    for disparo in grupo.disparos:
        for banda in bandas:
            if banda in disparo.archivos:
                for clave, valor in leer_xmp(disparo.archivos[banda]).items():
                    if clave not in OMITIR:
                        valores[clave].setdefault(banda, []).append("(omitido)" if clave in OCULTAR else valor)

    lineas = [
        "# Metadatos XMP del DJI Mavic 3 Multispectral",
        "",
        f"Generado con `procesamiento/herramientas/volcar_xmp.py` a partir de las {len(grupo.disparos)} tomas "
        "de prueba de `datos_muestra/` (10/09/2026, misión 004). Las tomas son **oblicuas y de prueba**: "
        "sirven para validar la lectura, no para calibrar umbrales. Se omiten los números de serie y los "
        "identificadores del equipo, y el valor de las coordenadas GPS.",
        "",
        "Valor de ejemplo = el del primer disparo. \"—\" = la banda no trae la etiqueta.",
        "",
        "## Etiquetas que usa el procesamiento",
        "",
        "| Etiqueta | " + " | ".join(bandas) + " | Uso |",
        "|---|" + "---|" * len(bandas) + "---|",
    ]

    def fila(clave):
        celdas = []
        for banda in bandas:
            v = valores[clave].get(banda)
            texto = v[0] if v else "—"
            celdas.append(texto if len(texto) <= 28 else texto[:25] + "…")
        return f"| `{clave}` | " + " | ".join(celdas) + f" | {USO.get(clave, '')} |"

    for clave in USO:
        if clave in valores:
            lineas.append(fila(clave))
    faltan = [c for c in USO if c not in valores]
    lineas += ["", "## Otras etiquetas presentes", "", "| Etiqueta | " + " | ".join(bandas) + " | |",
               "|---|" + "---|" * len(bandas) + "---|"]
    for clave in sorted(c for c in valores if c not in USO):
        lineas.append(fila(clave))
    lineas += ["", "## Fórmulas de calibración", "",
               f"Fuente: {FUENTE}. Cada paso se aplica solo si la banda trae sus etiquetas; "
               "`ResultadoHilera.motivo` lista los pasos aplicados. La calibración es siempre **RELATIVA**.", "",
               "| Paso | Fórmula | Fuente | Implementación |", "|---|---|---|---|"]
    lineas += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in FORMULAS]
    lineas += ["", "## Pasos no confirmados por la guía (SUPUESTO)", "",
               "Cada uno está marcado `SUPUESTO Sn` en el código.", "",
               "| Id | Supuesto | Detalle | Código |", "|---|---|---|---|"]
    lineas += [f"| {a} | {b} | {c} | {d} |" for a, b, c, d in SUPUESTOS]
    lineas += ["", "## Conclusiones para la calibración", ""]
    claves_cal = ["Irradiance", "SensorGain", "ExposureTime", "SensorGainAdjustment", "VignettingData", "BlackLevel"]
    presentes = [c for c in claves_cal if all(b in valores.get(c, {}) for b in ("G", "R", "RE", "NIR"))]
    lineas.append(f"- Las cuatro bandas traen {', '.join(f'`{c}`' for c in presentes)}: se aplican las correcciones "
                  "de la DJI Mavic 3M Image Processing Guide [DJI] (tabla anterior).")
    lineas.append("- No hay panel de reflectancia: el resultado es **RELATIVO** (normalizado por el sensor de luz "
                  "solar), no reflectancia absoluta. `calibracion=RELATIVA` en todos los resultados.")
    pitch = valores.get("GimbalPitchDegree", {}).get("R", [])
    if pitch:
        lineas.append(f"- `GimbalPitchDegree` de las tomas: {'; '.join(p.replace('.', ',') + '°' for p in pitch)}. El vuelo definitivo será cenital (-90°).")
    if faltan:
        lineas.append(f"- Etiquetas esperadas que no aparecen: {', '.join(f'`{c}`' for c in faltan)}.")
    lineas.append("")
    Path(destino).parent.mkdir(parents=True, exist_ok=True)
    Path(destino).write_text("\n".join(lineas), encoding="utf-8")
    print(f"Escrito {destino}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
