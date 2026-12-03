"""Pruebas de los ajustes de la interfaz: motivo ECC agrupado, métricas de Inicio y Reportes,
umbral ECC guardado en el Vuelo y USAR_DATOS_DEMO."""

import importlib
import os
from datetime import date
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from procesamiento.config import cargar_config

from .models import Carga, Hilera, Imagen, ResultadoHilera, Vuelo, Zona
from .resultados import motivo_sin_clasificar
from .servicios.procesador import procesar_pendientes
from . import tests_vuelos
from .tests import cargar_demo

ECC_RE = "RE: alineación no confiable (ECC 0,{:03d} < 0,70)"
ECC_NIR = "NIR: alineación no confiable (ECC 0,{:03d} < 0,70)"


def excluido(disparo, *bandas):
    return {"disparo": disparo, "motivo": "no confiable · " + "; ".join(bandas)}


def resultado_falso(excluidos, n_disparos=0, umbral=0.70):
    return SimpleNamespace(
        motivo={"valida": False, "resumen": "datos insuficientes: ...", "disparos_excluidos": excluidos},
        n_disparos=n_disparos, vuelo=SimpleNamespace(umbral_ecc=umbral),
    )


class MotivoAgrupadoTests(TestCase):
    """Punto 1: el motivo ECC se agrupa por banda en vez de repetirse por disparo."""

    def test_agrupa_bandas_con_el_mismo_numero_de_disparos(self):
        r = resultado_falso([excluido(n, ECC_RE.format(400 + n), ECC_NIR.format(500 + n)) for n in (1, 2, 3)])
        self.assertEqual(motivo_sin_clasificar(r),
                         "No se clasificó: la alineación de RE y NIR quedó bajo el umbral (0,70) en 3 de 3 disparos.")

    def test_bandas_con_distinto_numero_de_disparos(self):
        r = resultado_falso([excluido(1, ECC_RE.format(400), ECC_NIR.format(500)), excluido(2, ECC_RE.format(410))],
                            n_disparos=1)
        self.assertEqual(motivo_sin_clasificar(r),
                         "No se clasificó: la alineación de RE quedó bajo el umbral (0,70) en 2 de 3 disparos, "
                         "y la de NIR en 1 de 3 disparos.")

    def test_umbral_del_vuelo_y_de_vuelos_antiguos(self):
        r = resultado_falso([excluido(1, "RE: alineación no confiable (ECC 0,500 < 0,65)")], umbral=0.65)
        self.assertIn("bajo el umbral (0,65) en 1 de 1 disparo.", motivo_sin_clasificar(r))
        # Vuelo procesado antes de guardar el umbral: se usa el del texto.
        r = resultado_falso([excluido(1, "RE: alineación no confiable (ECC 0,500 < 0,70)")], umbral=None)
        self.assertIn("bajo el umbral (0,70)", motivo_sin_clasificar(r))
        # Vuelos aún más antiguos escribieron el decimal con punto.
        r = resultado_falso([excluido(n, "RE: alineación no confiable (ECC 0.47 < 0.7)",
                                      "NIR: alineación no confiable (ECC 0.35 < 0.7)") for n in (1, 2)],
                            umbral=None)
        self.assertEqual(motivo_sin_clasificar(r),
                         "No se clasificó: la alineación de RE y NIR quedó bajo el umbral (0,70) en 2 de 2 disparos.")

    def test_umbral_propio_de_cada_banda(self):
        r = resultado_falso([excluido(1, "RE: alineación no confiable (ECC 0,300 < 0,35)",
                                      "NIR: alineación no confiable (ECC 0,200 < 0,22)")])
        self.assertEqual(motivo_sin_clasificar(r), "No se clasificó: la alineación de RE y NIR quedó bajo el umbral "
                                                   "(RE 0,35; NIR 0,22) en 1 de 1 disparo.")

    def test_otros_motivos_y_referencia_insuficiente(self):
        r = resultado_falso([{"disparo": 1, "motivo": "disparo incompleto: falta NIR"},
                             excluido(2, "RE: la alineación ECC no convergió")])
        self.assertEqual(motivo_sin_clasificar(r), "No se clasificó: la alineación de RE no convergió en 1 de 2 "
                                                   "disparos; disparo incompleto: falta NIR en 1 de 2 disparos.")
        valida = SimpleNamespace(motivo={"valida": True, "resumen": "referencia insuficiente (4 hileras válidas)"},
                                 n_disparos=1, vuelo=None)
        self.assertEqual(motivo_sin_clasificar(valida), "referencia insuficiente (4 hileras válidas)")


class JornadaFicticia(TestCase):
    """Jornada armada directamente en la base de datos, sin procesar imágenes."""

    def setUp(self):
        cargar_demo()

    def vuelo(self, zona, fecha=date(2026, 10, 12), estado=Vuelo.Estado.PROCESADO):
        zona = Zona.objects.get(nombre=zona)
        carga = Carga.objects.create(fecha_vuelo=fecha, tipo="interior", n_imagenes=1, carpeta="x", zona=zona)
        return Vuelo.objects.create(carga=carga, fecha=fecha, tipo=Vuelo.Tipo.INTERIOR, estado=estado,
                                    umbral_ecc=0.70)

    def resultado(self, vuelo, numero, nivel, motivo=None, n_disparos=1):
        hilera = Hilera.objects.get(zona=vuelo.carga.zona, numero=numero)
        return ResultadoHilera.objects.create(vuelo=vuelo, hilera=hilera, nivel=nivel, n_disparos=n_disparos,
                                              ndvi=0.7 if nivel else None, ndre=0.3 if nivel else None,
                                              motivo=motivo or {"valida": True})

    def disparo(self, vuelo, num, confiable):
        return Imagen.objects.create(vuelo=vuelo, zona=vuelo.carga.zona, num_disparo=num, banda="RGB",
                                     ruta_original=f"{num}.JPG", metricas={"confiable": confiable})


class FichaZonaTests(JornadaFicticia):
    def test_motivo_de_la_ficha_no_se_repite_por_disparo(self):
        vuelo = self.vuelo("A-1")
        excluidos = [excluido(n, ECC_RE.format(400 + n), ECC_NIR.format(500 + n)) for n in (1, 2, 3)]
        self.resultado(vuelo, 1, None, {"valida": False, "resumen": "datos insuficientes: " + " | ".join(
            e["motivo"] for e in excluidos), "disparos_excluidos": excluidos}, n_disparos=0)
        panel = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "parcial": "1"})
        self.assertContains(panel, "No se clasificó: la alineación de RE y NIR quedó bajo el umbral (0,70) "
                                   "en 3 de 3 disparos.")
        self.assertNotContains(panel, "alineación no confiable (ECC")


class InicioReportesTests(JornadaFicticia):
    """Punto 2: zonas evaluadas, disparos confiables, estado real de Últimos análisis y barras 0/0."""

    def setUp(self):
        super().setUp()
        self.clasificado = self.vuelo("A-1")
        self.resultado(self.clasificado, 1, "VERDE")
        self.disparo(self.clasificado, 1, True)
        self.disparo(self.clasificado, 2, False)
        self.sin_clasificar = self.vuelo("A-2")
        self.resultado(self.sin_clasificar, 7, None, {"valida": False, "resumen": "datos insuficientes"})
        self.disparo(self.sin_clasificar, 1, False)

    def test_zonas_evaluadas_solo_con_hileras_clasificadas(self):
        inicio = self.client.get(reverse("interfaz:inicio"))
        self.assertEqual(inicio.context["zonas_evaluadas"], 1)
        self.assertEqual(inicio.context["n_zonas"], 8)

    def test_disparos_analizados_solo_confiables(self):
        inicio = self.client.get(reverse("interfaz:inicio"))
        self.assertEqual(inicio.context["imagenes"], 1)
        panel = self.client.get(reverse("interfaz:zonas"), {"zona": "A-2", "parcial": "1"})
        self.assertContains(panel, "<dd>0 disparos</dd>", html=False)

    def test_estado_de_ultimos_analisis_sale_del_vuelo(self):
        inicio = self.client.get(reverse("interfaz:inicio"))
        estados = {z["codigo"]: z["estado"]["texto"] for z in inicio.context["ultimos_analisis"]}
        self.assertEqual(estados, {"A-1": "Analizado", "A-2": "Analizado, sin clasificar"})
        self.assertNotContains(inicio, "Completado")
        # Un vuelo nuevo de la zona, aún sin procesar, cambia el estado.
        self.vuelo("A-1", estado=Vuelo.Estado.PENDIENTE)
        inicio = self.client.get(reverse("interfaz:inicio"))
        estados = {z["codigo"]: z["estado"]["texto"] for z in inicio.context["ultimos_analisis"]}
        self.assertEqual(estados["A-1"], "En proceso")

    def test_analisis_marca_la_jornada_sin_clasificar_en_vez_de_barra_0_0(self):
        anterior = self.vuelo("A-3", fecha=date(2026, 10, 5))
        self.resultado(anterior, 13, None, {"valida": False, "resumen": "datos insuficientes"})
        consulta = {"t-periodo": "personalizado", "t-desde": "2026-10-01", "t-hasta": "2026-10-31", "t-zona": "todas"}
        respuesta = self.client.get(reverse("interfaz:reportes"), consulta)
        historial = respuesta.context["tendencia"]["reporte"]["historial"]
        self.assertEqual([(h["fecha"], h["clasificada"]) for h in historial],
                         [(date(2026, 10, 5), False), (date(2026, 10, 12), True)])
        self.assertContains(respuesta, 'class="ct-barra ct-barra--sin"')
        self.assertIsNone(respuesta.context["tendencia_general"])  # una sola jornada clasificada: sin tendencia

    def test_analisis_sin_jornadas_clasificadas(self):
        ResultadoHilera.objects.filter(nivel__isnull=False).update(nivel=None)
        consulta = {"t-periodo": "personalizado", "t-desde": "2026-10-01", "t-hasta": "2026-10-31", "t-zona": "todas"}
        respuesta = self.client.get(reverse("interfaz:reportes"), consulta)
        self.assertFalse(any(h["clasificada"] for h in respuesta.context["tendencia"]["reporte"]["historial"]))
        self.assertEqual(respuesta.context["cultivo"]["problemas"], 0)


class UmbralEccTests(tests_vuelos.MediaTemporal):
    """Punto 3: cada Vuelo guarda el umbral ECC con que se procesó."""

    def test_vuelo_guarda_el_umbral_ecc(self):
        vuelos = tests_vuelos.generar(date(2026, 9, 10), semilla=1, disparos=1,
                                      carpeta=tests_vuelos.Path(self.media) / "sint")
        self.procesar()
        umbral = cargar_config()["alineacion"]["umbral_ecc"]
        self.assertEqual(set(Vuelo.objects.values_list("umbral_ecc", flat=True)), {umbral})
        Vuelo.objects.filter(pk=vuelos[0].pk).update(estado="PENDIENTE")
        procesar_pendientes(config=cargar_config(alineacion={"umbral_ecc": 0.65}))
        self.assertEqual(Vuelo.objects.get(pk=vuelos[0].pk).umbral_ecc, 0.65)


class DatosDemoTests(TestCase):
    """Punto 4: USAR_DATOS_DEMO (CENTINELA_DEMO)."""

    def setUp(self):
        cargar_demo()

    def test_por_defecto_muestra_datos_de_ejemplo_con_etiqueta(self):
        for nombre in ("inicio", "zonas", "cargas"):
            with self.subTest(nombre):
                self.assertContains(self.client.get(reverse(f"interfaz:{nombre}")), "Datos de ejemplo")
        # Con datos de ejemplo no hay reporte que descargar en Zonas.
        self.assertNotContains(self.client.get(reverse("interfaz:zonas")), 'id="descargar-reporte"')
        # Análisis, como los reportes, usa solo vuelos reales: sin ellos no muestra datos de ejemplo.
        self.assertIsNone(self.client.get(reverse("interfaz:reportes")).context["cultivo"])
        cargas = self.client.get(reverse("interfaz:cargas"))
        self.assertEqual(len(cargas.context["filas"]), 5)
        self.assertEqual(self.client.get(reverse("interfaz:inicio")).context["zonas_evaluadas"], 8)

    @override_settings(USAR_DATOS_DEMO=False)
    def test_desactivado_muestra_solo_datos_reales(self):
        for nombre in ("inicio", "zonas", "cargas", "reportes"):
            with self.subTest(nombre):
                respuesta = self.client.get(reverse(f"interfaz:{nombre}"))
                self.assertEqual(respuesta.status_code, 200)
                self.assertNotContains(respuesta, "Datos de ejemplo")
        inicio = self.client.get(reverse("interfaz:inicio"))
        self.assertFalse(inicio.context["alertas"])
        self.assertEqual((inicio.context["imagenes"], inicio.context["zonas_evaluadas"]), (0, 0))
        self.assertContains(inicio, "Sin vuelos procesados")
        self.assertEqual(self.client.get(reverse("interfaz:cargas")).context["filas"], [])
        self.assertIsNone(self.client.get(reverse("interfaz:reportes")).context["cultivo"])
        zonas = self.client.get(reverse("interfaz:zonas"))
        self.assertEqual(zonas.context["zona"]["metricas"]["estres"], "Sin datos")

    @override_settings(USAR_DATOS_DEMO=False)
    def test_desactivado_sin_zonas_en_la_base(self):
        Hilera.objects.all().delete()
        Zona.objects.all().delete()
        self.assertContains(self.client.get(reverse("interfaz:zonas")), "cargar_demo")
        self.assertEqual(self.client.get(reverse("interfaz:inicio")).status_code, 200)

    def test_variable_de_entorno(self):
        import config.settings as ajustes
        try:
            for valor, esperado in (("False", False), ("0", False), ("no", False), ("True", True), ("1", True)):
                with self.subTest(valor), mock.patch.dict(os.environ, {"CENTINELA_DEMO": valor}):
                    self.assertIs(importlib.reload(ajustes).USAR_DATOS_DEMO, esperado)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CENTINELA_DEMO", None)
                self.assertIs(importlib.reload(ajustes).USAR_DATOS_DEMO, True)
        finally:
            importlib.reload(ajustes)


class SelectorVueloTests(JornadaFicticia):
    """Selector de vuelo de Inicio y Zonas: solo fechas con vuelo; la fecha elegida cambia los datos."""

    def setUp(self):
        super().setUp()
        self.antiguo = self.vuelo("A-1", fecha=date(2026, 10, 5))
        self.resultado(self.antiguo, 1, "ROJO")
        self.resultado(self.antiguo, 2, "AMARILLO")
        self.reciente = self.vuelo("A-1", fecha=date(2026, 10, 12))
        self.resultado(self.reciente, 1, "VERDE")
        self.resultado(self.reciente, 2, "AMARILLO")

    def test_por_defecto_muestra_el_ultimo_vuelo_y_lista_solo_fechas_con_vuelo(self):
        inicio = self.client.get(reverse("interfaz:inicio"))
        self.assertEqual(inicio.context["vuelo"], date(2026, 10, 12))
        menu = inicio.context["menu_vuelo"]
        self.assertEqual(menu["actual"], "Vuelo del 12 oct 2026")
        self.assertEqual([(o["fecha"], o["detalle"], o["actual"], o["ultimo"]) for o in menu["opciones"]],
                         [(date(2026, 10, 12), "1 alerta", True, True), (date(2026, 10, 5), "2 alertas", False, False)])
        self.assertContains(inicio, 'id="selector-vuelo"')
        self.assertContains(inicio, 'href="?fecha=2026-10-05"')
        self.assertEqual(inicio.context["fecha_param"], "")

    def test_vuelo_elegido(self):
        inicio = self.client.get(reverse("interfaz:inicio"), {"fecha": "2026-10-05"})
        self.assertEqual(inicio.context["vuelo"], date(2026, 10, 5))
        self.assertEqual(len(inicio.context["alertas"]), 2)
        self.assertIn("Primera jornada procesada", inicio.context["comparacion"])
        self.assertContains(inicio, 'href="?fecha=2026-10-05" aria-current="true"', html=False)
        self.assertContains(inicio, "?zona=A-1&amp;fecha=2026-10-05")
        self.assertNotContains(inicio, 'id="aviso-sin-vuelo"')
        # El vuelo más reciente se compara con el anterior a él.
        reciente = self.client.get(reverse("interfaz:inicio"), {"fecha": "2026-10-12"})
        self.assertIn("Desde el vuelo del 05/10", reciente.context["comparacion"])

    def test_fecha_sin_vuelo_avisa_y_muestra_el_ultimo(self):
        inicio = self.client.get(reverse("interfaz:inicio"), {"fecha": "2026-10-08"})
        self.assertEqual(inicio.context["vuelo"], date(2026, 10, 12))
        self.assertContains(inicio, "No se realizó un vuelo interior el 08 oct 2026")
        self.assertEqual(inicio.context["fecha_param"], "")

    def test_fecha_invalida_se_ignora(self):
        inicio = self.client.get(reverse("interfaz:inicio"), {"fecha": "ayer"})
        self.assertEqual(inicio.context["vuelo"], date(2026, 10, 12))
        self.assertNotContains(inicio, 'id="aviso-sin-vuelo"')

    def test_zonas_conserva_el_vuelo_elegido(self):
        zonas = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "fecha": "2026-10-05"})
        self.assertEqual(zonas.context["zona"]["nivel"], "danger")
        self.assertContains(zonas, 'data-fecha="2026-10-05"')
        self.assertContains(zonas, 'href="?zona=A-2&amp;fecha=2026-10-05"')
        self.assertContains(zonas, 'href="?zona=A-1&amp;fecha=2026-10-12"')
        panel = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "fecha": "2026-10-12", "parcial": "1"})
        self.assertEqual(panel.context["zona"]["nivel"], "warn")

    def test_datos_de_ejemplo_tienen_un_solo_vuelo(self):
        ResultadoHilera.objects.all().delete()
        Vuelo.objects.all().delete()
        inicio = self.client.get(reverse("interfaz:inicio"))
        self.assertEqual([o["fecha"] for o in inicio.context["menu_vuelo"]["opciones"]], [date(2026, 10, 12)])

    def test_malla_usa_el_mismo_selector(self):
        from django.core.management import call_command
        call_command("cargar_demo_malla", stdout=__import__("io").StringIO())
        malla = self.client.get(reverse("interfaz:malla"))
        self.assertTrue(malla.context["menu_vuelo"]["actual"].startswith("Vuelo exterior del "))
        self.assertContains(malla, 'id="selector-vuelo-menu"')

    def test_los_comentarios_de_plantilla_no_se_ven(self):
        for nombre in ("inicio", "zonas", "malla", "reportes", "cargas"):
            with self.subTest(nombre):
                respuesta = self.client.get(reverse(f"interfaz:{nombre}"))
                self.assertNotContains(respuesta, "{#")
                self.assertNotContains(respuesta, "{% comment")


class BotonesDeLaZonaTests(JornadaFicticia):
    """El panel de la zona abre sus imágenes y la compara con el vuelo anterior (reporte de seguimiento)."""

    def setUp(self):
        super().setUp()
        anterior = self.vuelo("A-1", fecha=date(2026, 10, 5))
        self.resultado(anterior, 1, "VERDE")
        self.actual = self.vuelo("A-1")
        self.resultado(self.actual, 1, "ROJO", {"valida": True, "activadas": ["z robusto NDRE"]})
        hilera = Hilera.objects.get(zona__nombre="A-1", numero=1)
        for num, confiable in ((1, True), (2, False)):
            imagen = self.disparo(self.actual, num, confiable)
            imagen.hilera, imagen.ruta_miniatura = hilera, f"miniaturas/{self.actual.pk}/{num}.jpg"
            imagen.save()

    def test_panel_enlaza_imagenes_y_comparacion(self):
        panel = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "fecha": "2026-10-12", "parcial": 1})
        self.assertContains(panel, 'href="/zonas/A-1/imagenes/?fecha=2026-10-12"')
        self.assertContains(panel, "/reportes/?s-hileras=")
        self.assertContains(panel, "s-desde=2026-10-05&amp;s-hasta=2026-10-12&amp;abrir=seguimiento#seguimiento")

    def test_descargar_reporte_de_que_revisar_hoy(self):
        respuesta = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "fecha": "2026-10-12"})
        self.assertContains(respuesta, 'href="/reportes/operativo-vuelo/pdf/?fecha=2026-10-12"')
        self.assertContains(respuesta, "Descargar reporte")

    def test_imagenes_de_la_zona_por_hilera(self):
        respuesta = self.client.get(reverse("interfaz:zona_imagenes", args=["A-1"]), {"fecha": "2026-10-12"})
        grupo, = respuesta.context["grupos"]
        self.assertEqual((grupo["titulo"], grupo["nivel"]), ("Hilera 1", "danger"))
        self.assertEqual([(f["texto"], f["usada"]) for f in grupo["fotos"]], [("Disparo 1", True), ("Disparo 2", False)])
        self.assertIn("menos verdes", grupo["frases"][0])
        self.assertContains(respuesta, "no se usó en el análisis")
        self.assertContains(respuesta, f'src="/media/miniaturas/{self.actual.pk}/1.jpg"')

    def test_zona_inexistente(self):
        self.assertEqual(self.client.get(reverse("interfaz:zona_imagenes", args=["Z-9"])).status_code, 404)

    def test_las_hileras_de_la_zona_se_pueden_elegir(self):
        # Van debajo del mapa (#hileras-zona), no en el panel.
        pagina = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "fecha": "2026-10-12"})
        self.assertContains(pagina, 'id="hileras-zona"')
        self.assertContains(pagina, 'href="?zona=A-1&amp;hilera=1&amp;fecha=2026-10-12"')
        self.assertContains(pagina, "Hileras zona A-1")

    def test_panel_de_una_hilera(self):
        panel = self.client.get(reverse("interfaz:zonas"),
                                {"zona": "A-1", "hilera": 1, "fecha": "2026-10-12", "parcial": 1})
        self.assertEqual(panel.context["hilera_sel"]["nivel"], "danger")
        self.assertContains(panel, "Hilera 1</h2>")
        self.assertContains(panel, "Las hojas están menos verdes que en el resto de las hileras.")
        self.assertContains(panel, "Revisar hoy en terreno.")
        self.assertContains(panel, "Nueva en este vuelo")
        self.assertNotContains(panel, "Toda la zona")
        pagina = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "hilera": 1, "fecha": "2026-10-12"})
        self.assertContains(pagina, 'aria-current="true">1</a>')
        self.assertContains(pagina, "Estado hilera seleccionada (1):")
        # Los botones quedan solo para esa hilera.
        self.assertContains(panel, 'href="/zonas/A-1/imagenes/?fecha=2026-10-12&amp;hilera=1"')
        pk = Hilera.objects.get(zona__nombre="A-1", numero=1).pk
        self.assertContains(panel, f"/reportes/?s-hileras={pk}&amp;s-desde=")

    def test_manchas_bajo_el_umbral_no_se_marcan_en_la_foto(self):
        regiones = [{"x": 0.4, "y": 0.2, "w": 0.003, "h": 0.003, "etiqueta": "Anomalía detectada"}]
        self.resultado(self.actual, 2, "VERDE", {"valida": True, "activadas": [], "regiones": regiones,
                                                 "referencia_limitada": True})
        self.resultado(self.actual, 3, "AMARILLO", {"valida": True, "activadas": ["daño foliar %"],
                                                    "regiones": regiones})
        sana = self.client.get(reverse("interfaz:zonas"),
                               {"zona": "A-1", "hilera": 2, "fecha": "2026-10-12", "parcial": 1})
        self.assertEqual(sana.context["hilera_sel"]["foto"]["detecciones"], [])
        self.assertNotContains(sana, "con manchas en la foto")
        manchada = self.client.get(reverse("interfaz:zonas"),
                                   {"zona": "A-1", "hilera": 3, "fecha": "2026-10-12", "parcial": 1})
        self.assertEqual(len(manchada.context["hilera_sel"]["foto"]["detecciones"]), 1)
        self.assertContains(manchada, "1 anomalía detectada")

    def test_la_foto_del_panel_se_puede_acercar(self):
        imagen = Imagen.objects.get(vuelo=self.actual, num_disparo=1)
        ResultadoHilera.objects.filter(vuelo=self.actual, hilera__numero=1).update(imagen_ref=imagen)
        panel = self.client.get(reverse("interfaz:zonas"),
                                {"zona": "A-1", "hilera": 1, "fecha": "2026-10-12", "parcial": 1})
        self.assertContains(panel, f'data-zoom data-original="/imagenes/{imagen.pk}/original/"')
        self.assertContains(panel, 'aria-label="Acercar"')
        # Se puede ampliar a pantalla completa, sin recortes (con la proporción de la foto).
        self.assertContains(panel, 'data-zoom-accion="expandir"')
        self.assertContains(panel, 'data-zoom-accion="cerrar"')
        self.assertContains(panel, 'style="--aspecto:1.3333"')
        self.assertContains(self.client.get(reverse("interfaz:zonas")), "interfaz/js/zoom.js")

    def test_hilera_sin_fotos_en_el_vuelo(self):
        panel = self.client.get(reverse("interfaz:zonas"),
                                {"zona": "A-1", "hilera": 4, "fecha": "2026-10-12", "parcial": 1})
        self.assertEqual(panel.context["hilera_sel"]["nivel"], "sin")
        self.assertContains(panel, "Esta hilera no se fotografió en este vuelo.")

    def test_hilera_de_otra_zona_muestra_la_zona(self):
        panel = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "hilera": 15, "parcial": 1})
        self.assertIsNone(panel.context["hilera_sel"])
        self.assertContains(panel, "Zona A-1</h2>")

    def test_imagenes_de_una_sola_hilera(self):
        otra = Hilera.objects.get(zona__nombre="A-1", numero=2)
        imagen = self.disparo(self.actual, 3, True)
        imagen.hilera, imagen.ruta_miniatura = otra, f"miniaturas/{self.actual.pk}/3.jpg"
        imagen.save()
        url = reverse("interfaz:zona_imagenes", args=["A-1"])
        self.assertEqual(len(self.client.get(url, {"fecha": "2026-10-12"}).context["grupos"]), 2)
        respuesta = self.client.get(url, {"fecha": "2026-10-12", "hilera": 2})
        self.assertEqual([g["titulo"] for g in respuesta.context["grupos"]], ["Hilera 2"])
        self.assertContains(respuesta, "Imágenes de la hilera 2")
        self.assertContains(respuesta, "Volver a la hilera")
        self.assertContains(respuesta, 'href="/zonas/?zona=A-1&amp;hilera=2&amp;fecha=2026-10-12"')

    def test_hilera_marcada_en_el_mapa(self):
        pagina = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "hilera": 1, "fecha": "2026-10-12"})
        self.assertContains(pagina, 'data-hilera="1" title="Hilera 1 · Acción inmediata" aria-current="true"')

    def test_sin_vuelo_anterior_el_boton_de_comparar_queda_desactivado(self):
        Vuelo.objects.filter(fecha=date(2026, 10, 5)).delete()
        panel = self.client.get(reverse("interfaz:zonas"), {"zona": "A-1", "parcial": 1})
        self.assertContains(panel, "Hace falta un vuelo anterior procesado")


class InspeccionFocalizadaTests(JornadaFicticia):
    """Columna derecha de Zonas: índices coloreados según las reglas del día y diagnóstico en palabras simples."""

    def setUp(self):
        super().setUp()
        vuelo = self.vuelo("A-1")
        self.resultado(vuelo, 1, "ROJO", {
            "valida": True, "activadas": ["z robusto NDRE"],
            "reglas": [{"regla": "z robusto NDRE", "nivel": "ROJO"}, {"regla": "suficiencia NDRE", "nivel": "AMARILLO"},
                       {"regla": "daño foliar %", "nivel": "VERDE"}]})
        ResultadoHilera.objects.filter(vuelo=vuelo).update(tipo_alerta="DEFICIENCIA")

    def test_indices_y_diagnostico_de_la_hilera(self):
        panel = self.client.get(reverse("interfaz:zonas"),
                                {"zona": "A-1", "hilera": 1, "fecha": "2026-10-12", "parcial": 1})
        insp = panel.context["insp"]
        self.assertEqual(insp["tonos"], {"ndre": "danger", "dano_foliar": "ok"})
        self.assertEqual(insp["estres"], "Alto")
        tarjetas = {t["clave"]: t for t in insp["tarjetas"]}
        # Una tarjeta por dato real (la comparación dice que no hay vuelo anterior, que también es un dato real).
        self.assertEqual(list(tarjetas), ["estres", "visto", "causa", "pauta", "previo", "tecnico"])
        self.assertEqual(tarjetas["causa"]["texto"], "Puede faltar abono o riego")
        self.assertEqual(tarjetas["visto"]["texto"], "Las hojas están menos verdes que en el resto de las hileras.")
        self.assertIn("NDRE bajo", tarjetas["tecnico"]["texto"])
        self.assertIn("Posible deficiencia nutricional", tarjetas["tecnico"]["texto"])
        self.assertEqual(tarjetas["tecnico"]["tag"], "Calibración relativa")
        self.assertContains(panel, "ct-indice ct-indice--danger")
        self.assertContains(panel, "Posible diagnóstico e interpretación agronómica")

    def test_oidio_es_una_causa_mas_de_la_hilera(self):
        ResultadoHilera.objects.filter(hilera__numero=1).update(motivo={
            "valida": True, "activadas": ["z robusto NDRE"], "oidio": True, "oidio_pct": 3.4,
            "reglas": [{"regla": "z robusto NDRE", "nivel": "ROJO"}]})
        panel = self.client.get(reverse("interfaz:zonas"),
                                {"zona": "A-1", "hilera": 1, "fecha": "2026-10-12", "parcial": 1})
        causa = {t["clave"]: t for t in panel.context["insp"]["tarjetas"]}["causa"]
        self.assertEqual(causa["lineas"], ["Puede faltar abono o riego",
                                           "Posibles manchas de oídio detectadas (por confirmar en terreno)"])
        self.assertContains(panel, "<p>Posibles manchas de oídio detectadas (por confirmar en terreno)</p>", html=True)
        tecnico = {t["clave"]: t for t in panel.context["insp"]["tarjetas"]}["tecnico"]
        self.assertIn("manchas blancas en 3,4 % del dosel (posible oídio)", tecnico["texto"])

    def test_ndvi_se_colorea_comparado_con_las_hileras_del_dia(self):
        vuelo = ResultadoHilera.objects.get(hilera__numero=1).vuelo
        for numero, ndvi in ((2, 0.70), (3, 0.71), (4, 0.69), (5, 0.72), (6, 0.70)):
            self.resultado(vuelo, numero, "VERDE")
            ResultadoHilera.objects.filter(vuelo=vuelo, hilera__numero=numero).update(ndvi=ndvi)

        def tono(numero, ndvi):
            ResultadoHilera.objects.filter(vuelo=vuelo, hilera__numero=numero).update(ndvi=ndvi)
            panel = self.client.get(reverse("interfaz:zonas"),
                                    {"zona": "A-1", "hilera": numero, "fecha": "2026-10-12", "parcial": 1})
            return panel.context["insp"]["tonos"].get("ndvi")

        # Mediana 0,70 y MAD 0,01: z = 0,6745·(x − 0,70)/0,01.
        self.assertEqual(tono(1, 0.40), "danger")   # muy bajo (z ≤ −3,5)
        self.assertEqual(tono(1, 0.66), "warn")     # bajo (−3,5 < z ≤ −2)
        self.assertEqual(tono(1, 0.70), "ok")
        self.assertEqual(tono(3, 0.71), "ok")

    def test_ndvi_sin_hileras_suficientes_no_se_colorea(self):
        panel = self.client.get(reverse("interfaz:zonas"),
                                {"zona": "A-1", "hilera": 1, "fecha": "2026-10-12", "parcial": 1})
        self.assertNotIn("ndvi", panel.context["insp"]["tonos"])

    def test_hilera_sin_vuelo_anterior(self):
        panel = self.client.get(reverse("interfaz:zonas"),
                                {"zona": "A-1", "hilera": 2, "fecha": "2026-10-12", "parcial": 1})
        self.assertEqual(panel.context["insp"]["estres"], "Sin datos")
        self.assertContains(panel, "Sin datos suficientes para saber si la hilera tiene estrés.")
        # No se inventan tarjetas: sin resultado no hay causa, comparación ni detalle técnico.
        claves = [t["clave"] for t in panel.context["insp"]["tarjetas"]]
        self.assertEqual(claves, ["estres", "visto", "pauta"])

