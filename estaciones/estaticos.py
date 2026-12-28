# -*- coding: utf-8 -*-
"""Version de los archivos CSS y JS propios."""
import hashlib
from functools import lru_cache
from pathlib import Path

CARPETA = Path(__file__).resolve().parent / "static"


def version_estaticos():
    """Huella del CSS y JS: al cambiar, el navegador no usa su copia vieja."""
    rutas = sorted([*CARPETA.glob("css/*.css"), *CARPETA.glob("js/*.js")])
    return _huella(tuple((r, r.stat().st_mtime_ns) for r in rutas))


@lru_cache(maxsize=4)
def _huella(archivos):
    huella = hashlib.sha256()
    for ruta, _fecha in archivos:
        huella.update(ruta.read_bytes())
    return huella.hexdigest()[:10]
