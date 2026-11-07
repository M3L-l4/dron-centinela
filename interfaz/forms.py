from pathlib import Path

from django import forms
from django.utils import timezone

from .models import Carga, Hilera, SectorMalla, Zona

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


class SelectHilera(forms.Select):
    """Select de hileras: cada opción lleva data-zona para el selector encadenado."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        hilera = getattr(value, "instance", None)
        if hilera is not None:
            opcion["attrs"]["data-zona"] = hilera.zona_id
        return opcion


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
    # Vuelo interior: zona obligatoria e hilera opcional. Vuelo exterior: sector.
    # La obligatoriedad depende del tipo, por eso se valida en clean().
    zona = forms.ModelChoiceField(
        label="Zona",
        queryset=Zona.objects.all(),
        required=False,
        empty_label="Elige una zona",
        widget=forms.Select(attrs={"class": "form-select ct-select-zona"}),
    )
    hilera = forms.ModelChoiceField(
        label="Hilera",
        queryset=Hilera.objects.select_related("zona"),
        required=False,
        empty_label="Todas las hileras de la zona",
        widget=SelectHilera(attrs={"class": "form-select ct-select-hilera"}),
    )
    sector = forms.ModelChoiceField(
        label="Sector de malla",
        queryset=SectorMalla.objects.all(),
        required=False,
        empty_label="Elige un sector",
        widget=forms.Select(attrs={"class": "form-select ct-select-sector"}),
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

    def full_clean(self):
        super().full_clean()
        # Estilo de validación de Bootstrap en los campos con errores.
        for nombre in self.errors:
            if nombre in self.fields:
                widget = self.fields[nombre].widget
                clases = widget.attrs.get("class", "")
                if "is-invalid" not in clases:
                    widget.attrs["class"] = f"{clases} is-invalid".strip()
                widget.attrs["aria-invalid"] = "true"

    def clean(self):
        datos = super().clean()
        tipo = datos.get("tipo")
        zona, hilera, sector = datos.get("zona"), datos.get("hilera"), datos.get("sector")
        if tipo == Carga.Tipo.INTERIOR:
            if not zona and "zona" not in self.errors:
                self.add_error("zona", "Elige la zona del vuelo.")
            elif hilera and zona and hilera.zona_id != zona.pk:
                self.add_error("hilera", f"La hilera {hilera.numero} no pertenece a la zona {zona}.")
            if sector:
                self.add_error("sector", "Un vuelo interior no lleva sector de malla.")
        elif tipo == Carga.Tipo.EXTERIOR:
            if not sector and "sector" not in self.errors:
                self.add_error("sector", "Elige el sector de la malla.")
            if zona:
                self.add_error("zona", "Un vuelo exterior no lleva zona ni hilera.")
            if hilera:
                self.add_error("hilera", "Un vuelo exterior no lleva zona ni hilera.")
        return datos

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
