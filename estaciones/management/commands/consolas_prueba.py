# -*- coding: utf-8 -*-
"""
Crea consolas ficticias en una base DE PRUEBA para ensayar el Predictor.

Lo normal es usar  scripts\\demo_consolas.ps1 , que prepara esa base y abre
la pagina. Se niega a escribir en una base cuyo nombre no diga "prueba".

Las consolas repiten dias reales de La Nubia y Palogrande corridos hasta hoy.
Como se sabe que paso despues, al final compara la prediccion con la realidad.
"""
import random
from datetime import datetime, timedelta, timezone as tz
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max
from django.test import Client
from django.utils import timezone

from estaciones import predictor
from estaciones.models import ConsolaAmbient, Lectura

DIAS = 21
# id: (nombre, estacion de origen, grados de mas, dias de historia)
CONSOLAS = {
    "PRUEBA1": ("Ficticia Norte", 24, 0.0, DIAS),
    "PRUEBA2": ("Ficticia Sur", 29, 0.0, DIAS),
    "PRUEBA3": ("Ficticia descalibrada", 24, 3.0, DIAS),
    "PRUEBA4": ("Ficticia recién instalada", 29, 0.0, 2),
}


class Command(BaseCommand):
    help = "Crea consolas ficticias en una base de prueba"

    def handle(self, *args, **op):
        base = Path(str(settings.DATABASES["default"]["NAME"]))
        if "prueba" not in base.name.lower():
            raise CommandError(
                f"{base.name} no es una base de prueba. Usa "
                "scripts\\demo_consolas.ps1: los datos ficticios nunca van "
                "en la base real.")
        ahora = timezone.now().replace(microsecond=0)
        azar = random.Random(7)
        for pk, (nombre, origen, extra, dias) in CONSOLAS.items():
            ultima = Lectura.objects.filter(estacion_id=origen).aggregate(
                m=Max("timestamp"))["m"]
            if ultima is None:
                raise CommandError(f"La estacion {origen} no tiene datos.")
            # Dias enteros, para que las 3 p. m. sigan siendo las 3 p. m., y
            # dejando sin usar los 3 ultimos: son la respuesta correcta.
            corrido = timedelta(days=(ahora - ultima).days + 4)
            corte = ahora - corrido
            filas = list(Lectura.objects.filter(
                estacion_id=origen, timestamp__lte=corte,
                timestamp__gt=corte - timedelta(days=dias))
                .order_by("timestamp"))
            if not filas:
                raise CommandError("Faltan lecturas recientes en esta base.")
            acumulado, dia, nuevas = 0.0, None, []
            for f in filas:
                t = f.timestamp + corrido
                hoy = timezone.localtime(t).date()
                acumulado = 0.0 if hoy != dia else acumulado
                dia = hoy
                acumulado += f.precipitacion or 0
                nuevas.append({
                    "t": t, "lluvia": round(acumulado, 1),
                    "temp": None if f.temperatura is None else
                    f.temperatura + extra + azar.gauss(0, 0.15),
                    "hum": f.humedad_relativa, "viento": f.velocidad_viento,
                    "sol": f.radiacion_solar, "dir": f.direccion_viento})
            # La ultima hora entra como la mandaria el aparato de verdad.
            en_vivo = [n for n in nuevas if n["t"] > ahora - timedelta(hours=1)]
            cliente = Client(HTTP_HOST="localhost")
            for n in en_vivo or nuevas[-1:]:
                r = cliente.get(
                    "/weatherstation/updateweatherstation.php",
                    self._reporte(pk, n))
                if r.status_code != 200:
                    raise CommandError(f"El receptor respondio {r.status_code}")
            consola = ConsolaAmbient.objects.get(pk=pk)
            consola.nombre = nombre
            consola.save(update_fields=["nombre"])
            Lectura.objects.bulk_create([Lectura(
                estacion_id=consola.estacion_id, timestamp=n["t"],
                temperatura=n["temp"], humedad_relativa=n["hum"],
                velocidad_viento=n["viento"], radiacion_solar=n["sol"],
                direccion_viento=n["dir"], lluvia_dia=n["lluvia"])
                for n in nuevas if n not in en_vivo],
                ignore_conflicts=True, batch_size=1000)
            self._comprobar(consola, origen, corrido, extra)

    @staticmethod
    def _reporte(pk, n):
        q = {"ID": pk, "PASSWORD": "x", "action": "updateraw",
             "dateutc": n["t"].astimezone(tz.utc).strftime("%Y-%m-%d %H:%M:%S"),
             "dailyrainin": n["lluvia"] / 25.4}
        for k, v in (("tempf", n["temp"] and n["temp"] * 9 / 5 + 32),
                     ("humidity", n["hum"]), ("winddir", n["dir"]),
                     ("windspeedmph", None if n["viento"] is None
                      else n["viento"] / 0.44704),
                     ("solarradiation", n["sol"])):
            if v is not None:
                q[k] = round(v, 3)
        return q

    def _comprobar(self, consola, origen, corrido, extra):
        p = predictor.predecir_consola(consola.estacion_id)
        self.stdout.write(f"\n{consola.pk} · {consola.nombre}")
        if not p["disponible"]:
            self.stdout.write("  " + p["motivo"])
            return
        inicio = datetime.fromisoformat(p["puntos"][0]["t"]) - corrido
        a = timezone.make_aware(inicio)
        real = predictor.por_hora(origen, a - timedelta(minutes=1),
                                  a + timedelta(hours=predictor.HORAS))
        for var in predictor.VARS_HORA:
            e = []
            for f in p["puntos"]:
                r = real.get(datetime.fromisoformat(f["t"]) - corrido)
                if r and f[var] and r[var] is not None:
                    mas = extra if var == "temperatura" else 0
                    e.append((abs(f[var]["valor"] - r[var] - mas),
                              f[var]["min"] is not None and
                              f[var]["min"] <= r[var] + mas <= f[var]["max"]))
            if e:
                nombre, unidad = predictor.VARIABLES[var][:2]
                self.stdout.write(
                    f"  {nombre}: se equivocó {sum(x for x, _ in e) / len(e):.1f}"
                    f" {unidad} en promedio en {len(e)} horas; dentro del "
                    f"margen {100 * sum(d for _, d in e) // len(e)} %")
