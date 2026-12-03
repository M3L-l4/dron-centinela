"""HTML -> PDF con Chromium (Playwright).

Los reportes se renderizan con la misma plantilla en pantalla y en PDF; Chromium es el mismo motor del
navegador, así que el PDF sale igual a lo que se ve. Antes de convertir, el CSS, las fuentes y las imágenes
(/static/ y /media/) se incrustan en el HTML como data URI: el PDF no depende de que el servidor las sirva.

Instalación (una vez): pip install -r requirements.txt  y  python -m playwright install chromium.
CENTINELA_CHROMIUM (opcional) apunta a otro ejecutable de Chromium o Chrome.
"""

import base64
import mimetypes
import os
import re
from functools import lru_cache
from html import escape
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles import finders

CSS_REPORTES = "interfaz/css/centinela.css"
_RECURSO = re.compile(r"""(?P<antes>src=["']|url\(["']?)(?P<url>/(?:static|media)/[^"')\s]+)""")
_URL_CSS = re.compile(r"""url\(["']?(?P<ruta>[^"')]+)["']?\)""")

PIE = ('<div style="width:100%;padding:0 12mm;font:9px \'Public Sans\',Arial,sans-serif;color:#5b6862;'
       'display:flex;justify-content:space-between"><span>Centinela · {titulo}</span>'
       '<span>Página <span class="pageNumber"></span> de <span class="totalPages"></span></span></div>')


class PdfNoDisponible(Exception):
    """Falta Playwright o su Chromium; el mensaje dice cómo instalarlo."""


def _data_uri(ruta):
    tipo = mimetypes.guess_type(str(ruta))[0] or "application/octet-stream"
    if str(ruta).endswith(".woff2"):
        tipo = "font/woff2"
    return f"data:{tipo};base64,{base64.b64encode(Path(ruta).read_bytes()).decode('ascii')}"


def _archivo_local(url):
    """"/static/interfaz/img/x.svg" o "/media/miniaturas/1/x.jpg" -> ruta en disco, o None."""
    if url.startswith("/static/"):
        encontrado = finders.find(url[len("/static/"):])
        return Path(encontrado) if encontrado else None
    if url.startswith("/media/"):
        ruta = (Path(settings.MEDIA_ROOT) / url[len("/media/"):]).resolve()
        if Path(settings.MEDIA_ROOT).resolve() in ruta.parents and ruta.is_file():
            return ruta
    return None


def incrustar_recursos(html):
    """Reemplaza las referencias a /static/ y /media/ por data URI. Las que no existen quedan como están."""
    def reemplazar(m):
        ruta = _archivo_local(m["url"])
        return m["antes"] + (_data_uri(ruta) if ruta else m["url"])
    return _RECURSO.sub(reemplazar, html)


@lru_cache(maxsize=1)
def _css_cacheado(ruta, modificado):
    carpeta = Path(ruta).parent
    css = Path(ruta).read_text(encoding="utf-8")

    def fuente(m):
        archivo = (carpeta / m["ruta"]).resolve()
        return f'url("{_data_uri(archivo)}")' if not m["ruta"].startswith("data:") and archivo.is_file() else m[0]
    return _URL_CSS.sub(fuente, css)


def css_incrustado():
    """centinela.css con sus fuentes como data URI, para el <style> de la plantilla del PDF."""
    ruta = finders.find(CSS_REPORTES)
    return _css_cacheado(ruta, os.path.getmtime(ruta))


def html_a_pdf(html, titulo=""):
    """Convierte el HTML (ya renderizado) a PDF A4 con fondo de colores y pie con número de página."""
    try:
        from playwright.sync_api import Error as ErrorPlaywright
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise PdfNoDisponible("Falta instalar Playwright: ejecuta pip install -r requirements.txt y luego "
                              "python -m playwright install chromium.") from e
    html = incrustar_recursos(html)
    opciones = {"executable_path": os.environ["CENTINELA_CHROMIUM"]} if os.environ.get("CENTINELA_CHROMIUM") else {}
    try:
        with sync_playwright() as p:
            navegador = p.chromium.launch(**opciones)
            try:
                pagina = navegador.new_page()
                pagina.set_content(html, wait_until="load")
                return pagina.pdf(format="A4", print_background=True, prefer_css_page_size=True,
                                  display_header_footer=True, header_template="<span></span>",
                                  footer_template=PIE.format(titulo=escape(titulo)),
                                  margin={"top": "12mm", "bottom": "16mm", "left": "10mm", "right": "10mm"})
            finally:
                navegador.close()
    except ErrorPlaywright as e:
        if "Executable doesn't exist" in str(e) or "playwright install" in str(e):
            raise PdfNoDisponible("Falta el navegador que genera los PDF: ejecuta "
                                  "python -m playwright install chromium.") from e
        raise
