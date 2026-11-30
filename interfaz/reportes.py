"""Reportes de la pestaña Reportes: un registro de tipos, cada uno con sus filtros, sus datos y su plantilla.

La misma plantilla (interfaz/reportes/<slug>.html) se usa en pantalla y en el PDF, y los dos leen los filtros
de la misma consulta GET; así el PDF es siempre lo que se ve filtrado en pantalla.
"""

from dataclasses import dataclass
import statistics
from collections import Counter
from datetime import date, timedelta
from typing import Callable

from django import forms
from django.http import QueryDict
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as formato_fecha

from . import datos_demo, lenguaje, resultados
from . import revision_malla as rm
from procesamiento.config import cargar_umbrales

from .models import DanoMalla, Hilera, ResultadoHilera, Vuelo, Zona
from .resultados import GRAVEDAD

NIVELES = [("todos", "Todos"), ("danger", "Acción inmediata"), ("warn", "Observación"), ("ok", "Normal")]
NIVELES_REALES = ("danger", "warn", "ok")


@dataclass(frozen=True)
class TipoReporte:
    slug: str
    titulo: str          # el del encabezado del reporte y del PDF
    corto: str           # el de la opción para elegirlo, dicho como lo que se quiere saber
    descripcion: str     # una línea bajo la opción
    grupo: str           # "cultivo" o "malla"
    formulario: type
    datos: Callable
    visible: bool = True  # si aparece como opción en la pestaña Reportes (los ocultos se abren desde otras pestañas)

    @property
    def plantilla(self):
        return f"interfaz/reportes/{self.slug.replace('-', '_')}.html"

    @property
    def filtros(self):
        return f"interfaz/reportes/filtros/{self.slug.replace('-', '_')}.html"


class FiltrosReporte(forms.Form):
    """Base de los filtros: cada tipo dice de dónde salen sus opciones, si hay datos y sus valores por defecto."""

    def __init__(self, *args, opciones=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.opciones = opciones if opciones is not None else self.cargar_opciones()

    @classmethod
    def cargar_opciones(cls):
        return {}

    @staticmethod
    def hay_datos(opciones):
        return True

    @staticmethod
    def iniciales(opciones):
        return {}


def _opciones_fecha(fechas, texto="Vuelo del"):
    return [(f.isoformat(), f"{texto} {formato_fecha(f, 'd b Y')}") for f in fechas]


class FiltrosNivel(FiltrosReporte):
    """Niveles a incluir: "Todos" o ninguno marcado = los tres."""

    niveles = forms.MultipleChoiceField(label="Nivel", choices=NIVELES, required=False,
                                        widget=forms.CheckboxSelectMultiple)
    sin_clasificar = forms.BooleanField(label="Incluir hileras que no se pudieron analizar", required=False)

    def clean_niveles(self):
        elegidos = [n for n in self.cleaned_data["niveles"] if n in NIVELES_REALES]
        if "todos" in self.cleaned_data["niveles"] or not elegidos:
            return list(NIVELES_REALES)
        return elegidos


NIVELES_ANOMALIA = [("todos", "Todas"), ("danger", "Revisar hoy"), ("warn", "Revisar pronto")]
NIVELES_ANOMALIA_REALES = ("danger", "warn")


class FiltrosOperativoVuelo(FiltrosReporte):
    """Qué revisar hoy: solo las hileras con una anomalía (observación o acción inmediata)."""

    fecha = forms.ChoiceField(label="Vuelo", widget=forms.Select(attrs={"class": "form-select"}))
    niveles = forms.MultipleChoiceField(label="Mostrar", choices=NIVELES_ANOMALIA, required=False,
                                        widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fecha"].choices = _opciones_fecha(self.opciones["fechas"])

    @classmethod
    def cargar_opciones(cls):
        return {"fechas": resultados.fechas_jornadas()}

    @staticmethod
    def hay_datos(opciones):
        return bool(opciones["fechas"])

    @staticmethod
    def iniciales(opciones):
        fechas = opciones["fechas"]
        return {"fecha": fechas[0].isoformat() if fechas else "", "niveles": ["todos", *NIVELES_ANOMALIA_REALES]}

    def clean_fecha(self):
        return date.fromisoformat(self.cleaned_data["fecha"])

    def clean_niveles(self):
        elegidos = [n for n in self.cleaned_data["niveles"] if n in NIVELES_ANOMALIA_REALES]
        if "todos" in self.cleaned_data["niveles"] or not elegidos:
            return list(NIVELES_ANOMALIA_REALES)
        return elegidos


def texto_niveles(niveles, sin_clasificar):
    """Resumen de los filtros de nivel para el encabezado del reporte."""
    nombres = dict(NIVELES)
    texto = "Todos los niveles" if set(niveles) == set(NIVELES_REALES) else ", ".join(nombres[n] for n in niveles)
    return texto + (" · incluye las que no se pudieron analizar" if sin_clasificar else "")


PRIORIDADES_CULTIVO = [
    {"nivel": "danger", "titulo": "Revisar hoy", "texto": "Se ven claramente peor que el resto: vaya hoy a revisarlas."},
    {"nivel": "warn", "titulo": "Revisar pronto", "texto": "Muestran algo distinto: revíselas en la próxima ronda."},
]


def operativo_vuelo(filtros):
    """Hileras de una jornada con una anomalía, para revisar en terreno, de la más urgente a la menos.
    Las normales y las que no se pudieron analizar no se listan: no hay nada que revisar en ellas."""
    fecha, niveles = filtros["fecha"], filtros["niveles"]
    todos = resultados.resultados_de(fecha)
    conteo = {n: 0 for n in ("danger", "warn", "ok", "sin")}
    filas = []
    for r in todos:
        nivel = resultados.nivel(r)
        conteo[nivel] += 1
        if nivel not in niveles:
            continue
        filas.append({
            "zona": r.hilera.zona.nombre,
            "hilera": r.hilera.numero,
            "tramo": r.hilera.get_tramo_display().lower(),
            "nivel": nivel,
            "explicacion": lenguaje.explicar(r, nivel),
            "ndvi": r.ndvi,
            "ndre": r.ndre,
            "foto": resultados._foto(r),
        })
    filas.sort(key=lambda f: (-GRAVEDAD[f["nivel"]], f["zona"], f["hilera"]))
    nombres = dict(NIVELES_ANOMALIA)
    grupos_prioridad = [{**g, "filas": [f for f in filas if f["nivel"] == g["nivel"]]} for g in PRIORIDADES_CULTIVO]
    return {
        "subtitulo": f"Vuelo del {formato_fecha(fecha, 'd b Y')}",
        "filtro_texto": ("Revisar hoy y revisar pronto" if set(niveles) == set(NIVELES_ANOMALIA_REALES)
                         else nombres[niveles[0]]),
        "filas": filas,
        "grupos": [g for g in grupos_prioridad if g["filas"]],
        "total": len(todos),
        "analizadas": len(todos) - conteo["sin"],
        "anomalias": conteo["danger"] + conteo["warn"],
        "zonas": len({f["zona"] for f in filas}),
        "incluidas": len(filas),
        "conteo": conteo,
        "archivo": fecha.isoformat(),
    }


# 2) Tendencia del cultivo

PERIODOS = [("semana", "Última semana"), ("mes", "Último mes"), ("trimestre", "Últimos 3 meses"),
            ("personalizado", "Personalizado")]
DIAS_PERIODO = {"semana": 7, "mes": 30, "trimestre": 90}
TODAS = "todas"
RANKING_MAXIMO = 10


def _campo_fecha(etiqueta):
    return forms.DateField(label=etiqueta, required=False,
                           widget=forms.DateInput(attrs={"type": "date", "class": "ct-input"}, format="%Y-%m-%d"))


class FiltrosTendencia(FiltrosNivel):
    periodo = forms.ChoiceField(label="Período", choices=PERIODOS, widget=forms.Select(attrs={"class": "form-select"}))
    desde = _campo_fecha("Desde")
    hasta = _campo_fecha("Hasta")
    zona = forms.ChoiceField(label="Zona", widget=forms.Select(attrs={"class": "form-select ct-select-zona"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["zona"].choices = [(TODAS, "Todas las zonas"), *((z, f"Zona {z}") for z in self.opciones["zonas"])]
        self.fields["niveles"].label = "Nivel (tabla de detalle)"
        self.order_fields(["periodo", "desde", "hasta", "zona", "niveles", "sin_clasificar"])

    @classmethod
    def cargar_opciones(cls):
        return {"fechas": resultados.fechas_jornadas(), "zonas": list(Zona.objects.values_list("nombre", flat=True)),
                "hoy": timezone.localdate()}

    @staticmethod
    def hay_datos(opciones):
        return bool(opciones["fechas"])

    @staticmethod
    def iniciales(opciones):
        return {"periodo": "mes", "zona": TODAS, "niveles": ["todos", *NIVELES_REALES], "sin_clasificar": False}

    def clean(self):
        datos = super().clean()
        periodo = datos.get("periodo")
        if periodo == "personalizado":
            desde, hasta = datos.get("desde"), datos.get("hasta")
            if not desde or not hasta:
                raise forms.ValidationError("Con un período personalizado indica las dos fechas, desde y hasta.")
            if desde > hasta:
                raise forms.ValidationError("La fecha «desde» es posterior a «hasta».")
        elif periodo in DIAS_PERIODO:
            hoy = self.opciones["hoy"]
            datos["desde"], datos["hasta"] = hoy - timedelta(days=DIAS_PERIODO[periodo] - 1), hoy
        return datos


def tendencia(filtros):
    """Evolución de las alertas del cultivo en un período: historial por vuelo, hileras recurrentes, tipo de
    problema y el detalle filtrado por nivel (los niveles solo afectan al detalle)."""
    desde, hasta, zona = filtros["desde"], filtros["hasta"], filtros["zona"]
    niveles, sin_clasificar = filtros["niveles"], filtros["sin_clasificar"]
    fechas = sorted(f for f in resultados.fechas_jornadas() if desde <= f <= hasta)

    historial, detalle, por_hilera = [], [], {}
    causas = Counter()
    for fecha in fechas:
        jornada = [r for r in resultados.resultados_de(fecha) if zona == TODAS or r.hilera.zona.nombre == zona]
        cuenta = Counter(resultados.nivel(r) for r in jornada)
        historial.append({"fecha": fecha, "accion": cuenta["danger"], "observacion": cuenta["warn"],
                          "normal": cuenta["ok"], "sin": cuenta["sin"],
                          "clasificada": any(n != "sin" for n in cuenta)})
        for r in jornada:
            nivel = resultados.nivel(r)
            if nivel in ("warn", "danger"):
                h = por_hilera.setdefault(r.hilera_id, {"zona": r.hilera.zona.nombre, "hilera": r.hilera.numero,
                                                        "veces": 0, "danger": 0, "warn": 0})
                h["veces"] += 1
                h[nivel] += 1
                h["ultima"], h["ultimo_nivel"] = fecha, nivel
                causas[r.tipo_alerta if r.tipo_alerta in lenguaje.PROBLEMA else "NINGUNA"] += 1
            if (nivel == "sin" and sin_clasificar) or (nivel != "sin" and nivel in niveles):
                detalle.append({
                    "fecha": fecha, "zona": r.hilera.zona.nombre, "hilera": r.hilera.numero, "nivel": nivel,
                    "explicacion": lenguaje.explicar(r, nivel), "ndvi": r.ndvi, "ndre": r.ndre,
                })
    detalle.sort(key=lambda f: (-f["fecha"].toordinal(), -GRAVEDAD[f["nivel"]], f["zona"], f["hilera"]))

    maximo = max((h["accion"] + h["observacion"] for h in historial), default=0)
    for h in historial:
        # Altura de cada tramo de la barra en % del alto del gráfico (CSS, sin JavaScript).
        h["alto_accion"] = round(100 * h["accion"] / maximo, 1) if maximo else 0
        h["alto_observacion"] = round(100 * h["observacion"] / maximo, 1) if maximo else 0
    ranking = sorted(por_hilera.values(), key=lambda h: (-h["veces"], -h["danger"], h["zona"], h["hilera"]))
    total_alertas = sum(causas.values())
    tipos = [{"texto": lenguaje.PROBLEMA[clave], "sin_causa": clave == "NINGUNA",
              "n": n, "pct": round(100 * n / total_alertas) if total_alertas else 0}
             for clave, n in sorted(causas.items(), key=lambda c: (c[0] == "NINGUNA", -c[1]))]
    diferenciadas = total_alertas - causas["NINGUNA"]
    zona_texto = "todas las zonas" if zona == TODAS else f"zona {zona}"
    return {
        "subtitulo": f"Del {formato_fecha(desde, 'd b Y')} al {formato_fecha(hasta, 'd b Y')}",
        "filtro_texto": f"{zona_texto.capitalize()} · detalle: {texto_niveles(niveles, sin_clasificar).lower()}",
        "zona_texto": zona_texto,
        "vuelos": len(fechas),
        "hileras_alerta": len(por_hilera),
        "alertas": total_alertas,
        "accion": sum(h["accion"] for h in historial),
        "observacion": sum(h["observacion"] for h in historial),
        "historial": historial,
        "escala": maximo,
        "hay_sin_clasificar": any(not h["clasificada"] for h in historial),
        "ranking": ranking[:RANKING_MAXIMO],
        "ranking_total": len(ranking),
        "tipos": tipos,
        "mas_frecuente": max((t for t in tipos if not t["sin_causa"]), key=lambda t: t["n"], default=None),
        "diferenciadas": diferenciadas,
        "detalle": detalle,
        "archivo": f"{desde.isoformat()}-a-{hasta.isoformat()}",
    }


# 3) Operativo de malla

GRAVEDADES = [("todos", "Todas"), (DanoMalla.Severidad.GRAVE, "Grave"), (DanoMalla.Severidad.MODERADA, "Moderada"),
              (DanoMalla.Severidad.LEVE, "Leve")]
GRAVEDADES_REALES = (DanoMalla.Severidad.GRAVE, DanoMalla.Severidad.MODERADA, DanoMalla.Severidad.LEVE)
PENDIENTES = "pendientes"
ESTADOS_MALLA = [("todas", "Confirmadas y por confirmar"), ("confirmadas", "Solo confirmadas")]


class FiltrosOperativoMalla(FiltrosReporte):
    alcance = forms.ChoiceField(label="Roturas de", widget=forms.Select(attrs={"class": "form-select"}))
    gravedad = forms.MultipleChoiceField(label="Gravedad", choices=GRAVEDADES, required=False,
                                         widget=forms.CheckboxSelectMultiple)
    estado = forms.ChoiceField(label="Incluir", choices=ESTADOS_MALLA, initial="todas", widget=forms.RadioSelect)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["alcance"].choices = [(PENDIENTES, "Todas las roturas sin reparar"),
                                          *_opciones_fecha(self.opciones["fechas"], "Vuelo exterior del")]

    @classmethod
    def cargar_opciones(cls):
        return {"fechas": rm.fechas()}

    @staticmethod
    def hay_datos(opciones):
        return bool(opciones["fechas"])

    @staticmethod
    def iniciales(opciones):
        fechas = opciones["fechas"]
        return {"alcance": PENDIENTES, "gravedad": ["todos", *GRAVEDADES_REALES], "estado": "todas"}

    def clean_alcance(self):
        alcance = self.cleaned_data["alcance"]
        return None if alcance == PENDIENTES else date.fromisoformat(alcance)

    def clean_gravedad(self):
        elegidas = [g for g in self.cleaned_data["gravedad"] if g in GRAVEDADES_REALES]
        if "todos" in self.cleaned_data["gravedad"] or not elegidas:
            return list(GRAVEDADES_REALES)
        return elegidas


def _ubicacion_sector(sector):
    """Código (TECHO-3, LATERAL-N) y su descripción; sin descripción, "Techo" o "Lateral"."""
    descripcion = sector.descripcion if sector.descripcion and sector.descripcion != sector.codigo else ""
    return {"tipo": sector.get_tipo_display(), "codigo": sector.codigo, "descripcion": descripcion}


PRIORIDADES_MALLA = [
    {"gravedad": "Grave", "tono": "danger", "titulo": "Roturas graves", "texto": "Repárelas primero: dejan pasar insectos."},
    {"gravedad": "Moderada", "tono": "warn", "titulo": "Roturas moderadas", "texto": "Repárelas esta semana, antes de que crezcan."},
    {"gravedad": "Leve", "tono": "leve", "titulo": "Roturas leves", "texto": "Repárelas cuando haya tiempo."},
]


def operativo_malla(filtros):
    """Roturas de la malla para reparar en terreno, de la más grave a la más leve.

    Solo lo que falta reparar: con un vuelo exterior, sus roturas aún no reparadas; con "pendientes", las de todos
    los vuelos exteriores. Las ya reparadas solo se cuentan.
    """
    fecha, gravedades = filtros["alcance"], filtros["gravedad"]
    estados = [DanoMalla.Estado.CONFIRMADO]
    if filtros["estado"] == "todas":
        estados.append(DanoMalla.Estado.PENDIENTE)
    danos = (DanoMalla.objects
             .filter(imagen__vuelo__tipo=Vuelo.Tipo.EXTERIOR, imagen__vuelo__estado=Vuelo.Estado.PROCESADO,
                     imagen__sector__isnull=False, estado__in=estados)
             .select_related("imagen__vuelo", "imagen__sector").prefetch_related("imagen__danos_malla"))
    if fecha is None:
        danos = danos.filter(reparado_en__isnull=True)
    else:
        danos = danos.filter(imagen__vuelo__fecha=fecha)
    todos = list(danos)
    reparadas = sum(d.reparado_en is not None for d in todos)
    filas = []
    for d in todos:
        # Qué reparar: lo ya reparado no se lista.
        if d.severidad not in gravedades or d.reparado_en is not None:
            continue
        foto = rm.foto(d.imagen)
        foto["danos"] = [x for x in foto["danos"] if x["id"] == d.pk]  # solo el recuadro de esta rotura
        filas.append({
            "id": d.pk, "fecha": d.imagen.vuelo.fecha, "sector": _ubicacion_sector(d.imagen.sector),
            "gravedad": d.get_severidad_display(), "tono": rm.TONO_SEVERIDAD.get(d.severidad, "warn"),
            "orden": rm.ORDEN_SEVERIDAD.get(d.severidad, 0),
            "confirmada": d.estado == DanoMalla.Estado.CONFIRMADO,
            "origen": "Detección automática" if d.origen == DanoMalla.Origen.AUTOMATICO else "Marcada a mano",
            "nota": d.nota, "reparado_en": d.reparado_en, "foto": foto,
        })
    filas.sort(key=lambda f: (f["reparado_en"] is not None, -f["orden"], f["sector"]["codigo"], f["fecha"], f["id"]))

    por_reparar = [f for f in filas if f["reparado_en"] is None]
    grupos_gravedad = [{**g, "filas": [f for f in por_reparar if f["gravedad"] == g["gravedad"]]}
                       for g in PRIORIDADES_MALLA]
    sectores = {}
    for f in por_reparar:
        fila = sectores.setdefault(f["sector"]["codigo"], {**f["sector"], "Grave": 0, "Moderada": 0, "Leve": 0,
                                                            "total": 0, "orden": 0})
        fila[f["gravedad"]] += 1
        fila["total"] += 1
        fila["orden"] = max(fila["orden"], f["orden"])
    nombres = dict(GRAVEDADES)
    texto = ("Todas las gravedades" if set(gravedades) == set(GRAVEDADES_REALES)
             else ", ".join(nombres[g] for g in gravedades))
    texto += " · " + dict(ESTADOS_MALLA)[filtros["estado"]].lower()
    return {
        "subtitulo": (f"Vuelo exterior del {formato_fecha(fecha, 'd b Y')}" if fecha
                      else "Roturas sin reparar de todos los vuelos exteriores"),
        "filtro_texto": texto,
        "acumulado": fecha is None,
        "filas": filas,
        "grupos": [g for g in grupos_gravedad if g["filas"]],
        "conteo": {g: sum(f["gravedad"] == g for f in por_reparar) for g in ("Grave", "Moderada", "Leve")},
        "por_reparar": len(por_reparar),
        "hay_roturas": len(todos) > reparadas,
        "reparadas": reparadas,
        "sin_confirmar": sum(not f["confirmada"] for f in por_reparar),
        "sectores": sorted(sectores.values(), key=lambda s: (-s["orden"], s["codigo"])),
        "total_sectores": len(rm.LATERALES) + len(rm.TECHOS),
        "archivo": fecha.isoformat() if fecha else "pendientes",
    }


# 5) Auditoría del estado de la malla

class FiltrosAuditoriaMalla(FiltrosReporte):
    fecha = forms.ChoiceField(label="Vuelo exterior", widget=forms.Select(attrs={"class": "form-select"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fecha"].choices = _opciones_fecha(self.opciones["fechas"], "Vuelo exterior del")

    @classmethod
    def cargar_opciones(cls):
        return {"fechas": rm.fechas()}

    @staticmethod
    def hay_datos(opciones):
        return bool(opciones["fechas"])

    @staticmethod
    def iniciales(opciones):
        return {"fecha": opciones["fechas"][0].isoformat() if opciones["fechas"] else ""}

    def clean_fecha(self):
        return date.fromisoformat(self.cleaned_data["fecha"])


def auditoria_malla(filtros):
    """Todos los sectores de la malla (techo y laterales) con su estado en un vuelo exterior: el respaldo de que se
    revisó todo, no una lista de pendientes."""
    fecha = filtros["fecha"]
    lista = rm.sectores(fecha)
    orden = {codigo: i for i, codigo in enumerate([rm.LATERALES["norte"], rm.LATERALES["oeste"], *rm.TECHOS,
                                                   rm.LATERALES["este"], rm.LATERALES["sur"]])}
    filas = []
    for s in sorted(lista, key=lambda s: (orden.get(s["codigo"], len(orden)), s["codigo"])):
        confirmados = [d for d in s["danos"] if d.estado == DanoMalla.Estado.CONFIRMADO]
        revisadas = [i.revisada_en for i in s["imagenes"] if i.revisada_en]
        filas.append({
            **_ubicacion_sector(s["obj"]), "estado": s["estado"], "fotos": len(s["imagenes"]),
            "roturas": {g: sum(d.get_severidad_display() == g for d in confirmados) for g in ("Grave", "Moderada", "Leve")},
            "confirmadas": len(confirmados), "pendientes": s["pendientes"],
            "reparadas": sum(d.reparado_en is not None for d in confirmados),
            "revisado_en": max(revisadas) if s["estado"]["clave"] == "sin_danos" and revisadas else None,
        })
    claves = Counter(s["estado"]["clave"] for s in lista)
    con_danos = claves["leve"] + claves["moderada"] + claves["grave"]
    desglose = " · ".join(f"{claves[clave]} {texto}{'s' if claves[clave] != 1 else ''}" for clave, texto in
                          (("grave", "grave"), ("moderada", "moderado"), ("leve", "leve")) if claves[clave])
    return {
        "subtitulo": f"Vuelo exterior del {formato_fecha(fecha, 'd b Y')}",
        "filtro_texto": "Todos los sectores · techo y laterales",
        "fecha": fecha,
        "sectores": lista,
        "esquema": rm.esquema(lista),
        "filas": filas,
        "total": len(lista),
        "revisados": claves["sin_danos"] + con_danos,
        "conteo": {"sin_danos": claves["sin_danos"], "con_danos": con_danos, "grave": claves["grave"],
                   "moderada": claves["moderada"], "leve": claves["leve"], "por_revisar": claves["por_revisar"],
                   "sin_fotos": claves["sin_fotos"]},
        "desglose": desglose,
        "completa": claves["por_revisar"] == 0 and claves["sin_fotos"] == 0,
        "demo": rm.es_demo(fecha),
        "archivo": fecha.isoformat(),
    }


# 4) Seguimiento post-intervención

MAX_HILERAS_SEGUIMIENTO = 6
VUELOS_POR_DEFECTO = 8
INDICES = tuple((clave, f"{lenguaje.INDICE[clave]['nombre']} ({lenguaje.INDICE[clave]['sigla']})")
                for clave in ("ndvi", "ndre"))
# Cómo se cuenta el cambio de cada índice en la nota: (subió, bajó, sin cambio).
FRASE_CAMBIO = {"ndvi": ("la planta tiene más vigor", "la planta tiene menos vigor", "el vigor de la planta no cambió"),
                "ndre": ("las hojas están más verdes", "las hojas están menos verdes",
                         "el verdor de las hojas no cambió")}
VEREDICTO = {"mejoro": ("Mejoró", "ok"), "mantiene": ("Se mantiene", "neutral"), "empeoro": ("Empeoró", "danger"),
             "sin_datos": ("Sin datos suficientes", "sin")}
# Geometría del gráfico (viewBox 0 0 640 250): un panel por índice, con su propio eje.
ANCHO, IZQ, DER = 640, 46, 14
PANELES = {"ndvi": (22, 102), "ndre": (138, 218)}
Y_FECHAS = 236


class FiltrosSeguimiento(FiltrosReporte):
    hileras = forms.MultipleChoiceField(label="Hileras", required=True)
    desde = forms.ChoiceField(label="Desde el vuelo", widget=forms.Select(attrs={"class": "form-select"}))
    hasta = forms.ChoiceField(label="Hasta el vuelo", widget=forms.Select(attrs={"class": "form-select"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["hileras"].choices = [(str(h["id"]), h["texto"]) for z in self.opciones["zonas"]
                                          for h in z["hileras"]]
        self.fields["hileras"].error_messages["required"] = "Elige al menos una hilera."
        fechas = _opciones_fecha(self.opciones["fechas"])
        self.fields["desde"].choices = fechas
        self.fields["hasta"].choices = fechas

    @classmethod
    def cargar_opciones(cls):
        con_datos = (ResultadoHilera.objects.filter(vuelo__tipo=Vuelo.Tipo.INTERIOR,
                                                    vuelo__estado=Vuelo.Estado.PROCESADO)
                     .values_list("hilera_id", flat=True).distinct())
        zonas = {}
        for h in Hilera.objects.filter(pk__in=con_datos).select_related("zona").order_by("zona__nombre", "numero"):
            zonas.setdefault(h.zona.nombre, []).append({"id": h.pk, "numero": h.numero,
                                                        "texto": f"Zona {h.zona.nombre} · Hilera {h.numero}"})
        return {"fechas": resultados.fechas_jornadas(),
                "zonas": [{"nombre": z, "hileras": hs} for z, hs in zonas.items()]}

    @staticmethod
    def hay_datos(opciones):
        return bool(opciones["fechas"] and opciones["zonas"])

    @staticmethod
    def iniciales(opciones):
        """Por defecto: las hileras en alerta del último vuelo (o la primera con datos) en los últimos vuelos."""
        fechas = opciones["fechas"]
        if not fechas:
            return {}
        orden = {h["id"]: i for i, h in enumerate(h for z in opciones["zonas"] for h in z["hileras"])}
        alerta = sorted((r for r in resultados.resultados_de(fechas[0])
                         if resultados.nivel(r) in ("warn", "danger") and r.hilera_id in orden),
                        key=lambda r: (-GRAVEDAD[resultados.nivel(r)], orden[r.hilera_id]))
        hileras = [r.hilera_id for r in alerta][:MAX_HILERAS_SEGUIMIENTO] or [min(orden, key=orden.get)]
        return {"hileras": [str(h) for h in hileras],
                "desde": fechas[min(len(fechas), VUELOS_POR_DEFECTO) - 1].isoformat(),
                "hasta": fechas[0].isoformat()}

    def clean_hileras(self):
        hileras = self.cleaned_data["hileras"]
        if len(hileras) > MAX_HILERAS_SEGUIMIENTO:
            raise forms.ValidationError(f"Elige como máximo {MAX_HILERAS_SEGUIMIENTO} hileras para que los "
                                        "gráficos se puedan leer.")
        return [int(h) for h in hileras]

    def clean(self):
        datos = super().clean()
        if datos.get("desde") and datos.get("hasta"):
            datos["desde"], datos["hasta"] = date.fromisoformat(datos["desde"]), date.fromisoformat(datos["hasta"])
            if datos["desde"] > datos["hasta"]:
                raise forms.ValidationError("El vuelo «desde» es posterior a «hasta».")
        return datos


def _decimal(valor, signo=False):
    if valor is None:
        return "—"
    if round(valor, 2) == 0:
        return "0,00"
    return (f"{valor:+.2f}" if signo else f"{valor:.2f}").replace(".", ",").replace("-", "−")


def _coord(valor):
    return f"{round(valor, 1):g}"


def _rango(valores):
    """Mínimo y máximo del eje, con margen y un alto mínimo para no exagerar cambios chicos."""
    bajo, alto = min(valores), max(valores)
    centro, alto_min = (bajo + alto) / 2, 0.08
    if alto - bajo < alto_min:
        bajo, alto = centro - alto_min / 2, centro + alto_min / 2
    margen = (alto - bajo) * 0.12
    return round(bajo - margen, 2), round(alto + margen, 2)


def _grafico(puntos):
    """Coordenadas del SVG: por índice, la línea de la hilera y la de la mediana de la jornada (cortadas donde
    falta el dato), sus marcas y el eje."""
    n = len(puntos)
    xs = [IZQ + (ANCHO - IZQ - DER) / 2] if n == 1 else [IZQ + i * (ANCHO - IZQ - DER) / (n - 1) for i in range(n)]
    paneles = []
    for clave, nombre in INDICES:
        arriba, abajo = PANELES[clave]
        valores = [v for p in puntos for v in (p[clave], p["mediana_" + clave]) if v is not None]
        if not valores:
            paneles.append({"nombre": nombre, "vacio": True, "arriba": arriba, "abajo": abajo,
                            "medio": (arriba + abajo) // 2})
            continue
        bajo, alto = _rango(valores)

        def y(v):
            return round(abajo - (v - bajo) / (alto - bajo) * (abajo - arriba), 1)

        def trazo(serie):
            partes, abierto = [], False
            for x, v in zip(xs, serie):
                if v is None:
                    abierto = False
                    continue
                partes.append(f"{'L' if abierto else 'M'}{round(x, 1)} {y(v)}")
                abierto = True
            return " ".join(partes)

        hilera = [p[clave] for p in puntos]
        mediana = [p["mediana_" + clave] for p in puntos]
        paneles.append({
            "nombre": nombre, "vacio": False, "arriba": arriba, "abajo": abajo, "medio": (arriba + abajo) // 2,
            "alto": _decimal(alto), "bajo": _decimal(bajo),
            "linea": trazo(hilera), "linea_mediana": trazo(mediana),
            # Coordenadas como texto: un float en la plantilla saldría con coma decimal (es-CL) y rompería el SVG.
            "marcas": [{"x": _coord(x), "y": _coord(y(v)), "titulo": f"{p['fecha']:%d/%m/%Y} · {nombre} {_decimal(v)} "
                        f"(normal ese día: {_decimal(p['mediana_' + clave])})", "nivel": p["nivel"]}
                       for x, v, p in zip(xs, hilera, puntos) if v is not None],
        })
    return {"paneles": paneles, "x_izq": IZQ, "x_der": ANCHO - DER, "y_fechas": Y_FECHAS,
            "fechas": [{"x": _coord(x), "texto": formato_fecha(p["fecha"], "d b"),
                        "ancla": "start" if n > 1 and i == 0 else "end" if n > 1 and i == n - 1 else "middle"}
                       for i, (x, p) in enumerate(zip(xs, puntos))]}


def _veredicto(puntos, umbral):
    """Compara el primer y el último vuelo con datos: cuánto cambió cada índice de la hilera respecto de la
    mediana de su jornada. Restar la mediana quita lo que cambió en toda la casa sombra (luz, calibración,
    etapa del cultivo), que es lo que hace comparables vuelos de días distintos."""
    cambios, frases = [], []
    for clave, nombre in INDICES:
        con_dato = [p for p in puntos if p[clave] is not None and p["mediana_" + clave] is not None]
        if len(con_dato) < 2:
            continue
        primero, ultimo = con_dato[0], con_dato[-1]
        antes = primero[clave] - primero["mediana_" + clave]
        despues = ultimo[clave] - ultimo["mediana_" + clave]
        cambio = despues - antes
        sube, baja, igual = FRASE_CAMBIO[clave]
        frases.append(sube if cambio >= umbral else baja if cambio <= -umbral else igual)
        cambios.append({"indice": nombre, "antes": _decimal(antes, True), "despues": _decimal(despues, True),
                        "cambio": cambio, "cambio_texto": _decimal(cambio, True),
                        "desde": primero["fecha"], "hasta": ultimo["fecha"]})
    if not cambios:
        clave = "sin_datos"
        nota = "Faltan al menos dos vuelos con fotos del dron de esta hilera para poder comparar."
    else:
        promedio = statistics.mean(c["cambio"] for c in cambios)
        clave = "mejoro" if promedio >= umbral else "empeoro" if promedio <= -umbral else "mantiene"
        desde, hasta = cambios[0]["desde"], cambios[0]["hasta"]
        iguales = [FRASE_CAMBIO[c][2] for c in ("ndvi", "ndre")]
        texto = ("ni el vigor de la planta ni el verdor de las hojas cambiaron" if frases == iguales
                 else " y ".join(frases))
        nota = (f"Entre el {formato_fecha(desde, 'j b')} y el {formato_fecha(hasta, 'j b')}, comparada con el resto "
                f"de la casa sombra, {texto}.")
        con_nivel = [p for p in puntos if p["volado"] and p["nivel"] != "sin"]
        if len(con_nivel) >= 2 and con_nivel[0]["nivel"] != con_nivel[-1]["nivel"]:
            nota += (f" Pasó de «{_texto_nivel(con_nivel[0]['nivel'])}» "
                     f"a «{_texto_nivel(con_nivel[-1]['nivel'])}».")
    texto, tono = VEREDICTO[clave]
    return {"clave": clave, "texto": texto, "tono": tono, "cambios": cambios, "nota": nota}


def _texto_nivel(nivel):
    return {"danger": "Acción inmediata", "warn": "Observación", "ok": "Normal"}.get(nivel, "Sin clasificar")


def seguimiento(filtros):
    """NDVI y NDRE de las hileras elegidas vuelo a vuelo, comparados con la mediana de cada jornada, y una nota
    automática de si mejoraron, se mantienen o empeoraron después de la intervención."""
    desde, hasta = filtros["desde"], filtros["hasta"]
    fechas = sorted(f for f in resultados.fechas_jornadas() if desde <= f <= hasta)
    umbral = cargar_umbrales().get("seguimiento", {}).get("cambio_minimo", 0.03)
    jornadas = {}
    for fecha in fechas:
        filas = resultados.resultados_de(fecha)
        medianas = {}
        for clave, _ in INDICES:
            valores = [getattr(r, clave) for r in filas if getattr(r, clave) is not None]
            medianas[clave] = statistics.median(valores) if valores else None
        jornadas[fecha] = ({r.hilera_id: r for r in filas}, medianas)

    hileras = {h.pk: h for h in Hilera.objects.filter(pk__in=filtros["hileras"]).select_related("zona")}
    tarjetas = []
    for pk in filtros["hileras"]:
        hilera = hileras.get(pk)
        if hilera is None:
            continue
        puntos = []
        for fecha in fechas:
            por_hilera, medianas = jornadas[fecha]
            r = por_hilera.get(pk)
            puntos.append({"fecha": fecha, "ndvi": r.ndvi if r else None, "ndre": r.ndre if r else None,
                           "mediana_ndvi": medianas["ndvi"], "mediana_ndre": medianas["ndre"],
                           "nivel": resultados.nivel(r) if r else "sin", "volado": r is not None,
                           "ndvi_texto": _decimal(r.ndvi if r else None),
                           "ndre_texto": _decimal(r.ndre if r else None)})
        tarjetas.append({"zona": hilera.zona.nombre, "hilera": hilera.numero, "puntos": puntos,
                         "grafico": _grafico(puntos) if puntos else None,
                         "veredicto": _veredicto(puntos, umbral)})
    nombres = ", ".join(f"{t['zona']} · H{t['hilera']}" for t in tarjetas)
    return {
        "subtitulo": f"Del {formato_fecha(desde, 'd b Y')} al {formato_fecha(hasta, 'd b Y')}",
        "filtro_texto": f"{len(tarjetas)} hilera{'s' if len(tarjetas) != 1 else ''}: {nombres}",
        "vuelos": len(fechas),
        "tarjetas": tarjetas,
        "umbral": _decimal(umbral),
        "conteo": Counter(t["veredicto"]["clave"] for t in tarjetas),
        "archivo": f"{desde.isoformat()}-a-{hasta.isoformat()}",
    }


REPORTES = {t.slug: t for t in [
    TipoReporte("operativo-vuelo", "Qué revisar hoy en el cultivo", "Qué revisar hoy",
                "Las hileras del cultivo con algún problema, para ir a revisarlas.", "cultivo",
                FiltrosOperativoVuelo, operativo_vuelo),
    TipoReporte("operativo-malla", "Qué reparar en la malla", "Qué reparar en la malla",
                "Las roturas de la malla que falta reparar, de la más grave a la más leve.", "malla",
                FiltrosOperativoMalla, operativo_malla),
    # Ocultos en la pestaña Reportes: el seguimiento se abre con "Comparar con vuelo anterior" en Zonas.
    TipoReporte("tendencia", "Reporte de tendencia del cultivo", "Cómo ha ido el cultivo",
                "Si los problemas suben o bajan en las últimas semanas.", "cultivo",
                FiltrosTendencia, tendencia, visible=False),
    TipoReporte("seguimiento", "Comparación con el vuelo anterior", "Si mejoró una hilera",
                "Compara una hilera antes y después, por ejemplo de un tratamiento.", "cultivo",
                FiltrosSeguimiento, seguimiento, visible=False),
    TipoReporte("auditoria-malla", "Auditoría del estado de la malla", "Estado de toda la malla",
                "Cada sector de la malla, para dejar constancia de la revisión.", "malla",
                FiltrosAuditoriaMalla, auditoria_malla, visible=False),
]}


def grupos():
    """Los botones de los reportes detallados, en dos grupos: cultivo y malla."""
    def opcion(t):
        return {"slug": t.slug, "corto": t.corto, "descripcion": t.descripcion,
                "url": reverse("interfaz:reporte", args=[t.slug])}

    return [{"clave": clave, "nombre": nombre,
             "opciones": [opcion(t) for t in REPORTES.values() if t.grupo == clave and t.visible]}
            for clave, nombre in (("cultivo", "Cultivo"), ("malla", "Malla antiáfido"))]



URGENTES_RESUMEN = 3


def _dona(partes):
    """Segmentos de un gráfico de dona en SVG (circunferencia 100: el largo de cada trazo es su porcentaje).
    partes: [(clave, texto, cantidad)]. Deja un pequeño espacio entre segmentos."""
    total = sum(n for _, _, n in partes)
    segmentos, acumulado = [], 0.0
    for clave, texto, n in partes:
        pct = 100 * n / total if total else 0
        largo = max(pct - (0.8 if pct < 100 else 0), 0)
        segmentos.append({"clave": clave, "texto": texto, "n": n, "pct": round(pct),
                          "trazo": f"{largo:.2f} {100 - largo:.2f}", "inicio": f"{25 - acumulado:.2f}"})
        acumulado += pct
    return {"total": total, "segmentos": segmentos}


def _barra(partes):
    """Una barra apilada horizontal: ancho de cada parte en %."""
    total = sum(n for _, _, n in partes)
    return [{"clave": c, "texto": t, "n": n, "ancho": f"{100 * n / total:.2f}" if total else "0"}
            for c, t, n in partes if n]


def _resumen_cultivo():
    """El último vuelo interior: estado de las hileras (dona), problema más común y lo más urgente."""
    fechas = resultados.fechas_jornadas()
    if not fechas:
        return None
    fecha = fechas[0]
    filas = resultados.resultados_de(fecha)
    conteo = Counter(resultados.nivel(r) for r in filas)
    problemas = conteo["danger"] + conteo["warn"]
    urgentes = sorted((r for r in filas if resultados.nivel(r) in ("danger", "warn")),
                      key=lambda r: (-GRAVEDAD[resultados.nivel(r)], r.hilera.zona.nombre, r.hilera.numero))
    diferencia = anterior = None
    if len(fechas) > 1:
        anterior = fechas[1]
        diferencia = problemas - sum(resultados.nivel(r) in ("danger", "warn")
                                     for r in resultados.resultados_de(anterior))
    causas = Counter(r.tipo_alerta for r in urgentes)
    return {
        "fecha": fecha, "conteo": conteo, "problemas": problemas, "total": len(filas),
        "diferencia": diferencia, "diferencia_abs": abs(diferencia or 0), "anterior": anterior,
        "dona": _dona([("danger", "Revisar hoy", conteo["danger"]), ("warn", "Revisar pronto", conteo["warn"]),
                       ("ok", "Normales", conteo["ok"]), ("sin", "Sin analizar", conteo["sin"])]),
        "tipos": _barra([("deficiencia", lenguaje.PROBLEMA["DEFICIENCIA"], causas["DEFICIENCIA"]),
                         ("enfermedad", lenguaje.PROBLEMA["ENFERMEDAD"], causas["ENFERMEDAD"]),
                         ("ninguna", lenguaje.PROBLEMA["NINGUNA"],
                          len(urgentes) - causas["DEFICIENCIA"] - causas["ENFERMEDAD"])]),
        "urgentes": [{"zona": r.hilera.zona.nombre, "hilera": r.hilera.numero, "nivel": resultados.nivel(r),
                      "etiqueta": "Revisar hoy" if resultados.nivel(r) == "danger" else "Revisar pronto",
                      "frase": lenguaje.observaciones(r)[0]} for r in urgentes[:URGENTES_RESUMEN]],
        "mas_urgentes": max(len(urgentes) - URGENTES_RESUMEN, 0),
    }


def _resumen_malla():
    """El último vuelo exterior (estado de los sectores) y las roturas que faltan por reparar de todos los vuelos
    (por sector y gravedad)."""
    fechas = rm.fechas()
    if not fechas:
        return None
    auditoria = auditoria_malla({"fecha": fechas[0]})
    pendientes = operativo_malla({"alcance": None, "gravedad": list(GRAVEDADES_REALES), "estado": "todas"})
    c = auditoria["conteo"]
    sectores = pendientes["sectores"]
    maximo = max((x["total"] for x in sectores), default=0)
    return {
        "fecha": fechas[0], "auditoria": auditoria, "por_reparar": pendientes["por_reparar"],
        "conteo_reparar": pendientes["conteo"],
        "dona": _dona([("danger", "Con daños", c["con_danos"]), ("ok", "Sin daños", c["sin_danos"]),
                       ("revisar", "Por revisar", c["por_revisar"]), ("sin", "Sin fotos", c["sin_fotos"])]),
        "gravedad": _barra([("danger", "Grave", pendientes["conteo"]["Grave"]),
                            ("warn", "Moderada", pendientes["conteo"]["Moderada"]),
                            ("leve", "Leve", pendientes["conteo"]["Leve"])]),
        # Roturas por reparar de cada sector, del más grave al más leve; el ancho es relativo al sector con más.
        "sectores": [{"codigo": x["codigo"], "descripcion": x["descripcion"] or x["tipo"], "total": x["total"],
                      "ancho": f"{100 * x['total'] / maximo:.2f}",
                      "partes": _barra([("danger", "Grave", x["Grave"]), ("warn", "Moderada", x["Moderada"]),
                                        ("leve", "Leve", x["Leve"])])}
                     for x in sectores],
    }


def resumen():
    """Lo primero que se ve en la pestaña Reportes: cómo está el cultivo y cómo está la malla."""
    return {"cultivo": _resumen_cultivo(), "malla": _resumen_malla()}


def contexto(tipo, consulta):
    """Filtros validados, datos y textos del reporte. `consulta` es request.GET o un dict (vacía = filtros por
    defecto)."""
    if not isinstance(consulta, QueryDict):
        normal = QueryDict(mutable=True)
        for clave, valor in consulta.items():
            normal.setlist(clave, valor if isinstance(valor, (list, tuple)) else [valor])
        consulta = normal
    opciones = tipo.formulario.cargar_opciones()
    hay_datos = tipo.formulario.hay_datos(opciones)
    # Sin ningún filtro en la consulta (primera visita): los valores por defecto del tipo.
    enviado = any(campo in consulta for campo in tipo.formulario.base_fields)
    form = tipo.formulario(consulta if enviado else tipo.formulario.iniciales(opciones), opciones=opciones)
    reporte = tipo.datos(form.cleaned_data) if hay_datos and form.is_valid() else None
    return {
        "tipo": tipo,
        "grupos": grupos(),
        "form": form,
        "hay_datos": hay_datos,
        "reporte": reporte,
        "generado": timezone.localtime(),
        "casa_sombra": datos_demo.CASA_SOMBRA,
        "consulta": consulta.urlencode() if enviado else "",
        "url_malla": reverse("interfaz:malla"),
    }


def nombre_pdf(tipo, ctx):
    """reporte-operativo-vuelo-2026-10-12.pdf"""
    archivo = (ctx["reporte"] or {}).get("archivo")
    return f"reporte-{tipo.slug}" + (f"-{archivo}" if archivo else "") + ".pdf"
