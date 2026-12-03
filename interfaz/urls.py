from django.urls import path

from . import views

app_name = "interfaz"

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("zonas/", views.zonas, name="zonas"),
    path("zonas/<str:codigo>/imagenes/", views.zona_imagenes, name="zona_imagenes"),
    path("cargas/", views.cargas, name="cargas"),
    path("reportes/", views.reportes, name="reportes"),
    path("reportes/<slug:slug>/", views.reporte, name="reporte"),
    path("reportes/<slug:slug>/pdf/", views.reporte_pdf, name="reporte_pdf"),
    path("reportes/malla/danos/<int:pk>/reparado/", views.reporte_reparado, name="reporte_reparado"),
    path("malla/", views.malla, name="malla"),
    path("imagenes/<int:pk>/original/", views.imagen_original, name="imagen_original"),
    path("malla/danos/nuevo/", views.malla_marcar, name="malla_marcar"),
    path("malla/danos/<int:pk>/confirmar/", views.malla_confirmar, name="malla_confirmar"),
    path("malla/danos/<int:pk>/descartar/", views.malla_descartar, name="malla_descartar"),
    path("malla/sector/sin-danos/", views.malla_sin_danos, name="malla_sin_danos"),
]
