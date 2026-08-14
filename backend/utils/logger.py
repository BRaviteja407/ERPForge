"""
Layered logging for ERPForge.

Four stream types per SPEC Section 9:
  * app   — general application events and errors (console + file, rotating)
  * audit — append-only record of pipeline runs, never rotated (compliance)
  * sql   — every SQL statement executed by the validator or generator
  * run   — a dedicated log file per generation run, useful for forensic review

`get_logger("app")` returns the configured logger. Call once at startup
via `configure_logging()`.
"""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path
from typing import Dict

from ..config import settings


_CONFIGURED = False
_RUN_LOGGERS: Dict[str, logging.Logger] = {}


def _make_handler(path: Path, fmt: str, *, rotating: bool = True) -> logging.Handler:
    if rotating:
        handler: logging.Handler = logging.handlers.RotatingFileHandler(
            path, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
    else:
        # Audit log is append-only and never rotates.
        handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter(fmt))
    return handler


def configure_logging() -> None:
    """Configure the app/audit/sql loggers. Idempotent."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    settings.ensure_dirs()
    logs = settings.logs_path

    # --- app: console + rotating file ---
    app_logger = logging.getLogger("erpforge.app")
    app_logger.setLevel(settings.log_level)
    app_logger.handlers.clear()

    stream = logging.StreamHandler()
    stream.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    ))
    app_logger.addHandler(stream)
    app_logger.addHandler(_make_handler(
        logs / "app.log",
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    ))
    app_logger.propagate = False

    # --- audit: append-only, structured ---
    audit_logger = logging.getLogger("erpforge.audit")
    audit_logger.setLevel(logging.INFO)
    audit_logger.handlers.clear()
    audit_logger.addHandler(_make_handler(
        logs / "audit.log",
        "%(asctime)s %(message)s",
        rotating=False,
    ))
    audit_logger.propagate = False

    # --- sql: every statement, rotating ---
    sql_logger = logging.getLogger("erpforge.sql")
    sql_logger.setLevel(logging.INFO)
    sql_logger.handlers.clear()
    sql_logger.addHandler(_make_handler(
        logs / "sql.log",
        "%(asctime)s %(message)s",
    ))
    sql_logger.propagate = False

    _CONFIGURED = True
    app_logger.info("Logging configured. Logs directory: %s", logs)


def get_logger(name: str = "app") -> logging.Logger:
    """
    Get one of the standard loggers: 'app', 'audit', or 'sql'.

    Anything else is namespaced under 'erpforge.app.<name>'.
    """
    if not _CONFIGURED:
        configure_logging()
    if name in ("app", "audit", "sql"):
        return logging.getLogger(f"erpforge.{name}")
    return logging.getLogger(f"erpforge.app.{name}")




class _SSEHandler(logging.Handler):
    """Logging handler that pushes every log record to the run's SSE queue."""
    def __init__(self, queue_getter, run_id: str):
        super().__init__()
        self._get_q = queue_getter
        self._run_id = run_id

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            q = self._get_q(self._run_id)
            q.put_nowait(msg)
        except Exception:
            pass


# Registry of SSE queue getters — injected from main.py at startup
_sse_queue_getter = None

def register_sse_queue_getter(getter):
    """Called from main.py so logger can push to SSE queues without circular import."""
    global _sse_queue_getter
    _sse_queue_getter = getter

def get_run_logger(run_id: str) -> logging.Logger:
    """Return a logger dedicated to a single generation run, writing to its own file."""
    if not _CONFIGURED:
        configure_logging()

    if run_id in _RUN_LOGGERS:
        return _RUN_LOGGERS[run_id]

    logger = logging.getLogger(f"erpforge.run.{run_id}")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    run_log_path = settings.logs_path / f"run_{run_id}.log"
    handler = logging.FileHandler(run_log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s"
    ))
    logger.addHandler(handler)
    logger.propagate = False

    # Also push to SSE queue so the frontend live log panel shows all messages
    if _sse_queue_getter is not None:
        sse_h = _SSEHandler(_sse_queue_getter, run_id)
        sse_h.setFormatter(logging.Formatter("%(asctime)s [%(levelname)-7s] %(name)s: %(message)s"))
        sse_h.setLevel(logging.INFO)
        logger.addHandler(sse_h)

    _RUN_LOGGERS[run_id] = logger
    return logger
