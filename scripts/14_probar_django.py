# -*- coding: utf-8 -*-
"""Ejecuta los chequeos y pruebas de Django. Evita el escapado de PowerShell."""
import subprocess
import sys
from pathlib import Path

BASE = str(Path(__file__).resolve().parents[1])
PY = sys.executable  # el mismo Python con que se ejecuta este script


def run(args, titulo):
    print("=" * 70)
    print(titulo)
    print("=" * 70)
    r = subprocess.run([PY] + args, cwd=BASE, capture_output=True, text=True)
    print(((r.stdout or "") + (r.stderr or "")).rstrip())
    print(f"[exit {r.returncode}]\n")
    return r.returncode


rc = run(["manage.py", "check"], "CHECK")
rc |= run(["manage.py", "test", "estaciones", "-v", "2"], "PRUEBAS")
sys.exit(rc)
