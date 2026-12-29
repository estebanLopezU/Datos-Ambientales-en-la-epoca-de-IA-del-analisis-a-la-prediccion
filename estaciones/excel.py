# -*- coding: utf-8 -*-
"""
Descargas en Excel (.xlsx) con tablas y graficas nativas.

Cada libro sale de la misma respuesta que alimenta la pantalla, asi que los
numeros son los mismos. Donde no hay datos la celda queda vacia y la grafica
se corta: nada se rellena.
"""
import io
import json
import math
import re
from datetime import date, datetime, timedelta

import xlsxwriter
from django.http import HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import comparar, views
from .api import ambient_vistas

COLORES = ("#257DE0", "#F47230", "#00B894", "#F2A600", "#EE7FAC", "#008A17")
VERDE = "#2F6F3E"
# variable: (nombre, unidad, prefijo en stats, decimales)
VARIABLES = {
    "temperatura": ("Temperatura", "°C", "t", 1),
    "precipitacion": ("Lluvia", "mm", "l", 1),
    "humedad_relativa": ("Humedad", "%", "h", 0),
    "velocidad_viento": ("Viento", "m/s", "v", 1),
    "radiacion_solar": ("Radiación solar", "W/m²", "r", 0),
    "presion_barometrica": ("Presión", "hPa", "p", 1),
}


class Libro:
    """Un .xlsx en memoria con el estilo de la pagina."""

    def __init__(self, titulo, notas):
        self.buf = io.BytesIO()
        # Los textos nunca se vuelven formulas ni enlaces.
        self.wb = xlsxwriter.Workbook(self.buf, {
            "in_memory": True, "strings_to_formulas": False,
            "strings_to_urls": False})
        self.titulo = titulo
        self.notas = notas
        self._formatos = {}

    def f(self, **p):
        clave = tuple(sorted(p.items()))
        if clave not in self._formatos:
            self._formatos[clave] = self.wb.add_format(
                {"font_name": "Segoe UI", "font_size": 10, **p})
        return self._formatos[clave]

    def cab(self, derecha=False):
        return self.f(bold=True, align="right" if derecha else "left", bg_color=VERDE, font_color="#FFFFFF",
                      text_wrap=True, valign="vcenter")

    def num(self, dec, **p):
        return self.f(num_format="#,##0" + ("." + "0" * dec if dec else ""),
                      **p)

    def hoja(self, nombre, subtitulo=None, una_pagina=False):
        """Hoja nueva con titulo; el contenido empieza en la fila 3."""
        h = self.wb.add_worksheet(nombre)
        h.hide_gridlines(2)
        h.set_landscape()
        h.fit_to_pages(1, 1 if una_pagina else 0)
        h.write(0, 0, self.titulo, self.f(bold=True, font_size=16,
                                          font_color=VERDE))
        h.write(1, 0, subtitulo or "", self.f(font_color="#5B6B60"))
        return h

    def grafica(self, hoja, fila, col, titulo, unidad, categorias, series,
                barras=False, puntos=False, minimo=None, fechas=False,
                ancho=760, alto=330):
        """series: [(nombre, referencia de celdas, color)]."""
        g = self.wb.add_chart({"type": "column" if barras else "line"})
        for nombre, valores, color in series:
            s = {"name": nombre, "categories": categorias, "values": valores}
            if barras:
                s.update(fill={"color": color}, gap=60)
            else:
                s["line"] = ({"none": True} if puntos
                             else {"color": color, "width": 2})
                s["marker"] = {"type": "circle", "size": 5 if puntos else 3,
                               "fill": {"color": color},
                               "border": {"color": color}}
            g.add_series(s)
        g.set_title({"name": titulo, "overlay": False,
                     "name_font": {"size": 13, "bold": True}})
        n = categorias[3] - categorias[1] + 1
        g.set_x_axis({"interval_unit": max(1, -(-n // 12)),
                      "label_position": "low", "num_font": {"size": 9},
                      # De texto: con eje de fechas Excel junta todo el dia.
                      **({"text_axis": True, "num_format": "dd/mm hh:mm"}
                         if fechas else {})})
        g.set_y_axis({"name": unidad, "min": minimo, "num_format": "General", "major_gridlines": {
            "visible": True, "line": {"color": "#E3E8E4"}}})
        g.set_legend({"position": "bottom"} if len(series) > 1
                     else {"none": True})
        g.show_blanks_as("gap")
        g.set_size({"width": ancho, "height": alto})
        hoja.insert_chart(fila, col, g)

    def respuesta(self, nombre):
        h = self.hoja("Notas")
        h.set_column(0, 0, 110)
        ahora = timezone.localtime()
        for i, t in enumerate([
                *self.notas,
                "Las celdas vacías son datos que la estación no entregó: no se "
                "rellenan ni se estiman, y las gráficas se cortan ahí.",
                f"Generado el {ahora:%d/%m/%Y a las %H:%M}. Este archivo no "
                "cambia solo: para incluir datos nuevos, descárgalo otra vez.",
                "Universidad Nacional de Colombia, sede Manizales."]):
            h.write(2 + i, 0, t, self.f(text_wrap=True, valign="top"))
        self.wb.close()
        r = HttpResponse(self.buf.getvalue(), content_type=(
            "application/vnd.openxmlformats-officedocument"
            ".spreadsheetml.sheet"))
        nombre = re.sub(r"[^\w.-]+", "_", nombre, flags=re.ASCII)
        r["Content-Disposition"] = f'attachment; filename="{nombre}.xlsx"'
        return r


def _minimo_eje(valores):
    """
    Donde empieza el eje para que se note la variacion. None: desde cero, que
    es lo correcto en lluvia, viento y radiacion.
    """
    v = [x for x in valores if x is not None]
    if not v:
        return None
    margen = max((max(v) - min(v)) * 0.15, 0.5)
    return math.floor(min(v) - margen)


DESDE_CERO = ("lluvia", "precipitacion", "viento", "racha", "radiacion", "uv",
              "v_", "r_")


def _desde_cero(clave):
    return any(clave.startswith(x) or f"_{x}" in clave for x in DESDE_CERO)


def _poner(hoja, fila, col, valor, formato):
    if valor is None:
        hoja.write_blank(fila, col, None, formato)
    else:
        hoja.write(fila, col, valor, formato)


def _tabla(libro, hoja, fila, columnas, filas):
    """columnas: [(titulo, clave, decimales o None)]. Escribe desde `fila`."""
    for c, (titulo, _, dec) in enumerate(columnas):
        hoja.write(fila, c, titulo, libro.cab(dec is not None))
    for i, dato in enumerate(filas, fila + 1):
        for c, (_, clave, dec) in enumerate(columnas):
            v = dato.get(clave)
            if isinstance(v, datetime):
                hoja.write_datetime(i, c, v, libro.f(
                    num_format="dd/mm/yyyy hh:mm", align="left"))
            else:
                _poner(hoja, i, c, v,
                       libro.f() if dec is None else libro.num(dec))


# ---------- Comparar ----------

def _hoja_comparativo(libro, datos, sub):
    h = libro.hoja("Comparativo", sub, una_pagina=True)
    h.set_column(0, 0, 30)
    h.set_column(1, 1, 24)
    h.set_column(2, 8, 19)
    momento = datos["unidad"] == "momento"
    suave = libro.f(font_color="#5B6B60")
    fila = 3
    for var, (nombre, unidad, pre, dec) in VARIABLES.items():
        lluvia = pre == "l"
        h.write(fila, 0, f"{nombre} ({unidad})", libro.f(bold=True, font_size=12))
        titulos = ["Periodo", "Estación",
                   "Valor" if momento else "Total" if lluvia else "Promedio",
                   "Diferencia con el primero"]
        if momento:
            titulos.append("Hora de la lectura")
        elif lluvia:
            titulos += ["Punto más lluvioso", "Cuándo"]
        else:
            titulos += (["Mínimo", "Cuándo"] if pre in "thp" else []) + [
                "Máximo", "Cuándo"]
        if not momento:
            titulos.append("Horas con datos")
        for c, t in enumerate(titulos):
            h.write(fila + 1, c, t, libro.cab(
                t not in ("Periodo", "Estación", "Cuándo",
                          "Hora de la lectura")))
        primera = fila + 2
        base = None
        for i, p in enumerate(datos["periodos"]):
            f = primera + i
            v = p["stats"].get("lluvia" if lluvia else f"{pre}_avg")
            h.write(f, 0, p["etiqueta"], libro.f(bold=True))
            h.write(f, 1, p["nombre"], libro.f())
            _poner(h, f, 2, v, libro.num(dec, bold=True))
            if i == 0:
                base = v
            elif v is not None and base is not None:
                h.write_formula(f, 3, f"=ROUND(C{f + 1}-C${primera + 1},1)",
                                libro.f(num_format="+#,##0.0;-#,##0.0;0.0"),
                                round(v - base, 1))
            if momento:
                h.write(f, 4, p["cuando"].get("lectura") or "", suave)
                continue
            c = 4
            if lluvia:
                m = max((q for q in p["puntos"] if q[var]),
                        key=lambda q: q[var], default=None)
                if m:
                    h.write(f, 4, m[var], libro.num(dec))
                    h.write(f, 5, datos["eje"][m["i"]], suave)
                c = 6
            else:
                for extremo in (("min", "max") if pre in "thp" else ("max",)):
                    k = f"{pre}_{extremo}"
                    _poner(h, f, c, p["stats"][k], libro.num(dec))
                    h.write(f, c + 1, p["cuando"].get(k) or "", suave)
                    c += 2
            pct = p["cobertura"][var]
            h.write(f, c, pct / 100, libro.f(
                num_format='0%" (incompleto)"' if pct < 80 else "0%",
                align="right", **({"font_color": "#A15C00"} if pct < 80 else {})))
        fila = primera + len(datos["periodos"]) + 1
    for t in dict.fromkeys(a for p in datos["periodos"] for a in p["avisos"]):
        h.write(fila, 0, t, libro.f(font_color="#A15C00"))
        fila += 1


def _hojas_puntos(libro, datos, sub):
    """Las graficas y, en otra hoja, los numeros de los que salen."""
    graficas, h = (libro.hoja("Gráficas", sub, una_pagina=True),
                   libro.hoja("Datos", sub))
    h.set_column(0, 0, 14)
    n, k = len(datos["eje"]), len(datos["periodos"])
    h.write(4, 0, "Punto", libro.cab())
    for i, t in enumerate(datos["eje"]):
        h.write(5 + i, 0, t, libro.f())
    h.freeze_panes(5, 1)
    varias = len({p["estacion"] for p in datos["periodos"]}) > 1
    nombres = [f"{p['etiqueta']} · {p['nombre']}" if varias else p["etiqueta"]
               for p in datos["periodos"]]
    for j, (var, (nombre, unidad, _, dec)) in enumerate(VARIABLES.items()):
        col = 1 + j * (k + 1)               # una columna libre entre variables
        h.set_column(col, col + k - 1, 18)
        h.set_column(col + k, col + k, 3)
        h.write(3, col, f"{nombre} ({unidad})", libro.f(bold=True))
        for i, p in enumerate(datos["periodos"]):
            h.write(4, col + i, nombres[i], libro.cab(True))
            for q in p["puntos"]:
                _poner(h, 5 + q["i"], col + i, q[var], libro.num(max(dec, 1)))
        libro.grafica(
            graficas, 3 + (j // 2) * 18, (j % 2) * 12, nombre, unidad,
            ["Datos", 5, 0, 4 + n, 0],
            [(nombres[i], ["Datos", 5, col + i, 4 + n, col + i], COLORES[i])
             for i in range(k)],
            barras=var == "precipitacion" and n * k <= 200,
            puntos=datos["unidad"] == "momento",
            minimo=None if _desde_cero(var) else _minimo_eje(
                q[var] for p in datos["periodos"] for q in p["puntos"]))


def _hoja_parecidos(libro, datos, parecidos, sub):
    s = datos["similitud"]
    if not s and not parecidos:
        return
    h = libro.hoja("En qué se parecen", sub)
    h.set_column(0, 0, 34)
    h.set_column(1, 9, 20)
    fila, fuerte = 3, libro.f(bold=True, font_size=12)
    if s:
        momento = datos["unidad"] == "momento"
        for titulo, lista in (("Casi igual en", s["en_comun"]),
                              ("Muy distinto en", s["distintos"])):
            h.write(fila, 0, titulo, fuerte)
            for r in lista or [{"rasgo": "Nada", "valor": ""}]:
                fila += 1
                rasgo = r["rasgo"]
                h.write(fila, 0, rasgo.replace(" promedio", "") if momento
                        else rasgo, libro.f())
                h.write(fila, 1, r["valor"], libro.f())
            fila += 2
        for p, falta in zip(datos["periodos"], s["faltan"]):
            if falta:
                h.write(fila, 0, f"{p['etiqueta']} · {p['nombre']}: sin tener "
                        "en cuenta por falta de datos "
                        + ", ".join(VARIABLES[v][0].lower() for v in falta) + ".",
                        libro.f(font_color="#A15C00"))
                fila += 1
        con_puesto = [(p, q) for p, q in zip(datos["periodos"][1:], s["puestos"])
                      if q["puesto"]]
        if con_puesto:
            fila += 1
            h.write(fila, 0, "Puesto en parecido a "
                    + datos["periodos"][0]["etiqueta"], fuerte)
            for p, q in con_puesto:
                fila += 1
                h.write(fila, 0, f"{p['etiqueta']} · {p['nombre']}", libro.f())
                h.write(fila, 1, q["puesto"], libro.num(0))
                h.write(fila, 2, f"entre {q['de']}", libro.f())
            fila += 2
    if parecidos:
        h.write(fila, 0, "Los más parecidos a "
                f"{datos['periodos'][0]['etiqueta']} en toda la historia", fuerte)
        filas = [{"p": datos["periodos"][0]["etiqueta"] + " (el elegido)",
                  "e": datos["periodos"][0]["nombre"], **parecidos["valores"]}]
        filas += [{"p": x["etiqueta"], "e": x["nombre"], **x["valores"]}
                  for x in parecidos["parecidos"]]
        _tabla(libro, h, fila + 1, [
            ("Periodo", "p", None), ("Estación", "e", None),
            *((x[1], r, None) for r, x in comparar.RASGOS.items())], filas)


@require_GET
def excel_comparar(request):
    """GET /api/v1/comparar/excel/ — los mismos parametros que /comparar/."""
    try:
        unidad, horas, periodos = comparar.pedido(request)
        donde = comparar.donde_buscar(request)
    except comparar.Invalido as exc:
        return comparar.error(exc)
    datos = comparar.comparacion(unidad, horas, periodos)
    parecidos = None
    if unidad not in ("momento", "rango"):
        parecidos = comparar.buscar_parecidos(unidad, horas, periodos[0], donde)
        if not parecidos["parecidos"]:
            parecidos = None
    sub = "Todas las horas del día"
    if unidad == "momento":
        sub = "La lectura más cercana a cada hora, y media hora antes y después"
    elif horas:
        a, _, b = request.GET["horas"].partition("-")
        sub = f"Solo entre las {int(a):02d}:00 y las {int(b):02d}:00"
    libro = Libro("Comparación de periodos", [
        "Diferencia con el primero: cada periodo menos el primero de la lista.",
        "Horas con datos: porcentaje de horas del periodo que tienen lecturas. "
        "Con menos de 80 % se marca incompleto.",
        "Casi igual y muy distinto se miden contra lo que suelen variar los "
        "periodos de ese tipo (menos de 0,5 y más de 1,5 desviaciones típicas).",
        "Los más parecidos se buscan por temperatura, humedad, viento, "
        "radiación y lluvia, entre los periodos con datos completos."])
    _hoja_comparativo(libro, datos, sub)
    _hojas_puntos(libro, datos, sub)
    _hoja_parecidos(libro, datos, parecidos, sub)
    return libro.respuesta(f"comparacion_{unidad}_{periodos[0]['clave']}")


# ---------- Historial ----------

COLUMNAS_HISTORIAL = [
    ("Periodo", "etiqueta", None), ("Lecturas", "n", 0),
    ("Temp. mínima (°C)", "t_min", 1), ("Temp. máxima (°C)", "t_max", 1),
    ("Temp. promedio (°C)", "t_avg", 1), ("Lluvia (mm)", "lluvia", 1),
    ("Humedad promedio (%)", "h_avg", 0),
    ("Viento promedio (m/s)", "v_avg", 1), ("Viento máximo (m/s)", "v_max", 1),
    ("Radiación promedio (W/m²)", "r_avg", 0),
    ("Radiación máxima (W/m²)", "r_max", 0),
    ("Presión promedio (hPa)", "p_avg", 1), ("Nota", "nota", None)]
# (titulo, unidad, [(serie, clave)], barras)
GRAFICAS_HISTORIAL = [
    ("Temperatura", "°C", [("Mínima", "t_min"), ("Promedio", "t_avg"),
                           ("Máxima", "t_max")], False),
    ("Lluvia", "mm", [("Lluvia", "lluvia")], True),
    ("Humedad promedio", "%", [("Humedad", "h_avg")], False),
    ("Viento", "m/s", [("Promedio", "v_avg"), ("Máximo", "v_max")], False),
    ("Radiación solar promedio", "W/m²", [("Radiación", "r_avg")], False),
    ("Presión promedio", "hPa", [("Presión", "p_avg")], False)]
COLOR_SERIE = {"t_min": COLORES[0], "t_avg": COLORES[2], "t_max": COLORES[1]}


def _completar(filas, nivel):
    """Agrega, vacios, los periodos sin lecturas que hay en medio."""
    if not filas:
        return []
    por_clave = {f["clave"]: f for f in filas}
    a, b = filas[0]["clave"], filas[-1]["clave"]
    mes = views.MESES_ES
    if nivel == "anio":
        todas = [(str(x), str(x)) for x in range(int(a), int(b) + 1)]
    elif nivel == "mes":
        todas = [(f"{a[:4]}-{m:02d}", f"{mes[m - 1]} {a[:4]}")
                 for m in range(int(a[5:7]), int(b[5:7]) + 1)]
    elif nivel == "dia":
        d, fin, todas = date.fromisoformat(a), date.fromisoformat(b), []
        while d <= fin:
            todas.append((d.isoformat(), f"{d.day} {mes[d.month - 1]} {d.year}"))
            d += timedelta(days=1)
    else:
        todas = [(f"{a[:11]}{h:02d}:00", f"{h:02d}:00")
                 for h in range(int(a[11:13]), int(b[11:13]) + 1)]
    return [por_clave.get(c, {"clave": c, "etiqueta": e, "nota": "Sin datos"})
            for c, e in todas]


def _con_cortes(filas, minutos):
    """Lecturas con hora de Excel y una fila vacia en cada hueco."""
    salida, previa = [], None
    for f in filas:
        t = timezone.localtime(datetime.fromisoformat(f["t"])).replace(
            tzinfo=None)
        if previa and t - previa > timedelta(minutes=minutos):
            salida.append({"t": None})
        salida.append({**f, "t": t})
        previa = t
    return salida


def _graficas_de(libro, hoja_datos, columnas, filas, graficas, sub):
    """Hoja con graficas nativas de una tabla que empieza en la fila 3."""
    g = libro.hoja("Gráficas", sub, una_pagina=True)
    n, fechas = len(filas), isinstance(filas[0].get("t"), datetime)
    col = {clave: i for i, (_, clave, _) in enumerate(columnas)}
    for j, (titulo, unidad, series, barras) in enumerate(graficas):
        libro.grafica(
            g, 3 + (j // 2) * 18, (j % 2) * 12, titulo, unidad,
            [hoja_datos, 4, 0, 3 + n, 0],
            [(s, [hoja_datos, 4, col[k], 3 + n, col[k]],
              COLOR_SERIE.get(k, COLORES[i])) for i, (s, k) in enumerate(series)],
            barras=barras, fechas=fechas,
            minimo=None if _desde_cero(series[0][1]) else _minimo_eje(
                f.get(k) for f in filas for _, k in series))


def _hoja_estaciones(libro, uno, otro, filas, sub):
    """Las dos estaciones lado a lado, periodo por periodo."""
    h = libro.hoja("Las dos estaciones", sub, una_pagina=True)
    h.set_column(0, 0, 14)
    h.freeze_panes(5, 1)
    por_clave = {f["clave"]: f for f in otro["filas"]}
    h.write(4, 0, "Periodo", libro.cab())
    n = len(filas)
    for i, f in enumerate(filas):
        h.write(5 + i, 0, f["etiqueta"], libro.f())
    # Las graficas van debajo de la tabla, dos por fila.
    for j, (titulo, unidad, clave, dec) in enumerate((
            ("Temperatura promedio", "°C", "t_avg", 1),
            ("Lluvia", "mm", "lluvia", 1),
            ("Humedad promedio", "%", "h_avg", 0),
            ("Viento promedio", "m/s", "v_avg", 1),
            ("Radiación promedio", "W/m²", "r_avg", 0))):
        c = 1 + j * 4
        h.set_column(c, c + 2, 14)
        h.set_column(c + 3, c + 3, 3)
        h.write(3, c, f"{titulo} ({unidad})", libro.f(bold=True))
        for k, t in enumerate((uno["nombre"], otro["nombre"], "Diferencia")):
            h.write(4, c + k, t, libro.cab(True))
        for i, f in enumerate(filas):
            a, b = f.get(clave), por_clave.get(f["clave"], {}).get(clave)
            _poner(h, 5 + i, c, a, libro.num(dec))
            _poner(h, 5 + i, c + 1, b, libro.num(dec))
            if a is not None and b is not None:
                x, y = (xlsxwriter.utility.xl_rowcol_to_cell(5 + i, c + k)
                        for k in (0, 1))
                h.write_formula(5 + i, c + 2, f"=ROUND({x}-{y},1)", libro.f(
                    num_format="+#,##0.0;-#,##0.0;0.0"), round(a - b, 1))
        libro.grafica(
            h, 7 + n + (j // 2) * 18, (j % 2) * 8, titulo, unidad,
            ["Las dos estaciones", 5, 0, 4 + n, 0],
            [(e["nombre"], ["Las dos estaciones", 5, c + k, 4 + n, c + k],
              COLORES[k]) for k, e in enumerate((uno, otro))],
            barras=clave == "lluvia", ancho=700,
            minimo=None if _desde_cero(clave) else _minimo_eje(
                f.get(clave) for f in [*filas, *otro["filas"]]))


@require_GET
def excel_historial(request):
    """
    GET /api/v1/estaciones/historial/excel/ — los mismos parametros que el
    historial, y ademas comparar=29 para poner al lado la otra estacion.
    """
    r = views.api_historial(request)
    if r.status_code != 200:
        return r
    datos = json.loads(r.content)
    nivel = datos["nivel"]
    if nivel == "crudos":
        cuando = f"{date.fromisoformat(datos['clave']):%d/%m/%Y}"
    else:
        partes = [datos["dia"], datos["mes"] and views.MESES_ES[datos["mes"] - 1],
                  datos["anio"]]
        cuando = " ".join(str(p) for p in partes if p) or "todos los años"
    libro = Libro(f"{datos['nombre']}: {cuando}", datos["avisos"])
    sub = {"anio": "Un renglón por año", "mes": "Un renglón por mes",
           "dia": "Un renglón por día", "hora": "Un renglón por hora",
           "crudos": "Lecturas originales, sin promediar"}[nivel]
    if nivel == "crudos":
        # La estacion mide cada 5 min; mas de 11 es que falto alguna.
        filas = _con_cortes(datos["filas"], 11)
        columnas = [("Fecha y hora", "t", None), *(
            (f"{v[0]} ({v[1]})", k, max(v[3], 1)) for k, v in VARIABLES.items()),
            ("Dirección del viento (°)", "direccion_viento", 0)]
        graficas = [(v[0], v[1], [(v[0], k)], k == "precipitacion")
                    for k, v in VARIABLES.items()]
        hoja = "Lecturas"
    else:
        for f in datos["filas"]:
            nota = [f"{VARIABLES[v][0]}: falta {p} %" for v, p in
                    f["faltan"].items()]
            if f["lluvia_sospechosa"]:
                nota.append("lluvia no creíble, excluida")
            f["nota"] = "; ".join(nota) or None
        filas = _completar(datos["filas"], nivel)
        columnas, graficas, hoja = (
            COLUMNAS_HISTORIAL, GRAFICAS_HISTORIAL, "Estadísticas")
    h = libro.hoja(hoja, sub)
    h.set_column(0, 0, 18)
    h.set_column(1, len(columnas) - 1, 17)
    if nivel != "crudos":
        h.set_column(len(columnas) - 1, len(columnas) - 1, 60)
    h.set_row(3, 34)
    h.freeze_panes(4, 1)
    _tabla(libro, h, 3, columnas, filas)
    if filas:
        if nivel != "crudos":
            total = {**datos["resumen"], "etiqueta": "Todo el periodo"}
            for c, (_, clave, dec) in enumerate(columnas[:-1]):
                _poner(h, 5 + len(filas), c, total.get(clave), libro.f(
                    bold=True, top=1) if dec is None
                    else libro.num(dec, bold=True, top=1))
        _graficas_de(libro, hoja, columnas, filas, graficas, sub)
        otra = request.GET.get("comparar")
        if otra and nivel != "crudos":
            peticion = request.GET.copy()
            peticion["estacion"] = otra
            request.GET = peticion
            r = views.api_historial(request)
            if r.status_code != 200:
                return r
            _hoja_estaciones(libro, datos, json.loads(r.content), filas, sub)
    clave = datos.get("clave") or "-".join(
        str(datos[k]) for k in ("anio", "mes", "dia") if datos[k]) or "completo"
    return libro.respuesta(f"historial_{datos['nombre']}_{clave}")


# ---------- Consolas ----------

# clave: (titulo, unidad, factor, decimales)
SENSORES = {
    "temperatura": ("Temperatura", "°C", 1, 1),
    "humedad_relativa": ("Humedad", "%", 1, 0),
    "velocidad_viento": ("Viento", "km/h", 3.6, 1),
    "racha_viento": ("Racha de viento", "km/h", 3.6, 1),
    "direccion_viento": ("Dirección del viento", "°", 1, 0),
    "radiacion_solar": ("Radiación solar", "W/m²", 1, 0),
    "indice_uv": ("Índice UV", "", 1, 1),
    "lluvia_tasa": ("Intensidad de lluvia", "mm/h", 1, 1),
    "lluvia_dia": ("Lluvia acumulada del día", "mm", 1, 1),
    "presion_barometrica": ("Presión a nivel del mar", "hPa", 1, 1),
    "presion_absoluta": ("Presión del lugar", "hPa", 1, 1),
    "temperatura_interior": ("Temperatura interior", "°C", 1, 1),
    "humedad_interior": ("Humedad interior", "%", 1, 0),
}


@require_GET
def excel_ambient(request):
    """GET /api/v1/ambient/excel/ — el mismo tramo que se ve en pantalla."""
    r = ambient_vistas.ambient_serie(request)
    if r.status_code != 200:
        return r
    datos = json.loads(r.content)
    if not datos["puntos"]:
        return views.JsonResponse({"ok": False, "error": "sin datos"}, status=404)
    consola = ambient_vistas.consola_pedida(request)
    minutos = datos["minutos_por_punto"]
    # Lo que la consola no mide no ocupa columna.
    hay = {k: v for k, v in SENSORES.items()
           if any(p.get(k) is not None for p in datos["puntos"])}
    filas = _con_cortes([
        {"t": p["t"], "n": p["n"],
         **{k: None if p[k] is None else round(p[k] * v[2], 2)
            for k, v in hay.items()}} for p in datos["puntos"]], minutos * 1.5)
    columnas = [("Fecha y hora", "t", None), *(
        (f"{v[0]} ({v[1]})" if v[1] else v[0], k, v[3]) for k, v in hay.items()),
        ("Lecturas unidas", "n", 0)]
    sub = (f"Cada renglón une {minutos} minutos. Las lecturas originales están "
           "en el CSV.")
    libro = Libro(f"Consola {consola.nombre}", [])
    h = libro.hoja("Datos", sub)
    h.set_column(0, len(columnas) - 1, 17)
    h.set_row(3, 34)
    h.freeze_panes(4, 1)
    _tabla(libro, h, 3, columnas, filas)
    _graficas_de(libro, "Datos", columnas, filas, [
        (v[0], v[1], [(v[0], k)], False) for k, v in hay.items()
        if k != "direccion_viento"], sub)
    return libro.respuesta(f"{consola.nombre}_{datos['desde'][:10]}")
