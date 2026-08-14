"""
Singleton database connection manager.

Opens one pyodbc connection when first requested and reuses it for all
subsequent calls — health checks, schema ingestion, NOEXEC validation,
execution plan capture. If the connection drops it reconnects automatically.
"""

from __future__ import annotations

import threading
from typing import Optional

import pyodbc

from .config import settings
from .utils.logger import get_logger

log = get_logger("db")

_conn: Optional[pyodbc.Connection] = None
_lock = threading.Lock()


def get_connection() -> pyodbc.Connection:
    """Return the shared connection, reconnecting if it has gone away."""
    global _conn
    with _lock:
        if _conn is not None:
            try:
                _conn.cursor().execute("SELECT 1")
                return _conn          # still alive — reuse it
            except Exception:
                log.warning("Shared DB connection lost — reconnecting.")
                try:
                    _conn.close()
                except Exception:
                    pass
                _conn = None

        log.info("Opening shared DB connection to %s/%s ...",
                 settings.db_server, settings.db_database)
        _conn = pyodbc.connect(
            settings.odbc_connection_string,
            autocommit=True,
            timeout=10,
        )
        log.info("Shared DB connection established.")
        return _conn


def connection_status() -> tuple[bool, str]:
    """Return (ok, detail) — used by the health endpoint."""
    try:
        conn = get_connection()
        conn.cursor().execute("SELECT 1")
        return True, f"{settings.db_server}/{settings.db_database}"
    except Exception as exc:
        return False, str(exc)
