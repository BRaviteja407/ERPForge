"""
SQL pretty-printer routing.

T-SQL stored procedures with TRY/CATCH, RAISERROR, and table variables sometimes
crash ``sqlfluff`` (which is built around modern dialects and can be strict
about transitional T-SQL constructs). Views, functions, and SELECTs format
better through ``sqlfluff`` thanks to its semantic understanding. We route by
object type, with a safe fallback chain so the pipeline never crashes here.

Routing per SPEC Section 8 Module 4 Step 1:

  views / functions / SELECTs  ->  sqlfluff (preferred) -> sqlparse -> original
  procedures                   ->  sqlparse -> original
"""

from __future__ import annotations

import re
from typing import Literal, Optional

import sqlparse

from .logger import get_logger

log = get_logger("sql_formatter")

ObjectType = Literal["view", "function", "procedure", "select", "unknown"]


def detect_object_type(sql: str) -> ObjectType:
    """Cheaply infer the object kind from the leading DDL/DML."""
    head = sql.lstrip()[:200].upper()
    if re.search(r"\bCREATE\s+(OR\s+ALTER\s+)?PROCEDURE\b", head):
        return "procedure"
    if re.search(r"\bCREATE\s+(OR\s+ALTER\s+)?VIEW\b", head):
        return "view"
    if re.search(r"\bCREATE\s+(OR\s+ALTER\s+)?FUNCTION\b", head):
        return "function"
    if head.startswith("SELECT") or head.startswith("WITH"):
        return "select"
    return "unknown"


def _format_with_sqlfluff(sql: str) -> Optional[str]:
    try:
        # sqlfluff is heavy; import lazily so the rest of the package still
        # works on machines where it failed to install.
        from sqlfluff.api import fix      # type: ignore
        return fix(sql, dialect="tsql")
    except Exception as exc:    # noqa: BLE001 — broad catch is appropriate for fallback
        log.warning("sqlfluff formatting failed: %s", exc)
        return None


def _format_with_sqlparse(sql: str) -> str:
    return sqlparse.format(
        sql,
        reindent=True,
        keyword_case="upper",
        identifier_case=None,
        strip_comments=False,
        use_space_around_operators=True,
    )


def pretty_print(sql: str, object_type: Optional[ObjectType] = None) -> str:
    """
    Pretty-print SQL using the best available formatter for its object type.

    Always returns a string — never raises. If every formatter fails the
    original input is returned unchanged.
    """
    if not sql or not sql.strip():
        return sql

    kind = object_type or detect_object_type(sql)
    log.debug("Formatting object of type=%s", kind)

    if kind == "procedure":
        try:
            return _format_with_sqlparse(sql)
        except Exception as exc:    # noqa: BLE001
            log.warning("sqlparse failed on procedure: %s", exc)
            return sql

    # Views, functions, SELECTs, unknown — try sqlfluff first.
    formatted = _format_with_sqlfluff(sql)
    if formatted:
        return formatted
    try:
        return _format_with_sqlparse(sql)
    except Exception as exc:    # noqa: BLE001
        log.warning("Both sqlfluff and sqlparse failed; returning original. (%s)", exc)
        return sql


def strip_markdown_fences(text: str) -> str:
    """LLMs occasionally wrap SQL in ```sql fences despite explicit instructions."""
    stripped = text.strip()
    stripped = re.sub(r"^```(sql|tsql|t-sql)?\s*", "", stripped, flags=re.IGNORECASE)
    stripped = re.sub(r"```\s*$", "", stripped)
    return stripped.strip()
