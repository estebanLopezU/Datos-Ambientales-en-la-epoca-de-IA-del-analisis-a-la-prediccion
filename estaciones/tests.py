# -*- coding: utf-8 -*-
"""
Pruebas del endpoint de recepcion.

Se ejecutan con:
    python manage.py test estaciones

Usan el cliente de pruebas de Django y una base temporal: no tocan db.sqlite3.
"""
import io
import re
import zipfile
from datetime import date, datetime, timedelta

from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone

from estaciones.models import Estacion, Lectura

URL_DATOS = "/api/v1/estaciones/datos/"

LECTURA_VALIDA = {
    "estacion": 24,
    "timestamp": "2026-10-07 22:30:00",
    "temperatura": 18.4,
    "humedad_relativa": 88,
    "precipitacion": 0.0,
    "presion_barometrica": 600.5,
    "velocidad_viento": 1.2,
    "direccion_viento": 110,
    "radiacion_solar": 0.0,
    "evapotranspiracion": 0.0,
}


class EndpointRecepcionTests(TestCase):
    def setUp(self):
        Estacion.objects.create(pk=24, nombre="La Nubia", campus="La Nubia")
        Estacion.objects.create(pk=29, nombre="Palogrande",
                                campus="Palogrande-Postgrados")

    def post(self, datos, **extra):
        return self.client.post(URL_DATOS, data=datos,
                                content_type="application/json", **extra)

    # --- casos que deben funcionar ---

    def test_guarda_lectura_valida(self):
        r = self.post(LECTURA_VALIDA)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Lectura.objects.count(), 1)
        self.assertTrue(r.json()["ok"])

    def test_get_devuelve_documentacion(self):
        r = self.client.get(URL_DATOS)
        self.assertEqual(r.status_code, 200)
        self.assertIn("variables_aceptadas", r.json())

    def test_acepta_lote(self):
        lote = [dict(LECTURA_VALIDA, timestamp=f"2026-10-07 22:{m:02d}:00")
                for m in range(10)]
        r = self.post(lote)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Lectura.objects.count(), 10)

    def test_acepta_timestamp_iso(self):
        r = self.post(dict(LECTURA_VALIDA, timestamp="2026-10-07T22:30:00"))
        self.assertEqual(r.status_code, 201)

    def test_acepta_coma_decimal(self):
        r = self.post(dict(LECTURA_VALIDA, temperatura="18,4"))
        self.assertEqual(r.status_code, 201)
        self.assertAlmostEqual(Lectura.objects.first().temperatura, 18.4, places=3)

    def test_nombre_alternativo_de_estacion(self):
        r = self.post({"codigo": 29, "timestamp": "2026-10-07 22:30:00",
                       "temperatura": 17.0})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Lectura.objects.get().estacion_id, 29)

    # --- idempotencia: lo mas importante del endpoint ---

    def test_reenviar_no_duplica(self):
        self.post(LECTURA_VALIDA)
        r = self.post(LECTURA_VALIDA)
        self.assertEqual(Lectura.objects.count(), 1)
        self.assertEqual(r.json()["duplicadas"], 1)

    def test_lote_con_duplicados_parciales(self):
        lote = [dict(LECTURA_VALIDA, timestamp=f"2026-10-07 22:{m:02d}:00")
                for m in range(5)]
        self.post(lote)
        r = self.post(lote)
        self.assertEqual(Lectura.objects.count(), 5)
        self.assertEqual(r.json()["duplicadas"], 5)

    # --- validacion de valores centinela ---

    def test_rechaza_humedad_255(self):
        r = self.post(dict(LECTURA_VALIDA, humedad_relativa=255))
        # La lectura se guarda, pero con aviso => 207, no 201.
        self.assertEqual(r.status_code, 207)
        self.assertIsNone(Lectura.objects.get().humedad_relativa)  # el valor no
        self.assertTrue(r.json()["rechazados"])

    def test_rechaza_viento_imposible(self):
        self.post(dict(LECTURA_VALIDA, velocidad_viento=113.99))
        self.assertIsNone(Lectura.objects.get().velocidad_viento)

    def test_rechaza_presion_cero(self):
        self.post(dict(LECTURA_VALIDA, presion_barometrica=0))
        self.assertIsNone(Lectura.objects.get().presion_barometrica)

    def test_rechaza_direccion_mayor_a_360(self):
        self.post(dict(LECTURA_VALIDA, direccion_viento=507))
        self.assertIsNone(Lectura.objects.get().direccion_viento)

    def test_guarda_el_resto_si_un_sensor_falla(self):
        r = self.post(dict(LECTURA_VALIDA, temperatura=999))
        self.assertEqual(r.status_code, 207)       # se guardo, con una advertencia
        lec = Lectura.objects.get()
        self.assertIsNone(lec.temperatura)
        self.assertAlmostEqual(lec.presion_barometrica, 600.5, places=3)
        self.assertEqual(r.json()["creadas"], 1)

    # --- peticiones invalidas ---

    def test_rechaza_json_malformado(self):
        r = self.client.post(URL_DATOS, data="{no es json",
                              content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_rechaza_lista_vacia(self):
        self.assertEqual(self.post([]).status_code, 400)

    def test_rechaza_estacion_desconocida(self):
        r = self.post(dict(LECTURA_VALIDA, estacion=99))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Lectura.objects.count(), 0)

    def test_rechaza_sin_estacion(self):
        datos = {k: v for k, v in LECTURA_VALIDA.items() if k != "estacion"}
        self.assertEqual(self.post(datos).status_code, 400)

    def test_rechaza_sin_timestamp(self):
        datos = {k: v for k, v in LECTURA_VALIDA.items() if k != "timestamp"}
        self.assertEqual(self.post(datos).status_code, 400)

    def test_rechaza_timestamp_invalido(self):
        self.assertEqual(
            self.post(dict(LECTURA_VALIDA, timestamp="cualquier cosa")).status_code,
            400)

    def test_no_acepta_delete(self):
        self.assertEqual(self.client.delete(URL_DATOS).status_code, 405)

URL_PRONOSTICO = "/api/v1/estaciones/pronostico/"


class EndpointPronosticoTests(TestCase):
    """Pruebas del endpoint de pronostico (Open-Meteo).

    No se llama a la API externa: solo se verifican las respuestas que no
    dependen de la red (validacion del parametro y estacion sin coordenadas).
    """

    def test_rechaza_estacion_invalida(self):
        r = self.client.get(URL_PRONOSTICO, {"estacion": "xyz"})
        self.assertEqual(r.status_code, 400)

    def test_rechaza_estacion_inexistente(self):
        r = self.client.get(URL_PRONOSTICO, {"estacion": 99})
        self.assertEqual(r.status_code, 400)

    def test_404_si_la_estacion_no_tiene_coordenadas(self):
        Estacion.objects.create(codigo=24, nombre="La Nubia",
                                campus="La Nubia")
        r = self.client.get(URL_PRONOSTICO, {"estacion": 24})
        self.assertEqual(r.status_code, 404)

URL_HISTORIAL = "/api/v1/estaciones/historial/"


class EndpointHistorialTests(TestCase):
    """Pruebas del historial estadistico (drill-down ano/mes/dia/hora).

    Se crean lecturas en fechas concretas para verificar cada nivel y que
    las cascadas invalidas se rechacen con 400.
    """

    def setUp(self):
        # La vista cachea las respuestas del historial; sin esto, una
        # prueba podria ver el cache de otra con los mismos parametros.
        from django.core.cache import cache
        cache.clear()

    @staticmethod
    def _sembrar():
        est = Estacion.objects.create(codigo=24, nombre="La Nubia",
                                      campus="La Nubia")        # Dos anos, dos meses del 2026, y tres dias del sept.
        stamps = [
            "2026-09-01 10:00:00", "2026-09-01 11:00:00",
            "2026-09-02 10:00:00",
            "2026-10-05 10:00:00",
            "2025-03-10 10:00:00",
        ]
        import datetime as dt
        from django.utils import timezone as dj_tz
        zona = dt.timezone(dt.timedelta(hours=-5))   # America/Bogota fija
        for s in stamps:
            Lectura.objects.create(
                estacion=est,
                timestamp=dj_tz.make_aware(dt.datetime.fromisoformat(s), zona),
                temperatura=18.0, precipitacion=0.5)
        return est

    def test_rechaza_estacion_invalida(self):
        r = self.client.get(URL_HISTORIAL, {"estacion": "xyz"})
        self.assertEqual(r.status_code, 400)

    def test_rechaza_estacion_inexistente(self):
        r = self.client.get(URL_HISTORIAL, {"estacion": 99})
        self.assertEqual(r.status_code, 400)

    def test_rechaza_mes_sin_anio(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24, "mes": 9})
        self.assertEqual(r.status_code, 400)

    def test_rechaza_dia_sin_mes(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24,
                                            "anio": 2026, "dia": 15})
        self.assertEqual(r.status_code, 400)

    def test_rechaza_parametros_fuera_de_rango(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24, "mes": 13})
        self.assertEqual(r.status_code, 400)

    def test_nivel_anios_lista_los_anios_con_datos(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24})
        d = r.json()
        self.assertTrue(d["ok"])
        self.assertEqual(d["nivel"], "anio")
        self.assertEqual([f["etiqueta"] for f in d["filas"]],
                         ["2025", "2026"])

    def test_nivel_meses_agrega_lluvia(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24, "anio": 2026})
        d = r.json()
        self.assertEqual(d["nivel"], "mes")
        filas = {f["etiqueta"]: f for f in d["filas"]}
        self.assertEqual(filas["sep 2026"]["lluvia"], 1.5)   # 3 lecturas x0,5
        self.assertEqual(filas["oct 2026"]["lluvia"], 0.5)

    def test_nivel_dias(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24,
                                            "anio": 2026, "mes": 9})
        d = r.json()
        self.assertEqual(d["nivel"], "dia")
        self.assertEqual(len(d["filas"]), 2)                # dias 1 y 2

    def test_nivel_horas(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24,
                                            "anio": 2026, "mes": 9, "dia": 1})
        d = r.json()
        self.assertEqual(d["nivel"], "hora")
        self.assertEqual([f["etiqueta"] for f in d["filas"]],
                         ["10:00", "11:00"])

    def test_crudos_exigen_fecha_completa(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24, "crudos": "1"})
        self.assertEqual(r.status_code, 400)

    def test_crudos_del_dia(self):
        self._sembrar()
        r = self.client.get(URL_HISTORIAL, {"estacion": 24, "anio": 2026,
                                            "mes": 9, "dia": 1, "crudos": "1"})
        d = r.json()
        self.assertEqual(d["nivel"], "crudos")
        self.assertEqual(len(d["filas"]), 2)
        self.assertTrue(all("t" in f for f in d["filas"]))

    def test_agrupacion_no_rompe_el_cursor_debug(self):
        """Regresion: con DEBUG=True el cursor de SQLite interpola la
        consulta con sql % params; el %%Y de los formatos debe llegarle
        como %% para que no reviente. Reproduce el bug que solo saltaba
        con runserver (DEBUG=True) y no en las pruebas (DEBUG=False).
        """
        from django.test.utils import override_settings
        from django.db import connection
        from estaciones.views import _agrupar_por_cubo
        self._sembrar()
        with override_settings(DEBUG=True):
            with connection.cursor():      # asegura wrapper debug activo
                pass
            est = Estacion.objects.get(pk=24)
            filas = list(_agrupar_por_cubo(
                Lectura.objects.filter(estacion=est), "anio"))
        # La semilla tiene lecturas de 2025 y 2026: dos cubos de ano.
        self.assertEqual([f["cubo"] for f in filas],
                         ["2025", "2026"])


class DashboardDatosTests(TestCase):
    """Regresiones de los valores que muestra el dashboard."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.est, _ = Estacion.objects.get_or_create(
            pk=24, defaults={"nombre": "La Nubia", "campus": "La Nubia"})

    def _lectura(self, texto, **campos):
        import datetime as dt
        zona = dt.timezone(dt.timedelta(hours=-5))
        return Lectura.objects.create(
            estacion=self.est,
            timestamp=dt.datetime.fromisoformat(texto).replace(tzinfo=zona),
            **campos)

    def _historial(self, **params):
        return self.client.get(
            URL_HISTORIAL, {"estacion": 24, **params}).json()

    def test_serie_suma_la_lluvia_y_promedia_lo_demas(self):
        self._lectura("2026-09-01 10:00:00", precipitacion=1.0, temperatura=10)
        self._lectura("2026-09-01 10:05:00", precipitacion=2.0, temperatura=20)
        d = self.client.get("/api/v1/estaciones/serie/",
                            {"estacion": 24, "modo": "reciente"}).json()
        self.assertEqual(len(d["datos"]), 1)
        self.assertEqual(d["datos"][0]["precipitacion"], 3.0)
        self.assertEqual(d["datos"][0]["temperatura"], 15.0)

    def test_ultima_incluye_direccion_y_marca_datos_viejos(self):
        self._lectura("2020-01-01 10:00:00", direccion_viento=114)
        e = self.client.get(
            "/api/v1/estaciones/ultima/").json()["estaciones"]["24"]
        self.assertEqual(e["direccion_viento"], 114)
        self.assertFalse(e["en_vivo"])

    def test_ultima_marca_en_vivo_si_es_reciente(self):
        from django.utils import timezone
        Lectura.objects.create(estacion=self.est, timestamp=timezone.now())
        e = self.client.get(
            "/api/v1/estaciones/ultima/").json()["estaciones"]["24"]
        self.assertTrue(e["en_vivo"])

    def test_lluvia_sospechosa_fuera_de_totales_sin_borrarla(self):
        self._lectura("2005-09-30 23:55:00", precipitacion=1.0)
        self._lectura("2005-10-01 00:00:00", precipitacion=50.0)
        self._lectura("2005-12-31 23:55:00", precipitacion=50.0)
        self._lectura("2006-01-01 00:00:00", precipitacion=2.0)
        d = self._historial()
        filas = {f["etiqueta"]: f for f in d["filas"]}
        self.assertEqual(filas["2005"]["lluvia"], 1.0)
        self.assertTrue(filas["2005"]["lluvia_sospechosa"])
        self.assertEqual(filas["2006"]["lluvia"], 2.0)
        self.assertFalse(filas["2006"]["lluvia_sospechosa"])
        self.assertEqual(d["resumen"]["lluvia"], 3.0)
        self.assertEqual(len(d["avisos"]), 1)
        # El dato original se conserva y se puede consultar en crudo.
        crudos = self._historial(anio=2005, mes=10, dia=1, crudos=1)
        self.assertEqual(crudos["filas"][0]["precipitacion"], 50.0)
        self.assertEqual(len(crudos["avisos"]), 1)

    def test_datos_no_suministrados_se_informan(self):
        self._lectura("2004-05-01 10:00:00", temperatura=18.0)
        fila = self._historial()["filas"][0]
        self.assertIsNone(fila["h_avg"])
        self.assertEqual(fila["faltan"]["humedad_relativa"], 100)
        self.assertNotIn("temperatura", fila["faltan"])

    def test_plantilla_muestra_cero_y_no_guiones(self):
        self._lectura("2026-09-01 10:00:00", precipitacion=0.0)
        html = self.client.get("/").content.decode()
        tarjeta = html.split('data-campo="precipitacion"')[1][:80]
        self.assertIn("0,0", tarjeta)

    # ---- resumenes diarios, rangos, comparacion y contexto ----

    def test_resumen_da_lo_mismo_que_las_lecturas(self):
        from estaciones import views
        self._lectura("2025-12-31 23:55:00", temperatura=10, precipitacion=1)
        self._lectura("2026-01-01 00:00:00", temperatura=20, precipitacion=2)
        self._lectura("2026-01-01 05:00:00", temperatura=23, velocidad_viento=3)
        self._lectura("2026-02-01 05:00:00", humedad_relativa=80)
        qs = Lectura.objects.filter(estacion=self.est)
        for nivel in ("anio", "mes", "dia"):
            views._resumenes_al_dia(self.est)
            grupos, total = views._historial_por_resumen(
                self.est, nivel, None, None)
            directo = views._agrupar_por_cubo(qs, nivel)
            self.assertEqual(
                [views._fila_historial(g, nivel, 24) for g in grupos],
                [views._fila_historial(g, nivel, 24) for g in directo])
            self.assertEqual(views._resumen_historial(qs, total),
                             views._resumen_historial(qs))

    def test_resumen_se_actualiza_con_lecturas_nuevas_y_atrasadas(self):
        from estaciones import resumen
        self._lectura("2026-03-02 10:00:00", precipitacion=1)
        self.assertEqual(resumen.actualizar(self.est), 1)
        self.assertEqual(resumen.actualizar(self.est), 0)
        self._lectura("2026-03-02 11:00:00", precipitacion=2)
        self._lectura("2026-03-01 11:00:00", precipitacion=5)   # atrasada
        resumen.actualizar(self.est)
        self.assertEqual([f["l_sum"] for f in resumen.dias(self.est)], [5, 3])

    def test_historial_funciona_si_no_hay_resumenes(self):
        from unittest import mock
        from django.db import OperationalError
        self._lectura("2026-03-02 10:00:00", precipitacion=1)
        with mock.patch("estaciones.resumen.actualizar",
                        side_effect=OperationalError("readonly")):
            d = self._historial()
        self.assertEqual(d["filas"][0]["lluvia"], 1.0)

    def test_historial_de_periodo_sin_datos(self):
        self._lectura("2026-03-02 10:00:00", precipitacion=1)
        d = self._historial(anio=2010)
        self.assertTrue(d["ok"])
        self.assertEqual(d["filas"], [])

    def test_serie_por_rango_y_comparacion(self):
        otra, _ = Estacion.objects.get_or_create(
            pk=29, defaults={"nombre": "Palogrande", "campus": "P"})
        self._lectura("2026-09-01 10:00:00", temperatura=10)
        ultima = self._lectura("2026-09-05 10:00:00", temperatura=20)
        Lectura.objects.create(estacion=otra, timestamp=ultima.timestamp,
                               temperatura=15)
        url = "/api/v1/estaciones/serie/"
        base = {"estacion": 24, "modo": "reciente"}
        self.assertEqual(self.client.get(url, base).json()["puntos"], 1)
        d = self.client.get(url, {**base, "dias": 7, "comparar": 29}).json()
        self.assertEqual(d["puntos"], 2)
        self.assertEqual(d["comparacion"]["datos"][0]["temperatura"], 15.0)
        for malo in ({"dias": 5}, {"dias": "x"}, {"comparar": 24},
                     {"comparar": 99}):
            self.assertEqual(
                self.client.get(url, {**base, **malo}).status_code, 400, malo)

    def test_contexto_compara_con_otros_anios(self):
        import datetime as dt
        from estaciones import resumen
        from estaciones.models import ResumenDiario
        ahora = dt.datetime(2026, 6, 30, 12, tzinfo=dt.timezone.utc)
        for anio in range(2019, 2027):
            for i in range(30):
                ResumenDiario.objects.create(
                    estacion=self.est, dia=dt.date(anio, 6, 30 - i), n=288,
                    t_sum=288 * (20 if anio == 2026 else 18), t_n=288,
                    h_n=0, p_n=0, v_n=0, r_n=0, l_sum=2, l_n=288,
                    primera=ahora, ultima=ahora, hasta_id=1)
        d = resumen.contexto(self.est)["variables"]
        self.assertEqual(d["temperatura"]["diferencia"], 2.0)
        self.assertEqual(d["temperatura"]["anios"], 7)
        self.assertEqual(d["precipitacion"]["normal"], 60.0)
        self.assertIsNone(d["humedad_relativa"])      # no suministrada


class CompararTests(TestCase):
    """Comparador de periodos: /comparar/ y su API."""

    URL = "/api/v1/comparar/"

    @classmethod
    def setUpTestData(cls):
        cls.nubia = Estacion.objects.create(
            codigo=24, nombre="La Nubia", campus="x")
        cls.palo = Estacion.objects.create(
            codigo=29, nombre="Palogrande", campus="x")

    def setUp(self):
        cache.clear()

    def _dia(self, est, dia, temp, lluvia=0.1, horas=range(24)):
        """Dos lecturas por hora local; la segunda, 1 grado mas."""
        base = timezone.make_aware(datetime.combine(dia, datetime.min.time()))
        Lectura.objects.bulk_create([
            Lectura(estacion=est, timestamp=base + timedelta(hours=h, minutes=m),
                    temperatura=temp + h / 10 + (m > 0), humedad_relativa=80,
                    presion_barometrica=600, velocidad_viento=1,
                    radiacion_solar=100, precipitacion=lluvia)
            for h in horas for m in (0, 30)])

    def _get(self, unidad, *periodos, ruta="", **extra):
        r = self.client.get(self.URL + ruta, {
            "unidad": unidad, "p": periodos, **extra})
        return r.json()

    def test_dia_por_hora_exacta(self):
        self._dia(self.nubia, date(2020, 5, 10), 10)
        self._dia(self.nubia, date(2021, 5, 10), 12, lluvia=0)
        a, b = self._get("dia", "24:2020-05-10", "24:2021-05-10")["periodos"]
        self.assertEqual(a["stats"]["t_avg"], 11.65)
        self.assertEqual((a["stats"]["t_min"], a["stats"]["t_max"]), (10, 13.3))
        self.assertEqual(a["cuando"]["t_max"], "10 may 2020, 23:00")
        self.assertEqual(a["stats"]["lluvia"], 4.8)
        self.assertEqual(a["cobertura"]["temperatura"], 100)
        self.assertEqual(len(a["puntos"]), 24)
        self.assertEqual(a["puntos"][3]["precipitacion"], 0.2)
        self.assertEqual(b["stats"]["lluvia"], 0)

    def test_solo_unas_horas(self):
        self._dia(self.nubia, date(2020, 5, 10), 10)
        p = self._get("dia", "24:2020-05-10", horas="6-8")["periodos"][0]
        self.assertEqual([x["i"] for x in p["puntos"]], [6, 7])
        self.assertEqual(p["stats"]["lluvia"], 0.4)
        self.assertEqual(p["cobertura"]["temperatura"], 100)
        p = self._get("dia", "24:2020-05-10", horas="22-2")["periodos"][0]
        self.assertEqual([x["i"] for x in p["puntos"]], [0, 1, 22, 23])

    def test_semana_mes_anio_y_rango(self):
        for d in range(1, 11):
            self._dia(self.nubia, date(2020, 5, d), d)
        j = self._get("semana", "24:2020-05-06")
        self.assertEqual(j["periodos"][0]["etiqueta"], "4 may a 10 may 2020")
        self.assertEqual(j["periodos"][0]["cobertura"]["temperatura"], 100)
        self.assertEqual(len(j["eje"]), 168)
        p = self._get("mes", "24:2020-05")["periodos"][0]
        self.assertEqual(len(p["puntos"]), 10)      # lo que falta no aparece
        self.assertEqual(p["cobertura"]["temperatura"], 32)
        p = self._get("anio", "24:2020")["periodos"][0]
        self.assertEqual([x["i"] for x in p["puntos"]], [4])
        self.assertEqual(p["stats"]["lluvia"], 48.0)
        p = self._get("rango", "24:2020-05-02~2020-05-04")["periodos"][0]
        self.assertEqual([x["i"] for x in p["puntos"]], [0, 1, 2])

    def test_momento_usa_la_lectura_mas_cercana(self):
        self._dia(self.nubia, date(2020, 5, 10), 10)
        p = self._get("momento", "24:2020-05-10T14:25")["periodos"][0]
        self.assertEqual(p["cuando"]["lectura"], "14:30")
        self.assertEqual(p["stats"]["t_avg"], 12.4)
        p = self._get("momento", "24:2019-05-10T14:25")["periodos"][0]
        self.assertEqual((p["stats"], p["puntos"]), ({}, []))

    def test_coincide_con_el_historial(self):
        self._dia(self.nubia, date(2020, 5, 10), 10)
        self._dia(self.nubia, date(2020, 7, 1), 15, horas=range(5))
        h = self.client.get("/api/v1/estaciones/historial/",
                            {"estacion": 24}).json()["filas"][0]
        s = self._get("anio", "24:2020")["periodos"][0]["stats"]
        for campo in ("t_avg", "t_min", "t_max", "h_avg", "lluvia", "p_avg",
                      "v_avg", "v_max", "r_avg", "r_max"):
            self.assertAlmostEqual(h[campo], s[campo], places=2, msg=campo)

    def test_lecturas_nuevas_actualizan_la_hora(self):
        dia = date(2020, 5, 10)
        self._dia(self.nubia, dia, 10, horas=[5])
        self._get("dia", "24:2020-05-10")
        Lectura.objects.create(
            estacion=self.nubia, temperatura=30, timestamp=timezone.make_aware(
                datetime(2020, 5, 10, 5, 45)))
        s = self._get("dia", "24:2020-05-10")["periodos"][0]["stats"]
        self.assertEqual((s["t_max"], s["t_avg"]), (30, 17.33))

    def test_lluvia_sospechosa_fuera(self):
        self._dia(self.nubia, date(2005, 11, 1), 10, lluvia=50)
        p = self._get("dia", "24:2005-11-01")["periodos"][0]
        self.assertIsNone(p["stats"]["lluvia"])
        self.assertEqual(p["cobertura"]["precipitacion"], 0)
        self.assertTrue(p["avisos"])

    def test_parecidos_y_en_comun(self):
        temperaturas = {1: 10, 2: 20, 3: 10.1, 4: 15, 5: 25, 6: 12, 7: 18}
        for d, t in temperaturas.items():
            self._dia(self.nubia, date(2020, 5, d), t)
        self._dia(self.palo, date(2020, 5, 1), 10)
        self._dia(self.nubia, date(2020, 5, 8), 10, horas=range(6))
        j = self._get("dia", "24:2020-05-01", ruta="parecidos/")
        self.assertEqual(j["parecidos"][0]["clave"], "2020-05-03")
        self.assertEqual(j["revisados"], 6)         # el dia 8 esta incompleto
        j = self._get("dia", "24:2020-05-01", ruta="parecidos/", en="otra")
        self.assertEqual([p["estacion"] for p in j["parecidos"]], [29])
        j = self._get("dia", "24:2020-05-08", ruta="parecidos/")
        self.assertIn("faltan datos", j["motivo"])
        s = self._get("dia", "24:2020-05-01", "24:2020-05-05",
                      "24:2020-05-08")["similitud"]
        self.assertIn("Humedad", [r["rasgo"] for r in s["en_comun"]])
        self.assertIn("Temperatura promedio",
                      [r["rasgo"] for r in s["distintos"]])
        self.assertEqual((s["faltan"][0], len(s["faltan"][2])), ([], 5))

    def test_rechaza_lo_mal_escrito(self):
        for unidad, p, extra in (
                ("dia", "24:2020-13-01", {}), ("dia", "99:2020-01-01", {}),
                ("siglo", "24:2020", {}), ("mes", "24:2020-5", {}),
                ("anio", "24:abcd", {}), ("momento", "24:2020-01-01", {}),
                ("rango", "24:2020-02-01~2020-01-01", {}),
                ("rango", "24:2010-01-01~2020-01-01", {}),
                ("dia", "24:2020-01-01", {"horas": "5-5"})):
            self.assertFalse(self._get(unidad, p, **extra)["ok"], (unidad, p))
        self.assertFalse(self._get(
            "anio", *[f"24:{a}" for a in range(2010, 2017)])["ok"])

    def test_pagina(self):
        self.assertContains(self.client.get("/comparar/"),
                            "Todavía no hay datos")
        self._dia(self.nubia, date(2020, 5, 10), 10)
        self.assertContains(self.client.get("/comparar/"), 'id="periodos"')

    # --- Excel ---

    def _excel(self, url):
        """(textos, xml de las graficas) de un .xlsx descargado."""
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, url)
        self.assertIn(".xlsx", r["Content-Disposition"])
        z = zipfile.ZipFile(io.BytesIO(r.content))
        partes = {n: z.read(n).decode() for n in z.namelist()}
        return (partes["xl/sharedStrings.xml"],
                [x for n, x in partes.items() if n.startswith("xl/charts/")],
                [x for n, x in partes.items()
                 if n.startswith("xl/worksheets/sheet")])

    def test_excel_de_la_comparacion(self):
        for d, t in ((1, 10), (2, 20), (3, 10.1), (4, 15), (5, 25), (6, 12)):
            self._dia(self.nubia, date(2020, 5, d), t)
        textos, graficas, hojas = self._excel(
            self.URL + "excel/?unidad=dia&p=24:2020-05-01&p=24:2020-05-05")
        self.assertEqual((len(graficas), len(hojas)), (6, 5))
        self.assertIn("5 may 2020", textos)
        self.assertIn("Los más parecidos a 1 may 2020", textos)
        # 11.65 y 26.65 de promedio: la diferencia es una formula viva.
        self.assertRegex(hojas[0], r"<f>ROUND\(C7-C\$6,1\)</f><v>15(\.0)?</v>")
        for u, p in (("momento", "2020-05-01T10:00"), ("semana", "2020-05-01"),
                     ("mes", "2020-05"), ("anio", "2020"),
                     ("rango", "2020-05-01~2020-05-03"), ("dia", "2019-01-01")):
            self._excel(f"{self.URL}excel/?unidad={u}&p=24:{p}&p=29:{p}")
        self.assertEqual(self.client.get(
            self.URL + "excel/?unidad=dia&p=24:x").status_code, 400)

    def test_excel_del_historial(self):
        self._dia(self.nubia, date(2020, 5, 10), 10)
        self._dia(self.nubia, date(2022, 5, 10), 10)
        self._dia(self.palo, date(2020, 5, 10), 12)
        url = "/api/v1/estaciones/historial/excel/?estacion=24"
        textos, graficas, hojas = self._excel(url + "&comparar=29")
        self.assertEqual((len(graficas), len(hojas)), (11, 4))
        self.assertIn("2021", textos)               # el hueco se ve, vacio
        self.assertIn("Sin datos", textos)
        self.assertIn("Las dos estaciones", self._libro_hojas(
            url + "&comparar=29"))
        for resto in ("&anio=2020", "&anio=2020&mes=5",
                      "&anio=2020&mes=5&dia=10",
                      "&anio=2020&mes=5&dia=10&crudos=1", "&anio=1999"):
            self._excel(url + resto)
        self.assertEqual(self.client.get(
            url.replace("24", "x")).status_code, 400)

    def _libro_hojas(self, url):
        z = zipfile.ZipFile(io.BytesIO(self.client.get(url).content))
        return re.findall(r'<sheet name="([^"]+)"',
                          z.read("xl/workbook.xml").decode())

    def test_un_anio_nuevo_entra_solo(self):
        """Llegan datos de 2027 y todo los incluye sin tocar nada."""
        self._dia(self.nubia, date(2026, 12, 31), 10)
        self._get("anio", "24:2026")
        self.client.get("/api/v1/estaciones/historial/?estacion=24")
        self._dia(self.nubia, date(2027, 1, 1), 20)
        a, b = self._get("anio", "24:2026", "24:2027")["periodos"]
        self.assertEqual((a["stats"]["t_max"], b["stats"]["t_min"]), (13.3, 20))
        self.assertContains(self.client.get("/comparar/"), "2027-01-01")
        cache.clear()                  # el historial se guarda 10 minutos
        filas = self.client.get(
            "/api/v1/estaciones/historial/?estacion=24").json()["filas"]
        self.assertEqual([f["clave"] for f in filas], ["2026", "2027"])
        self.assertEqual(filas[1]["t_min"], 20)
        self.assertIn("2027", self._excel(
            "/api/v1/estaciones/historial/excel/?estacion=24")[0])
        # Una semana a caballo entre los dos anios.
        p = self._get("semana", "24:2027-01-01")["periodos"][0]
        self.assertEqual((p["clave"], len(p["puntos"])), ("2026-12-28", 48))
