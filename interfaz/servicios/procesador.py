"""Procesamiento en segundo plano de los Vuelo PENDIENTE (lo usan el hilo de `automatico.py`,
que se lanza al subir una carga por la web, y el comando `procesar_vuelos`).

1. Se reclama el vuelo pasándolo de PENDIENTE a PROCESANDO con un UPDATE condicional,
   para que dos procesos no tomen el mismo vuelo.
2. El análisis de imágenes ocurre fuera de la transacción (puede tardar minutos).
3. Los resultados se guardan dentro de una transacción y el vuelo queda PROCESADO;
   ante cualquier error queda en ERROR con un mensaje legible.
Es idempotente: solo se toman vuelos PENDIENTE y, si uno se vuelve a poner en PENDIENTE,
sus resultados se reemplazan en lugar de duplicarse.
"""

import logging
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from procesamiento import clasificacion, malla, pipeline
from procesamiento.calibracion import tipo_calibracion
from procesamiento.config import cargar_config, cargar_umbrales

from ..models import DanoMalla, Imagen, ResultadoHilera, Vuelo

log = logging.getLogger(__name__)


class ErrorProcesamiento(Exception):
    """Error con un mensaje pensado para el usuario."""


def reclamar(vuelo_id):
    return Vuelo.objects.filter(pk=vuelo_id, estado=Vuelo.Estado.PENDIENTE).update(estado=Vuelo.Estado.PROCESANDO) == 1


def recuperar_colgados():
    """Devuelve a PENDIENTE los vuelos que quedaron en PROCESANDO (p. ej. si se detuvo el servidor
    a mitad de un análisis). Solo debe llamarse cuando no hay ningún análisis en curso."""
    return Vuelo.objects.filter(estado=Vuelo.Estado.PROCESANDO).update(estado=Vuelo.Estado.PENDIENTE)


def procesar_pendientes(config=None, umbrales=None, salida=None):
    """Procesa todos los vuelos PENDIENTE. Devuelve la lista de (vuelo, estado final)."""
    config = config or cargar_config()
    umbrales = umbrales or cargar_umbrales()
    hechos = []
    for vuelo_id in Vuelo.objects.filter(estado=Vuelo.Estado.PENDIENTE).order_by("fecha", "pk").values_list("pk", flat=True):
        if not reclamar(vuelo_id):
            continue
        vuelo = Vuelo.objects.get(pk=vuelo_id)
        if salida:
            salida(f"Procesando {vuelo} (id {vuelo.pk})…")
        try:
            procesar(vuelo, config, umbrales)
        except ErrorProcesamiento as error:
            log.warning("Vuelo %s con error: %s", vuelo.pk, error)
            mensaje = str(error)
        except Exception as error:  # el vuelo no debe quedar en PROCESANDO
            log.exception("Error inesperado al procesar el vuelo %s", vuelo.pk)
            mensaje = f"Error inesperado al procesar las imágenes ({type(error).__name__}: {error})."
        else:
            mensaje = None
        if mensaje is None:
            estado = Vuelo.Estado.PROCESADO
        else:
            Vuelo.objects.filter(pk=vuelo.pk).update(estado=Vuelo.Estado.ERROR, mensaje_error=mensaje,
                                                     procesado_en=timezone.now())
            estado = Vuelo.Estado.ERROR
        hechos.append((vuelo, estado))
    return hechos


def _disparos(vuelo):
    """{num_disparo: {banda: Imagen}}"""
    grupos = defaultdict(dict)
    for imagen in vuelo.imagenes.all():
        grupos[imagen.num_disparo][imagen.banda] = imagen
    return dict(sorted(grupos.items()))


def _existe(imagen):
    return Path(imagen.ruta_original).is_file()


def mensaje_archivos_faltantes(faltan, total):
    """Mensaje para el usuario cuando los archivos originales ya no están."""
    carpeta = Path(faltan[0].ruta_original).parent
    if not carpeta.is_dir():
        inicio = f"La carpeta original {carpeta} ya no existe o no está conectada"
    else:
        inicio = f"Faltan {len(faltan)} de {total} archivos en la carpeta {carpeta} (por ejemplo {Path(faltan[0].ruta_original).name})"
    return (f"{inicio}, así que el vuelo no se pudo analizar. Vuelve a conectar la carpeta o el disco y "
            "reprocesa el vuelo, o impórtalo otra vez con importar_carpeta --copiar para guardar una copia "
            "en media/. Las miniaturas ya generadas se conservan.")


def _miniatura(imagen, lado):
    """JPG reducido de la RGB en MEDIA_ROOT/miniaturas/<vuelo>/. Devuelve la ruta relativa a MEDIA_ROOT."""
    from PIL import Image as PilImage
    from PIL import ImageOps

    relativa = Path("miniaturas") / str(imagen.vuelo_id) / (Path(imagen.ruta_original).stem + ".jpg")
    destino = Path(settings.MEDIA_ROOT) / relativa
    destino.parent.mkdir(parents=True, exist_ok=True)
    with PilImage.open(imagen.ruta_original) as foto:
        foto.draft("RGB", (lado, lado))
        foto = ImageOps.exif_transpose(foto).convert("RGB")  # fotos de celular giradas
        foto.thumbnail((lado, lado))
        foto.save(destino, "JPEG", quality=85)
    return relativa.as_posix()


MOTIVO_SIN_DRON = ("Fotos no capturadas con el dron: no hay bandas multiespectrales "
                   "para calcular NDVI/NDRE")


def procesar(vuelo, config, umbrales):
    disparos = _disparos(vuelo)
    if not disparos:
        if not vuelo.es_captura_dron:
            raise ErrorProcesamiento("La carga no trae fotos JPG o PNG.")
        raise ErrorProcesamiento("No hay disparos con nombres DJI en la carpeta de la carga "
                                 "(se esperan archivos como DJI_20260910152425_0001_MS_R.TIF).")
    faltan = [i for grupo in disparos.values() for i in grupo.values() if not _existe(i)]
    if faltan:
        raise ErrorProcesamiento(mensaje_archivos_faltantes(faltan, sum(len(g) for g in disparos.values())))

    # Miniaturas de las RGB (fuera de la transacción: son archivos).
    miniaturas = {}
    for grupo in disparos.values():
        if "RGB" in grupo:
            miniaturas[grupo["RGB"].pk] = _miniatura(grupo["RGB"], int(config["miniaturas"]["lado"]))

    if vuelo.tipo == Vuelo.Tipo.EXTERIOR:
        detecciones = {g["RGB"].pk: malla.detectar_roturas(g["RGB"].ruta_original, config["malla"])
                       for g in disparos.values() if "RGB" in g}
        with transaction.atomic():
            _guardar_miniaturas(miniaturas)
            DanoMalla.objects.filter(imagen__vuelo=vuelo, origen=DanoMalla.Origen.AUTOMATICO,
                                     estado=DanoMalla.Estado.PENDIENTE).delete()
            # Al reprocesar no se repite lo que el operador ya marcó, confirmó o descartó.
            previas = defaultdict(list)
            for imagen_id, region in DanoMalla.objects.filter(imagen__vuelo=vuelo).values_list("imagen_id", "region"):
                previas[imagen_id].append(region)
            DanoMalla.objects.bulk_create([
                DanoMalla(imagen_id=imagen_id, region=d.region, confianza=d.confianza,
                          severidad=d.severidad_sugerida, origen=DanoMalla.Origen.AUTOMATICO)
                for imagen_id, lista in detecciones.items() for d in lista
                if not any(malla.coinciden(d.region, p) for p in previas[imagen_id])
            ])
            _terminar(vuelo)
        return

    if not vuelo.es_captura_dron:
        # Cultivo con fotos comunes: se guardan (con miniatura), pero sin alinear ni calcular índices.
        _sin_bandas(vuelo, disparos, miniaturas, umbrales)
        return

    completos = {n: g for n, g in disparos.items() if all(b in g for b in pipeline.BANDAS_MS)}
    if not completos:
        raise ErrorProcesamiento("Ningún disparo trae las cuatro bandas multiespectrales (G, R, RE y NIR).")
    analisis = {}
    for num, grupo in completos.items():
        archivos = {b: i.ruta_original for b, i in grupo.items() if b != "F"}
        analisis[num] = pipeline.analizar_disparo(archivos, config)

    hilera = vuelo.carga.hilera if vuelo.carga_id else None
    calibracion = tipo_calibracion(config["calibracion"])
    umbral_ecc = config["alineacion"].get("umbral_ecc")
    with transaction.atomic():
        _guardar_miniaturas(miniaturas)
        Vuelo.objects.filter(pk=vuelo.pk).update(umbral_ecc=float(umbral_ecc) if umbral_ecc is not None else None)
        vuelo.umbral_ecc = umbral_ecc
        for num, grupo in completos.items():
            resultado = analisis[num]
            for banda, imagen in grupo.items():
                calidad = resultado["calidad"].get(banda)
                campos = {"calidad_alineacion": calidad}
                if banda == "RGB" or ("RGB" not in grupo and banda == "R"):
                    metricas = dict(resultado)
                    if hilera is None:
                        metricas["motivo"] = "; ".join(filter(None, ["asignación pendiente", resultado["motivo"]]))
                    campos["metricas"] = metricas
                Imagen.objects.filter(pk=imagen.pk).update(**campos)

        ResultadoHilera.objects.filter(vuelo=vuelo).delete()
        if hilera is not None:
            resumen = pipeline.agregar_hilera(list(analisis.values()))
            con_dano = [(n, a["dano"]["porcentaje"]) for n, a in analisis.items() if a.get("confiable") and a.get("dano")]
            num_ref = max(con_dano, key=lambda x: x[1])[0] if con_dano else next(iter(completos))
            grupo_ref = completos[num_ref]
            imagen_ref = grupo_ref.get("RGB") or grupo_ref.get("R")
            regiones = analisis[num_ref]["dano"]["regiones"] if analisis[num_ref].get("dano") else []
            ResultadoHilera.objects.create(
                vuelo=vuelo, hilera=hilera, imagen_ref=imagen_ref,
                ndvi=resumen.get("ndvi"), ndre=resumen.get("ndre"), gndvi=resumen.get("gndvi"),
                dano_foliar_pct=resumen.get("dano"), cobertura_pct=resumen.get("cobertura"),
                n_disparos=resumen["n_disparos"], calibracion=calibracion,
                motivo={"resumen": resumen.get("motivo_invalida") or "pendiente de clasificar",
                        "valida": resumen["valida"], "manchas": resumen.get("manchas", False),
                        "ndre_ndvi": resumen.get("ndre_ndvi"), "regiones": regiones,
                        "oidio_pct": resumen.get("oidio"),
                        "disparos_excluidos": [{"disparo": n, "motivo": a["motivo"]}
                                               for n, a in analisis.items() if not a.get("confiable")]},
            )
        _terminar(vuelo)
        reclasificar_jornada(vuelo.fecha, umbrales)


def _sin_bandas(vuelo, disparos, miniaturas, umbrales):
    """Vuelo INTERIOR sin dron: la hilera queda sin clasificar, con el motivo."""
    hilera = vuelo.carga.hilera if vuelo.carga_id else None
    metricas = {"motivo": MOTIVO_SIN_DRON, "confiable": False}
    with transaction.atomic():
        _guardar_miniaturas(miniaturas)
        Imagen.objects.filter(vuelo=vuelo, banda=Imagen.Banda.RGB).update(metricas=metricas)
        ResultadoHilera.objects.filter(vuelo=vuelo).delete()
        if hilera is not None:
            ResultadoHilera.objects.create(
                vuelo=vuelo, hilera=hilera, imagen_ref=next(iter(disparos.values()))["RGB"],
                n_disparos=len(disparos),
                motivo={"resumen": MOTIVO_SIN_DRON, "valida": False, "manchas": False, "regiones": [],
                        "disparos_excluidos": [], "sin_dron": True},
            )
        _terminar(vuelo)
        reclasificar_jornada(vuelo.fecha, umbrales)


def _guardar_miniaturas(miniaturas):
    for imagen_id, ruta in miniaturas.items():
        Imagen.objects.filter(pk=imagen_id).update(ruta_miniatura=ruta)


def _terminar(vuelo):
    Vuelo.objects.filter(pk=vuelo.pk).update(estado=Vuelo.Estado.PROCESADO, mensaje_error="", procesado_en=timezone.now())


def _resultados_jornada(fecha):
    """Último resultado de cada hilera en los vuelos INTERIOR PROCESADO de la fecha."""
    resultados = (ResultadoHilera.objects
                  .filter(vuelo__fecha=fecha, vuelo__tipo=Vuelo.Tipo.INTERIOR, vuelo__estado=Vuelo.Estado.PROCESADO)
                  .select_related("vuelo")
                  .order_by("hilera_id", "-vuelo__es_captura_dron", "-vuelo__procesado_en", "-vuelo_id"))
    por_hilera = {}
    for r in resultados:
        por_hilera.setdefault(r.hilera_id, r)
    return por_hilera


def fecha_anterior(fecha):
    # Solo jornadas con fotos del dron: las fotos comunes no tienen índices con qué comparar.
    return (Vuelo.objects.filter(fecha__lt=fecha, tipo=Vuelo.Tipo.INTERIOR, estado=Vuelo.Estado.PROCESADO,
                                 resultados__isnull=False, es_captura_dron=True)
            .order_by("-fecha").values_list("fecha", flat=True).first())


def hay_oidio(porcentaje, umbrales):
    """Si las manchas blancas de la hilera llegan al % de umbrales.toml ([oidio] porcentaje_minimo)."""
    minimo = umbrales.get("oidio", {}).get("porcentaje_minimo")
    return porcentaje is not None and minimo is not None and porcentaje >= float(minimo)


def reclasificar_jornada(fecha, umbrales):
    """Clasifica todas las hileras de la jornada contra la propia jornada (y la anterior, si existe)."""
    actuales = _resultados_jornada(fecha)
    anterior = fecha_anterior(fecha)
    previos = {}
    if anterior:
        previos = {h: {"ndre": r.ndre, "gndvi": r.gndvi} for h, r in _resultados_jornada(anterior).items()
                   if r.motivo.get("valida")}
    entrada = [{
        "clave": h, "ndvi": r.ndvi, "ndre": r.ndre, "gndvi": r.gndvi, "dano": r.dano_foliar_pct,
        "manchas": r.motivo.get("manchas", False), "valida": bool(r.motivo.get("valida")),
        "motivo_invalida": r.motivo.get("resumen") if not r.motivo.get("valida") else "",
    } for h, r in actuales.items()]
    clasificadas = clasificacion.clasificar(entrada, previos, umbrales)
    for h, r in actuales.items():
        c = clasificadas[h]
        motivo = {k: v for k, v in r.motivo.items()
                  if k in ("valida", "manchas", "ndre_ndvi", "regiones", "disparos_excluidos", "oidio_pct")}
        motivo.update(c["motivo"])
        motivo["oidio"] = hay_oidio(motivo.get("oidio_pct"), umbrales)
        motivo["jornada"] = fecha.isoformat()
        motivo["jornada_anterior"] = anterior.isoformat() if anterior else None
        ResultadoHilera.objects.filter(pk=r.pk).update(nivel=c["nivel"], tipo_alerta=c["tipo_alerta"], motivo=motivo)
