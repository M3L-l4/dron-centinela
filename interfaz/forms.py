import re
from pathlib import Path

from django import forms
from django.utils import timezone

from procesamiento.config import cargar_config

from .models import Carga, DanoMalla, Hilera, Imagen, SectorMalla, Vuelo, Zona

EXTENSIONES = {".jpg", ".jpeg", ".tif", ".tiff"}
# Primeros bytes de cada formato, para no confiar solo en la extensión.
FIRMAS = (b"\xff\xd8\xff", b"II*\x00", b"MM\x00*")
# Fotos que no son del dron (celular o cámara común).
EXTENSIONES_COMUNES = {".jpg", ".jpeg", ".png"}
FIRMAS_COMUNES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")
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


class CasillaMarcadaPorDefecto(forms.CheckboxInput):
    """Casilla que vale True si el formulario no la envía. La plantilla pone antes un campo oculto
    con "false", para que una casilla desmarcada sí llegue (y gane la casilla si está marcada)."""

    def value_from_datadict(self, data, files, name):
        if name not in data:
            return True
        valores = data.getlist(name) if hasattr(data, "getlist") else [data[name]]
        return super().value_from_datadict({name: valores[-1]}, files, name)


class SelectHilera(forms.Select):
    """Select de hileras: cada opción lleva data-zona para el selector encadenado."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        hilera = getattr(value, "instance", None)
        if hilera is not None:
            opcion["attrs"]["data-zona"] = hilera.zona_id
        return opcion


def validar_imagen(archivo, dron=True):
    """Devuelve el motivo del rechazo, o None si la imagen se acepta.

    Del dron: JPG o TIF. Sin dron (celular o cámara común): JPG o PNG."""
    extensiones, firmas, formatos = ((EXTENSIONES, FIRMAS, "JPG o TIF") if dron
                                     else (EXTENSIONES_COMUNES, FIRMAS_COMUNES, "JPG o PNG"))
    if Path(archivo.name).suffix.lower() not in extensiones:
        return f"formato no permitido (solo {formatos})"
    if archivo.size > TAMANO_MAXIMO:
        return "supera los 100 MB"
    inicio = archivo.read(8)
    archivo.seek(0)
    if not inicio.startswith(firmas):
        return f"el contenido no es una imagen {formatos}"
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
    # Vuelo interior: zona e hilera obligatorias (el análisis toma la franja central de cada foto como la
    # hilera de la carga; sin hilera no se puede clasificar). Vuelo exterior: sector.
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
        empty_label="Elige una hilera",
        widget=SelectHilera(attrs={"class": "form-select ct-select-hilera"}),
    )
    sector = forms.ModelChoiceField(
        label="Sector de malla",
        queryset=SectorMalla.objects.all(),
        required=False,
        empty_label="Elige un sector",
        widget=forms.Select(attrs={"class": "form-select ct-select-sector"}),
    )
    # Va antes de `imagenes`: clean_imagenes depende de él. Si no se envía, se asume dron.
    es_captura_dron = forms.BooleanField(
        label="Fotos tomadas con el dron",
        required=False,
        initial=True,
        widget=CasillaMarcadaPorDefecto(attrs={"class": "form-check-input"}),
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
            elif not hilera and "hilera" not in self.errors:
                self.add_error("hilera", "Elige la hilera del vuelo.")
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
        dron = self.cleaned_data.get("es_captura_dron", True)
        if not archivos:
            raise forms.ValidationError(f"Elige al menos una imagen {'JPG o TIF' if dron else 'JPG o PNG'}.")
        errores = []
        for archivo in archivos:
            motivo = validar_imagen(archivo, dron)
            if motivo:
                errores.append(f"{archivo.name}: {motivo}.")
        if errores:
            raise forms.ValidationError(errores)
        if dron:
            patron = re.compile(cargar_config()["nombres"]["disparo"], re.IGNORECASE)
            if not any(patron.match(a.name) for a in archivos):
                raise forms.ValidationError(
                    "Ninguna foto tiene el nombre que pone el dron (por ejemplo DJI_20260910152425_0001_D.JPG). "
                    "Si no son fotos del dron, desmarca «Fotos tomadas con el dron».")
        return archivos


TAMANO_MINIMO_REGION = 0.005  # 0,5 % del lado de la foto


class DanoManualForm(forms.Form):
    """Rotura marcada a mano por el operador sobre una foto de un vuelo exterior procesado."""

    imagen = forms.ModelChoiceField(
        queryset=Imagen.objects.filter(banda=Imagen.Banda.RGB, sector__isnull=False,
                                       vuelo__tipo=Vuelo.Tipo.EXTERIOR, vuelo__estado=Vuelo.Estado.PROCESADO),
        error_messages={"invalid_choice": "La foto no pertenece a un vuelo exterior procesado.",
                        "required": "Falta la foto."},
    )
    x = forms.FloatField(min_value=0, max_value=1)
    y = forms.FloatField(min_value=0, max_value=1)
    w = forms.FloatField(min_value=TAMANO_MINIMO_REGION, max_value=1)
    h = forms.FloatField(min_value=TAMANO_MINIMO_REGION, max_value=1)
    severidad = forms.ChoiceField(
        label="Severidad", choices=DanoMalla.Severidad.choices,
        error_messages={"required": "Elige la severidad.",
                        "invalid_choice": "La severidad debe ser leve, moderada o grave."},
    )
    nota = forms.CharField(label="Nota", required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 2}))

    def clean(self):
        datos = super().clean()
        if any(campo in self.errors for campo in ("x", "y", "w", "h")):
            # Un solo mensaje para la región, en lugar de uno por coordenada.
            for campo in ("x", "y", "w", "h"):
                self.errors.pop(campo, None)
            raise forms.ValidationError("Dibuja un rectángulo sobre la foto (la región no es válida).")
        x, y, w, h = (datos.get(c) for c in ("x", "y", "w", "h"))
        if None not in (x, y, w, h) and (x + w > 1.0001 or y + h > 1.0001):
            raise forms.ValidationError("El rectángulo se sale de la foto.")
        return datos

    def region(self):
        d = self.cleaned_data
        return {k: round(min(d[k], 1.0), 4) for k in ("x", "y", "w", "h")}
