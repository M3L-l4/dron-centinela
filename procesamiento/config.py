"""Carga de config.toml y umbrales.toml."""

import copy
import tomllib
from pathlib import Path

CARPETA = Path(__file__).resolve().parent


def _leer(nombre, ruta=None):
    with open(ruta or CARPETA / nombre, "rb") as archivo:
        return tomllib.load(archivo)


def cargar_config(ruta=None, **cambios):
    """Configuración del procesamiento. `cambios` reemplaza secciones: mascara={"metodo": ...}."""
    datos = _leer("config.toml", ruta)
    return _mezclar(datos, cambios)


def cargar_umbrales(ruta=None, **cambios):
    return _mezclar(_leer("umbrales.toml", ruta), cambios)


def _mezclar(base, cambios):
    base = copy.deepcopy(base)
    for seccion, valores in cambios.items():
        if isinstance(valores, dict) and isinstance(base.get(seccion), dict):
            base[seccion] = _mezclar(base[seccion], valores)
        else:
            base[seccion] = valores
    return base
