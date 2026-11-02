from django.urls import path

from . import views

app_name = "interfaz"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("zonas/", views.zonas, name="zonas"),
    path("cargas/", views.cargas, name="cargas"),
    path("reportes/", views.reportes, name="reportes"),
]
