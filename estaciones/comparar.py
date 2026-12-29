# -*- coding: utf-8 -*-
"""
Comparar periodos cualesquiera (momento, dia, semana, mes, anio o rango) y
buscar en toda la historia los mas parecidos a uno.

Todo sale de ResumenHora, menos "momento", que usa las lecturas originales.
Nada se rellena: si a un periodo le faltan datos se dice cuantos.
"""
import math
import re
from datetime import date, datetime, timedelta

from django.core.cache import cache
from django.db import OperationalError
from django.db.models import Count, Max, Min, Q, Sum
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import resumen
from .calidad import PERIODOS_SOSPECHOSOS, es_sospechoso
from .estaticos import version_estaticos
from .models import Estacion, Lectura, ResumenHora
from .views import ESTACIONES_PRINCIPALES, MESES_ES

UNIDADES = ("momento", "dia", "semana", "mes", "anio", "rango")
MAX_PERIODOS = 6
MAX_DIAS_RANGO = 366
MINUTOS_MOMENTO = 30            # antes y despues del momento pedido
COBERTURA_MINIMA = 80           # % de horas con dato para ser comparable
VARIABLES = resumen.VARIABLES
TTL_S = 600

_SUMAS = {f"{p}_{c}": Sum(f"{p}_{c}") for p in VARIABLES for c in ("sum", "n")}
_HORAS = {f"{p}_h": Count("id", filter=Q(**{f"{p}_n__gt": 0}))
          for p in VARIABLES}
_MINIMOS = ("t_min", "h_min", "p_min")
_MAXIMOS = ("t_max", "h_max", "p_max", "v_max", "r_max")
# _HORAS va primero: lee {p}_n antes de que _SUMAS reuse ese nombre.
_CALCULOS = {**_HORAS, **_SUMAS, **{c: Min(c) for c in _MINIMOS},
             **{c: Max(c) for c in _MAXIMOS}}

# Lo que se mira para decir si dos periodos se parecen. La presion no entra:
# depende de la altura y la calibracion de cada estacion, no del tiempo.
RASGOS = {
    "t_avg": ("t", "Temperatura promedio", "°C", 1),
    "t_min": ("t", "Temperatura mínima", "°C", 1),
    "t_max": ("t", "Temperatura máxima", "°C", 1),
    "h_avg": ("h", "Humedad", "%", 0),
    "v_avg": ("v", "Viento", "m/s", 1),
    "r_avg": ("r", "Radiación solar", "W/m²", 0),
    "lluvia": ("l", "Lluvia", "mm", 1),
}
# Diferencia medida en desviaciones tipicas entre periodos de ese tipo.
CASI_IGUAL = 0.5
DISTINTO = 1.5


class Invalido(ValueError):
    """Parametro mal escrito; el texto se le muestra a la persona."""


# ---------- periodos ----------

def _fecha(texto):
    try:
        f = date.fromisoformat(texto)
    except ValueError:
        raise Invalido(f"Fecha no válida: {texto}") from None
    if not 1990 <= f.year <= 2100:
        raise Invalido(f"Año fuera de rango: {f.year}")
    return f


def _corta(f, anio=True):
    return f"{f.day} {MESES_ES[f.month - 1]}" + (f" {f.year}" if anio else "")


def _periodo(unidad, texto):
    """(clave normalizada, primer dia, ultimo dia, etiqueta)."""
    if unidad == "momento":
        try:
            m = datetime.strptime(texto, "%Y-%m-%dT%H:%M")
        except ValueError:
            raise Invalido(f"Momento no válido: {texto}") from None
        f = _fecha(m.date().isoformat())
        return texto, f, f, f"{_corta(f)}, {m:%H:%M}"
    if unidad == "dia":
        f = _fecha(texto)
        return texto, f, f, _corta(f)
    if unidad == "semana":
        f = _fecha(texto)
        a = f - timedelta(days=f.weekday())
        b = a + timedelta(days=6)
        return a.isoformat(), a, b, f"{_corta(a, a.year != b.year)} a {_corta(b)}"
    if unidad == "mes":
        if not re.fullmatch(r"\d{4}-\d{2}", texto):
            raise Invalido(f"Mes no válido: {texto}")
        a = _fecha(texto + "-01")
        b = (a + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        return texto, a, b, f"{MESES_ES[a.month - 1]} {a.year}"
    if unidad == "anio":
        if not re.fullmatch(r"\d{4}", texto):
            raise Invalido(f"Año no válido: {texto}")
        a = _fecha(texto + "-01-01")
        return texto, a, a.replace(month=12, day=31), texto
    a, _, b = texto.partition("~")
    a, b = _fecha(a), _fecha(b)
    if b < a:
        raise Invalido("La fecha final va antes que la inicial.")
    if (b - a).days >= MAX_DIAS_RANGO:
        raise Invalido("El rango puede tener hasta un año.")
    return texto, a, b, f"{_corta(a, a.year != b.year)} a {_corta(b)}"


def _horas_pedidas(texto):
    """"6-18" -> [6..17]. "22-6" cruza la medianoche. Vacio: todo el dia."""
    if not texto or texto == "0-24":
        return None
    m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", texto)
    a, b = (int(x) for x in m.groups()) if m else (-1, -1)
    if not (0 <= a <= 23 and 1 <= b <= 24 and a != b):
        raise Invalido("Horario no válido.")
    return list(range(a, b)) if a < b else [*range(b), *range(a, 24)]


def pedido(request):
    unidad = request.GET.get("unidad", "dia")
    if unidad not in UNIDADES:
        raise Invalido("Tipo de periodo no válido.")
    horas = (None if unidad == "momento"
             else _horas_pedidas(request.GET.get("horas", "")))
    nombres = {str(e.codigo): e for e in Estacion.objects.filter(
        codigo__in=ESTACIONES_PRINCIPALES)}
    periodos, vistos = [], set()
    for p in request.GET.getlist("p"):
        codigo, _, texto = p.partition(":")
        if codigo not in nombres:
            raise Invalido("Estación no válida.")
        clave, desde, hasta, etiqueta = _periodo(unidad, texto)
        if (codigo, clave) in vistos:
            continue
        vistos.add((codigo, clave))
        periodos.append({"estacion": nombres[codigo], "clave": clave,
                         "desde": desde, "hasta": hasta,
                         "etiqueta": etiqueta})
    if not periodos:
        raise Invalido("Elige al menos un periodo.")
    if len(periodos) > MAX_PERIODOS:
        raise Invalido(f"Se comparan hasta {MAX_PERIODOS} periodos.")
    return unidad, horas, periodos


# ---------- calculos ----------

def _filas(estacion, horas, desde=None, hasta=None, por_hora=False):
    """Un diccionario por dia (o por dia y hora), en orden."""
    qs = ResumenHora.objects.filter(estacion_id=estacion)
    if desde:
        qs = qs.filter(dia__gte=desde, dia__lte=hasta)
    if horas:
        qs = qs.filter(hora__in=horas)
    grupo = ("dia", "hora") if por_hora else ("dia",)
    filas = list(qs.values(*grupo).annotate(**_CALCULOS).order_by(*grupo))
    for f in filas:
        if es_sospechoso(estacion, "precipitacion", f["dia"]):
            f.update(l_sum=None, l_n=0, l_h=0)
    return filas


def _unir(filas):
    """Suma varias filas en una."""
    g = {}
    for c in (*_SUMAS, *_HORAS):
        v = [f[c] for f in filas if f[c] is not None]
        g[c] = sum(v) if v else None if c.endswith("_sum") else 0
    for campos, funcion in ((_MINIMOS, min), (_MAXIMOS, max)):
        for c in campos:
            v = [f[c] for f in filas if f[c] is not None]
            g[c] = funcion(v) if v else None
    return g


def _valores(g):
    """Promedios y totales de una fila sumada."""
    s = {f"{p}_avg": g[f"{p}_sum"] / g[f"{p}_n"] if g[f"{p}_n"] else None
         for p in VARIABLES if p != "l"}
    s["lluvia"] = g["l_sum"]
    s.update({c: g[c] for c in (*_MINIMOS, *_MAXIMOS)})
    return s


def _redondear(d):
    return {k: round(v, 2) if isinstance(v, float) else v for k, v in d.items()}


def _punto(i, filas):
    v = _valores(_unir(filas))
    return _redondear({"i": i, **{VARIABLES[p]: v[f"{p}_avg"] for p in "thpvr"},
                       "precipitacion": v["lluvia"]})


def _eje(unidad, periodos):
    """Etiquetas del eje, comunes a todos los periodos."""
    if unidad == "dia":
        return [f"{h:02d}:00" for h in range(24)]
    if unidad == "semana":
        return [f"{d} {h:02d}:00" for d in
                ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
                for h in range(24)]
    if unidad == "mes":
        n = max(p["hasta"].day for p in periodos)
        return [f"Día {d}" for d in range(1, n + 1)]
    if unidad == "anio":
        return list(MESES_ES)
    n = max((p["hasta"] - p["desde"]).days for p in periodos) + 1
    return [f"Día {d}" for d in range(1, n + 1)]


def _indice(unidad, p, f):
    if unidad == "dia":
        return f["hora"]
    if unidad == "semana":
        return f["dia"].weekday() * 24 + f["hora"]
    if unidad == "anio":
        return f["dia"].month - 1
    return (f["dia"] - p["desde"]).days


def _cuando(estacion, p, horas, campo):
    """Dia y hora del extremo exacto."""
    qs = ResumenHora.objects.filter(
        estacion=estacion, dia__gte=p["desde"], dia__lte=p["hasta"],
        **{f"{campo}__isnull": False})
    if horas:
        qs = qs.filter(hora__in=horas)
    orden = campo if campo in _MINIMOS else f"-{campo}"
    f = qs.order_by(orden, "dia", "hora").values("dia", "hora").first()
    return f"{_corta(f['dia'])}, {f['hora']:02d}:00" if f else None


def _calcular(unidad, horas, p):
    est = p["estacion"].codigo
    filas = _filas(est, horas, p["desde"], p["hasta"],
                   por_hora=unidad in ("dia", "semana"))
    cubos = {}
    for f in filas:
        cubos.setdefault(_indice(unidad, p, f), []).append(f)
    total = _unir(filas)
    stats = _valores(total)
    esperadas = ((p["hasta"] - p["desde"]).days + 1) * len(horas or range(24))
    avisos = [s["motivo"] for s in PERIODOS_SOSPECHOSOS
              if s["estacion"] == est and s["desde"] <= p["hasta"]
              and s["hasta"] >= p["desde"]]
    return {
        "stats": _redondear(stats),
        "cuando": {c: _cuando(est, p, horas, c)
                   for c in (*_MINIMOS, *_MAXIMOS) if stats[c] is not None},
        # Nunca 100 si falta algo.
        "cobertura": {VARIABLES[v]: math.floor(100 * total[f"{v}_h"] / esperadas)
                      for v in VARIABLES},
        "avisos": avisos,
        "puntos": [_punto(i, c) for i, c in sorted(cubos.items())],
    }


def _calcular_momento(p):
    """Las lecturas originales de media hora antes a media hora despues."""
    centro = timezone.make_aware(datetime.strptime(p["clave"], "%Y-%m-%dT%H:%M"))
    margen = timedelta(minutes=MINUTOS_MOMENTO)
    lecturas = list(Lectura.objects.filter(
        estacion=p["estacion"], timestamp__gte=centro - margen,
        timestamp__lte=centro + margen).order_by("timestamp")
        .values("timestamp", *VARIABLES.values()))
    puntos = [{"i": round((f["timestamp"] - centro).total_seconds() / 60)
               + MINUTOS_MOMENTO, **{v: f[v] for v in VARIABLES.values()}}
              for f in lecturas]
    stats, cuando, avisos = {}, {}, []
    if lecturas:
        cerca = min(lecturas, key=lambda f: abs(f["timestamp"] - centro))
        hora = timezone.localtime(cerca["timestamp"])
        for pre, var in VARIABLES.items():
            stats["lluvia" if pre == "l" else f"{pre}_avg"] = cerca[var]
        if es_sospechoso(p["estacion"].codigo, "precipitacion", p["desde"]):
            stats["lluvia"] = None
            for q in puntos:
                q["precipitacion"] = None
        cuando["lectura"] = f"{hora:%H:%M}"
        if len(lecturas) < 3:
            avisos.append(
                f"{p['etiqueta']}: aquí solo hay una lectura por hora de esa "
                f"época; la más cercana es la de las {hora:%H:%M}.")
    return {"stats": stats, "cuando": cuando, "avisos": avisos,
            "cobertura": {v: 100 if any(f[v] is not None for f in lecturas)
                          else 0 for v in VARIABLES.values()},
            "puntos": puntos}


# ---------- parecidos ----------

def _clave_de(unidad, dia):
    if unidad == "semana":
        return (dia - timedelta(days=dia.weekday())).isoformat()
    return dia.isoformat()[:{"dia": 10, "mes": 7, "anio": 4}[unidad]]


def _todos(unidad, horas):
    """
    Rasgos de todos los periodos de ese tipo con datos suficientes.
    {(estacion, clave): {rasgo: valor}}. Se guarda 10 minutos.
    """
    cache_id = f"comparar:{unidad}:{'-'.join(map(str, horas or ['x']))}"
    todos = cache.get(cache_id)
    if todos is not None:
        return todos
    todos = {}
    for est in ESTACIONES_PRINCIPALES:
        cubos = {}
        for f in _filas(est, horas):
            cubos.setdefault(_clave_de(unidad, f["dia"]), []).append(f)
        for clave, filas in cubos.items():
            _, a, b, _ = _periodo(unidad, clave)
            esperadas = ((b - a).days + 1) * len(horas or range(24))
            g = _unir(filas)
            if all(100 * g[f"{r[0]}_h"] / esperadas >= COBERTURA_MINIMA
                   for r in RASGOS.values()):
                v = _valores(g)
                todos[est, clave] = {r: v[r] for r in RASGOS}
    cache.set(cache_id, todos, TTL_S)
    return todos


def _escala(rasgo, valor):
    # 0 o 5 mm cambian mucho el dia; 50 o 55 mm, no.
    return math.log1p(max(valor, 0)) if rasgo == "lluvia" else valor


def _desviaciones(todos):
    salida = {}
    for r in RASGOS:
        v = [_escala(r, x[r]) for x in todos.values()]
        if len(v) < 5:
            continue
        m = sum(v) / len(v)
        salida[r] = math.sqrt(sum((x - m) ** 2 for x in v) / len(v)) or 1.0
    return salida


def _distancia(a, b, desv):
    """Diferencia tipica entre dos periodos (0 = iguales)."""
    d = [((_escala(r, a[r]) - _escala(r, b[r])) / s) ** 2
         for r, s in desv.items()]
    return math.sqrt(sum(d) / len(d))


def _texto_valor(rasgo, v):
    _, _, unidad, dec = RASGOS[rasgo]
    return f"{v:.{dec}f}".replace(".", ",") + f" {unidad}"


def _en_comun(lista, desv):
    """
    (casi iguales, muy distintos): textos por rasgo entre los que lo tienen.
    """
    iguales, distintos = [], []
    for r, s in desv.items():
        v = [x[r] for x in lista if x.get(r) is not None]
        if len(v) < 2:
            continue
        e = [_escala(r, x) for x in v]
        brecha = (max(e) - min(e)) / s
        a, b = _texto_valor(r, min(v)), _texto_valor(r, max(v))
        item = {"rasgo": RASGOS[r][1],
                "valor": a if a == b else f"{a.split(' ')[0]} a {b}"}
        if brecha <= CASI_IGUAL:
            iguales.append(item)
        elif brecha >= DISTINTO:
            distintos.append(item)
    return iguales, distintos


def _similitud(unidad, horas, periodos, resultados):
    """Que tuvieron en comun los periodos elegidos y cuanto se parecen."""
    if len(periodos) < 2:
        return None
    medida = unidad if unidad not in ("rango", "momento") else "dia"
    todos = _todos(medida, horas)
    desv = _desviaciones(todos)
    if not desv:
        return None
    # Un total de lluvia con la mitad de los dias no se compara con nada.
    faltan = [[v for v in VARIABLES.values() if v != "presion_barometrica"
               and r["cobertura"][v] < COBERTURA_MINIMA] for r in resultados]
    iguales, distintos = _en_comun(
        [{k: r["stats"].get(k) for k, x in RASGOS.items()
          if VARIABLES[x[0]] not in f} for r, f in zip(resultados, faltan)],
        desv)
    puestos = []
    base = todos.get((periodos[0]["estacion"].codigo, periodos[0]["clave"]))
    if base and medida == unidad:
        yo = (periodos[0]["estacion"].codigo, periodos[0]["clave"])
        orden = sorted((k for k in todos if k != yo),
                       key=lambda k: _distancia(base, todos[k], desv))
        lugar = {k: i for i, k in enumerate(orden, 1)}
        puestos = [{"puesto": lugar.get((p["estacion"].codigo, p["clave"])),
                    "de": len(orden)} for p in periodos[1:]]
    return {"en_comun": iguales, "distintos": distintos, "puestos": puestos,
            "faltan": faltan}


# ---------- vistas ----------

def _al_dia():
    for est in Estacion.objects.filter(codigo__in=ESTACIONES_PRINCIPALES):
        try:
            resumen.actualizar_horas(est)
        except OperationalError:
            pass            # copia de solo lectura: vale lo ya resumido


def error(exc):
    return JsonResponse({"ok": False, "error": str(exc)}, status=400)


def comparacion(unidad, horas, periodos):
    """Todo lo que se muestra de los periodos pedidos."""
    _al_dia()
    resultados = [_calcular_momento(p) if unidad == "momento"
                  else _calcular(unidad, horas, p) for p in periodos]
    eje = ([f"{m:+d} min" if m else "La hora elegida"
            for m in range(-MINUTOS_MOMENTO, MINUTOS_MOMENTO + 1)]
           if unidad == "momento" else _eje(unidad, periodos))
    return {
        "unidad": unidad, "horas": horas, "eje": eje,
        "periodos": [{"estacion": p["estacion"].codigo,
                      "nombre": p["estacion"].nombre, "clave": p["clave"],
                      "etiqueta": p["etiqueta"], **r}
                     for p, r in zip(periodos, resultados)],
        "similitud": _similitud(unidad, horas, periodos, resultados),
    }


def donde_buscar(request):
    donde = request.GET.get("en", "misma")
    if donde not in ("misma", "otra", "ambas"):
        raise Invalido("Estación de búsqueda no válida.")
    return donde


def buscar_parecidos(unidad, horas, p, donde):
    """Los 5 periodos mas parecidos a p en toda la historia."""
    _al_dia()
    yo = (p["estacion"].codigo, p["clave"])
    todos = _todos(unidad, horas)
    if yo not in todos:
        return {"motivo": (
            f"A {p['etiqueta']} le faltan datos de alguna variable, así que "
            "no se puede buscar con qué se parece."), "parecidos": []}
    desv = _desviaciones(todos)
    nombres = dict(Estacion.objects.values_list("codigo", "nombre"))
    candidatos = sorted(
        (_distancia(todos[yo], v, desv), k) for k, v in todos.items()
        if k != yo and (donde == "ambas" or (k[0] == yo[0]) == (donde == "misma")))
    parecidos = []
    for _, k in candidatos[:5]:
        iguales, distintos = _en_comun([todos[yo], todos[k]], desv)
        parecidos.append({
            "estacion": k[0], "nombre": nombres[k[0]], "clave": k[1],
            "etiqueta": _periodo(unidad, k[1])[3],
            "en_comun": iguales, "distintos": distintos,
            "valores": {r: _texto_valor(r, todos[k][r]) for r in RASGOS}})
    return {
        "motivo": None, "revisados": len(candidatos),
        "valores": {r: _texto_valor(r, todos[yo][r]) for r in RASGOS},
        "parecidos": parecidos}



@require_GET
def api_comparar(request):
    """
    GET /api/v1/comparar/?unidad=dia&horas=6-18&p=24:2026-10-07&p=29:2025-10-07

    unidad: momento (2026-10-07T14:35), dia, semana (cualquier dia de ella),
    mes (2026-10), anio (2026) o rango (2026-01-01~2026-03-31).
    """
    try:
        unidad, horas, periodos = pedido(request)
    except Invalido as exc:
        return error(exc)
    return JsonResponse({"ok": True, **comparacion(unidad, horas, periodos)})


@require_GET
def api_parecidos(request):
    """
    GET /api/v1/comparar/parecidos/?unidad=dia&p=24:2026-10-07&en=misma

    Los 5 periodos mas parecidos al primero. en: misma, otra o ambas.
    """
    try:
        unidad, horas, periodos = pedido(request)
        if unidad in ("momento", "rango"):
            raise Invalido("Se pueden buscar días, semanas, meses o años.")
        donde = donde_buscar(request)
    except Invalido as exc:
        return error(exc)
    return JsonResponse({"ok": True, **buscar_parecidos(
        unidad, horas, periodos[0], donde)})


def pagina(request):
    """GET /comparar/ — el comparador."""
    _al_dia()
    limites = {f["estacion_id"]: f for f in ResumenHora.objects.values(
        "estacion_id").annotate(a=Min("dia"), b=Max("dia"))}
    estaciones = [
        {"codigo": e.codigo, "nombre": e.nombre,
         "desde": limites[e.codigo]["a"].isoformat(),
         "hasta": limites[e.codigo]["b"].isoformat()}
        for e in Estacion.objects.filter(codigo__in=ESTACIONES_PRINCIPALES)
        if e.codigo in limites]
    return render(request, "comparar.html", {
        "estaciones": estaciones, "max_periodos": MAX_PERIODOS,
        "horas": range(24), "version_estaticos": version_estaticos()})
