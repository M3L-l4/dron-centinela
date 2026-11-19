"""Procesamiento automático de los vuelos subidos por la web.

Al guardar una carga se lanza (después del commit) un hilo en segundo plano que procesa todos
los vuelos PENDIENTE con `procesar_pendientes`, hasta que no quede ninguno. La página responde
de inmediato y el análisis sigue aunque se cierre el navegador: el hilo vive en el proceso del
servidor. Solo corre un hilo a la vez (los vuelos se analizan de a uno); si llega otra carga
mientras trabaja, el mismo hilo la toma en su siguiente vuelta.

Si el servidor se detiene a mitad de un análisis, ese vuelo queda en PROCESANDO. La primera vez
que se lanza el hilo en un proceso nuevo del servidor, esos vuelos vuelven a PENDIENTE (en ese
momento ningún análisis de este servidor está vivo) y se procesan de nuevo. A mano:
`python manage.py procesar_vuelos --recuperar --una-vez`.

Supone un único proceso de servidor (runserver). Se desactiva con settings.PROCESAR_AL_SUBIR.
"""

import logging
import threading

from django.conf import settings
from django.db import connection, transaction

from ..models import Vuelo
from .procesador import procesar_pendientes, recuperar_colgados

log = logging.getLogger(__name__)

_candado = threading.Lock()  # protege _activo y _recuperado
_activo = False  # hay un hilo trabajando
_pedido = False  # llegó trabajo nuevo mientras el hilo trabajaba
_recuperado = False  # ya se devolvieron a PENDIENTE los vuelos colgados de este proceso


def hay_trabajo():
    """True si hay vuelos que el hilo tomaría (PENDIENTE, o PROCESANDO colgados antes de recuperar)."""
    estados = [Vuelo.Estado.PENDIENTE] if _recuperado else [Vuelo.Estado.PENDIENTE, Vuelo.Estado.PROCESANDO]
    return Vuelo.objects.filter(estado__in=estados).exists()


def programar_procesamiento():
    """Lanza el procesamiento cuando termine la transacción actual (o ya, si no hay ninguna)."""
    if getattr(settings, "PROCESAR_AL_SUBIR", True):
        transaction.on_commit(lanzar_procesamiento)


def lanzar_procesamiento():
    """Inicia el hilo si no hay uno trabajando; si lo hay, le avisa que vuelva a revisar.

    Devuelve el hilo nuevo, o None si ya había uno."""
    global _activo, _pedido
    with _candado:
        if _activo:
            _pedido = True
            return None
        _activo = True
        _pedido = False
    hilo = threading.Thread(target=_trabajar, name="centinela-procesamiento", daemon=True)
    hilo.start()
    return hilo


def _trabajar():
    global _activo, _pedido, _recuperado
    try:
        while True:
            try:
                if not _recuperado:
                    recuperados = recuperar_colgados()
                    if recuperados:
                        log.warning("Se reanudan %s vuelo(s) que quedaron en PROCESANDO.", recuperados)
                    _recuperado = True
                for vuelo, estado in procesar_pendientes():
                    log.info("Vuelo %s: %s", vuelo.pk, estado)
            except Exception:  # el hilo no debe quedar marcado como activo
                log.exception("Error en el procesamiento automático de vuelos")
            with _candado:
                if not _pedido:
                    _activo = False
                    return
                _pedido = False
    finally:
        with _candado:
            _activo = False
        if threading.current_thread() is not threading.main_thread():
            connection.close()  # cada hilo abre su propia conexión a la base de datos
