"""Pruebas de Vuelo e Imagen, de los comandos de importación y procesamiento, y de las pantallas con resultados reales."""

import shutil
import tempfile
from datetime import date, datetime
from io import StringIO
from pathlib import Path
from unittest import mock, skipUnless

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse

from procesamiento import sintetico
from procesamiento.malla import Deteccion

from .management.commands.generar_vuelo_sintetico import ESTRES, MANCHAS, generar
from .servicios.registro import registrar_vuelo
from .models import Carga, DanoMalla, Hilera, Imagen, ResultadoHilera, Vuelo, Zona
from .tests import JPG, TIF, cargar_demo

MUESTRA = Path(__file__).resolve().parent.parent / "datos_muestra"
HORA = datetime(2026, 9, 10, 15, 24, 25)


def nombres_dji(num=1):
    base = f"DJI_20261010101010_{num:04d}"
    return [f"{base}_D.JPG", f"{base}_F.JPG"] + [f"{base}_MS_{b}.TIF" for b in ("G", "R", "RE", "NIR")]


class MediaTemporal(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        ajuste = override_settings(MEDIA_ROOT=self.media)
        ajuste.enable()
        self.addCleanup(ajuste.disable)
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        cargar_demo()

    def procesar(self):
        salida = StringIO()
        call_command("procesar_vuelos", "--una-vez", stdout=salida)
        return salida.getvalue()

    def importar(self, carpeta, *opciones):
        call_command("importar_carpeta", str(carpeta), *opciones, stdout=StringIO())


class RegistroVueloTests(MediaTemporal):
    def test_carga_web_crea_vuelo_pendiente_con_imagenes_por_disparo(self):
        b3 = Zona.objects.get(nombre="B-3")
        h15 = Hilera.objects.get(zona=b3, numero=15)
        archivos = [SimpleUploadedFile(n, JPG if n.endswith("JPG") else TIF) for n in nombres_dji(1) + nombres_dji(2)]
        self.client.post(reverse("interfaz:cargas"), {"fecha_vuelo": "2026-10-10", "tipo": "interior", "zona": b3.pk,
                                                      "hilera": h15.pk, "imagenes": archivos})
        vuelo = Carga.objects.get().vuelo
        self.assertEqual((vuelo.estado, vuelo.tipo, vuelo.fecha), ("PENDIENTE", "INTERIOR", date(2026, 10, 10)))
        self.assertEqual(vuelo.imagenes.count(), 12)
        self.assertEqual(vuelo.n_disparos, 2)
        self.assertEqual(set(vuelo.imagenes.filter(num_disparo=1).values_list("banda", flat=True)),
                         {"RGB", "F", "G", "R", "RE", "NIR"})
        self.assertTrue(all(i.zona == b3 and i.hilera == h15 for i in vuelo.imagenes.all()))
        # La tabla cuenta disparos, no archivos.
        tabla = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(tabla, '<td class="num">2</td>', html=True)
        self.assertEqual(tabla.context["filas"][0]["estado"], "En proceso")

    def test_fotos_del_dron_sin_nombre_dji_se_rechazan_al_subir(self):
        b3 = Zona.objects.get(nombre="B-3")
        respuesta = self.client.post(reverse("interfaz:cargas"), {
            "fecha_vuelo": "2026-10-10", "tipo": "interior", "zona": b3.pk,
            "hilera": Hilera.objects.get(zona=b3, numero=15).pk, "imagenes": [SimpleUploadedFile("a.jpg", JPG)]})
        self.assertContains(respuesta, "Ninguna foto tiene el nombre que pone el dron")
        self.assertContains(respuesta, "desmarca «Fotos tomadas con el dron»")
        self.assertFalse(Carga.objects.exists())

    def test_vuelo_del_dron_sin_nombres_dji_termina_en_error_legible(self):
        carpeta = Path(self.media) / "sin_dji"
        carpeta.mkdir()
        (carpeta / "a.jpg").write_bytes(JPG)
        carga = Carga.objects.create(fecha_vuelo="2026-10-10", tipo="interior", n_imagenes=1, carpeta="sin_dji",
                                     zona=Zona.objects.get(nombre="B-3"))
        registrar_vuelo(carga, carpeta)
        self.procesar()
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, "ERROR")
        self.assertIn("No hay disparos con nombres DJI", vuelo.mensaje_error)
        tabla = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(tabla, "ct-badge--danger")
        self.assertContains(tabla, "No hay disparos con nombres DJI")

    def test_cargas_antiguas_sin_vuelo_siguen_mostrandose(self):
        Carga.objects.create(fecha_vuelo="2026-10-01", tipo="interior", n_imagenes=3, carpeta="cargas/antigua")
        self.assertContains(self.client.get(reverse("interfaz:cargas")), "Por analizar")


class ImportarCarpetaTests(MediaTemporal):
    def setUp(self):
        super().setUp()
        self.carpeta = Path(self.media) / "sd"
        sintetico.guardar_disparo(self.carpeta, 1, HORA)

    def test_importa_sin_copiar_archivos_y_guarda_posicionamiento(self):
        (self.carpeta / "DJI_202609101521_004_Timestamp.MRK").write_text("x")
        salida = StringIO()
        call_command("importar_carpeta", str(self.carpeta), "--zona", "A-3", "--hilera", "15", stdout=salida)
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.fecha, date(2026, 9, 10))
        self.assertEqual(vuelo.carga.hilera.codigo, "H15-N")
        self.assertEqual(vuelo.n_disparos, 1)
        self.assertEqual(len(vuelo.archivos_posicionamiento), 1)
        self.assertTrue(all(Path(i.ruta_original).parent == self.carpeta.resolve() for i in vuelo.imagenes.all()))
        self.assertIn("1 disparos", salida.getvalue())

    def test_valida_hilera_de_la_zona_y_duplicados(self):
        with self.assertRaisesMessage(CommandError, "no pertenece a la zona"):
            self.importar(self.carpeta, "--zona", "A-3", "--hilera", "2")
        self.importar(self.carpeta, "--zona", "A-3")
        with self.assertRaisesMessage(CommandError, "ya se importó"):
            self.importar(self.carpeta, "--zona", "A-3")

    def test_carga_solo_con_zona_deja_asignacion_pendiente(self):
        self.importar(self.carpeta, "--zona", "A-3")
        self.procesar()
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, "PROCESADO")
        self.assertFalse(ResultadoHilera.objects.exists())
        rgb = vuelo.imagenes.get(banda="RGB")
        self.assertIsNone(rgb.hilera)
        self.assertEqual(rgb.zona.nombre, "A-3")
        self.assertIn("asignación pendiente", rgb.metricas["motivo"])

    def test_archivo_faltante_deja_error(self):
        self.importar(self.carpeta, "--zona", "A-3", "--hilera", "15")
        next(self.carpeta.glob("*_MS_NIR.TIF")).unlink()
        self.procesar()
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, "ERROR")
        self.assertIn("Faltan 1 de 6 archivos", vuelo.mensaje_error)

    def test_carpeta_original_borrada_deja_error_y_conserva_miniaturas(self):
        self.importar(self.carpeta, "--zona", "A-3", "--hilera", "15")
        self.procesar()
        rgb = Imagen.objects.get(banda="RGB")
        miniatura = Path(self.media) / rgb.ruta_miniatura
        self.assertTrue(miniatura.is_file())
        shutil.rmtree(self.carpeta)
        Vuelo.objects.update(estado="PENDIENTE")
        self.procesar()
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, "ERROR")
        self.assertIn("ya no existe o no está conectada", vuelo.mensaje_error)
        self.assertIn("--copiar", vuelo.mensaje_error)
        self.assertEqual(Imagen.objects.get(banda="RGB").ruta_miniatura, rgb.ruta_miniatura)
        self.assertTrue(miniatura.is_file())
        tabla = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(tabla, "ct-badge--danger")
        self.assertContains(tabla, "ya no existe")

    def test_copiar_guarda_los_archivos_en_media(self):
        (self.carpeta / "DJI_202609101521_004_Timestamp.MRK").write_text("x")
        self.importar(self.carpeta, "--zona", "A-3", "--hilera", "15", "--copiar")
        vuelo = Vuelo.objects.get()
        importados = (Path(self.media) / "importados").resolve()
        self.assertEqual(vuelo.carpeta_origen, str(self.carpeta.resolve()))
        self.assertTrue(vuelo.carga.carpeta.startswith("importados/"))
        self.assertTrue(all(importados in Path(i.ruta_original).parents for i in vuelo.imagenes.all()))
        self.assertTrue(all(importados in Path(r).parents for r in vuelo.archivos_posicionamiento))
        # Sin la carpeta original, el vuelo se procesa igual.
        shutil.rmtree(self.carpeta)
        self.procesar()
        self.assertEqual(Vuelo.objects.get().estado, "PROCESADO")

    def test_copiar_no_permite_reimportar_la_misma_carpeta(self):
        self.importar(self.carpeta, "--zona", "A-3", "--copiar")
        with self.assertRaisesMessage(CommandError, "ya se importó"):
            self.importar(self.carpeta, "--zona", "A-3", "--copiar")

    def test_procesado_sin_hileras_clasificadas_se_marca_en_cargas(self):
        self.importar(self.carpeta, "--zona", "A-3")
        self.procesar()
        tabla = self.client.get(reverse("interfaz:cargas"))
        fila = tabla.context["filas"][0]
        self.assertEqual((fila["estado"], fila["tono"]), ("Analizado, sin clasificar", "warn"))
        self.assertIn("asignación pendiente", fila["mensaje"])
        self.assertContains(tabla, "ct-badge--warn")


class ProcesarVuelosTests(MediaTemporal):
    def setUp(self):
        super().setUp()
        self.vuelos = generar(date(2026, 9, 10), semilla=1, disparos=1, carpeta=Path(self.media) / "sint")
        self.procesar()

    def test_jornada_sintetica_queda_procesada_y_clasificada(self):
        self.assertEqual(set(Vuelo.objects.values_list("estado", flat=True)), {"PROCESADO"})
        self.assertTrue(all(v.sintetico for v in Vuelo.objects.all()))
        niveles = dict(ResultadoHilera.objects.values_list("hilera__codigo", "nivel"))
        self.assertIn(niveles.pop(ESTRES), ("AMARILLO", "ROJO"))
        self.assertIn(niveles.pop(MANCHAS), ("AMARILLO", "ROJO"))
        self.assertEqual(set(niveles.values()), {"VERDE"})
        estres = ResultadoHilera.objects.get(hilera__codigo=ESTRES)
        self.assertEqual((estres.tipo_alerta, estres.calibracion), ("DEFICIENCIA", "RELATIVA"))
        self.assertIn("z robusto NDRE", estres.motivo["activadas"])
        manchas = ResultadoHilera.objects.get(hilera__codigo=MANCHAS)
        self.assertEqual(manchas.tipo_alerta, "ENFERMEDAD")
        self.assertTrue(manchas.motivo["regiones"])

    def test_guarda_calidad_de_alineacion_y_miniaturas(self):
        for banda in ("G", "RE", "NIR", "RGB"):
            self.assertFalse(Imagen.objects.filter(banda=banda, calidad_alineacion__isnull=True).exists(), banda)
        rgb = Imagen.objects.filter(banda="RGB").first()
        self.assertTrue((Path(self.media) / rgb.ruta_miniatura).is_file())
        self.assertTrue(rgb.metricas["confiable"])

    def test_ejecutar_dos_veces_no_duplica(self):
        antes = (ResultadoHilera.objects.count(), Imagen.objects.count(), Vuelo.objects.count())
        self.procesar()
        self.assertEqual((ResultadoHilera.objects.count(), Imagen.objects.count(), Vuelo.objects.count()), antes)
        # Reprocesar un vuelo reemplaza sus resultados en vez de duplicarlos.
        Vuelo.objects.filter(pk=self.vuelos[0].pk).update(estado="PENDIENTE")
        self.procesar()
        self.assertEqual((ResultadoHilera.objects.count(), Imagen.objects.count(), Vuelo.objects.count()), antes)
        self.assertEqual(Vuelo.objects.get(pk=self.vuelos[0].pk).estado, "PROCESADO")

    def test_menos_de_seis_hileras_se_clasifican_solo_por_dano_foliar(self):
        otra = generar(date(2026, 9, 3), semilla=2, disparos=1, carpeta=Path(self.media) / "otra")
        Vuelo.objects.filter(pk__in=[v.pk for v in otra[:4]]).delete()
        self.procesar()
        resultados = ResultadoHilera.objects.filter(vuelo__fecha=date(2026, 9, 3))
        self.assertEqual(resultados.count(), 4)
        for r in resultados:
            self.assertIsNotNone(r.nivel)
            self.assertTrue(r.motivo["referencia_limitada"])
            self.assertIn("referencia insuficiente", r.motivo["resumen"])
            self.assertEqual(r.motivo["activadas"], [] if r.nivel == "VERDE" else ["daño foliar %"])

    def test_pantallas_leen_los_resultados(self):
        inicio = self.client.get(reverse("interfaz:inicio"))
        self.assertTrue(inicio.context["datos_reales"])
        self.assertContains(inicio, "Primera jornada procesada")
        self.assertEqual(len(inicio.context["alertas"]), 2)
        zona = self.client.get(reverse("interfaz:zonas"), {"zona": "A-3", "parcial": "1"})
        self.assertContains(zona, "Calibración relativa")
        self.assertContains(zona, "Posible causa")
        # La causa va en palabras simples; el detalle técnico (índices y conclusión) en su propia tarjeta.
        self.assertContains(zona, "Puede faltar abono o riego")
        self.assertContains(zona, "Detalle técnico")
        self.assertContains(zona, "Posible deficiencia nutricional")
        self.assertContains(zona, "/media/miniaturas/")
        cultivo = self.client.get(reverse("interfaz:reportes")).context["cultivo"]
        self.assertEqual(cultivo["problemas"], 2)
        cargas = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(cargas, "Analizado")
        self.assertNotContains(cargas, "sin clasificar")

    def test_reporte_alineacion_imprime_ecc_por_disparo_y_banda(self):
        salida = StringIO()
        call_command("reporte_alineacion", "--vuelo", str(self.vuelos[0].pk), stdout=salida)
        texto = salida.getvalue()
        self.assertIn("Umbral ECC actual: 0,70", texto)
        self.assertIn(f"Vuelo {self.vuelos[0].pk}", texto)
        self.assertIn("Disparo 1: usado", texto)
        self.assertIn("banda de referencia", texto)
        self.assertRegex(texto, r"NIR ECC +0,\d{3}  aceptada")
        self.assertIn("Resumen por banda", texto)
        self.assertNotRegex(texto, r"\d\.\d")  # decimales con coma

    def test_reporte_alineacion_explica_la_exclusion(self):
        from .management.commands.reporte_alineacion import motivo_banda
        self.assertEqual(motivo_banda("RE", 0.512, 0.70, "R", True), "excluida: ECC 0,512 < 0,70")
        self.assertIn("no evaluada", motivo_banda("RGB", None, 0.70, "R", True))
        self.assertEqual(motivo_banda("G", 0.91, 0.70, "R", False), "aceptada")


class VueloExteriorTests(MediaTemporal):
    def setUp(self):
        super().setUp()
        carpeta = Path(self.media) / "malla"
        sintetico.guardar_disparo(carpeta, 1, HORA)
        self.importar(carpeta, "--tipo", "exterior", "--sector", "TECHO-3")

    def test_guarda_detecciones_de_malla_como_automaticas_pendientes(self):
        deteccion = Deteccion({"x": 0.1, "y": 0.2, "w": 0.1, "h": 0.1}, 0.7, "MODERADA")
        with mock.patch("procesamiento.malla.detectar_roturas", return_value=[deteccion]) as detector:
            self.procesar()
        detector.assert_called_once()
        dano = DanoMalla.objects.get()
        self.assertEqual((dano.origen, dano.estado, dano.severidad), ("AUTOMATICO", "PENDIENTE", "MODERADA"))
        self.assertEqual(Vuelo.objects.get().estado, "PROCESADO")

    def test_detector_vacio_no_crea_danos(self):
        self.procesar()
        self.assertFalse(DanoMalla.objects.exists())
        self.assertEqual(Vuelo.objects.get().estado, "PROCESADO")


@skipUnless(MUESTRA.is_dir() and any(MUESTRA.glob("*_MS_R.TIF")), "no está datos_muestra/")
class MuestraRealFlujoTests(MediaTemporal):
    """Las tomas reales son oblicuas: solo se valida que el flujo no falle y que registre la calidad."""

    def test_importa_y_procesa_las_tres_tomas(self):
        self.importar(MUESTRA, "--zona", "A-3", "--hilera", "15")
        self.procesar()
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, "PROCESADO", vuelo.mensaje_error)
        self.assertEqual(vuelo.n_disparos, 3)
        self.assertEqual(len(vuelo.archivos_posicionamiento), 4)
        self.assertEqual(
            vuelo.imagenes.filter(banda__in=["G", "RE", "NIR"], calidad_alineacion__isnull=False).count(), 9)
