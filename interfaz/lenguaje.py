"""Los resultados del cultivo en palabras simples, para quien lee los reportes sin saber de índices.

Las reglas de clasificación (procesamiento/clasificacion.py) comparan cada hilera con las demás hileras del mismo
día. Aquí se cuentan como lo que se vería en la planta: hojas menos verdes, hojas amarillas o secas, manchas. No se
inventan diagnósticos que las cámaras no pueden dar: la causa siempre va como "puede ser" y para revisar en terreno.
"""

from .models import ResultadoHilera

QUE_HACER = {
    "danger": "Revisar hoy en terreno.",
    "warn": "Revisar en la próxima ronda.",
    "ok": "Nada que hacer.",
    "sin": "Volver a fotografiar en el próximo vuelo.",
}

CAUSA_SIMPLE = {
    ResultadoHilera.TipoAlerta.DEFICIENCIA: "Puede faltar abono o riego",
    ResultadoHilera.TipoAlerta.ENFERMEDAD: "Puede ser una enfermedad o plaga en las hojas",
}

# Nombre de cada problema en el reporte de tendencia.
PROBLEMA = {
    ResultadoHilera.TipoAlerta.DEFICIENCIA: "Falta de abono o riego (posible)",
    ResultadoHilera.TipoAlerta.ENFERMEDAD: "Enfermedad o plaga (posible)",
    "NINGUNA": "Sin causa clara",
}

# Cómo se llama cada índice en los reportes, y qué mide.
INDICE = {
    "ndvi": {"nombre": "Vigor de la planta", "sigla": "NDVI",
             "explicacion": "cuánta hoja sana tiene la planta"},
    "ndre": {"nombre": "Verdor de las hojas", "sigla": "NDRE",
             "explicacion": "qué tan verdes están las hojas por dentro; baja antes de que se note a simple vista"},
}


def _plural(n, singular, plural):
    return singular if n == 1 else plural


def manchas_visibles(resultado):
    """Recuadros de manchas que vale la pena mostrar: solo si el daño foliar llegó al umbral de
    observación. Por debajo, lo marcado son puntos sueltos (brillos en frutos, cicatrices de poda en
    tallos) y contradiría el "no se ven hojas amarillas, cafés ni secas"."""
    motivo = resultado.motivo or {}
    if "daño foliar %" not in motivo.get("activadas", []):
        return []
    return motivo.get("regiones", [])


def observaciones(resultado):
    """Lo que se vio en la hilera, en frases cortas. Una hilera normal devuelve una sola frase."""
    if resultado.nivel is None:
        return [sin_clasificar(resultado)]
    activadas = resultado.motivo.get("activadas", [])
    frases = []
    if any(a.startswith(("z robusto NDRE", "suficiencia")) for a in activadas):
        frases.append("Las hojas están menos verdes que en el resto de las hileras.")
    if any(a.startswith("cambio NDRE") for a in activadas):
        frases.append("Perdieron verdor desde el vuelo anterior, más que el resto de la casa sombra.")
    if "daño foliar %" in activadas:
        dano = resultado.dano_foliar_pct
        texto = f"Cerca del {round(dano)} %" if dano else "Una parte"
        frases.append(f"{texto} de las hojas se ve amarillo, café o seco.")
    regiones = len(manchas_visibles(resultado))
    if regiones:
        frases.append(f"Se {_plural(regiones, 'marcó', 'marcaron')} {regiones} "
                      f"{_plural(regiones, 'zona', 'zonas')} con manchas en la foto.")
    limitada = resultado.motivo.get("referencia_limitada")
    if not frases:
        if limitada:
            frases.append("No se ven hojas amarillas, cafés ni secas.")
        else:
            frases.append("Se ve igual que el resto de las hileras." if resultado.nivel == ResultadoHilera.Nivel.VERDE
                          else "Se ve distinta al resto de las hileras.")
    if limitada:
        frases.append("Solo se revisó el daño visible en las hojas: para comparar su verdor con otras hileras "
                      "hacen falta al menos 6 hileras fotografiadas el mismo día.")
    return frases


def causa(resultado):
    if resultado.nivel in (None, ResultadoHilera.Nivel.VERDE):
        return ""
    return CAUSA_SIMPLE.get(resultado.tipo_alerta, "")


def sin_clasificar(resultado):
    """Por qué no se pudo revisar una hilera, sin hablar de bandas ni de alineación."""
    motivo = resultado.motivo
    if motivo.get("sin_dron"):
        return "Las fotos no son de la cámara del dron, así que no se pudo medir el estado de las hojas."
    if motivo.get("disparos_excluidos"):
        return "Las fotos de esta hilera salieron movidas o no calzaron entre sí, así que no se pudo analizar."
    if "referencia insuficiente" in motivo.get("resumen", ""):
        return "Ese día se fotografiaron muy pocas hileras para poder compararlas entre sí."
    return "No hubo fotos suficientes para analizar esta hilera."


def explicar(resultado, nivel):
    """Todo lo que muestra una fila del reporte: qué se vio, la causa posible y qué hacer."""
    return {"observaciones": observaciones(resultado), "causa": causa(resultado), "que_hacer": QUE_HACER[nivel]}
