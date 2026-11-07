from django.contrib import messages
from django.core.files.storage import default_storage
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as formato_fecha

from . import datos_demo as demo
from .forms import CargaForm
from .models import Carga, Zona

# Por ahora las pantallas muestran los datos de ejemplo de datos_demo.py.
# Más adelante cada vista leerá sus datos de la base de datos.

GRAVEDAD = {"ok": 0, "warn": 1, "danger": 2}
TONO_CARGA = {"analizado": "ok", "revisado": "ok", "por_revisar": "neutral", "por_analizar": "neutral"}
HILERAS_POR_ZONA = 6


def _es_xhr(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


# Zonas e hileras

def _hileras(zona):
    """Números de hilera de la zona, con su nivel de alerta."""
    indice = int(zona["codigo"][-1]) - 1
    niveles = {a["hilera"]: a["nivel"] for a in zona["alertas"]}
    primera = indice * HILERAS_POR_ZONA + 1
    return [
        {"numero": n, "nivel": niveles.get(n, "ok")}
        for n in range(primera, primera + HILERAS_POR_ZONA)
    ]


def _nivel_zona(zona):
    return max((a["nivel"] for a in zona["alertas"]), key=GRAVEDAD.get, default="ok")


def _foto(foto, hilera=None):
    """Agrega a la foto la geometría de las etiquetas y su descripción."""
    # Las etiquetas se dibujan a la escala de una foto de 312 de ancho, para
    # que se vean del mismo tamaño aunque el fondo tenga otro viewBox.
    escala = int(foto["viewbox"].split()[2]) / 312
    detecciones = []
    for d in foto["detecciones"]:
        # La etiqueta va sobre el recuadro; si no cabe arriba, va dentro.
        if d["y"] >= 40 * escala:
            x, y = d["x"] - 1.5 * escala, d["y"] - 26 * escala
        else:
            x, y = d["x"] + 3 * escala, d["y"] + 3 * escala
        detecciones.append({
            **d,
            "tag": {"x": f"{x:.1f}", "y": f"{y:.1f}", "escala": f"{escala:.3f}", "ancho": len(d["etiqueta"]) * 8 + 21},
        })
    n = len(detecciones)
    marcadas = "sin detecciones" if n == 0 else f"con {n} detección marcada" if n == 1 else f"con {n} detecciones marcadas"
    hilera = hilera or foto.get("hilera")
    return {
        **foto,
        "detecciones": detecciones,
        "descripcion": f"Fotografía cenital de hojas de tomate {marcadas}",
        "leyenda": f"Imagen RGB · Hilera {hilera}" if hilera else "",
    }


def _zona(codigo):
    zona = next((z for z in demo.ZONAS if z["codigo"] == codigo), None)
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
        "ultima_captura": demo.VUELO_ACTUAL,
        "foto": foto,
    }


def _mapa(seleccionada):
    """Posiciones (en unidades del SVG) de cada zona e hilera del mapa."""
    zonas = []
    for zona in demo.ZONAS:
        lado_a = zona["codigo"].startswith("A")
        indice = int(zona["codigo"][-1]) - 1
        x0 = 20 + indice * 173.5
        y_hilera = 64.0 if lado_a else 395.0
        hileras = []
        for j, hilera in enumerate(_hileras(zona)):
            x = x0 + j * 26.25
            cx, cy = x + 10.1, y_hilera + 139.5
            hileras.append({
                **hilera,
                "x": f"{x:.1f}",
                "cx": f"{cx:.1f}",
                "cy": f"{cy:.1f}",
                "triangulo": f"M{cx:.1f} {cy - 11:.1f} {cx + 11:.1f} {cy + 8.5:.1f}H{cx - 11:.1f}Z",
                "marca_warn": f"M{cx:.1f} {cy - 3.5:.1f}v5.500M{cx:.1f} {cy + 5.5:.1f}v.01",
                "marca_danger": f"M{cx:.1f} {cy - 5.5:.1f}v6.500M{cx:.1f} {cy + 4.8:.1f}v.01",
            })
        zonas.append({
            "codigo": zona["codigo"],
            "nivel": _nivel_zona(zona),
            "seleccionada": zona["codigo"] == seleccionada,
            "hileras": hileras,
            "primera": hileras[0]["numero"],
            "ultima": hileras[-1]["numero"],
            "x": f"{x0:.1f}",
            "x_sub": f"{x0 + 151.5:.1f}",
            "y_etiqueta": "50.0" if lado_a else "702.0",
            "y_hilera": f"{y_hilera:.1f}",
            "sel_x": f"{x0 - 8:.1f}",
            "sel_y": "26.0" if lado_a else "387.0",
        })
    return zonas


def _alertas():
    """Hileras con alerta, de la más urgente a la menos."""
    alertas = [
        {**a, "zona": z["codigo"], "foto": _foto(a["foto"])}
        for z in demo.ZONAS for a in z["alertas"]
    ]
    alertas.sort(key=lambda a: (GRAVEDAD[a["nivel"]], a["detecciones"]), reverse=True)
    return alertas


# Pantallas

def inicio(request):
    alertas = _alertas()
    # Cada hilera cruza la casa: su tramo norte está en una zona A y el sur
    # en la zona B del mismo número. Una hilera vale lo que su peor tramo.
    por_hilera = {}
    for zona in demo.ZONAS:
        for h in _hileras(zona):
            por_hilera[h["numero"]] = max(por_hilera.get(h["numero"], "ok"), h["nivel"], key=GRAVEDAD.get)
    total_hileras = len(por_hilera)
    conteo = {nivel: list(por_hilera.values()).count(nivel) for nivel in GRAVEDAD}
    zonas = {z["codigo"]: _zona(z["codigo"]) for z in demo.ZONAS}
    return render(request, "interfaz/inicio.html", {
        "seccion": "inicio",
        "casa_sombra": demo.CASA_SOMBRA,
        "vuelo": demo.VUELO_ACTUAL,
        "tipo_vuelo": demo.TIPO_VUELO_ACTUAL,
        "imagenes": sum(z["metricas"]["imagenes"] for z in demo.ZONAS),
        "n_zonas": len(demo.ZONAS),
        "total_hileras": total_hileras,
        "conteo": conteo,
        "alertas": alertas,
        "comparacion": demo.COMPARACION_VUELO_ANTERIOR,
        "ultimos_analisis": [zonas[c] for c in demo.ULTIMOS_ANALISIS],
        "malla": demo.MALLA,
    })


def zonas(request):
    zona = _zona(request.GET.get("zona", "")) or _zona(demo.ZONA_INICIAL)
    contexto = {"seccion": "zonas", "zona": zona}
    if request.GET.get("parcial"):
        return render(request, "interfaz/parciales/panel_zona.html", contexto)
    contexto.update({
        "casa_sombra": demo.CASA_SOMBRA,
        "vuelo": demo.VUELO_ACTUAL,
        "mapa": _mapa(zona["codigo"]),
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
    return Carga.objects.create(
        fecha_vuelo=datos["fecha_vuelo"],
        tipo=tipo,
        n_imagenes=len(archivos),
        carpeta=carpeta,
        zona=zona,
        hilera=hilera,
        sector=sector,
    )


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

    filas = [
        {
            "fecha_vuelo": c.fecha_vuelo,
            "tipo": c.get_tipo_display(),
            "ubicacion": c.ubicacion,
            "imagenes": c.n_imagenes,
            "cargado_el": c.cargado_el,
            "tono": TONO_CARGA[c.estado],
            "estado": c.get_estado_display(),
        }
        for c in Carga.objects.select_related("zona", "hilera", "sector")
    ]
    filas += [
        {
            **c,
            "tipo": Carga.Tipo(c["tipo"]).label,
            "tono": TONO_CARGA[c["estado"]],
            "estado": Carga.Estado(c["estado"]).label,
        }
        for c in demo.CARGAS_DEMO
    ]
    return render(request, "interfaz/cargas.html", {
        "seccion": "cargas",
        "form": form,
        "hay_zonas": Zona.objects.exists(),
        "filas": filas[:8],
        "total_cargas": demo.CARGAS_DEMO_TOTAL + len(filas) - len(demo.CARGAS_DEMO),
    })


def _grafico_historial():
    """Datos del gráfico de barras apiladas de Reportes (los dibuja Chart.js)."""
    historial = demo.HISTORIAL_ANOMALIAS
    return {
        "etiquetas": [formato_fecha(v["fecha"], "d b") for v in historial],
        "fechas": [formato_fecha(v["fecha"], "j \\d\\e F") for v in historial],
        "observacion": [v["observacion"] for v in historial],
        "accion": [v["accion"] for v in historial],
    }


def reportes(request):
    detalle = demo.DETALLE_HILERAS
    return render(request, "interfaz/reportes.html", {
        "seccion": "reportes",
        "grafico": _grafico_historial(),
        "desde": demo.HISTORIAL_ANOMALIAS[0]["fecha"],
        "hasta": demo.HISTORIAL_ANOMALIAS[-1]["fecha"],
        "detalle": detalle,
        "detalle_desde": min(d["fecha"] for d in detalle),
        "detalle_hasta": max(d["fecha"] for d in detalle),
        "detalle_total": demo.DETALLE_HILERAS_TOTAL,
    })
