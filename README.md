# Dron Centinela

Sistema de monitoreo aéreo preventivo del cultivo de tomate en casa sombra (Pampa Concordia, Arica), basado en el dron DJI Mavic 3 Multispectral. Proyecto IV, Universidad de Tarapacá, 2026.

**Integrantes:** Melisa Huanca y Katalina Oviedo.

Documentación completa (modelo de datos, flujo de procesamiento, limitaciones conocidas): [wiki del proyecto en Redmine](http://pomerape.uta.cl/redmine/projects/farmbot-2026-1/wiki).

## Tecnologías

Python, Django, PostgreSQL, Bootstrap, Chart.js y Playwright (PDF de los reportes).

## Pantallas de la plataforma web

| Pantalla | Qué muestra |
|---|---|
| **Inicio** | Estado general del cultivo: disparos analizados, zonas evaluadas, hileras sin alertas y alertas de sanidad, más las hileras que requieren revisión. |
| **Zonas e hileras** | Mapa de la casa sombra con el nivel de cada hilera; panel de detalle con índices (NDVI, NDRE, daño foliar, cobertura) y posible diagnóstico. Botón "Descargar reporte" (PDF con las hileras a revisar). |
| **Malla antiáfido** | Visor de fotos por sector (techo y laterales), con las detecciones automáticas y manuales de roturas. Permite confirmar/descartar detecciones, marcar roturas a mano y marcar un sector sin daños. Botón "Descargar reporte" (PDF con las roturas pendientes). |
| **Carga de imágenes** | Formulario para subir las fotos de cada vuelo, con detección automática de si son del dron, y tabla de cargas con su estado de análisis. |
| **Análisis** | Tendencia del cultivo (con hipótesis de la causa) y seguimiento post-intervención (compara una hilera antes y después de un tratamiento), como acordeones. Ya no se descarga como PDF desde aquí — los reportes se descargan desde Zonas e hileras y Malla antiáfido. |

## Instalación (Windows)

1. Instalar Python 3.13 desde python.org. En el instalador, marcar la casilla "Add python.exe to PATH".
2. Clonar este repositorio con GitHub Desktop y abrir la carpeta en Visual Studio Code.
3. Abrir una terminal en la carpeta del proyecto y ejecutar, en orden:

```
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
python manage.py migrate
python manage.py cargar_demo
python manage.py runserver
```

   `cargar_demo` crea en la base de datos las 8 zonas, las 48 hileras (24 por
   tramo) y los 10 sectores de malla que usa la pantalla Cargas. Hay que
   ejecutarlo después de `migrate`; se puede repetir sin duplicar datos.

4. Abrir http://127.0.0.1:8000 en el navegador.

`playwright install chromium` descarga, una sola vez, el navegador con que se generan los PDF de
Reportes (unos 150 MB). Sin él la aplicación funciona igual, pero el botón "Descargar PDF" avisa que falta.

Si PowerShell bloquea la activación del entorno virtual, ejecutar una vez
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` y repetir el paso.

## Análisis de las imágenes del dron

El análisis está en el paquete `procesamiento/` (numpy, OpenCV y rasterio, sin Django) y corre en
segundo plano. Al subir una carga por la web el servidor la analiza solo, en un hilo aparte: aparece
*En proceso* en la tabla de Cargas y pasa sola a *Analizado* (o *Analizado, sin clasificar*, con el
motivo) o *Error*, aunque se cierre la página. Si se detiene el servidor a mitad de un análisis, ese
vuelo se retoma la próxima vez que se abra Cargas o se suba otra carga. `procesar_vuelos` queda como
respaldo manual (vuelos importados, reprocesos); `--recuperar` retoma a mano los que quedaron en
*Procesando*. Se desactiva con `CENTINELA_PROCESAR_AL_SUBIR=False`. Para vuelos grandes conviene
importar la carpeta copiada de la tarjeta SD en vez de subirla por el navegador. Sin `--copiar` los
archivos se quedan en esa carpeta y no hay que moverla; con `--copiar` se guardan en `media/`:

```
python manage.py importar_carpeta D:\DCIM\DJI_202609101521_004 --zona A-3 --hilera 15
python manage.py procesar_vuelos --una-vez
python manage.py reporte_alineacion
```

`reporte_alineacion` muestra la correlación ECC por vuelo, disparo y banda, para recalibrar el
umbral con vuelos cenitales reales.

**Manchas de oídio** (`procesamiento/oidio.py`). Detección adicional solo por color, sin
entrenamiento, que busca píxeles blanquecinos/grisáceos dentro del dosel de la hilera. Es una pista
más para revisar en terreno, no un diagnóstico, y no distingue plagas de insectos específicas.

**Roturas de la malla.** Los vuelos exteriores pasan por un detector sin entrenamiento que marca
las roturas más oscuras que la malla como *pendientes de revisar* en la pestaña Malla (no detecta
todavía agujeros más claros que la malla ni distingue parches). Para medir qué tan bien funciona,
marca a mano las roturas en la pestaña Malla (o marca los sectores sin daños) y ejecuta
`python manage.py evaluar_malla --detalle`. Después de cambiar `config.toml [malla]`, vuelve a
pasar el detector con `python manage.py procesar_vuelos --reprocesar-malla --una-vez`.

**Fotos que no son del dron.** En Cargas, al desmarcar «Fotos tomadas con el dron» se aceptan fotos
JPG o PNG de celular o cámara común, sin exigir el nombre DJI: cada foto es un disparo. En la malla se
revisan igual que las del dron; en el cultivo se guardan, pero la hilera queda *Sin clasificar*
porque no hay bandas multiespectrales para calcular NDVI/NDRE. Si el mismo día hay un vuelo del dron
de esa hilera, manda el resultado del dron. Desde una carpeta: `importar_carpeta <ruta> --sin-dron`.

Para generar datos de prueba sin el dron: `python manage.py generar_vuelo_sintetico` y luego `procesar_vuelos --una-vez`.
Los datos sintéticos quedan marcados como tales.

Los umbrales son provisionales o heurísticos y los hallazgos son posibles causas por revisar, no
diagnósticos. Detalles, supuestos y referencias en `docs/modelo_de_analisis.md`; las etiquetas XMP
que trae el dron, en `docs/metadatos_dron.md`.

## Datos de ejemplo

La configuración `USAR_DATOS_DEMO` (en `config/settings.py`) se controla con la variable de
entorno `CENTINELA_DEMO` y por defecto vale `True`:

- `True`: mientras no haya vuelos interiores procesados, Inicio, Zonas y Reportes muestran los datos
  de ejemplo de `interfaz/datos_demo.py`, y la tabla de Cargas agrega las filas de `CARGAS_DEMO`.
  Cuando hay vuelos procesados, Inicio, Zonas y Reportes muestran los resultados reales.
- `False`: solo datos reales. Sin vuelos procesados, las pantallas quedan vacías.

Mientras haya datos de ejemplo a la vista, la pantalla muestra la etiqueta "Datos de ejemplo".
Para desactivarlos en PowerShell, antes de `runserver`:

```
$env:CENTINELA_DEMO = "False"
python manage.py runserver
```

`False`, `0`, `no` y `off` (sin distinguir mayúsculas) desactivan los datos de ejemplo; cualquier
otro valor, o no definir la variable, los deja activos.

## Notas

- La carpeta `.venv` y la base de datos `db.sqlite3` no se suben al repositorio.
- Las fotografías del dron no se suben al repositorio; se comparten por Google Drive.
  Las carpetas `datos_muestra/` y `dataset/` están en `.gitignore`.
- La plataforma funciona sin internet: Bootstrap 5.3.8 y Chart.js 4.6.1 están
  en `interfaz/static/interfaz/vendor/` (con sus licencias MIT) y la tipografía
  Public Sans en `interfaz/static/interfaz/fonts/`. No se usa ningún CDN.
