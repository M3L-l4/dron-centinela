"""Pruebas de los reportes de la pestaña Reportes (pantalla y PDF con la misma plantilla)."""

import os
import shutil
from datetime import date
from unittest import mock, skipUnless

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import reportes as rep
from .models import DanoMalla, Hilera, ResultadoHilera
from .servicios import pdf
from .tests import cargar_demo
from .tests_interfaz import JornadaFicticia
from .tests_malla import FECHA as FECHA_MALLA, BaseMalla

PDF_FALSO = b"%PDF-1.7 prueba"


def _hay_chromium():
    """Para la prueba con el navegador de verdad: Playwright y su Chromium (o CENTINELA_CHROMIUM)."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    if os.environ.get("CENTINELA_CHROMIUM"):
        return True
    try:
        with sync_playwright() as p:
            return os.path.exists(p.chromium.executable_path)
    except Exception:
        return False


class OperativoVueloTests(JornadaFicticia):
    """Tipo 1: hileras de una jornada para revisar en terreno."""

    def setUp(self):
        super().setUp()
        self.anterior = self.vuelo("A-1", fecha=date(2026, 10, 5))
        self.resultado(self.anterior, 1, "ROJO")
        self.vuelo_a1 = self.vuelo("A-1")
        self.resultado(self.vuelo_a1, 1, "ROJO", {"valida": True, "activadas": ["z robusto NDRE"]})
        self.resultado(self.vuelo_a1, 2, "AMARILLO")
        self.resultado(self.vuelo_a1, 3, "VERDE")
        self.resultado(self.vuelo_a1, 4, None, {"valida": False, "resumen": "datos insuficientes"})
        self.url = reverse("interfaz:reporte", args=["operativo-vuelo"])

    def datos(self, **filtros):
        return rep.contexto(rep.REPORTES["operativo-vuelo"], filtros)["reporte"]

    def test_por_defecto_el_ultimo_vuelo_solo_con_las_hileras_con_anomalias(self):
        reporte = self.client.get(self.url).context["reporte"]
        self.assertEqual(reporte["subtitulo"], "Vuelo del 12 oct 2026")
        self.assertEqual([f["nivel"] for f in reporte["filas"]], ["danger", "warn"])
        self.assertEqual((reporte["anomalias"], reporte["analizadas"], reporte["total"]), (2, 3, 4))
        self.assertEqual(reporte["conteo"], {"danger": 1, "warn": 1, "ok": 1, "sin": 1})
        self.assertEqual(reporte["filtro_texto"], "Revisar hoy y revisar pronto")
        self.assertEqual([(g["titulo"], len(g["filas"])) for g in reporte["grupos"]],
                         [("Revisar hoy", 1), ("Revisar pronto", 1)])

    def test_filtra_por_nivel(self):
        reporte = self.datos(fecha="2026-10-12", niveles=["danger"])
        self.assertEqual([f["nivel"] for f in reporte["filas"]], ["danger"])
        self.assertEqual(reporte["filtro_texto"], "Revisar hoy")
        # Las normales y las sin analizar nunca se listan, aunque se pidan.
        reporte = self.datos(fecha="2026-10-12", niveles=["todos"], sin_clasificar="on")
        self.assertEqual([f["nivel"] for f in reporte["filas"]], ["danger", "warn"])

    def test_sin_anomalias_no_hay_nada_que_revisar(self):
        ResultadoHilera.objects.filter(vuelo=self.vuelo_a1, nivel__in=["ROJO", "AMARILLO"]).update(nivel="VERDE")
        respuesta = self.client.get(self.url)
        self.assertEqual(respuesta.context["reporte"]["filas"], [])
        self.assertContains(respuesta, "Nada que revisar")
        self.assertContains(respuesta, "Algunas hileras no se pudieron analizar")
        self.assertNotContains(respuesta, "Hileras a revisar en terreno")

    def test_explica_cada_hilera_en_palabras_simples_sin_siglas(self):
        reporte = self.datos(fecha="2026-10-12", niveles=["todos"])
        urgente = reporte["filas"][0]["explicacion"]
        self.assertEqual(urgente["observaciones"], ["Las hojas están menos verdes que en el resto de las hileras."])
        self.assertEqual(urgente["que_hacer"], "Revisar hoy en terreno.")
        html = self.client.get(self.url).content.decode()
        self.assertIn("Qué se vio", html)
        self.assertIn("Qué hacer", html)
        self.assertNotIn("NDVI", html)
        self.assertIn("¿Cómo leer este reporte?", html)
        self.assertNotIn("z robusto", html)

    def test_todos_o_ningun_nivel_marcado_son_las_dos_anomalias(self):
        for niveles in (["todos"], [], ["todos", "warn"]):
            with self.subTest(niveles):
                self.assertEqual(len(self.datos(fecha="2026-10-12", niveles=niveles)["filas"]), 2)

    def test_otro_vuelo(self):
        reporte = self.datos(fecha="2026-10-05", niveles=["todos"])
        self.assertEqual((reporte["subtitulo"], reporte["total"]), ("Vuelo del 05 oct 2026", 1))

    def test_fecha_sin_vuelo_no_arma_el_reporte(self):
        respuesta = self.client.get(self.url, {"fecha": "2026-10-08"})
        self.assertIsNone(respuesta.context["reporte"])
        self.assertContains(respuesta, "Revisa los filtros")

    def test_pantalla_con_casillas_y_enlace_al_pdf_con_los_mismos_filtros(self):
        respuesta = self.client.get(self.url, {"fecha": "2026-10-12", "niveles": ["danger", "warn"]})
        self.assertContains(respuesta, '<h1 class="ct-page-title">Qué revisar hoy</h1>')
        self.assertContains(respuesta, 'href="/reportes/">')  # volver a Reportes
        self.assertContains(respuesta, 'href="/reportes/operativo-vuelo/pdf/?fecha=2026-10-12&amp;niveles=danger&amp;niveles=warn"')
        self.assertContains(respuesta, 'class="ct-casilla"', count=2)
        self.assertContains(respuesta, "Revisado en terreno")

    def test_los_filtros_se_aplican_solos(self):
        self.assertContains(self.client.get(self.url), "data-aplicar-solo")
        # En los ocultos (como la comparación que se abre desde Zonas) se sigue usando el botón Aplicar.
        self.assertNotContains(self.client.get(reverse("interfaz:reporte", args=["seguimiento"])), "data-aplicar-solo")

    def test_pdf_usa_la_misma_plantilla_sin_la_interfaz(self):
        with mock.patch("interfaz.views.html_a_pdf", return_value=PDF_FALSO) as convertir:
            respuesta = self.client.get(reverse("interfaz:reporte_pdf", args=["operativo-vuelo"]),
                                        {"fecha": "2026-10-12", "niveles": ["danger"]})
        self.assertEqual(respuesta["Content-Type"], "application/pdf")
        self.assertEqual(respuesta["Content-Disposition"], 'attachment; filename="reporte-operativo-vuelo-2026-10-12.pdf"')
        self.assertEqual(respuesta.content, PDF_FALSO)
        html = convertir.call_args.args[0]
        self.assertIn('class="ct-reporte"', html)
        self.assertIn("Revisar hoy", html)
        self.assertEqual(html.count('class="ct-casilla"'), 1)
        self.assertNotIn('class="ct-header"', html)
        self.assertNotIn('id="filtros-reporte"', html)
        self.assertIn(".ct-reporte-encabezado{", html)  # el CSS va incrustado
        self.assertEqual(convertir.call_args.kwargs["titulo"], "Qué revisar hoy en el cultivo")

    def test_sin_playwright_vuelve_a_la_pantalla_con_el_aviso(self):
        error = pdf.PdfNoDisponible("Falta el navegador que genera los PDF.")
        with mock.patch("interfaz.views.html_a_pdf", side_effect=error):
            respuesta = self.client.get(reverse("interfaz:reporte_pdf", args=["operativo-vuelo"]),
                                        {"fecha": "2026-10-12", "niveles": ["warn"]}, follow=True)
        self.assertRedirects(respuesta, self.url + "?fecha=2026-10-12&niveles=warn")
        self.assertContains(respuesta, "No se pudo generar el PDF. Falta el navegador")

    @skipUnless(_hay_chromium(), "Playwright o su Chromium no están instalados")
    def test_pdf_real_con_chromium(self):
        respuesta = self.client.get(reverse("interfaz:reporte_pdf", args=["operativo-vuelo"]))
        self.assertEqual(respuesta["Content-Type"], "application/pdf")
        self.assertTrue(respuesta.content.startswith(b"%PDF"))


class LenguajeSimpleTests(TestCase):
    """Cada regla de la clasificación se cuenta como lo que se vería en la planta."""

    def resultado(self, nivel="ROJO", tipo="DEFICIENCIA", dano=None, **motivo):
        from .models import ResultadoHilera
        return ResultadoHilera(nivel=nivel, tipo_alerta=tipo, dano_foliar_pct=dano, motivo=motivo)

    def test_reglas(self):
        from . import lenguaje
        r = self.resultado(tipo="ENFERMEDAD", dano=17.6,
                           activadas=["suficiencia GNDVI", "cambio NDRE neto de tendencia", "daño foliar %"],
                           regiones=[{}, {}])
        self.assertEqual(lenguaje.observaciones(r), [
            "Las hojas están menos verdes que en el resto de las hileras.",
            "Perdieron verdor desde el vuelo anterior, más que el resto de la casa sombra.",
            "Cerca del 18 % de las hojas se ve amarillo, café o seco.",
        ])
        self.assertEqual(lenguaje.causa(r), "Puede ser una enfermedad o plaga en las hojas")
        normal = self.resultado(nivel="VERDE", tipo="NINGUNA", activadas=[])
        self.assertEqual(lenguaje.observaciones(normal), ["Se ve igual que el resto de las hileras."])
        self.assertEqual(lenguaje.causa(normal), "")

    def test_oidio_se_suma_a_las_causas(self):
        from . import lenguaje
        from .servicios.procesador import hay_oidio
        umbrales = {"oidio": {"porcentaje_minimo": 2.5}}
        self.assertTrue(hay_oidio(2.5, umbrales))
        self.assertFalse(hay_oidio(2.4, umbrales))
        self.assertFalse(hay_oidio(None, umbrales))
        con = self.resultado(tipo="ENFERMEDAD", activadas=[], oidio=True, oidio_pct=3.1)
        self.assertEqual(lenguaje.causas(con), ["Puede ser una enfermedad o plaga en las hojas",
                                                "Posibles manchas de oídio detectadas (por confirmar en terreno)"])
        # También en una hilera normal en los índices: el oídio puede verse antes de que baje el verdor.
        normal = self.resultado(nivel="VERDE", tipo="NINGUNA", activadas=[], oidio=True, oidio_pct=3.1)
        self.assertEqual(lenguaje.causas(normal), ["Posibles manchas de oídio detectadas (por confirmar en terreno)"])
        self.assertEqual(lenguaje.explicar(normal, "ok")["oidio"], lenguaje.OIDIO)
        self.assertEqual(lenguaje.causas(self.resultado(activadas=[], oidio=False, oidio_pct=1.0)),
                         ["Puede faltar abono o riego"])

    def test_referencia_limitada_lo_dice(self):
        from . import lenguaje
        r = self.resultado(nivel="VERDE", tipo="NINGUNA", activadas=[], referencia_limitada=True)
        self.assertEqual(lenguaje.observaciones(r), ["No se ven hojas amarillas, cafés ni secas."])
        r = self.resultado(dano=20, activadas=["daño foliar %"], referencia_limitada=True)
        self.assertEqual(lenguaje.observaciones(r), ["Cerca del 20 % de las hojas se ve amarillo, café o seco."])

    def test_sin_analizar(self):
        from . import lenguaje
        casos = (({"sin_dron": True}, "no son de la cámara del dron"),
                 ({"disparos_excluidos": [{"motivo": "RE: la alineación ECC no convergió"}]}, "salieron movidas"),
                 ({"resumen": "referencia insuficiente (3 hileras válidas; se exigen 6)"}, "muy pocas hileras"))
        for motivo, texto in casos:
            with self.subTest(texto):
                self.assertIn(texto, lenguaje.observaciones(self.resultado(nivel=None, tipo=None, **motivo))[0])


class TendenciaTests(JornadaFicticia):
    """Tipo 2: evolución de las alertas en un período."""

    def setUp(self):
        super().setUp()
        for fecha, niveles in ((date(2026, 10, 5), ["ROJO", "VERDE"]), (date(2026, 10, 12), ["ROJO", "AMARILLO"]),
                               (date(2026, 10, 19), ["AMARILLO", "VERDE"])):
            vuelo = self.vuelo("A-1", fecha=fecha)
            for numero, nivel in zip((1, 2), niveles):
                r = self.resultado(vuelo, numero, nivel)
                if nivel == "ROJO":
                    r.tipo_alerta = "DEFICIENCIA"
                    r.save()
        otra = self.vuelo("B-1", fecha=date(2026, 10, 12))
        self.resultado(otra, 3, "AMARILLO")
        self.url = reverse("interfaz:reporte", args=["tendencia"])

    def datos(self, **filtros):
        base = {"periodo": "personalizado", "desde": "2026-10-01", "hasta": "2026-10-31", "zona": "todas",
                "niveles": ["todos"]}
        return rep.contexto(rep.REPORTES["tendencia"], {**base, **filtros})["reporte"]

    def test_resumen_historial_y_ranking_del_periodo(self):
        reporte = self.datos()
        self.assertEqual((reporte["vuelos"], reporte["hileras_alerta"], reporte["alertas"]), (3, 3, 5))
        self.assertEqual([(h["accion"], h["observacion"]) for h in reporte["historial"]], [(1, 0), (1, 2), (0, 1)])
        self.assertEqual(reporte["historial"][1]["alto_observacion"], 66.7)
        primera = reporte["ranking"][0]
        self.assertEqual((primera["zona"], primera["hilera"], primera["veces"], primera["ultimo_nivel"]),
                         ("A-1", 1, 3, "warn"))
        self.assertEqual(reporte["mas_frecuente"]["texto"], "Falta de abono o riego (posible)")

    def test_niveles_solo_filtran_el_detalle(self):
        reporte = self.datos(niveles=["danger"])
        self.assertEqual({f["nivel"] for f in reporte["detalle"]}, {"danger"})
        self.assertEqual(reporte["alertas"], 5)

    def test_zona(self):
        reporte = self.datos(zona="B-1")
        self.assertEqual((reporte["vuelos"], reporte["alertas"]), (3, 1))
        self.assertEqual(reporte["zona_texto"], "zona B-1")

    def test_periodo_relativo_a_hoy(self):
        with mock.patch("interfaz.reportes.timezone.localdate", return_value=date(2026, 10, 20)):
            reporte = self.datos(periodo="semana", desde="", hasta="")
        self.assertEqual(reporte["vuelos"], 1)
        self.assertEqual(reporte["subtitulo"], "Del 14 oct 2026 al 20 oct 2026")

    def test_personalizado_sin_fechas_o_al_reves(self):
        for desde, hasta in (("", "2026-10-31"), ("2026-10-31", "2026-10-01")):
            with self.subTest(desde=desde, hasta=hasta):
                respuesta = self.client.get(self.url, {"periodo": "personalizado", "desde": desde, "hasta": hasta,
                                                       "zona": "todas"})
                self.assertIsNone(respuesta.context["reporte"])
                self.assertContains(respuesta, "Revisa los filtros")

    def test_grafico_en_css_igual_en_pantalla_y_pdf(self):
        consulta = {"periodo": "personalizado", "desde": "2026-10-01", "hasta": "2026-10-31", "zona": "todas"}
        pantalla = self.client.get(self.url, consulta)
        self.assertContains(pantalla, 'class="ct-barra"', count=3)
        with mock.patch("interfaz.views.html_a_pdf", return_value=PDF_FALSO) as convertir:
            respuesta = self.client.get(reverse("interfaz:reporte_pdf", args=["tendencia"]), consulta)
        self.assertEqual(respuesta["Content-Disposition"],
                         'attachment; filename="reporte-tendencia-2026-10-01-a-2026-10-31.pdf"')
        html = convertir.call_args.args[0]
        self.assertEqual(html.count('class="ct-barra"'), 3)
        self.assertIn('style="height:66.7%"', html)
        self.assertNotIn("<canvas", html)

    def test_periodo_sin_vuelos(self):
        reporte = self.datos(desde="2026-09-01", hasta="2026-09-30")
        self.assertEqual(reporte["vuelos"], 0)
        respuesta = self.client.get(self.url, {"periodo": "personalizado", "desde": "2026-09-01",
                                               "hasta": "2026-09-30", "zona": "todas"})
        self.assertContains(respuesta, "No hubo vuelos interiores procesados en este período")


class SeguimientoTests(JornadaFicticia):
    """Tipo 4: evolución de las hileras intervenidas, comparadas con lo normal de cada jornada."""

    def setUp(self):
        super().setUp()
        # Hilera 1 de A-1 tratada: sube respecto de la mediana. Hilera 2 sin cambios. Las demás dan la mediana.
        datos = {date(2026, 10, 5): (0.70, 0.20), date(2026, 10, 12): (0.75, 0.25), date(2026, 10, 19): (0.80, 0.30)}
        for fecha, (ndvi, ndre) in datos.items():
            vuelo = self.vuelo("A-1", fecha=fecha)
            for numero, nivel in ((1, "ROJO"), (2, "VERDE"), (3, "VERDE"), (4, "VERDE")):
                r = self.resultado(vuelo, numero, nivel if fecha != date(2026, 10, 19) or numero != 1 else "AMARILLO")
                r.ndvi, r.ndre = (ndvi, ndre) if numero == 1 else (0.85, 0.33)
                r.save()
        from .models import Hilera
        self.h1 = Hilera.objects.get(zona__nombre="A-1", numero=1).pk
        self.h2 = Hilera.objects.get(zona__nombre="A-1", numero=2).pk
        self.url = reverse("interfaz:reporte", args=["seguimiento"])

    def datos(self, **filtros):
        base = {"hileras": [str(self.h1), str(self.h2)], "desde": "2026-10-05", "hasta": "2026-10-19"}
        return rep.contexto(rep.REPORTES["seguimiento"], {**base, **filtros})["reporte"]

    def test_mejoro_y_se_mantiene_en_palabras_simples(self):
        reporte = self.datos()
        uno, dos = reporte["tarjetas"]
        self.assertEqual((uno["veredicto"]["clave"], dos["veredicto"]["clave"]), ("mejoro", "mantiene"))
        self.assertIn("la planta tiene más vigor y las hojas están más verdes", uno["veredicto"]["nota"])
        self.assertIn("Pasó de «Acción inmediata» a «Observación»", uno["veredicto"]["nota"])
        self.assertIn("ni el vigor de la planta ni el verdor de las hojas cambiaron", dos["veredicto"]["nota"])
        self.assertEqual(reporte["conteo"]["mejoro"], 1)

    def test_empeoro_con_umbral_de_umbrales_toml(self):
        with mock.patch("interfaz.reportes.cargar_umbrales", return_value={"seguimiento": {"cambio_minimo": 0.5}}):
            self.assertEqual(self.datos()["tarjetas"][0]["veredicto"]["clave"], "mantiene")
        reporte = self.datos(desde="2026-10-19", hasta="2026-10-19")
        self.assertEqual(reporte["tarjetas"][0]["veredicto"]["clave"], "sin_datos")

    def test_por_defecto_las_hileras_en_alerta_del_ultimo_vuelo(self):
        form = self.client.get(self.url).context["form"]
        self.assertEqual(form.cleaned_data["hileras"], [self.h1])
        self.assertEqual(form.cleaned_data["desde"], date(2026, 10, 5))

    def test_limite_de_hileras_y_rango_al_reves(self):
        from .models import Hilera
        muchas = [str(pk) for pk in Hilera.objects.values_list("pk", flat=True)[:7]]
        for consulta in ({"hileras": muchas, "desde": "2026-10-05", "hasta": "2026-10-19"},
                         {"hileras": [str(self.h1)], "desde": "2026-10-19", "hasta": "2026-10-05"},
                         {"desde": "2026-10-05", "hasta": "2026-10-19"}):
            with self.subTest(consulta=consulta):
                respuesta = self.client.get(self.url, consulta)
                self.assertIsNone(respuesta.context["reporte"])
                self.assertContains(respuesta, "Revisa los filtros")

    def test_grafico_svg_sin_coma_decimal_y_sin_chartjs(self):
        consulta = {"hileras": [str(self.h1)], "desde": "2026-10-05", "hasta": "2026-10-19"}
        with mock.patch("interfaz.views.html_a_pdf", return_value=PDF_FALSO) as convertir:
            respuesta = self.client.get(reverse("interfaz:reporte_pdf", args=["seguimiento"]), consulta)
        self.assertEqual(respuesta["Content-Disposition"],
                         'attachment; filename="reporte-seguimiento-2026-10-05-a-2026-10-19.pdf"')
        html = convertir.call_args.args[0]
        self.assertEqual(html.count('class="ct-graf-linea"'), 2)
        self.assertNotRegex(html, r'(cx|cy|x|y)="\d+,\d')
        self.assertNotIn("<canvas", html)
        self.assertIn("¿Cómo leer este reporte?", html)


class OperativoMallaTests(BaseMalla):
    """Tipo 3: roturas para reparar, por vuelo exterior o acumuladas."""

    def setUp(self):
        super().setUp()
        from .models import SectorMalla, Vuelo
        self.lateral = SectorMalla.objects.get(codigo="LATERAL-N")
        self.grave = self.dano(severidad="GRAVE", estado="CONFIRMADO", origen="MANUAL")
        self.leve = self.dano(self.foto(2, sector=self.lateral), severidad="LEVE", estado="CONFIRMADO")
        self.pendiente = self.dano(severidad="MODERADA")
        self.descartada = self.dano(severidad="GRAVE", estado="DESCARTADO")
        self.anterior = Vuelo.objects.create(fecha=date(2026, 11, 1), tipo=Vuelo.Tipo.EXTERIOR,
                                             estado=Vuelo.Estado.PROCESADO)
        self.vieja = self.dano(self.foto(1, vuelo=self.anterior), severidad="MODERADA", estado="CONFIRMADO")
        self.url = reverse("interfaz:reporte", args=["operativo-malla"])

    def datos(self, **filtros):
        return rep.contexto(rep.REPORTES["operativo-malla"], filtros)["reporte"]

    def ids(self, reporte):
        return [f["id"] for f in reporte["filas"]]

    def test_por_defecto_todo_lo_sin_reparar_de_la_mas_grave_a_la_mas_leve(self):
        reporte = self.client.get(self.url).context["reporte"]
        self.assertEqual(reporte["subtitulo"], "Roturas sin reparar de todos los vuelos exteriores")
        self.assertTrue(reporte["acumulado"])
        self.assertEqual(self.ids(reporte), [self.grave.pk, self.vieja.pk, self.pendiente.pk, self.leve.pk])
        self.assertEqual(reporte["conteo"], {"Grave": 1, "Moderada": 2, "Leve": 1})
        self.assertEqual([(g["titulo"], len(g["filas"])) for g in reporte["grupos"]],
                         [("Roturas graves", 1), ("Roturas moderadas", 2), ("Roturas leves", 1)])

    def test_un_vuelo_exterior(self):
        reporte = self.datos(alcance=FECHA_MALLA.isoformat(), gravedad=["todos"], estado="todas")
        self.assertEqual(reporte["subtitulo"], "Vuelo exterior del 10 nov 2026")
        self.assertEqual(self.ids(reporte), [self.grave.pk, self.pendiente.pk, self.leve.pk])
        self.assertEqual([(s["codigo"], s["total"]) for s in reporte["sectores"]], [("TECHO-3", 2), ("LATERAL-N", 1)])

    def test_solo_confirmadas_y_por_gravedad(self):
        reporte = self.datos(alcance=FECHA_MALLA.isoformat(), gravedad=["GRAVE", "LEVE"], estado="confirmadas")
        self.assertEqual(self.ids(reporte), [self.grave.pk, self.leve.pk])
        self.assertEqual(reporte["filtro_texto"], "Grave, Leve · solo confirmadas")

    def test_acumulado_junta_los_vuelos_y_deja_fuera_las_reparadas(self):
        DanoMalla.objects.filter(pk=self.leve.pk).update(reparado_en=timezone.now())
        reporte = self.datos(alcance="pendientes", gravedad=["todos"], estado="todas")
        self.assertEqual(set(self.ids(reporte)), {self.grave.pk, self.pendiente.pk, self.vieja.pk})
        self.assertTrue(reporte["acumulado"])
        self.assertEqual(reporte["archivo"], "pendientes")

    def test_en_un_vuelo_las_reparadas_no_se_listan(self):
        DanoMalla.objects.filter(pk=self.grave.pk).update(reparado_en=timezone.now())
        reporte = self.datos(alcance=FECHA_MALLA.isoformat(), gravedad=["todos"], estado="todas")
        self.assertNotIn(self.grave.pk, self.ids(reporte))
        self.assertEqual((reporte["por_reparar"], reporte["reparadas"]), (2, 1))
        self.assertEqual(reporte["conteo"]["Grave"], 0)

    def test_sin_roturas_por_reparar_no_hay_nada_que_reparar(self):
        DanoMalla.objects.update(reparado_en=timezone.now())
        respuesta = self.client.get(self.url, {"alcance": FECHA_MALLA.isoformat(), "estado": "todas"})
        self.assertEqual(respuesta.context["reporte"]["filas"], [])
        self.assertContains(respuesta, "Nada que reparar")
        self.assertNotContains(respuesta, "Roturas a reparar en terreno")

    def test_los_filtros_se_aplican_solos(self):
        self.assertContains(self.client.get(self.url), "data-aplicar-solo")

    def test_marcar_y_desmarcar_reparada_vuelve_al_reporte(self):
        volver = self.url + "?alcance=pendientes&estado=todas"
        url = reverse("interfaz:reporte_reparado", args=[self.grave.pk])
        respuesta = self.client.post(url, {"reparado": "1", "volver": volver})
        self.assertRedirects(respuesta, volver, fetch_redirect_response=False)
        self.grave.refresh_from_db()
        self.assertIsNotNone(self.grave.reparado_en)
        self.client.post(url, {"reparado": "0", "volver": "https://otro.sitio/"})
        self.grave.refresh_from_db()
        self.assertIsNone(self.grave.reparado_en)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_volver_a_otro_sitio_se_ignora(self):
        respuesta = self.client.post(reverse("interfaz:reporte_reparado", args=[self.grave.pk]),
                                     {"reparado": "1", "volver": "https://otro.sitio/"})
        self.assertRedirects(respuesta, self.url, fetch_redirect_response=False)

    def test_botones_solo_en_pantalla_y_recuadro_de_la_rotura_en_el_pdf(self):
        filtros = {"alcance": FECHA_MALLA.isoformat(), "gravedad": "todos", "estado": "todas"}
        pantalla = self.client.get(self.url, filtros)
        self.assertContains(pantalla, "Marcar reparada", count=3)
        with mock.patch("interfaz.views.html_a_pdf", return_value=PDF_FALSO) as convertir:
            respuesta = self.client.get(reverse("interfaz:reporte_pdf", args=["operativo-malla"]), filtros)
        self.assertEqual(respuesta["Content-Disposition"],
                         'attachment; filename="reporte-operativo-malla-2026-11-10.pdf"')
        html = convertir.call_args.args[0]
        self.assertNotIn("Marcar reparada", html)
        self.assertEqual(html.count('class="ct-casilla"'), 3)
        self.assertIn("TECHO-3", html)

    def test_sin_vuelos_exteriores(self):
        from .models import Vuelo
        Vuelo.objects.all().delete()
        self.assertContains(self.client.get(self.url), "Todavía no hay vuelos procesados para este reporte")


class AuditoriaMallaTests(BaseMalla):
    """Tipo 5: todos los sectores con su estado en un vuelo exterior."""

    def setUp(self):
        super().setUp()
        from .models import SectorMalla
        self.dano(severidad="GRAVE", estado="CONFIRMADO", origen="MANUAL")
        self.lateral = self.foto(2, sector=SectorMalla.objects.get(codigo="LATERAL-N"))
        self.lateral.revisada_en = timezone.now()
        self.lateral.save()
        self.url = reverse("interfaz:reporte", args=["auditoria-malla"])

    def test_todos_los_sectores_con_su_estado(self):
        reporte = self.client.get(self.url).context["reporte"]
        self.assertEqual(len(reporte["filas"]), 10)
        estados = {f["codigo"]: f["estado"]["clave"] for f in reporte["filas"]}
        self.assertEqual((estados["TECHO-3"], estados["LATERAL-N"], estados["TECHO-1"]),
                         ("grave", "sin_danos", "sin_fotos"))
        self.assertEqual(reporte["revisados"], 2)
        self.assertEqual(reporte["desglose"], "1 grave")
        self.assertFalse(reporte["completa"])
        self.assertEqual([f["codigo"] for f in reporte["filas"]][:3], ["LATERAL-N", "LATERAL-O", "TECHO-1"])

    def test_esquema_enlaza_a_la_pestana_malla_y_sale_en_el_pdf(self):
        pantalla = self.client.get(self.url)
        self.assertContains(pantalla, 'href="/malla/?fecha=2026-11-10&amp;sector=TECHO-3"')
        with mock.patch("interfaz.views.html_a_pdf", return_value=PDF_FALSO) as convertir:
            respuesta = self.client.get(reverse("interfaz:reporte_pdf", args=["auditoria-malla"]))
        self.assertEqual(respuesta["Content-Disposition"],
                         'attachment; filename="reporte-auditoria-malla-2026-11-10.pdf"')
        html = convertir.call_args.args[0]
        self.assertEqual(html.count('class="ct-sector '), 10)
        self.assertIn("Revisión incompleta", html)

    def test_pestana_malla_sigue_enlazando_a_si_misma(self):
        self.assertContains(self.client.get(reverse("interfaz:malla")), 'href="?fecha=2026-11-10&amp;sector=TECHO-3"')


class ReportesGeneralTests(JornadaFicticia):
    def test_tipo_desconocido(self):
        self.assertEqual(self.client.get(reverse("interfaz:reporte", args=["otro"])).status_code, 404)
        self.assertEqual(self.client.get(reverse("interfaz:reporte_pdf", args=["otro"])).status_code, 404)

    def test_sin_vuelos_procesados(self):
        respuesta = self.client.get(reverse("interfaz:reporte", args=["operativo-vuelo"]))
        self.assertContains(respuesta, "Todavía no hay vuelos procesados para este reporte")
        self.assertNotContains(respuesta, 'id="descargar-pdf"')
        pdf_vacio = self.client.get(reverse("interfaz:reporte_pdf", args=["operativo-vuelo"]), follow=True)
        self.assertContains(pdf_vacio, "No hay datos para generar el PDF")

    def test_la_pestana_abre_con_el_resumen_del_cultivo(self):
        anterior = self.vuelo("A-1", fecha=date(2026, 10, 5))
        self.resultado(anterior, 2, "VERDE")
        vuelo = self.vuelo("A-1")
        self.resultado(vuelo, 1, "ROJO", {"valida": True, "activadas": ["z robusto NDRE"]})
        self.resultado(vuelo, 2, "AMARILLO")
        self.resultado(vuelo, 3, "VERDE")
        respuesta = self.client.get(reverse("interfaz:reportes"))
        cultivo = respuesta.context["cultivo"]
        self.assertEqual((cultivo["conteo"]["danger"], cultivo["conteo"]["warn"], cultivo["conteo"]["ok"]), (1, 1, 1))
        self.assertEqual((cultivo["diferencia"], cultivo["anterior"]), (2, date(2026, 10, 5)))
        self.assertEqual((cultivo["problemas"], cultivo["total"]), (2, 3))
        self.assertEqual(cultivo["urgentes"][0]["frase"], "Las hojas están menos verdes que en el resto de las hileras.")
        self.assertContains(respuesta, "▲ 2 más")
        self.assertEqual([u["etiqueta"] for u in cultivo["urgentes"]], ["Revisar hoy", "Revisar pronto"])
        # Solo el cultivo: ni resumen de la malla ni enlaces a los reportes operativos.
        self.assertNotIn("resumen", respuesta.context)
        self.assertNotContains(respuesta, "Roturas sin reparar")
        self.assertNotContains(respuesta, "Ver reporte completo")

    def test_los_reportes_ocultos_siguen_abriendo_y_vuelven_a_reportes(self):
        respuesta = self.client.get(reverse("interfaz:reporte", args=["tendencia"]))
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, 'href="/reportes/">')
        self.assertNotContains(respuesta, 'class="ct-boton"')


class IncrustarRecursosTests(TestCase):
    def setUp(self):
        cargar_demo()

    def test_static_como_data_uri_y_lo_desconocido_queda_igual(self):
        html = pdf.incrustar_recursos('<img src="/static/interfaz/img/foto-sana.svg"><img src="/static/no-existe.png">')
        self.assertIn('src="data:image/svg+xml;base64,', html)
        self.assertIn('src="/static/no-existe.png"', html)

    def test_media_fuera_de_media_root_no_se_lee(self):
        self.assertIn("/media/../config/settings.py", pdf.incrustar_recursos('<img src="/media/../config/settings.py">'))

    def test_css_con_las_fuentes_incrustadas(self):
        css = pdf.css_incrustado()
        self.assertIn("url(\"data:font/woff2;base64,", css)
        self.assertNotIn("../fonts/", css)


class AnalisisTests(JornadaFicticia):
    """Pestaña Análisis: tendencia y seguimiento como acordeones, cada uno con sus filtros (prefijos t- y s-)."""

    def setUp(self):
        super().setUp()
        anterior = self.vuelo("A-1", fecha=date(2026, 10, 5))
        self.resultado(anterior, 1, "VERDE")
        self.resultado(anterior, 2, "VERDE")
        actual = self.vuelo("A-1")
        self.resultado(actual, 1, "ROJO", {"valida": True, "activadas": ["z robusto NDRE"]})
        self.resultado(actual, 2, "AMARILLO")
        self.h1 = Hilera.objects.get(zona__nombre="A-1", numero=1).pk
        self.h2 = Hilera.objects.get(zona__nombre="A-1", numero=2).pk
        self.tendencia = {"t-periodo": "personalizado", "t-desde": "2026-10-01", "t-hasta": "2026-10-31",
                          "t-zona": "todas"}
        self.seguimiento = {"s-hileras": [self.h2], "s-desde": "2026-10-05", "s-hasta": "2026-10-12"}

    def test_acordeones_cerrados_por_defecto(self):
        respuesta = self.client.get(reverse("interfaz:reportes"))
        self.assertContains(respuesta, '<details class="ct-card ct-acordeon" id="tendencia" data-recargable>', html=False)
        self.assertContains(respuesta, '<details class="ct-card ct-acordeon" id="seguimiento" data-recargable>', html=False)
        # El seguimiento ya trae por defecto las hileras en alerta del último vuelo.
        tarjetas = respuesta.context["seguimiento"]["reporte"]["tarjetas"]
        self.assertEqual([t["hilera"] for t in tarjetas], [1, 2])
        self.assertEqual(respuesta.context["cultivo"]["problemas"], 2)

    def test_filtrar_la_tendencia_abre_solo_ese_acordeon_y_conserva_el_seguimiento(self):
        respuesta = self.client.get(reverse("interfaz:reportes"),
                                    {**self.tendencia, **self.seguimiento, "abrir": "tendencia"})
        self.assertTrue(respuesta.context["tendencia"]["abierto"])
        self.assertFalse(respuesta.context["seguimiento"]["abierto"])
        self.assertEqual(respuesta.context["tendencia"]["reporte"]["vuelos"], 2)
        # Los filtros de un acordeón no se mezclan con los del otro (los dos tienen «desde» y «hasta»).
        self.assertEqual([t["hilera"] for t in respuesta.context["seguimiento"]["reporte"]["tarjetas"]], [2])
        self.assertContains(respuesta, f'<input type="hidden" name="s-hileras" value="{self.h2}">', html=False)
        self.assertContains(respuesta, '<input type="hidden" name="t-zona" value="todas">', html=False)
        self.assertEqual(respuesta.context["recurrente"]["hilera"], 1)
        # «Lo normal ese día» se explica solo en el seguimiento, no en la tendencia.
        self.assertContains(respuesta, "<dt>Lo normal ese día</dt>", count=1, html=False)
        tendencia = respuesta.context["tendencia_general"]
        self.assertEqual((tendencia["clave"], tendencia["antes"], tendencia["despues"]), ("sube", 0, 2))

    def test_el_seguimiento_compara_el_primer_y_el_ultimo_vuelo(self):
        respuesta = self.client.get(reverse("interfaz:reportes"), {**self.seguimiento, "abrir": "seguimiento"})
        self.assertTrue(respuesta.context["seguimiento"]["abierto"])
        self.assertFalse(respuesta.context["tendencia"]["abierto"])
        tarjeta, = respuesta.context["seguimiento"]["reporte"]["tarjetas"]
        self.assertEqual((tarjeta["antes"]["fecha"], tarjeta["despues"]["fecha"]),
                         (date(2026, 10, 5), date(2026, 10, 12)))
        self.assertEqual((tarjeta["antes"]["nivel"], tarjeta["despues"]["nivel"]), ("ok", "warn"))
        self.assertContains(respuesta, "Vuelo del 5 de octubre 2026")

    def test_varias_hileras_se_ven_con_pestanas(self):
        consulta = {**self.seguimiento, "s-hileras": [self.h1, self.h2], "abrir": "seguimiento"}
        respuesta = self.client.get(reverse("interfaz:reportes"), consulta)
        self.assertContains(respuesta, 'role="tab"', count=2)
        self.assertContains(respuesta, "Todas las hileras en seguimiento")

    def test_errores_de_filtro_se_muestran_en_su_acordeon(self):
        respuesta = self.client.get(reverse("interfaz:reportes"),
                                    {"s-hileras": [self.h1], "s-desde": "2026-10-12", "s-hasta": "2026-10-05"})
        self.assertIsNone(respuesta.context["seguimiento"]["reporte"])
        self.assertTrue(respuesta.context["seguimiento"]["abierto"])
        self.assertContains(respuesta, "El vuelo «desde» es posterior a «hasta».")

