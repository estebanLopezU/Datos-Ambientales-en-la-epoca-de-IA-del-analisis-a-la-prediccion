# -*- coding: utf-8 -*-
"""Paginas del modulo Ambient (aislado del dashboard principal)."""
import hashlib
from functools import lru_cache
from pathlib import Path

from django.shortcuts import render

from estaciones.api.ambient_vistas import (
    UMBRAL_OFFLINE_MIN, estado_consola, resumen_consola,
)
from estaciones.models import ConsolaAmbient

_ESTATICOS = ("css/luna.css", "css/ambient_cielo.css",
              "js/luna.js", "js/luna_red.js", "js/ambient_cielo.js")


def _version_estaticos():
    """Huella del CSS y JS: al cambiar, el navegador no usa su copia vieja."""
    carpeta = Path(__file__).resolve().parent / "static"
    return _huella(tuple((carpeta / n).stat().st_mtime_ns for n in _ESTATICOS))


@lru_cache(maxsize=4)
def _huella(_fechas):
    carpeta = Path(__file__).resolve().parent / "static"
    huella = hashlib.sha256()
    for nombre in _ESTATICOS:
        huella.update((carpeta / nombre).read_bytes())
    return huella.hexdigest()[:10]


def ambient(request):
    """
    Panel /ambient/.

    Sin parametro (o con una consola desconocida): lista de consolas.
    Con ?consola=LUNA: detalle de esa consola.
    """
    device_id = (request.GET.get("consola") or "").strip()
    consola = (ConsolaAmbient.objects.select_related("estacion")
               .filter(pk=device_id).first() if device_id else None)
    if consola is None:
        return render(request, "ambient_red.html", {
            "inicial": [resumen_consola(c) for c in
                        ConsolaAmbient.objects.filter(activa=True)],
            "no_encontrada": device_id,
            "umbral_min": UMBRAL_OFFLINE_MIN,
            "version": _version_estaticos(),
        })
    return render(request, "ambient_consola.html", {
        "consola": consola,
        # Sin sondear la red: la pagina abre ya y el JS confirma el estado.
        "inicial": estado_consola(consola, sondear=False),
        "diagnostico": consola.diagnostico,
        "umbral_min": UMBRAL_OFFLINE_MIN,
        "version": _version_estaticos(),
    })
