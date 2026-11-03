import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Carga

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
TIF = b"II*\x00" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class PantallasTests(TestCase):
    def test_las_cuatro_pantallas_responden(self):
        for nombre in ("inicio", "zonas", "cargas", "reportes"):
            with self.subTest(nombre):
                self.assertEqual(self.client.get(reverse(f"interfaz:{nombre}")).status_code, 200)

    def test_inicio_enlaza_a_las_zonas_con_alerta(self):
        respuesta = self.client.get(reverse("interfaz:inicio"))
        self.assertContains(respuesta, "?zona=A-4")
        self.assertContains(respuesta, "21 de 24 hileras sin alertas")

    def test_zonas_muestra_la_zona_inicial(self):
        respuesta = self.client.get(reverse("interfaz:zonas"))
        self.assertContains(respuesta, "Zona B-3</h2>")

    def test_zonas_muestra_la_zona_pedida(self):
        respuesta = self.client.get(reverse("interfaz:zonas"), {"zona": "A-4"})
        self.assertContains(respuesta, "Zona A-4</h2>")
        self.assertContains(respuesta, 'data-zona="A-4" aria-label="Zona A-4 · Acción inmediata" aria-current="true"')

    def test_zonas_parcial_devuelve_solo_el_panel(self):
        respuesta = self.client.get(reverse("interfaz:zonas"), {"zona": "B-1", "parcial": "1"})
        self.assertContains(respuesta, "Zona B-1</h2>")
        self.assertContains(respuesta, "Hileras 1 a 6 · tramo sur")
        self.assertNotContains(respuesta, "<html")

    def test_zona_desconocida_usa_la_inicial(self):
        respuesta = self.client.get(reverse("interfaz:zonas"), {"zona": "Z-9"})
        self.assertContains(respuesta, "Zona B-3</h2>")


class CargasTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        ajuste = override_settings(MEDIA_ROOT=self.media)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

    def subir(self, *archivos, fecha="2026-10-12", tipo="interior", **extra):
        return self.client.post(
            reverse("interfaz:cargas"),
            {"fecha_vuelo": fecha, "tipo": tipo, "imagenes": list(archivos)},
            **extra,
        )

    def test_sube_jpg_y_tif(self):
        respuesta = self.subir(
            SimpleUploadedFile("vuelo_001.jpg", JPG),
            SimpleUploadedFile("vuelo_002.TIF", TIF),
            tipo="exterior",
        )
        self.assertRedirects(respuesta, reverse("interfaz:cargas"))
        carga = Carga.objects.get()
        self.assertEqual((carga.n_imagenes, carga.tipo), (2, "exterior"))
        guardados = sorted(p.name for p in (Path(self.media) / carga.carpeta).iterdir())
        self.assertEqual(guardados, ["vuelo_001.jpg", "vuelo_002.TIF"])

        tabla = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(tabla, "Exterior · malla")
        self.assertContains(tabla, "Por analizar")
        self.assertContains(tabla, "Mostrando 6 de 21 cargas.")

    def test_rechaza_png(self):
        respuesta = self.subir(SimpleUploadedFile("foto.png", PNG))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "foto.png: formato no permitido")
        self.assertFalse(Carga.objects.exists())

    def test_rechaza_extension_falsa(self):
        respuesta = self.subir(SimpleUploadedFile("falsa.jpg", PNG))
        self.assertContains(respuesta, "falsa.jpg: el contenido no es una imagen JPG o TIF")
        self.assertFalse(Carga.objects.exists())

    def test_exige_imagenes(self):
        respuesta = self.subir()
        self.assertContains(respuesta, "Elige al menos una imagen JPG o TIF.")

    def test_rechaza_fecha_futura(self):
        respuesta = self.subir(SimpleUploadedFile("a.jpg", JPG), fecha="2999-01-01")
        self.assertContains(respuesta, "La fecha del vuelo no puede ser futura.")

    def test_respuesta_json_para_xhr(self):
        cabecera = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        ok = self.subir(SimpleUploadedFile("a.jpg", JPG), **cabecera)
        self.assertEqual(ok.json(), {"ok": True, "url": reverse("interfaz:cargas")})
        error = self.subir(SimpleUploadedFile("a.png", PNG), **cabecera)
        self.assertEqual(error.status_code, 400)
        self.assertFalse(error.json()["ok"])
