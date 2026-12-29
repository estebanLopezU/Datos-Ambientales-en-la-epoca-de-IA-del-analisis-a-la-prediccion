import sqlite3

from django.apps import AppConfig
from django.conf import settings
from django.db.backends.signals import connection_created

# Lo unico que se puede escribir desde el enlace compartido con chat.
TABLAS_CHAT = {"estaciones_conversacionia", "estaciones_mensajeia",
               "sqlite_sequence"}
_FILAS = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE}
_LIBRES = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
           sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT,
           sqlite3.SQLITE_PRAGMA, sqlite3.SQLITE_RECURSIVE}


def solo_chat(accion, tabla, *_):
    """Permiso de SQLite: leer todo, escribir solo el chat."""
    if accion in _LIBRES or (accion in _FILAS and tabla in TABLAS_CHAT):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _proteger(sender, connection, **_):
    if settings.CHAT_ABIERTO and connection.vendor == "sqlite":
        connection.connection.set_authorizer(solo_chat)


class EstacionesConfig(AppConfig):
    name = 'estaciones'

    def ready(self):
        connection_created.connect(_proteger, dispatch_uid="solo_chat")
