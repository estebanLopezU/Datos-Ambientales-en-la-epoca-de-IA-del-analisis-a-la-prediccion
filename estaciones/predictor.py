# -*- coding: utf-8 -*-
"""
Predicciones con numeros: meses y anios de las estaciones, comparaciones entre
ellas y proximas horas de las consolas.

La IA no calcula nada de esto: solo lo explica (ver ia.py). Aqui se prueban
varios metodos sencillos contra lo que de verdad paso, usando en cada prueba
solo los datos que habia antes, y se usa el que menos se equivoco. El margen
de cada prediccion sale de esos errores.
"""
import calendar
import json
import logging
import math
import re
import urllib.request
from datetime import datetime, timedelta

from django.core.cache import cache
from django.db.models import Avg, CharField, Max, Min
from django.db.models.expressions import RawSQL
from django.utils import timezone

from . import resumen
from .calidad import es_sospechoso
from .models import Lectura, ResumenDiario
from .pronostico import LAT_MANIZALES, LON_MANIZALES, TIMEOUT_S
from .views import MESES_ES

log = logging.getLogger(__name__)

# variable: (nombre, unidad, decimales, campo del resumen)
VARIABLES = {
    "temperatura": ("Temperatura", "°C", 1, "t_avg"),
    "precipitacion": ("Lluvia", "mm", 0, "lluvia"),
    "humedad_relativa": ("Humedad", "%", 0, "h_avg"),
    "velocidad_viento": ("Viento", "m/s", 1, "v_avg"),
    "radiacion_solar": ("Radiación solar", "W/m²", 0, "r_avg"),
}
LIMITES = {"humedad_relativa": (0, 100), "temperatura": (-20, 50)}
COBERTURA = 0.8             # menos lecturas que esto: el mes no cuenta


def _media(v):
    return sum(v) / len(v)


def _percentil(v, q):
    v = sorted(v)
    pos = (len(v) - 1) * q
    a = math.floor(pos)
    return v[a] + (v[min(a + 1, len(v) - 1)] - v[a]) * (pos - a)


def _acotar(var, x):
    a, b = LIMITES.get(var, (0, math.inf))
    return min(max(x, a), b)


def _r(var, x):
    return None if x is None else round(x, max(VARIABLES[var][2], 1))


# ---------- meses y anios ----------
# Un mes es un numero: anio * 12 + mes - 1.

BANDAS_MES = ((1, 6), (7, 12), (13, 36))
MESES_PRUEBA = 120          # se prueba contra los ultimos 10 anios
ANIOS_ADELANTE = 2

METODOS_MES = {
    "todos": "promedio de ese mes en todos los años",
    "10": "promedio de ese mes en los últimos 10 años",
    "5": "promedio de ese mes en los últimos 5 años",
    "10+": "últimos 10 años, ajustado por cómo viene el último año",
    "5+": "últimos 5 años, ajustado por cómo vienen los últimos 6 meses",
}


class Serie:
    """Valores mensuales de una variable, con sus metodos de prediccion."""

    def __init__(self, valores):
        self.v = valores
        self._c, self._a = {}, {}

    def clima(self, origen, mes, anios):
        """Promedio de ese mes del anio en los anios previos al origen."""
        # Lo ultimo que se conoce de ese mes del anio.
        i = mes - 12 * max(1, math.ceil((mes - origen) / 12))
        clave = (i, anios)
        if clave not in self._c:
            x = [self.v[k] for k in range(i, min(self.v) - 1, -12)
                 if k in self.v][:anios]
            self._c[clave] = _media(x) if len(x) >= 3 else None
        return self._c[clave]

    def anomalia(self, origen, anios, meses):
        """Cuanto se aparta de lo normal el tramo que termina en el origen."""
        clave = (origen, anios, meses)
        if clave not in self._a:
            x = []
            for i in range(origen - meses + 1, origen + 1):
                c = self.clima(i - 1, i, anios) if i in self.v else None
                if c is not None:
                    x.append(self.v[i] - c)
            self._a[clave] = _media(x) if len(x) >= meses / 2 else 0.0
        return self._a[clave]

    def predecir(self, metodo, origen, mes):
        if metodo in ("todos", "10", "5"):
            return self.clima(origen, mes, 99 if metodo == "todos"
                              else int(metodo))
        anios, peso, tramo = (10, 0.7, 12) if metodo == "10+" else (5, 0.8, 6)
        c = self.clima(origen, mes, anios)
        return None if c is None else c + peso * self.anomalia(
            origen, anios, tramo)


def _banda(h, bandas):
    return next(b for b in bandas if b[0] <= h <= b[1])


def _probar_meses(serie, var):
    """
    El mejor metodo por plazo y sus errores.
    {banda: {"metodo", "error", "error_simple", "errores": {(mes, h): e}}}
    """
    if len(serie.v) < 48:
        return {}
    ultimo = max(serie.v)
    objetivos = [t for t in range(ultimo - MESES_PRUEBA + 1, ultimo + 1)
                 if t in serie.v]
    salida = {}
    for banda in BANDAS_MES:
        mejor = simple = None
        for m in METODOS_MES:
            e = {}
            for t in objetivos:
                for h in range(banda[0], banda[1] + 1):
                    p = serie.predecir(m, t - h, t)
                    if p is not None:
                        e[t, h] = _acotar(var, p) - serie.v[t]
            if len(e) < 24:
                continue
            mae = _media([abs(x) for x in e.values()])
            if m == "todos":
                simple = mae
            if mejor is None or mae < mejor["error"]:
                mejor = {"metodo": m, "error": mae, "errores": e}
        if mejor:
            salida[banda] = {**mejor, "error_simple": simple}
    return salida


def _mensuales(estacion):
    """{variable: Serie} solo con meses de datos suficientes y creibles."""
    try:
        resumen.actualizar(estacion)
    except Exception:                       # copia de solo lectura
        log.warning("resumen sin actualizar", exc_info=True)
    valores = {v: {} for v in VARIABLES}
    for g in resumen.agrupar(resumen.dias(estacion), "mes", estacion.codigo):
        a, m = map(int, g["cubo"].split("-"))
        dias = calendar.monthrange(a, m)[1]
        fechas = [datetime(a, m, d).date() for d in (1, dias)]
        for var, (*_, campo) in VARIABLES.items():
            if (g[campo] is not None
                    and g[f"con_{var}"] >= COBERTURA * dias * resumen.LECTURAS_DIA
                    and not any(es_sospechoso(estacion.codigo, var, d)
                                for d in fechas)):
                valores[var][a * 12 + m - 1] = g[campo]
    return {v: Serie(x) for v, x in valores.items()}


def _base(estacion):
    """Series y pruebas de una estacion; se guarda mientras no haya datos."""
    huella = ResumenDiario.objects.filter(estacion=estacion).aggregate(
        m=Max("hasta_id"))["m"]
    ultimo = Lectura.objects.filter(estacion=estacion).aggregate(
        m=Max("id"))["m"]
    clave = f"predictor:{estacion.codigo}:{huella}:{ultimo}"
    datos = cache.get(clave)
    if datos is None:
        series = _mensuales(estacion)
        datos = {v: (s.v, _probar_meses(s, v)) for v, s in series.items()}
        cache.set(clave, datos, 3600)
    return {v: (Serie(x), p) for v, (x, p) in datos.items()}


_ANIO = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
          "agosto", "septiembre", "octubre", "noviembre", "diciembre")


_TEMAS = {
    "temperatura": r"temp|calor|calient|c[aá]lid|fr[ií]|fresc|grado|tibi",
    "precipitacion": r"lluvi|llov|lluev|precip|mojad|\bsec[oa]s?\b|sequ[ií]a|\bmm\b",
    "humedad_relativa": r"h[uú]med",
    "velocidad_viento": r"vient|vento|r[aá]faga",
    "radiacion_solar": r"radiaci|solar|solead|nublad|\bsol\b",
}


def temas(pregunta):
    """Variables de las que habla la pregunta (vacio: no dice)."""
    return {v for v, p in _TEMAS.items() if re.search(p, pregunta, re.I)}


def historia(estacion, nombre, pregunta):
    """
    Lo medido, en texto, para el chat: un renglon por anio completo, y los
    meses (y dias, si nombra el mes) de los anios que diga la pregunta.
    """
    base = _base(estacion)
    # Solo lo que se pregunta: con menos texto la IA contesta antes.
    pedidas = temas(pregunta) or {"temperatura", "precipitacion"}
    corto = [v for v in VARIABLES if v in pedidas]

    def valor(var, x):
        return f"{VARIABLES[var][0].lower()} {_r(var, x)} {VARIABLES[var][1]}"

    lineas, anios = [f"\nMedido por año en {nombre} (solo años completos):"], set()
    for var in corto:
        anios |= {m // 12 for m in base[var][0].v}
    for a in sorted(anios):
        t = []
        for var in corto:
            v = [base[var][0].v.get(a * 12 + m) for m in range(12)]
            if None not in v:
                t.append(valor(var, _juntar_anio(var, v)))
        if t:
            lineas.append(f"{a}: " + ", ".join(t))
    texto = pregunta.lower().replace("setiembre", "septiembre")
    meses = [i for i, m in enumerate(_MESES)
             if re.search(rf"(?<!\w){m}(?!\w)", texto)][:2]
    for a in sorted({int(x) for x in _ANIO.findall(texto)} & anios)[:3]:
        lineas.append(f"\nMedido por mes en {nombre}, {a}:")
        for m in range(12):
            t = [valor(var, base[var][0].v[a * 12 + m]) for var in corto
                 if a * 12 + m in base[var][0].v]
            lineas.append(f"{MESES_ES[m]}: " + (", ".join(t) or "sin datos"))
        if any(a * 12 + m not in base["precipitacion"][0].v for m in range(12)) \
                and "precipitacion" in corto:
            lineas.append("El total de lluvia del año no se puede dar: faltan "
                          "meses.")
        for m in meses:
            filas = [f for f in resumen.dias(
                estacion, datetime(a, m + 1, 1).date(),
                datetime(a, m + 1, calendar.monthrange(a, m + 1)[1]).date())
                if (f["dia"].year, f["dia"].month) == (a, m + 1)]
            if filas:
                lineas.append(f"\nMedido por día en {nombre}, {_MESES[m]} de {a}:")
            for g in resumen.agrupar(filas, "dia", estacion.codigo):
                if g.get("t_avg") is None and g.get("lluvia") is None:
                    continue
                t = [f"{n} {_r(v, g[c])} {VARIABLES[v][1]}" for n, c, v in (
                    ("promedio", "t_avg", "temperatura"),
                    ("mínima", "t_min", "temperatura"),
                    ("máxima", "t_max", "temperatura"),
                    ("lluvia", "lluvia", "precipitacion"))
                    if v in corto and g.get(c) is not None]
                if t:
                    lineas.append(f"{int(g['cubo'][-2:])}: " + ", ".join(t))
    return "\n".join(lineas)


def anios_posibles(estacion):
    """Anios que se pueden predecir: el que esta en curso y los siguientes."""
    ultima = Lectura.objects.filter(estacion=estacion).aggregate(
        m=Max("timestamp"))["m"]
    if ultima is None:
        return []
    a = timezone.localtime(ultima).year
    return list(range(a, a + ANIOS_ADELANTE + 1))


def _un_mes(serie, prueba, var, origen, mes):
    """(prediccion, metodo, errores utiles) de un mes futuro."""
    b = prueba.get(_banda(mes - origen, BANDAS_MES))
    if not b:
        return None
    p = serie.predecir(b["metodo"], origen, mes)
    if p is None:
        return None
    # Los errores de ese mismo mes del anio y sus vecinos: abril no se
    # equivoca igual que julio.
    cerca = {k: e for k, e in b["errores"].items()
             if (k[0] - mes + 1) % 12 <= 2}
    return _acotar(var, p), b["metodo"], (
        cerca if len(cerca) >= 24 else b["errores"])


def _juntar_anio(var, valores):
    return sum(valores) if var == "precipitacion" else _media(valores)


def _error_anual(serie, prueba, var, origen, anio):
    """Errores del anio completo, visto en otros anios desde el mismo mes."""
    errores = {}
    for k in range(1, 13):
        o, a = origen - 12 * k, anio - k
        meses = range(a * 12, a * 12 + 12)
        if any(m not in serie.v for m in meses):
            continue
        p = []
        for m in meses:
            if m <= o:
                p.append(serie.v[m])
                continue
            x = _un_mes(serie, prueba, var, o, m)
            if x is None:
                break
            p.append(x[0])
        if len(p) == 12:
            errores[a] = _juntar_anio(var, p) - _juntar_anio(
                var, [serie.v[m] for m in meses])
    return errores


def predecir_anio(estacion, anio):
    """El anio mes a mes: lo medido y lo que falta, con su margen."""
    salida = {}
    for var, (serie, prueba) in _base(estacion).items():
        if not prueba:
            salida[var] = None
            continue
        origen = max(serie.v)
        meses, valores, usados = [], [], set()
        for i in range(12):
            m = anio * 12 + i
            fila = {"mes": MESES_ES[i], "real": _r(var, serie.v.get(m)),
                    "valor": None, "min": None, "max": None,
                    "anterior": _r(var, serie.v.get(m - 12)),
                    "normal": _r(var, serie.clima(m - 1, m, 10))}
            if m in serie.v:
                valores.append(serie.v[m])
            elif m > origen:
                x = _un_mes(serie, prueba, var, origen, m)
                if x:
                    p, metodo, errores = x
                    e = list(errores.values())
                    usados.add(metodo)
                    valores.append(p)
                    fila.update(
                        valor=_r(var, p),
                        min=_r(var, min(p, _acotar(
                            var, p - _percentil(e, 0.9)))),
                        max=_r(var, max(p, _acotar(
                            var, p - _percentil(e, 0.1)))))
            meses.append(fila)
        completos = {
            a: _juntar_anio(var, [serie.v[a * 12 + i] for i in range(12)])
            for a in range(min(serie.v) // 12, anio)
            if all(a * 12 + i in serie.v for i in range(12))}
        total = None
        if len(valores) == 12:
            t = _juntar_anio(var, valores)
            e = list(_error_anual(serie, prueba, var, origen, anio).values())
            margen = (1.28 * math.sqrt(_media([x * x for x in e]))
                      if len(e) >= 5 else None)
            total = {"valor": _r(var, t),
                     "min": margen and _r(var, _acotar(var, t - margen)),
                     "max": margen and _r(var, _acotar(var, t + margen)),
                     "puesto": 1 + sum(x > t for x in completos.values()),
                     "de": len(completos) + 1,
                     "anterior": _r(var, completos.get(anio - 1))}
        banda = _banda(max(1, anio * 12 + 11 - origen), BANDAS_MES)
        b = prueba.get(banda) or list(prueba.values())[-1]
        salida[var] = {
            "meses": meses, "total": total,
            "ultimo_mes": f"{MESES_ES[origen % 12]} {origen // 12}",
            "metodos": [METODOS_MES[m] for m in METODOS_MES if m in usados],
            "error": round(b["error"], 2),
            "error_simple": b["error_simple"] and round(b["error_simple"], 2)}
    return salida


def _dif_futura(var, uno, otro, oa, ob, mes):
    """Diferencia prevista uno - otro y los errores que tuvo en el pasado."""
    a = _un_mes(*uno, var, oa, mes)
    b = _un_mes(*otro, var, ob, mes)
    if not a or not b:
        return None
    ea, eb = a[2], b[2]
    e = [ea[k] - eb[k] for k in ea.keys() & eb.keys()]
    return a[0], b[0], e


def _probabilidad(dif, errores):
    """% de que la diferencia real sea mayor que cero."""
    if len(errores) < 12:
        return None
    p = 100 * sum(dif - e > 0 for e in errores) / len(errores)
    return round(min(max(p, 1), 99))


def predecir_comparacion(estacion, anio, otra=None, contra_anio=None):
    """
    El anio previsto de una estacion frente a la otra estacion o frente a un
    anio ya medido. Diferencia = la primera menos la segunda.
    """
    uno, dos = _base(estacion), _base(otra) if otra else None
    salida = {}
    for var in VARIABLES:
        serie, prueba = uno[var]
        if not prueba or (dos and not dos[var][1]):
            salida[var] = None
            continue
        oa = max(serie.v)
        ob = max(dos[var][0].v) if dos else None
        meses = []
        for i in range(12):
            m = anio * 12 + i
            a = b = None
            errores, previsto = [], False
            if dos:
                sb = dos[var][0].v
                if m in serie.v and m in sb:
                    a, b = serie.v[m], sb[m]
                elif m > oa and m > ob:
                    x = _dif_futura(var, uno[var], dos[var], oa, ob, m)
                    if x:
                        (a, b, errores), previsto = x, True
            else:
                b = serie.v.get(contra_anio * 12 + i)
                a = serie.v.get(m)
                if a is None and m > oa:
                    x = _un_mes(serie, prueba, var, oa, m)
                    if x:
                        a, errores, previsto = x[0], list(x[2].values()), True
            hay = a is not None and b is not None
            meses.append({
                "mes": MESES_ES[i], "a": _r(var, a), "b": _r(var, b),
                "previsto": previsto, "dif": _r(var, a - b) if hay else None,
                "prob": _probabilidad(a - b, errores)
                if hay and previsto else None})
        con = [x for x in meses if x["dif"] is not None]
        total = None
        if con:
            ta, tb = (_juntar_anio(var, [x[k] for x in con]) for k in "ab")
            total = {"a": _r(var, ta), "b": _r(var, tb),
                     "dif": _r(var, ta - tb), "meses": len(con)}
        salida[var] = {"meses": meses, "total": total}
    return salida


# ---------- consolas: proximas horas ----------

HORAS = 72
BANDAS_HORA = ((1, 6), (7, 24), (25, HORAS))
VENTANA_DIAS = 14           # historia de la consola que se usa
PRUEBA_DIAS = 7
DIAS_CONFIABLES = 5         # con menos, la correccion es muy incierta
FRESCA = timedelta(hours=3)
LLUVIA_MM = 0.2
INERCIA_H = 6
VARS_HORA = {               # variable: nombre en Open-Meteo
    "temperatura": "temperature_2m", "humedad_relativa": "relative_humidity_2m",
    "velocidad_viento": "wind_speed_10m",
    "radiacion_solar": "shortwave_radiation",
}
METODOS_HORA = {
    "perfil": "lo que esta consola suele marcar a esa hora",
    "perfil+": "lo que suele marcar a esa hora, ajustado con la última lectura",
    "om": "Open-Meteo corregido con lo que mide esta consola",
    "om+": "Open-Meteo corregido, ajustado con la última lectura",
}
URL_PASADOS = "https://previous-runs-api.open-meteo.com/v1/forecast"
URL_PRONOSTICO = "https://api.open-meteo.com/v1/forecast"


def _pedir(url, **q):
    consulta = "&".join(f"{k}={v}" for k, v in q.items())
    req = urllib.request.Request(
        f"{url}?{consulta}&timezone=America%2FBogota&wind_speed_unit=ms",
        headers={"User-Agent": "est-campus-unal/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.load(r)["hourly"]


def open_meteo(lat, lon, desde):
    """
    {hora: {variable: valor, variable_1: ..., variable_3: ...}}, o None.

    Los sufijos son lo que se pronosticaba 1 y 3 dias antes: con eso se mide
    cuanto se equivoca de verdad, no cuanto se parece a lo que ya paso.
    """
    # Dos decimales (~1 km): no hace falta decir donde esta el aparato.
    lat = round(LAT_MANIZALES if lat is None else lat, 2)
    lon = round(LON_MANIZALES if lon is None else lon, 2)
    hoy = timezone.localdate()
    atras = min(max((hoy - desde.date()).days, 1), 92)
    clave = f"predictor:om:{lat}:{lon}:{atras}"
    datos = cache.get(clave)
    if datos is not None:
        return datos or None
    try:
        nombres = [n + s for n in VARS_HORA.values()
                   for s in ("", "_previous_day1", "_previous_day3")]
        h = _pedir(URL_PASADOS, latitude=lat, longitude=lon, past_days=atras,
                   forecast_days=5, hourly=",".join(nombres))
        futuro = _pedir(
            URL_PRONOSTICO, latitude=lat, longitude=lon, forecast_days=5,
            hourly="precipitation_probability,precipitation,"
                   "wind_gusts_10m,uv_index")
    except Exception as exc:
        log.warning("Open-Meteo no respondio: %s", exc)
        cache.set(clave, {}, 120)
        return None
    datos = {}
    for i, t in enumerate(h["time"]):
        datos[datetime.fromisoformat(t)] = {
            v + c: h[n + s][i] for v, n in VARS_HORA.items()
            for c, s in (("", ""), ("_1", "_previous_day1"),
                         ("_3", "_previous_day3"))}
    for i, t in enumerate(futuro["time"]):
        datos.setdefault(datetime.fromisoformat(t), {}).update(
            prob=futuro["precipitation_probability"][i],
            mm=futuro["precipitation"][i],
            racha=futuro["wind_gusts_10m"][i], uv=futuro["uv_index"][i])
    cache.set(clave, datos, 1800)
    return datos


def por_hora(estacion_id, desde, hasta):
    """{hora local sin zona: promedios de la hora}. La lluvia, en mm."""
    zona = timezone.localtime(hasta).utcoffset()
    sql = ("strftime('%%Y-%%m-%%d %%H', timestamp, "
           f"'{int(zona.total_seconds() // 3600):+d} hours')")
    filas = (Lectura.objects.filter(
        estacion_id=estacion_id, timestamp__gt=desde, timestamp__lte=hasta)
        .annotate(cubo=RawSQL(sql, [], output_field=CharField()))
        .values("cubo").order_by("cubo")
        .annotate(**{v + "_m": Avg(v) for v in VARS_HORA},
                  presion=Avg("presion_barometrica"),
                  presion_abs=Avg("presion_absoluta"),
                  racha=Max("racha_viento"),
                  mm_max=Max("lluvia_dia"), mm_min=Min("lluvia_dia")))
    salida, previa = {}, None
    for f in filas:
        t = datetime.strptime(f.pop("cubo"), "%Y-%m-%d %H")
        a, b = f.pop("mm_min"), f.pop("mm_max")
        mm = None
        if b is not None:
            # lluvia_dia es un acumulado que vuelve a cero a medianoche.
            if previa and previa[0].date() == t.date():
                mm = max(b - previa[1], 0)
            elif previa and t - previa[0] == timedelta(hours=1):
                mm = b
            else:
                mm = b - a
            previa = (t, b)
        salida[t] = {v: f[v + "_m"] for v in VARS_HORA} | {
            "presion": f["presion"] if f["presion"] is not None
            else f["presion_abs"], "racha": f["racha"], "mm": mm}
    return salida


class Hora:
    """Metodos de prediccion por hora para una variable de una consola."""

    def __init__(self, var, medido, om):
        self.var = var
        self.y = {t: f[var] for t, f in medido.items() if f[var] is not None}
        self.om = om or {}
        self._p, self._s = {}, {}

    def perfil(self, origen, hora):
        """Promedio a esa hora del dia en las dos semanas previas."""
        clave = (origen, hora)
        if clave not in self._p:
            t = origen.replace(hour=hora)
            if t > origen:
                t -= timedelta(days=1)
            x = [self.y[k] for i in range(VENTANA_DIAS)
                 if (k := t - timedelta(days=i)) in self.y]
            self._p[clave] = _media(x) if len(x) >= 3 else None
        return self._p[clave]

    def _om(self, t, sufijo):
        return self.om.get(t, {}).get(self.var + sufijo)

    def sesgo(self, origen, hora):
        """Cuanto marca la consola por encima de Open-Meteo a esa hora."""
        clave = (origen, hora)
        if clave not in self._s:
            todas, cerca, horas = [], [], set()
            for i in range(VENTANA_DIAS * 24):
                t = origen - timedelta(hours=i)
                o = self._om(t, "_1") if t in self.y else None
                if o is None:
                    continue
                d = self.y[t] - o
                todas.append(d)
                horas.add(t.hour)
                if min((t.hour - hora) % 24, (hora - t.hour) % 24) <= 1:
                    cerca.append(d)
            # Con pocos dias, una correccion por hora copiaria el ruido; y lo
            # medido solo de dia no dice cuanto corregir de noche.
            if len(cerca) >= 9 or (len(horas) < 12 and len(cerca) >= 3):
                s = _media(cerca)
            elif len(horas) >= 12 and self.var != "radiacion_solar":
                s = _media(todas)
            else:
                s = 0.0
            self._s[clave] = s
        return self._s[clave]

    def predecir(self, metodo, origen, t, en_vivo=False):
        h = (t - origen).total_seconds() / 3600
        if metodo.startswith("perfil"):
            p = self.perfil(origen, t.hour)
            ahora = self.perfil(origen, origen.hour)
        else:
            # En las pruebas, solo lo que se sabia de verdad con ese plazo.
            o = self._om(t, "" if en_vivo else "_1" if h <= 24 else "_3")
            if o is None:
                return None
            p = o + self.sesgo(origen, t.hour)
            ahora = self._om(origen, "_1")
            if ahora is not None:
                ahora += self.sesgo(origen, origen.hour)
            if self.var == "radiacion_solar" and o < 1:
                p = 0.0
        if p is None:
            return None
        if metodo.endswith("+"):
            if self.var == "radiacion_solar" or ahora is None \
                    or origen not in self.y:
                return None
            p += (self.y[origen] - ahora) * math.exp(-h / INERCIA_H)
        return _acotar(self.var, p)

    def probar(self, ultima):
        """El mejor metodo por plazo y sus errores en la ultima semana."""
        errores = {(b, m): [] for b in BANDAS_HORA for m in METODOS_HORA}
        for i in range(3, PRUEBA_DIAS * 24, 3):
            o = ultima - timedelta(hours=i)
            for h in (1, 2, 3, 4, 6, 9, 12, 16, 20, 24, 30, 36, 48, 60, 72):
                t = o + timedelta(hours=h)
                if t > ultima or t not in self.y:
                    continue
                for m in METODOS_HORA:
                    p = self.predecir(m, o, t)
                    if p is not None:
                        errores[_banda(h, BANDAS_HORA), m].append(p - self.y[t])
        salida = {}
        for b in BANDAS_HORA:
            c = {m: errores[b, m] for m in METODOS_HORA
                 if len(errores[b, m]) >= 12}
            if c:
                m = min(c, key=lambda k: _media([abs(x) for x in c[k]]))
                salida[b] = (m, c[m])
        return salida


def _lluvia_bloques(medido, om, desde):
    """Probabilidad de lluvia cada 6 horas."""
    bloques = []
    for i in range(0, HORAS, 6):
        horas = [desde + timedelta(hours=i + k) for k in range(1, 7)]
        prob = [om[t]["prob"] for t in horas
                if om and om.get(t, {}).get("prob") is not None]
        mm = [om[t]["mm"] for t in horas
              if om and om.get(t, {}).get("mm") is not None]
        origen = "Open-Meteo"
        if len(prob) == 6:
            p, total = max(prob), sum(mm)
        else:
            # Sin Open-Meteo: en cuantos dias llovio en esas mismas horas.
            origen, dias = "historia de la consola", []
            for d in range(1, VENTANA_DIAS + 1):
                x = [medido[t - timedelta(days=d)]["mm"] for t in horas
                     if (t - timedelta(days=d)) in medido]
                x = [v for v in x if v is not None]
                if len(x) >= 5:
                    dias.append(sum(x) >= LLUVIA_MM)
            p = 100 * sum(dias) / len(dias) if len(dias) >= 7 else None
            total = None
        bloques.append({
            "desde": horas[0].isoformat(),
            "hasta": (horas[-1] + timedelta(hours=1)).isoformat(),
            "prob": None if p is None else round(p),
            "mm": None if total is None else round(total, 1),
            "origen": origen if p is not None else None})
    return bloques


def _cuando(t, desde):
    dias = (t.date() - desde.date()).days
    dia = {0: "hoy", 1: "mañana", 2: "pasado mañana"}.get(
        dias, f"el {t.day} {MESES_ES[t.month - 1]}")
    return f"{dia} a las {t:%H}:00"


def _alertas(puntos, bloques, om, medido, ultima, desde, confiable):
    """Lo que conviene vigilar, con reglas fijas (no lo decide la IA)."""
    a = []

    def pico(var, peor=max):
        v = [(x[var]["valor"], x["t"]) for x in puntos if x[var]]
        return peor(v) if v else (None, None)

    v, t = pico("temperatura")
    if confiable and v is not None and v >= 28:
        a.append(("Calor", f"hasta {v:.0f} °C {_cuando(t, desde)}"))
    v, t = pico("temperatura", min)
    if confiable and v is not None and v <= 10:
        a.append(("Frío", f"hasta {v:.0f} °C {_cuando(t, desde)}"))
    alto = max((b for b in bloques if b["prob"] is not None),
               key=lambda b: b["prob"], default=None)
    if alto and alto["prob"] >= 60:
        t = datetime.fromisoformat(alto["desde"])
        a.append(("Lluvia probable", f"{alto['prob']} % en las 6 horas "
                  f"desde {_cuando(t, desde)}"))
    futuro = [(om[p["t"]], p["t"]) for p in puntos
              if om and "racha" in om.get(p["t"], {})]
    r = max(((f["racha"], t) for f, t in futuro if f["racha"] is not None),
            default=None)
    if r and r[0] >= 14:
        a.append(("Rachas fuertes", f"hasta {r[0] * 3.6:.0f} km/h "
                  f"{_cuando(r[1], desde)}"))
    u = max(((f["uv"], t) for f, t in futuro if f["uv"] is not None),
            default=None)
    if u and u[0] >= 8:
        a.append(("Radiación UV alta", f"índice {u[0]:.0f} "
                  f"{_cuando(u[1], desde)}"))
    x, y = (medido.get(ultima - timedelta(hours=k), {}).get("presion")
            for k in (0, 3))
    if ultima >= desde - FRESCA and x is not None and y is not None \
            and x - y <= -3:
        a.append(("La presión está bajando rápido",
                  f"{y - x:.0f} hPa menos en 3 horas: puede cambiar el "
                  "tiempo"))
    return [{"titulo": t, "detalle": d} for t, d in a]


def predecir_consola(estacion_id, lat=None, lon=None, ahora=None,
                     usar_om=True):
    """Las proximas 72 horas de una consola, con el error medido."""
    ahora = ahora or timezone.now()
    ultima = (Lectura.objects.filter(
        estacion_id=estacion_id, timestamp__lte=ahora)
        .aggregate(m=Max("timestamp"))["m"])
    vacio = {"disponible": False, "motivo": "Todavía no ha enviado datos.",
             "ultima": None, "puntos": [], "medido": [], "lluvia": [],
             "dias": [], "alertas": [], "variables": {}}
    if ultima is None:
        return vacio
    desde = ultima - timedelta(days=VENTANA_DIAS + PRUEBA_DIAS)
    medido = por_hora(estacion_id, desde, ultima)
    fin = max(medido)
    en_vivo = timezone.now() - ahora < timedelta(hours=1)
    fresca = ahora - ultima <= FRESCA
    om = open_meteo(lat, lon, min(medido)) if usar_om else None
    vacio["ultima"] = timezone.localtime(ultima).isoformat()
    if not fresca and not om:
        return {**vacio, "motivo": (
            "Lleva horas sin enviar datos y no hay conexión con Open-Meteo: "
            "no hay de dónde predecir.")}
    # Con la consola apagada se parte de ahora, no de su ultima lectura.
    inicio = fin if fresca else timezone.localtime(ahora).replace(
        minute=0, second=0, microsecond=0, tzinfo=None)
    puntos = [{"t": inicio + timedelta(hours=h)} for h in range(1, HORAS + 1)]
    variables = {}
    for var in VARS_HORA:
        m = Hora(var, medido, om)
        if not m.y:
            for p in puntos:
                p[var] = None
            continue
        pruebas = m.probar(fin)
        usados, error = [], {}
        for h, p in enumerate(puntos, 1):
            banda = _banda(h, BANDAS_HORA)
            metodo, e = pruebas.get(banda, (None, []))
            if not fresca or metodo is None:
                # Sin lecturas recientes solo vale corregir a Open-Meteo.
                metodo = "om" if om else "perfil"
                e = e if pruebas.get(banda, ("",))[0].startswith("om") else []
            # El origen de la correccion es siempre la ultima lectura real.
            v = m.predecir(metodo, fin, p["t"], en_vivo)
            if v is None:
                p[var] = None
                continue
            p[var] = {"valor": round(v, 1), "min": None, "max": None}
            if e:
                p[var].update(
                    min=round(min(v, _acotar(var, v - _percentil(e, 0.95))), 1),
                    max=round(max(v, _acotar(var, v - _percentil(e, 0.05))), 1))
                error[f"{banda[0]}-{banda[1]} h"] = round(
                    _media([abs(x) for x in e]), 1)
            if METODOS_HORA[metodo] not in usados:
                usados.append(METODOS_HORA[metodo])
        variables[var] = {"metodos": usados, "error": error}
    if not any(p[v] for p in puntos for v in VARS_HORA):
        return {**vacio, "motivo": (
            "Tiene muy pocos datos: hacen falta al menos 3 días, o conexión "
            "con Open-Meteo.")}
    bloques = _lluvia_bloques(medido, om, inicio)
    dias = {}
    for p in puntos:
        d = dias.setdefault(p["t"].date(), [])
        if p["temperatura"]:
            d.append(p["temperatura"]["valor"])
    por_dia = []
    for d, v in dias.items():
        prob = [b["prob"] for b in bloques if b["prob"] is not None
                and datetime.fromisoformat(b["desde"]).date() == d]
        if len(v) >= 6:
            por_dia.append({"dia": d.isoformat(), "min": min(v), "max": max(v),
                            "horas": len(v),
                            "prob": max(prob) if prob else None})
    dias_datos = len({t.date() for t in medido})
    alertas = _alertas(puntos, bloques, om if en_vivo else None, medido, fin,
                       inicio, dias_datos >= DIAS_CONFIABLES)
    return {
        "disponible": True, "motivo": None, "fresca": fresca,
        "ultima": vacio["ultima"], "dias_datos": dias_datos,
        "poca_historia": dias_datos < DIAS_CONFIABLES,
        "open_meteo": bool(om), "variables": variables,
        "medido": [{"t": t.isoformat(), **{
            v: None if f[v] is None else round(f[v], 1)
            for v in (*VARS_HORA, "mm")}}
            for t, f in medido.items() if t > fin - timedelta(hours=48)],
        "puntos": [{**p, "t": p["t"].isoformat()} for p in puntos],
        "lluvia": bloques, "dias": por_dia, "alertas": alertas}


def comparar_consolas(a, b, pa, pb):
    """
    Dos consolas (id de estacion) y sus predicciones: cuanto difieren en las
    horas que midieron a la vez y cuanto se espera que difieran.
    """
    ultimas = [Lectura.objects.filter(estacion_id=x).aggregate(
        m=Max("timestamp"))["m"] for x in (a, b)]
    if None in ultimas:
        return None
    fin = min(ultimas)
    desde = fin - timedelta(days=PRUEBA_DIAS)
    ma, mb = por_hora(a, desde, fin), por_hora(b, desde, fin)
    salida = {"horas_comunes": 0, "variables": {}, "aviso": None}
    for var in VARS_HORA:
        pares = [(ma[t][var], mb[t][var]) for t in ma.keys() & mb.keys()
                 if ma[t][var] is not None and mb[t][var] is not None]
        difs = [x - y for x, y in pares]
        futuro = [x[var]["valor"] - y[var]["valor"]
                  for x, y in zip(pa["puntos"], pb["puntos"])
                  if x["t"] == y["t"] and x[var] and y[var]]
        salida["horas_comunes"] = max(salida["horas_comunes"], len(pares))
        fila = {"dif": None, "parecido": None,
                "dif_prevista": round(_media(futuro), 1) if futuro else None}
        if len(pares) >= 12:
            mx, my = (_media([p[i] for p in pares]) for i in (0, 1))
            sx, sy = (math.sqrt(_media([(p[i] - m) ** 2 for p in pares]))
                      for i, m in ((0, mx), (1, my)))
            if sx > 0 and sy > 0:
                fila["parecido"] = round(_media(
                    [(x - mx) * (y - my) for x, y in pares]) / (sx * sy), 2)
            fila["dif"] = round(_media(difs), 1)
            desvio = math.sqrt(_media([(d - _media(difs)) ** 2 for d in difs]))
            # Suben y bajan juntas pero una siempre marca mas: suele ser el
            # sitio o la calibracion, no el tiempo.
            if (var == "temperatura" and abs(fila["dif"]) >= 2
                    and (fila["parecido"] or 0) >= 0.9
                    and desvio < abs(fila["dif"]) / 2):
                grados = f"{abs(fila['dif']):.1f}".replace(".", ",")
                salida["aviso"] = (
                    "Las dos suben y bajan juntas, pero una marca siempre "
                    f"unos {grados} °C más. Los datos no dicen cuál falla: "
                    "conviene revisar dónde están puestas y su calibración.")
        salida["variables"][var] = fila
    return salida
