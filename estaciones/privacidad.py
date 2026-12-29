# -*- coding: utf-8 -*-
"""
Lo privado no sale de este equipo.

Todo lo que se le manda a una IA pasa antes por aqui: los nombres de estaciones
y consolas se cambian por genericos, y de la pregunta se quitan los datos
personales (personas, correos, telefonos, documentos, direcciones, claves, IP,
enlaces y ubicacion). La respuesta recupera los nombres aqui, y la charla se
guarda solo en la base de este equipo.

Limite conocido: un nombre de persona poco comun, escrito en minuscula y sin
nada que lo anuncie ("dile a yurleidy"), no se puede distinguir de otra palabra.
"""
import getpass
import re
import socket
import unicodedata

_I = re.IGNORECASE

# Formas que nunca hacen falta para hablar del clima.
_SEGUROS = (
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "correo"),
    (re.compile(r"(?:https?://|www\.)\S+", _I), "enlace"),
    (re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", _I), "equipo"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "IP"),
    (re.compile(r"\b(?=[\w-]*\d)(?=[\w-]*[a-z])[\w-]{20,}\b", _I), "clave"),
    (re.compile(r"-?\b\d{1,3}[.,]\d{4,}\b"), "ubicación"),
    (re.compile(r"\b\d{7,}\b"), "número"),
)
_FRASES = (
    (re.compile(r"\b(contrase[ñn]a|password|clave|token|usuario)"
                r"(\s+(?:es|son)\s+|\s*[:=]\s*)\S+", _I), r"\1\2[clave]", "clave"),
    (re.compile(r"\b(?:calle|carrera|cra|cll|kra|avenida|av|transversal|"
                r"diagonal|manzana|vereda|barrio)\.?\s+(?:\d+\s*[a-z]?\b"
                r"(?:\s*(?:#|no\.?|n[°º])?\s*\d+\s*[a-z]?\b)?(?:\s*-\s*\d+)?"
                r"|(?-i:[A-ZÁÉÍÓÚÑ])\w+(?:\s+(?-i:[A-ZÁÉÍÓÚÑ])\w+)*)", _I),
     "[dirección]", "dirección"),
    (re.compile(r"\b(?:universidad nacional(?: de colombia)?|unal|manizales|"
                r"caldas|colombia|villamar[ií]a)\b", _I), "la zona", "lugar"),
)
_TELEFONO = re.compile(r"(?<![\w.,])\+?\(?\d[\d\s().-]{5,}\d(?![\w,])")
_ANIO = re.compile(r"(?:19|20)\d\d")
_FECHA = re.compile(r"\d{1,2}[-./ ]\d{1,2}[-./ ](?:19|20)?\d\d|"
                    r"(?:19|20)\d\d[-./ ]\d{1,2}(?:[-./ ]\d{1,2})?")

_MAY = r"[A-ZÁÉÍÓÚÑ][a-záéíóúüñ]+"
# "me llamo juan perez": tras decirlo, aunque vaya en minuscula.
_PRESENTA = re.compile(
    r"\b(me llamo|mi nombre es|se llama|atentamente|att)\b[:,]?\s+"
    r"([\wáéíóúüñ]+(?:\s+(?!y\b|de\b|en\b|que\b|quiero\b|para\b)"
    r"[\wáéíóúüñ]+)?)", _I)
_TITULO = re.compile(
    r"\b(profesora?|profe|docente|doctora?|dra?|ingeniero|ingeniera|ing|"
    r"señora?|sra?|don|doña|estudiante|alumn[oa]|decan[oa]|rectora?)\.?\s+"
    rf"({_MAY}(?:\s+{_MAY})*)", _I)
_MAYUSCULAS = re.compile(rf"\b{_MAY}(?:\s+(?:(?:de|del|la|los)\s+)*{_MAY})*")

# Nombres de pila comunes, para verlos en minuscula o al empezar la frase. No
# estan los que tambien son palabras del clima o de todos los dias (sol, luz,
# mar, rosa, angel, victoria, franco...).
_DE_PILA = frozenset("""
adriana alberto alejandra alejandro alfonso alfredo alicia alvaro amparo ana
andrea andres antonio armando arturo beatriz bernardo camila camilo carlos
carmen carolina catalina cecilia cesar claudia cristian cristina daniel daniela
david diana diego eduardo elena enrique ernesto esteban esther eugenia fabian
felipe fernanda fernando francisco gabriel gabriela german gilberto gloria
gonzalo guillermo gustavo hector henry hernan hugo ignacio ines isabel ivan
jaime javier jennifer jesus jhon john jorge jose juan juana juliana julian laura
leonardo leticia liliana lina lorena lucia luis luisa manuel manuela marcela
marcos margarita maria mariana mario marta martha martin mateo mauricio melissa
miguel miriam monica natalia nelson nicolas nubia olga orlando oscar pablo paola
patricia paula pedro rafael ramiro ramon raul ricardo roberto rocio rodrigo ruben
samuel sandra santiago sara sebastian sergio silvia sofia susana tatiana teresa
tomas valentina veronica vicente victor viviana william yolanda
""".split())
# Con mayuscula en medio de la frase, pero no son personas.
_NO_SON = frozenset("""
enero febrero marzo abril mayo junio julio agosto septiembre setiembre octubre
noviembre diciembre lunes martes miercoles jueves viernes sabado domingo
estacion consola niño niña historial comparar predictor open meteo excel
celsius fahrenheit el las un una y o en navidad semana santa año datos
""".replace("niño niña", "nino nina").replace("año", "ano").split())


def _plano(p):
    return "".join(c for c in unicodedata.normalize("NFD", p.lower())
                   if not unicodedata.combining(c))


def _de_este_pc():
    """El usuario y el nombre del equipo: suelen ser el nombre de la persona."""
    try:
        return {_plano(x) for x in (getpass.getuser(), socket.gethostname())
                if len(x) > 3}
    except Exception:                       # un servicio sin usuario
        return set()


def personales(texto):
    """-> (texto sin datos personales, lista de que clases se ocultaron)"""
    vistos = []

    def tapar(que, reemplazo=None):
        def f(m):
            vistos.append(que)
            return m.expand(reemplazo) if reemplazo else f"[{que}]"
        return f

    for patron, que in _SEGUROS:
        texto = patron.sub(tapar(que), texto)
    for patron, nuevo, que in _FRASES:
        texto = patron.sub(tapar(que, nuevo), texto)

    def telefono(m):
        t = m.group().strip()
        grupos = re.findall(r"\d+", t)
        if sum(map(len, grupos)) < 7 or _FECHA.fullmatch(t) \
                or all(_ANIO.fullmatch(g) for g in grupos):
            return m.group()                # fechas y años: hacen falta
        vistos.append("número")
        return "[número]"
    texto = _TELEFONO.sub(telefono, texto)

    def presentado(m):
        vistos.append("nombre")
        return f"{m.group(1)} [nombre]"
    texto = _TITULO.sub(presentado, _PRESENTA.sub(presentado, texto))

    def mayusculas(m):
        palabras = m.group().split()
        planas = [_plano(p) for p in palabras]
        if all(p in _NO_SON or p in ("de", "del", "la", "los") for p in planas):
            return m.group()
        antes = texto[:m.start()].rstrip()
        empieza = not antes or antes[-1] in ".?!¿¡:\n\"-"
        if empieza and not any(p in _DE_PILA for p in planas):
            # La primera palabra lleva mayuscula por ir primero.
            if len(palabras) == 1:
                return m.group()
            if all(p in _NO_SON for p in planas[1:]):
                return m.group()
            vistos.append("nombre")
            return f"{palabras[0]} [nombre]"
        vistos.append("nombre")
        return "[nombre]"
    texto = _MAYUSCULAS.sub(mayusculas, texto)

    propios = _DE_PILA | _de_este_pc()

    def suelta(m):
        if _plano(m.group()) not in propios:
            return m.group()
        vistos.append("nombre")
        return "[nombre]"
    texto = re.sub(r"(?<!\[)\b[^\W\d_]{3,}\b(?!\])", suelta, texto)
    # "[nombre] perez": el apellido que quedo pegado.
    texto = re.sub(r"\[nombre\](?:\s+\[nombre\])+", "[nombre]", texto)
    return texto, list(dict.fromkeys(vistos))


_COMUN = re.compile(r"\(\?<!w\)(?:consola \d+|estaci[oó]n [a-h]|lluvia|humedad|"
                    r"temperatura|viento|radiaci[oó]n(?: solar)?|alerta|calor|"
                    r"fr[ií]o)\(\?!w\)", _I)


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
        for patron, nuevo in self._salida:
            texto = patron.sub(lambda _, n=nuevo: n, texto)
        return texto

    def proteger(self, pregunta):
        """-> (pregunta sin nada privado, que se oculto)"""
        return personales(self.ocultar(pregunta))

    def fuga(self, texto):
        """True si en lo que va a salir quedo algo que no debe salir."""
        # Una consola llamada "Lluvia" o "Consola 2" no es un secreto, y esas
        # palabras estan siempre en los datos.
        return (any(p.search(texto) for p, _ in self._salida
                    if not _COMUN.search(p.pattern.replace("\\", "")))
                or any(p.search(texto) for p, _ in _SEGUROS))

    def mostrar(self, texto):
        # En una sola pasada: un nombre real podria parecerse a un generico.
        marcas = {}
        for i, (patron, real) in enumerate(self._vuelta):
            marcas[f"\0{i}\0"] = real
            texto = patron.sub(f"\0{i}\0", texto)
        for marca, real in marcas.items():
            if real.startswith("La "):       # "la Estación A" -> "La Nubia"
                texto = re.sub(rf"\b[Ll]a {marca}", marca, texto)
            texto = texto.replace(marca, real)
        return texto
