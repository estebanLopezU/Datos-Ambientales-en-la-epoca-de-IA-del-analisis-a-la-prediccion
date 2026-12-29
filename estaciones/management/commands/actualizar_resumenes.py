# -*- coding: utf-8 -*-
"""Pone al dia los resumenes por dia y por hora (ver estaciones/resumen.py)."""
from django.core.cache import cache
from django.core.management.base import BaseCommand

from estaciones import resumen
from estaciones.models import Estacion
from estaciones.views import ESTACIONES_PRINCIPALES


class Command(BaseCommand):
    help = "Actualiza los resumenes de las estaciones principales"

    def add_arguments(self, parser):
        parser.add_argument(
            "--rehacer", action="store_true",
            help="Recalcula todo (si se editaron o borraron lecturas a mano)")

    def handle(self, *args, **opciones):
        for est in Estacion.objects.filter(codigo__in=ESTACIONES_PRINCIPALES):
            n = resumen.actualizar(est, rehacer=opciones["rehacer"])
            h = resumen.actualizar_horas(est, rehacer=opciones["rehacer"])
            self.stdout.write(f"{est.codigo} {est.nombre}: {n:,} dias y "
                              f"{h:,} horas actualizados")
        cache.clear()
