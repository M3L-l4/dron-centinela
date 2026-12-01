"""Pruebas de las funciones puras de procesamiento/ (sin Django)."""

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

import numpy as np

from procesamiento import (alineacion, calibracion, clasificacion, config, dano_foliar, filas, indices,
                           lectura, malla, mascara, oidio, pipeline, sintetico)

CFG = config.cargar_config()
UMBRALES = config.cargar_umbrales()


class ConfigTests(unittest.TestCase):
    def test_umbrales_tienen_fuente_y_estado(self):
        """Cada umbral de umbrales.toml lleva comentario con PROVISIONAL o HEURÍSTICA."""
        texto = (config.CARPETA / "umbrales.toml").read_text(encoding="utf-8")
        for linea in texto.splitlines():
            if "=" in linea and not linea.lstrip().startswith("#"):
                with self.subTest(linea):
                    self.assertIn("#", linea)
                    self.assertTrue("PROVISIONAL" in linea or "HEURÍSTICA" in linea or "[IH93]" in linea)

    def test_cambios_reemplazan_solo_lo_pedido(self):
        cfg = config.cargar_config(mascara={"metodo": "otsu_ndvi"})
        self.assertEqual(cfg["mascara"]["metodo"], "otsu_ndvi")
        self.assertEqual(cfg["mascara"]["cobertura_minima"], CFG["mascara"]["cobertura_minima"])


class LecturaTests(unittest.TestCase):
    def test_agrupa_por_disparo_y_separa_posicionamiento(self):
        nombres = [
            "DJI_20260910152425_0001_D.JPG", "DJI_20260910152425_0001_F.JPG",
            "DJI_20260910152425_0001_MS_G.TIF", "DJI_20260910152425_0001_MS_R.TIF",
            "DJI_20260910152425_0001_MS_RE.TIF", "DJI_20260910152425_0001_MS_NIR.TIF",
            "DJI_20260910153640_0002_MS_R.TIF",
            "DJI_202609101521_004_PPKNAV.nav", "DJI_202609101521_004_Timestamp.MRK", "notas.txt",
        ]
        grupo = lectura.agrupar_disparos(nombres, CFG["nombres"])
        self.assertEqual([d.num for d in grupo.disparos], [1, 2])
        self.assertEqual(set(grupo.disparos[0].archivos), {"RGB", "F", "G", "R", "RE", "NIR"})
        self.assertTrue(grupo.disparos[0].completo)
        self.assertFalse(grupo.disparos[1].completo)
        self.assertEqual(grupo.disparos[0].tomada_en, datetime(2026, 9, 10, 15, 24, 25))
        self.assertEqual(len(grupo.posicionamiento), 2)
        self.assertEqual(grupo.ignorados, ["notas.txt"])

    def test_lee_xmp_de_atributos(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "x.tif"
            ruta.write_bytes(b"II*\x00basura<x:xmpmeta xmlns:x='adobe:ns:meta/'><rdf:RDF "
                             b"xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'><rdf:Description "
                             b"xmlns:drone-dji='http://www.dji.com/drone-dji/1.0/' drone-dji:Irradiance='6470.5' "
                             b"drone-dji:BandName='NIR'/></rdf:RDF></x:xmpmeta>fin")
            xmp = lectura.leer_xmp(ruta)
        self.assertEqual(xmp, {"Irradiance": "6470.5", "BandName": "NIR"})
        self.assertEqual(lectura.numero(xmp, "Irradiance"), 6470.5)
        self.assertIsNone(lectura.numero(xmp, "Falta"))


class TextoTests(unittest.TestCase):
    def test_decimales_con_coma(self):
        from procesamiento import texto
        self.assertEqual(texto.decimal(0.4712, 3), "0,471")
        self.assertEqual(texto.decimal(None), "—")
        self.assertEqual(texto.umbral(-2.0), "-2")
        self.assertEqual(texto.umbral(0.85), "0,85")

    def test_motivo_de_alineacion_con_coma(self):
        bandas, _ = sintetico.disparo(condicion="sana", semilla=5)
        # Umbral imposible: el disparo queda no confiable y el motivo muestra los decimales con coma.
        cfg = dict(CFG["alineacion"], umbral_ecc=1.5)
        registro = alineacion.registrar(bandas["R"], bandas["R"], cfg)
        self.assertFalse(registro.confiable)
        self.assertRegex(registro.motivo, r"^alineación no confiable \(ECC \d,\d{3} < 1,50\)$")


class UmbralPorBandaTests(unittest.TestCase):
    def test_cada_banda_usa_su_umbral_o_el_general(self):
        cfg = {"umbral_ecc": 0.7, "umbral_ecc_banda": {"NIR": 0.22}}
        self.assertEqual(alineacion.umbral_de(cfg, "NIR"), 0.22)
        self.assertEqual(alineacion.umbral_de(cfg, "G"), 0.7)
        self.assertEqual(alineacion.umbral_de(cfg), 0.7)
        bandas, _ = sintetico.disparo(condicion="sana", semilla=5)
        registro = alineacion.registrar(bandas["R"], bandas["NIR"], dict(cfg, umbral_ecc=1.5), nombre_banda="NIR")
        self.assertTrue(registro.motivo == "" or "< 0,22" in registro.motivo)

    def test_correlacion_cruzada_distingue_la_misma_escena_de_otra(self):
        sana, _ = sintetico.disparo(condicion="sana", semilla=5)
        otra, _ = sintetico.disparo(condicion="sana", semilla=9)
        cfg = CFG["alineacion"]
        misma = alineacion.correlacion(sana["RE"], sana["NIR"], cfg)
        distinta = alineacion.correlacion(sana["RE"], otra["NIR"], cfg)
        self.assertGreater(misma, float(cfg["umbral_cruce_re_nir"]))
        self.assertLess(distinta, misma)


class CalibracionTests(unittest.TestCase):
    def test_sin_xmp_solo_normaliza_y_es_relativa(self):
        # Ec. 9 de la guía DJI: se normaliza por 2^bits (uint16 -> 65536).
        banda = calibracion.calibrar_banda(np.full((4, 4), 32768, np.uint16), {})
        np.testing.assert_allclose(banda.datos, 0.5)
        self.assertEqual(banda.pasos, [])
        self.assertIn("BlackLevel", banda.faltantes)
        self.assertEqual(calibracion.tipo_calibracion(CFG["calibracion"]), "RELATIVA")

    def test_aplica_negro_exposicion_y_sensor_solar(self):
        xmp = {"BlackLevel": "3200", "SensorGain": "2", "ExposureTime": "1000",
               "SensorGainAdjustment": "0.5", "Irradiance": "100", "VignettingFlag": "1", "DewarpFlag": "1"}
        banda = calibracion.calibrar_banda(np.full((2, 2), 3200 + 65535 // 5, np.uint16), xmp)
        esperado = (65535 // 5) / 65536 / (2 * 1000 / 1e6) * 0.5 / 100
        np.testing.assert_allclose(banda.datos, esperado, rtol=1e-5)
        self.assertEqual(banda.pasos, ["nivel de negro", "ganancia y exposición", "sensor de luz solar"])
        self.assertIn("CalibratedHMatrix", banda.faltantes)

    def test_distorsion_usa_el_centro_optico_calibrado(self):
        # Con coeficientes nulos, undistort no cambia la imagen; lo que importa es que use
        # CalibratedOpticalCenter (Paso 2 de la guía) y no lo omita si falta.
        imagen = np.random.default_rng(1).random((20, 30)).astype(np.float32)
        xmp = {"DewarpData": "2023-01-01;100,100,1,-1,0,0,0,0,0",
               "CalibratedOpticalCenterX": "14", "CalibratedOpticalCenterY": "9"}
        corregida, hecho = calibracion.corregir_distorsion(imagen, xmp)
        self.assertTrue(hecho)
        np.testing.assert_allclose(corregida, imagen, atol=1e-5)
        _, hecho = calibracion.corregir_distorsion(imagen, {"DewarpData": xmp["DewarpData"]})
        self.assertFalse(hecho)

    def test_plano_de_diseno_aplica_calibratedhmatrix(self):
        imagen = np.zeros((10, 10), np.float32)
        imagen[5, 5] = 1
        corregida, hecho = calibracion.plano_disenado(imagen, {"CalibratedHMatrix": "1,0,2,0,1,1,0,0,1"})
        self.assertTrue(hecho)
        self.assertEqual(float(corregida[6, 7]), 1.0)
        self.assertTrue(np.isnan(corregida[0, 0]))

    def test_vineteo_aumenta_hacia_los_bordes(self):
        xmp = {"VignettingData": "0.001, 0, 0, 0, 0, 0", "CalibratedOpticalCenterX": "2", "CalibratedOpticalCenterY": "2"}
        corregida, hecho = calibracion.corregir_vineteo(np.ones((5, 5), np.float32), xmp)
        self.assertTrue(hecho)
        self.assertAlmostEqual(float(corregida[2, 2]), 1.0)
        self.assertGreater(corregida[0, 0], corregida[2, 2])

    def test_completa_solo_con_panel_de_las_cuatro_bandas(self):
        self.assertEqual(calibracion.tipo_calibracion({"panel": {"G": 1, "R": 1, "RE": 1, "NIR": 1}}), "COMPLETA")
        self.assertEqual(calibracion.tipo_calibracion({"panel": {"R": 1}}), "RELATIVA")


class AlineacionTests(unittest.TestCase):
    def test_recupera_desplazamiento_conocido_con_error_menor_a_1_px(self):
        bandas, _ = sintetico.disparo(condicion="sana", semilla=11)
        for banda, (dx, dy) in sintetico.DESPLAZAMIENTOS.items():
            with self.subTest(banda):
                registro = alineacion.registrar(bandas["R"], bandas[banda], CFG["alineacion"])
                # banda(W·x) = R(x) y banda(x) = escena(x + d)  =>  W = traslación(-d)
                error = np.hypot(registro.matriz[0, 2] + dx, registro.matriz[1, 2] + dy)
                self.assertLess(error, 1.0)
                self.assertTrue(registro.confiable)

    def test_bajo_el_umbral_no_es_confiable(self):
        rng = np.random.default_rng(0)
        a = rng.random((120, 160)).astype(np.float32)
        b = rng.random((120, 160)).astype(np.float32)
        registro = alineacion.registrar(a, b, dict(CFG["alineacion"], escala_gruesa=None))
        self.assertFalse(registro.confiable)

    def test_candidatos_del_centro_optico(self):
        self.assertEqual(len(alineacion.candidatos_centro_optico(3, -2)), 2)
        self.assertEqual(len(alineacion.candidatos_centro_optico(None, None)), 1)
        self.assertEqual(alineacion.candidatos_centro_optico(3, -2, -1)[0][0, 2], -3)

    def test_recuadro_normalizado(self):
        region = alineacion.transformar_recuadro({"x": 10, "y": 20, "w": 30, "h": 40}, np.eye(3), (100, 200))
        self.assertEqual(region, {"x": 0.05, "y": 0.2, "w": 0.15, "h": 0.4})


class MascaraTests(unittest.TestCase):
    def test_exg_exr_separa_hoja_de_suelo_y_sombra(self):
        bgr = np.zeros((10, 30, 3), np.uint8)
        bgr[:, :10] = (50, 130, 60)     # hoja
        bgr[:, 10:20] = (150, 155, 160)  # suelo gris / plástico
        bgr[:, 20:] = (10, 20, 10)       # sombra
        m = mascara.mascara_exg_exr(bgr, dict(CFG["mascara"], apertura_px=1))
        self.assertTrue(m[:, :10].all())
        self.assertFalse(m[:, 10:].any())

    def test_cobertura(self):
        m = np.zeros((10, 10), bool)
        m[:, :3] = True
        self.assertAlmostEqual(mascara.cobertura(m), 0.3)
        region = np.zeros((10, 10), bool)
        region[:, :5] = True
        self.assertAlmostEqual(mascara.cobertura(m, region), 0.6)

    def test_otsu_ndvi(self):
        ndvi = np.full((10, 10), 0.1, np.float32)
        ndvi[:, 5:] = 0.8
        m = mascara.mascara_otsu_ndvi(ndvi, dict(CFG["mascara"], apertura_px=1))
        self.assertTrue(m[:, 5:].all())
        self.assertFalse(m[:, :5].any())


class IndicesTests(unittest.TestCase):
    def test_formulas_y_division_por_cero(self):
        bandas = {"G": np.array([[0.1, 0.0]]), "R": np.array([[0.05, 0.0]]),
                  "RE": np.array([[0.25, 0.0]]), "NIR": np.array([[0.5, 0.0]])}
        m = indices.mapas(bandas)
        self.assertAlmostEqual(float(m["ndvi"][0, 0]), 0.45 / 0.55, places=5)
        self.assertAlmostEqual(float(m["ndre"][0, 0]), 0.25 / 0.75, places=5)
        self.assertAlmostEqual(float(m["gndvi"][0, 0]), 0.4 / 0.6, places=5)
        self.assertAlmostEqual(float(m["ndre_ndvi"][0, 0]), (0.25 / 0.75) / (0.45 / 0.55), places=5)
        self.assertTrue(np.isnan(m["ndvi"][0, 1]))

    def test_resumen_solo_dentro_de_la_seleccion(self):
        valores = np.arange(100, dtype=np.float32).reshape(10, 10)
        seleccion = np.zeros((10, 10), bool)
        seleccion[0] = True
        r = indices.resumen({n: valores for n in indices.NOMBRES}, seleccion)
        self.assertEqual(r["n_pixeles"], 10)
        self.assertEqual(r["ndvi"]["p50"], 4.5)
        self.assertEqual(r["ndvi"]["p10"], 0.9)


class FilasTests(unittest.TestCase):
    def test_detecta_orientacion_y_banda_central(self):
        _, bgr = sintetico.disparo(condicion="sana", semilla=2)
        m = mascara.mascara_exg_exr(bgr, CFG["mascara"])
        region, orientacion, motivo = filas.region_central(m, CFG["filas"])
        self.assertEqual(motivo, "")
        self.assertAlmostEqual(orientacion.angulo_grados, 8.0, delta=2.0)
        self.assertAlmostEqual(orientacion.periodo_px, 72.0, delta=4.0)
        alto, ancho = m.shape
        self.assertTrue(region[alto // 2, ancho // 2])
        # La banda central abarca más o menos un período, no la imagen completa.
        self.assertLess(region.mean(), 0.35)

    def test_sin_hileras_no_inventa_orientacion(self):
        rng = np.random.default_rng(1)
        m = rng.random((200, 200)) > 0.5
        region, orientacion, motivo = filas.region_central(m, CFG["filas"])
        self.assertIsNone(region)
        self.assertIn("no detectada", motivo)

    def test_regla_imagen_completa(self):
        region, _, _ = filas.region_central(np.zeros((5, 5), bool), {"regla": "imagen_completa"})
        self.assertTrue(region.all())


class DanoFoliarTests(unittest.TestCase):
    def setUp(self):
        self.bgr = np.zeros((60, 60, 3), np.uint8)
        self.bgr[:] = (50, 130, 60)               # hoja sana
        self.bgr[20:30, 20:30] = (30, 80, 140)    # necrosis (café)
        self.bgr[40:46, 40:46] = (40, 200, 220)   # clorosis (amarillo)
        self.dosel = np.ones((60, 60), bool)

    def test_hsv(self):
        dano = dano_foliar.medir(self.bgr, self.dosel, CFG["dano_foliar"])
        self.assertAlmostEqual(dano.porcentaje, 100 * (100 + 36) / 3600, places=1)
        self.assertEqual(dano.regiones[0], {"x": 20, "y": 20, "w": 10, "h": 10, "area": 100})
        self.assertEqual(dano.etiqueta, "Anomalía detectada")

    def test_kmeans_lab(self):
        cfg = dict(CFG["dano_foliar"], metodo="kmeans_lab", k=3)
        dano = dano_foliar.medir(self.bgr, self.dosel, cfg)
        self.assertEqual(dano.metodo, "kmeans_lab")
        self.assertAlmostEqual(dano.porcentaje, 100 * (100 + 36) / 3600, places=1)

    def test_fuera_del_dosel_no_cuenta(self):
        dosel = np.zeros((60, 60), bool)
        dosel[:10] = True
        self.assertEqual(dano_foliar.medir(self.bgr, dosel, CFG["dano_foliar"]).porcentaje, 0.0)


class OidioTests(unittest.TestCase):
    """Manchas blancas (posible oídio) por color: V alto y S bajo, dentro del dosel de la hilera."""

    def setUp(self):
        self.cfg = dict(CFG["oidio"], ancho_referencia_px=200)   # medidas en px tal cual (foto de 200 de ancho)
        self.bgr = np.zeros((200, 200, 3), np.uint8)
        self.bgr[:] = (50, 130, 60)                   # hoja sana
        self.dosel = np.zeros((200, 200), bool)
        self.dosel[:, 50:150] = True                  # la hilera: 100 x 200 = 20 000 px

    def test_mide_el_porcentaje_del_dosel_con_manchas_blancas(self):
        self.bgr[40:60, 70:90] = (215, 220, 218)      # polvillo blanco, 400 px
        self.bgr[120:140, 100:130] = (175, 182, 180)  # polvillo gris, 600 px
        medida = oidio.medir(self.bgr, self.dosel, self.cfg)
        self.assertAlmostEqual(medida.porcentaje, 100 * 1000 / 20000, delta=0.8)   # el desenfoque recorta el borde
        self.assertEqual(len(medida.regiones), 2)
        self.assertEqual(medida.regiones[0]["area"], max(r["area"] for r in medida.regiones))

    def test_no_cuenta_cielo_ni_brillos_ni_puntos_sueltos(self):
        self.bgr[:, :40] = (240, 240, 235)            # cielo o pared clara, fuera del dosel
        self.bgr[30:50, 60:80] = (255, 255, 255)      # brillo de la luz en la hoja: blanco puro
        self.bgr[100:104, 100:104] = (220, 222, 220)  # punto suelto, más chico que el área mínima
        self.bgr[150:170, 110:130] = (60, 200, 230)   # hoja amarilla: clara pero con color
        self.assertEqual(oidio.medir(self.bgr, self.dosel, self.cfg).porcentaje, 0.0)

    def test_la_mancha_que_deja_un_hueco_en_el_dosel_igual_se_analiza(self):
        self.bgr[80:110, 80:110] = (210, 214, 212)
        self.dosel[80:110, 80:110] = False             # la máscara de vegetación no toma lo blanco
        self.assertGreater(oidio.medir(self.bgr, self.dosel, self.cfg).porcentaje, 4)

    def test_sin_dosel_no_hay_porcentaje(self):
        self.assertEqual(oidio.medir(self.bgr, np.zeros((200, 200), bool), self.cfg).porcentaje, 0.0)

    def test_la_hilera_promedia_los_disparos(self):
        def disparo(pct):
            return {"confiable": True, "cobertura": 50, "indices": {"ndvi": {"p50": 0.8}},
                    "oidio": {"porcentaje": pct, "manchas": 1}}
        self.assertEqual(pipeline.agregar_hilera([disparo(1.0), disparo(4.0)])["oidio"], 2.5)
        sin = pipeline.agregar_hilera([{"confiable": True, "cobertura": 50, "indices": {"ndvi": {"p50": 0.8}}}])
        self.assertIsNone(sin["oidio"])


class SoloHojasTests(unittest.TestCase):
    """Con la máscara de vegetación, el daño se mide solo en las hojas: ni tallos, ni frutos, ni suelo."""

    def setUp(self):
        import cv2

        self.cfg = dict(CFG["dano_foliar"], ancho_referencia_px=400)
        bgr = np.zeros((300, 400, 3), np.uint8)
        bgr[:] = (60, 90, 120)                                         # suelo café entre las plantas
        hoja = np.zeros((300, 400), np.uint8)
        cv2.ellipse(hoja, (230, 150), (150, 110), 0, 0, 360, 1, -1)
        bgr[hoja.astype(bool)] = (50, 130, 60)
        cv2.line(bgr, (10, 20), (10, 280), (80, 175, 180), 6)          # tallo verde pálido (color de clorosis)
        cv2.circle(bgr, (170, 110), 10, (90, 190, 200), -1)            # mancha amarilla pálida en la hoja
        cv2.circle(bgr, (280, 190), 25, (30, 80, 140), -1)             # mancha café redonda (tizón)
        cv2.circle(bgr, (300, 90), 25, (30, 200, 230), -1)             # tomate amarillo, intenso y redondo
        self.bgr = bgr
        verde = np.all(bgr == (50, 130, 60), axis=-1)
        tallo = np.all(bgr == (80, 175, 180), axis=-1)
        self.vegetacion = verde | tallo
        self.dosel = np.ones((300, 400), bool)

    def _centros(self, dano):
        return {(r["x"] + r["w"] // 2, r["y"] + r["h"] // 2) for r in dano.regiones}

    def test_cuenta_las_manchas_de_la_hoja_y_no_el_tallo_el_fruto_ni_el_suelo(self):
        dano = dano_foliar.medir(self.bgr, self.dosel, self.cfg, vegetacion=self.vegetacion)
        self.assertEqual(self._centros(dano), {(170, 110), (280, 190)})

    def test_sin_vegetacion_se_mide_en_todo_el_dosel(self):
        dano = dano_foliar.medir(self.bgr, self.dosel, self.cfg)
        self.assertGreater(dano.porcentaje, 30)                       # el suelo café cuenta como necrosis

    def test_las_medidas_se_escalan_con_el_ancho_de_la_foto(self):
        import cv2

        doble = lambda m: cv2.resize(m.astype(np.uint8), None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
        dano = dano_foliar.medir(doble(self.bgr), doble(self.dosel).astype(bool), self.cfg,
                                 vegetacion=doble(self.vegetacion).astype(bool))
        base = dano_foliar.medir(self.bgr, self.dosel, self.cfg, vegetacion=self.vegetacion)
        self.assertAlmostEqual(dano.porcentaje, base.porcentaje, delta=0.5)
        self.assertEqual(len(dano.regiones), 2)


def _hilera(clave, ndre=0.33, gndvi=0.72, ndvi=0.85, dano=0.0, valida=True):
    return {"clave": clave, "ndre": ndre, "gndvi": gndvi, "ndvi": ndvi, "dano": dano, "valida": valida}


class ClasificacionTests(unittest.TestCase):
    def test_estres_y_manchas_contra_la_jornada(self):
        hileras = [_hilera(i, ndre=0.33 + 0.001 * i) for i in range(6)]
        hileras.append(_hilera("estres", ndre=0.20, gndvi=0.62))
        hileras.append(_hilera("manchas", dano=8.0))
        r = clasificacion.clasificar(hileras, {}, UMBRALES)
        for i in range(6):
            self.assertEqual((r[i]["nivel"], r[i]["tipo_alerta"]), ("VERDE", "NINGUNA"))
        self.assertEqual(r["estres"]["nivel"], "ROJO")
        self.assertEqual(r["estres"]["tipo_alerta"], "DEFICIENCIA")
        self.assertIn("z robusto NDRE", r["estres"]["motivo"]["activadas"])
        self.assertEqual(r["manchas"]["nivel"], "AMARILLO")
        self.assertEqual(r["manchas"]["tipo_alerta"], "ENFERMEDAD")
        valores = {x["regla"]: x["valor"] for x in r["manchas"]["motivo"]["reglas"]}
        self.assertEqual(valores["daño foliar %"], 8.0)

    def test_referencia_insuficiente_clasifica_solo_por_dano_foliar(self):
        # Con menos de 6 hileras no se comparan los índices, pero el daño foliar (absoluto) sí clasifica.
        hileras = [_hilera(0, dano=0.0), _hilera(1, dano=8.0), _hilera(2, dano=20.0), _hilera(3, dano=None)]
        r = clasificacion.clasificar(hileras, {}, UMBRALES)
        self.assertEqual([r[i]["nivel"] for i in range(4)], ["VERDE", "AMARILLO", "ROJO", None])
        self.assertEqual([r[i]["tipo_alerta"] for i in range(3)], ["NINGUNA", "ENFERMEDAD", "ENFERMEDAD"])
        for i in range(3):
            self.assertTrue(r[i]["motivo"]["referencia_limitada"])
            self.assertIn("referencia insuficiente (4 hileras válidas; se exigen 6)", r[i]["motivo"]["resumen"])
            self.assertEqual([x["regla"] for x in r[i]["motivo"]["reglas"]], ["daño foliar %"])
        self.assertIn("sin daño foliar medido", r[3]["motivo"]["resumen"])

    def test_hilera_sin_datos_no_se_clasifica(self):
        hileras = [_hilera(i) for i in range(6)] + [{"clave": "x", "valida": False, "motivo_invalida": "datos insuficientes"}]
        r = clasificacion.clasificar(hileras, {}, UMBRALES)
        self.assertIsNone(r["x"]["nivel"])
        self.assertEqual(r["x"]["motivo"]["resumen"], "datos insuficientes")

    def test_cambio_neto_de_la_tendencia(self):
        # Toda la jornada bajó un 10 % (fenología) y una hilera un 30 %: solo esa se marca.
        previos = {i: {"ndre": 0.40, "gndvi": 0.7} for i in range(7)}
        hileras = [_hilera(i, ndre=0.36 + 0.0005 * i) for i in range(6)] + [_hilera(6, ndre=0.28)]
        r = clasificacion.clasificar(hileras, previos, UMBRALES)
        reglas = {x["regla"]: x for x in r[6]["motivo"]["reglas"]}
        self.assertIn("cambio NDRE neto de tendencia", reglas)
        self.assertLess(reglas["cambio NDRE neto de tendencia"]["valor"], 0.80)
        self.assertEqual(r[0]["nivel"], "VERDE")

    def test_piso_de_mad(self):
        z, mediana, mad = clasificacion.z_robusto([0.5] * 6, UMBRALES["z_ndre"])
        self.assertAlmostEqual(mad, 0.005)
        self.assertEqual(z, [0.0] * 6)

    def test_plausibilidad(self):
        r = clasificacion.clasificar([_hilera(i, ndvi=0.1) for i in range(6)], {}, UMBRALES)
        self.assertIn("revisar calibración o máscara", r[0]["motivo"]["advertencias"][0])


def foto_malla(agujeros=(), claros=(), puntadas=(), alto=600, ancho=800, semilla=0):
    """Malla sintética café claro con trama fina; agujeros oscuros o claros como elipses (cx, cy, rx, ry)
    en fracción de la foto, y puntadas oscuras (x0, y0, largo) horizontales en fracción."""
    import cv2

    rng = np.random.default_rng(semilla)
    yy, xx = np.mgrid[0:alto, 0:ancho]
    trama = 12 * np.sin(xx * 2.1) * np.sin(yy * 2.1)
    gris = 170 + trama + 25 * np.sin(yy / 90) + rng.normal(0, 5, (alto, ancho))
    for cx, cy, rx, ry in agujeros:
        cv2.ellipse(gris, (int(cx * ancho), int(cy * alto)), (int(rx * ancho), int(ry * alto)), 0, 0, 360, 55, -1)
    for cx, cy, rx, ry in claros:
        cv2.ellipse(gris, (int(cx * ancho), int(cy * alto)), (int(rx * ancho), int(ry * alto)), 0, 0, 360, 250, -1)
    for x0, y0, largo in puntadas:
        cv2.line(gris, (int(x0 * ancho), int(y0 * alto)), (int((x0 + largo) * ancho), int(y0 * alto)), 40, 9)
    return np.clip(gris, 0, 255).astype(np.float32)


class MallaTests(unittest.TestCase):
    CFG = CFG["malla"]

    def detectar(self, **kwargs):
        return malla.analizar(foto_malla(**kwargs), self.CFG)

    def test_malla_sana_no_tiene_roturas(self):
        self.assertEqual(self.detectar(), [])

    def test_detecta_un_agujero_oscuro_donde_esta(self):
        (d,) = self.detectar(agujeros=[(0.5, 0.4, 0.05, 0.04)])
        r = d.region
        self.assertTrue(r["x"] < 0.5 < r["x"] + r["w"] and r["y"] < 0.4 < r["y"] + r["h"])
        self.assertGreaterEqual(d.confianza, 0.3)

    def test_severidad_crece_con_el_area(self):
        chico, mediano, grande = (self.detectar(agujeros=[(0.5, 0.5, rx, rx)]) for rx in (0.02, 0.05, 0.11))
        self.assertEqual([chico[0].severidad_sugerida, mediano[0].severidad_sugerida, grande[0].severidad_sugerida],
                         [malla.LEVE, malla.MODERADA, malla.GRAVE])

    def test_varios_agujeros(self):
        self.assertEqual(len(self.detectar(agujeros=[(0.25, 0.3, 0.04, 0.03), (0.7, 0.65, 0.05, 0.02)])), 2)

    def test_puntadas_de_una_costura_no_son_roturas(self):
        puntadas = [(0.15 + 0.15 * i, 0.5, 0.08) for i in range(4)]
        self.assertEqual(self.detectar(puntadas=puntadas), [])

    def test_puntadas_no_ocultan_un_agujero_cercano(self):
        puntadas = [(0.15 + 0.15 * i, 0.3, 0.08) for i in range(4)]
        self.assertEqual(len(self.detectar(puntadas=puntadas, agujeros=[(0.5, 0.7, 0.05, 0.05)])), 1)

    def test_lo_que_toca_el_borde_se_descarta(self):
        self.assertEqual(self.detectar(agujeros=[(0.5, 1.0, 0.2, 0.06)]), [])

    def test_agujero_claro_no_se_reporta_todavia(self):
        """Limitación conocida: las roturas más claras que la malla quedan para el modelo entrenado."""
        self.assertEqual(self.detectar(claros=[(0.5, 0.5, 0.05, 0.05)]), [])

    def test_lee_la_foto_con_la_rotacion_exif(self):
        from PIL import Image

        gris = foto_malla(agujeros=[(0.2, 0.5, 0.04, 0.04)]).astype(np.uint8)
        exif = Image.Exif()
        exif[274] = 6  # la cámara la guardó girada: se ve rotada 90° a la derecha
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "foto.jpg"
            Image.fromarray(gris).save(ruta, exif=exif)
            (d,) = malla.detectar_roturas(ruta, self.CFG)
        # Girada 90° a la derecha, el agujero de la izquierda queda arriba y al centro.
        self.assertLess(d.region["y"], 0.35)
        self.assertTrue(d.region["x"] < 0.5 < d.region["x"] + d.region["w"])

    def test_coinciden(self):
        a = {"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}
        self.assertTrue(malla.coinciden(a, {"x": 0.15, "y": 0.15, "w": 0.05, "h": 0.05}))
        self.assertFalse(malla.coinciden(a, {"x": 0.6, "y": 0.6, "w": 0.1, "h": 0.1}))
        self.assertAlmostEqual(malla.iou(a, a), 1.0)


class PipelineTests(unittest.TestCase):
    """Flujo completo sobre disparos sintéticos escritos a disco."""

    @classmethod
    def setUpClass(cls):
        cls.carpeta = tempfile.TemporaryDirectory()
        condiciones = [(f"H{n}", "estres" if n == 15 else "manchas" if n == 20 else "sana") for n in range(13, 21)]
        subcarpetas = sintetico.guardar_jornada(cls.carpeta.name, date(2026, 9, 10), condiciones, 1, semilla=4)
        cls.analisis = {}
        for clave, sub in subcarpetas.items():
            grupo = lectura.agrupar_disparos(list(sub.iterdir()), CFG["nombres"])
            cls.analisis[clave] = [pipeline.analizar_disparo(
                {b: r for b, r in d.archivos.items() if b != "F"}, CFG) for d in grupo.disparos]

    @classmethod
    def tearDownClass(cls):
        cls.carpeta.cleanup()

    def test_disparos_confiables_con_calidad_registrada(self):
        for clave, lista in self.analisis.items():
            with self.subTest(clave):
                a = lista[0]
                self.assertTrue(a["confiable"], a["motivo"])
                self.assertEqual(set(a["calidad"]), {"G", "RE", "NIR", "RGB"})
                self.assertGreaterEqual(a["cobertura"], 20)
                self.assertEqual(a["calibracion"], "RELATIVA")

    def test_estres_en_observacion_o_accion_y_sanas_en_verde(self):
        entrada = []
        for clave, lista in self.analisis.items():
            h = pipeline.agregar_hilera(lista)
            h["clave"] = clave
            entrada.append(h)
        r = clasificacion.clasificar(entrada, {}, UMBRALES)
        self.assertIn(r["H15"]["nivel"], ("AMARILLO", "ROJO"))
        self.assertEqual(r["H15"]["tipo_alerta"], "DEFICIENCIA")
        self.assertIn(r["H20"]["nivel"], ("AMARILLO", "ROJO"))
        self.assertEqual(r["H20"]["tipo_alerta"], "ENFERMEDAD")
        for clave in ("H13", "H14", "H16", "H17", "H18", "H19"):
            self.assertEqual(r[clave]["nivel"], "VERDE", clave)

    def test_regiones_de_dano_normalizadas(self):
        regiones = self.analisis["H20"][0]["dano"]["regiones"]
        self.assertTrue(regiones)
        for region in regiones:
            for clave in ("x", "y", "w", "h"):
                self.assertTrue(0 <= region[clave] <= 1)

    def test_disparo_incompleto(self):
        a = pipeline.analizar_disparo({"R": "x.tif"}, CFG)
        self.assertFalse(a["confiable"])
        self.assertIn("disparo incompleto", a["motivo"])


MUESTRA = Path(__file__).resolve().parents[2] / "datos_muestra"


@unittest.skipUnless(MUESTRA.is_dir() and any(MUESTRA.glob("*_MS_R.TIF")), "no está datos_muestra/")
class MuestraRealTests(unittest.TestCase):
    """Las 3 tomas reales son oblicuas y de prueba: solo se valida lectura, metadatos y que no falle."""

    def test_lee_las_tomas_y_registra_la_calidad(self):
        grupo = lectura.agrupar_disparos(list(MUESTRA.iterdir()), CFG["nombres"])
        self.assertEqual(len(grupo.disparos), 3)
        self.assertTrue(all(d.completo for d in grupo.disparos))
        self.assertEqual(len(grupo.posicionamiento), 4)
        disparo = grupo.disparos[0]
        xmp = lectura.leer_xmp(disparo.archivos["NIR"])
        for etiqueta in ("Irradiance", "SensorGain", "ExposureTime", "SensorGainAdjustment",
                         "VignettingData", "BlackLevel", "RelativeOpticalCenterX"):
            self.assertIn(etiqueta, xmp)
        self.assertEqual(lectura.leer_banda(disparo.archivos["R"]).shape, (1944, 2592))
        a = pipeline.analizar_disparo({b: r for b, r in disparo.archivos.items() if b != "F"}, CFG)
        self.assertEqual(set(a["calidad"]) & {"G", "RE", "NIR"}, {"G", "RE", "NIR"})
        self.assertTrue(all(isinstance(v, float) for v in a["calidad"].values() if v is not None))
        self.assertIn("sensor de luz solar", a["pasos"]["R"])
