"""Pruebas de la pestaña Malla: estado del sector y acciones del operador."""

import tempfile
from datetime import date
from pathlib import Path

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import revision_malla as rm
from .models import DanoMalla, Imagen, SectorMalla, Vuelo
from .tests import cargar_demo

FECHA = date(2026, 11, 10)


class BaseMalla(TestCase):
    def setUp(self):
        cargar_demo()
        self.techo = SectorMalla.objects.get(codigo="TECHO-3")
        self.vuelo = Vuelo.objects.create(fecha=FECHA, tipo=Vuelo.Tipo.EXTERIOR, estado=Vuelo.Estado.PROCESADO)
        self.imagen = self.foto(1)

    def foto(self, num, vuelo=None, sector=None):
        return Imagen.objects.create(vuelo=vuelo or self.vuelo, sector=sector or self.techo, num_disparo=num,
                                     banda=Imagen.Banda.RGB, ruta_original=f"x/{num}.jpg")

    def dano(self, imagen=None, severidad="LEVE", origen="AUTOMATICO", estado="PENDIENTE"):
        return DanoMalla.objects.create(imagen=imagen or self.imagen, region={"x": .1, "y": .1, "w": .2, "h": .2},
                                        severidad=severidad, origen=origen, estado=estado)

    def estado(self, codigo="TECHO-3"):
        return next(s for s in rm.sectores(FECHA) if s["codigo"] == codigo)["estado"]


class EstadoSectorTests(BaseMalla):
    def test_sin_fotografias(self):
        self.assertEqual(self.estado("TECHO-1")["clave"], "sin_fotos")

    def test_por_revisar_mientras_falte_revisada_en(self):
        self.assertEqual(self.estado()["clave"], "por_revisar")
        otra = self.foto(2)
        Imagen.objects.filter(pk=self.imagen.pk).update(revisada_en=timezone.now())
        self.assertEqual(self.estado()["clave"], "por_revisar")
        Imagen.objects.filter(pk=otra.pk).update(revisada_en=timezone.now())
        self.assertEqual(self.estado()["clave"], "sin_danos")

    def test_pendientes_y_descartadas_no_cuentan_como_dano(self):
        self.dano(estado="PENDIENTE", severidad="GRAVE")
        self.dano(estado="DESCARTADO", severidad="GRAVE")
        self.assertEqual(self.estado()["clave"], "por_revisar")
        Imagen.objects.filter(pk=self.imagen.pk).update(revisada_en=timezone.now())
        self.assertEqual(self.estado()["clave"], "sin_danos")

    def test_con_danos_toma_la_mayor_severidad_confirmada(self):
        self.dano(severidad="LEVE", estado="CONFIRMADO")
        estado = self.estado()
        self.assertEqual((estado["clave"], estado["tono"]), ("leve", "warn"))
        self.dano(severidad="MODERADA", origen="MANUAL", estado="CONFIRMADO")
        self.assertEqual((self.estado()["clave"], self.estado()["tono"]), ("moderada", "warn"))
        self.dano(severidad="GRAVE", estado="CONFIRMADO")
        self.assertEqual((self.estado()["clave"], self.estado()["tono"]), ("grave", "danger"))

    def test_solo_cuentan_vuelos_exteriores_procesados(self):
        pendiente = Vuelo.objects.create(fecha=FECHA, tipo=Vuelo.Tipo.EXTERIOR)
        self.dano(imagen=self.foto(1, vuelo=pendiente, sector=SectorMalla.objects.get(codigo="TECHO-1")),
                  estado="CONFIRMADO")
        self.assertEqual(self.estado("TECHO-1")["clave"], "sin_fotos")

    def test_resumen_para_inicio(self):
        self.dano(severidad="GRAVE", estado="CONFIRMADO")
        resumen = rm.resumen()
        self.assertEqual(resumen["fecha"], FECHA)
        self.assertEqual(resumen["conteo"]["con_danos"], 1)
        self.assertEqual(resumen["badge_nivel"], "danger")
        self.assertContains(self.client.get(reverse("interfaz:inicio")), "1 con daños")


class AccionesOperadorTests(BaseMalla):
    def marcar(self, **cambios):
        datos = {"imagen": self.imagen.pk, "x": "0.2", "y": "0.3", "w": "0.25", "h": "0.1",
                 "severidad": "GRAVE", "nota": "corte junto a la costura", **cambios}
        return self.client.post(reverse("interfaz:malla_marcar"), datos, follow=True)

    def test_marcar_rotura_crea_manual_confirmada(self):
        respuesta = self.marcar()
        dano = DanoMalla.objects.get()
        self.assertEqual((dano.origen, dano.estado, dano.severidad), ("MANUAL", "CONFIRMADO", "GRAVE"))
        self.assertEqual(dano.region, {"x": 0.2, "y": 0.3, "w": 0.25, "h": 0.1})
        self.assertEqual(dano.nota, "corte junto a la costura")
        self.assertContains(respuesta, "Se guardó una rotura grave")
        self.assertEqual(self.estado()["clave"], "grave")

    def test_marcar_rotura_rechaza_datos_invalidos(self):
        interior = Vuelo.objects.create(fecha=FECHA, tipo=Vuelo.Tipo.INTERIOR, estado=Vuelo.Estado.PROCESADO)
        casos = {
            "region fuera de la foto": {"x": "0.9", "w": "0.3"},
            "coordenada negativa": {"x": "-0.1"},
            "region sin tamaño": {"w": "0"},
            "severidad invalida": {"severidad": "TOTAL"},
            "sin severidad": {"severidad": ""},
            "imagen de vuelo interior": {"imagen": Imagen.objects.create(
                vuelo=interior, num_disparo=1, banda="RGB", ruta_original="i.jpg").pk},
        }
        for nombre, cambios in casos.items():
            with self.subTest(nombre):
                respuesta = self.marcar(**cambios)
                self.assertFalse(DanoMalla.objects.exists())
                self.assertContains(respuesta, "No se guardó la rotura")
                self.assertContains(respuesta, "alert-danger")

    def test_confirmar_y_descartar_automaticas_pendientes(self):
        a, b = self.dano(severidad="MODERADA"), self.dano()
        respuesta = self.client.post(reverse("interfaz:malla_confirmar", args=[a.pk]), follow=True)
        self.assertContains(respuesta, "Se confirmó la detección automática")
        self.client.post(reverse("interfaz:malla_descartar", args=[b.pk]))
        a.refresh_from_db(), b.refresh_from_db()
        self.assertEqual((a.estado, b.estado), ("CONFIRMADO", "DESCARTADO"))
        self.assertEqual(self.estado()["clave"], "moderada")

    def test_no_se_resuelven_las_ya_resueltas_ni_las_manuales(self):
        descartada = self.dano(estado="DESCARTADO")
        manual = self.dano(origen="MANUAL", estado="CONFIRMADO")
        respuesta = self.client.post(reverse("interfaz:malla_confirmar", args=[descartada.pk]), follow=True)
        self.assertContains(respuesta, "ya estaba descartado")
        respuesta = self.client.post(reverse("interfaz:malla_descartar", args=[manual.pk]), follow=True)
        self.assertContains(respuesta, "Solo las detecciones automáticas")
        descartada.refresh_from_db(), manual.refresh_from_db()
        self.assertEqual((descartada.estado, manual.estado), ("DESCARTADO", "CONFIRMADO"))
        self.assertEqual(self.client.get(reverse("interfaz:malla_confirmar", args=[manual.pk])).status_code, 405)

    def sin_danos(self, **datos):
        datos = {"fecha": FECHA.isoformat(), "sector": "TECHO-3", **datos}
        return self.client.post(reverse("interfaz:malla_sin_danos"), datos, follow=True)

    def test_marcar_sector_sin_danos_guarda_revisada_en(self):
        otra_fecha = Vuelo.objects.create(fecha=date(2026, 11, 1), tipo=Vuelo.Tipo.EXTERIOR,
                                          estado=Vuelo.Estado.PROCESADO)
        ajena = self.foto(1, vuelo=otra_fecha)
        respuesta = self.sin_danos()
        self.assertContains(respuesta, "Sector TECHO-3 marcado sin daños")
        self.imagen.refresh_from_db(), ajena.refresh_from_db()
        self.assertIsNotNone(self.imagen.revisada_en)
        self.assertIsNone(ajena.revisada_en)
        self.assertEqual(self.estado()["clave"], "sin_danos")

    def test_marcar_sin_danos_se_rechaza_con_pendientes_o_confirmadas(self):
        pendiente = self.dano()
        self.assertContains(self.sin_danos(), "Primero confirma o descarta")
        DanoMalla.objects.filter(pk=pendiente.pk).update(estado="CONFIRMADO")
        self.assertContains(self.sin_danos(), "tiene roturas confirmadas")
        self.assertContains(self.sin_danos(sector="TECHO-1"), "no tiene fotografías")
        self.assertContains(self.sin_danos(fecha="2020-01-01"), "no existen")
        self.imagen.refresh_from_db()
        self.assertIsNone(self.imagen.revisada_en)


class PantallaMallaTests(BaseMalla):
    """Esquema en HTML y detalle del sector bajo el esquema."""

    def pagina(self, **params):
        return self.client.get(reverse("interfaz:malla"), {"fecha": FECHA.isoformat(), **params})

    def test_esquema_ordena_los_sectores_como_la_casa_sombra(self):
        esquema = rm.esquema(rm.sectores(FECHA))
        self.assertEqual([esquema[l]["codigo"] for l in ("norte", "sur", "oeste", "este")],
                         ["LATERAL-N", "LATERAL-S", "LATERAL-O", "LATERAL-E"])
        self.assertEqual([t["codigo"] for t in esquema["techos"]], [f"TECHO-{n}" for n in range(1, 7)])

    def test_sector_elegido_y_pendientes_en_el_esquema(self):
        self.dano()
        respuesta = self.pagina(sector="TECHO-3")
        self.assertContains(respuesta, 'data-sector="TECHO-3" data-conservar-scroll', html=False)
        self.assertContains(respuesta, "Inspeccionando", count=1)
        self.assertContains(respuesta, '<span class="ct-sector-pend">1 pend.</span>', html=False)
        self.assertContains(respuesta, 'id="detalle-sector"')

    def test_paginador_recorre_las_fotos_del_sector(self):
        segunda = self.foto(2)
        primera = self.pagina(sector="TECHO-3")
        self.assertEqual((primera.context["imagen"]["numero"], primera.context["imagen"]["total"]), (1, 2))
        self.assertEqual(primera.context["imagen"]["url_anterior"], "")
        self.assertIn(f"imagen={segunda.pk}", primera.context["imagen"]["url_siguiente"])
        ultima = self.pagina(sector="TECHO-3", imagen=segunda.pk)
        self.assertEqual(ultima.context["imagen"]["url_siguiente"], "")
        self.assertContains(ultima, "Foto <b>2</b> de 2", html=False)

    def test_lista_de_fotos_muestra_el_nombre_del_archivo(self):
        Imagen.objects.filter(pk=self.imagen.pk).update(ruta_original="D:\\DCIM\\DJI_0001_D.JPG")
        self.assertContains(self.pagina(sector="TECHO-3"), "DJI_0001_D.JPG")

    def test_avisos_flotantes_se_pueden_cerrar(self):
        respuesta = self.client.post(reverse("interfaz:malla_sin_danos"),
                                     {"fecha": FECHA.isoformat(), "sector": "TECHO-3"}, follow=True)
        self.assertContains(respuesta, 'class="ct-avisos"')
        self.assertContains(respuesta, 'data-bs-dismiss="alert"')


class ZoomFotoTests(BaseMalla):
    """El visor se puede acercar y, al acercar, pide la foto original."""

    def test_visor_con_controles_de_zoom(self):
        Imagen.objects.filter(pk=self.imagen.pk).update(ruta_miniatura="miniaturas/1/x.jpg")
        respuesta = self.client.get(reverse("interfaz:malla"), {"fecha": FECHA.isoformat(), "sector": "TECHO-3"})
        self.assertContains(respuesta, f'data-zoom data-original="/imagenes/{self.imagen.pk}/original/"')
        self.assertContains(respuesta, 'aria-label="Acercar"')
        self.assertContains(respuesta, "interfaz/js/zoom.js")
        self.assertNotContains(respuesta, 'data-zoom-accion="expandir"')  # en la malla se dibujan roturas

    def test_entrega_la_original_solo_si_esta_dentro_de_media(self):
        with tempfile.TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            foto = Path(media) / "cargas" / "DJI_0001_D.JPG"
            foto.parent.mkdir()
            foto.write_bytes(b"\xff\xd8\xff jpg")
            Imagen.objects.filter(pk=self.imagen.pk).update(ruta_original=str(foto))
            url = reverse("interfaz:imagen_original", args=[self.imagen.pk])
            respuesta = self.client.get(url)
            self.assertEqual(respuesta.status_code, 200)
            self.assertEqual(b"".join(respuesta.streaming_content), b"\xff\xd8\xff jpg")
            respuesta.close()  # en Windows el archivo abierto impediría borrar la carpeta temporal
            fuera = Path(tempfile.gettempdir()) / "fuera.jpg"
            Imagen.objects.filter(pk=self.imagen.pk).update(ruta_original=str(fuera))
            self.assertEqual(self.client.get(url).status_code, 404)
            Imagen.objects.filter(pk=self.imagen.pk).update(ruta_original=str(Path(media) / "cargas" / "no.jpg"))
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(reverse("interfaz:imagen_original", args=[999999])).status_code, 404)


class DeteccionesPorFotoTests(BaseMalla):
    """La lista «Detecciones en <sector>» muestra solo las de la foto que está en el visor."""

    def setUp(self):
        super().setUp()
        self.otra = self.foto(2)
        self.en_la_primera = self.dano(severidad="GRAVE")
        self.en_la_segunda = self.dano(imagen=self.otra, severidad="LEVE", estado="CONFIRMADO", origen="MANUAL")

    def ver(self, imagen):
        return self.client.get(reverse("interfaz:malla"),
                               {"fecha": FECHA.isoformat(), "sector": "TECHO-3", "imagen": imagen.pk})

    def test_cada_foto_muestra_solo_sus_detecciones(self):
        primera = self.ver(self.imagen)
        self.assertEqual([d["id"] for d in primera.context["detecciones"]], [self.en_la_primera.pk])
        self.assertEqual((primera.context["detecciones_pendientes"], primera.context["detecciones_resueltas"]), (1, 0))
        self.assertContains(primera, "Detecciones en TECHO-3 · foto 1")
        segunda = self.ver(self.otra)
        self.assertEqual([d["id"] for d in segunda.context["detecciones"]], [self.en_la_segunda.pk])
        self.assertContains(segunda, "Detecciones en TECHO-3 · foto 2")

    def test_foto_sin_detecciones(self):
        respuesta = self.ver(self.foto(3))
        self.assertEqual(respuesta.context["detecciones"], [])
        self.assertContains(respuesta, "Sin detecciones en esta foto. Cambia de foto para ver las demás.")

    def test_confirmar_sigue_igual_y_vuelve_a_la_misma_foto(self):
        respuesta = self.client.post(reverse("interfaz:malla_confirmar", args=[self.en_la_primera.pk]))
        self.assertIn(f"imagen={self.imagen.pk}", respuesta["Location"])
        self.assertEqual(DanoMalla.objects.get(pk=self.en_la_primera.pk).estado, "CONFIRMADO")

    def test_descargar_reporte_de_que_reparar(self):
        respuesta = self.ver(self.imagen)
        self.assertContains(respuesta, 'href="/reportes/operativo-malla/pdf/"')
        self.assertContains(respuesta, "Descargar reporte")

