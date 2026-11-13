"""Formato de números para el texto que ve el usuario: decimales con coma (0,471)."""


def decimal(valor, cifras=2):
    """0.4712 -> "0,47". None -> "—"."""
    if valor is None:
        return "—"
    return f"{valor:.{cifras}f}".replace(".", ",")


def rango(valores, cifras=2):
    """[0.47, 0.66] -> "0,47 a 0,66"; un solo valor -> "0,47"."""
    valores = [v for v in valores if v is not None]
    if not valores:
        return "—"
    menor, mayor = min(valores), max(valores)
    if round(menor, cifras) == round(mayor, cifras):
        return decimal(menor, cifras)
    return f"{decimal(menor, cifras)} a {decimal(mayor, cifras)}"


def umbral(valor):
    """Umbral de configuración tal como se escribió, con coma: -2.0 -> "-2", 0.85 -> "0,85"."""
    return f"{float(valor):g}".replace(".", ",")
