# Modelo de análisis de Centinela

Cómo se pasa de los archivos del DJI Mavic 3 Multispectral a un nivel de alerta por tramo de
hilera. Todo hallazgo es una **posible causa por revisar** en terreno, nunca un diagnóstico.
Ningún umbral está calibrado todavía con datos de esta casa sombra: todos son PROVISIONALES o
HEURÍSTICOS y están en `procesamiento/config.toml` y `procesamiento/umbrales.toml`.

## Flujo

```
Carga (web) o importar_carpeta ──► Vuelo PENDIENTE + Imagen por archivo (agrupadas por disparo)
                                        │
  hilo automático o procesar_vuelos ───┤ PENDIENTE → PROCESANDO (UPDATE condicional)
                                        │
   por disparo:  lectura → calibración → alineación ECC → máscara → banda de hilera
                 → índices (solo en la máscara) → daño foliar (en el dosel)
                                        │
   por hilera:   mediana de los disparos válidos → ResultadoHilera
   por jornada:  clasificación contra las hileras de la misma fecha → nivel, tipo_alerta, motivo
                                        │
                                        └► PROCESADO, o ERROR con mensaje legible
```

El paquete `procesamiento/` es Python puro (numpy, OpenCV, rasterio, sin Django) y se prueba solo
(`procesamiento/tests/`). La parte Django está en `interfaz/servicios/` y en los comandos de
`interfaz/management/commands/`.

## Integración con los modelos existentes

- `Carga` no cambió: `Vuelo.carga` es un `OneToOneField` nulo hacia `Carga`. Las cargas antiguas
  quedan sin Vuelo y la tabla de Cargas muestra su estado anterior.
- Cada carga web y cada `importar_carpeta` crean su Vuelo PENDIENTE y una `Imagen` por archivo
  reconocido (`interfaz/servicios/registro.py`). Por defecto los archivos de `importar_carpeta`
  **no se copian**: se guarda su ruta absoluta (un vuelo puede pesar varios GB). Con `--copiar` se
  copian a `media/importados/<fecha-hora>-<carpeta>/` y el vuelo deja de depender de la carpeta original.
- Los archivos de posicionamiento (`_PPKNAV.nav`, `_PPKOBS.obs`, `_PPKRAW.bin`, `_Timestamp.MRK`)
  se guardan como rutas en `Vuelo.archivos_posicionamiento`, sin procesarlos.
- La previsualización en falso color `_F.JPG` se registra como `Imagen` banda F y no entra al análisis.
- Los campos que se agregaron al ER están en la sección siguiente.

## Cambios respecto al ER del informe

El ER del informe define Vuelo, Imagen, ResultadoHilera y DanoMalla. Todo lo que se agregó o se
cambió está en esta lista (migración `0003_vuelo_imagen_resultados`). **DanoMalla** quedó igual que en
el ER. **Carga**, que ya existía, no cambió ningún campo.

- **Vuelo**
  - `carga`, nuevo modelo de relación: `OneToOneField` nulo hacia `Carga` (`related_name="vuelo"`). Une el
    modelo de Cargas que ya existía con el del ER sin migrar datos; las cargas antiguas quedan sin Vuelo.
  - `carpeta_origen`, nuevo: carpeta de donde vinieron los archivos (con `--copiar`, la carpeta
    original y no la copia). Sirve para avisar si una carpeta ya se importó.
  - `archivos_posicionamiento`, nuevo (JSON): rutas de `.nav`, `.obs`, `.bin` y `.MRK`, que se
    guardan sin procesar.
  - `sintetico`, nuevo (booleano): marca los vuelos de `generar_vuelo_sintetico`.
- **Imagen**
  - `zona`, nuevo (FK nula a Zona): asocia el disparo a la zona cuando la Carga no trae hilera
    ("asignación pendiente").
  - `calidad_alineacion`, nuevo (decimal nulo): correlación ECC de la banda (G, RE, NIR, RGB).
  - `metricas`, nuevo (JSON): resultado del disparo (confiable, motivo, cobertura, p10/p50/p90 de
    cada índice, daño foliar), solo en la fila RGB del disparo (o R si no hay RGB).
  - `hilera` y `sector` son nulos: el ER dice "hilera o sector", y una carga solo con zona no trae
    ninguno de los dos.
  - `tomada_en` es nulo: un archivo sin fecha en el nombre se registra igual.
  - Restricción única nueva `(vuelo, num_disparo, banda)`: reprocesar no duplica imágenes.
- **ResultadoHilera**
  - `nivel` y `tipo_alerta` admiten nulo (nuevo): "sin clasificar" por datos o referencia
    insuficientes, que no se muestra como verde.
  - `ndvi`, `ndre`, `gndvi`, `dano_foliar_pct`, `cobertura_pct` e `imagen_ref` admiten nulo: una
    hilera sin disparos válidos no tiene esos valores.
  - Restricción única nueva `(vuelo, hilera)`: reprocesar reemplaza el resultado.
- **Sin campos nuevos por `--copiar`:** la copia se registra con los campos existentes
  (`Carga.carpeta` = ruta relativa en `media/`, `Imagen.ruta_original` = ruta de la copia).
- **Estados en la tabla Cargas** (solo presentación; los valores del modelo siguen siendo los del ER):
  PROCESADO se muestra "Analizado"; PENDIENTE y PROCESANDO, "En proceso"; ERROR, "Error". Un vuelo
  interior PROCESADO sin ninguna hilera clasificada se muestra "Analizado, sin clasificar" en tono de
  advertencia, con el motivo en el tooltip.

## Decisiones de diseño

1. **Calibración [DJI].** Se aplican, si el XMP trae sus etiquetas: normalización por 2^bits y
   nivel de negro (Ec. 9), viñeteo (Ec. 7 y 8), distorsión (Paso 2), plano de diseño con
   `CalibratedHMatrix` (Paso 3), ganancia × tiempo de exposición (Ec. 9) y sensor de luz solar
   (Ec. 4–6). La fórmula exacta de cada paso, su fuente y los pasos marcados SUPUESTO están en
   `docs/metadatos_dron.md`. **Sin panel de
   reflectancia el resultado es relativo** y queda `calibracion=RELATIVA`; `COMPLETA` exige factores
   de panel para las cuatro bandas en `config.toml`.
2. **Alineación [REG25].** `findTransformECC` con homografía de G, RE y NIR respecto de R. Se parte
   de la diferencia de `RelativeOpticalCenter` (se prueban ambos signos y la identidad en un paso
   grueso a escala 0,25, y se refina a escala 0,5). La ECC se calcula sobre la **magnitud del
   gradiente**: entre R y NIR la vegetación tiene contraste invertido y la correlación de
   intensidades sale negativa (lo comprobamos con los datos sintéticos: sobre intensidades la ECC no
   convergió para RE ni NIR). No se usan puntos clave. Bajo `umbral_ecc` el disparo es
   **no confiable** y se excluye; no se fuerza.
3. **RGB y multiespectral son cámaras distintas** (RGB 5280×3956, MS 2592×1944, otra focal). La
   máscara sale de la RGB y los índices de las MS, así que la RGB también se registra: se escala por
   la razón de focales del XMP y luego se ajusta con ECC su luminancia contra la banda G (visible
   contra visible). Si esa alineación queda bajo el umbral, se usa la máscara Otsu sobre NDVI y no se
   mide daño foliar; queda anotado en el motivo.
4. **Máscara [MN08, W95, G19].** ExG − ExR > 0 sobre coordenadas cromáticas, sin sombras (V bajo)
   ni superficies poco saturadas (acolchado plástico, postes, suelo gris), con apertura morfológica.
   Alternativa configurable: Otsu sobre NDVI. Si la cobertura de la banda de hilera es menor a
   20 %, el disparo queda como **datos insuficientes**.
5. **Índices [P15, G19, SENS24].** NDVI, NDRE, GNDVI y NDRE/NDVI, solo en máscara ∩ banda de hilera ∩
   píxeles válidos; denominadores menores que ε se descartan. Se guardan p10, p50 y p90 por disparo
   (en `Imagen.metricas`); la hilera usa la mediana de las medianas de sus disparos válidos.
6. **Daño foliar [REDALYC].** Las hojas cloróticas o necróticas no pasan ExG − ExR > 0, así que el
   daño se busca en el **dosel**: la máscara cerrada con un núcleo de 25 px, dentro de la banda de
   hilera. Método `hsv` con rangos fijos, o `kmeans_lab`. Las regiones principales se guardan
   normalizadas (0–1) respecto de la RGB, para dibujar el recuadro sobre la miniatura, con la
   etiqueta "Anomalía detectada".
7. **Referencia = jornada.** Una Carga cubre una zona o una hilera, así que un Vuelo solo no llega a
   las 6 hileras válidas que exige la clasificación. Se compara contra **todos los Vuelo INTERIOR
   PROCESADO de la misma fecha**; al procesar un vuelo se reclasifica la jornada completa. "Vuelo
   anterior" = jornada anterior.
8. **Clasificación [IH93, SENS24, P23, P15].** Sin umbrales absolutos de índice. Reglas: z robusto
   del NDRE con piso de MAD, índice de suficiencia de NDRE y GNDVI respecto del percentil 90 de la
   jornada, cambio frente a la jornada anterior neto de la tendencia global y % de daño foliar.
   Nivel = el más alto de las reglas activadas; `motivo` guarda cada regla con su valor y umbral.
   `tipo_alerta`: DEFICIENCIA si bajan NDRE o GNDVI sin daño visible, ENFERMEDAD si hay daño foliar o
   manchas, NINGUNA si es verde. Si el NDVI mediano de la jornada cae fuera de 0,2–0,95 se agrega la
   advertencia "revisar calibración o máscara".
9. **Segundo plano idempotente.** Al subir una carga por la web, `interfaz/servicios/automatico.py`
   lanza (tras el commit) un único hilo que procesa los PENDIENTE hasta vaciarlos; la primera vez en
   cada proceso del servidor devuelve a PENDIENTE los vuelos que quedaron en PROCESANDO. El hilo y
   `procesar_vuelos` reclaman cada vuelo con un UPDATE condicional
   (PENDIENTE → PROCESANDO), analiza fuera de la transacción y guarda todo dentro de una
   transacción. Reprocesar reemplaza los resultados (restricciones únicas `(vuelo, num_disparo,
   banda)` y `(vuelo, hilera)`).
10. **Fotos sin dron.** `Vuelo.es_captura_dron = False` (casilla en Cargas o `importar_carpeta
    --sin-dron`): cada JPG o PNG es un disparo RGB, ordenado por la fecha EXIF. En EXTERIOR se procesa
    como siempre (miniatura con la rotación EXIF + `detectar_roturas`). En INTERIOR no se alinea ni se
    calculan índices: se crea el `ResultadoHilera` sin nivel con el motivo «Fotos no capturadas con
    el dron…». En una jornada, el resultado de un vuelo del dron gana al de fotos comunes de la misma
    hilera, y un día solo con fotos comunes no cuenta como jornada anterior.
11. **Malla [FAB-GABOR, NET-MRCNN].** `procesamiento/malla.py::detectar_roturas` es un detector sin
    entrenamiento: la malla sana es una trama fina de tono parejo y una rotura abre un hueco más
    oscuro. Difumina la trama, estima el tono de la malla con una mediana amplia, calcula un
    contraste robusto (MAD) y segmenta lo más oscuro. Descarta lo chico o muy grande, los hilos
    sueltos, lo que toca el borde y las puntadas de una costura (trazos alargados que siguen a otro
    sobre su mismo eje). Reporta las manchas con contraste medio ≥ `z_rotura`, con severidad por
    área relativa. En vuelos EXTERIOR se guarda cada detección como `DanoMalla` AUTOMATICO
    PENDIENTE; al reprocesar (`procesar_vuelos --reprocesar-malla`) solo se reemplazan esas y no se
    repite lo que el operador ya marcó, confirmó o descartó. `evaluar_malla` mide aciertos, roturas
    no detectadas y falsos positivos contra las marcas del operador.
    **Limitaciones:** no reporta roturas más claras que la malla (cielo detrás del techo), no
    distingue parches y el área relativa depende de la distancia de la foto. Con 23 fotos de
    celular (nov. 2026) encontró las 16 roturas oscuras evidentes y ninguna en las 8 fotos de
    parches; no vio 3 agujeros chicos o claros del techo. Umbrales PROVISIONALES en
    `config.toml [malla]`. La etapa siguiente es un modelo entrenado (detección de anomalías con
    PatchCore entrenado con malla sana, o YOLO/segmentación preentrenado con datasets de telas).

## Supuestos abiertos

- **Regla "central" de asignación a hilera.** En una toma cenital, la banda de cultivo que cruza el
  centro de la imagen se asume que es la hilera indicada en la Carga. No está validado con vuelos
  reales; si la Carga trae solo zona, el disparo queda asociado a la zona con hilera nula y motivo
  "asignación pendiente", sin inventar una asignación. Se puede cambiar a `imagen_completa`
  (solo para pruebas) en `[filas] regla`.
- **Signo del centro óptico relativo (SUPUESTO S2).** La guía dice que `RelativeOpticalCenter` es
  relativo a NIR pero no da el signo; se prueban ambos (`signo_centro_optico = "auto"`). Si los vuelos
  cenitales muestran un signo constante, conviene fijarlo. Los demás supuestos de calibración (S1 y
  S3) están en `docs/metadatos_dron.md`.
- **Umbral ECC sobre gradientes (0,70).** Con datos sintéticos las correlaciones fueron de alrededor
  de 0,96 (G), 0,80–0,86 (RE), 0,84–0,85 (NIR) y 0,96 (RGB); en las 3 tomas oblicuas de muestra,
  0,80–0,93 (G), 0,47–0,66 (RE) y 0,35–0,41 (NIR), ya con `CalibratedHMatrix` aplicada. Esas tomas son oblicuas a unos 3 m: el paralaje
  entre cámaras explica la baja correlación y por eso no sirven para fijar el umbral. **El umbral no
  se baja para aceptarlas**: siguen excluidas y el motivo queda guardado. Para recalibrarlo con
  vuelos cenitales reales, `python manage.py reporte_alineacion` imprime la ECC por vuelo, disparo y
  banda, con el motivo de exclusión y un resumen por banda (SUPUESTO S4).
- **Referencia por jornada.** Supone que las hileras de una misma fecha se vuelan en condiciones de
  luz comparables.
- **Sin panel de reflectancia.** Todos los valores son relativos; no se comparan con valores
  absolutos de la literatura.
- **Valores HSV de clorosis y necrosis.** PROVISIONALES; el suelo café dentro del dosel podría
  confundirse con necrosis.
- **Miniaturas y rutas.** Sin `--copiar`, `importar_carpeta` guarda rutas absolutas: si la carpeta ya
  no existe al reprocesar, el vuelo queda en ERROR con un mensaje que lo dice y sugiere reconectarla
  o importar con `--copiar`. Las miniaturas ya generadas se conservan.

## Parámetros

| Parámetro | Valor | Archivo / sección | Fuente | Estado |
|---|---|---|---|---|
| Patrón de nombre de disparo | `DJI_AAAAMMDDHHMMSS_NNNN_<sufijo>` | config `[nombres]` | Archivos del dron | — |
| Umbral ECC (gradiente) | 0,70 | config `[alineacion]` | Datos sintéticos propios | PROVISIONAL |
| Escalas ECC (gruesa / fina) | 0,25 / 0,5 | config `[alineacion]` | Rendimiento medido | PROVISIONAL |
| Representación ECC | gradiente | config `[alineacion]` | Contraste invertido R/NIR | HEURÍSTICA |
| Máscara | ExG − ExR > 0 | config `[mascara]` | [MN08], [W95] | — |
| V de sombra | < 45 | config `[mascara]` | Ninguna | PROVISIONAL |
| S mínima | < 30 | config `[mascara]` | Ninguna | HEURÍSTICA |
| Cobertura mínima de la hilera | 20 % | config `[mascara]` | Enunciado del proyecto | HEURÍSTICA |
| Cierre del dosel | 25 px | config `[mascara]` | Ninguna | HEURÍSTICA |
| Relación pico/fondo de la FFT | ≥ 6 | config `[filas]` | Ninguna | HEURÍSTICA |
| Período de hileras aceptado | 4 %–35 % del lado | config `[filas]` | Ninguna | HEURÍSTICA |
| Clorosis (HSV OpenCV) | H 20–34, S ≥ 60, V ≥ 80 | config `[dano_foliar.clorosis]` | Enunciado del proyecto | PROVISIONAL |
| Necrosis (HSV OpenCV) | H 5–19, S ≥ 50, V 40–180 | config `[dano_foliar.necrosis]` | Enunciado del proyecto | PROVISIONAL |
| K de K-means Lab | 4 | config `[dano_foliar]` | [REDALYC] (método) | PROVISIONAL |
| Área mínima de región | 30 px | config `[dano_foliar]` | Ninguna | HEURÍSTICA |
| Hileras válidas mínimas | 6 | umbrales `[referencia]` | Enunciado del proyecto | HEURÍSTICA |
| z robusto: constante | 0,6745 | umbrales `[z_ndre]` | [IH93] | — |
| Piso de MAD | 1 % de la mediana | umbrales `[z_ndre]` | Ninguna | HEURÍSTICA |
| z Observación / Acción | ≤ −2 / ≤ −3,5 | umbrales `[z_ndre]` | −3,5: [IH93]; −2: ninguna | HEURÍSTICA |
| Suficiencia: percentil | 90 | umbrales `[suficiencia]` | [SENS24] | HEURÍSTICA |
| Suficiencia Obs. / Acción | < 0,95 / < 0,90 | umbrales `[suficiencia]` | Inspirada en [SENS24] | HEURÍSTICA |
| Cambio neto Obs. / Acción | < 0,90 / < 0,80 | umbrales `[cambio]` | Tendencia fenológica [P23] | HEURÍSTICA |
| Daño foliar Obs. / Acción | ≥ 5 % / ≥ 15 % | umbrales `[dano_foliar]` | Ninguna | HEURÍSTICA |
| NDVI plausible de la jornada | 0,2–0,95 | umbrales `[plausibilidad]` | Ninguna | HEURÍSTICA |

## Lo que se midió y lo que no

- **Medido.**
  - La alineación recupera un desplazamiento sintético conocido con error menor a 1 px; lo comprueba una prueba automática.
  - En el equipo de desarrollo, un disparo real de 2592×1944 tarda unos 16 s.
  - Las correlaciones ECC de la sección anterior.
- **No medido.** No hay ninguna cifra de precisión, sensibilidad ni falsos positivos de la detección
  de estrés, enfermedad o daño foliar: para eso hacen falta vuelos cenitales reales con
  verificación en terreno. Los datos sintéticos solo comprueban que el código hace lo que se
  diseñó, no que el modelo acierte en el cultivo.

## Comandos

```
python manage.py importar_carpeta <carpeta> --zona A-3 [--hilera 15] [--fecha AAAA-MM-DD]
python manage.py importar_carpeta <carpeta> --zona A-3 --copiar     # copia los archivos a media/
python manage.py importar_carpeta <carpeta> --tipo exterior --sector TECHO-3
python manage.py importar_carpeta <carpeta> --tipo exterior --sector TECHO-3 --sin-dron   # fotos de celular
python manage.py procesar_vuelos --una-vez
python manage.py procesar_vuelos --intervalo 60
python manage.py procesar_vuelos --recuperar --una-vez   # retoma los que quedaron en PROCESANDO
python manage.py procesar_vuelos --reprocesar-malla --una-vez   # vuelve a detectar roturas
python manage.py evaluar_malla [--fecha AAAA-MM-DD] [--sector LATERAL-E] [--detalle]
python manage.py reporte_alineacion [--vuelo ID ...]
python manage.py generar_vuelo_sintetico [--fecha AAAA-MM-DD] [--semilla N] [--disparos N]
```

## Referencias

Las citas completas están en el informe del proyecto; aquí se identifican por su clave.

- **[DJI]** DJI (2023). *Mavic 3M Image Processing Guide*, v1.0
  (https://dl.djicdn.com/downloads/DJI_Mavic_3_Enterprise/20230829/Mavic_3M_Image_Processing_Guide_EN.pdf).
  Corrección radiométrica, viñeteo, distorsión, sensor de luz solar y alineación de bandas.
- **[REG25]** Registro de bandas multiespectrales con ECC y modelo homográfico (informe del proyecto).
- **[MN08]** Meyer, G. E. y Neto, J. C. (2008). Verification of color vegetation indices for
  automated crop imaging applications. *Computers and Electronics in Agriculture*, 63(2).
- **[W95]** Woebbecke, D. M., Meyer, G. E., Von Bargen, K. y Mortensen, D. A. (1995). Color indices
  for weed identification under various soil, residue, and lighting conditions. *Transactions of the
  ASAE*, 38(1).
- **[G19]** Índices multiespectrales en tomate y efecto del fondo (informe del proyecto).
- **[P15]** Variación de los índices de vegetación durante el ciclo del cultivo (informe del proyecto).
- **[SENS24]** Índice de suficiencia de nitrógeno y cociente NDRE/NDVI (informe del proyecto).
- **[IH93]** Iglewicz, B. y Hoaglin, D. C. (1993). *How to Detect and Handle Outliers*. ASQC
  Quality Press.
- **[P23]** Cambios de los índices con la fenología (informe del proyecto).
- **[REDALYC]** Comparación de umbral fijo y K-means para segmentar daño foliar con OpenCV
  (informe del proyecto).
- **[FAB-GABOR]** Detección no supervisada de defectos en telas eliminando la textura periódica
  (Fourier, Gabor): p. ej. Tsai y Hsieh, *Applied Optics* 54 (2015), doi:10.1364/AO.54.002963, y
  "Automatic Detection of Texture Defects Using Texture-Periodicity and Gabor Wavelets",
  arXiv:1212.1329.
- **[NET-MRCNN]** Detección de daños en redes de acuicultura: "Netting Damage Detection for Marine
  Aquaculture Facilities Based on Improved Mask R-CNN", *J. Mar. Sci. Eng.* 10(7):996 (2022), y
  Akram et al., "Enhancing Aquaculture Net Pen Inspection", *IEEE Access* (2025).
- **[PATCHCORE]** Roth et al., "Towards Total Recall in Industrial Anomaly Detection", CVPR 2022
  (arXiv:2106.08265); implementación en anomalib. Candidato para la etapa con modelo entrenado.
- **[FAB-DATA]** Datasets de defectos en telas con la clase "agujero" para preentrenar: ZJU-Leaper,
  FabriD (Mendeley Data), FabricDefect (IEEE DataPort), FD Dataset (Figshare). Revisar la licencia
  de cada uno antes de usarlo.
