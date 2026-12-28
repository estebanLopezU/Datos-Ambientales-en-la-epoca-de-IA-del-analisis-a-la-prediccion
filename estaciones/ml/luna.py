# -*- coding: utf-8 -*-
"""
Prediccion a 1-6 horas para las consolas Ambient (LUNA), en Python puro.

LUNA tiene muy pocos dias de datos para aprender de ellos, asi que el modelo
aprende de los registros de 2016 a 2022 de La Nubia y Palogrande como cambia
el tiempo en Manizales segun la hora, la epoca del anio y lo que marcan los
sensores. Con la ultima hora de LUNA estima cuanto
van a cambiar la temperatura y la humedad, y que tan probable es que llueva.

Es una regresion lineal por hora del dia. El modelo entrenado, con su error
medido en anios que no vio, vive en modelos/luna.json y se regenera con
`python manage.py entrenar_luna`.
"""
import json
import math
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from django.utils import timezone

from estaciones.models import Lectura

RUTA_MODELO = Path(__file__).resolve().parent / "modelos" / "luna.json"
HORIZONTES = (1, 2, 3, 4, 5, 6)
VARIABLES = ("temperatura", "humedad_relativa", "lluvia")
N_RASGOS = 7
LLUVIA_MIN_MM = 0.2         # menos que esto en el tramo cuenta como seco
EDAD_MAX_MIN = 60           # lectura mas vieja que esto: no se predice
LECTURAS_MIN = 3            # en la ultima hora


def rasgos(temp, hum, rad, llueve, dia_anio):
    """Entradas del modelo. El orden es parte del modelo entrenado."""
    w = 2 * math.pi * dia_anio / 365.25
    return (1.0, temp / 10.0, hum / 50.0, rad / 500.0,
            math.sin(w), math.cos(w), 1.0 if llueve else 0.0)


@lru_cache(maxsize=1)
def modelo():
    """Modelo entrenado, o None si aun no existe."""
    try:
        return json.loads(RUTA_MODELO.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def estimar(coef, hora, x, variable, horizonte):
    """Cambio esperado (o probabilidad de lluvia) para esa hora del dia."""
    fila = coef[variable][str(horizonte)][hora % 24]
    return sum(c * v for c, v in zip(fila, x))


def _ultima_hora(estacion_id, hasta):
    """Promedios de los 60 min que terminan en `hasta`, o None si no alcanza."""
    filas = list(Lectura.objects.filter(
        estacion_id=estacion_id, timestamp__gt=hasta - timedelta(hours=1),
        timestamp__lte=hasta).order_by("timestamp").values(
            "temperatura", "humedad_relativa", "radiacion_solar",
            "lluvia_dia", "lluvia_hora", "lluvia_tasa"))

    def lista(k):
        return [f[k] for f in filas if f[k] is not None]

    medios = []
    for k in ("temperatura", "humedad_relativa", "radiacion_solar"):
        v = lista(k)
        if len(v) < LECTURAS_MIN:
            return None
        medios.append(sum(v) / len(v))
    dia = lista("lluvia_dia")
    llueve = (any(b > a for a, b in zip(dia, dia[1:]))
              or any(v > 0 for v in lista("lluvia_tasa"))
              or (lista("lluvia_hora") or [0])[-1] > 0)
    return (*medios, llueve)


def predecir(estacion_id, ahora=None):
    """
    Prediccion de las proximas 6 horas.

    disponible=False (con el motivo) cuando no hay datos recientes: con la
    consola desconectada no se inventa un futuro a partir de lecturas viejas.
    """
    ahora = ahora or timezone.now()
    m = modelo()
    base = {"ok": True, "disponible": False, "motivo": None,
            "predicciones": [], "calidad": m["calidad"] if m else None,
            "entrenamiento": m["entrenamiento"] if m else None}
    if m is None:
        return {**base, "motivo": "sin-modelo"}
    ultima = (Lectura.objects.filter(estacion_id=estacion_id)
              .order_by("-timestamp").values_list("timestamp", flat=True)
              .first())
    if ultima is None:
        return {**base, "motivo": "sin-datos"}
    base["ultima_lectura"] = timezone.localtime(ultima).isoformat()
    if ahora - ultima > timedelta(minutes=EDAD_MAX_MIN):
        return {**base, "motivo": "datos-viejos"}
    entrada = _ultima_hora(estacion_id, ultima)
    if entrada is None:
        return {**base, "motivo": "pocas-lecturas"}
    temp, hum, rad, llueve = entrada

    # El modelo aprendio con promedios de horas de reloj (centro en y media).
    # La ultima hora de LUNA casi nunca coincide: se interpola entre las dos
    # horas vecinas.
    centro = timezone.localtime(ultima) - timedelta(minutes=30)
    pos = centro.hour + centro.minute / 60.0 - 0.5
    h0, frac = math.floor(pos), pos - math.floor(pos)
    x = rasgos(temp, hum, rad, llueve, centro.timetuple().tm_yday - 1)

    def mezcla(f):
        return (1 - frac) * f(h0) + frac * f(h0 + 1)

    probabilidad = 0.0
    for k in HORIZONTES:
        fila = {"horizonte_h": k,
                "hora": (centro + timedelta(hours=k)).isoformat()}
        for var, actual, lo, hi in (("temperatura", temp, -20, 50),
                                    ("humedad_relativa", hum, 0, 100)):
            valor = actual + mezcla(
                lambda h: estimar(m["coef"], h, x, var, k))
            bajo, alto = (
                mezcla(lambda h: m["rango"][var][str(k)][h % 24][i])
                for i in (0, 1))
            fila[var] = {
                clave: round(min(max(v, lo), hi), 1) for clave, v in
                (("valor", valor), ("min", valor + bajo),
                 ("max", valor + alto))}
        # Probabilidad de que llueva en algun momento desde ahora hasta esa
        # hora: por definicion no puede bajar al alargar el plazo.
        p = mezcla(lambda h: estimar(m["coef"], h, x, "lluvia", k))
        probabilidad = max(probabilidad, min(max(p, 0.01), 0.98))
        fila["prob_lluvia_pct"] = round(probabilidad * 100)
        base["predicciones"].append(fila)
    return {**base, "disponible": True}
