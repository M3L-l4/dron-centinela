"""Pruebas de las cargas con fotos que no vienen del dron (celular o cámara común)."""

from datetime import date
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone
from PIL import Image as PilImage

from procesamiento.malla import Deteccion

from . import resultados
from . import revision_malla as rm
from .models import Carga, DanoMalla, Hilera, Imagen, ResultadoHilera, SectorMalla, Vuelo, Zona
from .servicios.procesador import MOTIVO_SIN_DRON
from .servicios.registro import registrar_vuelo
from .tests import DJI_JPG, JPG, TIF
from .tests_vuelos import MediaTemporal


def foto(formato="JPEG", fecha=None):
    """Imagen real (PIL) con la fecha de toma en el EXIF si se indica (AAAA:MM:DD HH:MM:SS)."""
    buffer = BytesIO()
    imagen = PilImage.new("RGB", (40, 30), "green")
    if fecha:
        exif = PilImage.Exif()
        exif[306] = fecha
        imagen.save(buffer, formato, exif=exif)
    else:
        imagen.save(buffer, formato)
    return buffer.getvalue()


class Base(MediaTemporal):
    def setUp(self):
        super().setUp()
        self.b3 = Zona.objects.get(nombre="B-3")
        self.h15 = Hilera.objects.get(zona=self.b3, numero=15)
        self.sector = SectorMalla.objects.first()

    def subir(self, archivos, tipo="interior", **extra):
        datos = {"fecha_vuelo": "2026-10-10", "tipo": tipo, "imagenes": archivos}
        datos.update({"zona": self.b3.pk, "hilera": self.h15.pk} if tipo == "interior" else {"sector": self.sector.pk})
        datos.update(extra)
        return self.client.post(reverse("interfaz:cargas"), datos)

    def procesar(self):
        call_command("procesar_vuelos", "--una-vez", stdout=StringIO())


class FormularioTests(Base):
    def test_ya_no_pregunta_el_origen(self):
        pagina = self.client.get(reverse("interfaz:cargas"))
        self.assertNotContains(pagina, "es_captura_dron")
        self.assertNotContains(pagina, "Fotos tomadas con el dron")

    def test_con_nombre_del_dron_se_detecta_dron(self):
        self.subir([SimpleUploadedFile(DJI_JPG, JPG)])
        self.assertTrue(Vuelo.objects.get().es_captura_dron)

    def test_un_nombre_del_dron_basta(self):
        self.subir([SimpleUploadedFile(DJI_JPG, JPG), SimpleUploadedFile("otra.jpg", JPG)])
        self.assertTrue(Vuelo.objects.get().es_captura_dron)

    def test_el_campo_enviado_a_mano_se_ignora(self):
        self.subir([SimpleUploadedFile("IMG_0001.jpg", foto())], es_captura_dron="true")
        self.assertFalse(Vuelo.objects.get().es_captura_dron)

    def test_sin_dron_acepta_png_y_nombres_cualesquiera(self):
        respuesta = self.subir([SimpleUploadedFile("IMG_0001.png", foto("PNG")),
                                SimpleUploadedFile("foto celular.jpeg", foto())])
        self.assertRedirects(respuesta, reverse("interfaz:cargas"))
        self.assertFalse(Vuelo.objects.get().es_captura_dron)

    def test_sin_dron_rechaza_tif(self):
        respuesta = self.subir([SimpleUploadedFile("banda.tif", TIF)])
        self.assertContains(respuesta, "banda.tif: las imágenes TIF solo se aceptan con el nombre que pone el dron")
        self.assertFalse(Carga.objects.exists())

    def test_sin_dron_revisa_el_contenido(self):
        respuesta = self.subir([SimpleUploadedFile("falsa.png", TIF)])
        self.assertContains(respuesta, "el contenido no es una imagen JPG o PNG")

    def test_con_dron_png_sigue_rechazado(self):
        respuesta = self.subir([SimpleUploadedFile(DJI_JPG, JPG), SimpleUploadedFile("a.png", foto("PNG"))])
        self.assertContains(respuesta, "formato no permitido (solo JPG o TIF)")


class RegistroTests(Base):
    def test_cada_foto_es_un_disparo_rgb_ordenado_por_fecha_de_toma(self):
        self.subir([SimpleUploadedFile("a.jpg", foto(fecha="2026:10:10 10:05:00")),
                    SimpleUploadedFile("b.jpg", foto(fecha="2026:10:10 10:00:00")),
                    SimpleUploadedFile("c.png", foto("PNG"))])
        vuelo = Vuelo.objects.get()
        imagenes = {Path(i.ruta_original).name: i for i in vuelo.imagenes.all()}
        self.assertEqual(vuelo.n_disparos, 3)
        self.assertEqual({i.banda for i in imagenes.values()}, {"RGB"})
        self.assertEqual([imagenes[n].num_disparo for n in ("b.jpg", "a.jpg", "c.png")], [1, 2, 3])
        self.assertEqual(timezone.localtime(imagenes["b.jpg"].tomada_en).hour, 10)
        self.assertIsNone(imagenes["c.png"].tomada_en)
        self.assertEqual(vuelo.archivos_posicionamiento, [])


class MallaSinDronTests(Base):
    def test_se_revisa_igual_que_con_dron(self):
        self.subir([SimpleUploadedFile("techo1.jpg", foto()), SimpleUploadedFile("techo2.png", foto("PNG"))],
                   tipo="exterior")
        deteccion = Deteccion({"x": 0.1, "y": 0.2, "w": 0.1, "h": 0.1}, 0.7, "MODERADA")
        with mock.patch("procesamiento.malla.detectar_roturas", return_value=[deteccion]) as detector:
            self.procesar()
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, Vuelo.Estado.PROCESADO)
        self.assertEqual(detector.call_count, 2)
        self.assertEqual(DanoMalla.objects.filter(origen=DanoMalla.Origen.AUTOMATICO).count(), 2)
        self.assertTrue(all(i.ruta_miniatura for i in vuelo.imagenes.all()))
        # Aparecen en la revisión de la malla, con su origen a la vista.
        self.assertEqual(rm.imagenes_de(vuelo.fecha, self.sector).count(), 2)
        pagina = self.client.get(reverse("interfaz:malla"), {"fecha": "2026-10-10", "sector": self.sector.codigo})
        self.assertContains(pagina, "· sin dron")

    def test_la_miniatura_respeta_la_rotacion_del_celular(self):
        buffer = BytesIO()
        exif = PilImage.Exif()
        exif[274] = 6  # Orientation: girar 90° (foto vertical de celular)
        PilImage.new("RGB", (40, 20), "green").save(buffer, "JPEG", exif=exif)
        self.subir([SimpleUploadedFile("vertical.jpg", buffer.getvalue())], tipo="exterior")
        self.procesar()
        imagen = Imagen.objects.get()
        with PilImage.open(Path(self.media) / imagen.ruta_miniatura) as mini:
            self.assertLess(mini.width, mini.height)


class CultivoSinDronTests(Base):
    def test_queda_sin_clasificar_sin_calcular_indices(self):
        self.subir([SimpleUploadedFile("hilera.jpg", foto())])
        with mock.patch("procesamiento.pipeline.analizar_disparo") as analizar:
            self.procesar()
        analizar.assert_not_called()
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, Vuelo.Estado.PROCESADO)
        resultado = ResultadoHilera.objects.get()
        self.assertIsNone(resultado.nivel)
        self.assertEqual((resultado.hilera, resultado.ndvi, resultado.ndre), (self.h15, None, None))
        self.assertEqual(resultado.motivo["resumen"], MOTIVO_SIN_DRON)
        self.assertTrue(vuelo.imagenes.get().ruta_miniatura)

        fila = self.client.get(reverse("interfaz:cargas")).context["filas"][0]
        self.assertEqual(fila["estado"], "Analizado, sin clasificar")
        self.assertIn("Fotos no capturadas con el dron", fila["mensaje"])
        self.assertTrue(fila["sin_dron"])
        self.assertContains(self.client.get(reverse("interfaz:cargas")), "· Fotos sin dron")

    def test_el_resultado_del_dron_tiene_prioridad_el_mismo_dia(self):
        # Vuelo del dron ya clasificado para la hilera 15 ese día…
        carga = Carga.objects.create(fecha_vuelo=date(2026, 10, 10), tipo="interior", n_imagenes=0, carpeta="x",
                                     zona=self.b3, hilera=self.h15)
        del_dron = Vuelo.objects.create(carga=carga, fecha=date(2026, 10, 10), tipo=Vuelo.Tipo.INTERIOR,
                                        estado=Vuelo.Estado.PROCESADO)
        ResultadoHilera.objects.create(vuelo=del_dron, hilera=self.h15, nivel="VERDE", ndvi=0.8,
                                       motivo={"valida": True, "resumen": "ok"})
        # …y después se suben fotos de celular de la misma hilera.
        self.subir([SimpleUploadedFile("hilera.jpg", foto())])
        with mock.patch("interfaz.servicios.procesador.clasificacion.clasificar",
                        side_effect=lambda entrada, previos, umbrales: {
                            h["clave"]: {"nivel": "VERDE" if h["valida"] else None, "tipo_alerta": None,
                                         "motivo": {"resumen": h["motivo_invalida"] or "ok"}} for h in entrada}):
            self.procesar()
        (actual,) = resultados.resultados_de(date(2026, 10, 10))
        self.assertEqual(actual.vuelo, del_dron)
        self.assertEqual(actual.nivel, "VERDE")

    def test_un_dia_solo_con_fotos_comunes_no_es_jornada_anterior(self):
        from .servicios.procesador import fecha_anterior

        self.subir([SimpleUploadedFile("hilera.jpg", foto())])
        self.procesar()
        self.assertIsNone(fecha_anterior(date(2026, 10, 11)))


class ImportarCarpetaSinDronTests(Base):
    def test_importar_con_sin_dron(self):
        carpeta = Path(self.media) / "celular"
        carpeta.mkdir()
        (carpeta / "IMG_1.jpg").write_bytes(foto())
        (carpeta / "IMG_2.png").write_bytes(foto("PNG"))
        (carpeta / "notas.txt").write_text("x")
        salida = StringIO()
        call_command("importar_carpeta", str(carpeta), "--tipo", "exterior", "--sector", self.sector.codigo,
                     "--sin-dron", "--fecha", "2026-10-10", stdout=salida)
        vuelo = Vuelo.objects.get()
        self.assertFalse(vuelo.es_captura_dron)
        self.assertEqual(vuelo.n_disparos, 2)
        self.assertIn("1 archivos ignorados por no ser JPG o PNG", salida.getvalue())

    def test_sin_nombres_del_dron_se_detecta_solo(self):
        carpeta = Path(self.media) / "celular"
        carpeta.mkdir()
        (carpeta / "IMG_1.jpg").write_bytes(foto())
        salida = StringIO()
        call_command("importar_carpeta", str(carpeta), "--tipo", "exterior", "--sector", self.sector.codigo,
                     "--fecha", "2026-10-10", stdout=salida)
        self.assertFalse(Vuelo.objects.get().es_captura_dron)
        self.assertIn("se registran como fotos de celular o cámara común", salida.getvalue())

    def test_registrar_vuelo_sin_dron_ignora_otros_formatos(self):
        carpeta = Path(self.media) / "mezcla"
        carpeta.mkdir()
        (carpeta / "a.jpg").write_bytes(foto())
        (carpeta / "b.tif").write_bytes(TIF)
        carga = Carga.objects.create(fecha_vuelo=date(2026, 10, 10), tipo="exterior", n_imagenes=2,
                                     carpeta="mezcla", sector=self.sector)
        vuelo = registrar_vuelo(carga, carpeta, es_captura_dron=False)
        self.assertEqual([Path(i.ruta_original).name for i in vuelo.imagenes.all()], ["a.jpg"])
