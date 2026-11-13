"""Datos de las pantallas a partir de los ResultadoHilera de la última jornada procesada.

Devuelve las mismas estructuras que datos_demo.py, para que las plantillas no cambien.
Si todavía no hay ningún vuelo interior procesado, `jornada()` devuelve None y las vistas
siguen usando datos_demo.py.

Niveles: VERDE -> "ok", AMARILLO -> "warn", ROJO -> "danger"; sin clasificar -> "sin".
"""

import statistics

from django.conf import settings
from django.db.models import Count

from .models import Hilera, Imagen, ResultadoHilera, Vuelo, Zona

NIVEL = {ResultadoHilera.Nivel.VERDE: "ok", ResultadoHilera.Nivel.AMARILLO: "warn", ResultadoHilera.Nivel.ROJO: "danger"}
GRAVEDAD = {"sin": -1, "ok": 0, "warn": 1, "danger": 2}
ANCHO_FOTO, ALTO_FOTO = 312, 234
CAUSA = {
    ResultadoHilera.TipoAlerta.ENFERMEDAD: "Posible enfermedad",
    ResultadoHilera.TipoAlerta.DEFICIENCIA: "Posible deficiencia nutricional",
    ResultadoHilera.TipoAlerta.NINGUNA: "Ninguna",
}


def nivel(resultado):
    return NIVEL.get(resultado.nivel, "sin")


def _procesados():
    return Vuelo.objects.filter(tipo=Vuelo.Tipo.INTERIOR, estado=Vuelo.Estado.PROCESADO, resultados__isnull=False)


def fechas_jornadas():
    return list(_procesados().order_by("-fecha").values_list("fecha", flat=True).distinct())


def resultados_de(fecha):
    """Un resultado por hilera (el del vuelo procesado más reciente de esa fecha)."""
    filas = (ResultadoHilera.objects
             .filter(vuelo__fecha=fecha, vuelo__tipo=Vuelo.Tipo.INTERIOR, vuelo__estado=Vuelo.Estado.PROCESADO)
             .select_related("hilera__zona", "imagen_ref", "vuelo")
             .order_by("hilera_id", "-vuelo__procesado_en", "-vuelo_id"))
    por_hilera = {}
    for r in filas:
        por_hilera.setdefault(r.hilera_id, r)
    return list(por_hilera.values())


def _foto(resultado):
    imagen = resultado.imagen_ref
    foto = {"viewbox": f"0 0 {ANCHO_FOTO} {ALTO_FOTO}", "hilera": resultado.hilera.numero, "detecciones": []}
    if imagen and imagen.ruta_miniatura:
        foto["url"] = settings.MEDIA_URL + imagen.ruta_miniatura
    for region in resultado.motivo.get("regiones", []):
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
    n = len(motivo.get("regiones", []))
    if n:
        partes.append(f"{n} anomalía{'s' if n != 1 else ''} detectada{'s' if n != 1 else ''}")
    causa = CAUSA.get(resultado.tipo_alerta, "")
    if causa and causa != "Ninguna":
        partes.append(f"{causa} (por revisar)")
    return " · ".join(partes) or "Sin reglas activadas"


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
    filas = (Imagen.objects.filter(vuelo__fecha=fecha, vuelo__tipo=Vuelo.Tipo.INTERIOR,
                                   vuelo__estado=Vuelo.Estado.PROCESADO, banda=Imagen.Banda.R)
             .values("zona__nombre").annotate(n=Count("id")))
    return {f["zona__nombre"]: f["n"] for f in filas}


def jornada():
    """Datos de la última jornada procesada, o None si no hay ninguna."""
    fechas = fechas_jornadas()
    if not fechas:
        return None
    fecha = fechas[0]
    actuales = resultados_de(fecha)
    previos = {r.hilera_id: r for r in resultados_de(fechas[1])} if len(fechas) > 1 else {}
    disparos = _disparos_por_zona(fecha)

    zonas = []
    for zona in Zona.objects.all():
        propios = sorted((r for r in actuales if r.hilera.zona_id == zona.pk), key=lambda r: r.hilera.numero)
        alertas = [{
            "hilera": r.hilera.numero, "nivel": nivel(r), "detecciones": len(r.motivo.get("regiones", [])),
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
        entrada = {
            "codigo": zona.nombre,
            "real": True,
            "alertas": alertas,
            "niveles": {r.hilera.numero: nivel(r) for r in propios},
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
                "motivo": _resumen(peor) if peor.nivel else peor.motivo.get("resumen", "Sin clasificar"),
                "calibracion": peor.get_calibracion_display().lower(),
                "causa": CAUSA.get(peor.tipo_alerta, "Sin clasificar"),
                "advertencias": peor.motivo.get("advertencias", []),
            }
        else:
            entrada["foto"] = {"viewbox": f"0 0 {ANCHO_FOTO} {ALTO_FOTO}", "detecciones": []}
        zonas.append(entrada)

    return {
        "fecha": fecha,
        "anterior": fechas[1] if len(fechas) > 1 else None,
        "zonas": zonas,
        "comparacion": _comparacion(actuales, previos, fechas),
        "ultimos": [z["codigo"] for z in zonas if z["niveles"]][:5],
        "malla": _malla(),
        "historial": _historial(fechas),
        "detalle": _detalle(fechas),
        "detalle_total": ResultadoHilera.objects.filter(vuelo__in=_procesados()).count(),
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
    return {"fecha": vuelo.fecha, "fotos": vuelo.n_disparos, "estado": vuelo.estado}


def _historial(fechas):
    historial = []
    for fecha in sorted(fechas)[-10:]:
        resultados = resultados_de(fecha)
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
                          "imagenes": r.n_disparos, "anomalias": len(r.motivo.get("regiones", [])), "nivel": nivel(r)})
            if len(filas) == 7:
                return filas
    return filas


def hileras_totales():
    return Hilera.objects.values("numero").distinct().count()
