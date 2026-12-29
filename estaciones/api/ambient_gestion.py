# -*- coding: utf-8 -*-
"""
Agregar, editar, eliminar y probar consolas desde /ambient/.

El proyecto no tiene usuarios, asi que solo se permite desde el navegador de
este mismo PC: el puerto 5000 esta abierto a la red local y cualquiera en
ella podria borrar datos. En internet estas rutas ni siquiera existen.
"""
import ipaddress
import math
import socket
from datetime import timedelta
from functools import wraps

from django import forms
from django.conf import settings
from django.db import transaction
from django.http import HttpRequest, JsonResponse
from django.http.request import validate_host
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from estaciones.api.ambient import (
    AMBIENT_CAMPUS, AMBIENT_CODIGO, MAX_CONSOLAS, estacion_de_consola,
)
from estaciones.api.ambient_vistas import (
    _ALCANZABLE_CACHE, _alcanzable, resumen_consola,
)
from estaciones.models import ConsolaAmbient, Lectura
from estaciones.pronostico import LAT_MANIZALES, LON_MANIZALES

# El modelo propio aprendio con estaciones de Manizales: mas lejos no vale.
RADIO_MODELO_KM = 25
IP_ZONA_MOVIL = "192.168.137.1"


def puede_gestionar(request: HttpRequest):
    if settings.SOLO_LECTURA:
        return False
    try:
        return ipaddress.ip_address(
            request.META.get("REMOTE_ADDR", "")).is_loopback
    except ValueError:
        return False


def _solo_este_pc(vista):
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        if not puede_gestionar(request):
            return JsonResponse({"ok": False, "error": (
                "Las consolas solo se administran desde el PC del servidor.")},
                status=403)
        return vista(request, *args, **kwargs)
    return envoltura


def _km_a_manizales(lat, lon):
    lat0 = float(LAT_MANIZALES)
    dy = (float(lat) - lat0) * 111.2
    dx = (float(lon) - float(LON_MANIZALES)) * 111.2 * math.cos(
        math.radians(lat0))
    return math.hypot(dx, dy)


class ConsolaForm(forms.Form):
    device_id = forms.RegexField(
        r"^[A-Za-z0-9_.:-]+$", max_length=64, label="Identificador (ID)",
        help_text="Escríbelo igual que en la consola, respetando mayúsculas.",
        error_messages={"invalid": (
            "Usa solo letras sin tilde, números, punto, guion o dos puntos, "
            "sin espacios.")})
    nombre = forms.CharField(max_length=100, label="Nombre")
    ip = forms.GenericIPAddressField(
        required=False, protocol="IPv4", label="IP de la consola (opcional)",
        help_text="Sirve para probar la conexión. Se corrige sola cuando la "
                  "consola envía datos.")
    umbral_min = forms.IntegerField(
        min_value=1, max_value=1440, initial=10,
        label="Minutos sin datos para darla por desconectada")
    lugar = forms.CharField(
        max_length=100, required=False, label="Lugar donde está")
    latitud = forms.DecimalField(
        min_value=-90, max_value=90, max_digits=9, decimal_places=6,
        required=False, label="Latitud")
    longitud = forms.DecimalField(
        min_value=-180, max_value=180, max_digits=9, decimal_places=6,
        required=False, label="Longitud")
    prediccion = forms.ChoiceField(
        choices=ConsolaAmbient._meta.get_field("prediccion").choices,
        label="Cómo predecir el clima",
        help_text="El modelo propio solo vale cerca de Manizales y necesita "
                  "sensores de temperatura, humedad y radiación solar.")

    def __init__(self, *args, ip_actual=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.ip_actual = ip_actual

    def clean_device_id(self):
        valor = self.cleaned_data["device_id"]
        if valor.lower() in ("x", "desconocida"):
            raise forms.ValidationError("Ese identificador está reservado.")
        return valor

    def clean_ip(self):
        ip = self.cleaned_data["ip"]
        # La que ya tenia la registro el servidor: no se vuelve a validar.
        if ip and ip != self.ip_actual:
            d = ipaddress.ip_address(ip)
            if not d.is_private or d.is_loopback or d.is_unspecified:
                raise forms.ValidationError(
                    "Debe ser una IP de la red local, por ejemplo "
                    "192.168.137.245.")
        return ip or None

    def clean(self):
        d = super().clean()
        lat, lon = d.get("latitud"), d.get("longitud")
        if "latitud" in self.errors or "longitud" in self.errors:
            return d
        if (lat is None) != (lon is None):
            self.add_error("longitud" if lon is None else "latitud",
                           "Escribe las dos coordenadas o ninguna.")
        elif lat is not None:
            if not d.get("lugar"):
                self.add_error("lugar", "Ponle nombre al lugar de esas "
                                        "coordenadas.")
            if (d.get("prediccion") == ConsolaAmbient.PREDICCION_PROPIA
                    and _km_a_manizales(lat, lon) > RADIO_MODELO_KM):
                self.add_error("prediccion", (
                    f"Está a más de {RADIO_MODELO_KM} km de Manizales y el "
                    "modelo propio no sirve allí. Elige «Solo Open-Meteo»."))
        return d


def _con_errores(form):
    return JsonResponse({"ok": False, "errores": {
        k: [str(e) for e in v] for k, v in form.errors.items()}}, status=400)


def _error(campo, mensaje):
    return JsonResponse({"ok": False, "errores": {campo: [mensaje]}},
                        status=400)


def _aplicar(consola, d):
    """Guarda la configuracion de la consola y el lugar de su estacion."""
    consola.nombre = d["nombre"]
    consola.ip_origen = d["ip"]
    consola.umbral_min = d["umbral_min"]
    consola.prediccion = d["prediccion"]
    consola.activa = True
    # Solo estos campos: si justo llega un reporte, no se pisa.
    consola.save(update_fields=None if consola._state.adding else [
        "nombre", "ip_origen", "umbral_min", "prediccion", "activa",
        "estacion"])
    est = consola.estacion
    est.campus = d["lugar"] or AMBIENT_CAMPUS
    est.latitud, est.longitud = d["latitud"], d["longitud"]
    est.save(update_fields=["campus", "latitud", "longitud"])


def _pedida(request):
    return (ConsolaAmbient.objects.select_related("estacion")
            .filter(pk=request.GET.get("consola", ""), activa=True).first())


def _no_existe():
    return JsonResponse({"ok": False, "error": "Esa consola ya no existe."},
                        status=404)


@_solo_este_pc
@require_POST
def crear(request):
    """POST consolas/crear/ — la deja lista para cuando empiece a reportar."""
    form = ConsolaForm(request.POST)
    if not form.is_valid():
        return _con_errores(form)
    d = form.cleaned_data
    with transaction.atomic():
        previa = (ConsolaAmbient.objects
                  .filter(device_id__iexact=d["device_id"]).first())
        if previa is not None and (previa.activa
                                   or previa.pk != d["device_id"]):
            return _error("device_id", "Ya existe una consola con el "
                                       f"identificador «{previa.pk}».")
        # Si se habia eliminado conservando sus lecturas, vuelve con ellas.
        est = estacion_de_consola(d["device_id"])
        if est is None:
            return _error("device_id", f"Ya hay {MAX_CONSOLAS} consolas, que "
                                       "es el máximo.")
        consola = previa or ConsolaAmbient(device_id=d["device_id"])
        consola.estacion = est
        _aplicar(consola, d)
    return JsonResponse({"ok": True, "recuperada": previa is not None,
                         "consola": resumen_consola(consola)})


@_solo_este_pc
@require_POST
def editar(request):
    """POST consolas/editar/?consola=ID — el identificador no se cambia."""
    consola = _pedida(request)
    if consola is None:
        return _no_existe()
    form = ConsolaForm(request.POST, ip_actual=consola.ip_origen)
    # Un ID que llego por el receptor puede tener caracteres que aqui no se
    # admiten al crear; al editar no se toca, asi que no se vuelve a validar.
    del form.fields["device_id"]
    if not form.is_valid():
        return _con_errores(form)
    with transaction.atomic():
        if consola.estacion_id is None:
            consola.estacion = estacion_de_consola(consola.pk)
        _aplicar(consola, form.cleaned_data)
    return JsonResponse({"ok": True, "consola": resumen_consola(consola)})


@_solo_este_pc
@require_POST
def eliminar(request):
    """
    POST consolas/eliminar/?consola=ID

    Sin mas, la quita de la lista y conserva sus lecturas. Con borrar_datos=1
    y confirmar=ID borra tambien las lecturas, sin vuelta atras.
    """
    consola = _pedida(request)
    if consola is None:
        return _no_existe()
    n = Lectura.objects.filter(estacion_id=consola.estacion_id).count()
    borrar = request.POST.get("borrar_datos") == "1"
    if borrar and request.POST.get("confirmar", "").strip() != consola.pk:
        return _error("confirmar", f"Escribe {consola.pk} para confirmar.")
    if not borrar and n:
        consola.activa = False
        consola.save(update_fields=["activa"])
        return JsonResponse({"ok": True, "lecturas_borradas": 0,
                             "lecturas_conservadas": n})
    with transaction.atomic():
        est = consola.estacion
        consola.delete()
        # Nunca La Nubia ni Palogrande: solo estaciones creadas para consolas.
        if est is not None and est.codigo >= AMBIENT_CODIGO:
            est.delete()
    return JsonResponse({"ok": True, "lecturas_borradas": n,
                         "lecturas_conservadas": 0})


def _ip_servidor_hacia(ip):
    """La IP de este PC que ve la consola (no envia nada: es UDP)."""
    # Con la zona movil apagada Windows elegiria otra red: esa es fija.
    if not ip or ip.startswith("192.168.137."):
        return IP_ZONA_MOVIL
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((ip, 9))
            return s.getsockname()[0]
    except OSError:
        return IP_ZONA_MOVIL


@_solo_este_pc
@require_GET
def probar(request):
    """GET consolas/probar/?consola=ID — ¿responde en la red? ¿envia datos?"""
    consola = _pedida(request)
    if consola is None:
        return _no_existe()
    ip = consola.ip_origen
    _ALCANZABLE_CACHE.pop(ip, None)         # se pidio probar ahora
    resumen = resumen_consola(consola)
    servidor = _ip_servidor_hacia(ip)
    # Mismo aparato con otro ID: el error mas facil de cometer.
    otra = None
    if ip and not resumen["en_linea"]:
        otra = (ConsolaAmbient.objects
                .filter(ip_origen=ip, activa=True,
                        ultimo_reporte__gte=timezone.now()
                        - timedelta(minutes=10))
                .exclude(pk=consola.pk).values_list("pk", flat=True).first())
    return JsonResponse({
        "ok": True,
        "device_id": consola.pk,
        "reporta": resumen["en_linea"],
        "hace_seg": resumen["hace_seg"],
        "ip": ip,
        "responde": True if resumen["en_linea"] else _alcanzable(ip),
        "otra": otra,
        "servidor": servidor,
        "puerto": request.get_port(),
        "servidor_aceptado": validate_host(servidor, settings.ALLOWED_HOSTS),
    })
