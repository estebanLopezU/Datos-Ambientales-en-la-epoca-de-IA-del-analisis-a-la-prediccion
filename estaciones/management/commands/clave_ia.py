# -*- coding: utf-8 -*-
"""
Guarda la clave de OpenRouter (o de NVIDIA) en este PC, sin mostrarla.

    python manage.py clave_ia
    python manage.py clave_ia --nvidia

Queda en .env.openrouter, que ni git ni Vercel suben.
"""
import getpass
import json
import urllib.error
import urllib.request

from django.core.management.base import BaseCommand, CommandError

from estaciones import ia


class Command(BaseCommand):
    help = "Guarda la clave de OpenRouter para el Predictor IA"

    def add_arguments(self, parser):
        parser.add_argument("--nvidia", action="store_true",
                            help="Guarda la de NVIDIA en vez de la de OpenRouter")

    def handle(self, *args, **op):
        # La lista de modelos de NVIDIA responde sin mirar la clave: esa solo
        # se comprueba por su forma.
        quien, variable, empieza = (
            ("NVIDIA", "NVIDIA_API_KEY", "nvapi-") if op["nvidia"]
            else ("OpenRouter", "OPENROUTER_API_KEY", "sk-or-"))
        clave = getpass.getpass(f"Pega la clave de {quien} (no se ve): ").strip()
        if not clave.startswith(empieza):
            raise CommandError(f"No parece una clave de {quien} ({empieza}...).")
        if not op["nvidia"]:
            self._comprobar(clave)
        otras = [f"{k}={v}" for k, v in ia._ajustes().items() if k != variable]
        ia.ARCHIVO_CLAVE.write_text(
            "\n".join([f"{variable}={clave}", *otras]) + "\n",
            encoding="utf-8")
        self.stdout.write("Clave guardada.")

    @staticmethod
    def _comprobar(clave):
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/key",
            headers={"Authorization": f"Bearer {clave}",
                     "User-Agent": "est-campus-unal/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                json.load(r)
        except urllib.error.HTTPError as exc:
            raise CommandError(
                f"OpenRouter no la aceptó (HTTP {exc.code}).") from None
        except OSError:
            raise CommandError("Sin conexión: no se guardó nada.") from None
