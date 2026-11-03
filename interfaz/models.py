from django.db import models


class Carga(models.Model):
    """Un grupo de fotografías subidas después de un vuelo del dron."""

    class Tipo(models.TextChoices):
        INTERIOR = "interior", "Interior · cultivo"
        EXTERIOR = "exterior", "Exterior · malla"

    class Estado(models.TextChoices):
        POR_ANALIZAR = "por_analizar", "Por analizar"
        ANALIZADO = "analizado", "Analizado"
        POR_REVISAR = "por_revisar", "Por revisar"
        REVISADO = "revisado", "Revisado"

    fecha_vuelo = models.DateField()
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    n_imagenes = models.PositiveIntegerField()
    cargado_el = models.DateTimeField(auto_now_add=True)
    estado = models.CharField(max_length=15, choices=Estado.choices, default=Estado.POR_ANALIZAR)
    # Carpeta dentro de MEDIA_ROOT donde quedaron las imágenes.
    carpeta = models.CharField(max_length=200)

    class Meta:
        ordering = ["-cargado_el"]

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.fecha_vuelo:%d/%m/%Y}"
