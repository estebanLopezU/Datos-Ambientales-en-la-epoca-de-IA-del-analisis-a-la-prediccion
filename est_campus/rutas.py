# -*- coding: utf-8 -*-
"""Rutas locales detectadas en cada PC (sin nombres de usuario fijos)."""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def ruta_db_local():
    """
    Ruta de la base local. Se usa la primera que aplique:

      1. La variable de entorno ESTCAMPUS_DB_PATH.
      2. db.sqlite3 junto al proyecto, si existe.
      3. <carpeta del usuario>/Datos/est_campus/db.sqlite3, si existe
         (fuera de OneDrive, recomendado).
      4. db.sqlite3 junto al proyecto (la crea `manage.py migrate`).
    """
    env = os.environ.get("ESTCAMPUS_DB_PATH", "").strip()
    if env:
        return env
    en_proyecto = RAIZ / "db.sqlite3"
    en_usuario = Path.home() / "Datos" / "est_campus" / "db.sqlite3"
    if not en_proyecto.exists() and en_usuario.exists():
        return str(en_usuario)
    return str(en_proyecto)
