from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as formato_fecha
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import datos_demo as demo
from . import lenguaje
from . import resultados
from . import reportes as rep
from . import revision_malla as rm
from .forms import CargaForm, DanoManualForm
from .models import Carga, DanoMalla, Hilera, Imagen, SectorMalla, Vuelo, Zona
from .servicios.automatico import hay_trabajo, programar_procesamiento
from .servicios.pdf import PdfNoDisponible, css_incrustado, html_a_pdf
from .servicios.registro import registrar_vuelo

# Las pantallas leen los ResultadoHilera de una jornada procesada (resultados.py): la última, o la
# elegida en el selector de vuelo de Inicio y Zonas (?fecha=AAAA-MM-DD).
# Mientras no haya ninguna, muestran los datos de ejemplo de datos_demo.py si
# settings.USAR_DATOS_DEMO es True; si es False, quedan vacías (solo datos reales).

GRAVEDAD = resultados.GRAVEDAD  # "sin" (sin clasificar) < "ok" < "warn" < "danger"
TONO_CARGA = {"analizado": "ok", "revisado": "ok", "por_revisar": "neutral", "por_analizar": "neutral"}
# Estado del Vuelo tal como se muestra en la tabla Cargas: (texto, tono).
ESTADO_VUELO = {
    Vuelo.Estado.PENDIENTE: ("En proceso", "neutral"), Vuelo.Estado.PROCESANDO: ("En proceso", "neutral"),
    Vuelo.Estado.PROCESADO: ("Analizado", "ok"), Vuelo.Estado.ERROR: ("Error", "danger"),
}
HILERAS_POR_ZONA = 6
SIN_ESTADO = {"texto": "Sin vuelo", "tono": "neutral"}


def _datos(fecha=None):
    """Datos de las pantallas: la jornada procesada de `fecha` (la última si no se indica); si no hay
    ninguna, los de ejemplo (USAR_DATOS_DEMO) o una jornada vacía."""
    real = resultados.jornada(fecha)
    if real is None and settings.USAR_DATOS_DEMO:
        alertas_demo = sum(len(z["alertas"]) for z in demo.ZONAS)
        return {
            "real": False, "demo": True, "zonas": demo.ZONAS, "vuelo": demo.VUELO_ACTUAL,
            "fechas": [{"fecha": demo.VUELO_ACTUAL, "alertas": alertas_demo}],
            "tipo_vuelo": demo.TIPO_VUELO_ACTUAL,
            "comparacion": demo.COMPARACION_VUELO_ANTERIOR, "ultimos": demo.ULTIMOS_ANALISIS, "malla": demo.MALLA,
            "historial": demo.HISTORIAL_ANOMALIAS, "detalle": demo.DETALLE_HILERAS,
            "detalle_total": demo.DETALLE_HILERAS_TOTAL,
        }
    real = real or resultados.vacia()
    return {
        "real": True, "demo": False, "zonas": real["zonas"], "vuelo": real["fecha"], "fechas": real["fechas"],
        "tipo_vuelo": "interior",
        "comparacion": real["comparacion"], "ultimos": real["ultimos"], "malla": real["malla"],
        "historial": real["historial"], "detalle": real["detalle"], "detalle_total": real["detalle_total"],
    }


def _vuelo_pedido(request):
    """Fecha del parámetro ?fecha=AAAA-MM-DD, o None si no viene o no es una fecha válida."""
    try:
        return date.fromisoformat(request.GET.get("fecha", ""))
    except ValueError:
        return None


def _menu_fechas(texto, fechas, actual, url, detalle=None):
    """Menú desplegable de fechas (parciales/selector_vuelo.html). `url(fecha)` arma el enlace de cada opción y
    `detalle(opcion)` devuelve (texto, tono) o None."""
    if not fechas:
        return None
    opciones = []
    for i, opcion in enumerate(fechas):
        fecha = opcion["fecha"] if isinstance(opcion, dict) else opcion
        extra = detalle(opcion) if detalle else None
        opciones.append({"fecha": fecha, "url": url(fecha), "actual": fecha == actual, "ultimo": i == 0,
                         "detalle": extra[0] if extra else "", "tono": extra[1] if extra else ""})
    return {"texto": texto, "actual": f"{texto} del {formato_fecha(actual, 'd b Y')}" if actual else texto,
            "opciones": opciones}


def _detalle_alertas(opcion):
    if opcion["alertas"] is None:
        return "Sin clasificar", "sin"
    if opcion["alertas"] == 0:
        return "Sin alertas", "ok"
    return f"{opcion['alertas']} alerta{'s' if opcion['alertas'] != 1 else ''}", "warn"


def _contexto_vuelo(request, datos, zona=None):
    """Selector de vuelo de Inicio y Zonas: opciones, fecha a conservar en los enlaces y aviso si la
    fecha pedida no tuvo vuelo interior procesado (en ese caso se muestra el último)."""
    pedida = _vuelo_pedido(request)
    elegida = pedida is not None and pedida == datos["vuelo"]

    def url(fecha):
        return "?" + urlencode({**({"zona": zona} if zona else {}), "fecha": fecha.isoformat()})

    return {
        "menu_vuelo": _menu_fechas("Vuelo", datos["fechas"], datos["vuelo"], url, _detalle_alertas),
        "fecha_param": datos["vuelo"].isoformat() if elegida else "",
        "aviso_sin_vuelo": pedida if pedida is not None and not elegida else None,
    }


def _es_xhr(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


# Zonas e hileras

def _hileras(zona):
    """Números de hilera de la zona, con su nivel de alerta."""
    indice = int(zona["codigo"][-1]) - 1
    # Con datos reales, una hilera sin resultado queda "sin" clasificar; en el ejemplo, "ok".
    niveles = dict(zona.get("niveles", {}))
    niveles.update({a["hilera"]: a["nivel"] for a in zona["alertas"]})
    defecto = "sin" if zona.get("real") else "ok"
    primera = indice * HILERAS_POR_ZONA + 1
    return [
        {"numero": n, "nivel": niveles.get(n, defecto)}
        for n in range(primera, primera + HILERAS_POR_ZONA)
    ]


def _nivel_zona(zona):
    return max((h["nivel"] for h in _hileras(zona)), key=GRAVEDAD.get)


def _foto(foto, hilera=None):
    """Agrega a la foto la geometría de las etiquetas y su descripción."""
    # Las etiquetas se dibujan a la escala de una foto de 312 de ancho, para
    # que se vean del mismo tamaño aunque el fondo tenga otro viewBox.
    _, _, ancho, alto = (float(v) for v in foto["viewbox"].split())
    escala = ancho / 312
    detecciones = []
    for d in foto["detecciones"]:
        # La etiqueta va sobre el recuadro; si no cabe arriba, va dentro.
        if d["y"] >= 40 * escala:
            x, y = d["x"] - 1.5 * escala, d["y"] - 26 * escala
        else:
            x, y = d["x"] + 3 * escala, d["y"] + 3 * escala
        detecciones.append({
            **d,
            # Texto con punto decimal: con LANGUAGE_CODE es-cl la plantilla escribiría "163,9",
            # que no es una longitud SVG válida.
            **{clave: f"{d[clave]:.1f}" for clave in ("x", "y", "w", "h")},
            "tag":{"x": f"{x:.1f}", "y": f"{y:.1f}", "escala": f"{escala:.3f}", "ancho": len(d["etiqueta"]) * 8 + 21},
        })
    n = len(detecciones)
    marcadas = "sin detecciones" if n == 0 else f"con {n} detección marcada" if n == 1 else f"con {n} detecciones marcadas"
    hilera = hilera or foto.get("hilera")
    return {
        **foto,
        "detecciones": detecciones,
        "aspecto": f"{ancho / alto:.4f}",  # para ampliarla sin recortes (zoom.js)
        "descripcion": f"Fotografía cenital de hojas de tomate {marcadas}",
        "leyenda": (f"Imagen RGB · Hilera {hilera}" if foto.get("url") or foto.get("fondo")
                    else f"Sin imagen RGB · Hilera {hilera}") if hilera else "",
    }


def _zona(codigo, datos):
    zona = next((z for z in datos["zonas"] if z["codigo"] == codigo), None)
    if zona is None:
        return None
    hileras = _hileras(zona)
    if "foto" in zona:
        foto = _foto(zona["foto"])
    else:
        alerta = zona["alertas"][0]
        foto = _foto(alerta["foto"], alerta["hilera"])
    return {
        **zona,
        "nivel": _nivel_zona(zona),
        "hileras": hileras,
        "primera": hileras[0]["numero"],
        "ultima": hileras[-1]["numero"],
        "tramo": "tramo norte" if codigo.startswith("A") else "tramo sur",
        "ultima_captura": datos["vuelo"],
        "foto": foto,
    }


def _mapa(seleccionada, datos):
    """Zonas del mapa con el nivel de cada hilera. Las zonas A forman el tramo norte y las B el sur."""
    zonas = []
    for zona in datos["zonas"]:
        hileras = _hileras(zona)
        zonas.append({
            "codigo": zona["codigo"],
            "nivel": _nivel_zona(zona),
            "seleccionada": zona["codigo"] == seleccionada,
            "hileras": hileras,
            "primera": hileras[0]["numero"],
            "ultima": hileras[-1]["numero"],
            "tramo": "norte" if zona["codigo"].startswith("A") else "sur",
        })
    return zonas


def _alertas(datos):
    """Hileras con alerta, de la más urgente a la menos."""
    alertas = [
        {**a, "zona": z["codigo"], "foto": _foto(a["foto"])}
        for z in datos["zonas"] for a in z["alertas"]
    ]
    alertas.sort(key=lambda a: (GRAVEDAD[a["nivel"]], a["detecciones"]), reverse=True)
    return alertas


# Pantallas

def inicio(request):
    datos = _datos(_vuelo_pedido(request))
    alertas = _alertas(datos)
    # Cada hilera cruza la casa: su tramo norte está en una zona A y el sur
    # en la zona B del mismo número. Una hilera vale lo que su peor tramo
    # (un tramo sin clasificar no tapa a otro clasificado).
    por_hilera = {}
    for zona in datos["zonas"]:
        for h in _hileras(zona):
            por_hilera[h["numero"]] = max(por_hilera.get(h["numero"], "sin"), h["nivel"], key=GRAVEDAD.get)
    total_hileras = len(por_hilera)
    conteo = {nivel: list(por_hilera.values()).count(nivel) for nivel in GRAVEDAD}
    zonas = {z["codigo"]: _zona(z["codigo"], datos) for z in datos["zonas"]}
    ultimos = []
    for codigo in datos["ultimos"]:
        zona = zonas[codigo]
        # Estado del vuelo real de la zona; los datos de ejemplo traen el suyo en datos_demo.py.
        estado = zona.get("estado") or (demo.ESTADO_ULTIMOS_ANALISIS if datos["demo"] else SIN_ESTADO)
        ultimos.append({**zona, "estado": estado})
    return render(request, "interfaz/inicio.html", {
        "seccion": "inicio",
        "datos_reales": datos["real"],
        "datos_demo": datos["demo"],
        "casa_sombra": demo.CASA_SOMBRA,
        "vuelo": datos["vuelo"],
        "tipo_vuelo": datos["tipo_vuelo"],
        # Con datos reales, solo los disparos confiables (resultados._disparos_por_zona).
        "imagenes": sum(z["metricas"]["imagenes"] for z in datos["zonas"]),
        "n_zonas": len(datos["zonas"]),
        # Evaluada = al menos una hilera clasificada (no "sin").
        "zonas_evaluadas": sum(any(h["nivel"] != "sin" for h in _hileras(z)) for z in datos["zonas"]),
        "total_hileras": total_hileras,
        "conteo": conteo,
        "alertas": alertas,
        "comparacion": datos["comparacion"],
        "ultimos_analisis": ultimos,
        "malla": datos["malla"],
        # Estado real del último vuelo exterior procesado; si no hay, la tarjeta usa "malla" (ejemplo).
        "malla_revision": rm.resumen(),
        **_contexto_vuelo(request, datos),
    })


def _hilera_elegida(request, zona, datos):
    """Hilera de la zona pedida con ?hilera=N, con lo que se vio en ella; None si no se pidió o no es de la zona."""
    try:
        numero = int(request.GET.get("hilera", ""))
    except ValueError:
        return None
    if zona is None or numero not in [h["numero"] for h in zona["hileras"]]:
        return None
    sin_foto = {"viewbox": "0 0 312 234", "detecciones": []}
    if datos["demo"]:
        alerta = next((a for a in zona["alertas"] if a["hilera"] == numero), None)
        if alerta:
            detalle = {"nivel": alerta["nivel"], "foto": alerta["foto"], "frases": [alerta["resumen"]],
                       "que_hacer": lenguaje.QUE_HACER[alerta["nivel"]], "tendencia": alerta["tendencia"],
                       "metricas": {"ndvi": alerta["ndvi"], "ndre": alerta["ndre"]}}
        else:
            foto = zona["foto"] if zona["foto"].get("hilera") == numero else sin_foto
            detalle = {"nivel": "ok", "foto": foto, "frases": ["Se ve igual que el resto de las hileras."],
                       "que_hacer": lenguaje.QUE_HACER["ok"], "metricas": {}}
    else:
        detalle = resultados.detalle_hilera(datos["vuelo"], zona["codigo"], numero) if datos["vuelo"] else None
        if detalle is None:
            detalle = {"nivel": "sin", "foto": sin_foto, "metricas": {},
                       "frases": ["Esta hilera no se fotografió en este vuelo."],
                       "que_hacer": lenguaje.QUE_HACER["sin"]}
    return {**detalle, "numero": numero, "foto": _foto(detalle["foto"], numero)}


# Inspección focalizada: el nivel de estrés en palabras (badge del índice y su interpretación).
ESTRES = {"danger": "Alto", "warn": "Moderado", "ok": "Bajo", "sin": "Sin datos"}
INTERPRETACION_ESTRES = {
    "danger": "La hilera se ve claramente peor que el resto de la casa sombra: el problema ya es marcado.",
    "warn": "La hilera se ve algo peor que el resto de la casa sombra: todavía es leve, pero conviene vigilarla.",
    "ok": "La hilera se ve igual que el resto de la casa sombra: no hay señales de estrés.",
    "sin": "Sin datos suficientes para saber si la hilera tiene estrés.",
}


def _tarjetas(nivel, interpretacion, frases="", causa="", que_hacer="", tendencia="", fechas_previo=None,
              motivo="", calibracion="", advertencias=()):
    """Tarjetas de «Posible diagnóstico»: el nivel de estrés y, después, una por cada dato real que haya (sin
    inventar ni rellenar los que falten)."""
    tarjetas = [{"clave": "estres", "titulo": "Nivel de estrés", "texto": interpretacion, "tag": ESTRES[nivel]}]
    if frases:
        tarjetas.append({"clave": "visto", "titulo": "Qué se vio", "texto": frases})
    if causa:
        # Puede ser más de una (la de la clasificación y la de oídio): una línea por causa.
        lineas = [causa] if isinstance(causa, str) else list(causa)
        tarjetas.append({"clave": "causa", "titulo": "Posible causa", "texto": " ".join(lineas), "lineas": lineas,
                         "tag": "Por confirmar en terreno"})
    if que_hacer:
        tarjetas.append({"clave": "pauta", "titulo": "Qué hacer", "texto": que_hacer})
    if tendencia:
        tarjetas.append({"clave": "previo", "titulo": "Comparado con el vuelo anterior", "texto": tendencia,
                         "fechas": fechas_previo})
    if motivo:
        tarjetas.append({"clave": "tecnico", "titulo": "Detalle técnico", "texto": motivo,
                         "tag": f"Calibración {calibracion}" if calibracion else ""})
    for aviso in advertencias:
        tarjetas.append({"clave": "advertencia", "titulo": "Advertencia", "texto": aviso})
    return tarjetas


def _inspeccion(zona, hilera, datos):
    """Lo que muestra la columna derecha de Zonas, de la hilera elegida o, si no se eligió, de toda la zona."""
    if zona is None:
        return None
    tramo = zona["tramo"].capitalize()
    if hilera:
        nivel = hilera["nivel"]
        previa = hilera.get("fecha_previa")
        return {
            "titulo": f"Hilera {hilera['numero']}", "sub": f"Zona {zona['codigo']} · {tramo}", "nivel": nivel,
            "foto": hilera["foto"], "metricas": hilera.get("metricas", {}), "tonos": hilera.get("tonos", {}),
            "estres": ESTRES[nivel],
            "tarjetas": _tarjetas(
                nivel, INTERPRETACION_ESTRES[nivel], " ".join(hilera.get("frases", [])), hilera.get("causa", []),
                hilera.get("que_hacer", ""), hilera.get("tendencia", ""), (previa, datos["vuelo"]) if previa else None,
                hilera.get("motivo", ""), hilera.get("calibracion", ""), hilera.get("advertencias", [])),
        }
    nivel = zona["nivel"]
    detalle = zona.get("detalle") or {}
    clasificadas = [h for h in zona["hileras"] if h["nivel"] != "sin"]
    con_problemas = [h for h in clasificadas if h["nivel"] in ("warn", "danger")]
    if not clasificadas:
        interpretacion = "Sin datos suficientes para saber si la zona tiene estrés."
    elif con_problemas:
        n = len(con_problemas)
        interpretacion = (f"{n} de {len(zona['hileras'])} hileras de la zona se ve{'n' if n != 1 else ''} peor que el "
                          "resto de la casa sombra" + (", al menos una de forma marcada." if nivel == "danger"
                                                       else "; todavía es leve, pero conviene vigilarlas."))
    else:
        interpretacion = "Las hileras de la zona se ven igual que el resto de la casa sombra: no hay señales de estrés."
    # El resto de las tarjetas son de la hilera más afectada de la zona, y lo dicen.
    h = f"Hilera {detalle['hilera']}: " if detalle else ""
    problema = detalle.get("nivel") in ("warn", "danger")
    return {
        "titulo": f"Zona {zona['codigo']}", "sub": f"Hileras {zona['primera']} a {zona['ultima']} · {tramo}",
        "nivel": nivel, "foto": zona["foto"], "metricas": zona.get("metricas", {}), "tonos": {}, "zona": True,
        "estres": ESTRES[nivel],
        "tarjetas": _tarjetas(
            nivel, interpretacion,
            h + " ".join(detalle["frases"]) if problema and detalle.get("frases") else "",
            [h + c for c in detalle["causa_simple"]] if detalle.get("causa_simple") else "",
            lenguaje.QUE_HACER[nivel],
            h + detalle["tendencia"][:1].lower() + detalle["tendencia"][1:] if detalle.get("tendencia") else "",
            None, h + detalle["motivo"] if detalle.get("motivo") else "", detalle.get("calibracion", ""),
            detalle.get("advertencias", [])),
    }


def _acciones_zona(zona, datos, numero=None):
    """Enlaces de los botones del panel: las imágenes del vuelo y la comparación con el vuelo anterior (el
    seguimiento de la pestaña Análisis), de toda la zona o de la hilera `numero`. Con datos de ejemplo no hay qué comparar."""
    if zona is None:
        return {}
    fecha = datos["vuelo"]
    consulta = {**({"fecha": fecha.isoformat()} if fecha else {}), **({"hilera": numero} if numero else {})}
    acciones = {"url_imagenes": reverse("interfaz:zona_imagenes", args=[zona["codigo"]])
                + (f"?{urlencode(consulta)}" if consulta else "")}
    if not datos["demo"] and fecha:
        anteriores = [f for f in resultados.fechas_jornadas() if f < fecha]
        hileras = Hilera.objects.filter(zona__nombre=zona["codigo"]).order_by("numero")
        if numero:
            hileras = hileras.filter(numero=numero)
        hileras = list(hileras.values_list("pk", flat=True))
        if anteriores and hileras:
            acciones["url_comparar"] = _url_seguimiento(hileras[:rep.MAX_HILERAS_SEGUIMIENTO], anteriores[0], fecha)
    return acciones


def zona_imagenes(request, codigo):
    """Fotos RGB de la zona en un vuelo, agrupadas por hilera, con lo que se vio en cada una."""
    datos = _datos(_vuelo_pedido(request))
    zona = _zona(codigo, datos)
    if zona is None:
        raise Http404("Zona inexistente")
    fecha = datos["vuelo"]
    elegida = _hilera_elegida(request, zona, datos)
    numero = elegida["numero"] if elegida else None
    grupos = []
    if datos["demo"]:
        grupos.append({"titulo": f"Zona {codigo}", "nivel": zona["nivel"], "frases": [],
                       "fotos": [{"url": zona["foto"].get("url") or zona["foto"].get("fondo"), "texto": "Foto de ejemplo",
                                  "usada": True}] if zona["foto"].get("url") or zona["foto"].get("fondo") else []})
    else:
        por_hilera = {r.hilera_id: r for r in resultados.resultados_de(fecha) if r.hilera.zona.nombre == codigo}
        imagenes = (Imagen.objects.filter(vuelo__fecha=fecha, vuelo__tipo=Vuelo.Tipo.INTERIOR,
                                          vuelo__estado=Vuelo.Estado.PROCESADO, zona__nombre=codigo)
                    .exclude(ruta_miniatura="").select_related("hilera").order_by("hilera__numero", "num_disparo"))
        if numero:
            imagenes = imagenes.filter(hilera__numero=numero)
        por_grupo = {}
        for imagen in imagenes:
            por_grupo.setdefault(imagen.hilera_id, []).append(imagen)
        for hilera_id, fotos in por_grupo.items():
            r = por_hilera.get(hilera_id)
            hilera = fotos[0].hilera
            grupos.append({
                "titulo": f"Hilera {hilera.numero}" if hilera else "Sin hilera",
                "nivel": resultados.nivel(r) if r else "sin",
                "frases": lenguaje.observaciones(r) if r else [],
                "fotos": [{"url": settings.MEDIA_URL + f.ruta_miniatura,
                           "texto": f"Disparo {f.num_disparo}" if f.num_disparo else "Foto",
                           "usada": bool((f.metricas or {}).get("confiable", True))} for f in fotos],
            })
    volver = {"zona": codigo, **({"hilera": numero} if numero else {}), **({"fecha": fecha.isoformat()} if fecha else {})}
    return render(request, "interfaz/zona_imagenes.html", {
        "seccion": "zonas", "zona": zona, "fecha": fecha, "grupos": grupos, "datos_demo": datos["demo"],
        "hilera": numero, "total": sum(len(g["fotos"]) for g in grupos),
        "volver": reverse("interfaz:zonas") + "?" + urlencode(volver),
    })


def zonas(request):
    datos = _datos(_vuelo_pedido(request))
    zona = (_zona(request.GET.get("zona", ""), datos) or _zona(demo.ZONA_INICIAL, datos)
            or (_zona(datos["zonas"][0]["codigo"], datos) if datos["zonas"] else None))
    hilera = _hilera_elegida(request, zona, datos)
    contexto = {"seccion": "zonas", "zona": zona, "hilera_sel": hilera, "datos_demo": datos["demo"],
                "insp": _inspeccion(zona, hilera, datos), "vuelo": datos["vuelo"],
                **_acciones_zona(zona, datos, hilera["numero"] if hilera else None),
                **_contexto_vuelo(request, datos, zona["codigo"] if zona else None)}
    if request.GET.get("parcial"):
        return render(request, "interfaz/parciales/panel_zona.html", contexto)
    mapa = _mapa(zona["codigo"] if zona else None, datos)
    # «Descargar reporte»: el PDF de qué revisar hoy, del vuelo que se está viendo (solo con vuelos reales).
    vuelo = datos["vuelo"]
    if not datos["demo"] and vuelo and vuelo in resultados.fechas_jornadas():
        contexto["url_descargar"] = (reverse("interfaz:reporte_pdf", args=["operativo-vuelo"])
                                     + "?" + urlencode({"fecha": vuelo.isoformat()}))
    contexto.update({
        "casa_sombra": demo.CASA_SOMBRA,
        "vuelo": datos["vuelo"],
        "mapa": mapa,
        "mapa_norte": [z for z in mapa if z["tramo"] == "norte"],
        "mapa_sur": [z for z in mapa if z["tramo"] == "sur"],
    })
    return render(request, "interfaz/zonas.html", contexto)


def _ubicacion_carpeta(zona, hilera, sector):
    """Parte de la carpeta que dice de dónde son las fotos: "B-3-H15-S", "B-3-todas" o "TECHO-3"."""
    if sector:
        return sector.codigo
    return f"{zona.nombre}-{hilera.codigo if hilera else 'todas'}"


def _guardar_carga(form):
    datos = form.cleaned_data
    tipo, archivos = datos["tipo"], datos["imagenes"]
    zona, hilera, sector = datos.get("zona"), datos.get("hilera"), datos.get("sector")
    ubicacion = _ubicacion_carpeta(zona, hilera, sector)
    carpeta = f"cargas/{timezone.localtime():%Y%m%d-%H%M%S}-{tipo}-{ubicacion}"
    for archivo in archivos:
        default_storage.save(default_storage.generate_filename(f"{carpeta}/{archivo.name}"), archivo)
    with transaction.atomic():
        carga = Carga.objects.create(
            fecha_vuelo=datos["fecha_vuelo"],
            tipo=tipo,
            n_imagenes=len(archivos),
            carpeta=carpeta,
            zona=zona,
            hilera=hilera,
            sector=sector,
        )
        # Cada Carga crea su Vuelo PENDIENTE; un hilo en segundo plano lo analiza apenas se
        # confirma la transacción (servicios/automatico.py).
        registrar_vuelo(carga, Path(settings.MEDIA_ROOT) / carpeta, es_captura_dron=datos.get("es_captura_dron", True))
        programar_procesamiento()
    return carga


def _fila_carga(carga):
    """Fila de la tabla: con Vuelo, su estado real y el número de disparos (no de archivos)."""
    fila = {
        "fecha_vuelo": carga.fecha_vuelo,
        "tipo": carga.get_tipo_display(),
        "ubicacion": carga.ubicacion,
        "imagenes": carga.n_imagenes,
        "cargado_el": carga.cargado_el,
        "tono": TONO_CARGA[carga.estado],
        "estado": carga.get_estado_display(),
        "mensaje": "",
    }
    vuelo = getattr(carga, "vuelo", None)
    if vuelo is not None:
        estado, tono = ESTADO_VUELO[vuelo.estado]
        fila.update({"imagenes": vuelo.n_disparos, "tono": tono, "estado": estado, "mensaje": vuelo.mensaje_error,
                     "sin_dron": not vuelo.es_captura_dron,
                     "en_proceso": vuelo.estado in (Vuelo.Estado.PENDIENTE, Vuelo.Estado.PROCESANDO)})
        if vuelo.estado == Vuelo.Estado.PROCESADO and vuelo.tipo == Vuelo.Tipo.INTERIOR:
            motivo = _sin_clasificar(vuelo)
            if motivo:
                fila.update({"estado": "Analizado, sin clasificar", "tono": "warn", "mensaje": motivo})
    return fila


def _sin_clasificar(vuelo):
    """Motivo si el vuelo procesado no clasificó ninguna hilera; "" si clasificó alguna."""
    resultados_vuelo = list(vuelo.resultados.all())
    if any(r.nivel for r in resultados_vuelo):
        return ""
    motivos = [r.motivo.get("resumen") for r in resultados_vuelo if r.motivo.get("resumen")]
    if not motivos:
        principal = (vuelo.imagenes.filter(banda="RGB").exclude(metricas=None).first()
                     or vuelo.imagenes.filter(banda="R").exclude(metricas=None).first())
        motivo = (principal.metricas or {}).get("motivo") if principal else ""
        motivos = [motivo or "no se asignó ninguna hilera"]
    return "Sin clasificar: " + " | ".join(motivos)


def cargas(request):
    if request.method == "POST":
        form = CargaForm(request.POST, request.FILES)
        if form.is_valid():
            carga = _guardar_carga(form)
            messages.success(
                request,
                f"Se {'subió 1 imagen' if carga.n_imagenes == 1 else f'subieron {carga.n_imagenes} imágenes'} "
                f"del vuelo del {carga.fecha_vuelo:%d/%m/%Y}. "
                "El análisis se hará en segundo plano.",
            )
            if _es_xhr(request):
                return JsonResponse({"ok": True, "url": reverse("interfaz:cargas")})
            return redirect("interfaz:cargas")
        if _es_xhr(request):
            # Errores por campo ("__all__" para los generales), para marcarlos en el formulario.
            errores = {campo: list(lista) for campo, lista in form.errors.items()}
            return JsonResponse({"ok": False, "errores": errores}, status=400)
    else:
        form = CargaForm()
        # Retoma lo que quedó pendiente (vuelos importados a mano o interrumpidos al detener el servidor).
        if hay_trabajo():
            programar_procesamiento()

    filas = [_fila_carga(c) for c in Carga.objects.select_related("zona", "hilera", "sector", "vuelo").prefetch_related("vuelo__resultados")]
    total_cargas = len(filas)
    cargas_demo = demo.CARGAS_DEMO if settings.USAR_DATOS_DEMO else []
    filas += [
        {
            **c,
            "tipo": Carga.Tipo(c["tipo"]).label,
            "tono": TONO_CARGA[c["estado"]],
            "estado": Carga.Estado(c["estado"]).label,
            "demo": True,
        }
        for c in cargas_demo
    ]
    if cargas_demo:
        total_cargas += demo.CARGAS_DEMO_TOTAL
    return render(request, "interfaz/cargas.html", {
        "seccion": "cargas",
        "form": form,
        "hay_zonas": Zona.objects.exists(),
        "filas": filas[:8],
        "total_cargas": total_cargas,
        # La etiqueta "Datos de ejemplo" aparece solo si alguna fila de ejemplo queda a la vista.
        "datos_demo": any(f.get("demo") for f in filas[:8]),
        # Mientras haya vuelos por analizar, cargas.js refresca la tabla para mostrar el estado nuevo.
        # Sale de las mismas filas (no de otra consulta), para que coincida con lo que se muestra
        # aunque el hilo termine justo mientras se arma la página.
        "en_proceso": any(f.get("en_proceso") for f in filas),
    })


PREFIJOS_ANALISIS = {"tendencia": "t", "seguimiento": "s"}


def _url_seguimiento(hileras, desde, hasta):
    """Abre la pestaña Análisis con el seguimiento de esas hileras desplegado."""
    prefijo = PREFIJOS_ANALISIS["seguimiento"]
    consulta = [(f"{prefijo}-hileras", pk) for pk in hileras]
    consulta += [(f"{prefijo}-desde", desde.isoformat()), (f"{prefijo}-hasta", hasta.isoformat()),
                 ("abrir", "seguimiento")]
    return reverse("interfaz:reportes") + "?" + urlencode(consulta) + "#seguimiento"


def _extremos(puntos):
    """Primer y último vuelo con índices de una hilera en el seguimiento (lo de «antes» y «después»). Un vuelo
    en que la hilera no se pudo medir no sirve para comparar, igual que en el veredicto."""
    con_dato = [p for p in puntos if p["ndvi"] is not None or p["ndre"] is not None]
    return (con_dato[0], con_dato[-1]) if len(con_dato) >= 2 else (None, None)


def _tendencia_general(historial):
    """Hileras con problemas en el primer y el último vuelo analizado del período, para el título del acordeón."""
    clasificados = [h for h in historial if h["clasificada"]]
    if len(clasificados) < 2:
        return None
    antes, despues = (h["accion"] + h["observacion"] for h in (clasificados[0], clasificados[-1]))
    clave = "baja" if despues < antes else "sube" if despues > antes else "igual"
    return {"clave": clave, "antes": antes, "despues": despues}


def reportes(request):
    """Pestaña Análisis: solo el cultivo, con la tendencia y el seguimiento post-intervención como acordeones.
    Cada acordeón tiene sus filtros con su propio prefijo y se abre solo si se acaba de filtrar en él (o si se
    llegó con sus filtros, como desde «Comparar con vuelo anterior» en Zonas)."""
    abrir = request.GET.get("abrir")
    secciones = {}
    for slug, prefijo in PREFIJOS_ANALISIS.items():
        ctx = rep.contexto(rep.REPORTES[slug], request.GET, prefijo=prefijo)
        # Los filtros del otro acordeón viajan ocultos para no perderlos al aplicar los de este.
        otros = [(k, v) for k in request.GET if any(k.startswith(f"{p}-") for p in PREFIJOS_ANALISIS.values()
                                                    if p != prefijo) for v in request.GET.getlist(k)]
        secciones[slug] = {**ctx, "prefijo": prefijo, "otros": otros,
                           "abierto": abrir == slug if abrir else ctx["enviado"]}
    tendencia, seguimiento = secciones["tendencia"]["reporte"], secciones["seguimiento"]["reporte"]
    if seguimiento:
        for t in seguimiento["tarjetas"]:
            t["antes"], t["despues"] = _extremos(t["puntos"])
    return render(request, "interfaz/reportes.html", {
        "seccion": "reportes",
        "cultivo": rep.resumen_cultivo(),
        "tendencia": secciones["tendencia"],
        "seguimiento": secciones["seguimiento"],
        "tendencia_general": _tendencia_general(tendencia["historial"]) if tendencia else None,
        "recurrente": tendencia["ranking"][0] if tendencia and tendencia["ranking"] else None,
        "casa_sombra": demo.CASA_SOMBRA,
    })


def _tipo_reporte(slug):
    try:
        return rep.REPORTES[slug]
    except KeyError:
        raise Http404("No existe ese tipo de reporte.")


def reporte(request, slug):
    """Un reporte en pantalla, con sus filtros (por GET)."""
    tipo = _tipo_reporte(slug)
    return render(request, "interfaz/reportes/pantalla.html", {"seccion": "reportes", **rep.contexto(tipo, request.GET)})


def reporte_pdf(request, slug):
    """El mismo reporte, con los mismos filtros, como PDF descargable."""
    tipo = _tipo_reporte(slug)
    ctx = rep.contexto(tipo, request.GET)
    pantalla = reverse("interfaz:reporte", args=[slug]) + (f"?{ctx['consulta']}" if ctx["consulta"] else "")
    if ctx["reporte"] is None:
        messages.error(request, "No hay datos para generar el PDF con esos filtros.")
        return redirect(pantalla)
    html = render_to_string("interfaz/reportes/pdf.html", {**ctx, "css": css_incrustado(), "en_pdf": True},
                            request=request)
    try:
        pdf = html_a_pdf(html, titulo=tipo.titulo)
    except PdfNoDisponible as e:
        messages.error(request, f"No se pudo generar el PDF. {e}")
        return redirect(pantalla)
    respuesta = HttpResponse(pdf, content_type="application/pdf")
    respuesta["Content-Disposition"] = f'attachment; filename="{rep.nombre_pdf(tipo, ctx)}"'
    return respuesta


def imagen_original(request, pk):
    """La foto original (en resolución completa) para acercarla en el visor de la malla. Solo se entregan
    archivos que están dentro de MEDIA_ROOT (las cargas y las fotos de ejemplo)."""
    imagen = get_object_or_404(Imagen, pk=pk)
    media = Path(settings.MEDIA_ROOT).resolve()
    try:
        ruta = Path(imagen.ruta_original).resolve()
    except (OSError, ValueError):
        raise Http404("La foto original no está disponible.")
    if not ruta.is_relative_to(media) or not ruta.is_file():
        raise Http404("La foto original no está disponible.")
    return FileResponse(open(ruta, "rb"))


@require_POST
def reporte_reparado(request, pk):
    """Marca o desmarca una rotura como reparada desde el reporte operativo de malla y vuelve al reporte."""
    dano = get_object_or_404(DanoMalla.objects.select_related("imagen__sector"), pk=pk)
    reparar = request.POST.get("reparado") == "1"
    dano.reparado_en = timezone.now() if reparar else None
    dano.save(update_fields=["reparado_en"])
    sector = dano.imagen.sector.codigo if dano.imagen.sector_id else "sin sector"
    messages.success(request, f"Rotura {dano.get_severidad_display().lower()} del sector {sector} "
                              + ("marcada como reparada." if reparar else "vuelve a estar por reparar."))
    volver = request.POST.get("volver", "")
    if not url_has_allowed_host_and_scheme(volver, allowed_hosts={request.get_host()}):
        volver = reverse("interfaz:reporte", args=["operativo-malla"])
    return redirect(volver)


# Malla antiáfido

def _url_malla(fecha=None, sector=None, imagen=None, comparar=False):
    parametros = {clave: valor for clave, valor in (
        ("fecha", fecha.isoformat() if fecha else None), ("sector", sector), ("imagen", imagen),
        ("comparar", "1" if comparar else None)) if valor}
    url = reverse("interfaz:malla")
    return f"{url}?{urlencode(parametros)}" if parametros else url


def _url_de_imagen(imagen):
    return _url_malla(imagen.vuelo.fecha, imagen.sector.codigo if imagen.sector_id else None, imagen.pk)


def _fecha_param(texto, disponibles):
    try:
        fecha = date.fromisoformat(texto or "")
    except ValueError:
        return disponibles[0] if disponibles else None
    return fecha if fecha in disponibles else (disponibles[0] if disponibles else None)


def malla(request):
    fechas = rm.fechas()
    fecha = _fecha_param(request.GET.get("fecha"), fechas)
    sectores = rm.sectores(fecha) if fecha else []
    sector = (next((s for s in sectores if s["codigo"] == request.GET.get("sector")), None)
              or rm.por_defecto([s for s in sectores if s["imagenes"]]) or rm.por_defecto(sectores))
    imagen = previa = None
    fotos = []
    if sector and sector["imagenes"]:
        fotos = [{"obj": i, "id": i.pk, "url": rm.url_imagen(i), "numero": n,
                  "danos": sum(d.estado != DanoMalla.Estado.DESCARTADO for d in i.danos_malla.all())}
                 for n, i in enumerate(sector["imagenes"], start=1)]
        elegida = next((f for f in fotos if str(f["id"]) == request.GET.get("imagen")), fotos[0])
        imagen = rm.foto(elegida["obj"], elegida["numero"])
        # Anterior y siguiente para recorrer las fotos del sector desde el visor.
        indice = elegida["numero"] - 1
        imagen["total"] = len(fotos)
        imagen["url_anterior"] = _url_malla(fecha, sector["codigo"], fotos[indice - 1]["id"]) if indice > 0 else ""
        imagen["url_siguiente"] = (_url_malla(fecha, sector["codigo"], fotos[indice + 1]["id"])
                                   if indice + 1 < len(fotos) else "")
        if request.GET.get("comparar"):
            anterior = rm.anterior(elegida["obj"])
            previa = rm.foto(anterior) if anterior else None
    # Solo las detecciones de la foto que está en el visor; al cambiar de foto, cambia la lista.
    detecciones = []
    if imagen:
        for d in sorted((d for d in sector["danos"] if d.imagen_id == imagen["id"]),
                        key=lambda d: (d.estado != DanoMalla.Estado.PENDIENTE, -d.pk)):
            detecciones.append(rm.dano(d))
    return render(request, "interfaz/malla.html", {
        "seccion": "malla",
        "casa_sombra": demo.CASA_SOMBRA,
        "fechas": fechas,
        "fecha": fecha,
        "menu_vuelo": _menu_fechas("Vuelo exterior", fechas, fecha, lambda f: _url_malla(f)),
        # «Descargar reporte»: el PDF de qué reparar en la malla (las roturas sin reparar de todos los vuelos).
        "url_descargar": reverse("interfaz:reporte_pdf", args=["operativo-malla"]) if fechas else "",
        "datos_demo": bool(fecha) and rm.es_demo(fecha),
        "sectores": sectores,
        "esquema": rm.esquema(sectores),
        "resumen": rm.resumen(fecha) if fecha else None,
        "sector": sector,
        "fotos": fotos,
        "imagen": imagen,
        "comparar": bool(request.GET.get("comparar")) and imagen is not None,
        "previa": previa,
        "detecciones": detecciones,
        "detecciones_pendientes": sum(d["pendiente"] for d in detecciones),
        "detecciones_resueltas": sum(not d["pendiente"] for d in detecciones),
        "form": DanoManualForm(),
        "severidades": DanoMalla.Severidad.choices,
        "url_comparar": _url_malla(fecha, sector["codigo"] if sector else None, imagen["id"] if imagen else None,
                                   comparar=True),
        "url_sin_comparar": _url_malla(fecha, sector["codigo"] if sector else None, imagen["id"] if imagen else None),
    })


@require_POST
def malla_marcar(request):
    form = DanoManualForm(request.POST)
    if not form.is_valid():
        errores = [e for lista in form.errors.values() for e in lista]
        messages.error(request, "No se guardó la rotura: " + " ".join(errores))
        imagen = Imagen.objects.filter(pk=request.POST.get("imagen")).select_related("vuelo", "sector").first()
        return redirect(_url_de_imagen(imagen) if imagen and imagen.vuelo.tipo == Vuelo.Tipo.EXTERIOR else _url_malla())
    imagen = form.cleaned_data["imagen"]
    DanoMalla.objects.create(
        imagen=imagen, region=form.region(), severidad=form.cleaned_data["severidad"],
        origen=DanoMalla.Origen.MANUAL, estado=DanoMalla.Estado.CONFIRMADO, nota=form.cleaned_data["nota"].strip(),
    )
    messages.success(request, f"Se guardó una rotura {DanoMalla.Severidad(form.cleaned_data['severidad']).label.lower()} "
                               f"en el sector {imagen.sector.codigo}.")
    return redirect(_url_de_imagen(imagen))


def _resolver(request, pk, estado):
    dano = get_object_or_404(DanoMalla.objects.select_related("imagen__vuelo", "imagen__sector"), pk=pk)
    actualizados = DanoMalla.objects.filter(
        pk=pk, origen=DanoMalla.Origen.AUTOMATICO, estado=DanoMalla.Estado.PENDIENTE).update(estado=estado)
    if actualizados:
        verbo = "confirmó" if estado == DanoMalla.Estado.CONFIRMADO else "descartó"
        messages.success(request, f"Se {verbo} la detección automática del sector {dano.imagen.sector.codigo}.")
    elif dano.origen != DanoMalla.Origen.AUTOMATICO:
        messages.error(request, "Solo las detecciones automáticas se confirman o descartan.")
    else:
        messages.error(request, f"La detección ya estaba {dano.get_estado_display().lower()}.")
    return redirect(_url_de_imagen(dano.imagen))


@require_POST
def malla_confirmar(request, pk):
    return _resolver(request, pk, DanoMalla.Estado.CONFIRMADO)


@require_POST
def malla_descartar(request, pk):
    return _resolver(request, pk, DanoMalla.Estado.DESCARTADO)


@require_POST
def malla_sin_danos(request):
    fechas = rm.fechas()
    try:
        fecha = date.fromisoformat(request.POST.get("fecha", ""))
    except ValueError:
        fecha = None
    sector = SectorMalla.objects.filter(codigo=request.POST.get("sector", "")).first()
    if fecha not in fechas or sector is None:
        messages.error(request, "El vuelo o el sector no existen.")
        return redirect(_url_malla())
    volver = _url_malla(fecha, sector.codigo)
    imagenes = rm.imagenes_de(fecha, sector)
    if not imagenes.exists():
        messages.error(request, f"El sector {sector.codigo} no tiene fotografías en este vuelo.")
        return redirect(volver)
    danos = DanoMalla.objects.filter(imagen__in=imagenes)
    if danos.filter(estado=DanoMalla.Estado.PENDIENTE).exists():
        messages.error(request, "Primero confirma o descarta las detecciones pendientes del sector.")
        return redirect(volver)
    if danos.filter(estado=DanoMalla.Estado.CONFIRMADO).exists():
        messages.error(request, f"El sector {sector.codigo} tiene roturas confirmadas; no se puede marcar sin daños.")
        return redirect(volver)
    n = Imagen.objects.filter(pk__in=imagenes.values("pk")).update(revisada_en=timezone.now())
    messages.success(request, f"Sector {sector.codigo} marcado sin daños ({n} {'foto revisada' if n == 1 else 'fotos revisadas'}).")
    return redirect(volver)
