# -*- coding: utf-8 -*-
"""
Cuando se publico la copia que se ve en Vercel y cada cuanto se revisa.

Lo escribe `manage.py publicar` en publicacion.json, que viaja con la copia.
En el servidor que recibe los datos no se usa: alli todo es en vivo.
"""
import json
from datetime import datetime, timedelta
from functools import lru_cache

from django.conf import settings
from django.utils import timezone

ARCHIVO = settings.BASE_DIR / "publicacion.json"
# Lo que puede tardar en armarse y subirse una publicacion.
MARGEN_MIN = 15


def leer():
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def actual():
    """{"publicado": datetime, "cada_min": int | None}, o None si no es copia."""
    if not settings.EN_VERCEL:
        return None
    datos = leer()
    try:
        return {"publicado": datetime.fromisoformat(datos["publicado"]),
                "cada_min": datos.get("cada_min")}
    except (KeyError, TypeError, ValueError):
        return None


def reportaba_al_publicar(consola, ahora=None):
    """
    ¿La consola enviaba datos cuando se hizo la copia, y la copia es reciente?

    Sin esto una consola encendida saldria desconectada en internet a los
    pocos minutos de publicar, solo porque la copia no se actualiza sola.
    """
    copia = actual()
    if not copia or not copia["cada_min"] or consola.ultimo_reporte is None:
        return False
    edad = (ahora or timezone.now()) - copia["publicado"]
    return (copia["publicado"] - consola.ultimo_reporte
            <= timedelta(minutes=consola.umbral_min)
            and edad <= timedelta(minutes=copia["cada_min"] + MARGEN_MIN))


def contexto(request):
    """Para las plantillas: {{ publicacion.publicado }}."""
    return {"publicacion": actual(),
            "hay_predictor": not settings.SOLO_LECTURA}
