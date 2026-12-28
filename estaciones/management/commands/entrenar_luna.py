# -*- coding: utf-8 -*-
"""
Entrena y evalua el modelo de prediccion de LUNA (ver estaciones/ml/luna.py).

Aprende con los datos de ANIO_INICIO a ANIO_CORTE y mide el error con los posteriores,
que no vio. Publica dos errores:
  - "mismo lugar": el modelo final sobre las estaciones con que aprendio.
  - "lugar nuevo": aprende en una estacion y se prueba en la otra. Es el que
    vale para LUNA, que esta en un sitio donde el modelo nunca estuvo.
"""
import json
import time
from datetime import date

from django.core.management.base import BaseCommand
from django.db import connection
from django.utils import timezone

from estaciones.calidad import es_sospechoso
from estaciones.ml.luna import (
    HORIZONTES, LLUVIA_MIN_MM, N_RASGOS, RUTA_MODELO, VARIABLES, estimar,
    modelo, rasgos,
)
from estaciones.models import Lectura

ESTACIONES = (24, 29)
# No se aprende de antes de 2016: el calentamiento medio entre las 6 y las 12
# cae de golpe en La Nubia (2007, de ~9 a ~6 C) y en Palogrande (2014-2015, de
# ~8 a ~5 C), seguramente por un cambio de sensor o de su proteccion. El anio
# se eligio validando con 2021-2022, sin mirar los anios de prueba.
ANIO_INICIO = 2016
ANIO_CORTE = 2022
LECTURAS_POR_HORA_MIN = 6       # de 12; con menos la hora no cuenta
# Los rangos se calibran con el primer tramo de prueba y su acierto se
# comprueba con el segundo.
ANIO_CALIBRAR = 2024


def horas(estacion):
    """{hora local: (temp, hum, rad, lluvia)} solo con horas completas."""
    tabla = Lectura._meta.db_table
    with connection.cursor() as c:
        c.execute(f"""
            SELECT CAST(strftime('%%s', substr(timestamp,1,13)||':00:00')
                        AS INTEGER) / 3600 - 5,
                   COUNT(temperatura), AVG(temperatura),
                   AVG(humedad_relativa), AVG(radiacion_solar),
                   SUM(precipitacion)
            FROM {tabla} WHERE estacion_id = %s GROUP BY 1""", [estacion])
        filas = c.fetchall()
    salida = {}
    for h, n, *v in filas:
        if n < LECTURAS_POR_HORA_MIN or None in v:
            continue
        dia = date.fromordinal(719163 + h // 24)
        if es_sospechoso(estacion, "precipitacion", dia):
            continue
        salida[h] = (dia.year, dia.timetuple().tm_yday - 1, *v)
    return salida


def ejemplos(serie):
    """(anio, hora del dia, rasgos, valores actuales, objetivos)."""
    for h, (anio, dia, t, r, s, p) in serie.items():
        futuro = [serie.get(h + k) for k in HORIZONTES]
        if None in futuro:
            continue
        objetivos, suma = [], 0.0
        for f in futuro:
            suma += f[5]
            objetivos += [f[2] - t, f[3] - r,
                          1.0 if suma >= LLUVIA_MIN_MM else 0.0]
        yield anio, h % 24, rasgos(t, r, s, p > 0, dia), t, r, objetivos


def acumular(datos):
    """Sumas X'X y X'y por hora del dia (se pueden sumar entre estaciones)."""
    n_obj = len(HORIZONTES) * len(VARIABLES)
    xx = [[[0.0] * N_RASGOS for _ in range(N_RASGOS)] for _ in range(24)]
    xy = [[[0.0] * n_obj for _ in range(N_RASGOS)] for _ in range(24)]
    for _a, hora, x, _t, _r, obj in datos:
        for i, xi in enumerate(x):
            if xi:
                fila = xx[hora][i]
                for j, xj in enumerate(x):
                    fila[j] += xi * xj
                fila = xy[hora][i]
                for j, o in enumerate(obj):
                    fila[j] += xi * o
    return xx, xy


def sumar(a, b):
    if isinstance(a, list):
        return [sumar(x, y) for x, y in zip(a, b)]
    return a + b


def resolver(a, b):
    """Gauss-Jordan con pivote; b tiene una columna por objetivo."""
    n = len(a)
    # El minimo en la diagonal evita dividir por cero cuando una entrada no
    # varia (de noche la radiacion siempre es 0).
    m = [[v + (1e-6 if i == j else 0.0) for j, v in enumerate(a[i])] + b[i][:]
         for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda q: abs(m[q][i]))
        m[i], m[p] = m[p], m[i]
        piv = m[i][i]
        m[i] = [v / piv for v in m[i]]
        for q in range(n):
            if q != i and m[q][i]:
                f = m[q][i]
                m[q] = [v - f * w for v, w in zip(m[q], m[i])]
    return [fila[n:] for fila in m]


def ajustar(xx, xy):
    """coef[variable][horizonte][hora del dia] = lista de N_RASGOS."""
    por_hora = [resolver(xx[h], xy[h]) for h in range(24)]
    coef = {}
    for iv, var in enumerate(VARIABLES):
        coef[var] = {
            str(k): [[round(por_hora[h][i][ik * len(VARIABLES) + iv], 5)
                      for i in range(N_RASGOS)] for h in range(24)]
            for ik, k in enumerate(HORIZONTES)}
    return coef


def percentil(orden, q):
    pos = q * (len(orden) - 1)
    i = int(pos)
    j = min(i + 1, len(orden) - 1)
    return orden[i] + (pos - i) * (orden[j] - orden[i])


def residuos(coef, datos):
    """Por variable y horizonte: [(anio, hora, estimado, real)]."""
    res = {(v, k): [] for v in VARIABLES for k in HORIZONTES}
    for anio, hora, x, _t, _r, obj in datos:
        i = 0
        for k in HORIZONTES:
            for var in VARIABLES:
                res[var, k].append(
                    (anio, hora, estimar(coef, hora, x, var, k), obj[i]))
                i += 1
    return res


def error_medio(res):
    """Error absoluto del modelo y de repetir el ultimo valor."""
    salida = {}
    for var in ("temperatura", "humedad_relativa"):
        salida[var] = {}
        for k in HORIZONTES:
            f = res[var, k]
            salida[var][str(k)] = {
                "modelo": round(sum(abs(e - r) for *_, e, r in f) / len(f), 2),
                "repetir": round(sum(abs(r) for *_, r in f) / len(f), 2)}
    return salida


class Command(BaseCommand):
    help = "Entrena y evalua la prediccion de LUNA con La Nubia y Palogrande"

    def handle(self, *args, **opciones):
        inicio = time.time()
        entreno, prueba, sumas = {}, {}, {}
        for e in ESTACIONES:
            todos = list(ejemplos(horas(e)))
            entreno[e] = [d for d in todos if ANIO_INICIO <= d[0] <= ANIO_CORTE]
            prueba[e] = [d for d in todos if d[0] > ANIO_CORTE]
            if not entreno[e] or not prueba[e]:
                self.stderr.write(f"Sin datos suficientes de la estacion {e}")
                return
            sumas[e] = acumular(entreno[e])
            self.stdout.write(f"{e}: {len(entreno[e]):,} horas para aprender, "
                              f"{len(prueba[e]):,} para evaluar")
        a, b = ESTACIONES
        coef = ajustar(sumar(sumas[a][0], sumas[b][0]),
                       sumar(sumas[a][1], sumas[b][1]))
        mismo = residuos(coef, prueba[a] + prueba[b])
        en_b = residuos(ajustar(*sumas[a]), prueba[b])
        en_a = residuos(ajustar(*sumas[b]), prueba[a])
        nuevo = {c: en_a[c] + en_b[c] for c in en_a}

        rango, cobertura = {}, {}
        for var in ("temperatura", "humedad_relativa"):
            rango[var], cobertura[var] = {}, {}
            for k in HORIZONTES:
                horas_q = [[] for _ in range(24)]
                for anio, h, est, real in nuevo[var, k]:
                    if anio <= ANIO_CALIBRAR:
                        horas_q[h].append(real - est)
                lim = [(round(percentil(q, .1), 2), round(percentil(q, .9), 2))
                       for q in map(sorted, horas_q)]
                rango[var][str(k)] = lim
                resto = [lim[h][0] <= real - est <= lim[h][1]
                         for anio, h, est, real in nuevo[var, k]
                         if anio > ANIO_CALIBRAR]
                cobertura[var][str(k)] = round(100 * sum(resto) / len(resto))

        # De las veces que dijo "x % de lluvia", cuantas llovio de verdad.
        lluvia = {}
        for k in HORIZONTES:
            tramos = []
            for lo, hi in ((0, .2), (.2, .4), (.4, .6), (.6, 1.01)):
                f = [r for _, _, e, r in nuevo["lluvia", k]
                     if lo <= min(max(e, 0), 1) < hi]
                if f:
                    tramos.append({"desde": round(lo * 100),
                                   "hasta": min(round(hi * 100), 100),
                                   "casos": len(f),
                                   "llovio_pct": round(100 * sum(f) / len(f))})
            lluvia[str(k)] = tramos

        salida = {
            "entrenamiento": {
                "estaciones": list(ESTACIONES), "desde": ANIO_INICIO, "hasta": ANIO_CORTE,
                "horas": sum(len(v) for v in entreno.values()),
                "horas_prueba": sum(len(v) for v in prueba.values()),
                "fecha": timezone.localdate().isoformat()},
            "calidad": {"mismo_lugar": error_medio(mismo),
                        "lugar_nuevo": error_medio(nuevo),
                        "cobertura_rango_pct": cobertura,
                        "lluvia": lluvia},
            "coef": coef, "rango": rango}
        RUTA_MODELO.write_text(json.dumps(salida), encoding="utf-8")
        modelo.cache_clear()
        self.stdout.write(json.dumps(salida["calidad"], indent=1))
        self.stdout.write(f"Listo en {time.time() - inicio:.0f} s")
