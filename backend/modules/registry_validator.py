"""
Registry Validator.

Ensures the field-mapping registry produced by the Object Generator is
consistent with the T-SQL it accompanies. Specifically, every alias listed
in the registry must appear in the view SQL, and every alias selected in
the view SQL should appear in the registry (with a few exceptions for
literal constants).

This is a deliberately strict check — the registry is what downstream
consultants use to audit the migration, so any drift between SQL and
registry is treated as an error.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List

from ..utils.logger import get_logger


log = get_logger("registry_validator")


@dataclass
class RegistryReport:
    aligned: bool = True
    aliases_in_registry: int = 0
    aliases_in_sql: int = 0
    missing_from_sql: List[str] = field(default_factory=list)
    missing_from_registry: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


# Columns that are literal/derived in the view and may legitimately be missing
# from a per-source-column registry.
_DERIVED_ALIASES = {
    "VIEW_DEFINITION", "LINE_TYPE", "FI_MODULE",
    "OBJECT_KEY", "OBJECT_KEY_REVERSAL",
}


def _extract_aliases_from_sql(sql: str) -> List[str]:
    """Crude pass: pull out tokens that look like ` AS <ALIAS>` in the SELECT list."""
    aliases = []
    for m in re.finditer(r"\bAS\s+([A-Z_][A-Z0-9_]*)\b", sql, re.IGNORECASE):
        alias = m.group(1).upper()
        if alias not in aliases:
            aliases.append(alias)
    return aliases


def validate_registry(view_sql: str, registry: Dict) -> RegistryReport:
    report = RegistryReport()

    registry_aliases = {m.get("view_alias", "").upper() for m in registry.get("mappings", [])}
    registry_aliases.discard("")
    sql_aliases = set(_extract_aliases_from_sql(view_sql))

    report.aliases_in_registry = len(registry_aliases)
    report.aliases_in_sql = len(sql_aliases)

    missing_from_sql = sorted(a for a in registry_aliases if a not in sql_aliases)
    missing_from_registry = sorted(
        a for a in sql_aliases
        if a not in registry_aliases and a not in _DERIVED_ALIASES
    )

    report.missing_from_sql = missing_from_sql
    report.missing_from_registry = missing_from_registry
    report.aligned = not missing_from_sql and not missing_from_registry

    if missing_from_sql:
        report.notes.append(
            f"{len(missing_from_sql)} aliases declared in registry but not found in SQL: "
            f"{', '.join(missing_from_sql)}"
        )
    if missing_from_registry:
        report.notes.append(
            f"{len(missing_from_registry)} aliases present in SQL but missing from registry: "
            f"{', '.join(missing_from_registry)}"
        )
    if report.aligned:
        report.notes.append("Registry and SQL aliases are in full alignment.")
    return report
