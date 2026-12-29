# -*- coding: utf-8 -*-
"""
Resumenes diarios: hacen rapido el historial y dan el contexto historico.

Se ponen al dia solos. Los id de Lectura siempre crecen, asi que basta ver
si hay id mas nuevos que los ya resumidos para saber que dias recalcular, sin
importar si llegaron por el endpoint o por cargar_historicos. Si se editan o
borran lecturas a mano:  python manage.py actualizar_resumenes --rehacer
"""
from datetime import date, timedelta

from django.db import connection, transaction
from django.db.models import CharField, Count, Max, Min, Sum
from django.db.models.expressions import RawSQL
from django.utils import timezone

from .calidad import es_sospechoso
from .models import Lectura, ResumenDiario, ResumenHora

# prefijo del resumen -> variable de Lectura
VARIABLES = {
    "t": "temperatura", "h": "humedad_relativa", "p": "presion_barometrica",
    "v": "velocidad_viento", "r": "radiacion_solar", "l": "precipitacion",
}
CAMPOS = [c.name for c in ResumenDiario._meta.fields
          if c.name not in ("id", "estacion", "dia")]


def actualizar(estacion, rehacer=False):
    """Recalcula los dias con lecturas nuevas. Devuelve cuantos dias."""
    guardados = ResumenDiario.objects.filter(estacion=estacion)
    hecho = 0 if rehacer else (
        guardados.aggregate(m=Max("hasta_id"))["m"] or 0)
    lecturas = Lectura.objects.filter(estacion=estacion)
    ultimo = lecturas.aggregate(m=Max("id"))["m"] or 0
    if ultimo <= hecho and not rehacer:
        return 0

    filas = []
    if ultimo:
        limites = lecturas.filter(id__gt=hecho).aggregate(
            a=Min("timestamp"), b=Max("timestamp"))
        inicio = timezone.localtime(limites["a"]).replace(
            hour=0, minute=0, second=0, microsecond=0)
        fin = timezone.localtime(limites["b"]).replace(
            hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        horas = int(inicio.utcoffset().total_seconds() // 3600)
        sql = f"strftime('%%Y-%%m-%%d', timestamp, '{horas:+d} hours')"
        agregados = {"n": Count("id"), "primera": Min("timestamp"),
                     "ultima": Max("timestamp")}
        for pre, var in VARIABLES.items():
            agregados[f"{pre}_sum"] = Sum(var)
            agregados[f"{pre}_n"] = Count(var)
        agregados.update(
            t_min=Min("temperatura"), t_max=Max("temperatura"),
            v_max=Max("velocidad_viento"), r_max=Max("radiacion_solar"))
        filas = [
            ResumenDiario(estacion=estacion, hasta_id=ultimo,
                          dia=date.fromisoformat(g.pop("cubo")), **g)
            for g in (lecturas
                      .filter(timestamp__gte=inicio, timestamp__lt=fin)
                      .annotate(cubo=RawSQL(sql, [], output_field=CharField()))
                      .values("cubo").annotate(**agregados).order_by("cubo"))
        ]
    with transaction.atomic():
        if rehacer:
            guardados.delete()
        ResumenDiario.objects.bulk_create(
            filas, batch_size=500, update_conflicts=True,
            unique_fields=["estacion", "dia"], update_fields=CAMPOS)
    return len(filas)


def actualizar_horas(estacion, rehacer=False):
    """
    Lo mismo que actualizar(), por hora. Devuelve cuantas horas.

    Son ~425.000 filas para 24 anios: las calcula SQLite sin pasar por Python.
    """
    guardadas = ResumenHora.objects.filter(estacion=estacion)
    hecho = 0 if rehacer else (
        guardadas.aggregate(m=Max("hasta_id"))["m"] or 0)
    lecturas = Lectura.objects.filter(estacion=estacion)
    ultimo = lecturas.aggregate(m=Max("id"))["m"] or 0
    if ultimo <= hecho and not rehacer:
        return 0
    limites = lecturas.filter(id__gt=hecho).aggregate(
        a=Min("timestamp"), b=Max("timestamp"))

    calculos = {}
    for pre, var in VARIABLES.items():
        calculos[f"{pre}_sum"] = f"SUM({var})"
        calculos[f"{pre}_n"] = f"COUNT({var})"
    for campo in ("t_min", "t_max", "h_min", "h_max", "p_min", "p_max",
                  "v_max", "r_max"):
        calculos[campo] = f"{campo[2:].upper()}({VARIABLES[campo[0]]})"
    tabla = ResumenHora._meta.db_table
    with transaction.atomic():
        if rehacer:
            guardadas.delete()
        if not ultimo:
            return 0
        inicio = timezone.localtime(limites["a"]).replace(
            minute=0, second=0, microsecond=0)
        fin = timezone.localtime(limites["b"]).replace(
            minute=0, second=0, microsecond=0) + timedelta(hours=1)
        desfase = f"{int(inicio.utcoffset().total_seconds() // 3600):+d} hours"
        fecha = connection.ops.adapt_datetimefield_value
        with connection.cursor() as c:
            c.execute(
                f"INSERT INTO {tabla} (estacion_id, dia, hora, hasta_id,"
                f" {', '.join(calculos)})"
                f" SELECT estacion_id, strftime('%%Y-%%m-%%d', timestamp, %s),"
                f" CAST(strftime('%%H', timestamp, %s) AS INTEGER), %s,"
                f" {', '.join(calculos.values())}"
                f" FROM {Lectura._meta.db_table}"
                f" WHERE estacion_id = %s AND timestamp >= %s AND timestamp < %s"
                f" GROUP BY 1, 2, 3"
                f" ON CONFLICT (estacion_id, dia, hora) DO UPDATE SET"
                f" hasta_id = excluded.hasta_id, "
                + ", ".join(f"{k} = excluded.{k}" for k in calculos),
                [desfase, desfase, ultimo, estacion.codigo, fecha(inicio),
                 fecha(fin)])
            return c.rowcount


def dias(estacion, desde=None, hasta=None):
    """Resumenes diarios como diccionarios, en orden (fechas incluidas)."""
    qs = ResumenDiario.objects.filter(estacion=estacion)
    if desde:
        qs = qs.filter(dia__gte=desde)
    if hasta:
        qs = qs.filter(dia__lte=hasta)
    return list(qs.order_by("dia").values("dia", *CAMPOS))


def juntar(filas, codigo):
    """Une varios dias en un solo grupo de estadisticas (o None si no hay)."""
    if not filas:
        return None

    def valores(campo):
        return [f[campo] for f in filas if f[campo] is not None]

    def extremo(funcion, campo):
        v = valores(campo)
        return funcion(v) if v else None

    g = {
        "n": sum(f["n"] for f in filas),
        "t_min": extremo(min, "t_min"), "t_max": extremo(max, "t_max"),
        "v_max": extremo(max, "v_max"), "r_max": extremo(max, "r_max"),
        "primera": min(f["primera"] for f in filas),
        "ultima": max(f["ultima"] for f in filas),
    }
    for pre, var in VARIABLES.items():
        con = g[f"con_{var}"] = sum(f[f"{pre}_n"] for f in filas)
        if pre != "l":
            g[f"{pre}_avg"] = sum(valores(f"{pre}_sum")) / con if con else None
    lluvia = [f["l_sum"] for f in filas if f["l_sum"] is not None
              and not es_sospechoso(codigo, "precipitacion", f["dia"])]
    g["lluvia"] = sum(lluvia) if lluvia else None
    return g


def agrupar(filas, nivel, codigo):
    """Agrupa los dias por "anio", "mes" o "dia"; cada grupo lleva su cubo."""
    largo = {"anio": 4, "mes": 7, "dia": 10}[nivel]
    cubos = {}
    for f in filas:
        cubos.setdefault(f["dia"].isoformat()[:largo], []).append(f)
    return [{"cubo": c, **juntar(cubos[c], codigo)} for c in sorted(cubos)]


# ---------- los ultimos 30 dias frente a los mismos dias de otros anios ----------

DIAS_CONTEXTO = 30
COBERTURA_MINIMA = 0.8          # menos datos que esto no es comparable
ANIOS_MINIMOS = 5
LECTURAS_DIA = 288              # una cada 5 min


def _en_anio(dia, anio):
    try:
        return dia.replace(year=anio)
    except ValueError:                       # 29 de febrero
        return dia.replace(year=anio, day=28)


def contexto(estacion):
    """
    Compara los ultimos 30 dias con datos con las mismas fechas de los
    demas anios. Solo cuentan los anios con al menos 80 % de los datos.
    """
    todos = dias(estacion)
    if not todos:
        return None
    por_dia = {f["dia"]: f for f in todos}
    fin = todos[-1]["dia"]
    variables = {"temperatura": "t_avg", "precipitacion": "lluvia",
                 "humedad_relativa": "h_avg", "radiacion_solar": "r_avg"}

    def ventana(ultimo_dia):
        fechas = [ultimo_dia - timedelta(days=i) for i in range(DIAS_CONTEXTO)]
        filas = [por_dia[d] for d in fechas if d in por_dia]
        g = juntar(filas, estacion.codigo)
        if g is None:
            return {}
        minimo = COBERTURA_MINIMA * DIAS_CONTEXTO * LECTURAS_DIA
        salida = {}
        for var, campo in variables.items():
            dudosa = any(es_sospechoso(estacion.codigo, var, d) for d in fechas)
            if g[f"con_{var}"] >= minimo and not dudosa:
                salida[var] = g[campo]
        return salida

    actual = ventana(fin)
    otros = [ventana(_en_anio(fin, a))
             for a in range(todos[0]["dia"].year, fin.year)]
    datos = {}
    for var in variables:
        previos = [o[var] for o in otros if var in o]
        if var not in actual or len(previos) < ANIOS_MINIMOS:
            datos[var] = None
            continue
        normal = sum(previos) / len(previos)
        datos[var] = {
            "actual": round(actual[var], 2), "normal": round(normal, 2),
            "diferencia": round(actual[var] - normal, 2),
            "minimo": round(min(previos), 2), "maximo": round(max(previos), 2),
            "anios": len(previos),
        }
    return {
        "desde": (fin - timedelta(days=DIAS_CONTEXTO - 1)).isoformat(),
        "hasta": fin.isoformat(), "variables": datos,
    }
