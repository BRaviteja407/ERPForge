"""
Execution plan capture for the validator.

SQL Server's ``SET STATISTICS IO, TIME ON`` writes diagnostic data to the
``messages`` stream — not the result set. The only way pyodbc exposes those
messages is through ``cursor.messages`` after a query completes. This module
runs a SQL statement under STATISTICS IO/TIME and parses the messages into a
structured ``PlanMetrics`` object.

We never execute side-effectful SQL here. The validator wraps the work in
``SET NOEXEC ON`` so the statement is parsed and its plan is captured, but no
data is modified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

from ..config import settings
from .logger import get_logger

log = get_logger("execution_plan")
sql_log = get_logger("sql")


@dataclass
class PlanMetrics:
    """Aggregated read/CPU/elapsed numbers extracted from STATISTICS messages."""
    logical_reads: int = 0
    physical_reads: int = 0
    read_ahead_reads: int = 0
    scan_count: int = 0
    cpu_time_ms: int = 0
    elapsed_ms: int = 0
    raw_messages: List[str] = field(default_factory=list)
    warning: Optional[str] = None

    def to_dict(self) -> dict:
        return {
            "logical_reads": self.logical_reads,
            "physical_reads": self.physical_reads,
            "read_ahead_reads": self.read_ahead_reads,
            "scan_count": self.scan_count,
            "cpu_time_ms": self.cpu_time_ms,
            "elapsed_ms": self.elapsed_ms,
            "warning": self.warning,
        }


_LOGICAL_READS_RE = re.compile(r"logical reads (\d+)", re.IGNORECASE)
_PHYSICAL_READS_RE = re.compile(r"physical reads (\d+)", re.IGNORECASE)
_READ_AHEAD_RE = re.compile(r"read-ahead reads (\d+)", re.IGNORECASE)
_SCAN_COUNT_RE = re.compile(r"Scan count (\d+)", re.IGNORECASE)
_CPU_TIME_RE = re.compile(r"CPU time = (\d+)\s*ms", re.IGNORECASE)
_ELAPSED_RE = re.compile(r"elapsed time = (\d+)\s*ms", re.IGNORECASE)


def parse_messages(messages: List[str]) -> PlanMetrics:
    """Parse raw STATISTICS output messages into structured metrics."""
    metrics = PlanMetrics(raw_messages=list(messages))
    for msg in messages:
        if (m := _LOGICAL_READS_RE.search(msg)):
            metrics.logical_reads += int(m.group(1))
        if (m := _PHYSICAL_READS_RE.search(msg)):
            metrics.physical_reads += int(m.group(1))
        if (m := _READ_AHEAD_RE.search(msg)):
            metrics.read_ahead_reads += int(m.group(1))
        if (m := _SCAN_COUNT_RE.search(msg)):
            metrics.scan_count += int(m.group(1))
        if (m := _CPU_TIME_RE.search(msg)):
            metrics.cpu_time_ms += int(m.group(1))
        if (m := _ELAPSED_RE.search(msg)):
            metrics.elapsed_ms += int(m.group(1))

    if metrics.logical_reads > settings.logical_reads_warn_threshold:
        metrics.warning = (
            f"Logical reads ({metrics.logical_reads:,}) exceeds threshold "
            f"({settings.logical_reads_warn_threshold:,}). Consider indexing review."
        )
    return metrics


def capture_plan(connection, sql: str) -> PlanMetrics:
    """
    Run ``sql`` under STATISTICS IO/TIME with NOEXEC ON and return the plan metrics.

    ``connection`` must be a pyodbc connection in autocommit mode. The statement
    is parsed only — no rows are touched.
    """
    cursor = connection.cursor()
    try:
        cursor.execute("SET STATISTICS IO ON")
        cursor.execute("SET STATISTICS TIME ON")
        cursor.execute("SET NOEXEC ON")
        try:
            # Log the SQL statement before execution
            sql_log.info(f"NOEXEC | {sql[:500]}{'...' if len(sql) > 500 else ''}")
            cursor.execute(sql)
            # Drain any result sets so the messages buffer settles.
            try:
                while cursor.nextset():
                    pass
            except Exception:    # noqa: BLE001
                pass
        finally:
            cursor.execute("SET NOEXEC OFF")
            cursor.execute("SET STATISTICS IO OFF")
            cursor.execute("SET STATISTICS TIME OFF")

        # pyodbc surfaces messages as a list of (status, text) tuples.
        raw_messages: List[str] = []
        for entry in getattr(cursor, "messages", []) or []:
            if isinstance(entry, tuple) and len(entry) >= 2:
                raw_messages.append(str(entry[1]))
            else:
                raw_messages.append(str(entry))

        metrics = parse_messages(raw_messages)
        log.debug(
            "Plan captured: logical_reads=%d, cpu=%dms, elapsed=%dms",
            metrics.logical_reads, metrics.cpu_time_ms, metrics.elapsed_ms,
        )
        return metrics
    finally:
        cursor.close()
