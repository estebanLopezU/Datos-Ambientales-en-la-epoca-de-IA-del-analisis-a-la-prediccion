# -*- coding: utf-8 -*-
"""
Pruebas del Predictor IA. Ninguna sale a internet ni gasta cupo.

    python manage.py test estaciones.tests_predictor
"""
import importlib
import io
import json
import math
import urllib.error
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.urls import clear_url_caches
from django.utils import timezone

from estaciones import ia, predictor
from estaciones.models import AnalisisIA, ConsolaAmbient, Estacion, Lectura

BUENA = {"resumen": "Serán tres días parecidos a los anteriores, sin cambios.",
         "escenarios": [{"cuando": "Mañana", "que": "Tarde tibia.",
                         "probabilidad": "alta"}],
         "comparacion": "", "recomendaciones": ["Mirar la tabla."],
         "confianza": "media", "por_que": "Hay varios días de datos."}


def _http(codigo):
    return urllib.error.HTTPError("u", codigo, "x", {}, io.BytesIO())


class IATest(TestCase):
    """Cambio de modelo, cifras y datos que salen."""

    def setUp(self):
        cache.clear()
        for p in (patch.object(ia, "clave", return_value="sk-or-x"),
                  patch.object(ia, "modelos", return_value=["a", "b", "c"])):
            p.start()
            self.addCleanup(p.stop)

    def _explicar(self, *efectos, texto="Consola 1: 21.5 °C.", nombres=None):
        with patch.object(ia, "_llamar", side_effect=efectos) as llamar:
            try:
                return ia.explicar(texto, nombres or {}), llamar
            except ia.SinIA as exc:
                return str(exc), llamar

    def test_pasa_al_siguiente_modelo_y_deja_descansar_al_agotado(self):
        bien = (json.dumps(BUENA), "c")
        r, llamar = self._explicar(_http(429), ("no es json", "b"), bien)
        self.assertEqual(r["modelo"], "c")
        self.assertEqual([x.args[0] for x in llamar.call_args_list],
                         ["a", "b", "c"])
        r, llamar = self._explicar(bien)
        self.assertEqual([x.args[0] for x in llamar.call_args_list], ["c"])

    def test_si_todos_fallan_lo_dice(self):
        r, _ = self._explicar(_http(429), TimeoutError(), _http(404))
        self.assertIn("Ningún modelo", r)

    def test_clave_mala_no_prueba_mas(self):
        r, llamar = self._explicar(_http(401))
        self.assertIn("clave", r)
        self.assertEqual(llamar.call_count, 1)

    def test_cifra_inventada_busca_otro_modelo_o_avisa(self):
        mala = json.dumps({**BUENA, "resumen": "Mañana subirá hasta 37,4 °C "
                                               "por la tarde."})
        r, _ = self._explicar((mala, "a"), (json.dumps(BUENA), "b"))
        self.assertEqual((r["modelo"], r["cifras_dudosas"]), ("b", []))
        cache.clear()
        r, _ = self._explicar(*[(mala, m) for m in "abc"])
        self.assertEqual(r["cifras_dudosas"], ["37,4"])

    def test_cifras_redondeadas_y_con_formato_valen(self):
        r = {**BUENA, "resumen": "Caerán 1.307 mm y habrá 22 °C (21,5)."}
        self.assertEqual(ia.cifras_inventadas(r, "1306.8 mm, 21.5 °C"), [])

    def test_nombre_real_no_sale_y_se_repone_al_volver(self):
        r, llamar = self._explicar(texto="LUNA: 20", nombres={"Consola 1": "LUNA"})
        self.assertIn("No se envió nada", r)
        llamar.assert_not_called()
        dicho = json.dumps({**BUENA, "comparacion": "Consola 1 frente a "
                                                    "Consola 10."})
        r, _ = self._explicar((dicho, "a"), nombres={"Consola 1": "LUNA"})
        self.assertEqual(r["respuesta"]["comparacion"],
                         "LUNA frente a Consola 10.")

    def test_exige_proveedor_que_no_guarde(self):
        class Resp(io.BytesIO):
            pass
        cuerpo = json.dumps({"model": "a", "choices": [
            {"message": {"content": "{}"}}]}).encode()
        with patch("urllib.request.urlopen", return_value=Resp(cuerpo)) as u:
            ia._llamar("a", "texto", "sk-or-x")
        enviado = json.loads(u.call_args.args[0].data)
        self.assertEqual(enviado["provider"], {"data_collection": "deny"})

    def test_error_dentro_de_un_200(self):
        cuerpo = json.dumps({"error": {"code": 429}}).encode()
        with patch("urllib.request.urlopen", return_value=io.BytesIO(cuerpo)):
            with self.assertRaises(ValueError):
                ia._llamar("a", "texto", "sk-or-x")


class PredictorTest(TestCase):
    API = "/api/v1/predictor/"

    @classmethod
    def setUpTestData(cls):
        # Doce anios: cada mes con su temperatura, y la B siempre 3 °C menos.
        cls.a = Estacion.objects.create(codigo=24, nombre="La Nubia", campus="x")
        cls.b = Estacion.objects.create(codigo=29, nombre="Palogrande", campus="x")
        ahora = timezone.localtime()
        filas = []
        t = ahora.replace(year=ahora.year - 12, month=1, day=1, hour=0,
                          minute=0, second=0, microsecond=0)
        while t < ahora:
            for est, resta in ((cls.a, 0), (cls.b, 3)):
                filas.append(Lectura(
                    estacion=est, timestamp=t, precipitacion=1,
                    temperatura=20 + t.month % 3 - resta, humedad_relativa=80))
            t += timedelta(hours=6)
        # Dos consolas con 10 dias de un ciclo diario exacto; Sol, 3 °C mas.
        for pk, codigo, extra in (("LUNA", 99, 0), ("SOL", 98, 3)):
            est = Estacion.objects.create(codigo=codigo, nombre=pk, campus="x")
            ConsolaAmbient.objects.create(device_id=pk, nombre=pk, estacion=est,
                                          ip_origen="192.168.1.77")
            for i in range(10 * 24 * 4):
                t = ahora - timedelta(minutes=15 * i)
                h = t.hour + t.minute / 60
                filas.append(Lectura(
                    estacion=est, timestamp=t, humedad_relativa=70,
                    temperatura=18 + extra
                    - 5 * math.cos(2 * math.pi * (h - 3) / 24)))
        Lectura.objects.bulk_create(filas, batch_size=2000)

    def setUp(self):
        cache.clear()
        for p in (patch.object(predictor, "open_meteo", return_value=None),
                  # Los datos de prueba son uno cada 6 horas, no cada 5 minutos.
                  patch.object(predictor.resumen, "LECTURAS_DIA", 4)):
            p.start()
            self.addCleanup(p.stop)
        self.anio = timezone.localtime().year + 1

    def _get(self, tipo, **q):
        return self.client.get(f"{self.API}{tipo}/", q)

    def _ia(self, tipo, datos, **extra):
        return self.client.post(self.API + "ia/", json.dumps(
            {"tipo": tipo, "datos": datos}), content_type="application/json",
            **extra)

    def test_anio_siguiente(self):
        j = self._get("anios", estacion=24, anio=self.anio).json()
        t = j["variables"]["temperatura"]
        self.assertEqual(len(t["meses"]), 12)
        for i, f in enumerate(t["meses"], 1):
            self.assertAlmostEqual(f["valor"], 20 + i % 3, delta=0.3)
            self.assertTrue(f["min"] <= f["valor"] <= f["max"])
        self.assertIsNone(j["variables"]["radiacion_solar"])   # nunca medida

    def test_comparacion_entre_estaciones(self):
        j = self._get("comparar", estacion=24, contra=29, anio=self.anio).json()
        self.assertAlmostEqual(
            j["variables"]["temperatura"]["total"]["dif"], 3, delta=0.2)

    def test_consola_sigue_el_ciclo_del_dia(self):
        c = self._get("consolas", consolas="LUNA").json()["consolas"][0]
        self.assertTrue(c["fresca"])
        self.assertEqual(len(c["puntos"]), predictor.HORAS)
        for f in c["puntos"]:
            h = int(f["t"][11:13])
            real = 18 - 5 * math.cos(2 * math.pi * (h - 3) / 24)
            self.assertAlmostEqual(f["temperatura"]["valor"], real, delta=1)

    def test_consolas_comparadas(self):
        j = self._get("consolas", consolas="SOL,LUNA").json()
        self.assertAlmostEqual(
            j["pares"][0]["variables"]["temperatura"]["dif"], 3, delta=0.1)

    def test_lo_que_sale_es_anonimo(self):
        for tipo, q in (("anios", {"estacion": 24, "anio": self.anio}),
                        ("comparar", {"estacion": 24, "contra": 29,
                                      "anio": self.anio}),
                        ("consolas", {"consolas": "LUNA,SOL"})):
            texto = self._get(tipo, **q).json()["envio"]
            for privado in ("Nubia", "Palogrande", "LUNA", "SOL ", "192.168",
                            "UNAL", "Manizales"):
                self.assertNotIn(privado, texto, tipo)

    def test_peticiones_malas(self):
        for tipo, q in (("anios", {}), ("anios", {"estacion": 99, "anio": 2027}),
                        ("anios", {"estacion": 24, "anio": 1800}),
                        ("comparar", {"estacion": 24, "contra": 24,
                                      "anio": self.anio}),
                        ("comparar", {"estacion": 24, "contra": "x",
                                      "anio": self.anio}),
                        ("consolas", {}), ("consolas", {"consolas": "NADA"})):
            self.assertEqual(self._get(tipo, **q).status_code, 400, (tipo, q))
        self.assertEqual(self._get("otra").status_code, 404)
        for cuerpo in ("", "[]", '{"tipo":"anios"}', '{"tipo":"x","datos":{}}'):
            r = self.client.post(self.API + "ia/", cuerpo,
                                 content_type="application/json")
            self.assertEqual(r.status_code, 400, cuerpo)

    def test_ia_se_guarda_y_no_se_repite(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        with patch.object(ia, "explicar", return_value={
                "respuesta": BUENA, "modelo": "m", "cifras_dudosas": []}) as e:
            for _ in range(2):
                self.assertEqual(self._ia("anios", q).json()["analisis"]
                                 ["respuesta"], BUENA)
            self.assertEqual(e.call_count, 1)
        self.assertEqual(AnalisisIA.objects.count(), 1)
        self.assertEqual(self._get("anios", **q).json()["analisis"]["modelo"], "m")

    def test_ia_solo_desde_este_pc(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        with patch.object(ia, "explicar") as e:
            self.assertEqual(self._ia(
                "anios", q, REMOTE_ADDR="192.168.1.9").status_code, 403)
            e.assert_not_called()

    def test_sin_clave_los_numeros_siguen(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        with patch.object(ia, "clave", return_value=""):
            r = self._ia("anios", q)
            self.assertEqual(r.status_code, 503)
            self.assertIn("clave_ia", r.json()["error"])
            self.assertEqual(self._get("anios", **q).status_code, 200)

    def test_la_clave_no_llega_al_navegador(self):
        with patch.object(ia, "clave", return_value="sk-or-secreta"):
            r = self.client.get("/predictor/")
        self.assertContains(r, "Predictor IA")
        self.assertNotContains(r, "sk-or-")

    def test_no_existe_en_internet(self):
        def recargar():
            from est_campus import urls
            importlib.reload(urls)
            clear_url_caches()
        self.addCleanup(recargar)
        with self.settings(SOLO_LECTURA=True):
            recargar()
            for ruta in ("/predictor/", self.API + "anios/"):
                self.assertEqual(self.client.get(ruta).status_code, 404)
            self.assertEqual(self._ia("anios", {}).status_code, 404)
            self.assertNotContains(self.client.get("/"), "/predictor/")
            self.assertEqual(ia.clave(), "")

    def test_consolas_ficticias_nunca_en_la_base_real(self):
        with patch.dict(settings.DATABASES["default"], NAME="db.sqlite3"):
            with self.assertRaises(CommandError):
                call_command("consolas_prueba")
        self.assertFalse(ConsolaAmbient.objects.filter(pk="PRUEBA1").exists())
