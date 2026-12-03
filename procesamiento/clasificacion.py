"""Clasificación de hileras contra la referencia de la propia jornada (umbrales.toml).

Sin umbrales absolutos de índice: varían durante el ciclo [P15] y sin panel no hay
reflectancia absoluta. Cada hilera se compara con las demás hileras de la jornada y,
si existe, con la jornada anterior neta de la tendencia global [P23].

Entrada por hilera (dict): clave, ndvi, ndre, gndvi, dano (%), valida (bool), motivo_invalida.
Salida por clave: {"nivel", "tipo_alerta", "motivo"}; nivel None = sin clasificar.
"""

import statistics

from .texto import decimal, umbral as u

VERDE, AMARILLO, ROJO = "VERDE", "AMARILLO", "ROJO"
GRAVEDAD = {VERDE: 0, AMARILLO: 1, ROJO: 2}
ENFERMEDAD, DEFICIENCIA, NINGUNA = "ENFERMEDAD", "DEFICIENCIA", "NINGUNA"


def percentil(valores, p):
    """Percentil con interpolación lineal (igual que numpy por defecto)."""
    orden = sorted(valores)
    if not orden:
        return None
    posicion = (len(orden) - 1) * p / 100
    bajo = int(posicion)
    alto = min(bajo + 1, len(orden) - 1)
    return orden[bajo] + (orden[alto] - orden[bajo]) * (posicion - bajo)


def z_robusto(valores, umbrales):
    """z = 0,6745·(x - mediana)/MAD, con piso de MAD [IH93]. Devuelve (z por valor, mediana, MAD)."""
    mediana = statistics.median(valores)
    mad = statistics.median(abs(v - mediana) for v in valores)
    piso = float(umbrales["piso_mad_frac"]) * abs(mediana)
    mad = max(mad, piso) or 1e-12
    constante = float(umbrales["constante"])
    return [constante * (v - mediana) / mad for v in valores], mediana, mad


def _nivel_menor(valor, observacion, accion):
    """Nivel para una regla que se activa cuando el valor es MENOR o igual que el umbral."""
    if valor is None:
        return VERDE
    if valor <= accion:
        return ROJO
    if valor <= observacion:
        return AMARILLO
    return VERDE


def _nivel_menor_estricto(valor, observacion, accion):
    if valor is None:
        return VERDE
    if valor < accion:
        return ROJO
    if valor < observacion:
        return AMARILLO
    return VERDE


def _nivel_mayor(valor, observacion, accion):
    if valor is None:
        return VERDE
    if valor >= accion:
        return ROJO
    if valor >= observacion:
        return AMARILLO
    return VERDE


def _r(valor):
    return None if valor is None else round(float(valor), 4)


def clasificar(hileras, anteriores, umbrales):
    """Clasifica las hileras de una jornada. `anteriores` = {clave: {"ndre", "gndvi"}} de la jornada previa."""
    anteriores = anteriores or {}
    validas = [h for h in hileras if h.get("valida") and h.get("ndre") is not None and h.get("gndvi") is not None]
    minimo = int(umbrales["referencia"]["min_hileras_validas"])
    salida = {}

    # Plausibilidad de la jornada.
    advertencias = []
    ndvis = [h["ndvi"] for h in validas if h.get("ndvi") is not None]
    if ndvis:
        ndvi_jornada = statistics.median(ndvis)
        p = umbrales["plausibilidad"]
        if not (float(p["ndvi_min"]) <= ndvi_jornada <= float(p["ndvi_max"])):
            advertencias.append(
                f"revisar calibración o máscara: NDVI mediano de la jornada {decimal(ndvi_jornada)} "
                f"fuera de {u(p['ndvi_min'])} a {u(p['ndvi_max'])}")

    for h in hileras:
        if not h.get("valida"):
            salida[h["clave"]] = {"nivel": None, "tipo_alerta": None, "motivo": {
                "resumen": h.get("motivo_invalida") or "datos insuficientes",
                "reglas": [], "advertencias": advertencias}}

    if len(validas) < minimo:
        # Sin referencia suficiente no se pueden comparar los índices entre hileras, pero el daño foliar
        # (% del dosel amarillo, café o seco en la RGB) no depende de la referencia: con él se clasifica igual,
        # dejando dicho que la comparación del verdor quedó pendiente.
        insuficiente = f"referencia insuficiente ({len(validas)} hileras válidas; se exigen {minimo})"
        for h in validas:
            salida[h["clave"]] = _solo_dano(h, umbrales, insuficiente, len(validas), advertencias)
        return salida

    z, mediana_ndre, mad = z_robusto([h["ndre"] for h in validas], umbrales["z_ndre"])
    suf = umbrales["suficiencia"]
    p90 = {i: percentil([h[i] for h in validas], float(suf["percentil"])) for i in ("ndre", "gndvi")}

    # Cambio frente a la jornada anterior, neto de la tendencia global.
    cocientes = {}
    for h in validas:
        previo = anteriores.get(h["clave"])
        if previo and previo.get("ndre"):
            cocientes[h["clave"]] = h["ndre"] / previo["ndre"]
    tendencia = statistics.median(cocientes.values()) if len(cocientes) >= minimo else None

    for h, z_h in zip(validas, z):
        reglas = []

        def regla(nombre, valor, nivel, umbral_txt):
            reglas.append({"regla": nombre, "valor": _r(valor), "nivel": nivel, "umbrales": umbral_txt})

        zu = umbrales["z_ndre"]
        regla("z robusto NDRE", z_h, _nivel_menor(z_h, float(zu["observacion"]), float(zu["accion"])),
              f"≤ {u(zu['observacion'])} observación; ≤ {u(zu['accion'])} acción")
        for indice in ("ndre", "gndvi"):
            valor = h[indice] / p90[indice] if p90[indice] else None
            regla(f"suficiencia {indice.upper()}", valor,
                  _nivel_menor_estricto(valor, float(suf["observacion"]), float(suf["accion"])),
                  f"< {u(suf['observacion'])} observación; < {u(suf['accion'])} acción")
        if tendencia and h["clave"] in cocientes:
            cu = umbrales["cambio"]
            neto = cocientes[h["clave"]] / tendencia
            regla("cambio NDRE neto de tendencia", neto,
                  _nivel_menor_estricto(neto, float(cu["observacion"]), float(cu["accion"])),
                  f"< {u(cu['observacion'])} observación; < {u(cu['accion'])} acción")
        du = umbrales["dano_foliar"]
        regla("daño foliar %", h.get("dano") or 0.0,
              _nivel_mayor(h.get("dano") or 0.0, float(du["observacion"]), float(du["accion"])),
              f"≥ {u(du['observacion'])} observación; ≥ {u(du['accion'])} acción")

        nivel = max((r["nivel"] for r in reglas), key=GRAVEDAD.get)
        activas = [r for r in reglas if r["nivel"] != VERDE]
        dano_activo = any(r["regla"] == "daño foliar %" for r in activas)
        if nivel == VERDE:
            tipo = NINGUNA
        elif dano_activo or h.get("manchas"):
            tipo = ENFERMEDAD
        else:
            tipo = DEFICIENCIA
        salida[h["clave"]] = {"nivel": nivel, "tipo_alerta": tipo, "motivo": {
            "resumen": _resumen(tipo, activas),
            "reglas": reglas,
            "activadas": [r["regla"] for r in activas],
            "referencia": {"hileras_validas": len(validas), "mediana_ndre": _r(mediana_ndre), "mad_ndre": _r(mad),
                           "p90_ndre": _r(p90["ndre"]), "p90_gndvi": _r(p90["gndvi"]),
                           "tendencia_ndre": _r(tendencia)},
            "advertencias": advertencias,
        }}
    return salida


def _solo_dano(h, umbrales, insuficiente, n_validas, advertencias):
    """Clasificación con la referencia limitada: solo la regla de daño foliar, que es absoluta."""
    if h.get("dano") is None:
        return {"nivel": None, "tipo_alerta": None, "motivo": {
            "resumen": insuficiente + "; sin daño foliar medido (falta la RGB alineada)",
            "reglas": [], "advertencias": advertencias}}
    du = umbrales["dano_foliar"]
    nivel = _nivel_mayor(h["dano"], float(du["observacion"]), float(du["accion"]))
    reglas = [{"regla": "daño foliar %", "valor": _r(h["dano"]), "nivel": nivel,
               "umbrales": f"≥ {u(du['observacion'])} observación; ≥ {u(du['accion'])} acción"}]
    activas = [r for r in reglas if r["nivel"] != VERDE]
    tipo = NINGUNA if nivel == VERDE else ENFERMEDAD
    return {"nivel": nivel, "tipo_alerta": tipo, "motivo": {
        "resumen": f"{_resumen(tipo, activas)} · solo daño foliar: {insuficiente}",
        "reglas": reglas,
        "activadas": [r["regla"] for r in activas],
        "referencia": {"hileras_validas": n_validas},
        "referencia_limitada": True,
        "advertencias": advertencias,
    }}


def _resumen(tipo, activas):
    if tipo == NINGUNA:
        return "sin reglas activadas"
    causa = "posible enfermedad" if tipo == ENFERMEDAD else "posible deficiencia nutricional"
    return f"{causa} (por revisar): " + ", ".join(r["regla"] for r in activas)
