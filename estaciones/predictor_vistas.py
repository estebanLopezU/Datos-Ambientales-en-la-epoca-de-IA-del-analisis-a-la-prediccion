# -*- coding: utf-8 -*-
"""
Pagina /predictor/ y su API. Solo existe en el servidor local (ver urls.py):
no se publica en Vercel ni sale por el tunel.
"""
import hashlib
import json

from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import ia, predictor
from .api.ambient_gestion import puede_gestionar
from .api.ambient_vistas import lugar_consola
from .comparar import Invalido
from .estaticos import version_estaticos
from .models import AnalisisIA, ConsolaAmbient, Estacion
from .views import ESTACIONES_PRINCIPALES

MAX_CONSOLAS = 4
GUARDADOS = 200             # analisis que se conservan


def _estacion(texto):
    if texto not in {str(c) for c in ESTACIONES_PRINCIPALES}:
        raise Invalido("Estación no válida.")
    e = Estacion.objects.filter(pk=int(texto)).first()
    if e is None:
        raise Invalido("Esa estación no tiene datos.")
    return e


def _anio(estacion, texto):
    posibles = predictor.anios_posibles(estacion)
    if texto not in {str(a) for a in posibles}:
        raise Invalido("Ese año no se puede predecir.")
    return int(texto)


def _tabla_mes(f, var):
    unidad = predictor.VARIABLES[var][1]
    if f["real"] is not None:
        return f"{f['mes']}: {f['real']} {unidad} (ya medido)"
    if f["valor"] is None:
        return None
    return (f"{f['mes']}: {f['valor']} {unidad} (entre {f['min']} y "
            f"{f['max']}; lo normal es {f['normal']})")


def _anios(q):
    """Predictor de los anios del historial."""
    e = _estacion(q.get("estacion"))
    anio = _anio(e, q.get("anio"))
    datos = predictor.predecir_anio(e, anio)
    lineas = [f"Predicción del año {anio} para Estación A."]
    for var, x in datos.items():
        nombre, unidad = predictor.VARIABLES[var][:2]
        if not x:
            continue
        lineas.append(f"\n{nombre} ({unidad}). Error típico de un mes: "
                      f"{x['error']} {unidad}.")
        t = x["total"]
        if t:
            tipo = "Total" if var == "precipitacion" else "Promedio"
            margen = (f" (entre {t['min']} y {t['max']})"
                      if t["min"] is not None else "")
            lineas.append(
                f"{tipo} del año: {t['valor']}{margen}. Sería el puesto "
                f"{t['puesto']} de {t['de']} años, del más alto al más bajo.")
        lineas += [y for y in (_tabla_mes(f, var) for f in x["meses"]) if y]
    return {"variables": datos}, "\n".join(lineas), {"Estación A": e.nombre}


def _comparar(q):
    """Predictor de comparaciones: contra la otra estacion o contra un anio."""
    e = _estacion(q.get("estacion"))
    anio = _anio(e, q.get("anio"))
    contra = str(q.get("contra"))
    nombres = {"Estación A": e.nombre}
    if contra in {str(c) for c in ESTACIONES_PRINCIPALES}:
        otra = _estacion(contra)
        if otra == e:
            raise Invalido("Elige dos estaciones distintas.")
        datos = predictor.predecir_comparacion(e, anio, otra=otra)
        nombres["Estación B"] = otra.nombre
        a, b = f"Estación A en {anio}", f"Estación B en {anio}"
        titulos = f"{e.nombre} {anio}", f"{otra.nombre} {anio}"
    else:
        if not contra.isdigit() or not 1990 <= int(contra) < anio:
            raise Invalido("Elige con qué comparar.")
        datos = predictor.predecir_comparacion(e, anio, contra_anio=int(contra))
        a, b = f"Estación A en {anio}", f"Estación A en {contra}"
        titulos = f"{anio} (predicción)", f"{contra} (medido)"
    lineas = [f"Comparación prevista: {a} frente a {b}. Diferencia = la "
              "primera menos la segunda."]
    for var, x in datos.items():
        if not x or not x["total"]:
            continue
        nombre, unidad = predictor.VARIABLES[var][:2]
        t = x["total"]
        lineas.append(f"\n{nombre} ({unidad}), {t['meses']} meses comparables: "
                      f"{t['a']} frente a {t['b']}, diferencia {t['dif']}.")
        for f in x["meses"]:
            if f["dif"] is not None:
                p = (f", probabilidad de que la primera sea mayor: {f['prob']} %"
                     if f["prob"] is not None else "")
                lineas.append(f"{f['mes']}: {f['a']} y {f['b']}, "
                              f"diferencia {f['dif']}{p}")
    return {"variables": datos, "titulos": titulos}, "\n".join(lineas), nombres


def _describir_consola(nombre, p):
    lineas = [f"\n{nombre}."]
    if not p["disponible"]:
        return [*lineas, "Sin predicción: " + p["motivo"]]
    if not p["fresca"]:
        lineas.append("Está apagada o sin enviar datos: la predicción usa el "
                      "pronóstico general corregido con sus lecturas viejas.")
    lineas.append(f"Días de datos usados: {p['dias_datos']}"
                  + (" (muy pocos, poca confianza)." if p["poca_historia"]
                     else "."))
    for var, x in p["variables"].items():
        nombre_var, unidad = predictor.VARIABLES[var][:2]
        if x["error"]:
            lineas.append(f"Error medido de {nombre_var.lower()}: " + ", ".join(
                f"{v} {unidad} a {k}" for k, v in x["error"].items()) + ".")
    for d in p["dias"]:
        lineas.append(f"Día {d['dia'][8:]}: temperatura de {d['min']} a "
                      f"{d['max']} °C" + ("" if d["horas"] >= 20 else
                                          " (solo parte del día)"))
    for i, f in enumerate(p["puntos"], 1):
        # Pocas horas alcanzan para explicar, y con textos largos los modelos
        # gratuitos no terminan a tiempo.
        if i not in (3, 6, 12, 24, 48, 72):
            continue
        partes = [f"{predictor.VARIABLES[v][0].lower()} {f[v]['valor']} "
                  f"{predictor.VARIABLES[v][1]}"
                  for v in predictor.VARS_HORA if f[v]]
        lineas.append(f"En {i} h ({f['t'][11:16]}): " + ", ".join(partes))
    for i, b in enumerate(p["lluvia"]):
        if b["prob"] is not None:
            lineas.append(f"Lluvia de {b['desde'][11:16]} a {b['hasta'][11:16]} "
                          f"(en {i * 6 + 1} a {i * 6 + 6} h): {b['prob']} %")
    lineas += [f"Alerta: {a['titulo']}, {a['detalle']}." for a in p["alertas"]]
    return lineas


def _consolas(q):
    """Predictor de consolas: proximas horas y dias, y una frente a otra."""
    pedidas = q.get("consolas") or []
    if isinstance(pedidas, str):
        pedidas = [c for c in pedidas.split(",") if c]
    pedidas = list(dict.fromkeys(map(str, pedidas)))
    if not 1 <= len(pedidas) <= MAX_CONSOLAS:
        raise Invalido(f"Elige entre 1 y {MAX_CONSOLAS} consolas.")
    todas = {c.pk: c for c in ConsolaAmbient.objects.select_related("estacion")
             .filter(pk__in=pedidas, activa=True, estacion__isnull=False)}
    if len(todas) != len(pedidas):
        raise Invalido("Alguna consola no existe o no tiene datos.")
    salida, lineas, nombres = [], ["Predicción de las próximas 72 horas."], {}
    for i, pk in enumerate(pedidas, 1):
        c = todas[pk]
        lugar = lugar_consola(c)
        p = predictor.predecir_consola(
            c.estacion_id, lugar["latitud"], lugar["longitud"])
        nombres[f"Consola {i}"] = c.nombre
        salida.append({"id": pk, "nombre": c.nombre, **p})
        lineas += _describir_consola(f"Consola {i}", p)
    pares = []
    for i, a in enumerate(pedidas):
        for j in range(i + 1, len(pedidas)):
            b = pedidas[j]
            x = predictor.comparar_consolas(
                todas[a].estacion_id, todas[b].estacion_id,
                salida[i], salida[j])
            if x is None:
                continue
            pares.append({"a": i, "b": j, **x})
            lineas.append(f"\nConsola {i + 1} frente a Consola {j + 1} "
                          "(diferencia = la primera menos la segunda), "
                          f"{x['horas_comunes']} horas medidas a la vez.")
            for var, f in x["variables"].items():
                nombre, unidad = predictor.VARIABLES[var][:2]
                t = []
                if f["dif"] is not None:
                    t.append(f"diferencia medida {f['dif']} {unidad}")
                if f["parecido"] is not None:
                    t.append(f"correlación {f['parecido']}")
                if f["dif_prevista"] is not None:
                    t.append(f"diferencia prevista {f['dif_prevista']} {unidad}")
                if t:
                    lineas.append(f"{nombre}: " + ", ".join(t) + ".")
            if x["aviso"]:
                lineas.append("Aviso: " + x["aviso"])
    return {"consolas": salida, "pares": pares}, "\n".join(lineas), nombres


TIPOS = {"anios": _anios, "comparar": _comparar, "consolas": _consolas}


def _clave(tipo, texto, nombres):
    # Mismos datos, misma respuesta: no se gasta cupo dos veces.
    bruto = json.dumps([tipo, texto, nombres], ensure_ascii=False)
    return hashlib.sha256(bruto.encode()).hexdigest()


def _guardado(a):
    return a and {"respuesta": a.respuesta, "modelo": a.modelo,
                  "cifras_dudosas": a.cifras_dudosas, "enviado": a.enviado,
                  "creado": timezone.localtime(a.creado).isoformat()}


def _error(texto, codigo=400):
    return JsonResponse({"ok": False, "error": texto}, status=codigo)


@require_GET
def api_predictor(request, tipo):
    """GET /api/v1/predictor/<anios|comparar|consolas>/ — los numeros."""
    if tipo not in TIPOS:
        return _error("No existe.", 404)
    try:
        datos, texto, nombres = TIPOS[tipo](request.GET)
    except Invalido as exc:
        return _error(str(exc))
    a = AnalisisIA.objects.filter(clave=_clave(tipo, texto, nombres)).first()
    return JsonResponse({"ok": True, **datos, "envio": texto,
                         "analisis": _guardado(a)})


@require_POST
def api_ia(request):
    """
    POST /api/v1/predictor/ia/ {"tipo": ..., "datos": {...}}

    Los numeros se vuelven a calcular aqui: del navegador solo se acepta que
    se quiere predecir. Solo desde este PC, porque gasta el cupo de la clave.
    """
    if not puede_gestionar(request):
        return _error("La IA solo se consulta desde el PC del servidor.", 403)
    try:
        j = json.loads(request.body)
        tipo, q = j["tipo"], j["datos"]
        if tipo not in TIPOS or not isinstance(q, dict):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return _error("Petición no válida.")
    try:
        _, texto, nombres = TIPOS[tipo](q)
        clave = _clave(tipo, texto, nombres)
        a = AnalisisIA.objects.filter(clave=clave).first()
        if a is None or j.get("rehacer") is True:
            r = ia.explicar(texto, nombres)
            a, _ = AnalisisIA.objects.update_or_create(
                clave=clave, defaults={
                    "tipo": tipo, "enviado": texto, "modelo": r["modelo"],
                    "respuesta": r["respuesta"],
                    "cifras_dudosas": r["cifras_dudosas"],
                    "creado": timezone.now()})
            viejos = AnalisisIA.objects.order_by("-creado").values_list(
                "pk", flat=True)[GUARDADOS:]
            AnalisisIA.objects.filter(pk__in=list(viejos)).delete()
    except Invalido as exc:
        return _error(str(exc))
    except ia.SinIA as exc:
        return _error(str(exc), 503)
    return JsonResponse({"ok": True, "analisis": _guardado(a)})


@require_GET
def pagina(request):
    """GET /predictor/"""
    estaciones = []
    for e in Estacion.objects.filter(codigo__in=ESTACIONES_PRINCIPALES):
        anios = predictor.anios_posibles(e)
        if anios:
            primero = e.lecturas.order_by("timestamp").values_list(
                "timestamp", flat=True).first()
            estaciones.append({
                "codigo": e.codigo, "nombre": e.nombre, "anios": anios,
                "desde": timezone.localtime(primero).year})
    return render(request, "predictor.html", {
        "opciones": {
            "estaciones": estaciones,
            "consolas": [{"id": c.pk, "nombre": c.nombre} for c in
                         ConsolaAmbient.objects.filter(
                             activa=True, estacion__isnull=False)],
            "max_consolas": MAX_CONSOLAS,
            "ia": puede_gestionar(request), "clave": bool(ia.clave())},
        "version_estaticos": version_estaticos()})
