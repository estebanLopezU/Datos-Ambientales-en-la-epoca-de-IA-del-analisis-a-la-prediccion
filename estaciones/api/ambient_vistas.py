
# -*- coding: utf-8 -*-
"""Vistas HTTP del modulo Ambient (receptor + APIs propias aisladas)."""
import csv
import ipaddress
import logging
import os
import socket
import subprocess
import time
from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.cache import cache
from django.db.models import Count, Max, Min
from django.db.models.functions import TruncDate
from django.http import HttpResponse, JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from estaciones import clima, pronostico, publicacion
from estaciones.api.ambient import (
    AMBIENT_CODIGO, diagnostico, dispositivo_desde_params,
    estacion_de_consola, traducir_ambient,
)
from estaciones.models import ConsolaAmbient, Lectura

logger = logging.getLogger(__name__)

# Minutos sin reportar para considerarla fuera de linea (valor inicial; cada
# consola puede tener el suyo).
UMBRAL_OFFLINE_MIN = 10

# --- sondeo de red (¿la consola sigue conectada aunque no Reporte?) --------
TTL_SONDA_S = 60
PUERTOS_SONDA = (80, 443)
TIMEOUT_TCP_S = 0.8
TIMEOUT_PING_MS = 1500


def _sondeo_habilitado():
    if os.environ.get("AMBIENT_SONDA_RED", "1").strip() == "0":
        return False
    return not getattr(settings, "EN_VERCEL", False)


@csrf_exempt
@require_GET
def ambient_recibir(request):
    """GET /weatherstation/updateweatherstation.php — receptor Ambient."""
    params = request.GET.dict()
    if not params:
        return HttpResponse("no data\n", status=400, content_type="text/plain")

    campos, advertencias = traducir_ambient(params)

    device_id = dispositivo_desde_params(params)
    if ConsolaAmbient.objects.filter(pk=device_id, activa=False).exists():
        return HttpResponse("consola eliminada en el panel\n", status=403,
                            content_type="text/plain")
    est = estacion_de_consola(device_id)
    if est is None:
        return HttpResponse("demasiadas consolas registradas\n", status=403,
                            content_type="text/plain")
    _registrar_consola(request, params, est,
                       diagnostico(params, campos, advertencias))
    metricas = {k: v for k, v in campos.items() if k != "timestamp"}
    if not metricas:
        # La consola llego (enlace OK) pero sin sensores validos
        # (ej. todo en -9999 al reconectar): se avisa sin tumbarla.
        return HttpResponse("nodata: sin sensores validos\n", status=200,
                            content_type="text/plain")
    _obj, creada = Lectura.objects.get_or_create(
        estacion=est,
        timestamp=campos["timestamp"],
        defaults=metricas,
    )
    resp = "success\n"
    if advertencias:
        resp += "warnings: " + "; ".join(advertencias) + "\n"
    r = HttpResponse(resp, content_type="text/plain", status=200)
    r["X-Ambient-Estado"] = "creada" if creada else "duplicada"
    return r


def _registrar_consola(request, params, est, detalle):
    """Upsert del inventario: cada ID que reporta queda registrado."""
    device_id = dispositivo_desde_params(params)
    ahora = timezone.now()
    # La consola llega directo por la red local. X-Forwarded-For lo puede
    # escribir cualquiera, y a esta IP el servidor le hace ping despues.
    ip = request.META.get("REMOTE_ADDR")
    bajas = {str(k).lower(): v for k, v in params.items()}
    software = (bajas.get("softwaretype") or "").strip() or None
    consola, _ = ConsolaAmbient.objects.get_or_create(
        device_id=device_id,
        defaults={"nombre": device_id, "estacion": est},
    )
    cambios = {"ultimo_reporte": ahora, "diagnostico": detalle}
    if consola.estacion_id is None:
        cambios["estacion"] = est
    if ip:
        cambios["ip_origen"] = ip
    if software:
        cambios["software"] = software[:100]
    for campo, valor in cambios.items():
        setattr(consola, campo, valor)
    consola.save(update_fields=[*cambios.keys()])


def lugar_consola(consola):
    """Donde esta instalada; sin coordenadas se usa Manizales."""
    est = consola.estacion
    con_punto = (est is not None and est.latitud is not None
                 and est.longitud is not None)
    return {
        "lugar": est.campus if est is not None else "",
        "latitud": float(est.latitud) if con_punto else None,
        "longitud": float(est.longitud) if con_punto else None,
    }


def resumen_consola(consola):
    """Ficha de una consola para el panel de red."""
    ahora = timezone.now()
    hace_seg = None
    en_linea = False
    if consola.ultimo_reporte is not None:
        hace_seg = int((ahora - consola.ultimo_reporte).total_seconds())
        en_linea = hace_seg <= consola.umbral_min * 60
    copia = not en_linea and publicacion.reportaba_al_publicar(consola, ahora)
    resumen = {"temperatura": None, "humedad_relativa": None,
               "velocidad_viento": None, "timestamp": None}
    if consola.estacion_id is not None:
        ult = (Lectura.objects.filter(estacion_id=consola.estacion_id)
               .order_by("-timestamp").first())
        if ult is not None:
            resumen = {
                "temperatura": ult.temperatura,
                "humedad_relativa": ult.humedad_relativa,
                "velocidad_viento": ult.velocidad_viento,
                "timestamp": timezone.localtime(ult.timestamp).isoformat(),
            }
    return {
        "device_id": consola.device_id,
        "nombre": consola.nombre,
        "en_linea": en_linea or copia,
        "copia": copia,         # enviaba datos al hacer la copia publica
        "hace_seg": hace_seg,
        "ultimo_reporte": (consola.ultimo_reporte.isoformat()
                            if consola.ultimo_reporte else None),
        "ip_origen": None if settings.SOLO_LECTURA else consola.ip_origen,
        "software": consola.software,
        "umbral_min": consola.umbral_min,
        "prediccion": consola.prediccion,
        **lugar_consola(consola),
        **resumen,
    }


@require_GET
def ambient_consolas(request):
    """GET /api/v1/ambient/consolas/ — inventario de consolas en red."""
    consolas = (ConsolaAmbient.objects.select_related("estacion")
                .filter(activa=True))
    return JsonResponse({
        "ok": True,
        "umbral_offline_min": UMBRAL_OFFLINE_MIN,
        "n": consolas.count(),
        "consolas": [resumen_consola(c) for c in consolas],
    })


# Lo que mide la consola: columna -> decimales al promediar.
SENSORES = {
    "temperatura": 1, "humedad_relativa": 0, "presion_barometrica": 1,
    "presion_absoluta": 1, "velocidad_viento": 1, "racha_viento": 1,
    "viento_promedio_10m": 1, "radiacion_solar": 0, "indice_uv": 1,
    "temperatura_interior": 1, "humedad_interior": 0, "lluvia_tasa": 1,
    "lluvia_evento": 1, "lluvia_hora": 1, "lluvia_dia": 1,
    "lluvia_semana": 1, "lluvia_mes": 1, "lluvia_anio": 1,
}
# Son acumulados o picos: en un grupo de lecturas vale el mayor, no el promedio.
_TOMAR_MAXIMO = {"racha_viento", "lluvia_tasa", "lluvia_evento",
                 "lluvia_hora", "lluvia_dia", "lluvia_semana", "lluvia_mes",
                 "lluvia_anio"}
_COLUMNAS = [*SENSORES, "direccion_viento"]
_LECTURAS_PARA_AUSENTES = 500


def consola_pedida(request):
    """La consola de ?consola=ID; sin parametro, la de la estacion 99."""
    device_id = (request.GET.get("consola") or "").strip()
    consolas = (ConsolaAmbient.objects.select_related("estacion")
                .filter(activa=True))
    if device_id:
        return consolas.filter(pk=device_id).first()
    return (consolas.filter(estacion_id=AMBIENT_CODIGO).first()
            or consolas.first())


def _inicio_dia(dia):
    return timezone.make_aware(datetime.combine(dia, datetime.min.time()))


def estado_consola(consola, sondear=True):
    """
    Ultima lectura y estado de una consola, listo para JSON.

    Con sondear=False no espera a la red: asi la pagina abre de inmediato y
    el sondeo (hasta 3 s si el aparato no responde) lo hace la API despues.
    """
    if consola is None or consola.estacion_id is None:
        return {"ok": True, "disponible": False,
                "mensaje": "aun no hay datos del Ambient"}
    lecturas = Lectura.objects.filter(estacion_id=consola.estacion_id)
    ultima = lecturas.order_by("-timestamp").first()
    if ultima is None:
        return {"ok": True, "disponible": False,
                "mensaje": "aun no hay datos del Ambient"}
    en_linea, motivo, _hace = estado_red(consola, sondear=sondear)
    momento = timezone.localtime(ultima.timestamp)
    dia = lecturas.filter(timestamp__gte=_inicio_dia(momento.date()),
                          timestamp__lte=ultima.timestamp).aggregate(
        temp_max=Max("temperatura"), temp_min=Min("temperatura"),
        racha_max=Max("racha_viento"), rad_max=Max("radiacion_solar"),
        uv_max=Max("indice_uv"), n=Count("pk"))
    recientes = lecturas.order_by("-timestamp")[:_LECTURAS_PARA_AUSENTES]
    con_dato = set()
    for fila in recientes.values(*SENSORES):
        con_dato.update(k for k, v in fila.items() if v is not None)
    return {
        "ok": True,
        "disponible": True,
        "consola": consola.device_id,
        "codigo": consola.estacion_id,
        "nombre": consola.nombre,
        "en_linea": en_linea,
        # Solo es "en vivo" si esta reportando; responder al ping no basta.
        "en_vivo": motivo == "reporte",
        "motivo": motivo,
        "estado_txt": estado_texto(motivo),
        "timestamp": momento.isoformat(),
        # Edad (s) calculada en el SERVIDOR, sin depender del reloj del
        # visitante.
        "hace_seg": int((timezone.now() - ultima.timestamp).total_seconds()),
        "umbral_offline_min": consola.umbral_min,
        **{k: getattr(ultima, k) for k in (*_COLUMNAS, "precipitacion")},
        "rumbo": clima.rumbo(ultima.direccion_viento),
        "sensacion": clima.sensacion(
            ultima.temperatura, ultima.humedad_relativa,
            ultima.velocidad_viento),
        "rocio": clima.rocio(ultima.temperatura, ultima.humedad_relativa),
        "rocio_in": clima.rocio(ultima.temperatura_interior,
                                ultima.humedad_interior),
        "uv_riesgo": clima.uv_riesgo(ultima.indice_uv),
        "dia": dia,
        "sensores_ausentes": [k for k in SENSORES if k not in con_dato],
    }


@require_GET
def ambient_ultima(request):
    """GET /api/v1/ambient/ultima/?consola=LUNA — ultima lectura y estado."""
    return JsonResponse(estado_consola(consola_pedida(request)))


def _tramo_pedido(request, lecturas, ultima):
    """(desde, hasta, minutos por punto) segun ?dia=AAAA-MM-DD o ?dias=N."""
    dia = request.GET.get("dia")
    if dia:
        try:
            inicio = _inicio_dia(date.fromisoformat(dia))
        except ValueError:
            return None
        return inicio, inicio + timedelta(days=1), 5
    dias = {"7": 7, "30": 30}.get(request.GET.get("dias"), 1)
    # El fin es exclusivo: un instante despues de la ultima lectura.
    return (ultima - timedelta(days=dias), ultima + timedelta(microseconds=1),
            {1: 5, 7: 30, 30: 120}[dias])


def _punto(clave, filas):
    """Un punto de la grafica a partir de las lecturas de ese tramo."""
    p = {"t": timezone.localtime(clave).isoformat(), "n": len(filas)}
    for k, dec in SENSORES.items():
        v = [f[k] for f in filas if f[k] is not None]
        if not v:
            p[k] = None
        else:
            p[k] = round(max(v) if k in _TOMAR_MAXIMO
                         else sum(v) / len(v), dec)
    p["direccion_viento"] = clima.direccion_media(
        (f["direccion_viento"], f["velocidad_viento"]) for f in filas)
    return p


@require_GET
def ambient_serie(request):
    """
    GET /api/v1/ambient/serie/?consola=LUNA[&dia=AAAA-MM-DD | &dias=1|7|30]

    La consola reporta cada ~20 s: se agrupa en tramos de 5, 30 o 120 min.
    Los tramos sin lecturas no aparecen (no se rellenan huecos).
    """
    consola = consola_pedida(request)
    vacio = {"ok": True, "puntos": [], "dias": []}
    if consola is None or consola.estacion_id is None:
        return JsonResponse(vacio)
    lecturas = Lectura.objects.filter(estacion_id=consola.estacion_id)
    ultima = lecturas.aggregate(m=Max("timestamp"))["m"]
    if ultima is None:
        return JsonResponse(vacio)
    tramo = _tramo_pedido(request, lecturas, ultima)
    if tramo is None:
        return JsonResponse({"ok": False, "error": "dia invalido"}, status=400)
    desde, hasta, minutos = tramo
    grupos = {}
    for f in (lecturas.filter(timestamp__gte=desde, timestamp__lt=hasta)
              .order_by("timestamp").values("timestamp", *_COLUMNAS)):
        paso = minutos * 60
        clave = datetime.fromtimestamp(
            int(f["timestamp"].timestamp()) // paso * paso,
            tz=f["timestamp"].tzinfo)
        grupos.setdefault(clave, []).append(f)
    dias = (lecturas.filter(timestamp__gte=ultima - timedelta(days=60))
            .annotate(d=TruncDate("timestamp")).values("d")
            .annotate(n=Count("pk")).order_by("d"))
    puntos = [_punto(k, v) for k, v in grupos.items()]
    return JsonResponse({
        "ok": True,
        "codigo": consola.estacion_id,
        "desde": timezone.localtime(desde).isoformat(),
        "hasta": timezone.localtime(hasta).isoformat(),
        "minutos_por_punto": minutos,
        "n": len(puntos),
        "puntos": puntos,
        "dias": [{"dia": d["d"].isoformat(), "lecturas": d["n"]}
                 for d in dias],
    })


class _Eco:
    """Archivo falso: devuelve cada linea en vez de guardarla."""

    def write(self, valor):
        return valor


@require_GET
def ambient_csv(request):
    """GET /api/v1/ambient/csv/ — las lecturas originales del mismo tramo."""
    consola = consola_pedida(request)
    lecturas = Lectura.objects.filter(
        estacion_id=consola.estacion_id if consola else None)
    ultima = lecturas.aggregate(m=Max("timestamp"))["m"]
    tramo = _tramo_pedido(request, lecturas, ultima) if ultima else None
    if tramo is None:
        return JsonResponse({"ok": False, "error": "sin datos"}, status=404)
    filas = (lecturas.filter(timestamp__gte=tramo[0], timestamp__lt=tramo[1])
             .order_by("timestamp").values_list("timestamp", *_COLUMNAS))
    escritor = csv.writer(_Eco(), delimiter=";")

    def lineas():
        # BOM, punto y coma y coma decimal: asi lo abre bien Excel en espanol.
        yield "\ufeff" + escritor.writerow(["fecha_hora", *_COLUMNAS])
        for ts, *valores in filas.iterator():
            yield escritor.writerow(
                [timezone.localtime(ts).strftime("%Y-%m-%d %H:%M:%S"),
                 *("" if v is None else str(v).replace(".", ",")
                   for v in valores)])

    r = StreamingHttpResponse(lineas(), content_type="text/csv; charset=utf-8")
    nombre = "".join(c for c in consola.device_id if c.isalnum() or c in "-_")
    r["Content-Disposition"] = (
        f'attachment; filename="{nombre or "consola"}_'
        f'{timezone.localtime(tramo[0]):%Y-%m-%d}.csv"')
    return r


@require_GET
def ambient_pronostico(request):
    """
    GET /api/v1/ambient/pronostico/?consola=ID — ahora, 12 horas y 7 dias.

    Open-Meteo, para el lugar de la consola (Manizales si no tiene). Cache de 30 min; sin internet responde
    ok:false y el panel lo dice sin romper lo demas.
    """
    consola = consola_pedida(request)
    lugar = lugar_consola(consola) if consola else {}
    punto = {}
    if lugar.get("latitud") is not None:
        punto = {"lat": round(lugar["latitud"], 3),
                 "lon": round(lugar["longitud"], 3)}
    clave = "ambient_pronostico_v3" + "".join(f"_{v}" for v in punto.values())
    datos = cache.get(clave)
    if datos is None:
        try:
            datos = pronostico.consultar_tarjetas(**punto)
        except Exception:
            logger.warning("Open-Meteo no respondio", exc_info=True)
            return JsonResponse({"ok": False, "mensaje": "sin conexion con Open-Meteo"})
        cache.set(clave, datos, 1800)
    return JsonResponse({"ok": True, **datos})


@require_GET
def ambient_prediccion(request):
    """GET /api/v1/ambient/prediccion/?consola=LUNA — proximas 1 a 6 horas."""
    from estaciones.ml.luna import predecir
    consola = consola_pedida(request)
    if consola is None or consola.estacion_id is None:
        return JsonResponse({"ok": True, "disponible": False,
                             "motivo": "sin-datos", "predicciones": []})
    if consola.prediccion != ConsolaAmbient.PREDICCION_PROPIA:
        return JsonResponse({"ok": True, "disponible": False,
                             "motivo": "desactivada", "predicciones": []})
    return JsonResponse(predecir(consola.estacion_id))


_ALCANZABLE_CACHE = {}


def _tcp_responde(ip):
    """¿Algun puerto de la consola acepta conexion? (no pide privilegios)."""
    if not _sondeo_habilitado():
        return False
    for puerto in PUERTOS_SONDA:
        try:
            with socket.create_connection((ip, puerto),
                                          timeout=TIMEOUT_TCP_S):
                return True
        except OSError:
            continue
    return False


def _ping(ip):
    """ICMP. True si responde; None si no se pudo determinar."""
    if not _sondeo_habilitado():
        return None
    comando = (["ping", "-n", "1", "-w", str(TIMEOUT_PING_MS), ip]
               if os.name == "nt"
               else ["ping", "-c", "1", "-W", "2", ip])
    try:
        r = subprocess.run(comando, capture_output=True,
                           timeout=(5 if os.name == "nt" else 4))
    except (OSError, subprocess.SubprocessError):
        return None
    if os.name == "nt":
        # Windows devuelve 0 tambien con "host de destino inaccesible" (lo
        # contesta el propio PC): solo una respuesta real trae TTL.
        return r.returncode == 0 and b"TTL=" in r.stdout.upper()
    return r.returncode == 0


def _alcanzable(ip, sondear=True):
    """True/False segun responda en la red; None si no se puede saber."""
    if not ip or not _sondeo_habilitado():
        return None
    try:
        if not ipaddress.ip_address(ip).is_private:
            return None         # solo se sondea la red local
    except ValueError:
        return None
    now = time.time()
    if ip in _ALCANZABLE_CACHE:
        ts, val = _ALCANZABLE_CACHE[ip]
        if now - ts < TTL_SONDA_S:
            return val
    if not sondear or settings.SOLO_LECTURA:
        return None         # una visita de internet no provoca pings en la red
    val = True if _tcp_responde(ip) else _ping(ip)
    _ALCANZABLE_CACHE[ip] = (now, val)
    return val


def estado_red(consola, ahora=None, sondear=True):
    """(en_linea, motivo, segundos desde el ultimo reporte)."""
    if consola is None or consola.ultimo_reporte is None:
        return False, "nunca", None
    ahora = ahora or timezone.now()
    hace = int((ahora - consola.ultimo_reporte).total_seconds())
    if hace <= consola.umbral_min * 60:
        return True, "reporte", hace
    if publicacion.reportaba_al_publicar(consola, ahora):
        return True, "copia", hace
    alcanzable = _alcanzable(consola.ip_origen, sondear)
    if alcanzable is True:
        return True, "red", hace
    if alcanzable is False:
        return False, "sin-red", hace
    return False, "desconocido", hace


def estado_texto(motivo):
    return {
        "reporte": "EN LINEA",
        "copia": "EN LINEA · copia publicada",
        "red": "EN LINEA · sin datos",
        "sin-red": "SIN CONEXION",
        "desconocido": "SIN DATOS RECIENTES",
        "nunca": "SIN DATOS RECIENTES",
    }.get(motivo, "SIN DATOS RECIENTES")

