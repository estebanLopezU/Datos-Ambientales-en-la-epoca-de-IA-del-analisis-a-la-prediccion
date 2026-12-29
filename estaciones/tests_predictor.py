# -*- coding: utf-8 -*-
"""
Pruebas del Predictor IA. Ninguna sale a internet ni gasta cupo.

    python manage.py test estaciones.tests_predictor
"""
import importlib
import io
import json
import math
import sqlite3
import threading
import urllib.error
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import Client, SimpleTestCase, TestCase
from django.urls import clear_url_caches
from django.utils import timezone

from estaciones import ia, predictor, privacidad
from estaciones.apps import solo_chat
from estaciones.models import (
    ConsolaAmbient, ConversacionIA, Estacion, Lectura, MensajeIA)

def _http(codigo, detalle=b""):
    return urllib.error.HTTPError("u", codigo, "x", {}, io.BytesIO(detalle))


class IATest(TestCase):
    """Competencia entre modelos, cifras y nombres."""

    def setUp(self):
        for p in (patch.object(ia, "clave", return_value="sk-or-x"),
                  patch.object(ia, "rapidos", return_value=["a", "b"]),
                  patch.object(ia, "LENTOS", ("lento",)),
                  patch.object(ia, "RONDA_S", 0.01)):
            p.start()
            self.addCleanup(p.stop)

    def _preguntar(self, nvidia=False, **modelos):
        """modelos: nombre=lista de textos, excepciones o eventos a esperar."""
        usados = []

        def transmitir(modelo, mensajes, llave):
            usados.append(modelo)
            for x in modelos.get(modelo, [_http(429)]):
                if isinstance(x, Exception):
                    raise x
                if isinstance(x, threading.Event):
                    x.wait(5)
                    continue
                yield x, modelo
        with patch.object(ia, "_transmitir", transmitir):
            try:
                return list(ia.conversar([], nvidia=nvidia)), usados
            except ia.SinIA as exc:
                return str(exc), usados

    def test_rapido_libre_no_despierta_al_lento(self):
        r, usados = self._preguntar(b=["", "Ho", "Hola"])
        self.assertEqual(r, [("Ho", "b"), ("Hola", "b")])
        self.assertEqual(usados, ["a", "b"])

    def test_rapidos_llenos_contesta_el_lento(self):
        r, usados = self._preguntar(lento=["Hola"])
        self.assertEqual(r, [("Hola", "lento")])

    def test_mientras_piensa_el_lento_se_libera_un_rapido(self):
        nunca, veces = threading.Event(), []
        self.addCleanup(nunca.set)

        def transmitir(modelo, mensajes, llave):
            veces.append(modelo)
            if modelo == "lento":
                nunca.wait(5)
            elif veces.count("a") < 3:
                raise _http(429)
            yield "Hola", modelo
        with patch.object(ia, "_transmitir", transmitir):
            self.assertEqual(list(ia.conversar([])), [("Hola", "a")])

    def test_si_se_corta_a_medias_sigue_otro(self):
        r, _ = self._preguntar(a=["Med", TimeoutError()], b=["Hola"])
        self.assertEqual(r[-1], ("Hola", "b"))

    def test_si_todos_fallan_lo_dice(self):
        r, _ = self._preguntar(a=[_http(404)], b=[ValueError()],
                               lento=[TimeoutError()])
        self.assertIn("llenos", r)

    def test_clave_mala_o_cupo_del_dia(self):
        r, _ = self._preguntar(a=[_http(401)])
        self.assertIn("clave", r)
        r, _ = self._preguntar(
            a=[_http(429, b"Rate limit exceeded: free-models-per-day")])
        self.assertIn("cupo", r)

    def test_nvidia_solo_con_permiso(self):
        nv = {ia.DE_NVIDIA[0]: ["Hola"], "lento": [_http(404)]}
        for permiso in (False, True):
            with patch.object(ia, "rapidos", return_value=["a"]), \
                    patch.object(ia, "TIEMPO_S", 0.5):
                r, usados = self._preguntar(nvidia=permiso, **nv)
            self.assertEqual(ia.DE_NVIDIA[0] in usados, permiso)
            self.assertEqual(r == [("Hola", ia.DE_NVIDIA[0])], permiso)

    def test_sin_cupo_en_openrouter_contesta_nvidia(self):
        agotado = [_http(429, b"free-models-per-day")]
        r, _ = self._preguntar(nvidia=True, a=agotado, lento=[_http(404)],
                               **{ia.DE_NVIDIA[0]: ["Hola"]})
        self.assertEqual(r, [("Hola", ia.DE_NVIDIA[0])])

    def test_nvidia_primero_no_gasta_openrouter(self):
        r, usados = self._preguntar(nvidia=True, a=["No"], **{
            ia.DE_NVIDIA[0]: ["Hola"]})
        self.assertEqual((r, usados), (
            [("Hola", ia.DE_NVIDIA[0])], [ia.DE_NVIDIA[0]]))

    def test_si_nvidia_falla_o_tarda_contesta_openrouter(self):
        r, usados = self._preguntar(nvidia=True, a=["Hola"])
        self.assertEqual(r, [("Hola", "a")])
        self.assertEqual(usados, [*ia.DE_NVIDIA, "a"])
        nunca = threading.Event()
        self.addCleanup(nunca.set)
        with patch.object(ia, "ESPERA_NVIDIA_S", 0.05):
            r, _ = self._preguntar(nvidia=True, a=["Hola"], **{
                ia.DE_NVIDIA[0]: [nunca]})
        self.assertEqual(r, [("Hola", "a")])

    def test_nunca_modelos_de_pago(self):
        patch.stopall()
        with patch.object(ia, "_ajustes", return_value={
                "OPENROUTER_MODELOS": "caro/modelo, otro/gratis:free"}):
            self.assertEqual(ia.rapidos(), ["otro/gratis:free", *ia.RAPIDOS])
        for m in (*ia.RAPIDOS, *ia.LENTOS):
            self.assertTrue(m.endswith((":free", "/free")), m)

    def test_cada_clave_va_a_su_dueno(self):
        for modelo, sitio in (("a", "openrouter.ai"),
                              (ia.DE_NVIDIA[0], "api.nvidia.com")):
            with patch("urllib.request.urlopen", return_value=io.BytesIO(
                    b'data: {"choices": [{"delta": {"content": "x"}}]}')) as u:
                list(ia._transmitir(modelo, [], "k"))
            self.assertIn(sitio, u.call_args.args[0].full_url)

    def test_transmision_y_proveedor_que_no_guarda(self):
        lineas = [b": OPENROUTER PROCESSING\n", b"\n"] + [
            b"data: " + json.dumps(
                {"model": "m", "choices": [{"delta": {"content": t}}]}).encode()
            + b"\n" for t in ("Ho", "la")] + [b"data: [DONE]\n"]
        with patch("urllib.request.urlopen",
                   return_value=io.BytesIO(b"".join(lineas))) as u:
            r = list(ia._transmitir("a", [], "sk-or-x"))
        self.assertEqual(r[0][0], "")
        self.assertEqual(r[-1], ("Hola", "m"))
        enviado = json.loads(u.call_args.args[0].data)
        self.assertEqual(enviado["provider"], {"data_collection": "deny"})

    def test_error_dentro_de_un_200_o_vacio(self):
        for cuerpo in (b'data: {"error": {"code": 429}}\n', b"data: [DONE]\n"):
            with patch("urllib.request.urlopen", return_value=io.BytesIO(cuerpo)):
                with self.assertRaises(ValueError):
                    list(ia._transmitir("a", [], "sk-or-x"))

    def test_cifras(self):
        self.assertEqual(ia.cifras_inventadas(
            "Caerán 1.307 mm y habrá 22 °C (21,5) a las 15.",
            "1306.8 mm, 21.5 °C"), [])
        self.assertEqual(ia.cifras_inventadas("Hasta 37,4 °C", "21.5"), ["37,4"])

    def test_limpia_formato(self):
        self.assertEqual(ia.limpiar("<think>x</think># Hoy\n**Calor**\n* uno"),
                         "Hoy\nCalor\n- uno")


class PrivacidadTest(SimpleTestCase):
    """Lo que nunca puede salir, y lo que no hay que estropear."""

    def test_datos_personales(self):
        for texto, privado in (
                ("Soy Juan Pérez, ¿lloverá?", "Juan Pérez"),
                ("me llamo yurleidy gomez y quiero saber", "yurleidy gomez"),
                ("¿Qué le digo a Yurleidy Gómez?", "Yurleidy"),
                ("La profesora Restrepo va a salir", "Restrepo"),
                ("dile a carlos que mañana no", "carlos"),
                ("Ana María quiere ir", "Ana"),
                ("escribe a ana.p@unal.edu.co", "ana.p"),
                ("mi celular es 300 123 4567", "4567"),
                ("llámame al +57 (300) 123-4567", "123"),
                ("cédula 1.053.123.456", "456"), ("cc 1053123456", "1053"),
                ("vivo en la calle 65 # 26-10", "65"),
                ("vivo en Barrio Palermo", "Palermo"),
                ("mira https://intranet.x.co/a", "intranet"),
                ("el servidor 192.168.1.40", "192"),
                ("equipo 00:1A:2B:3C:4D:5E", "1A"),
                ("la contraseña es gato12", "gato12"),
                ("uso sk-or-" + "0123456789abcdef0123", "sk-or"),
                ("estoy en 5.0689, -75.5174", "5.06"),
                ("¿Cómo va en Manizales, Caldas?", "Caldas")):
            limpio, ocultos = privacidad.personales(texto)
            self.assertNotIn(privado, limpio, texto)
            self.assertTrue(ocultos, texto)

    def test_no_estropea_las_preguntas(self):
        for texto in (
                "¿Lloverá más en Mayo que en Junio de 2027?",
                "Compara 2017 2018 2019 con el 29-12-2026",
                "¿Fue mayor el 2026-05-10 o el 3/4/2022?",
                "Estación A frente a Consola 1: 1.306,8 mm y 19,6 °C",
                "¿Hará sol? ¿Afecta El Niño? Dame la clave del cambio",
                "¿Cuál fue el mes más seco entre 2015-2020?",
                "Explícame esta predicción", "¿Y el Lunes a las 15:00?"):
            self.assertEqual(privacidad.personales(texto), (texto, []))

    def test_nombres_de_ida_y_vuelta(self):
        n = privacidad.Nombres(
            {"Estación A": "La Nubia", "Consola 1": "LUNA", "Consola 10": "Sur"},
            [("Nubia", "Estación A")])
        self.assertEqual(n.proteger("¿La nubia o nubia? luna")[0],
                         "¿Estación A o Estación A? Consola 1")
        self.assertEqual(n.mostrar("Consola 1, Consola 10 y estación A"),
                         "LUNA, Sur y La Nubia")
        self.assertTrue(n.fuga("dato de Luna"))
        self.assertTrue(n.fuga("en 10.0.0.5"))
        self.assertFalse(n.fuga("Consola 1: 21.5 °C, 1306.8 mm"))
        comun = privacidad.Nombres({"Consola 1": "Consola 2", "Consola 3": "Lluvia"})
        self.assertFalse(comun.fuga("Consola 2. Lluvia de 1 a 6 h"))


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

    def _ia(self, tipo, datos, pregunta="¿Cómo será?", charla=None, **extra):
        return self.client.post(self.API + "ia/", json.dumps(
            {"tipo": tipo, "datos": datos, "pregunta": pregunta,
             "conversacion": charla}), content_type="application/json", **extra)

    def _hablar(self, *args, dice="Será parecido.", **kw):
        """-> (ultima linea de la respuesta, mensajes enviados a la IA)"""
        with patch.object(ia, "conversar",
                          return_value=iter([(dice, "m")])) as c:
            r = self._ia(*args, **kw)
            lineas = [json.loads(x) for x in
                      b"".join(r.streaming_content).decode().splitlines()]
        return lineas[-1], c.call_args.args[0]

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
        for tipo, q in (("anios", {"estacion": "24", "anio": str(self.anio)}),
                        ("comparar", {"estacion": "29", "contra": "24",
                                      "anio": str(self.anio)}),
                        ("consolas", {"consolas": ["LUNA", "SOL"]})):
            j, enviado = self._hablar(
                tipo, q, "¿La Nubia, palogrande o luna en 2020? Soy a@b.co")
            j, enviado = self._hablar(tipo, q, "¿Y sol?", j["conversacion"])
            texto = json.dumps(enviado, ensure_ascii=False)
            self.assertIn("Medido por año", texto)
            for privado in ("nubia", "palogrande", "luna", "192.168",
                            "a@b.co", "manizales"):
                self.assertNotIn(privado, texto.lower(), tipo)
            self.assertNotRegex(texto.lower(), r"\bsol\b")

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
        for cuerpo in ("", "[]", '{"tipo":"anios"}',
                       '{"tipo":"x","datos":{},"pregunta":"a"}',
                       '{"tipo":"anios","datos":{},"pregunta":" "}',
                       '{"tipo":"anios","datos":{},"pregunta":"hola"}'):
            r = self.client.post(self.API + "ia/", cuerpo,
                                 content_type="application/json")
            self.assertEqual(r.status_code, 400, cuerpo)
        q = {"estacion": "24", "anio": str(self.anio)}
        self.assertEqual(self._ia("anios", q, "a" * 501).status_code, 400)
        self.assertEqual(self._ia("anios", q, charla=999).status_code, 404)

    def test_conversacion_con_memoria_e_historial(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        j, _ = self._hablar("anios", q, "¿Lloverá en La Nubia?",
                            dice="En Estación A sí, 987 mm.")
        self.assertEqual(j["fin"]["respuesta"], "En La Nubia sí, 987 mm.")
        self.assertEqual(j["fin"]["cifras_dudosas"], ["987"])
        pk = j["conversacion"]
        j, enviado = self._hablar("anios", q, "¿Y en marzo?", pk)
        self.assertEqual(j["conversacion"], pk)
        self.assertEqual([m["role"] for m in enviado],
                         ["user", "assistant", "user"])
        self.assertEqual(enviado[0]["content"], "¿Lloverá en Estación A?")
        h = self._get("ia/historial").json()["conversaciones"]
        self.assertEqual([c["titulo"] for c in h], ["¿Lloverá en La Nubia?"])
        m = self._get("ia/historial", id=pk).json()["mensajes"]
        self.assertEqual([x["pregunta"] for x in m],
                         ["¿Lloverá en La Nubia?", "¿Y en marzo?"])
        self.client.post(self.API + "ia/borrar/", json.dumps({"id": pk}),
                         content_type="application/json")
        self.assertEqual(MensajeIA.objects.count(), 0)
        self.assertEqual(self._get("ia/historial", id=pk).status_code, 404)

    def test_barrera_final(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        with patch.object(privacidad.Nombres, "fuga", return_value=True), \
                patch.object(ia, "conversar") as c:
            r = self._ia("anios", q)
            self.assertIn("No se envió nada", r.json()["error"])
            c.assert_not_called()

    def test_avisa_lo_que_oculto_y_aqui_lo_guarda_completo(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        with patch.object(ia, "conversar", return_value=iter([("Sí.", "m")])) as c:
            r = b"".join(self._ia("anios", q, "Soy Juan Pérez, ¿lloverá?")
                         .streaming_content).decode().splitlines()
        self.assertEqual(json.loads(r[0]), {"ocultos": ["nombre"]})
        self.assertNotIn("Juan", json.dumps(c.call_args.args[0]))
        self.assertIn("Juan", MensajeIA.objects.get().pregunta)

    def test_la_pregunta_trae_el_anio_y_el_mes(self):
        anio = self.anio - 3
        q = {"estacion": "24", "anio": str(self.anio)}
        _, enviado = self._hablar(
            "anios", q, f"¿Cómo fue mayo de {anio} en Nubia y Palogrande?")
        texto = enviado[-1]["content"]
        self.assertIn(f"Medido por mes en Estación A, {anio}", texto)
        self.assertIn(f"Medido por día en Estación B, mayo de {anio}", texto)

    def test_solo_se_manda_lo_que_se_pregunta(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        _, enviado = self._hablar("anios", q, "¿Cuánto lloverá?")
        texto = enviado[-1]["content"]
        self.assertIn("Lluvia (mm)", texto)
        self.assertNotIn("emperatura", texto)
        self.assertNotIn("Estación B", texto)

    def test_ia_e_historial_solo_desde_este_pc(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        fuera = {"REMOTE_ADDR": "192.168.1.9"}
        with patch.object(ia, "conversar") as c:
            self.assertEqual(self._ia("anios", q, **fuera).status_code, 403)
            c.assert_not_called()
        self.assertEqual(self.client.get(
            self.API + "ia/historial/", **fuera).status_code, 403)
        self.assertEqual(self.client.post(
            self.API + "ia/borrar/", "{}", content_type="application/json",
            **fuera).status_code, 403)

    def test_sin_clave_los_numeros_siguen(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        with patch.object(ia, "clave", return_value=""):
            r = b"".join(self._ia("anios", q).streaming_content).decode()
            self.assertIn("clave_ia", json.loads(r)["error"])
            self.assertEqual(self._get("anios", **q).status_code, 200)
        self.assertEqual(ConversacionIA.objects.count(), 0)

    def test_la_clave_no_llega_al_navegador(self):
        with patch.object(ia, "clave", return_value="sk-or-secreta"):
            r = self.client.get("/predictor/")
        self.assertContains(r, "Predictor IA")
        self.assertNotContains(r, "sk-or-")

    def test_nvidia_apagada_si_no_se_pide(self):
        q = {"estacion": "24", "anio": str(self.anio)}
        with patch.object(ia, "conversar", return_value=iter([("a", "m")])) as c:
            b"".join(self._ia("anios", q).streaming_content)
            self.assertIs(c.call_args.kwargs["nvidia"], False)

    def _recargar(self):
        from est_campus import urls
        importlib.reload(urls)
        clear_url_caches()

    def test_en_la_pagina_publica_hay_numeros_y_no_chat(self):
        self.addCleanup(self._recargar)
        with self.settings(SOLO_LECTURA=True):
            self._recargar()
            self.assertContains(self.client.get("/predictor/"),
                                'id="chat" hidden')
            self.assertEqual(self._get(
                "anios", estacion=24, anio=self.anio).status_code, 200)
            self.assertEqual(self._get("ia/historial").status_code, 404)
            self.assertEqual(self._ia("anios", {}).status_code, 405)
            self.assertEqual(ia.clave(), "")

    def test_enlace_con_chat_para_varias_personas(self):
        self.addCleanup(self._recargar)
        q = {"estacion": "24", "anio": str(self.anio)}
        self._hablar("anios", q, "Pregunta de este PC")
        ana, beto = Client(), Client()
        with self.settings(SOLO_LECTURA=True, CHAT_ABIERTO=True):
            self._recargar()

            def pregunta(quien, texto="¿Lloverá?", charla=None):
                with patch.object(ia, "conversar", return_value=iter(
                        [None, ("Sí.", "m")])) as c:
                    r = quien.post(self.API + "ia/", json.dumps(
                        {"tipo": "anios", "datos": q, "pregunta": texto,
                         "conversacion": charla, "nvidia": True}),
                        content_type="application/json", secure=True)
                    if r.streaming:
                        r.lineas = [json.loads(x) for x in b"".join(
                            r.streaming_content).decode().splitlines()]
                        self.assertIs(c.call_args.kwargs["nvidia"], False)
                    return r

            def historial(quien, **p):
                return quien.get(self.API + "ia/historial/", p, secure=True)
            self.assertEqual(pregunta(ana).status_code, 403)    # sin entrar
            for x in (ana, beto):
                self.assertNotContains(x.get("/predictor/", secure=True), "nvapi")
            pk = pregunta(ana, "De Ana").lineas[-1]["conversacion"]
            self.assertEqual([c["titulo"] for c in historial(
                ana).json()["conversaciones"]], ["De Ana"])
            self.assertEqual(historial(beto).json()["conversaciones"], [])
            self.assertEqual(historial(beto, id=pk).status_code, 404)
            self.assertEqual(pregunta(beto, charla=pk).status_code, 404)
            beto.post(self.API + "ia/borrar/", json.dumps({"id": pk}),
                      content_type="application/json", secure=True)
            self.assertEqual(historial(ana, id=pk).status_code, 200)
            for _ in range(12):                     # sin tope por persona
                self.assertIn("fin", pregunta(beto).lineas[-1])
            for ruta in ("/admin/", "/api/v1/estaciones/datos/",
                         "/api/v1/ambient/consolas/crear/"):
                self.assertEqual(self.client.post(ruta).status_code, 404)

    def test_por_el_enlace_solo_se_escribe_el_chat(self):
        c = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(c.close)
        for t in ("estaciones_mensajeia", "estaciones_lectura"):
            c.execute(f"CREATE TABLE {t} (a)")
        c.set_authorizer(solo_chat)
        c.execute("INSERT INTO estaciones_mensajeia VALUES (1)")
        self.assertEqual(c.execute(
            "SELECT count(*) FROM estaciones_lectura").fetchone(), (0,))
        for sql in ("INSERT INTO estaciones_lectura VALUES (1)",
                    "DELETE FROM estaciones_lectura",
                    "UPDATE estaciones_lectura SET a=1",
                    "DROP TABLE estaciones_mensajeia", "CREATE TABLE x (a)",
                    "ATTACH 'x.db' AS x"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                c.execute(sql)

    def test_consolas_ficticias_nunca_en_la_base_real(self):
        with patch.dict(settings.DATABASES["default"], NAME="db.sqlite3"):
            with self.assertRaises(CommandError):
                call_command("consolas_prueba")
        self.assertFalse(ConsolaAmbient.objects.filter(pk="PRUEBA1").exists())
