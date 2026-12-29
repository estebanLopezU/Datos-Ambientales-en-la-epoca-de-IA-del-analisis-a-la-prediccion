# -*- coding: utf-8 -*-
"""
El chat del Predictor: la IA (OpenRouter) responde sobre lo que calcula
predictor.py.

Seguridad de los datos:
  * Solo salen promedios y predicciones ya calculados, con nombres genericos
    ("Estación A", "Consola 1"), y la pregunta con esos mismos cambios. Nunca
    lecturas crudas, IP, identificadores ni ubicacion. Los nombres reales se
    vuelven a poner aqui, en este equipo.
  * Se exige a OpenRouter (data_collection=deny) usar solo proveedores que no
    guardan ni usan lo enviado. Si no hay ninguno, no hay respuesta: esa
    condicion no se relaja.
  * La clave vive en .env.openrouter, fuera de git y de Vercel.

La IA no calcula: si menciona una cifra que no se le dio, se avisa a quien lee.
"""
import json
import logging
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.request

from django.conf import settings

log = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
ARCHIVO_CLAVE = settings.BASE_DIR / ".env.openrouter"
# Todos gratis. Los rapidos contestan en 1 o 2 segundos pero casi siempre estan
# llenos; los lentos tardan 1 o 2 minutos. Compiten: ver conversar().
RAPIDOS = ("google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free",
           "z-ai/glm-5.3:free")
LENTOS = ("recursive/flint-v1.1:free", "openrouter/free")
PIENSAN = ("z-ai/", "recursive/")   # se les pide pensar poco, para ir rapido
SILENCIO_S = 30             # sin recibir nada: se da por caido
TIEMPO_S = 150              # limite de toda la respuesta
RONDA_S = 4                 # cada cuanto se vuelve a los rapidos llenos
TURNOS = 4                  # preguntas anteriores que recuerda

SISTEMA = """Eres el asistente de clima de unas estaciones meteorológicas. \
Respondes a profesores universitarios en español claro. El lugar tiene clima \
de montaña tropical: no hay verano ni invierno, sino meses más o menos \
lluviosos.
Reglas:
- Responde justo lo que preguntan, en 2 a 5 frases, sin rodeos. Texto simple, \
sin títulos, tablas ni asteriscos; si hace falta una lista, usa guiones.
- Usa solo las cifras de los DATOS y no calcules otras nuevas. Si algo no \
está en los DATOS, di que no lo tienes y que se puede ver en las páginas \
Historial y Comparar.
- Distingue lo medido de lo previsto. Si el margen es grande o hay pocos \
datos, dilo.
- No inventes causas ni fenómenos que no estén en los DATOS.
- Escribe los nombres tal como vienen (Estación A, Consola 1), los meses \
completos (noviembre) y los decimales con coma.
- Si preguntan algo que no es del clima o de estos datos, di amablemente que \
solo ayudas con eso."""


class SinIA(Exception):
    """No hubo respuesta; el texto se le muestra a la persona."""


def _ajustes():
    datos = {}
    try:
        for linea in ARCHIVO_CLAVE.read_text(encoding="utf-8-sig").splitlines():
            k, igual, v = linea.partition("=")
            if igual and not k.lstrip().startswith("#"):
                datos[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return datos


def clave():
    if settings.SOLO_LECTURA:
        return ""
    return (os.environ.get("OPENROUTER_API_KEY", "").strip()
            or _ajustes().get("OPENROUTER_API_KEY", ""))


def rapidos():
    """Los de OPENROUTER_MODELOS (separados por coma) y despues los gratis."""
    propios = (os.environ.get("OPENROUTER_MODELOS")
               or _ajustes().get("OPENROUTER_MODELOS", ""))
    lista = [m.strip() for m in propios.split(",") if m.strip()]
    return list(dict.fromkeys([*lista, *RAPIDOS]))


def _transmitir(modelo, mensajes, llave):
    """
    Entrega (texto acumulado, modelo usado) por cada linea que llega; el texto
    va vacio mientras el modelo piensa.
    """
    cuerpo = {
        "model": modelo, "temperature": 0.3, "max_tokens": 4000,
        "messages": mensajes, "stream": True,
        "provider": {"data_collection": "deny"},
    }
    if modelo.startswith(PIENSAN):
        cuerpo["reasoning"] = {"effort": "low"}
    req = urllib.request.Request(
        URL, json.dumps(cuerpo).encode(), {
            "Authorization": f"Bearer {llave}",
            "Content-Type": "application/json",
            "User-Agent": "est-campus-unal/1.0"})
    fin, texto, usado = time.monotonic() + TIEMPO_S, "", modelo
    with urllib.request.urlopen(req, timeout=SILENCIO_S) as r:
        for linea in r:
            if time.monotonic() > fin:
                raise TimeoutError
            if not linea.startswith(b"data: {"):
                yield texto, usado
                continue
            j = json.loads(linea[6:])
            opcion = (j.get("choices") or [{}])[0]
            error = j.get("error") or opcion.get("error")
            if error:
                raise ValueError(f"error {error.get('code')}")
            usado = j.get("model") or usado
            trozo = (opcion.get("delta") or {}).get("content")
            texto += trozo or ""
            yield texto, usado
    if not texto.strip():
        raise ValueError("respuesta vacia")


def limpiar(texto):
    """Sin restos de formato: la pagina muestra texto simple."""
    texto = re.sub(r"<think>.*?(</think>|$)", "", texto, flags=re.S)
    texto = re.sub(r"\*\*|__|`", "", texto)
    texto = re.sub(r"^#+\s*", "", texto, flags=re.M)
    return re.sub(r"^\* ", "- ", texto, flags=re.M).strip()


def _fatal(exc):
    """El mensaje si no tiene sentido probar mas modelos, o None."""
    if not isinstance(exc, urllib.error.HTTPError):
        return None
    if exc.code == 401:
        return ("OpenRouter no aceptó la clave. Cámbiala con: "
                "python manage.py clave_ia")
    if exc.code == 429 and "per-day" in exc.read().decode("utf-8", "replace"):
        return ("Se acabó el cupo gratuito de hoy en OpenRouter. Vuelve "
                "mañana; los números de la página siguen funcionando.")
    return None


def conversar(mensajes):
    """
    Entrega (texto acumulado, modelo). Lanza SinIA si no se pudo.

    Primero se prueban los rapidos. Si estan llenos, empieza a pensar un lento
    y mientras tanto se vuelve a los rapidos cada pocos segundos: contesta el
    primero que tenga algo que decir. Un intento rechazado no gasta cupo.
    """
    llave = clave()
    if not llave:
        raise SinIA("Falta la clave de OpenRouter. En este PC ejecuta: "
                    "python manage.py clave_ia")
    mensajes = [{"role": "system", "content": SISTEMA}, *mensajes]
    # Fija para los hilos, aunque terminen despues que esta funcion.
    transmitir = _transmitir
    cola, parar, primera = queue.Queue(), threading.Event(), threading.Event()
    listo = threading.Event()               # un rapido ya contesto entero
    lista_rapida, espera = rapidos(), RONDA_S

    def intentar(modelo):
        """True si contesto entero; False si puede volver a intentarse."""
        try:
            for texto, usado in transmitir(modelo, mensajes, llave):
                if parar.is_set():
                    return True
                if texto.strip():
                    cola.put(("texto", modelo, (limpiar(texto), usado)))
            cola.put(("fin", modelo, None))
            return True
        except (OSError, ValueError, KeyError, IndexError, TypeError,
                AttributeError) as exc:
            codigo = getattr(exc, "code", "")
            log.info("IA %s: %s %s", modelo, type(exc).__name__, codigo)
            grave = _fatal(exc)
            cola.put(("grave", modelo, grave) if grave
                     else ("fallo", modelo, None))
            return False if codigo == 429 else None     # None: no insistir

    def hilo_rapido():
        quedan = list(lista_rapida)
        while quedan and not parar.is_set():
            for modelo in list(quedan):
                if parar.is_set():
                    break
                r = intentar(modelo)
                if r:
                    listo.set()
                    primera.set()
                    return
                if r is None:
                    quedan.remove(modelo)
            primera.set()
            parar.wait(espera)
        cola.put(("sale", "", None))

    def hilo_lento():
        primera.wait()
        for modelo in LENTOS:
            if listo.is_set() or parar.is_set() or intentar(modelo):
                return
        cola.put(("sale", "", None))

    for f in (hilo_rapido, hilo_lento):
        threading.Thread(target=f, daemon=True).start()
    limite, gana, fuera = time.monotonic() + TIEMPO_S, None, 0
    try:
        while fuera < 2:
            try:
                que, modelo, dato = cola.get(
                    timeout=max(0, limite - time.monotonic()))
            except queue.Empty:
                break
            if que == "texto" and gana in (None, modelo):
                gana = modelo
                yield dato
            elif que == "fin" and gana == modelo:
                return
            elif que == "fallo" and gana == modelo:
                gana = None             # se corto a medias: sigue otro
            elif que == "grave" and gana is None:
                raise SinIA(dato)
            elif que == "sale":
                fuera += 1
    finally:
        parar.set()
        primera.set()
    raise SinIA("Los modelos gratuitos están llenos en este momento. Intenta "
                "en un minuto; los números de la página siguen funcionando.")


# ---------- cifras ----------

_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")


def _numeros(texto):
    salida = set()
    for n in _NUMERO.findall(texto):
        # "1.306,8" y "1306.8" son lo mismo; "1.306" puede ser mil o uno.
        for x in (n.replace(".", "").replace(",", "."), n.replace(",", "."),
                  n.replace(",", "")):
            try:
                salida.add(float(x))
            except ValueError:
                pass
    return salida


def cifras_inventadas(respuesta, enviado):
    """Numeros de la respuesta que no estan en lo enviado, ni redondeados."""
    dados = _numeros(enviado)
    dados |= {float(round(x, d)) for x in dados for d in (0, 1)}
    # Hacia arriba en el .5, que es como redondea la gente.
    dados |= {float(int(x + 0.5)) for x in dados}
    raras = []
    for n in _NUMERO.findall(respuesta):
        # Horas, dias y cantidades pequenas se usan al hablar.
        if not _numeros(n) & dados and not (n.isdigit() and int(n) <= 31):
            raras.append(n)
    return list(dict.fromkeys(raras))


# ---------- nombres ----------

_PRIVADO = (
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[correo]"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "[IP]"),
    (re.compile(r"\b\d{7,}\b"), "[número]"),
    (re.compile(r"\b(?:universidad nacional(?: de colombia)?|unal|manizales)\b",
                re.I), "la zona"),
)


class Nombres:
    """Cambia los nombres reales por genericos al salir, y al reves al volver."""

    def __init__(self, reales, alias=()):
        """reales: {generico: real}; alias: [(otra forma de decirlo, generico)]"""
        self.reales = reales
        pares = [(r, g) for g, r in reales.items()] + list(alias)
        # Los largos primero: "La Nubia" antes que "Nubia".
        self._salida = [
            (re.compile(rf"(?<!\w){re.escape(a)}(?!\w)", re.I), g)
            for a, g in sorted(pares, key=lambda p: -len(p[0])) if a.strip()]
        self._vuelta = [
            (re.compile(rf"(?<!\w){re.escape(g)}(?!\w)", re.I), r)
            for g, r in reales.items()]

    def ocultar(self, texto):
        for patron, nuevo in (*_PRIVADO, *self._salida):
            texto = patron.sub(lambda _, n=nuevo: n, texto)
        return texto

    def mostrar(self, texto):
        # En una sola pasada: un nombre real podria parecerse a un generico.
        marcas = {}
        for i, (patron, real) in enumerate(self._vuelta):
            marcas[f"\0{i}\0"] = real
            texto = patron.sub(f"\0{i}\0", texto)
        for marca, real in marcas.items():
            texto = texto.replace(marca, real)
        return texto
