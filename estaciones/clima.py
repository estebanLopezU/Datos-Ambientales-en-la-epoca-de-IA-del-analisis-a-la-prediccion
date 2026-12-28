# -*- coding: utf-8 -*-
"""Magnitudes derivadas que usa el modulo Ambient (LUNA)."""
import math

RUMBOS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
          "S", "SSO", "SO", "OSO", "O", "ONO", "NO", "NNO")


def rumbo(grados):
    """Punto cardinal (16 rumbos) desde el que sopla el viento."""
    if grados is None:
        return None
    return RUMBOS[int((float(grados) % 360.0) / 22.5 + 0.5) % 16]


def rocio(t, hr):
    """Punto de rocio (C) con la aproximacion de Magnus."""
    if t is None or hr is None or not (0 < hr <= 100):
        return None
    g = math.log(hr / 100.0) + (17.62 * t) / (243.12 + t)
    return round(243.12 * g / (17.62 - g), 1)


def sensacion(t, hr, v_ms):
    """Aparente: calor si >=27 C, viento frio si <=10 C, si no el aire."""
    if t is None:
        return None
    if t >= 27 and hr is not None:
        tf = t * 9 / 5 + 32
        hi = (-42.379 + 2.04901523 * tf + 10.14333127 * hr
              - 0.22475541 * tf * hr - 0.00683783 * tf ** 2
              - 0.05481717 * hr ** 2 + 0.00122874 * tf ** 2 * hr
              + 0.00085282 * tf * hr ** 2 - 0.00000199 * tf ** 2 * hr ** 2)
        return round(max((hi - 32) * 5 / 9, t), 1)
    if t <= 10 and v_ms is not None and v_ms * 3.6 >= 4.8:
        k = (v_ms * 3.6) ** 0.16
        return round(min(13.12 + 0.6215 * t - 11.37 * k
                         + 0.3965 * t * k, t), 1)
    return round(t, 1)


def uv_riesgo(uv):
    """Categoria de la OMS para el indice UV."""
    if uv is None:
        return None
    for tope, nombre in ((3, "bajo"), (6, "moderado"), (8, "alto"),
                         (11, "muy alto")):
        if uv < tope:
            return nombre
    return "extremo"


def direccion_media(pares):
    """
    Direccion media de [(grados, peso)], como vector.

    El promedio simple no sirve: 350 y 10 grados darian 180 (sur) en vez
    de 0 (norte).
    """
    x = y = 0.0
    for grados, peso in pares:
        if grados is not None:
            x += (peso or 0) * math.cos(math.radians(grados))
            y += (peso or 0) * math.sin(math.radians(grados))
    if math.hypot(x, y) < 1e-9:
        return None
    return round(math.degrees(math.atan2(y, x)) % 360.0, 0)
