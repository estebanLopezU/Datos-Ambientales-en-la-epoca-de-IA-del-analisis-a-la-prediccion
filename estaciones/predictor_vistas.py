# -*- coding: utf-8 -*-
"""
Pagina /predictor/ y su API. Los numeros se ven en todas partes; el chat, solo en
este PC o por el enlace de compartir_en_vivo.ps1 -Chat (ver urls.py).
"""
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from . import ia, predictor, privacidad
from .api.ambient_gestion import puede_gestionar
from .api.ambient_vistas import lugar_consola
from .comparar import Invalido
from .estaticos import version_estaticos
from .models import ConsolaAmbient, ConversacionIA, Estacion, MensajeIA
from .views import ESTACIONES_PRINCIPALES

log = logging.getLogger(__name__)

MAX_CONSOLAS = 4
GUARDADAS = 200             # conversaciones que se conservan
MAX_PREGUNTA = 500
COOKIE = "visitante"
_TURNO = threading.BoundedSemaphore(8)     # respuestas a la vez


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


def _error(texto, codigo=400):
    return JsonResponse({"ok": False, "error": texto}, status=codigo)


@require_GET
def api_predictor(request, tipo):
    """GET /api/v1/predictor/<anios|comparar|consolas>/ — los numeros."""
    if tipo not in TIPOS:
        return _error("No existe.", 404)
    try:
        datos, _, _ = TIPOS[tipo](request.GET)
    except Invalido as exc:
        return _error(str(exc))
    return JsonResponse({"ok": True, **datos})


# ---------- chat ----------

def _del_chat(vista):
    """
    Pone request.visitante: "" en este PC, o el navegador que entro por el
    enlace compartido. Cada quien ve solo sus conversaciones.
    """
    @wraps(vista)
    def envoltura(request):
        if puede_gestionar(request):
            request.visitante = ""
        elif settings.CHAT_ABIERTO:
            request.visitante = request.get_signed_cookie(COOKIE, default="")
            if not request.visitante:
                return _error("Recarga la página para usar el chat.", 403)
        else:
            return _error("La IA solo se consulta desde el PC del servidor.", 403)
        return vista(request)
    return envoltura


def _nombres(reales):
    """
    Los genericos de esta prediccion y ademas los de todo lo demas que exista:
    la pregunta puede nombrar cualquier estacion o consola.
    """
    reales, alias = dict(reales), []
    letras = iter("ABCDEFGH")
    estaciones = Estacion.objects.filter(codigo__in=ESTACIONES_PRINCIPALES)
    for e in estaciones:
        while e.nombre not in reales.values():
            reales.setdefault(f"Estación {next(letras)}", e.nombre)
        generico = next(g for g, r in reales.items() if r == e.nombre)
        # "Nubia" por "La Nubia"; "Palogrande" por "Palogrande-Postgrados".
        alias += [(p, generico) for p in re.split(
            r"[\s-]+", e.nombre) if len(p) > 4]
    n = 1
    for c in ConsolaAmbient.objects.all():
        generico = next((g for g, r in reales.items()
                         if r == c.nombre and g.startswith("Consola")), None)
        if generico is None:
            while f"Consola {n}" in reales:
                n += 1
            generico = f"Consola {n}"
            reales[generico] = c.nombre
        alias.append((c.pk, generico))
    return privacidad.Nombres(reales, alias)


def _contexto(tipo, q, pregunta):
    """
    -> (datos en texto anonimo, Nombres). pregunta trae tambien la anterior:
    "¿y en marzo?" necesita el anio que se dijo antes.
    """
    bruto = json.dumps([tipo, q], sort_keys=True).encode()
    guardado = f"chat:{hashlib.sha256(bruto).hexdigest()}"
    base = cache.get(guardado)
    if base is None:
        base = TIPOS[tipo](q)[1:]
        cache.set(guardado, base, 120)       # preguntas seguidas: al instante
    texto, reales = base
    nombres = _nombres(reales)
    oculta = nombres.ocultar(pregunta)
    temas = predictor.temas(pregunta)
    if temas and tipo != "consolas":
        # Cada variable es un parrafo: quedan el titulo y las que se preguntan.
        titulo, *partes = texto.split("\n\n")
        texto = "\n\n".join([titulo, *(p for p in partes if any(
            p.startswith(predictor.VARIABLES[v][0]) for v in temas))])
    # En consolas la historia larga solo se manda si la pregunta la necesita.
    if tipo != "consolas" or re.search(
            r"(19|20)\d\d|años?\b|hist[oó]r|Estación", oculta, re.I):
        todas = [(e, nombres.ocultar(e.nombre)) for e in Estacion.objects.filter(
            codigo__in=ESTACIONES_PRINCIPALES)]
        # Si nombra una estacion, solo esa; si no, la que esta en pantalla.
        dichas = [x for x in todas if x[1] in oculta] or [
            x for x in todas if x[1] in texto] or todas
        for e, generico in dichas:
            texto += "\n" + predictor.historia(e, generico, pregunta)
    ahora = timezone.localtime()
    return f"Hoy es {ahora:%Y-%m-%d} y son las {ahora:%H:%M}.\n{texto}", nombres


def _mensaje(m):
    return {"id": m.pk, "tipo": m.tipo, "consulta": m.consulta,
            "pregunta": m.pregunta, "respuesta": m.respuesta,
            "enviado": m.enviado, "cifras_dudosas": m.cifras_dudosas,
            "modelo": m.modelo,
            "creado": timezone.localtime(m.creado).isoformat()}


@require_POST
@_del_chat
def api_ia(request):
    """
    POST /api/v1/predictor/ia/
    {"tipo", "datos": {...}, "pregunta", "conversacion": id o null,
     "nvidia": true solo si se marco la casilla}

    Responde un JSON por linea: {"texto": lo que va} varias veces y al final
    {"fin": mensaje, "conversacion": id} o {"error": ...}. Del navegador solo
    se acepta que se mira y que se pregunta; los datos se arman aqui.
    """
    try:
        j = json.loads(request.body)
        tipo, pregunta = j["tipo"], " ".join(j["pregunta"].split())
        q = {k: v for k, v in j["datos"].items()
             if k in ("estacion", "anio", "contra", "consolas")}
        if tipo not in TIPOS:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        return _error("Petición no válida.")
    if not 1 <= len(pregunta) <= MAX_PREGUNTA:
        return _error(f"Escribe una pregunta de hasta {MAX_PREGUNTA} letras.")
    charla = None
    if j.get("conversacion") is not None:
        charla = ConversacionIA.objects.filter(
            pk=j["conversacion"] if isinstance(j["conversacion"], int)
            else None, visitante=request.visitante).first()
        if charla is None:
            return _error("Esa conversación ya no existe.", 404)
    previos = list(charla.mensajes.order_by("-id")[:ia.TURNOS]) if charla else []
    try:
        datos, nombres = _contexto(tipo, q, " ".join(
            [m.pregunta for m in previos[:1]] + [pregunta]))
    except Invalido as exc:
        return _error(str(exc))
    mensajes = []
    for m in reversed(previos):
        mensajes += [
            {"role": "user", "content": nombres.proteger(m.pregunta)[0]},
            {"role": "assistant", "content": nombres.ocultar(m.respuesta[:1500])}]
    limpia, ocultos = nombres.proteger(pregunta)
    mensajes.append({"role": "user", "content":
                     f"DATOS\n{datos}\n\nPREGUNTA\n{limpia}"})
    enviado = "\n\n".join(m["content"] for m in mensajes)
    if nombres.fuga(enviado):               # ultima barrera: no sale nada
        log.error("un dato privado iba a salir hacia la IA; se detuvo")
        return _error("No se envió nada: quedaba un dato privado en el texto. "
                      "Escribe la pregunta de otra forma.")

    def linea(**x):
        return json.dumps(x, ensure_ascii=False) + "\n"

    def responder():
        texto = modelo = ""
        ultimo = 0.0
        if ocultos:
            yield linea(ocultos=ocultos)
        # Cada respuesta ocupa un hilo del servidor: que queden para la pagina.
        if not _TURNO.acquire(blocking=False):
            yield linea(error="Hay varias personas preguntando. Intenta en unos "
                              "segundos.")
            return
        try:
            for parte in ia.conversar(mensajes, nvidia=(
                    j.get("nvidia") is True and not request.visitante)):
                if parte is None:
                    yield linea(espera=True)
                    continue
                texto, modelo = parte
                if time.monotonic() - ultimo > 0.08:
                    ultimo = time.monotonic()
                    yield linea(texto=nombres.mostrar(texto))
        except ia.SinIA as exc:
            yield linea(error=str(exc))
            return
        finally:
            _TURNO.release()
        ahora = timezone.now()
        c = charla or ConversacionIA(
            titulo=pregunta[:80], visitante=request.visitante)
        c.actualizado = ahora
        c.save()
        m = MensajeIA.objects.create(
            conversacion=c, tipo=tipo, consulta=q, pregunta=pregunta,
            respuesta=nombres.mostrar(texto), enviado=enviado, modelo=modelo,
            cifras_dudosas=ia.cifras_inventadas(texto, enviado), creado=ahora)
        viejas = ConversacionIA.objects.filter(
            visitante=request.visitante).values_list("pk", flat=True)[GUARDADAS:]
        ConversacionIA.objects.filter(pk__in=list(viejas)).delete()
        yield linea(fin=_mensaje(m), conversacion=c.pk)

    r = StreamingHttpResponse(responder(), content_type="application/x-ndjson")
    r["Cache-Control"] = "no-store"
    r["X-Accel-Buffering"] = "no"            # detras de nginx, sin acumular
    return r


@require_GET
@_del_chat
def api_historial_ia(request):
    """GET /api/v1/predictor/ia/historial/ (todas) o ?id=N (sus mensajes)"""
    pk = request.GET.get("id")
    if pk is None:
        return JsonResponse({"ok": True, "conversaciones": [
            {"id": c.pk, "titulo": c.titulo,
             "actualizado": timezone.localtime(c.actualizado).isoformat()}
            for c in ConversacionIA.objects.filter(
                visitante=request.visitante)]})
    c = ConversacionIA.objects.filter(
        pk=pk, visitante=request.visitante).first() if pk.isdecimal() else None
    if c is None:
        return _error("Esa conversación ya no existe.", 404)
    return JsonResponse({"ok": True, "id": c.pk, "mensajes": [
        _mensaje(m) for m in c.mensajes.all()]})


@require_POST
@_del_chat
def api_borrar_ia(request):
    """POST /api/v1/predictor/ia/borrar/ {"id": N}"""
    try:
        pk = int(json.loads(request.body)["id"])
    except (ValueError, KeyError, TypeError):
        return _error("Petición no válida.")
    ConversacionIA.objects.filter(
        pk=pk, visitante=request.visitante).delete()
    return JsonResponse({"ok": True})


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
    dueno, chat = puede_gestionar(request), settings.CHAT_ABIERTO
    r = render(request, "predictor.html", {
        # En la pagina publica no hay chat: ni se menciona.
        "chat": chat or not settings.SOLO_LECTURA, "compartido": chat,
        "opciones": {
            "estaciones": estaciones,
            "consolas": [{"id": c.pk, "nombre": c.nombre} for c in
                         ConsolaAmbient.objects.filter(
                             activa=True, estacion__isnull=False)],
            "max_consolas": MAX_CONSOLAS, "max_pregunta": MAX_PREGUNTA,
            "ia": dueno or chat, "clave": bool(ia.clave()),
            "nvidia": dueno and bool(ia.clave("NVIDIA_API_KEY"))},
        "version_estaticos": version_estaticos()})
    if chat and not request.get_signed_cookie(COOKIE, default=""):
        r.set_signed_cookie(COOKIE, secrets.token_hex(16), max_age=30 * 86400,
                            httponly=True, secure=True, samesite="Lax")
    return r
