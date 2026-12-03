"""Pruebas del procesamiento automático al subir una carga (servicios/automatico.py)."""

import threading
from io import BytesIO, StringIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from .models import Carga, Hilera, SectorMalla, Vuelo, Zona
from .servicios import automatico
from .tests import DJI_JPG, JPG, TIF
from .tests_vuelos import MediaTemporal, nombres_dji

HILO_REAL = threading.Thread


def jpg_valido():
    from PIL import Image
    buffer = BytesIO()
    Image.new("RGB", (32, 32), "green").save(buffer, "JPEG")
    return buffer.getvalue()


class HiloInmediato:
    """Reemplaza a threading.Thread: corre el trabajo en el mismo hilo al llamar a start(),
    para que la prueba vea los cambios dentro de su transacción."""

    creados = []

    def __init__(self, target, **kwargs):
        self.target = target
        HiloInmediato.creados.append(self)

    def start(self):
        self.target()


class Base(MediaTemporal):
    def setUp(self):
        super().setUp()
        automatico._activo = automatico._pedido = automatico._recuperado = False
        self.addCleanup(setattr, automatico, "_recuperado", False)
        HiloInmediato.creados = []
        parche = mock.patch.object(automatico.threading, "Thread", HiloInmediato)
        parche.start()
        self.addCleanup(parche.stop)

    def subir_interior(self, archivos):
        b3 = Zona.objects.get(nombre="B-3")
        datos = {"fecha_vuelo": "2026-10-10", "tipo": "interior", "zona": b3.pk,
                 "hilera": Hilera.objects.get(zona=b3, numero=15).pk, "imagenes": archivos}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("interfaz:cargas"), datos)


class ProcesarAlSubirTests(Base):
    def test_carga_interior_se_procesa_sola(self):
        self.subir_interior([SimpleUploadedFile(n, JPG if n.endswith("JPG") else TIF) for n in nombres_dji(1)])
        vuelo = Carga.objects.get().vuelo
        self.assertEqual(len(HiloInmediato.creados), 1)
        self.assertIn(vuelo.estado, (Vuelo.Estado.PROCESADO, Vuelo.Estado.ERROR))
        self.assertIsNotNone(vuelo.procesado_en)

    def test_error_queda_registrado_sin_correr_el_comando(self):
        self.subir_interior([SimpleUploadedFile(DJI_JPG, jpg_valido())])
        vuelo = Vuelo.objects.get()
        self.assertEqual(vuelo.estado, Vuelo.Estado.ERROR)
        self.assertIn("Ningún disparo trae las cuatro bandas", vuelo.mensaje_error)

    def test_carga_de_malla_se_procesa_sola(self):
        nombre = nombres_dji(1)[0]
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("interfaz:cargas"), {
                "fecha_vuelo": "2026-10-10", "tipo": "exterior", "sector": SectorMalla.objects.first().pk,
                "imagenes": [SimpleUploadedFile(nombre, jpg_valido())]})
        vuelo = Vuelo.objects.get()
        self.assertEqual((vuelo.tipo, vuelo.estado), (Vuelo.Tipo.EXTERIOR, Vuelo.Estado.PROCESADO))

    @override_settings(PROCESAR_AL_SUBIR=False)
    def test_se_puede_desactivar(self):
        self.subir_interior([SimpleUploadedFile(DJI_JPG, jpg_valido())])
        self.assertEqual(Vuelo.objects.get().estado, Vuelo.Estado.PENDIENTE)
        self.assertEqual(HiloInmediato.creados, [])

    def test_formulario_invalido_no_lanza_el_hilo(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("interfaz:cargas"), {"fecha_vuelo": "2026-10-10", "tipo": "interior"})
        self.assertEqual(HiloInmediato.creados, [])


class UnSoloHiloTests(Base):
    def test_si_ya_hay_un_hilo_no_se_lanza_otro_y_se_le_avisa(self):
        automatico._activo = True
        self.addCleanup(setattr, automatico, "_activo", False)
        self.assertIsNone(automatico.lanzar_procesamiento())
        self.assertTrue(automatico._pedido)
        self.assertEqual(HiloInmediato.creados, [])

    def test_el_hilo_vuelve_a_revisar_si_llego_trabajo_mientras_procesaba(self):
        vueltas = []

        def procesar_falso(*args, **kwargs):
            vueltas.append(1)
            if len(vueltas) == 1:  # durante la primera vuelta llega otra carga
                self.assertIsNone(automatico.lanzar_procesamiento())
            return []

        with mock.patch.object(automatico, "procesar_pendientes", procesar_falso):
            automatico.lanzar_procesamiento()
        self.assertEqual(len(vueltas), 2)
        self.assertEqual(len(HiloInmediato.creados), 1)
        self.assertFalse(automatico._activo)

    def test_un_error_inesperado_no_deja_el_hilo_marcado_como_activo(self):
        with mock.patch.object(automatico, "procesar_pendientes", side_effect=RuntimeError("falla")), \
                self.assertLogs("interfaz.servicios.automatico", "ERROR"):
            automatico.lanzar_procesamiento()
        self.assertFalse(automatico._activo)

    def test_con_hilo_real_no_se_corren_dos_a_la_vez(self):
        en_curso, maximo, liberar = [0], [0], threading.Event()

        def procesar_lento(*args, **kwargs):
            en_curso[0] += 1
            maximo[0] = max(maximo[0], en_curso[0])
            liberar.wait(5)
            en_curso[0] -= 1
            return []

        automatico._recuperado = True
        with mock.patch.object(automatico.threading, "Thread", HILO_REAL), \
                mock.patch.object(automatico, "procesar_pendientes", procesar_lento), \
                mock.patch.object(automatico, "connection"):
            hilo = automatico.lanzar_procesamiento()
            self.assertIsNone(automatico.lanzar_procesamiento())
            liberar.set()
            hilo.join(5)
        self.assertFalse(hilo.is_alive())
        self.assertEqual(maximo[0], 1)
        self.assertFalse(automatico._activo)


class RecuperarTests(Base):
    def crear_colgado(self):
        with override_settings(PROCESAR_AL_SUBIR=False):
            self.subir_interior([SimpleUploadedFile(DJI_JPG, jpg_valido())])
        Vuelo.objects.update(estado=Vuelo.Estado.PROCESANDO)
        return Vuelo.objects.get()

    def test_al_abrir_cargas_se_retoma_un_vuelo_colgado(self):
        vuelo = self.crear_colgado()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.get(reverse("interfaz:cargas"))
        vuelo.refresh_from_db()
        self.assertEqual(vuelo.estado, Vuelo.Estado.ERROR)  # se volvió a analizar
        self.assertTrue(automatico._recuperado)

    def test_despues_de_recuperar_no_toca_los_que_estan_procesando(self):
        automatico._recuperado = True
        vuelo = self.crear_colgado()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.get(reverse("interfaz:cargas"))
        vuelo.refresh_from_db()
        self.assertEqual(vuelo.estado, Vuelo.Estado.PROCESANDO)
        self.assertEqual(HiloInmediato.creados, [])

    def test_comando_con_recuperar(self):
        vuelo = self.crear_colgado()
        salida = StringIO()
        call_command("procesar_vuelos", "--recuperar", "--una-vez", stdout=salida)
        vuelo.refresh_from_db()
        self.assertIn("Vuelos retomados: 1.", salida.getvalue())
        self.assertEqual(vuelo.estado, Vuelo.Estado.ERROR)

    def test_comando_sin_recuperar_no_toca_procesando(self):
        vuelo = self.crear_colgado()
        call_command("procesar_vuelos", "--una-vez", stdout=StringIO())
        vuelo.refresh_from_db()
        self.assertEqual(vuelo.estado, Vuelo.Estado.PROCESANDO)


class TablaCargasTests(Base):
    def test_la_tabla_se_marca_para_refrescar_mientras_hay_vuelos_en_proceso(self):
        with override_settings(PROCESAR_AL_SUBIR=False):
            self.subir_interior([SimpleUploadedFile(DJI_JPG, jpg_valido())])
            pagina = self.client.get(reverse("interfaz:cargas"))
        self.assertContains(pagina, 'data-en-proceso="1"')
        Vuelo.objects.update(estado=Vuelo.Estado.ERROR)
        self.assertContains(self.client.get(reverse("interfaz:cargas")), 'data-en-proceso="0"')
