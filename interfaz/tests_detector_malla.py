"""Pruebas del detector de roturas integrado: procesamiento, reproceso y `evaluar_malla`."""

from datetime import date
from io import StringIO
from pathlib import Path

import numpy as np
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone
from PIL import Image as PilImage

from procesamiento.tests.test_modulos import foto_malla

from .models import Carga, DanoMalla, Imagen, SectorMalla, Vuelo
from .servicios.registro import registrar_vuelo
from .tests_vuelos import MediaTemporal

CON_AGUJERO = {"agujeros": [(0.5, 0.4, 0.05, 0.04)]}


class Base(MediaTemporal):
    def setUp(self):
        super().setUp()
        self.sector = SectorMalla.objects.first()

    def vuelo_malla(self, *fotos):
        carpeta = Path(self.media) / "malla"
        carpeta.mkdir(exist_ok=True)
        for i, parametros in enumerate(fotos, start=1):
            PilImage.fromarray(foto_malla(**parametros).astype(np.uint8)).convert("RGB").save(carpeta / f"f{i}.jpg")
        carga = Carga.objects.create(fecha_vuelo=date(2026, 11, 19), tipo="exterior", n_imagenes=len(fotos),
                                     carpeta="malla", sector=self.sector)
        return registrar_vuelo(carga, carpeta, es_captura_dron=False)

    def procesar(self, *opciones):
        call_command("procesar_vuelos", "--una-vez", *opciones, stdout=StringIO())

    def evaluar(self, *opciones):
        salida = StringIO()
        call_command("evaluar_malla", *opciones, stdout=salida)
        return salida.getvalue()


class ProcesamientoTests(Base):
    def test_el_vuelo_de_malla_guarda_las_roturas_detectadas(self):
        vuelo = self.vuelo_malla(CON_AGUJERO, {})
        self.procesar()
        con, sin = vuelo.imagenes.order_by("num_disparo")
        self.assertEqual(con.danos_malla.count(), 1)
        self.assertEqual(sin.danos_malla.count(), 0)
        dano = con.danos_malla.get()
        self.assertEqual((dano.origen, dano.estado), (DanoMalla.Origen.AUTOMATICO, DanoMalla.Estado.PENDIENTE))

    def test_reprocesar_no_duplica_lo_que_reviso_el_operador(self):
        vuelo = self.vuelo_malla(CON_AGUJERO)
        self.procesar()
        imagen = vuelo.imagenes.get()
        imagen.danos_malla.update(estado=DanoMalla.Estado.CONFIRMADO)
        DanoMalla.objects.create(imagen=imagen, region={"x": 0.05, "y": 0.8, "w": 0.1, "h": 0.1},
                                 severidad="LEVE", origen=DanoMalla.Origen.MANUAL)
        self.procesar("--reprocesar-malla")
        vuelo.refresh_from_db()
        self.assertEqual(vuelo.estado, Vuelo.Estado.PROCESADO)
        self.assertEqual(imagen.danos_malla.filter(origen=DanoMalla.Origen.AUTOMATICO).count(), 1)
        self.assertEqual(imagen.danos_malla.filter(origen=DanoMalla.Origen.MANUAL).count(), 1)

    def test_reprocesar_reemplaza_las_pendientes(self):
        vuelo = self.vuelo_malla(CON_AGUJERO)
        self.procesar()
        self.procesar("--reprocesar-malla")
        self.assertEqual(DanoMalla.objects.filter(imagen__vuelo=vuelo).count(), 1)


class EvaluarMallaTests(Base):
    def test_cuenta_aciertos_no_detectadas_y_falsos_positivos(self):
        vuelo = self.vuelo_malla(CON_AGUJERO, {}, {})
        self.procesar()
        DanoMalla.objects.all().delete()  # la referencia es solo lo que marca el operador
        con, sin_marcar, revisada = vuelo.imagenes.order_by("num_disparo")
        # Acierto: marcada justo donde está el agujero.
        DanoMalla.objects.create(imagen=con, region={"x": 0.44, "y": 0.35, "w": 0.12, "h": 0.1},
                                 severidad="LEVE", origen=DanoMalla.Origen.MANUAL)
        # No detectada: una rotura que el detector no ve (malla sana en la foto).
        DanoMalla.objects.create(imagen=revisada, region={"x": 0.1, "y": 0.1, "w": 0.1, "h": 0.1},
                                 severidad="LEVE", origen=DanoMalla.Origen.MANUAL)
        salida = self.evaluar("--detalle")
        self.assertIn("Fotos evaluadas: 2 (omitidas sin referencia: 1)", salida)
        self.assertIn("Roturas marcadas: 2 · aciertos: 1 · no detectadas: 1 · falsos positivos: 0", salida)
        self.assertIn("Precisión (detecciones correctas): 100%", salida)
        self.assertIn("Sensibilidad (roturas encontradas): 50%", salida)

    def test_foto_revisada_sin_roturas_cuenta_los_falsos_positivos(self):
        vuelo = self.vuelo_malla(CON_AGUJERO)
        self.procesar()
        DanoMalla.objects.all().delete()
        Imagen.objects.filter(vuelo=vuelo).update(revisada_en=timezone.now())
        self.assertIn("falsos positivos: 1", self.evaluar())

    def test_descartadas_no_son_referencia(self):
        vuelo = self.vuelo_malla({})
        self.procesar()
        DanoMalla.objects.create(imagen=vuelo.imagenes.get(), region={"x": 0.1, "y": 0.1, "w": 0.1, "h": 0.1},
                                 severidad="LEVE", origen=DanoMalla.Origen.AUTOMATICO,
                                 estado=DanoMalla.Estado.DESCARTADO)
        with self.assertRaisesMessage(CommandError, "Ninguna foto tiene referencia"):
            self.evaluar()

    def test_filtros_sin_fotos(self):
        with self.assertRaisesMessage(CommandError, "No hay fotos"):
            self.evaluar("--sector", "NO-EXISTE")
