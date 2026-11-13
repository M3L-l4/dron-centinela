"""Lectura de archivos del dron: agrupación por disparo, bandas TIFF, RGB y XMP."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

NS_DJI = "http://www.dji.com/drone-dji/1.0/"


@dataclass
class Disparo:
    num: int
    tomada_en: datetime | None
    archivos: dict = field(default_factory=dict)  # banda -> ruta

    @property
    def completo(self):
        """Tiene las cuatro bandas multiespectrales (la RGB es deseable pero no obligatoria)."""
        return all(b in self.archivos for b in ("G", "R", "RE", "NIR"))


@dataclass
class Agrupacion:
    disparos: list
    posicionamiento: list
    ignorados: list


def agrupar_disparos(rutas, nombres):
    """Agrupa archivos por disparo según los patrones de `nombres` (sección [nombres] de config.toml)."""
    patron = re.compile(nombres["disparo"], re.IGNORECASE)
    patron_pos = re.compile(nombres["posicionamiento"], re.IGNORECASE)
    bandas = {k.upper(): v for k, v in nombres["bandas"].items()}
    disparos, posicionamiento, ignorados = {}, [], []
    for ruta in sorted(map(Path, rutas)):
        m = patron.match(ruta.name)
        if m:
            num = int(m["num"])
            clave = (m["fecha"], num)
            if clave not in disparos:
                try:
                    tomada = datetime.strptime(m["fecha"], "%Y%m%d%H%M%S")
                except ValueError:
                    tomada = None
                disparos[clave] = Disparo(num=num, tomada_en=tomada)
            disparos[clave].archivos[bandas[m["sufijo"].upper()]] = str(ruta)
        elif patron_pos.match(ruta.name):
            posicionamiento.append(str(ruta))
        else:
            ignorados.append(str(ruta))
    return Agrupacion(list(disparos.values()), posicionamiento, ignorados)


def leer_xmp(ruta):
    """Etiquetas drone-dji del paquete XMP (atributos o elementos), como texto. {} si no hay XMP."""
    with open(ruta, "rb") as archivo:
        datos = archivo.read()
    inicio = datos.find(b"<x:xmpmeta")
    fin = datos.find(b"</x:xmpmeta>")
    if inicio < 0 or fin < 0:
        return {}
    paquete = datos[inicio:fin + len(b"</x:xmpmeta>")].decode("utf-8", "replace")
    try:
        raiz = ET.fromstring(paquete)
    except ET.ParseError:
        return {}
    etiquetas = {}
    prefijo = "{" + NS_DJI + "}"
    for nodo in raiz.iter():
        for nombre, valor in nodo.attrib.items():
            if nombre.startswith(prefijo):
                etiquetas[nombre[len(prefijo):]] = valor.strip()
        if isinstance(nodo.tag, str) and nodo.tag.startswith(prefijo) and nodo.text and nodo.text.strip():
            etiquetas[nodo.tag[len(prefijo):]] = nodo.text.strip()
    return etiquetas


def numero(xmp, clave, defecto=None):
    """Valor numérico de una etiqueta XMP ("+131.2" -> 131.2), o `defecto`."""
    try:
        return float(xmp[clave])
    except (KeyError, TypeError, ValueError):
        return defecto


def lista_numeros(xmp, clave):
    """"1.0, 2.0;3" -> [1.0, 2.0, 3.0]. Ignora partes no numéricas (p. ej. la fecha de DewarpData)."""
    texto = xmp.get(clave)
    if not texto:
        return []
    valores = []
    for parte in re.split(r"[;,\s]+", texto):
        try:
            valores.append(float(parte))
        except ValueError:
            continue
    return valores


def leer_banda(ruta):
    """Banda multiespectral como arreglo 2D (uint16 en el dron)."""
    import rasterio

    with rasterio.open(ruta) as fuente:
        return fuente.read(1)


def leer_rgb(ruta):
    """Imagen RGB en orden BGR de OpenCV (uint8)."""
    import cv2

    datos = np.fromfile(ruta, dtype=np.uint8)  # admite rutas con caracteres no ASCII en Windows
    imagen = cv2.imdecode(datos, cv2.IMREAD_COLOR)
    if imagen is None:
        raise ValueError(f"No se pudo leer la imagen RGB {Path(ruta).name}.")
    return imagen
