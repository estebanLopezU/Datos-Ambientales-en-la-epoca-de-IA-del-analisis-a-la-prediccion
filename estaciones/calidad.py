# -*- coding: utf-8 -*-
"""
Calidad de los datos historicos.

Los datos originales NO se modifican ni se borran: aqui solo se declara que
tramos son sospechosos, para dejarlos fuera de los totales y avisarlo.
Los datos que la red no suministro siguen siendo nulos y nunca se rellenan.
"""
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

# Fechas locales (America/Bogota), ambas incluidas.
PERIODOS_SOSPECHOSOS = (
    {
        "estacion": 24,
        "variable": "precipitacion",
        "desde": date(2005, 10, 1),
        "hasta": date(2005, 12, 31),
        "motivo": ("Lluvia de La Nubia entre el 1 de octubre y el 31 de "
                   "diciembre de 2005: los valores originales no son creíbles "
                   "(hasta 4.108 mm en un día) y no se suman a los totales."),
    },
)


def filtro_sospechoso(variable):
    """Q con las lecturas sospechosas de esa variable."""
    q = Q(pk__in=[])
    for p in PERIODOS_SOSPECHOSOS:
        if p["variable"] != variable:
            continue
        inicio = timezone.make_aware(datetime.combine(p["desde"], time.min))
        fin = timezone.make_aware(
            datetime.combine(p["hasta"] + timedelta(days=1), time.min))
        q |= Q(estacion_id=p["estacion"],
               timestamp__gte=inicio, timestamp__lt=fin)
    return q


def motivos_sospecha(estacion, variable, cubo):
    """
    Motivos de sospecha que tocan un cubo del historial.

    cubo es la clave local del periodo: "2005", "2005-10", "2005-10-02" o
    "2005-10-02 14:00". Al ser ISO se compara por prefijo.
    """
    clave = cubo[:10]
    n = len(clave)
    return [p["motivo"] for p in PERIODOS_SOSPECHOSOS
            if p["estacion"] == estacion and p["variable"] == variable
            and p["desde"].isoformat()[:n] <= clave
            <= p["hasta"].isoformat()[:n]]


def es_sospechoso(estacion, variable, dia):
    """True si ese dia local cae en un tramo sospechoso."""
    return any(p["estacion"] == estacion and p["variable"] == variable
               and p["desde"] <= dia <= p["hasta"]
               for p in PERIODOS_SOSPECHOSOS)
