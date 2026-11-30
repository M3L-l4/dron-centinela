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


# Análisis de las imágenes del dron (ER del informe)

class Vuelo(models.Model):
    """Un vuelo, tal como llega en una Carga. Se procesa solo al subirlo (servicios/automatico.py)."""

    class Tipo(models.TextChoices):
        INTERIOR = "INTERIOR", "Interior · cultivo"
        EXTERIOR = "EXTERIOR", "Exterior · malla"

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        PROCESANDO = "PROCESANDO", "Procesando"
        PROCESADO = "PROCESADO", "Procesado"
        ERROR = "ERROR", "Error"

    carga = models.OneToOneField(Carga, null=True, blank=True, on_delete=models.CASCADE, related_name="vuelo")
    fecha = models.DateField()
    tipo = models.CharField(max_length=10, choices=Tipo.choices)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    mensaje_error = models.TextField(blank=True)
    cargado_en = models.DateTimeField(auto_now_add=True)
    procesado_en = models.DateTimeField(null=True, blank=True)
    # Carpeta con los archivos originales (absoluta, o MEDIA_ROOT/carpeta en la carga web).
    carpeta_origen = models.CharField(max_length=500, blank=True)
    # Rutas de los archivos PPK y MRK de la misión. Se guardan sin procesarlos.
    archivos_posicionamiento = models.JSONField(default=list, blank=True)
    sintetico = models.BooleanField(default=False)
    # False si las fotos no vienen del dron (celular o cámara común): cada imagen es un disparo RGB,
    # sin bandas multiespectrales. En malla se revisan igual; en cultivo la hilera queda sin clasificar.
    es_captura_dron = models.BooleanField("Fotos tomadas con el dron", default=True)
    # Umbral ECC (config.toml, [alineacion] umbral_ecc) con que se procesó el vuelo interior.
    umbral_ecc = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["-fecha", "-cargado_en"]

    def __str__(self):
        return f"Vuelo {self.get_tipo_display()} · {self.fecha:%d/%m/%Y}"

    @property
    def n_disparos(self):
        return self.imagenes.values("num_disparo").distinct().count()


class Imagen(models.Model):
    """Un archivo de un disparo: la RGB, la previsualización F o una banda multiespectral."""

    class Banda(models.TextChoices):
        RGB = "RGB", "RGB"
        F = "F", "Falso color (previsualización)"
        G = "G", "Verde"
        R = "R", "Rojo"
        RE = "RE", "Borde rojo"
        NIR = "NIR", "Infrarrojo cercano"

    vuelo = models.ForeignKey(Vuelo, on_delete=models.CASCADE, related_name="imagenes")
    zona = models.ForeignKey(Zona, null=True, blank=True, on_delete=models.SET_NULL, related_name="imagenes")
    hilera = models.ForeignKey(Hilera, null=True, blank=True, on_delete=models.SET_NULL, related_name="imagenes")
    sector = models.ForeignKey(SectorMalla, null=True, blank=True, on_delete=models.SET_NULL, related_name="imagenes")
    num_disparo = models.PositiveIntegerField()
    banda = models.CharField(max_length=3, choices=Banda.choices)
    tomada_en = models.DateTimeField(null=True, blank=True)
    ruta_original = models.CharField(max_length=500)
    ruta_miniatura = models.CharField(max_length=500, blank=True)
    revisada_en = models.DateTimeField(null=True, blank=True)
    # Correlación ECC de la alineación (bandas G, RE y NIR respecto de R; RGB respecto de G).
    calidad_alineacion = models.FloatField(null=True, blank=True)
    # Solo en la fila RGB: cobertura, percentiles de índices, confiable y motivo del disparo.
    metricas = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["vuelo", "num_disparo", "banda"]
        verbose_name_plural = "imágenes"
        constraints = [
            models.UniqueConstraint(fields=["vuelo", "num_disparo", "banda"], name="imagen_disparo_banda_unica"),
        ]

    def __str__(self):
        return f"Disparo {self.num_disparo} · {self.banda}"


class ResultadoHilera(models.Model):
    """Resultado del análisis de un tramo de hilera en un vuelo."""

    class Nivel(models.TextChoices):
        VERDE = "VERDE", "Normal"
        AMARILLO = "AMARILLO", "Observación"
        ROJO = "ROJO", "Acción inmediata"

    class TipoAlerta(models.TextChoices):
        ENFERMEDAD = "ENFERMEDAD", "Posible enfermedad"
        DEFICIENCIA = "DEFICIENCIA", "Posible deficiencia nutricional"
        NINGUNA = "NINGUNA", "Ninguna"

    class Calibracion(models.TextChoices):
        RELATIVA = "RELATIVA", "Relativa"
        COMPLETA = "COMPLETA", "Completa"

    vuelo = models.ForeignKey(Vuelo, on_delete=models.CASCADE, related_name="resultados")
    hilera = models.ForeignKey(Hilera, on_delete=models.PROTECT, related_name="resultados")
    imagen_ref = models.ForeignKey(Imagen, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    ndvi = models.FloatField(null=True, blank=True)
    ndre = models.FloatField(null=True, blank=True)
    gndvi = models.FloatField(null=True, blank=True)
    # Nulo = sin clasificar (datos o referencia insuficientes); nunca se asume verde.
    nivel = models.CharField(max_length=10, choices=Nivel.choices, null=True, blank=True)
    tipo_alerta = models.CharField(max_length=12, choices=TipoAlerta.choices, null=True, blank=True)
    dano_foliar_pct = models.FloatField(null=True, blank=True)
    cobertura_pct = models.FloatField(null=True, blank=True)
    n_disparos = models.PositiveIntegerField(default=0)
    calibracion = models.CharField(max_length=10, choices=Calibracion.choices, default=Calibracion.RELATIVA)
    motivo = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["vuelo", "hilera"]
        verbose_name = "resultado de hilera"
        verbose_name_plural = "resultados de hilera"
        constraints = [
            models.UniqueConstraint(fields=["vuelo", "hilera"], name="resultado_vuelo_hilera_unico"),
        ]

    def __str__(self):
        return f"{self.hilera} · {self.vuelo.fecha:%d/%m/%Y}"


class DanoMalla(models.Model):
    """Posible rotura de la malla antiáfido marcada sobre una imagen de un vuelo exterior."""

    class Severidad(models.TextChoices):
        LEVE = "LEVE", "Leve"
        MODERADA = "MODERADA", "Moderada"
        GRAVE = "GRAVE", "Grave"

    class Origen(models.TextChoices):
        AUTOMATICO = "AUTOMATICO", "Automático"
        MANUAL = "MANUAL", "Manual"

    class Estado(models.TextChoices):
        PENDIENTE = "PENDIENTE", "Pendiente"
        CONFIRMADO = "CONFIRMADO", "Confirmado"
        DESCARTADO = "DESCARTADO", "Descartado"

    imagen = models.ForeignKey(Imagen, on_delete=models.CASCADE, related_name="danos_malla")
    # Recuadro normalizado 0 a 1: {"x", "y", "w", "h"}.
    region = models.JSONField()
    severidad = models.CharField(max_length=10, choices=Severidad.choices)
    origen = models.CharField(max_length=10, choices=Origen.choices)
    confianza = models.FloatField(null=True, blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.PENDIENTE)
    nota = models.TextField(blank=True)
    marcado_en = models.DateTimeField(auto_now_add=True)
    # Cuándo se marcó como reparada en el reporte operativo de malla (nulo = sin reparar).
    reparado_en = models.DateTimeField("Reparado el", null=True, blank=True)

    class Meta:
        ordering = ["-marcado_en"]
        verbose_name = "daño de malla"
        verbose_name_plural = "daños de malla"

    def __str__(self):
        return f"{self.get_severidad_display()} · {self.imagen}"
