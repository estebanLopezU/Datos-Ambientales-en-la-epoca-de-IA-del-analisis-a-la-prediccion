# -*- coding: utf-8 -*-
"""
La IA (OpenRouter) que explica las predicciones de predictor.py.

Seguridad de los datos:
  * Solo salen promedios y predicciones ya calculados, con nombres genericos
    ("Estación A", "Consola 1"). Nunca lecturas, nombres, IP, identificadores
    ni ubicacion. Los nombres reales se vuelven a poner aqui, en este equipo.
  * Se exige a OpenRouter (data_collection=deny) usar solo proveedores que no
    guardan ni usan lo enviado. Si no hay ninguno, no hay respuesta: esa
    condicion no se relaja.
  * La clave vive en .env.openrouter, fuera de git y de Vercel.

La IA no pone numeros: si menciona alguno que no se le dio, se prueba otro
modelo, y si todos fallan en eso se avisa a quien lee.
"""
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request

from django.conf import settings
from django.core.cache import cache

log = logging.getLogger(__name__)

URL = "https://openrouter.ai/api/v1/chat/completions"
ARCHIVO_CLAVE = settings.BASE_DIR / ".env.openrouter"
# Todos gratis. Si uno falla o agota su cupo se pasa solo al siguiente; el
# ultimo es el selector de OpenRouter, que busca cualquier gratuito libre.
MODELOS = ("z-ai/glm-5.3:free", "recursive/flint-v1.1:free",
           "google/gemma-4-31b-it:free", "google/gemma-4-26b-a4b-it:free",
           "openrouter/free")
TIEMPO_S = 300              # los gratuitos piensan entre 1 y 4 minutos
TOTAL_S = 300               # pasado esto no se empieza con otro modelo
DESCANSO_S = 300            # un modelo que fallo no se intenta por 5 minutos
MAX_RESPUESTAS = 3          # cuantas se piden buscando una sin cifras raras

SISTEMA = """Eres un meteorólogo que explica predicciones a profesores \
universitarios en español claro y breve. El lugar tiene clima de montaña \
tropical: no hay estaciones como verano o invierno, sino meses más o menos \
lluviosos.
Reglas:
- Los números ya están calculados. No inventes ni calcules cifras nuevas: usa \
solo las que aparecen en los datos, o describe sin cifras.
- Di qué podría pasar y qué tan seguro es, según los márgenes y los errores.
- Si los datos son pocos o el margen es grande, dilo.
- No inventes causas, fenómenos (como El Niño) ni eventos que no estén en los \
datos.
- Escribe los nombres tal como vienen (Estación A, Consola 1).
Responde solo con un objeto JSON con esta forma exacta:
{"resumen": "2 o 3 frases", "escenarios": [{"cuando": "texto corto", \
"que": "una frase", "probabilidad": "alta|media|baja"}], "comparacion": \
"1 a 3 frases, o vacío si no hay nada que comparar", "recomendaciones": \
["una frase"], "confianza": "alta|media|baja", "por_que": "una frase"}
Máximo 3 escenarios y 2 recomendaciones. Responde directo, sin pensarlo mucho."""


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


def modelos():
    """Los de OPENROUTER_MODELOS (separados por coma) y despues los gratis."""
    propios = (os.environ.get("OPENROUTER_MODELOS")
               or _ajustes().get("OPENROUTER_MODELOS", ""))
    lista = [m.strip() for m in propios.split(",") if m.strip()]
    return list(dict.fromkeys([*lista, *MODELOS]))


def _llamar(modelo, texto, llave):
    cuerpo = {
        "model": modelo, "temperature": 0.3, "max_tokens": 16000,
        "reasoning": {"effort": "low"},
        "messages": [{"role": "system", "content": SISTEMA},
                     {"role": "user", "content": texto}],
        "response_format": {"type": "json_object"},
        "provider": {"data_collection": "deny"},
    }
    req = urllib.request.Request(
        URL, json.dumps(cuerpo).encode(), {
            "Authorization": f"Bearer {llave}",
            "Content-Type": "application/json",
            "User-Agent": "est-campus-unal/1.0"})
    fin = time.monotonic() + TIEMPO_S
    with urllib.request.urlopen(req, timeout=TIEMPO_S) as r:
        # OpenRouter manda espacios mientras el modelo piensa: sin un limite
        # total, la espera no terminaria nunca.
        partes = []
        while parte := r.read1(65536):
            partes.append(parte)
            if time.monotonic() > fin:
                raise TimeoutError
    j = json.loads(b"".join(partes))
    error = j.get("error") or j["choices"][0].get("error")
    if error:
        raise ValueError(f"error {error.get('code')}")
    return j["choices"][0]["message"]["content"], j.get("model") or modelo


def _texto(v, largo):
    if not isinstance(v, str):
        raise ValueError("falta un texto")
    return " ".join(v.split())[:largo]


def _nivel(v):
    v = str(v).strip().lower()
    return v if v in ("alta", "media", "baja") else "media"


def interpretar(contenido):
    """Respuesta del modelo -> diccionario limpio. ValueError si no sirve."""
    m = re.search(r"\{.*\}", contenido or "", re.S)
    if not m:
        raise ValueError("no es JSON")
    j = json.loads(m.group())
    r = {"resumen": _texto(j.get("resumen"), 900),
         "comparacion": _texto(j.get("comparacion") or "", 600),
         "confianza": _nivel(j.get("confianza")),
         "por_que": _texto(j.get("por_que") or "", 400),
         "escenarios": [
             {"cuando": _texto(e.get("cuando"), 80),
              "que": _texto(e.get("que"), 300),
              "probabilidad": _nivel(e.get("probabilidad"))}
             for e in (j.get("escenarios") or [])[:4]],
         "recomendaciones": [
             _texto(x, 300) for x in (j.get("recomendaciones") or [])[:3]]}
    if len(r["resumen"]) < 20:
        raise ValueError("resumen vacio")
    return r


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
    textos = [respuesta["resumen"], respuesta["comparacion"],
              respuesta["por_que"], *respuesta["recomendaciones"],
              *(e["cuando"] + " " + e["que"] for e in respuesta["escenarios"])]
    raras = []
    for n in _NUMERO.findall(" ".join(textos)):
        valores = _numeros(n)
        # Horas, dias y cantidades pequenas se usan al hablar.
        if not valores & dados and not (n.isdigit() and int(n) <= 24):
            raras.append(n)
    return list(dict.fromkeys(raras))


def _con_nombres(valor, nombres):
    """Vuelve a poner los nombres reales, ya en este equipo."""
    if isinstance(valor, str):
        for generico, real in nombres.items():
            valor = re.sub(rf"\b{re.escape(generico)}\b", lambda _: real,
                           valor, flags=re.I)
        return valor
    if isinstance(valor, list):
        return [_con_nombres(v, nombres) for v in valor]
    if isinstance(valor, dict):
        return {k: _con_nombres(v, nombres) for k, v in valor.items()}
    return valor


def explicar(texto, nombres):
    """
    Pide la explicacion de `texto` (ya anonimo). Prueba modelo por modelo.

    -> {"respuesta", "modelo", "cifras_dudosas"}. Lanza SinIA si no se pudo.
    """
    llave = clave()
    if not llave:
        raise SinIA("Falta la clave de OpenRouter. En este PC ejecuta: "
                    "python manage.py clave_ia")
    # Ultima barrera: si un nombre real se colo en el texto, no sale.
    for real in nombres.values():
        if re.search(rf"\b{re.escape(real)}\b", texto, re.I):
            log.error("un nombre real iba a salir hacia la IA; se detuvo")
            raise SinIA("No se envió nada: los datos no quedaron anónimos.")
    mejor, respuestas = None, 0
    fin = time.monotonic() + TOTAL_S
    for modelo in modelos():
        pausa = f"ia:pausa:{modelo}"
        if cache.get(pausa):
            continue
        if time.monotonic() > fin:
            break
        try:
            contenido, usado = _llamar(modelo, texto, llave)
            r = interpretar(contenido)
        except urllib.error.HTTPError as exc:
            log.warning("IA %s: HTTP %s", modelo, exc.code)
            if exc.code == 401:
                raise SinIA("OpenRouter no aceptó la clave. Cámbiala con: "
                            "python manage.py clave_ia") from None
            cache.set(pausa, True, DESCANSO_S)
            continue
        except (OSError, ValueError, KeyError, IndexError, TypeError,
                AttributeError) as exc:
            log.warning("IA %s: %s", modelo, type(exc).__name__)
            cache.set(pausa, True, 60)
            continue
        respuestas += 1
        raras = cifras_inventadas(r, texto)
        if mejor is None or len(raras) < len(mejor["cifras_dudosas"]):
            mejor = {"respuesta": r, "modelo": usado, "cifras_dudosas": raras}
        if not raras or respuestas >= MAX_RESPUESTAS:
            break
    if mejor is None:
        raise SinIA("Ningún modelo gratuito respondió ahora (cupo agotado o "
                    "saturados). Los números de arriba siguen siendo válidos; "
                    "intenta en unos minutos.")
    mejor["respuesta"] = _con_nombres(mejor["respuesta"], nombres)
    return mejor
