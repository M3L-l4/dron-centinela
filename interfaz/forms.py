from pathlib import Path

from django import forms
from django.utils import timezone

from .models import Carga

EXTENSIONES = {".jpg", ".jpeg", ".tif", ".tiff"}
# Primeros bytes de cada formato, para no confiar solo en la extensión.
FIRMAS = (b"\xff\xd8\xff", b"II*\x00", b"MM\x00*")
TAMANO_MAXIMO = 100 * 1024 * 1024  # 100 MB por archivo


class VariosArchivosInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class VariosArchivosField(forms.FileField):
    """Campo que acepta varios archivos (patrón de la documentación de Django)."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", VariosArchivosInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        limpiar = super().clean
        if isinstance(data, (list, tuple)):
            return [limpiar(d, initial) for d in data]
        return [limpiar(data, initial)] if data else []


def validar_imagen(archivo):
    """Devuelve el motivo del rechazo, o None si la imagen se acepta."""
    if Path(archivo.name).suffix.lower() not in EXTENSIONES:
        return "formato no permitido (solo JPG o TIF)"
    if archivo.size > TAMANO_MAXIMO:
        return "supera los 100 MB"
    inicio = archivo.read(4)
    archivo.seek(0)
    if not inicio.startswith(FIRMAS):
        return "el contenido no es una imagen JPG o TIF"
    return None


class CargaForm(forms.Form):
    fecha_vuelo = forms.DateField(
        label="Fecha del vuelo",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )
    tipo = forms.ChoiceField(
        label="Tipo de vuelo",
        choices=Carga.Tipo.choices,
        initial=Carga.Tipo.INTERIOR,
        widget=forms.RadioSelect,
    )
    imagenes = VariosArchivosField(
        label="Imágenes",
        required=False,
        widget=VariosArchivosInput(attrs={"accept": ".jpg,.jpeg,.tif,.tiff"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["fecha_vuelo"].initial = timezone.localdate
        self.fields["fecha_vuelo"].widget.attrs["max"] = timezone.localdate().isoformat()

    def clean_fecha_vuelo(self):
        fecha = self.cleaned_data["fecha_vuelo"]
        if fecha > timezone.localdate():
            raise forms.ValidationError("La fecha del vuelo no puede ser futura.")
        return fecha

    def clean_imagenes(self):
        archivos = self.cleaned_data["imagenes"]
        if not archivos:
            raise forms.ValidationError("Elige al menos una imagen JPG o TIF.")
        errores = []
        for archivo in archivos:
            motivo = validar_imagen(archivo)
            if motivo:
                errores.append(f"{archivo.name}: {motivo}.")
        if errores:
            raise forms.ValidationError(errores)
        return archivos
