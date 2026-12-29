# -*- coding: utf-8 -*-
"""
Guarda la clave de OpenRouter en este PC, sin mostrarla en pantalla.

    python manage.py clave_ia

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

    def handle(self, *args, **op):
        clave = getpass.getpass("Pega la clave de OpenRouter (no se ve): ").strip()
        if not clave.startswith("sk-or-"):
            raise CommandError("No parece una clave de OpenRouter (sk-or-...).")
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
        otras = [f"{k}={v}" for k, v in ia._ajustes().items()
                 if k != "OPENROUTER_API_KEY"]
        ia.ARCHIVO_CLAVE.write_text(
            "\n".join([f"OPENROUTER_API_KEY={clave}", *otras]) + "\n",
            encoding="utf-8")
        self.stdout.write("Clave guardada y comprobada.")
