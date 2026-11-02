from django.shortcuts import render

# Por ahora las pantallas muestran los datos de ejemplo del prototipo.
# Más adelante cada vista leerá sus datos de la base de datos.


def inicio(request):
    return render(request, "interfaz/inicio.html", {"seccion": "inicio"})


def zonas(request):
    return render(request, "interfaz/zonas.html", {"seccion": "zonas"})


def cargas(request):
    return render(request, "interfaz/cargas.html", {"seccion": "cargas"})


def reportes(request):
    return render(request, "interfaz/reportes.html", {"seccion": "reportes"})
