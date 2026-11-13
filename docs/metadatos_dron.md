# Metadatos XMP del DJI Mavic 3 Multispectral

Generado con `procesamiento/herramientas/volcar_xmp.py` a partir de las 3 tomas de prueba de `datos_muestra/` (10/09/2026, misión 004). Las tomas son **oblicuas y de prueba**: sirven para validar la lectura, no para calibrar umbrales. Se omiten los números de serie y los identificadores del equipo, y el valor de las coordenadas GPS.

Valor de ejemplo = el del primer disparo. "—" = la banda no trae la etiqueta.

## Etiquetas que usa el procesamiento

| Etiqueta | RGB | G | R | RE | NIR | Uso |
|---|---|---|---|---|---|---|
| `BlackLevel` | — | 3200 | 3200 | 3200 | 3200 | Nivel de negro I_BL de la Ec. 9. |
| `VignettingFlag` | — | 0 | 0 | 0 | 0 | 0 = sin corregir: se aplica la corrección de viñeteo. |
| `VignettingData` | — | -0.000142921, 1.758771e-0… | -0.000088665, 1.373355e-0… | -0.000059777, 1.172039e-0… | -0.000062497, 1.430904e-0… | Coeficientes k0…k5 del polinomio de viñeteo. |
| `CalibratedOpticalCenterX` | 2640.000000 | 1296.000000 | 1296.000000 | 1296.000000 | 1296.000000 | Centro del viñeteo (Ec. 8) y de la matriz de cámara (Paso 2). |
| `CalibratedOpticalCenterY` | 1978.000000 | 972.000000 | 972.000000 | 972.000000 | 972.000000 | Centro del viñeteo (Ec. 8) y de la matriz de cámara (Paso 2). |
| `DewarpFlag` | — | 0 | 0 | 0 | 0 | 0 = sin corregir: se corrige la distorsión. |
| `DewarpData` | — | 2025-11-19;2174.669921875… | 2025-11-19;2176.810058593… | 2025-11-19;2181.600097656… | 2025-11-19;2194.820068359… | Fecha; fx, fy, cx, cy, k1, k2, p1, p2, k3 (Paso 2). |
| `SensorGain` | — | 1.000 | 1.000 | 1.000 | 1.000 | Ganancia g de la Ec. 9. |
| `ExposureTime` | — | 1082 | 930 | 1225 | 960 | Tiempo de exposición t en µs (Ec. 9). |
| `SensorGainAdjustment` | — | 0.490355 | 0.533090 | 0.662516 | 0.798329 | pCam de la Ec. 4–6. |
| `Irradiance` | — | 10083.456 | 8527.283 | 6645.929 | 6470.521 | I_LS × pLS de la Ec. 4–6. |
| `RelativeOpticalCenterX` | — | 7.140015 | 31.119995 | 3.250000 | 0.000000 | Disparidad respecto de NIR: punto de partida de la ECC (SUPUESTO S2). |
| `RelativeOpticalCenterY` | — | -8.937988 | -26.705994 | -11.870972 | 0.000000 | Disparidad respecto de NIR: punto de partida de la ECC (SUPUESTO S2). |
| `CalibratedFocalLength` | 3725.151611 | 2170.000000 | 2170.000000 | 2170.000000 | 2170.000000 | Focal en píxeles: escala inicial RGB→MS (SUPUESTO S3). |
| `GimbalPitchDegree` | -15.10 | -15.10 | -15.10 | -15.10 | -15.10 | Inclinación de la cámara (-90° = cenital). Se registra; no corrige. |
| `BandName` | — | Green | Red | RedEdge | NIR | Nombre de la banda. |
| `BandFreq` | — | 560(+/-16)nm | 650(+/-16)nm | 730(+/-16)nm | 860(+/-26)nm | Centro y ancho de la banda. |
| `ImageSource` | — | MS_G_CAMERA | MS_R_CAMERA | MS_RE_CAMERA | MS_NIR_CAMERA | Cámara que tomó la imagen. |
| `UTCAtExposure` | 2026-09-10T18:20:35.968980 | 2026-09-10T18:20:35.994920 | 2026-09-10T18:20:35.994994 | 2026-09-10T18:20:35.994846 | 2026-09-10T18:20:35.994979 | Hora UTC de la exposición. |
| `DewarpHMatrix` | — | 1.716200,0.000000,415.752… | 1.716200,0.000000,415.752… | 1.716200,0.000000,415.752… | 1.716200,0.000000,415.752… | Leída, no se usa (la alineación se estima con ECC). |
| `CalibratedHMatrix` | — | 9.958338e-01,1.489309e-02… | 9.962287e-01,1.326670e-02… | 1.002381e+00,7.572867e-03… | 9.917967e-01,8.357411e-03… | Homografía al plano de diseño (Paso 3). |

## Otras etiquetas presentes

| Etiqueta | RGB | G | R | RE | NIR | |
|---|---|---|---|---|---|---|
| `AbsoluteAltitude` | +131.217 | +131.233 | +131.233 | +131.233 | +131.233 |  |
| `AltitudeType` | RtkAlt | RtkAlt | RtkAlt | RtkAlt | RtkAlt |  |
| `CamReverse` | 0 | 0 | 0 | 0 | 0 |  |
| `Cfg_cnt` | — | 1 | 1 | 1 | 1 |  |
| `DroneModel` | M3M | M3M | M3M | M3M | M3M |  |
| `FlightPitchDegree` | +0.70 | +0.70 | +0.70 | +0.70 | +0.70 |  |
| `FlightRollDegree` | -0.40 | -0.40 | -0.40 | -0.40 | -0.40 |  |
| `FlightXSpeed` | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |  |
| `FlightYSpeed` | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |  |
| `FlightYawDegree` | -8.40 | -8.50 | -8.50 | -8.50 | -8.50 |  |
| `FlightZSpeed` | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |  |
| `FocusDistance` | -1 | — | — | — | — |  |
| `GimbalReverse` | 0 | 0 | 0 | 0 | 0 |  |
| `GimbalRollDegree` | +0.00 | +0.00 | +0.00 | +0.00 | +0.00 |  |
| `GimbalYawDegree` | -8.50 | -8.50 | -8.50 | -8.50 | -8.50 |  |
| `GpsLatitude` | (omitido) | (omitido) | (omitido) | (omitido) | (omitido) |  |
| `GpsLongitude` | (omitido) | (omitido) | (omitido) | (omitido) | (omitido) |  |
| `GpsStatus` | RTK | RTK | RTK | RTK | RTK |  |
| `LS_status` | — | 2 | 2 | 2 | 2 |  |
| `LS_type` | — | 1 | 1 | 1 | 1 |  |
| `Package_idx` | — | 97 | 97 | 97 | 97 |  |
| `PictureQuality` | 89 | — | — | — | — |  |
| `RawData` | — | 6593.000 6151.000 7360.00… | 6593.000 6151.000 7360.00… | 6593.000 6151.000 7360.00… | 6593.000 6151.000 7360.00… |  |
| `RelativeAltitude` | +3.156 | +3.156 | +3.156 | +3.156 | +3.156 |  |
| `RtkDiffAge` | 0.00000 | 0.00000 | 0.00000 | 0.00000 | 0.00000 |  |
| `RtkFlag` | 16 | 16 | 16 | 16 | 16 |  |
| `RtkStdHgt` | 2.73626 | 2.73843 | 2.73843 | 2.73843 | 2.73843 |  |
| `RtkStdLat` | 1.09155 | 1.09188 | 1.09188 | 1.09188 | 1.09188 |  |
| `RtkStdLon` | 1.10327 | 1.10391 | 1.10391 | 1.10391 | 1.10391 |  |
| `SelfData` |  |  |  |  |  |  |
| `SensorIndex` | — | 1 | 2 | 3 | 4 |  |
| `ShutterCount` | 28 | — | — | — | — |  |
| `ShutterType` | Mechanical | Electronic | Electronic | Electronic | Electronic |  |
| `SurveyingMode` | 1 | 1 | 1 | 1 | 1 |  |
| `Version` | 1.6 | 1.6 | 1.6 | 1.6 | 1.6 |  |

## Fórmulas de calibración

Fuente: DJI Mavic 3M Image Processing Guide, v1.0, 2023-08 [DJI], https://dl.djicdn.com/downloads/DJI_Mavic_3_Enterprise/20230829/Mavic_3M_Image_Processing_Guide_EN.pdf (página de descargas: https://ag.dji.com/mavic-3-m/downloads). Cada paso se aplica solo si la banda trae sus etiquetas; `ResultadoHilera.motivo` lista los pasos aplicados. La calibración es siempre **RELATIVA**.

| Paso | Fórmula | Fuente | Implementación |
|---|---|---|---|
| 1. Normalización y nivel de negro | I_n = DN / 2^bits ; I_BL,n = BlackLevel / 2^bits ; I_n − I_BL,n (negativos a 0) | Ec. 9, pág. 10 (normalización por 2^BitsPerSample; BlackLevel 3200@16bit, tabla XMP pág. 6) | `calibrar_banda`; bits = tipo de dato de la TIFF (uint16 → 16). |
| 2. Viñeteo | I'(x, y) = I(x, y) × (k5·r⁶ + k4·r⁵ + k3·r⁴ + k2·r³ + k1·r² + k0·r + 1,0) ; r = √((x − CalibratedOpticalCenterX)² + (y − CalibratedOpticalCenterY)²) | Ec. 7 y 8, Paso 1, pág. 8; k0…k5 = VignettingData | `corregir_vineteo`, solo si VignettingFlag = 0. |
| 3. Distorsión | cv2.undistort(I, K, [k1, k2, p1, p2, k3]) ; K = [[fx, 0, CalibratedOpticalCenterX + cx], [0, fy, CalibratedOpticalCenterY + cy], [0, 0, 1]], sin newcameramtx | Paso 2, pág. 9; fx, fy, cx, cy, k1, k2, p1, p2, k3 = DewarpData | `corregir_distorsion`, solo si DewarpFlag = 0. |
| 4. Plano de diseño | cv2.warpPerspective(I, CalibratedHMatrix) ; fuera de la imagen = sin dato | Paso 3, pág. 9 | `plano_disenado`. |
| 5. Ganancia y exposición | I_cam = (I_n − I_BL,n) / (SensorGain × ExposureTime / 10⁶) | Ec. 9, pág. 10 (ExposureTime en µs) | `calibrar_banda`. |
| 6. Sensor de luz solar | ρ = I_cam × pCam / (I_LS × pLS) × ρ_NIR ; pCam = SensorGainAdjustment ; I_LS × pLS = Irradiance. Se calcula I_cam × SensorGainAdjustment / Irradiance; ρ_NIR no se conoce sin panel → RELATIVA | Ec. 4–6, pág. 8; etiquetas en pág. 6 y 10 | `calibrar_banda`. En NDVI, NDRE y GNDVI el factor ρ_NIR común se cancela. |
| 7. Alineación entre bandas | ECC (cv2.findTransformECC, homografía) sobre bordes: suavizado gaussiano + magnitud de Sobel; correlación < umbral_ecc → disparo no confiable, se excluye | Paso 4, Método 1, pág. 9 (la guía no fija umbral) | `alineacion.registrar`; umbral_ecc = 0,70 PROVISIONAL (config.toml). |

## Pasos no confirmados por la guía (SUPUESTO)

Cada uno está marcado `SUPUESTO Sn` en el código.

| Id | Supuesto | Detalle | Código |
|---|---|---|---|
| S1 | Orden nivel de negro / viñeteo | La guía aplica el viñeteo a la imagen de entrada (Paso 1) y resta el negro en la Ec. 9, sin fijar el orden. Se resta primero el negro, porque es un desplazamiento del sensor y el viñeteo una atenuación de la señal. | `procesamiento/calibracion.py`, `calibrar_banda` |
| S2 | Signo y banda de RelativeOpticalCenter | La guía la define como disparidad "relativa a la banda NIR", sin signo. La referencia del proyecto es R: se usa la diferencia banda − R, se prueban ambos signos y la identidad, y gana la mayor correlación ECC. | `procesamiento/alineacion.py`, `candidatos_centro_optico` |
| S3 | Registro de la RGB con las bandas MS | La guía solo alinea las bandas MS. Llevar la RGB al marco MS (escala por focales + ECC de luminancia contra G) es propio de este proyecto. | `procesamiento/alineacion.py`, `inicial_ms_a_rgb`; `pipeline.py` |
| S4 | Valor del umbral ECC | La guía no da un umbral. 0,70 es PROVISIONAL y se recalibra con `reporte_alineacion` sobre tomas cenitales reales. Las tomas oblicuas se siguen excluyendo. | `procesamiento/config.toml`, `[alineacion] umbral_ecc` |

## Conclusiones para la calibración

- Las cuatro bandas traen `Irradiance`, `SensorGain`, `ExposureTime`, `SensorGainAdjustment`, `VignettingData`, `BlackLevel`: se aplican las correcciones de la DJI Mavic 3M Image Processing Guide [DJI] (tabla anterior).
- No hay panel de reflectancia: el resultado es **RELATIVO** (normalizado por el sensor de luz solar), no reflectancia absoluta. `calibracion=RELATIVA` en todos los resultados.
- `GimbalPitchDegree` de las tomas: -15,10°; -6,60°; -10,40°. El vuelo definitivo será cenital (-90°).
