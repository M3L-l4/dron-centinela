"""Datos de ejemplo de Centinela.

Mientras no exista el análisis real de las imágenes del dron, las pantallas
leen sus datos desde aquí. Los niveles de alerta usan siempre los mismos
códigos: "ok" (Normal), "warn" (Observación) y "danger" (Acción inmediata).
"""

from datetime import date, datetime

NIVELES = {"ok": "Normal", "warn": "Observación", "danger": "Acción inmediata", "sin": "Sin clasificar"}

CASA_SOMBRA = "Pampa Concordia"
VUELO_ACTUAL = date(2026, 10, 12)
VUELO_ANTERIOR = date(2026, 10, 5)
TIPO_VUELO_ACTUAL = "interior"

# Zona que se muestra al abrir la pantalla Zonas sin elegir una.
ZONA_INICIAL = "B-3"

# Fondos de las fotografías (en interfaz/static/).
FOTO_SANA = {"fondo": "interfaz/img/foto-sana.svg", "viewbox": "0 0 312 168"}

# Las 8 zonas de la casa sombra. Cada lado (A norte, B sur) tiene 4 zonas de
# 6 hileras. Solo se anotan las hileras con alerta; el resto queda "ok".
ZONAS = [
    {
        "codigo": "A-1",
        "alertas": [],
        "metricas": {"dano_foliar": 3, "estres": "Bajo", "ndvi": 0.78, "ndre": 0.37, "imagenes": 18},
        "foto": {**FOTO_SANA, "hilera": 3, "detecciones": []},
    },
    {
        "codigo": "A-2",
        "alertas": [
            {
                "hilera": 9,
                "nivel": "warn",
                "detecciones": 0,
                "resumen": "NDRE bajo · Posible deficiencia nutricional",
                "ndvi": 0.70,
                "ndre": 0.22,
                "tendencia": "Nueva en este vuelo",
                "foto": {
                    "fondo": "interfaz/img/foto-a2-h9.svg",
                    "viewbox": "0 0 176 112",
                    "detecciones": [{"x": 60, "y": 18, "w": 88, "h": 80, "nivel": "warn", "etiqueta": "Deficiencia"}],
                },
            },
        ],
        "metricas": {"dano_foliar": 6, "estres": "Medio", "ndvi": 0.72, "ndre": 0.29, "imagenes": 17},
    },
    {
        "codigo": "A-3",
        "alertas": [],
        "metricas": {"dano_foliar": 2, "estres": "Bajo", "ndvi": 0.79, "ndre": 0.38, "imagenes": 17},
        "foto": {**FOTO_SANA, "hilera": 15, "detecciones": []},
    },
    {
        "codigo": "A-4",
        "alertas": [
            {
                "hilera": 21,
                "nivel": "danger",
                "detecciones": 4,
                "resumen": "4 detecciones · Posible hongo",
                "ndvi": 0.52,
                "ndre": 0.24,
                "tendencia": "Empeoró desde el vuelo del 05 oct",
                "foto": {
                    "fondo": "interfaz/img/foto-a4-h21.svg",
                    "viewbox": "0 0 176 112",
                    "detecciones": [{"x": 60, "y": 18, "w": 88, "h": 80, "nivel": "danger", "etiqueta": "Posible hongo"}],
                },
            },
        ],
        "metricas": {"dano_foliar": 24, "estres": "Alto", "ndvi": 0.64, "ndre": 0.30, "imagenes": 18},
    },
    {
        "codigo": "B-1",
        "alertas": [],
        "metricas": {"dano_foliar": 4, "estres": "Bajo", "ndvi": 0.77, "ndre": 0.36, "imagenes": 18},
        "foto": {**FOTO_SANA, "hilera": 4, "detecciones": []},
    },
    {
        "codigo": "B-2",
        "alertas": [],
        "metricas": {"dano_foliar": 5, "estres": "Bajo", "ndvi": 0.75, "ndre": 0.35, "imagenes": 18},
        "foto": {**FOTO_SANA, "hilera": 10, "detecciones": []},
    },
    {
        "codigo": "B-3",
        "alertas": [
            {
                "hilera": 15,
                "nivel": "warn",
                "detecciones": 2,
                "resumen": "2 detecciones · Posible hongo",
                "ndvi": 0.66,
                "ndre": 0.31,
                "tendencia": "Sigue en observación desde el 05 oct",
                "foto": {
                    "fondo": "interfaz/img/foto-b3-h15-mini.svg",
                    "viewbox": "0 0 176 112",
                    "detecciones": [{"x": 60, "y": 18, "w": 88, "h": 80, "nivel": "warn", "etiqueta": "Posible hongo"}],
                },
            },
        ],
        "metricas": {"dano_foliar": 15, "estres": "Bajo", "ndvi": 0.71, "ndre": 0.34, "imagenes": 18},
        # Foto más grande que la miniatura de Inicio, usada en el panel de la zona.
        "foto": {
            "fondo": "interfaz/img/foto-b3-h15.svg",
            "viewbox": "0 0 312 168",
            "hilera": 15,
            "detecciones": [{"x": 102, "y": 60, "w": 96, "h": 80, "nivel": "warn", "etiqueta": "Posible hongo"}],
        },
    },
    {
        "codigo": "B-4",
        "alertas": [],
        "metricas": {"dano_foliar": 3, "estres": "Bajo", "ndvi": 0.78, "ndre": 0.37, "imagenes": 18},
        "foto": {**FOTO_SANA, "hilera": 22, "detecciones": []},
    },
]

# Inicio
ULTIMOS_ANALISIS = ["A-4", "B-4", "A-3", "B-3", "A-2"]
ESTADO_ULTIMOS_ANALISIS = {"texto": "Completado", "tono": "ok"}
COMPARACION_VUELO_ANTERIOR = "Desde el vuelo del 05 oct: 1 hilera empeoró, 1 es nueva y 2 volvieron a normal."
MALLA = {"fecha": date(2026, 10, 5), "fotos": 36, "estado": "por_revisar"}

# Cargas (las que se suben desde la pantalla se guardan en la base de datos)
CARGAS_DEMO = [
    {"fecha_vuelo": date(2026, 10, 12), "tipo": "interior", "ubicacion": "Todas las zonas", "imagenes": 142, "cargado_el": datetime(2026, 10, 12, 16, 40), "estado": "analizado"},
    {"fecha_vuelo": date(2026, 10, 5), "tipo": "exterior", "ubicacion": "Malla completa", "imagenes": 36, "cargado_el": datetime(2026, 10, 5, 18, 15), "estado": "por_revisar"},
    {"fecha_vuelo": date(2026, 10, 5), "tipo": "interior", "ubicacion": "Todas las zonas", "imagenes": 138, "cargado_el": datetime(2026, 10, 5, 17, 50), "estado": "analizado"},
    {"fecha_vuelo": date(2026, 9, 28), "tipo": "exterior", "ubicacion": "Malla completa", "imagenes": 34, "cargado_el": datetime(2026, 9, 28, 18, 5), "estado": "revisado"},
    {"fecha_vuelo": date(2026, 9, 28), "tipo": "interior", "ubicacion": "Todas las zonas", "imagenes": 140, "cargado_el": datetime(2026, 9, 28, 17, 30), "estado": "analizado"},
]
CARGAS_DEMO_TOTAL = 20

# Reportes
HISTORIAL_ANOMALIAS = [
    {"fecha": date(2026, 8, 10), "observacion": 1, "accion": 0},
    {"fecha": date(2026, 8, 17), "observacion": 1, "accion": 0},
    {"fecha": date(2026, 8, 24), "observacion": 2, "accion": 0},
    {"fecha": date(2026, 8, 31), "observacion": 2, "accion": 1},
    {"fecha": date(2026, 9, 7), "observacion": 3, "accion": 1},
    {"fecha": date(2026, 9, 14), "observacion": 5, "accion": 2},
    {"fecha": date(2026, 9, 21), "observacion": 4, "accion": 2},
    {"fecha": date(2026, 9, 28), "observacion": 4, "accion": 1},
    {"fecha": date(2026, 10, 5), "observacion": 3, "accion": 1},
    {"fecha": date(2026, 10, 12), "observacion": 2, "accion": 1},
]

DETALLE_HILERAS = [
    {"fecha": date(2026, 10, 12), "zona": "A-4", "hilera": 21, "imagenes": 18, "anomalias": 4, "nivel": "danger"},
    {"fecha": date(2026, 10, 12), "zona": "B-3", "hilera": 15, "imagenes": 18, "anomalias": 2, "nivel": "warn"},
    {"fecha": date(2026, 10, 12), "zona": "A-2", "hilera": 9, "imagenes": 17, "anomalias": 1, "nivel": "warn"},
    {"fecha": date(2026, 10, 12), "zona": "B-1", "hilera": 4, "imagenes": 18, "anomalias": 0, "nivel": "ok"},
    {"fecha": date(2026, 10, 5), "zona": "B-2", "hilera": 10, "imagenes": 18, "anomalias": 3, "nivel": "danger"},
    {"fecha": date(2026, 10, 5), "zona": "A-4", "hilera": 21, "imagenes": 16, "anomalias": 2, "nivel": "warn"},
    {"fecha": date(2026, 10, 5), "zona": "B-3", "hilera": 15, "imagenes": 17, "anomalias": 1, "nivel": "warn"},
]
DETALLE_HILERAS_TOTAL = 96
