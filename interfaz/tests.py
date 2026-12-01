import shutil
import tempfile
from io import StringIO
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from . import datos_demo
from .models import Carga, Hilera, SectorMalla, Zona

JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
TIF = b"II*\x00" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
# Nombres que pone el dron: si al menos una foto lo tiene, la carga se trata como del dron.
DJI_JPG = "DJI_20261012101010_0001_D.JPG"
DJI_TIF = "DJI_20261012101010_0001_MS_R.TIF"


def cargar_demo():
    salida = StringIO()
    call_command("cargar_demo", stdout=salida)
    return salida.getvalue()


class ModelosTests(TestCase):
    def setUp(self):
        self.zona = Zona.objects.create(numero=7, nombre="B-3")
        self.hilera = Hilera.objects.create(codigo="H15-S", numero=15, tramo="S", zona=self.zona)

    def test_zona_numero_y_nombre_unicos(self):
        for datos in ({"numero": 7, "nombre": "X-1"}, {"numero": 99, "nombre": "B-3"}):
            with self.subTest(datos), self.assertRaises(IntegrityError), transaction.atomic():
                Zona.objects.create(**datos)

    def test_zona_tramo_segun_nombre(self):
        self.assertEqual(self.zona.tramo, "S")
        self.assertEqual(Zona(numero=1, nombre="A-1").tramo, "N")

    def test_hilera_codigo_unico(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Hilera.objects.create(codigo="H15-S", numero=16, tramo="S", zona=self.zona)

    def test_hilera_numero_y_tramo_unicos(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Hilera.objects.create(codigo="OTRA", numero=15, tramo="S", zona=self.zona)
        # El mismo número en el otro tramo sí se permite.
        Hilera.objects.create(codigo="H15-N", numero=15, tramo="N", zona=Zona.objects.create(numero=3, nombre="A-3"))

    def test_hilera_numero_entre_1_y_24(self):
        for numero in (0, 25):
            with self.subTest(numero), self.assertRaises(ValidationError):
                Hilera(codigo=f"H{numero}", numero=numero, tramo="N", zona=self.zona).full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Hilera.objects.create(codigo="H25-N", numero=25, tramo="N", zona=self.zona)

    def test_hilera_tramo_solo_n_o_s(self):
        with self.assertRaises(ValidationError):
            Hilera(codigo="H01-X", numero=1, tramo="X", zona=self.zona).full_clean()

    def test_sector_codigo_unico(self):
        SectorMalla.objects.create(codigo="TECHO-1", tipo="TECHO")
        with self.assertRaises(IntegrityError), transaction.atomic():
            SectorMalla.objects.create(codigo="TECHO-1", tipo="LATERAL")

    def test_ubicacion_de_la_carga(self):
        sector = SectorMalla.objects.create(codigo="TECHO-3", tipo="TECHO")
        base = {"fecha_vuelo": "2026-10-12", "n_imagenes": 1, "carpeta": "x"}
        casos = [
            (Carga(tipo="interior", zona=self.zona, hilera=self.hilera, **base), "B-3 · Hilera 15"),
            (Carga(tipo="interior", zona=self.zona, **base), "B-3 · Todas"),
            (Carga(tipo="exterior", sector=sector, **base), "TECHO-3"),
            (Carga(tipo="interior", **base), "—"),
        ]
        for carga, esperado in casos:
            with self.subTest(esperado):
                self.assertEqual(carga.ubicacion, esperado)

    def test_carga_sin_ubicacion_sigue_siendo_valida(self):
        carga = Carga.objects.create(fecha_vuelo="2026-10-12", tipo="interior", n_imagenes=3, carpeta="cargas/antigua")
        carga.full_clean()
        self.assertIsNone(carga.zona)


class CargarDemoTests(TestCase):
    def test_crea_zonas_hileras_y_sectores(self):
        cargar_demo()
        self.assertEqual(Zona.objects.count(), 8)
        self.assertEqual(Hilera.objects.count(), 48)
        self.assertEqual(SectorMalla.objects.count(), 10)

    def test_no_duplica_al_ejecutarse_dos_veces(self):
        cargar_demo()
        salida = cargar_demo()
        self.assertEqual((Zona.objects.count(), Hilera.objects.count(), SectorMalla.objects.count()), (8, 48, 10))
        self.assertIn("Zonas: 0 creadas", salida)
        self.assertIn("Hileras: 0 creadas", salida)
        self.assertIn("Sectores: 0 creados", salida)

    def test_nombres_iguales_a_datos_demo(self):
        cargar_demo()
        self.assertEqual(
            list(Zona.objects.values_list("nombre", flat=True)),
            [z["codigo"] for z in datos_demo.ZONAS],
        )

    def test_hileras_por_zona_y_tramo(self):
        cargar_demo()
        a3 = Zona.objects.get(nombre="A-3")
        self.assertEqual(list(a3.hileras.values_list("codigo", flat=True)), [f"H{n}-N" for n in range(13, 19)])
        b1 = Zona.objects.get(nombre="B-1")
        self.assertEqual(list(b1.hileras.values_list("codigo", flat=True)), [f"H0{n}-S" for n in range(1, 7)])
        for zona in Zona.objects.all():
            with self.subTest(zona.nombre):
                self.assertEqual(zona.hileras.count(), 6)
                self.assertEqual(set(zona.hileras.values_list("tramo", flat=True)), {zona.tramo})
        self.assertEqual(Hilera.objects.filter(tramo="N").count(), 24)
        self.assertEqual(Hilera.objects.filter(tramo="S").count(), 24)

    def test_sectores_de_malla(self):
        cargar_demo()
        self.assertEqual(
            sorted(SectorMalla.objects.values_list("codigo", flat=True)),
            sorted([f"TECHO-{n}" for n in range(1, 7)] + ["LATERAL-N", "LATERAL-S", "LATERAL-E", "LATERAL-O"]),
        )
        self.assertEqual(SectorMalla.objects.filter(tipo="TECHO").count(), 6)
        self.assertEqual(SectorMalla.objects.filter(tipo="LATERAL").count(), 4)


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
        self.assertContains(respuesta, "Hileras 1 a 6 · Tramo sur")
        self.assertNotContains(respuesta, "<html")

    def test_zona_desconocida_usa_la_inicial(self):
        respuesta = self.client.get(reverse("interfaz:zonas"), {"zona": "Z-9"})
        self.assertContains(respuesta, "Zona B-3</h2>")

    def test_las_pantallas_cargan_bootstrap_local(self):
        for nombre in ("inicio", "zonas", "cargas", "reportes"):
            with self.subTest(nombre):
                respuesta = self.client.get(reverse(f"interfaz:{nombre}"))
                self.assertContains(respuesta, "/static/interfaz/vendor/bootstrap/bootstrap.min.css")
                self.assertContains(respuesta, "/static/interfaz/vendor/bootstrap/bootstrap.bundle.min.js")
                self.assertNotContains(respuesta, "https://")


class AnalisisSinVuelosTests(TestCase):
    def test_la_pestana_se_llama_analisis_y_usa_solo_datos_reales(self):
        respuesta = self.client.get(reverse("interfaz:reportes"))
        self.assertContains(respuesta, "<span>Análisis</span></a>", html=False)
        self.assertNotContains(respuesta, "<span>Reportes</span>", html=False)
        self.assertContains(respuesta, '<h1 class="ct-page-title">Análisis</h1>', html=False)
        self.assertIsNone(respuesta.context["cultivo"])
        self.assertContains(respuesta, "Todavía no hay vuelos interiores procesados")
        self.assertNotContains(respuesta, "chart.umd.min.js")


class CargasTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        ajuste = override_settings(MEDIA_ROOT=self.media)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        cargar_demo()
        self.b3 = Zona.objects.get(nombre="B-3")
        self.h15_s = Hilera.objects.get(codigo="H15-S")
        self.techo3 = SectorMalla.objects.get(codigo="TECHO-3")

    def subir(self, *archivos, fecha="2026-10-12", tipo="interior", ubicacion=None, **extra):
        if ubicacion is None:
            ubicacion = {"zona": self.b3.pk, "hilera": self.h15_s.pk} if tipo == "interior" else {"sector": self.techo3.pk}
        return self.client.post(
            reverse("interfaz:cargas"),
            {"fecha_vuelo": fecha, "tipo": tipo, "imagenes": list(archivos), **ubicacion},
            **extra,
        )

    def test_sube_jpg_y_tif(self):
        respuesta = self.subir(
            SimpleUploadedFile(DJI_JPG, JPG),
            SimpleUploadedFile(DJI_TIF, TIF),
            tipo="exterior",
        )
        self.assertRedirects(respuesta, reverse("interfaz:cargas"))
        carga = Carga.objects.get()
        self.assertEqual((carga.n_imagenes, carga.tipo, carga.sector), (2, "exterior", self.techo3))
        self.assertTrue(carga.carpeta.endswith("-exterior-TECHO-3"))
        guardados = sorted(p.name for p in (Path(self.media) / carga.carpeta).iterdir())
        self.assertEqual(guardados, [DJI_JPG, DJI_TIF])

        tabla = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(tabla, "Exterior · malla")
        self.assertContains(tabla, "<td>TECHO-3</td>", html=False)
        # La tabla muestra el estado real del Vuelo que creó la carga.
        self.assertContains(tabla, "En proceso")
        self.assertEqual(carga.vuelo.estado, "PENDIENTE")
        self.assertContains(tabla, "Mostrando 6 de 21 cargas.")

    def test_interior_exige_hilera(self):
        # Sin hilera el análisis no puede clasificar la carga (ver forms.CargaForm), así que el formulario la exige.
        respuesta = self.subir(SimpleUploadedFile("a.jpg", JPG), ubicacion={"zona": self.b3.pk})
        self.assertContains(respuesta, "Elige la hilera del vuelo.")
        self.assertContains(respuesta, "form-select ct-select-hilera is-invalid")
        self.assertFalse(Carga.objects.exists())

    def test_interior_con_zona_e_hilera(self):
        respuesta = self.subir(SimpleUploadedFile(DJI_JPG, JPG), ubicacion={"zona": self.b3.pk, "hilera": self.h15_s.pk})
        self.assertRedirects(respuesta, reverse("interfaz:cargas"))
        carga = Carga.objects.get()
        self.assertEqual(carga.hilera, self.h15_s)
        self.assertTrue(carga.carpeta.endswith("-interior-B-3-H15-S"))
        self.assertContains(self.client.get(reverse("interfaz:cargas")), "<td>B-3 · Hilera 15</td>")

    def test_interior_exige_zona(self):
        respuesta = self.subir(SimpleUploadedFile("a.jpg", JPG), ubicacion={})
        self.assertContains(respuesta, "Elige la zona del vuelo.")
        self.assertContains(respuesta, "is-invalid")
        self.assertFalse(Carga.objects.exists())

    def test_interior_rechaza_hilera_de_otra_zona(self):
        h15_n = Hilera.objects.get(codigo="H15-N")  # pertenece a A-3
        respuesta = self.subir(SimpleUploadedFile("a.jpg", JPG), ubicacion={"zona": self.b3.pk, "hilera": h15_n.pk})
        self.assertContains(respuesta, "La hilera 15 no pertenece a la zona B-3.")
        self.assertContains(respuesta, "form-select ct-select-hilera is-invalid")
        self.assertFalse(Carga.objects.exists())

    def test_interior_rechaza_sector(self):
        respuesta = self.subir(SimpleUploadedFile("a.jpg", JPG), ubicacion={"zona": self.b3.pk, "sector": self.techo3.pk})
        self.assertContains(respuesta, "Un vuelo interior no lleva sector de malla.")
        self.assertFalse(Carga.objects.exists())

    def test_exterior_exige_sector(self):
        respuesta = self.subir(SimpleUploadedFile("a.jpg", JPG), tipo="exterior", ubicacion={})
        self.assertContains(respuesta, "Elige el sector de la malla.")
        self.assertContains(respuesta, "form-select ct-select-sector is-invalid")
        self.assertFalse(Carga.objects.exists())

    def test_exterior_rechaza_zona_e_hilera(self):
        respuesta = self.subir(
            SimpleUploadedFile("a.jpg", JPG), tipo="exterior",
            ubicacion={"sector": self.techo3.pk, "zona": self.b3.pk, "hilera": self.h15_s.pk},
        )
        self.assertContains(respuesta, "Un vuelo exterior no lleva zona ni hilera.", count=2)
        self.assertFalse(Carga.objects.exists())

    def test_selectores_leen_de_la_base_de_datos(self):
        respuesta = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(respuesta, ">Elige</option>", count=2)
        self.assertNotContains(respuesta, "Todas las hileras de la zona")
        self.assertContains(respuesta, f'<option value="{self.h15_s.pk}" data-zona="{self.b3.pk}">Hilera 15</option>', html=True)
        self.assertContains(respuesta, f'<option value="{self.techo3.pk}">TECHO-3</option>', html=True)
        self.assertNotContains(respuesta, "cargar_demo")

    def test_sin_zonas_pide_ejecutar_cargar_demo(self):
        Hilera.objects.all().delete()
        Zona.objects.all().delete()
        respuesta = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(respuesta, "alert alert-warning")
        self.assertContains(respuesta, "python manage.py cargar_demo")

    def test_rechaza_png_junto_a_fotos_del_dron(self):
        respuesta = self.subir(SimpleUploadedFile(DJI_JPG, JPG), SimpleUploadedFile("foto.png", PNG))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "foto.png: formato no permitido")
        self.assertFalse(Carga.objects.exists())

    def test_rechaza_extension_falsa(self):
        respuesta = self.subir(SimpleUploadedFile(DJI_JPG, JPG), SimpleUploadedFile("falsa.jpg", PNG))
        self.assertContains(respuesta, "falsa.jpg: el contenido no es una imagen JPG o TIF")
        self.assertFalse(Carga.objects.exists())

    def test_exige_imagenes(self):
        respuesta = self.subir()
        self.assertContains(respuesta, "Elige al menos una imagen JPG, TIF o PNG.")

    def test_rechaza_fecha_futura(self):
        respuesta = self.subir(SimpleUploadedFile("a.jpg", JPG), fecha="2999-01-01")
        self.assertContains(respuesta, "La fecha del vuelo no puede ser futura.")

    def test_respuesta_json_para_xhr(self):
        cabecera = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        ok = self.subir(SimpleUploadedFile(DJI_JPG, JPG), **cabecera)
        self.assertEqual(ok.json(), {"ok": True, "url": reverse("interfaz:cargas")})
        error = self.subir(SimpleUploadedFile(DJI_JPG, JPG), SimpleUploadedFile("a.png", PNG), ubicacion={}, **cabecera)
        self.assertEqual(error.status_code, 400)
        datos = error.json()
        self.assertFalse(datos["ok"])
        # Errores por campo, para marcarlos con el estilo de validación de Bootstrap.
        self.assertEqual(datos["errores"]["zona"], ["Elige la zona del vuelo."])
        self.assertIn("a.png: formato no permitido (solo JPG o TIF).", datos["errores"]["imagenes"])
