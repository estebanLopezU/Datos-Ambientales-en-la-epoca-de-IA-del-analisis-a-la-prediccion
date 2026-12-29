# -*- coding: utf-8 -*-
"""Paginas del modulo Ambient (aislado del dashboard principal)."""
from django.conf import settings
from django.shortcuts import render

from estaciones.api.ambient_vistas import (
    UMBRAL_OFFLINE_MIN, estado_consola, resumen_consola,
)
from estaciones.estaticos import version_estaticos
from estaciones.models import ConsolaAmbient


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
            "version_estaticos": version_estaticos(),
        })
    return render(request, "ambient_consola.html", {
        "consola": consola,
        # Sin sondear la red: la pagina abre ya y el JS confirma el estado.
        "inicial": estado_consola(consola, sondear=False),
        "solo_lectura": settings.SOLO_LECTURA,
        "diagnostico": consola.diagnostico,
        "umbral_min": UMBRAL_OFFLINE_MIN,
        "version_estaticos": version_estaticos(),
    })
