from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

HILERAS_TOTALES = 24


class Zona(models.Model):
    """Una de las 8 zonas de la casa sombra: A-1 a A-4 (tramo norte) y B-1 a B-4 (tramo sur)."""

    numero = models.PositiveSmallIntegerField(unique=True)
    nombre = models.CharField(max_length=10, unique=True)

    class Meta:
        ordering = ["numero"]

    def __str__(self):
        return self.nombre

    @property
    def tramo(self):
        return Hilera.Tramo.NORTE if self.nombre.startswith("A") else Hilera.Tramo.SUR


class Hilera(models.Model):
    """El tramo norte o sur de una de las 24 hileras de cultivo."""

    class Tramo(models.TextChoices):
        NORTE = "N", "Norte"
        SUR = "S", "Sur"

    codigo = models.CharField(max_length=10, unique=True)
    numero = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(HILERAS_TOTALES)],
    )
    tramo = models.CharField(max_length=1, choices=Tramo.choices)
    zona = models.ForeignKey(Zona, on_delete=models.PROTECT, related_name="hileras")

    class Meta:
        ordering = ["zona__numero", "numero"]
        constraints = [
            models.UniqueConstraint(fields=["numero", "tramo"], name="hilera_numero_tramo_unico"),
            models.CheckConstraint(
                condition=models.Q(numero__gte=1, numero__lte=HILERAS_TOTALES),
                name="hilera_numero_1_a_24",
            ),
        ]

    def __str__(self):
        return f"Hilera {self.numero}"


class SectorMalla(models.Model):
    """Paño del techo o lateral de la malla antiáfido que se revisa en vuelos exteriores."""

    class Tipo(models.TextChoices):
        TECHO = "TECHO", "Techo"
        LATERAL = "LATERAL", "Lateral"

    codigo = models.CharField(max_length=20, unique=True)
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    descripcion = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["tipo", "codigo"]
        verbose_name = "sector de malla"
        verbose_name_plural = "sectores de malla"

    def __str__(self):
        return self.codigo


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
    # Vuelo interior: zona y, si se conoce, hilera. Sin hilera, la asignación
    # a hileras queda pendiente para el procesamiento. Vuelo exterior: sector.
    zona = models.ForeignKey(Zona, null=True, blank=True, on_delete=models.SET_NULL, related_name="cargas")
    hilera = models.ForeignKey(Hilera, null=True, blank=True, on_delete=models.SET_NULL, related_name="cargas")
    sector = models.ForeignKey(SectorMalla, null=True, blank=True, on_delete=models.SET_NULL, related_name="cargas")

    class Meta:
        ordering = ["-cargado_el"]

    def __str__(self):
        return f"{self.get_tipo_display()} · {self.fecha_vuelo:%d/%m/%Y}"

    @property
    def ubicacion(self):
        """Texto de la columna "Zona / Hilera": "B-3 · Hilera 15", "B-3 · Todas" o el sector."""
        if self.sector_id:
            return self.sector.codigo
        if self.zona_id:
            return f"{self.zona} · {self.hilera if self.hilera_id else 'Todas'}"
        return "—"
