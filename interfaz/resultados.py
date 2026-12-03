"""Datos de las pantallas a partir de los ResultadoHilera de una jornada procesada (por defecto, la última).

Devuelve las mismas estructuras que datos_demo.py, para que las plantillas no cambien.
Si todavía no hay ningún vuelo interior procesado, `jornada()` devuelve None y las vistas
siguen usando datos_demo.py.

Niveles: VERDE -> "ok", AMARILLO -> "warn", ROJO -> "danger"; sin clasificar -> "sin".
"""

import re
import statistics
from collections import defaultdict

from django.conf import settings
from django.db.models import Count, Q
from django.urls import reverse

from procesamiento.clasificacion import z_robusto
from procesamiento.config import cargar_umbrales
from procesamiento.texto import decimal

from . import lenguaje
from .models import Hilera, Imagen, ResultadoHilera, Vuelo, Zona

NIVEL = {ResultadoHilera.Nivel.VERDE: "ok", ResultadoHilera.Nivel.AMARILLO: "warn", ResultadoHilera.Nivel.ROJO: "danger"}
GRAVEDAD = {"sin": -1, "ok": 0, "warn": 1, "danger": 2}
ANCHO_FOTO, ALTO_FOTO = 312, 234
CAUSA = {
    ResultadoHilera.TipoAlerta.ENFERMEDAD: "Posible enfermedad",
    ResultadoHilera.TipoAlerta.DEFICIENCIA: "Posible deficiencia nutricional",
    ResultadoHilera.TipoAlerta.NINGUNA: "Ninguna",
}


# Reglas de la clasificación (procesamiento/clasificacion.py) que evalúan cada índice de la ficha de una hilera.
REGLAS_INDICE = {
    "dano_foliar": ("daño foliar %",),
    "ndre": ("z robusto NDRE", "suficiencia NDRE", "cambio NDRE neto de tendencia"),
}


def nivel(resultado):
    return NIVEL.get(resultado.nivel, "sin")


def tono_ndvi(resultado, del_dia):
    """Color del NDVI en la ficha: el NDVI no tiene regla en la clasificación, así que se compara igual que el NDRE,
    con las demás hileras clasificadas de la jornada (z robusto, umbrales [z_ndvi]): "danger" si es muy bajo, "warn"
    si es bajo y "ok" si es normal. Sin hileras suficientes para comparar, o sin NDVI, queda sin color. No cambia
    el nivel de la hilera."""
    if resultado.ndvi is None or resultado.nivel is None:
        return None
    umbrales = cargar_umbrales()
    valores = [r.ndvi for r in del_dia if r.ndvi is not None and r.nivel is not None]
    if len(valores) < int(umbrales["referencia"]["min_hileras_validas"]):
        return None
    cortes = umbrales["z_ndvi"]
    _, mediana, mad = z_robusto(valores, cortes)
    z = float(cortes["constante"]) * (resultado.ndvi - mediana) / mad
    if z <= float(cortes["accion"]):
        return "danger"
    if z <= float(cortes["observacion"]):
        return "warn"
    return "ok"


def tonos_indices(resultado):
    """Color de cada índice de la ficha según las reglas que lo evaluaron ese día: "ok" si ninguna se activó y
    "warn" o "danger" según la más grave. No hay umbrales absolutos (se compara con las demás hileras del día), así
    que un índice sin regla queda sin color (el NDVI se colorea aparte, con tono_ndvi)."""
    reglas = (resultado.motivo or {}).get("reglas", [])
    tonos = {}
    for indice, nombres in REGLAS_INDICE.items():
        niveles = [NIVEL.get(r.get("nivel"), "ok") for r in reglas if r.get("regla") in nombres]
        if niveles:
            tonos[indice] = max(niveles, key=GRAVEDAD.get)
    return tonos


def _procesados():
    return Vuelo.objects.filter(tipo=Vuelo.Tipo.INTERIOR, estado=Vuelo.Estado.PROCESADO, resultados__isnull=False)


def fechas_jornadas():
    return list(_procesados().order_by("-fecha").values_list("fecha", flat=True).distinct())


def resultados_de(fecha):
    """Un resultado por hilera: el del vuelo procesado más reciente de esa fecha, prefiriendo los
    vuelos del dron a los de fotos comunes (que no tienen índices)."""
    filas = (ResultadoHilera.objects
             .filter(vuelo__fecha=fecha, vuelo__tipo=Vuelo.Tipo.INTERIOR, vuelo__estado=Vuelo.Estado.PROCESADO)
             .select_related("hilera__zona", "imagen_ref", "vuelo")
             .order_by("hilera_id", "-vuelo__es_captura_dron", "-vuelo__procesado_en", "-vuelo_id"))
    por_hilera = {}
    for r in filas:
        por_hilera.setdefault(r.hilera_id, r)
    return list(por_hilera.values())


def _foto(resultado):
    imagen = resultado.imagen_ref
    foto = {"viewbox": f"0 0 {ANCHO_FOTO} {ALTO_FOTO}", "hilera": resultado.hilera.numero, "detecciones": []}
    if imagen and imagen.ruta_miniatura:
        foto["url"] = settings.MEDIA_URL + imagen.ruta_miniatura
        foto["original"] = reverse("interfaz:imagen_original", args=[imagen.pk])
    for region in lenguaje.manchas_visibles(resultado):
        foto["detecciones"].append({
            "x": round(region["x"] * ANCHO_FOTO, 1), "y": round(region["y"] * ALTO_FOTO, 1),
            "w": max(round(region["w"] * ANCHO_FOTO, 1), 4), "h": max(round(region["h"] * ALTO_FOTO, 1), 4),
            "nivel": nivel(resultado) if nivel(resultado) in ("warn", "danger") else "warn",
            "etiqueta": region.get("etiqueta", "Anomalía detectada"),
        })
    return foto


def _resumen(resultado):
    motivo = resultado.motivo
    if resultado.nivel is None:
        return motivo.get("resumen", "Sin clasificar")
    activadas = motivo.get("activadas", [])
    partes = []
    if any("NDRE" in a for a in activadas):
        partes.append("NDRE bajo")
    if any("GNDVI" in a for a in activadas):
        partes.append("GNDVI bajo")
    n = len(lenguaje.manchas_visibles(resultado))
    if n:
        partes.append(f"{n} anomalía{'s' if n != 1 else ''} detectada{'s' if n != 1 else ''}")
    causa = CAUSA.get(resultado.tipo_alerta, "")
    if causa and causa != "Ninguna":
        partes.append(f"{causa} (por revisar)")
    if motivo.get("oidio"):
        partes.append(f"manchas blancas en {decimal(motivo['oidio_pct'], 1)} % del dosel (posible oídio)")
    if motivo.get("referencia_limitada"):
        partes.append("solo daño foliar: menos de 6 hileras ese día para comparar el verdor")
    return " · ".join(partes) or "Sin reglas activadas"


# Motivos de exclusión que escribe procesamiento.alineacion.registrar, uno por banda y disparo.
# Los vuelos procesados antes de usar procesamiento.texto escribieron el decimal con punto.
_ECC_BAJO = re.compile(r"(?P<banda>\w+): alineación no confiable \(ECC -?[\d.,]+ < (?P<umbral>[\d.,]+)\)")
_ECC_NO_CONVERGIO = re.compile(r"(?P<banda>\w+): la alineación ECC no convergió")
_ORDEN_BANDAS = ("G", "R", "RE", "NIR", "RGB")


def _enumerar(elementos):
    """["RE", "NIR"] -> "RE y NIR"; ["G", "RE", "NIR"] -> "G, RE y NIR"."""
    return elementos[0] if len(elementos) == 1 else f"{', '.join(elementos[:-1])} y {elementos[-1]}"


def _por_banda(disparos_por_banda):
    """{banda: {disparos}} -> [(n, [bandas])], agrupando las bandas con el mismo número de disparos."""
    grupos = defaultdict(list)
    orden = {b: i for i, b in enumerate(_ORDEN_BANDAS)}
    for banda in sorted(disparos_por_banda, key=lambda b: (orden.get(b, len(orden)), b)):
        grupos[len(disparos_por_banda[banda])].append(banda)
    return sorted(grupos.items(), key=lambda g: -g[0])


def motivo_sin_clasificar(resultado):
    """Motivo legible de una hilera sin clasificar, con la ECC agrupada por banda.

    Ej.: "No se clasificó: la alineación de RE y NIR quedó bajo el umbral (0,70) en 3 de 3 disparos."
    Si la hilera no se invalidó por sus disparos (p. ej. referencia insuficiente), devuelve el resumen.
    """
    motivo = resultado.motivo
    excluidos = motivo.get("disparos_excluidos") or []
    if motivo.get("valida") or not excluidos:
        return motivo.get("resumen", "Sin clasificar")
    total = len(excluidos) + (resultado.n_disparos or 0)
    unidad = "disparo" if total == 1 else "disparos"
    bajo, no_convergio, otros = defaultdict(set), defaultdict(set), defaultdict(set)
    umbral_banda = {}
    for excluido in excluidos:
        texto, disparo = excluido.get("motivo") or "sin datos", excluido.get("disparo")
        ecc = list(_ECC_BAJO.finditer(texto))
        sin_convergencia = list(_ECC_NO_CONVERGIO.finditer(texto))
        for m in ecc:
            bajo[m["banda"]].add(disparo)
            umbral_banda.setdefault(m["banda"], decimal(float(m["umbral"].replace(",", "."))))
        for m in sin_convergencia:
            no_convergio[m["banda"]].add(disparo)
        if not ecc and not sin_convergencia:
            otros[texto.removeprefix("no confiable · ")].add(disparo)
    # Con un solo umbral para todas las bandas, el guardado en el Vuelo manda (los vuelos anteriores a ese
    # campo usan el del texto). Con umbrales por banda (umbral_ecc_banda) se muestra el de cada una.
    umbral = getattr(resultado.vuelo, "umbral_ecc", None)
    if umbral is not None and len(set(umbral_banda.values())) <= 1:
        umbral_banda = {b: decimal(umbral) for b in umbral_banda}

    def umbral_texto(bandas):
        valores = {umbral_banda[b] for b in bandas}
        return valores.pop() if len(valores) == 1 else "; ".join(f"{b} {umbral_banda[b]}" for b in bandas)

    partes = []
    for i, (n, bandas) in enumerate(_por_banda(bajo)):
        if i == 0:
            partes.append(f"la alineación de {_enumerar(bandas)} quedó bajo el umbral ({umbral_texto(bandas)}) "
                          f"en {n} de {total} {unidad}")
        else:
            partes[-1] += f", y la de {_enumerar(bandas)} en {n} de {total} {unidad}"
    for n, bandas in _por_banda(no_convergio):
        partes.append(f"la alineación de {_enumerar(bandas)} no convergió en {n} de {total} {unidad}")
    for texto, disparos in sorted(otros.items(), key=lambda o: (-len(o[1]), o[0])):
        partes.append(f"{texto} en {len(disparos)} de {total} {unidad}")
    return "No se clasificó: " + "; ".join(partes) + "."


def _tendencia(resultado, previos):
    previo = previos.get(resultado.hilera_id)
    if previo is None:
        return "Sin vuelo anterior para comparar"
    antes, ahora = GRAVEDAD[nivel(previo)], GRAVEDAD[nivel(resultado)]
    fecha = previo.vuelo.fecha.strftime("%d/%m")
    if antes < 1 <= ahora:
        return "Nueva en este vuelo"
    if ahora > antes:
        return f"Empeoró desde el vuelo del {fecha}"
    if ahora == antes:
        return f"Sigue igual que en el vuelo del {fecha}"
    return f"Mejoró desde el vuelo del {fecha}"


def _disparos_por_zona(fecha):
    """Disparos confiables por zona. Cada disparo guarda sus métricas en una sola fila (RGB, o R sin RGB)."""
    filas = (Imagen.objects.filter(vuelo__fecha=fecha, vuelo__tipo=Vuelo.Tipo.INTERIOR,
                                   vuelo__estado=Vuelo.Estado.PROCESADO, metricas__confiable=True)
             .values("zona__nombre").annotate(n=Count("id")))
    return {f["zona__nombre"]: f["n"] for f in filas}


# Estado del último vuelo de una zona en "Últimos análisis": (texto, tono del badge).
ESTADO_ANALISIS = {
    Vuelo.Estado.PENDIENTE: ("En proceso", "neutral"), Vuelo.Estado.PROCESANDO: ("En proceso", "neutral"),
    Vuelo.Estado.PROCESADO: ("Analizado", "ok"), Vuelo.Estado.ERROR: ("Error", "danger"),
}


def _estado_zona(zona, fecha, clasificadas):
    """Estado del vuelo interior más reciente de la zona en la fecha, o None si no hay."""
    vuelo = (Vuelo.objects.filter(tipo=Vuelo.Tipo.INTERIOR, fecha=fecha)
             .filter(Q(carga__zona=zona) | Q(imagenes__zona=zona)).distinct()
             .order_by("-cargado_en", "-pk").first())
    if vuelo is None:
        return None
    texto, tono = ESTADO_ANALISIS[vuelo.estado]
    if vuelo.estado == Vuelo.Estado.PROCESADO and not clasificadas:
        texto, tono = "Analizado, sin clasificar", "warn"
    return {"texto": texto, "tono": tono}


def jornada(fecha=None):
    """Datos de la jornada procesada de `fecha` (la última si no se indica o no tiene vuelos), o None si no hay
    ninguna. La comparación es siempre contra la jornada inmediatamente anterior a la elegida."""
    fechas = fechas_jornadas()
    if not fechas:
        return None
    if fecha not in fechas:
        fecha = fechas[0]
    hasta_elegida = fechas[fechas.index(fecha):]  # la elegida y las anteriores, de la más reciente a la más antigua
    actuales = resultados_de(fecha)
    previos = {r.hilera_id: r for r in resultados_de(hasta_elegida[1])} if len(hasta_elegida) > 1 else {}
    zonas = _zonas(fecha, actuales, previos)
    return {
        "fecha": fecha,
        "fechas": vuelos_con_alertas(fechas),
        "anterior": hasta_elegida[1] if len(hasta_elegida) > 1 else None,
        "zonas": zonas,
        "comparacion": _comparacion(actuales, previos, hasta_elegida),
        "ultimos": [z["codigo"] for z in zonas if z["niveles"]][:5],
        "malla": _malla(),
        "historial": _historial(fechas),
        "detalle": _detalle(fechas),
        "detalle_total": ResultadoHilera.objects.filter(vuelo__in=_procesados()).count(),
    }


def vuelos_con_alertas(fechas):
    """Opciones del selector de vuelo: cada jornada procesada con sus hileras en alerta (None si no se clasificó
    ninguna hilera)."""
    opciones = []
    for fecha in fechas:
        niveles = [nivel(r) for r in resultados_de(fecha)]
        clasificada = any(n != "sin" for n in niveles)
        opciones.append({"fecha": fecha,
                         "alertas": sum(n in ("warn", "danger") for n in niveles) if clasificada else None})
    return opciones


def vacia():
    """Jornada sin resultados: la usan las pantallas con USAR_DATOS_DEMO = False y ningún vuelo procesado."""
    return {
        "fecha": None, "fechas": [], "anterior": None, "zonas": _zonas(None, [], {}),
        "comparacion": "Todavía no hay vuelos interiores procesados.", "ultimos": [], "malla": _malla(),
        "historial": [], "detalle": [], "detalle_total": 0,
    }


def _zonas(fecha, actuales, previos):
    disparos = _disparos_por_zona(fecha) if fecha else {}
    zonas = []
    for zona in Zona.objects.all():
        propios = sorted((r for r in actuales if r.hilera.zona_id == zona.pk), key=lambda r: r.hilera.numero)
        alertas = [{
            "hilera": r.hilera.numero, "nivel": nivel(r), "detecciones": len(lenguaje.manchas_visibles(r)),
            "resumen": _resumen(r), "ndvi": r.ndvi, "ndre": r.ndre, "tendencia": _tendencia(r, previos),
            "foto": _foto(r),
        } for r in propios if nivel(r) in ("warn", "danger")]
        alertas.sort(key=lambda a: GRAVEDAD[a["nivel"]], reverse=True)
        validos = [r for r in propios if r.ndvi is not None]
        peor = max(propios, key=lambda r: GRAVEDAD[nivel(r)], default=None)
        danos = [r.dano_foliar_pct for r in propios if r.dano_foliar_pct is not None]
        if not propios:
            estres = "Sin datos"
        elif any(nivel(r) == "danger" for r in propios):
            estres = "Alto"
        elif any(nivel(r) == "warn" for r in propios):
            estres = "Medio"
        elif all(nivel(r) == "sin" for r in propios):
            estres = "Sin clasificar"
        else:
            estres = "Bajo"
        clasificadas = any(nivel(r) != "sin" for r in propios)
        entrada = {
            "codigo": zona.nombre,
            "real": True,
            "alertas": alertas,
            "niveles": {r.hilera.numero: nivel(r) for r in propios},
            "estado": _estado_zona(zona, fecha, clasificadas) if fecha else None,
            "metricas": {
                "dano_foliar": round(statistics.mean(danos)) if danos else None,
                "estres": estres,
                "ndvi": statistics.median(r.ndvi for r in validos) if validos else None,
                "ndre": statistics.median(r.ndre for r in validos) if validos else None,
                "imagenes": disparos.get(zona.nombre, 0),
            },
        }
        if peor is not None:
            entrada["foto"] = _foto(peor)
            entrada["detalle"] = {
                "hilera": peor.hilera.numero,
                "nivel": nivel(peor),
                "frases": lenguaje.observaciones(peor),
                "causa_simple": lenguaje.causas(peor),
                "tendencia": _tendencia(peor, previos),
                "motivo": _resumen(peor) if peor.nivel else motivo_sin_clasificar(peor),
                "calibracion": peor.get_calibracion_display().lower(),
                "causa": CAUSA.get(peor.tipo_alerta, "Sin clasificar"),
                "advertencias": peor.motivo.get("advertencias", []),
            }
        else:
            entrada["foto"] = {"viewbox": f"0 0 {ANCHO_FOTO} {ALTO_FOTO}", "detecciones": []}
        zonas.append(entrada)
    return zonas


def detalle_hilera(fecha, codigo_zona, numero):
    """Lo que se vio en una hilera de la zona en la jornada de `fecha`, o None si no se fotografió."""
    del_dia = resultados_de(fecha)
    actual = next((r for r in del_dia if r.hilera.zona.nombre == codigo_zona and r.hilera.numero == numero), None)
    if actual is None:
        return None
    anteriores = [f for f in fechas_jornadas() if f < fecha]
    previos = {r.hilera_id: r for r in resultados_de(anteriores[0])} if anteriores else {}
    n = nivel(actual)
    previo = previos.get(actual.hilera_id)
    return {
        "numero": numero,
        "nivel": n,
        "foto": _foto(actual),
        "frases": lenguaje.observaciones(actual),
        "causa": lenguaje.causas(actual),
        "que_hacer": lenguaje.QUE_HACER[n],
        "tendencia": _tendencia(actual, previos),
        "metricas": {"dano_foliar": actual.dano_foliar_pct, "ndvi": actual.ndvi, "ndre": actual.ndre,
                     "imagenes": actual.n_disparos},
        "tonos": {**tonos_indices(actual), **({"ndvi": t} if (t := tono_ndvi(actual, del_dia)) else {})},
        "fecha_previa": previo.vuelo.fecha if previo else None,
        "motivo": _resumen(actual) if actual.nivel else motivo_sin_clasificar(actual),
        "calibracion": actual.get_calibracion_display().lower(),
        "advertencias": actual.motivo.get("advertencias", []),
    }


def _comparacion(actuales, previos, fechas):
    if not previos:
        return "Primera jornada procesada: no hay un vuelo anterior para comparar."
    empeoro = nueva = normal = 0
    for r in actuales:
        previo = previos.get(r.hilera_id)
        if previo is None:
            continue
        antes, ahora = GRAVEDAD[nivel(previo)], GRAVEDAD[nivel(r)]
        if antes < 1 <= ahora:
            nueva += 1
        elif ahora > antes >= 1:
            empeoro += 1
        elif antes >= 1 and ahora == 0:
            normal += 1
    plural = lambda n, s, p: f"{n} {s if n == 1 else p}"
    return (f"Desde el vuelo del {fechas[1]:%d/%m}: {plural(empeoro, 'hilera empeoró', 'hileras empeoraron')}, "
            f"{plural(nueva, 'es nueva', 'son nuevas')} y {plural(normal, 'volvió a normal', 'volvieron a normal')}.")


def _malla():
    vuelo = (Vuelo.objects.filter(tipo=Vuelo.Tipo.EXTERIOR).exclude(estado=Vuelo.Estado.ERROR)
             .order_by("-fecha", "-cargado_en").first())
    if vuelo is None:
        return None
    return {"fecha": vuelo.fecha, "fotos": vuelo.n_disparos, "estado": vuelo.estado,
            "es_captura_dron": vuelo.es_captura_dron}


def _historial(fechas):
    """Una barra por jornada. Una jornada sin ninguna hilera clasificada no tiene dato: no se dibuja como 0/0."""
    historial = []
    for fecha in sorted(fechas)[-10:]:
        resultados = resultados_de(fecha)
        if not any(nivel(r) != "sin" for r in resultados):
            continue
        historial.append({
            "fecha": fecha,
            "observacion": sum(nivel(r) == "warn" for r in resultados),
            "accion": sum(nivel(r) == "danger" for r in resultados),
        })
    return historial


def _detalle(fechas):
    filas = []
    for fecha in fechas:
        for r in sorted(resultados_de(fecha), key=lambda r: GRAVEDAD[nivel(r)], reverse=True):
            filas.append({"fecha": fecha, "zona": r.hilera.zona.nombre, "hilera": r.hilera.numero,
                          "imagenes": r.n_disparos, "anomalias": len(lenguaje.manchas_visibles(r)), "nivel": nivel(r)})
            if len(filas) == 7:
                return filas
    return filas


def hileras_totales():
    return Hilera.objects.values("numero").distinct().count()
