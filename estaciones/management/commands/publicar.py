# -*- coding: utf-8 -*-
"""
Publica en Vercel una copia de los datos, solo si hay algo nuevo.

    python manage.py publicar              # publica si hubo cambios
    python manage.py publicar --forzar     # publica siempre
    python manage.py publicar --revisar    # solo dice si hay cambios
    python manage.py publicar --cada 30    # lo que ejecuta la tarea programada

En el servidor la tarea la instalan scripts/publicacion_automatica.ps1
(Windows) o scripts/publicacion_automatica.sh (Linux).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Max
from django.utils import timezone

from estaciones import publicacion
from estaciones.models import ConsolaAmbient, Estacion, Lectura

DIAS_CRUDOS = "90"
CANDADO = settings.BASE_DIR / "publicando.lock"
CANDADO_VIEJO_S = 3600


def _git(*args):
    """Salida de git, o None si no hay git o no es un repositorio."""
    try:
        r = subprocess.run(["git", *args], cwd=settings.BASE_DIR,
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def huella(cada):
    """Cambia cuando hay lecturas, consolas, estaciones o codigo nuevos."""
    partes = [
        cada, _git("rev-parse", "HEAD"),
        Lectura.objects.aggregate(m=Max("id"))["m"],
        list(ConsolaAmbient.objects.order_by("pk").values_list(
            "device_id", "nombre", "estacion_id", "umbral_min", "prediccion",
            "activa")),
        list(Estacion.objects.order_by("pk").values_list()),
    ]
    return hashlib.sha256(repr(partes).encode()).hexdigest()[:16]


class Command(BaseCommand):
    help = "Publica en Vercel una copia de los datos, solo si hay algo nuevo"

    def add_arguments(self, parser):
        parser.add_argument("--forzar", action="store_true",
                            help="Publica aunque no haya cambios")
        parser.add_argument("--revisar", action="store_true",
                            help="Solo dice si hay cambios, sin publicar")
        parser.add_argument(
            "--cada", type=int, metavar="MIN",
            help="Cada cuantos minutos se ejecuta la tarea programada; la "
                 "pagina lo muestra")

    def _decir(self, texto):
        self.stdout.write(f"{timezone.localtime():%Y-%m-%d %H:%M:%S} {texto}")

    def handle(self, *args, **op):
        if settings.SOLO_LECTURA:
            raise CommandError("Esto se ejecuta en el servidor que recibe los "
                               "datos, no en la copia publica.")
        cada = op["cada"]
        previa = publicacion.leer()
        nueva = huella(cada)
        hay_cambios = nueva != previa.get("huella")
        if op["revisar"]:
            self._decir("Hay cambios por publicar." if hay_cambios
                        else "No hay cambios.")
            return
        if not hay_cambios and not op["forzar"]:
            self._decir("No hay cambios: no se publica.")
            return
        # La tarea automatica nunca sube codigo a medio editar.
        if cada and _git("status", "--porcelain", "--untracked-files=no",
                         "--", ".", ":!staticfiles"):
            raise CommandError("Hay cambios de codigo sin commit; la "
                               "publicacion automatica se detiene.")
        self._con_candado(lambda: self._publicar(cada, nueva))

    def _con_candado(self, tarea):
        """Una publicacion a la vez (la copia es un solo archivo)."""
        try:
            if time.time() - CANDADO.stat().st_mtime > CANDADO_VIEJO_S:
                CANDADO.unlink()            # quedo de un corte de luz
        except FileNotFoundError:
            pass
        try:
            os.close(os.open(CANDADO, os.O_CREAT | os.O_EXCL))
        except FileExistsError:
            raise CommandError("Ya hay otra publicacion en curso.") from None
        try:
            tarea()
        finally:
            CANDADO.unlink(missing_ok=True)

    def _publicar(self, cada, nueva):
        vercel = shutil.which("vercel")
        if not vercel:
            raise CommandError("Falta Vercel CLI: npm install -g vercel")
        self._decir("Preparando la copia de la base...")
        # Antes de copiar: lo que llegue despues va en la siguiente.
        momento = timezone.now()
        r = subprocess.run(
            [sys.executable, str(settings.BASE_DIR / "scripts"
                                 / "crear_db_vercel.py"), DIAS_CRUDOS],
            cwd=settings.BASE_DIR, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        if r.returncode != 0:
            raise CommandError(f"No se pudo crear la copia:\n{r.stderr[-1500:]}")
        call_command("collectstatic", interactive=False, verbosity=0)

        archivo = publicacion.ARCHIVO
        antes = archivo.read_bytes() if archivo.exists() else None
        archivo.write_text(json.dumps({
            "publicado": momento.isoformat(), "cada_min": cada,
            "huella": nueva}), encoding="utf-8")
        self._decir("Publicando en Vercel...")
        try:
            r = subprocess.run(
                # Comprimido: la copia pasa de 100 MB, el maximo por archivo.
                [vercel, "deploy", "--prod", "--yes", "--archive=tgz"],
                cwd=settings.BASE_DIR,
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", stdin=subprocess.DEVNULL, timeout=900)
            if r.returncode != 0:
                raise CommandError("Vercel no publico:\n"
                                   + f"{r.stderr}\n{r.stdout}"[-1500:])
        except BaseException:
            # No quedo publicada: la proxima revision debe volver a intentar.
            if antes is None:
                archivo.unlink(missing_ok=True)
            else:
                archivo.write_bytes(antes)
            raise
        self._decir("Publicado.")
