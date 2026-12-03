"""Revisión de la malla antiáfido: estado de cada sector en un vuelo exterior.

Cada Carga exterior crea un Vuelo por sector, así que para el operador un "vuelo exterior"
es una fecha: se juntan las imágenes RGB de todos los vuelos EXTERIOR PROCESADO de ese día
y se agrupan por `Imagen.sector`.

Estado de un sector (de mayor a menor prioridad):
- Sin fotografías: no tiene imágenes en la fecha.
- Con daños: tiene al menos un DanoMalla CONFIRMADO; vale su mayor severidad.
- Sin daños: todas sus imágenes tienen `revisada_en`.
- Por revisar: el resto.
Las detecciones PENDIENTES y DESCARTADAS no cuentan como daño.
"""

from django.conf import settings

from .models import DanoMalla, Imagen, SectorMalla, Vuelo

ORDEN_SEVERIDAD = {DanoMalla.Severidad.LEVE: 1, DanoMalla.Severidad.MODERADA: 2, DanoMalla.Severidad.GRAVE: 3}
TONO_SEVERIDAD = {DanoMalla.Severidad.LEVE: "warn", DanoMalla.Severidad.MODERADA: "warn", DanoMalla.Severidad.GRAVE: "danger"}

# clave: (texto, tono, clase CSS del sector, dos líneas para el esquema)
ESTADOS = {
    "sin_fotos": ("Sin fotografías", "neutral", "sin", ("Sin", "fotografías")),
    "por_revisar": ("Por revisar", "neutral", "revisar", ("Por", "revisar")),
    "sin_danos": ("Sin daños", "ok", "ok", ("Sin", "daños")),
    "leve": ("Con daños · leve", "warn", "warn", ("Daño", "leve")),
    "moderada": ("Con daños · moderado", "warn", "warn", ("Daño", "moderado")),
    "grave": ("Con daños · grave", "danger", "danger", ("Daño", "grave")),
}
# Orden para elegir el sector que se abre por defecto: el más urgente primero.
PRIORIDAD = ["grave", "moderada", "leve", "por_revisar", "sin_danos", "sin_fotos"]


def _estado(clave):
    texto, tono, clase, lineas = ESTADOS[clave]
    return {"clave": clave, "texto": texto, "tono": tono, "clase": clase, "lineas": lineas,
            "con_danos": clave in ("leve", "moderada", "grave")}


def estado_sector(imagenes, danos):
    """Estado del sector a partir de sus imágenes RGB y los DanoMalla de esas imágenes."""
    imagenes, danos = list(imagenes), list(danos)
    if not imagenes:
        return _estado("sin_fotos")
    confirmados = [d for d in danos if d.estado == DanoMalla.Estado.CONFIRMADO]
    if confirmados:
        peor = max(confirmados, key=lambda d: ORDEN_SEVERIDAD.get(d.severidad, 0))
        return _estado(peor.severidad.lower())
    if all(i.revisada_en for i in imagenes):
        return _estado("sin_danos")
    return _estado("por_revisar")


def _procesados():
    return Vuelo.objects.filter(tipo=Vuelo.Tipo.EXTERIOR, estado=Vuelo.Estado.PROCESADO)


def fechas():
    """Fechas con vuelos exteriores procesados, la más reciente primero."""
    return list(_procesados().order_by("-fecha").values_list("fecha", flat=True).distinct())


def imagenes_de(fecha, sector=None):
    """Imágenes RGB con sector de los vuelos exteriores procesados de la fecha."""
    filtro = {"vuelo__in": _procesados(), "vuelo__fecha": fecha, "banda": Imagen.Banda.RGB, "sector__isnull": False}
    if sector is not None:
        filtro["sector"] = sector
    return (Imagen.objects.filter(**filtro).select_related("sector", "vuelo")
            .prefetch_related("danos_malla").order_by("tomada_en", "vuelo_id", "num_disparo", "pk"))


def es_demo(fecha):
    return _procesados().filter(fecha=fecha, sintetico=True).exists()


# Esquema en planta: el techo en 6 paños de oeste a este y los 4 laterales alrededor.
LATERALES = {"norte": "LATERAL-N", "sur": "LATERAL-S", "oeste": "LATERAL-O", "este": "LATERAL-E"}
TECHOS = [f"TECHO-{n}" for n in range(1, 7)]


def esquema(lista):
    """Sectores ordenados según su lugar en la casa sombra (parciales/esquema_malla.html)."""
    por_codigo = {s["codigo"]: s for s in lista}
    return {**{lado: por_codigo.get(codigo) for lado, codigo in LATERALES.items()},
            "techos": [por_codigo[c] for c in TECHOS if c in por_codigo]}


def sectores(fecha):
    """Los sectores de malla con sus imágenes, daños y estado."""
    por_sector = {}
    if fecha is not None:
        for imagen in imagenes_de(fecha):
            por_sector.setdefault(imagen.sector_id, []).append(imagen)
    lista = []
    for sector in SectorMalla.objects.all():
        imagenes = por_sector.get(sector.pk, [])
        danos = [d for i in imagenes for d in i.danos_malla.all()]
        entrada = {
            "obj": sector, "codigo": sector.codigo, "descripcion": sector.descripcion or sector.codigo,
            "imagenes": imagenes, "danos": danos, "estado": estado_sector(imagenes, danos),
            "pendientes": sum(d.estado == DanoMalla.Estado.PENDIENTE for d in danos),
        }
        lista.append(entrada)
    return lista


def por_defecto(lista):
    """El sector más urgente (entre los que tienen fotos, si hay)."""
    if not lista:
        return None
    return min(lista, key=lambda s: PRIORIDAD.index(s["estado"]["clave"]))


def resumen(fecha=None):
    """Conteo de sectores del último vuelo exterior procesado (o de la fecha), o None si no hay."""
    if fecha is None:
        disponibles = fechas()
        if not disponibles:
            return None
        fecha = disponibles[0]
    lista = sectores(fecha)
    claves = [s["estado"]["clave"] for s in lista]
    con_danos = [s for s in lista if s["estado"]["con_danos"]]
    conteo = {
        "por_revisar": claves.count("por_revisar"), "sin_danos": claves.count("sin_danos"),
        "con_danos": len(con_danos), "sin_fotos": claves.count("sin_fotos"),
    }
    if any(s["estado"]["clave"] == "grave" for s in con_danos):
        badge = ("danger", "Con daños")
    elif con_danos:
        badge = ("warn", "Con daños")
    elif conteo["por_revisar"]:
        badge = ("neutral", "Por revisar")
    else:
        badge = ("ok", "Revisada")
    return {"fecha": fecha, "conteo": conteo, "total": len(lista) - conteo["sin_fotos"],
            "badge_nivel": badge[0], "badge_texto": badge[1], "demo": es_demo(fecha)}


def anterior(imagen):
    """Foto del mismo sector en el vuelo exterior procesado anterior (mismo disparo si existe)."""
    previa = (_procesados().filter(fecha__lt=imagen.vuelo.fecha, imagenes__sector=imagen.sector_id,
                                   imagenes__banda=Imagen.Banda.RGB)
              .order_by("-fecha").values_list("fecha", flat=True).first())
    if previa is None:
        return None
    candidatas = list(imagenes_de(previa, imagen.sector_id))
    return next((i for i in candidatas if i.num_disparo == imagen.num_disparo), candidatas[0] if candidatas else None)


# Presentación de una foto y sus daños

def url_imagen(imagen):
    return settings.MEDIA_URL + imagen.ruta_miniatura if imagen.ruta_miniatura else ""


def dano(d):
    """Datos de un DanoMalla para la plantilla (región con punto decimal para el SVG)."""
    region = d.region or {}
    return {
        "obj": d, "id": d.pk, "imagen_id": d.imagen_id,
        **{k: f"{float(region.get(k, 0)):.4f}" for k in ("x", "y", "w", "h")},
        # Posición de la etiqueta HTML sobre la foto, en %.
        "izq": f"{float(region.get('x', 0)) * 100:.2f}", "arriba": f"{float(region.get('y', 0)) * 100:.2f}",
        "tono": TONO_SEVERIDAD.get(d.severidad, "warn"),
        "pendiente": d.estado == DanoMalla.Estado.PENDIENTE,
        "descartado": d.estado == DanoMalla.Estado.DESCARTADO,
        "resoluble": d.origen == DanoMalla.Origen.AUTOMATICO and d.estado == DanoMalla.Estado.PENDIENTE,
        "confianza": f"{round(d.confianza * 100)} %" if d.confianza is not None else "—",
    }


def foto(imagen, numero=None):
    """Foto para el visor: URL, recuadros visibles (no descartados) y descripción."""
    danos = [dano(d) for d in imagen.danos_malla.all()]
    visibles = [d for d in danos if not d["descartado"]]
    n = len(visibles)
    return {
        "obj": imagen, "id": imagen.pk, "url": url_imagen(imagen), "numero": numero,
        "fecha": imagen.vuelo.fecha, "sector": imagen.sector.codigo if imagen.sector_id else "",
        "danos": visibles,
        "descripcion": (f"Fotografía de la malla, sector {imagen.sector.codigo if imagen.sector_id else ''}, "
                        + ("sin roturas marcadas" if n == 0 else f"con {n} {'rotura marcada' if n == 1 else 'roturas marcadas'}")),
    }
