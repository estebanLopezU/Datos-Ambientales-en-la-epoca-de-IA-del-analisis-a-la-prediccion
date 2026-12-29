# -*- coding: utf-8 -*-
"""Pruebas del modulo Ambient (estacion 99, aislada de 24/29)."""
import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone as dt_utc
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.utils import timezone

from estaciones.models import ConsolaAmbient, Estacion, Lectura
from estaciones.api.ambient import (
    AMBIENT_CODIGO, dispositivo_desde_params, estacion_ambient,
    traducir_ambient,
)
from estaciones import publicacion
from estaciones.api import ambient_vistas
from estaciones.management.commands import publicar
from estaciones.ml.luna import predecir
from estaciones.pronostico import armar_tarjetas


class TraducirAmbientTest(TestCase):
    def test_convierte_unidades(self):
        campos, adv = traducir_ambient({
            "tempf": "77.0", "humidity": "80",
            "baromin": "29.53", "windspeedmph": "5",
            "winddir": "90", "solarradiation": "500",
            "hourlyrainin": "0.1",
            "dateutc": "2026-10-14 19:30:00",
        })
        self.assertEqual(campos["temperatura"], 25.0)
        self.assertEqual(campos["humedad_relativa"], 80.0)
        self.assertAlmostEqual(campos["presion_barometrica"], 1000.0, delta=1.0)
        # QNH (~1013 hPa) se guarda tal cual aunque supere el RANGOS de
        # estacion (~600 hPa en Manizales): es presion a nivel del mar.
        self.assertGreater(campos["presion_barometrica"], 900.0)
        self.assertAlmostEqual(campos["velocidad_viento"], 2.2, delta=0.1)
        self.assertEqual(campos["direccion_viento"], 90.0)
        self.assertEqual(campos["radiacion_solar"], 500.0)
        self.assertAlmostEqual(campos["precipitacion"], 2.5, delta=0.1)

    def test_descarta_fuera_de_rango(self):
        campos, adv = traducir_ambient({"tempf": "300"})
        self.assertNotIn("temperatura", campos)
        self.assertTrue(adv)

    def test_campos_extras_consola(self):
        campos, _adv = traducir_ambient({
            "tempf": "71.6", "humidity": "74",
            "tempinf": "75.0", "humidityin": "50",
            "windspeedmph": "5.6", "winddir": "319",
            "windgustmph": "8.1", "windspdmph_avg10m": "8.1",
            "uv": "8", "solarradiation": "881.8",
            "baromin": "29.5", "baromabsin": "26.0",
            "rainratein": "0.0", "eventrainin": "0.0",
            "hourlyrainin": "0.0", "dailyrainin": "5.206",
            "weeklyrainin": "5.206", "monthlyrainin": "8.661",
            "yearlyrainin": "14.331",
            "dateutc": "2026-10-14 16:49:25",
        })
        self.assertAlmostEqual(campos["temperatura_interior"], 23.9, delta=0.2)
        self.assertEqual(campos["humedad_interior"], 50.0)
        self.assertAlmostEqual(campos["racha_viento"], 3.6, delta=0.2)
        self.assertAlmostEqual(campos["viento_promedio_10m"], 3.6, delta=0.2)
        self.assertEqual(campos["indice_uv"], 8.0)
        self.assertAlmostEqual(campos["lluvia_dia"], 132.2, delta=0.5)
        self.assertAlmostEqual(campos["lluvia_mes"], 220.0, delta=0.5)
        self.assertAlmostEqual(campos["lluvia_anio"], 364.0, delta=0.5)
        self.assertGreater(campos["presion_absoluta"], 800.0)

    def test_receptor_guarda_extras(self):
        r = self.client.get("/weatherstation/updateweatherstation.php", {
            "tempf": "71.6", "humidity": "74", "tempinf": "75.0",
            "windspeedmph": "5.6", "windgustmph": "8.1", "uv": "8",
            "dailyrainin": "5.206", "dateutc": "2026-10-14 16:49:25",
        })
        self.assertEqual(r.status_code, 200)
        lec = Lectura.objects.get(estacion__codigo=AMBIENT_CODIGO)
        self.assertIsNotNone(lec.racha_viento)
        self.assertIsNotNone(lec.temperatura_interior)
        self.assertIsNotNone(lec.lluvia_dia)


class ReceptorAmbientTest(TestCase):
    def test_recibe_y_responde_success(self):
        r = self.client.get("/weatherstation/updateweatherstation.php", {
            "tempf": "77.0", "humidity": "80", "baromin": "29.53",
            "windspeedmph": "5", "winddir": "90",
            "solarradiation": "500", "hourlyrainin": "0",
            "dateutc": "2026-10-14 19:30:00",
        })
        self.assertEqual(r.status_code, 200)
        self.assertIn("success", r.content.decode())
        self.assertEqual(
            Lectura.objects.filter(estacion__codigo=AMBIENT_CODIGO).count(), 1)

    def test_idempotente_mismo_dateutc(self):
        q = {"tempf": "77.0", "humidity": "80",
             "dateutc": "2026-10-14 19:30:00"}
        self.client.get("/weatherstation/updateweatherstation.php", q)
        r = self.client.get("/weatherstation/updateweatherstation.php", q)
        self.assertEqual(r["X-Ambient-Estado"], "duplicada")
        self.assertEqual(
            Lectura.objects.filter(estacion__codigo=AMBIENT_CODIGO).count(), 1)

    def test_sin_datos_400(self):
        r = self.client.get("/weatherstation/updateweatherstation.php")
        self.assertEqual(r.status_code, 400)

    def test_no_toca_24_29(self):
        for cod in (24, 29):
            Estacion.objects.create(codigo=cod, nombre=f"E{cod}",
                                    campus="UNAL")
        antes_24 = Lectura.objects.filter(estacion__codigo=24).count()
        antes_29 = Lectura.objects.filter(estacion__codigo=29).count()
        self.client.get("/weatherstation/updateweatherstation.php", {
            "tempf": "77.0", "humidity": "80",
            "dateutc": "2026-10-14 19:30:00"})
        self.assertEqual(
            Lectura.objects.filter(estacion__codigo=24).count(), antes_24)
        self.assertEqual(
            Lectura.objects.filter(estacion__codigo=29).count(), antes_29)

    def test_panel_y_apis_aisladas(self):
        self.client.get("/weatherstation/updateweatherstation.php", {
            "tempf": "77.0", "humidity": "80",
            "dateutc": "2026-10-14 19:30:00"})
        self.assertEqual(self.client.get("/ambient/").status_code, 200)
        u = self.client.get("/api/v1/ambient/ultima/").json()
        self.assertTrue(u["disponible"])
        self.assertEqual(u["codigo"], AMBIENT_CODIGO)
        s = self.client.get("/api/v1/ambient/serie/").json()
        self.assertEqual(s["codigo"], AMBIENT_CODIGO)
        self.assertEqual(s["n"], 1)
        # Las APIs originales no ven al 99.
        orig = self.client.get("/api/v1/estaciones/ultima/").json()
        self.assertNotIn("99", orig.get("estaciones", {}))


class RedAmbientTest(TestCase):
    def test_id_del_dispositivo(self):
        self.assertEqual(
            dispositivo_desde_params({"ID": "LUNA", "tempf": "77"}), "LUNA")
        self.assertEqual(
            dispositivo_desde_params({"tempf": "77"}), "DESCONOCIDA")
        # El placeholder de pruebas no crea consolas fantasma.
        self.assertEqual(dispositivo_desde_params({"ID": "x"}), "DESCONOCIDA")

    def test_receptor_registra_consola(self):
        r = self.client.get("/weatherstation/updateweatherstation.php", {
            "ID": "LUNA", "PASSWORD": "LUNA", "tempf": "77.0",
            "humidity": "60", "dateutc": "2026-10-15 12:00:00",
        })
        self.assertEqual(r.status_code, 200)
        consola = ConsolaAmbient.objects.get(device_id="LUNA")
        self.assertIsNotNone(consola.ultimo_reporte)
        self.assertEqual(consola.estacion_id, AMBIENT_CODIGO)

    def test_api_consolas_en_linea_y_offline(self):
        self.client.get("/weatherstation/updateweatherstation.php", {
            "ID": "LUNA", "tempf": "77.0", "humidity": "60",
            "dateutc": "2026-10-15 12:00:00",
        })
        vieja = ConsolaAmbient.objects.create(
            device_id="VIEJA", nombre="VIEJA",
            ultimo_reporte=timezone.now() - timedelta(hours=2))
        j = self.client.get("/api/v1/ambient/consolas/").json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["n"], 2)
        por_id = {c["device_id"]: c for c in j["consolas"]}
        self.assertTrue(por_id["LUNA"]["en_linea"])
        self.assertFalse(por_id["VIEJA"]["en_linea"])
        self.assertIsNotNone(por_id["LUNA"]["temperatura"])

    def test_panel_red_y_detalle(self):
        self.client.get("/weatherstation/updateweatherstation.php", {
            "ID": "LUNA", "tempf": "77.0", "humidity": "60",
            "dateutc": "2026-10-15 12:00:00",
        })
        r = self.client.get("/ambient/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "LUNA")
        d = self.client.get("/ambient/", {"consola": "LUNA"})
        self.assertEqual(d.status_code, 200)
        self.assertContains(d, "LUNA")


class SondeoRedTest(TestCase):
    """El badge EN LINEA tambien mira la red, no solo los datos."""

    def _alcanzable(self, resultado):
        return patch.object(ambient_vistas, "_tcp_responde",
                            return_value=False), \
               patch.object(ambient_vistas, "_ping", return_value=resultado)

    def test_sin_ip_no_se_puede_saber(self):
        self.assertIsNone(ambient_vistas._alcanzable(None))
        self.assertIsNone(ambient_vistas._alcanzable(""))

    def test_ping_respuesta_y_fallo(self):
        tcp, ping = self._alcanzable(True)
        with tcp, ping:
            self.assertTrue(ambient_vistas._alcanzable("192.168.137.245"))
        tcp, ping = self._alcanzable(False)
        with tcp, ping:
            self.assertFalse(ambient_vistas._alcanzable("192.168.137.246"))

    def test_ping_indeterminado_devuelve_none(self):
        tcp, ping = self._alcanzable(None)
        with tcp, ping:
            self.assertIsNone(ambient_vistas._alcanzable("192.168.137.247"))

    def test_cache_no_repite_el_sondeo(self):
        ip = "192.168.137.248"
        with patch.object(ambient_vistas, "_tcp_responde",
                          return_value=False) as tcp, \
                patch.object(ambient_vistas, "_ping",
                             return_value=True) as ping:
            primera = ambient_vistas._alcanzable(ip)
            segunda = ambient_vistas._alcanzable(ip)     # servida del cache
        self.assertTrue(primera)
        self.assertTrue(segunda)
        # Un solo sondeo real para las dos llamadas (TTL de 30 s).
        self.assertEqual(tcp.call_count, 1)
        self.assertEqual(ping.call_count, 1)

    def test_estado_reportando(self):
        c = ConsolaAmbient.objects.create(
            device_id="VIVA", nombre="VIVA", ip_origen="192.168.137.10",
            ultimo_reporte=timezone.now())
        en_linea, motivo, hace = ambient_vistas.estado_red(c)
        self.assertTrue(en_linea)
        self.assertEqual(motivo, "reporte")
        self.assertLessEqual(hace, 60)

    def test_estado_conectada_sin_datos(self):
        vieja = ConsolaAmbient.objects.create(
            device_id="CALLADA", nombre="CALLADA",
            ip_origen="192.168.137.11",
            ultimo_reporte=timezone.now() - timedelta(days=5))
        with patch.object(ambient_vistas, "_alcanzable", return_value=True):
            en_linea, motivo, _ = ambient_vistas.estado_red(vieja)
        # El punto de todo: conectada a la red pero sin enviar lecturas.
        self.assertTrue(en_linea)
        self.assertEqual(motivo, "red")
        self.assertEqual(ambient_vistas.estado_texto(motivo),
                         "EN LINEA · sin datos")

    def test_estado_sin_conexion(self):
        muerta = ConsolaAmbient.objects.create(
            device_id="MUERTA", nombre="MUERTA",
            ip_origen="192.168.137.12",
            ultimo_reporte=timezone.now() - timedelta(days=5))
        with patch.object(ambient_vistas, "_alcanzable", return_value=False):
            en_linea, motivo, _ = ambient_vistas.estado_red(muerta)
        self.assertFalse(en_linea)
        self.assertEqual(motivo, "sin-red")

    def test_estado_desconocido_sin_sondeo(self):
        # Vercel no alcanza la LAN: se queda con el veredicto de los datos.
        remota = ConsolaAmbient.objects.create(
            device_id="REMOTA", nombre="REMOTA",
            ip_origen="192.168.137.13",
            ultimo_reporte=timezone.now() - timedelta(days=5))
        with patch.object(ambient_vistas, "_alcanzable", return_value=None):
            en_linea, motivo, _ = ambient_vistas.estado_red(remota)
        self.assertFalse(en_linea)
        self.assertEqual(motivo, "desconocido")
        self.assertEqual(ambient_vistas.estado_texto(motivo),
                         "SIN DATOS RECIENTES")

    def test_estado_nunca_reporto(self):
        nueva = ConsolaAmbient.objects.create(device_id="NUEVA", nombre="NUEVA")
        en_linea, motivo, _ = ambient_vistas.estado_red(nueva)
        self.assertFalse(en_linea)
        self.assertEqual(motivo, "nunca")

    def test_panel_detalle_muestra_conectada_sin_datos(self):
        # LUNA con la ultima lectura vieja pero viva en la red.
        est = estacion_ambient()
        Lectura.objects.create(
            estacion=est, timestamp=timezone.now() - timedelta(days=3),
            temperatura=21.6, humedad_relativa=70.0, velocidad_viento=1.2)
        ConsolaAmbient.objects.create(
            device_id="LUNA", nombre="LUNA", estacion=est,
            ip_origen="192.168.137.245",
            ultimo_reporte=timezone.now() - timedelta(days=3))
        with patch.object(ambient_vistas, "_alcanzable", return_value=True):
            r = self.client.get("/ambient/", {"consola": "LUNA"})
        self.assertEqual(r.context["inicial"]["motivo"], "red")
        self.assertFalse(r.context["inicial"]["en_vivo"])

    def test_api_ultima_incluye_veredicto(self):
        est = estacion_ambient()
        Lectura.objects.create(
            estacion=est, timestamp=timezone.now() - timedelta(days=3),
            temperatura=21.6, humedad_relativa=70.0)
        ConsolaAmbient.objects.create(
            device_id="LUNA", nombre="LUNA", estacion=est,
            ip_origen="192.168.137.245",
            ultimo_reporte=timezone.now() - timedelta(days=3))
        with patch.object(ambient_vistas, "_alcanzable", return_value=True):
            j = self.client.get("/api/v1/ambient/ultima/").json()
        self.assertTrue(j["en_linea"])
        self.assertEqual(j["motivo"], "red")
        self.assertEqual(j["estado_txt"], "EN LINEA · sin datos")


URL = "/weatherstation/updateweatherstation.php"
REPORTE_WU = {          # nombres del protocolo Wunderground
    "ID": "LUNA", "PASSWORD": "secreta", "dateutc": "now", "tempf": "70",
    "humidity": "70", "indoortempf": "71.6", "indoorhumidity": "55",
    "absbaromin": "23.3", "baromin": "30.1", "rainin": "0.1",
    "solarradiation": "300", "lowbatt": "0", "UV": "-9999",
}


class ProtocoloWundergroundTest(TestCase):
    def test_nombres_wunderground(self):
        campos, avisos = traducir_ambient(REPORTE_WU)
        self.assertEqual(campos["temperatura_interior"], 22.0)
        self.assertEqual(campos["humedad_interior"], 55.0)
        self.assertAlmostEqual(campos["presion_absoluta"], 789.0, delta=0.5)
        self.assertAlmostEqual(campos["presion_barometrica"], 1019.3, delta=0.5)
        self.assertEqual(campos["lluvia_hora"], 2.5)
        self.assertEqual(avisos, [])            # "now" es valido

    def test_presion_sin_calibrar_no_se_pierde(self):
        campos, avisos = traducir_ambient({"baromin": "23.3"})
        self.assertNotIn("presion_barometrica", campos)
        self.assertAlmostEqual(campos["presion_absoluta"], 789.0, delta=0.5)
        self.assertTrue(avisos)

    def test_reloj_errado_usa_la_hora_de_llegada(self):
        for malo in ("2099-01-01 00:00:00", "2000-01-01 00:00:00"):
            campos, avisos = traducir_ambient({"tempf": "70", "dateutc": malo})
            self.assertLess(
                abs((campos["timestamp"] - timezone.now()).total_seconds()), 5)
            self.assertTrue(avisos)

    def test_diagnostico_sin_claves(self):
        self.client.get(URL, REPORTE_WU)
        d = ConsolaAmbient.objects.get(pk="LUNA").diagnostico
        self.assertNotIn("secreta", str(d))
        self.assertEqual(d["sin_sensor"], ["uv"])
        self.assertEqual(d["sin_usar"], ["lowbatt"])


class VariasConsolasTest(TestCase):
    def test_cada_consola_guarda_aparte(self):
        self.client.get(URL, {**REPORTE_WU, "ID": "LUNA"})
        r = self.client.get(URL, {**REPORTE_WU, "ID": "SOL", "tempf": "50"})
        self.assertEqual(r.status_code, 200)
        luna, sol = (ConsolaAmbient.objects.get(pk=i) for i in ("LUNA", "SOL"))
        self.assertEqual((luna.estacion_id, sol.estacion_id), (99, 100))
        j = self.client.get("/api/v1/ambient/ultima/?consola=SOL").json()
        self.assertEqual(j["temperatura"], 10.0)
        j = self.client.get("/api/v1/ambient/ultima/").json()
        self.assertEqual(j["consola"], "LUNA")

    def test_tope_de_consolas(self):
        with patch("estaciones.api.ambient.MAX_CONSOLAS", 1):
            self.assertEqual(self.client.get(URL, REPORTE_WU).status_code, 200)
            r = self.client.get(URL, {**REPORTE_WU, "ID": "OTRA"})
            self.assertEqual(r.status_code, 403)
            self.assertEqual(self.client.get(URL, REPORTE_WU).status_code, 200)

    def test_ip_no_se_falsifica(self):
        self.client.get(URL, REPORTE_WU, HTTP_X_FORWARDED_FOR="8.8.8.8")
        self.assertEqual(
            ConsolaAmbient.objects.get(pk="LUNA").ip_origen, "127.0.0.1")

    def test_no_sondea_fuera_de_la_red_local(self):
        with patch.object(ambient_vistas, "_tcp_responde") as tcp:
            self.assertIsNone(ambient_vistas._alcanzable("8.8.8.8"))
        tcp.assert_not_called()

    def test_ping_de_windows_inaccesible_no_es_exito(self):
        class R:
            returncode = 0
            stdout = b"Respuesta desde 192.168.1.5: Host de destino inaccesible."
        with patch.object(ambient_vistas.os, "name", "nt"), \
                patch.object(ambient_vistas.subprocess, "run", return_value=R):
            self.assertFalse(ambient_vistas._ping("192.168.1.9"))


class PanelLunaTest(TestCase):
    def setUp(self):
        self.est = estacion_ambient()
        # 2026-10-16 10:00 en Manizales, lejos de ahora.
        self.fin = datetime(2026, 10, 16, 15, 0, tzinfo=dt_utc.utc)
        ConsolaAmbient.objects.create(
            device_id="LUNA", nombre="LUNA", estacion=self.est,
            ip_origen="192.168.137.245", ultimo_reporte=self.fin)

    def _lectura(self, hace_min, **campos):
        Lectura.objects.create(
            estacion=self.est, timestamp=self.fin - timedelta(minutes=hace_min),
            **{"temperatura": 20.0, "humedad_relativa": 70.0,
               "radiacion_solar": 300.0, **campos})

    def test_la_pagina_no_espera_al_sondeo(self):
        self._lectura(0)
        with patch.object(ambient_vistas, "_tcp_responde") as tcp, \
                patch.object(ambient_vistas, "_ping") as ping:
            ambient_vistas._ALCANZABLE_CACHE.clear()
            self.client.get("/ambient/", {"consola": "LUNA"})
        tcp.assert_not_called()
        ping.assert_not_called()

    def test_serie_por_dia_agrupa_y_no_rellena(self):
        self._lectura(0, temperatura=21.0, racha_viento=2.0)
        self._lectura(1440, temperatura=15.0)
        self._lectura(121, temperatura=18.0, racha_viento=1.0)
        self._lectura(122, temperatura=20.0, racha_viento=5.0)
        j = self.client.get("/api/v1/ambient/serie/?dia=2026-10-16").json()
        self.assertEqual([p["temperatura"] for p in j["puntos"]], [19.0, 21.0])
        self.assertEqual(j["puntos"][0]["racha_viento"], 5.0)
        self.assertEqual([d["dia"] for d in j["dias"]],
                         ["2026-10-15", "2026-10-16"])
        r = self.client.get("/api/v1/ambient/serie/?dia=ayer")
        self.assertEqual(r.status_code, 400)

    def test_direccion_media_cruza_el_norte(self):
        self._lectura(1, direccion_viento=350.0, velocidad_viento=1.0)
        self._lectura(2, direccion_viento=10.0, velocidad_viento=1.0)
        j = self.client.get("/api/v1/ambient/serie/?dia=2026-10-16").json()
        self.assertEqual(j["puntos"][0]["direccion_viento"] % 360, 0)

    def test_excel_del_tramo(self):
        self._lectura(0)
        self._lectura(60)
        r = self.client.get("/api/v1/ambient/excel/?dia=2026-10-16")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.content.startswith(b"PK"))
        r = self.client.get("/api/v1/ambient/excel/?dia=2020-01-01")
        self.assertEqual(r.status_code, 404)

    def test_csv_con_las_lecturas_originales(self):
        self._lectura(0, temperatura=21.5)
        self._lectura(1)
        r = self.client.get("/api/v1/ambient/csv/?dia=2026-10-16")
        filas = b"".join(r.streaming_content).decode("utf-8-sig").splitlines()
        self.assertEqual(len(filas), 3)
        self.assertTrue(filas[2].startswith("2026-10-16 10:00:00;21,5;"))

    def test_desconectada_no_predice(self):
        for i in range(10):
            self._lectura(i)
        j = self.client.get("/api/v1/ambient/prediccion/").json()
        self.assertFalse(j["disponible"])
        self.assertEqual(j["motivo"], "datos-viejos")
        self.assertEqual(j["predicciones"], [])

    def test_prediccion_con_datos_recientes(self):
        for i in range(0, 60, 5):
            self._lectura(i)
        j = predecir(99, ahora=self.fin + timedelta(minutes=5))
        self.assertTrue(j["disponible"])
        self.assertEqual(len(j["predicciones"]), 6)
        # A media manana la temperatura sube.
        self.assertGreater(j["predicciones"][1]["temperatura"]["valor"], 20.0)
        probs = [p["prob_lluvia_pct"] for p in j["predicciones"]]
        self.assertEqual(probs, sorted(probs))
        for p in j["predicciones"]:
            t = p["temperatura"]
            self.assertTrue(t["min"] <= t["valor"] <= t["max"])

    def test_prediccion_necesita_los_tres_sensores(self):
        for i in range(10):
            self._lectura(i, radiacion_solar=None)
        j = predecir(99, ahora=self.fin)
        self.assertEqual(j["motivo"], "pocas-lecturas")


class PronosticoTarjetasTest(TestCase):
    def test_empieza_en_la_hora_actual(self):
        horas = [f"2026-12-28T{h:02d}:00" for h in range(24)]
        j = armar_tarjetas({
            "current": {"time": "2026-12-28T17:45", "weather_code": 3,
                        "temperature_2m": 18.0, "is_day": 1},
            "hourly": {"time": horas, "temperature_2m": list(range(24))},
            "daily": {"time": ["2026-12-28", "2026-12-29"]}})
        self.assertEqual(j["horas"][0]["hora"], "17:00")
        self.assertEqual([d["dia"] for d in j["dias"]], ["hoy", "mar"])

    def test_sin_internet_no_rompe(self):
        with patch("estaciones.pronostico.consultar_tarjetas",
                   side_effect=OSError):
            cache.clear()
            j = self.client.get("/api/v1/ambient/pronostico/").json()
        self.assertFalse(j["ok"])


class SoloLecturaTest(TestCase):
    """Lo que se publica en internet no recibe datos ni muestra la red."""

    def _recargar_urls(self):
        import importlib
        from django.urls import clear_url_caches
        from est_campus import urls
        importlib.reload(urls)
        clear_url_caches()

    def test_sin_admin_ni_receptores_ni_ip(self):
        ConsolaAmbient.objects.create(
            device_id="LUNA", nombre="LUNA", ip_origen="192.168.137.245")
        self.addCleanup(self._recargar_urls)
        with self.settings(SOLO_LECTURA=True):
            self._recargar_urls()
            for ruta in ("/admin/", "/api/v1/estaciones/datos/",
                         "/weatherstation/updateweatherstation.php?tempf=70"):
                self.assertEqual(self.client.get(ruta).status_code, 404, ruta)
            for ruta in ("estaciones/datos/", "ambient/consolas/crear/",
                         "ambient/consolas/editar/",
                         "ambient/consolas/eliminar/"):
                self.assertEqual(self.client.post(
                    "/api/v1/" + ruta).status_code, 404, ruta)
            self.assertNotContains(self.client.get("/ambient/"),
                                   'id="agregar"')
            for ruta in ("/ambient/", "/ambient/?consola=LUNA",
                         "/api/v1/ambient/consolas/"):
                self.assertNotContains(self.client.get(ruta),
                                       "192.168.137.245")
        self.assertEqual(Lectura.objects.count(), 0)


class GestionConsolasTest(TestCase):
    """Agregar, editar, eliminar y probar consolas desde el panel."""

    BASE = "/api/v1/ambient/consolas/"
    DATOS = {"device_id": "SOL", "nombre": "Sol", "umbral_min": "30",
             "prediccion": "propia"}

    def setUp(self):
        cache.clear()
        ambient_vistas._ALCANZABLE_CACHE.clear()
        self.luna = ConsolaAmbient.objects.create(
            device_id="LUNA", nombre="LUNA", estacion=estacion_ambient(),
            ip_origen="192.168.137.245", ultimo_reporte=timezone.now())
        Lectura.objects.create(estacion=self.luna.estacion,
                               timestamp=timezone.now(), temperatura=20)

    def _post(self, accion, datos=None, consola="", **extra):
        return self.client.post(f"{self.BASE}{accion}/?consola={consola}",
                                datos or {}, **extra)

    def _reporta(self, ident):
        return self.client.get("/weatherstation/updateweatherstation.php",
                               {"ID": ident, "tempf": "68", "dateutc": "now"})

    def test_crear_y_recibir_en_su_propia_estacion(self):
        r = self._post("crear", {**self.DATOS, "ip": "192.168.1.50"})
        self.assertTrue(r.json()["ok"], r.content)
        sol = ConsolaAmbient.objects.get(pk="SOL")
        self.assertEqual((sol.estacion_id, sol.umbral_min), (100, 30))
        self._reporta("SOL")
        self.assertEqual(sol.estacion.lecturas.count(), 1)
        self.assertEqual(self.luna.estacion.lecturas.count(), 1)

    def test_rechaza_datos_invalidos(self):
        for cambio, campo in (
                ({"device_id": "LUNA"}, "device_id"),
                ({"device_id": "luna"}, "device_id"),
                ({"device_id": "a b"}, "device_id"),
                ({"nombre": ""}, "nombre"),
                ({"ip": "8.8.8.8"}, "ip"), ({"ip": "127.0.0.1"}, "ip"),
                ({"umbral_min": "0"}, "umbral_min"),
                ({"latitud": "5"}, "longitud"),
                ({"latitud": "4.6", "longitud": "-74.1",
                  "lugar": "Bogota"}, "prediccion")):
            r = self._post("crear", {**self.DATOS, **cambio})
            self.assertEqual(r.status_code, 400, cambio)
            self.assertIn(campo, r.json()["errores"], cambio)
        self.assertEqual(ConsolaAmbient.objects.count(), 1)

    def test_editar_solo_cambia_esa_consola(self):
        ultimo = self.luna.ultimo_reporte
        r = self._post("editar", {
            **self.DATOS, "device_id": "OTRA", "nombre": "Luna 2",
            "ip": "192.168.1.9", "prediccion": "openmeteo", "lugar": "Bogota",
            "latitud": "4.6", "longitud": "-74.1"}, "LUNA")
        self.assertTrue(r.json()["ok"], r.content)
        self.luna.refresh_from_db()
        self.assertEqual((self.luna.nombre, self.luna.ultimo_reporte),
                         ("Luna 2", ultimo))
        self.assertFalse(ConsolaAmbient.objects.filter(pk="OTRA").exists())
        with patch("estaciones.pronostico.consultar_tarjetas",
                   return_value={}) as om:
            self.client.get("/api/v1/ambient/pronostico/?consola=LUNA")
        om.assert_called_once_with(lat=4.6, lon=-74.1)
        j = self.client.get("/api/v1/ambient/prediccion/?consola=LUNA").json()
        self.assertEqual(j["motivo"], "desactivada")
        html = self.client.get("/ambient/?consola=LUNA").content.decode()
        self.assertIn("Pronóstico para Bogota", html)
        self.assertNotIn('id="prediccion"', html)

    def test_editar_con_la_ip_que_registro_el_servidor(self):
        self._reporta("LUNA")               # llega desde 127.0.0.1
        r = self._post("editar", {**self.DATOS, "ip": "127.0.0.1"}, "LUNA")
        self.assertTrue(r.json()["ok"], r.content)

    def test_umbral_propio_de_cada_consola(self):
        self.luna.ultimo_reporte = timezone.now() - timedelta(minutes=20)
        for umbral, en_linea in ((10, False), (30, True)):
            self.luna.umbral_min = umbral
            self.assertEqual(
                ambient_vistas.resumen_consola(self.luna)["en_linea"], en_linea)
            self.assertEqual(ambient_vistas.estado_red(
                self.luna, sondear=False)[0], en_linea)

    def test_eliminar_conservando_y_recuperar(self):
        j = self._post("eliminar", {"borrar_datos": "0"}, "LUNA").json()
        self.assertEqual(j["lecturas_conservadas"], 1)
        self.assertEqual(self.client.get(self.BASE).json()["n"], 0)
        self.assertContains(self.client.get("/ambient/?consola=LUNA"),
                            "No hay ninguna consola")
        self.assertEqual(self._reporta("LUNA").status_code, 403)
        self.assertEqual(Lectura.objects.count(), 1)
        j = self._post("crear", {**self.DATOS, "device_id": "LUNA"}).json()
        self.assertTrue(j["recuperada"])
        self.luna.refresh_from_db()
        self.assertEqual((self.luna.activa, self.luna.estacion_id), (True, 99))

    def test_borrar_todo_pide_confirmar_y_no_toca_otras(self):
        nubia = Estacion.objects.create(codigo=24, nombre="La Nubia",
                                        campus="x")
        Lectura.objects.create(estacion=nubia, timestamp=timezone.now(),
                               temperatura=15)
        r = self._post("eliminar", {"borrar_datos": "1"}, "LUNA")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Lectura.objects.count(), 2)
        r = self._post("eliminar", {"borrar_datos": "1",
                                    "confirmar": "LUNA"}, "LUNA")
        self.assertEqual(r.json()["lecturas_borradas"], 1)
        self.assertEqual(list(Estacion.objects.values_list(
            "codigo", flat=True)), [24])
        self.assertEqual(nubia.lecturas.count(), 1)

    def test_probar(self):
        self._post("crear", {**self.DATOS, "ip": "192.168.137.245"})
        with patch.object(ambient_vistas, "_tcp_responde", return_value=True):
            j = self.client.get(self.BASE + "probar/?consola=SOL").json()
        self.assertEqual((j["reporta"], j["responde"], j["otra"]),
                         (False, True, "LUNA"))
        self.assertEqual(j["servidor"], "192.168.137.1")
        self.assertTrue(j["servidor_aceptado"])
        self._reporta("SOL")
        j = self.client.get(self.BASE + "probar/?consola=SOL").json()
        self.assertTrue(j["reporta"])

    def test_solo_desde_este_pc_y_con_csrf(self):
        otro = {"REMOTE_ADDR": "192.168.137.50"}
        for accion in ("crear", "editar", "eliminar"):
            r = self._post(accion, self.DATOS, "LUNA", **otro)
            self.assertEqual(r.status_code, 403, accion)
        self.assertEqual(self.client.get(
            self.BASE + "probar/?consola=LUNA", **otro).status_code, 403)
        self.assertNotContains(self.client.get("/ambient/", **otro),
                               'id="agregar"')
        self.assertContains(self.client.get("/ambient/"), 'id="agregar"')
        estricto = Client(enforce_csrf_checks=True)
        self.assertEqual(estricto.post(
            self.BASE + "eliminar/?consola=LUNA").status_code, 403)
        self.assertTrue(ConsolaAmbient.objects.get(pk="LUNA").activa)


class PublicacionTest(TestCase):
    """La copia publica dice cuando se hizo y no da por caida a la consola."""

    def setUp(self):
        self.ahora = timezone.now()
        self.consola = ConsolaAmbient.objects.create(
            device_id="LUNA", nombre="LUNA", estacion=estacion_ambient(),
            ultimo_reporte=self.ahora - timedelta(minutes=27))
        self.archivo = Path(tempfile.mkdtemp()) / "publicacion.json"
        p = patch.object(publicacion, "ARCHIVO", self.archivo)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(publicacion.actual.cache_clear)

    def _publicada(self, hace_min, cada=30):
        self.archivo.write_text(json.dumps({
            "publicado": (self.ahora - timedelta(minutes=hace_min)).isoformat(),
            "cada_min": cada, "huella": "x"}), encoding="utf-8")
        publicacion.actual.cache_clear()

    def test_consola_que_reportaba_al_publicar(self):
        with self.settings(EN_VERCEL=True, SOLO_LECTURA=True):
            self._publicada(25)
            self.assertEqual(ambient_vistas.estado_red(self.consola)[:2],
                             (True, "copia"))
            r = ambient_vistas.resumen_consola(self.consola)
            self.assertTrue(r["en_linea"] and r["copia"])
            self.assertContains(self.client.get("/ambient/"),
                                "Cada 30 minutos se revisa")
            # Copia hecha a mano, o consola ya apagada al publicar.
            self._publicada(25, cada=None)
            self.assertFalse(ambient_vistas.estado_red(self.consola)[0])
            self.assertNotContains(self.client.get("/ambient/"), "se revisa")
            self._publicada(5)
            self.assertFalse(ambient_vistas.estado_red(self.consola)[0])

    def test_copia_vieja_no_da_por_conectada(self):
        self.consola.ultimo_reporte = self.ahora - timedelta(minutes=62)
        with self.settings(EN_VERCEL=True):
            self._publicada(60)
            self.assertFalse(ambient_vistas.estado_red(self.consola)[0])

    def test_en_el_servidor_no_aparece(self):
        self._publicada(5)
        self.assertNotContains(self.client.get("/ambient/"),
                               "Datos publicados")

    def _publicar(self, codigo=0, **op):
        salida = StringIO()
        ok = subprocess.CompletedProcess([], 0, "", "")
        with patch.object(publicar, "_git", return_value=op.pop("git", "")), \
                patch.object(publicar, "CANDADO",
                             self.archivo.with_name("candado")), \
                patch.object(publicar.shutil, "which", return_value="vercel"), \
                patch.object(publicar, "call_command"), \
                patch.object(publicar.subprocess, "run", side_effect=[
                    ok, subprocess.CompletedProcess([], codigo, "", "falla")
                ]) as run:
            try:
                call_command("publicar", stdout=salida, **op)
            finally:
                self.llamadas = run.call_count
        return salida.getvalue()

    def test_publica_solo_si_hay_cambios(self):
        self._publicar(cada=30)
        self.assertEqual(self.llamadas, 2)
        self.assertEqual(json.loads(self.archivo.read_text())["cada_min"], 30)
        self.assertIn("No hay cambios", self._publicar(cada=30))
        self.assertEqual(self.llamadas, 0)
        Lectura.objects.create(estacion=self.consola.estacion,
                               timestamp=self.ahora, temperatura=20)
        self._publicar(cada=30)
        self.assertEqual(self.llamadas, 2)
        self.assertFalse(self.archivo.with_name("candado").exists())

    def test_si_falla_se_reintenta(self):
        with self.assertRaises(CommandError):
            self._publicar(codigo=1, cada=30)
        self.assertFalse(self.archivo.exists())
        self._publicar(cada=30)
        self.assertEqual(self.llamadas, 2)

    def test_automatica_no_sube_codigo_sin_guardar(self):
        with self.assertRaises(CommandError):
            self._publicar(cada=30, git=" M estaciones/views.py")
        self.assertEqual(self.llamadas, 0)
