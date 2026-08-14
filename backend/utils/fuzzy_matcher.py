"""
Fuzzy table name matcher.

Resolves a canonical D365 table name (e.g. "VendTrans") to the actual
name in the live database, respecting user-configured prefix, suffix,
and separator from Settings.

Examples with prefix=ISW, separator=_, suffix=Staging:
  VendTrans → ISW_VendTrans_Staging
  VendTable → ISW_VendTable_Staging

If prefix and suffix are both empty, canonical name is used as-is.
"""

from __future__ import annotations

import re
from typing import List, Optional

from ..config import settings
from ..utils.logger import get_logger

log = get_logger("fuzzy_matcher")


def strip_env_affixes(name: str) -> str:
    """
    Remove configured prefix and suffix from a table name to get the
    canonical D365 base name.

    The separator is treated as OPTIONAL, so both conventions strip correctly:

        ISW_VendTrans_Staging → VendTrans   (separated)
        ISWVendTransStaging   → VendTrans   (concatenated)

    This matters: the live D365 environment uses the concatenated form
    (e.g. ISWACCOUNTINGDISTRIBUTIONSTAGING). Requiring the separator made every
    such name fail to canonicalise, which silently disabled documentation
    grounding, column de-duplication, and the per-table column caps.
    """
    prefix = settings.table_prefix.strip()
    suffix = settings.table_suffix.strip()
    sep = settings.table_separator  # may be empty string
    opt_sep = f"(?:{re.escape(sep)})?" if sep else ""

    result = name
    if prefix:
        result = re.sub(
            f"^{re.escape(prefix)}{opt_sep}", "", result, flags=re.IGNORECASE,
        )
    if suffix:
        result = re.sub(
            f"{opt_sep}{re.escape(suffix)}$", "", result, flags=re.IGNORECASE,
        )
    return result


def apply_env_affixes(canonical: str) -> str:
    """
    Apply configured prefix and suffix to a canonical table name.

    Example: VendTrans → ISW_VendTrans_Staging
    """
    prefix = settings.table_prefix.strip()
    suffix = settings.table_suffix.strip()
    sep = settings.table_separator  # may be empty string

    result = canonical
    if prefix:
        result = f"{prefix}{sep}{result}"
    if suffix:
        result = f"{result}{sep}{suffix}"
    return result


def resolve_canonical(canonical: str, actual_tables: List[str]) -> Optional[str]:
    """
    Find the actual DB table name that corresponds to a canonical D365 name.

    Level 1: Exact match (case-insensitive)
    Level 2: Match after stripping env affixes from actual names
    Level 3: Substring match

    Returns None if no match found.
    """
    upper = canonical.upper()

    # Level 1 — exact match
    for t in actual_tables:
        if t.upper() == upper:
            return t

    # Level 1b — match with affixes applied
    with_affixes = apply_env_affixes(canonical).upper()
    for t in actual_tables:
        if t.upper() == with_affixes:
            return t

    # Level 2 — strip affixes from actual names and compare
    for t in actual_tables:
        stripped = strip_env_affixes(t).upper()
        if stripped == upper:
            log.debug("Fuzzy match (level 2): %s → %s", canonical, t)
            return t

    # Level 3 — substring match (canonical appears anywhere in actual name)
    matches = [t for t in actual_tables if upper in t.upper()]
    if len(matches) == 1:
        log.debug("Fuzzy match (level 3): %s → %s", canonical, matches[0])
        return matches[0]
    if len(matches) > 1:
        # Prefer the shortest name (least extra affixes)
        best = min(matches, key=len)
        log.warning("Ambiguous match for %s: %s — using %s", canonical, matches, best)
        return best

    return None


def filter_d365_tables(all_tables: List[str]) -> List[str]:
    """
    Filter a list of DB table names to only those that look like real
    D365 application tables (not system, temp, or staging-only tables).

    Strips configured affixes first, then checks the base name looks
    like a D365 application table.
    """
    # D365 application tables follow PascalCase naming and are typically
    # > 4 chars. Exclude obvious SQL Server system patterns.
    system_patterns = [
        r"^sys", r"^MSmerge", r"^MSrepl", r"^dtproperties",
        r"^sysdiagram", r"^INFORMATION_SCHEMA",
    ]

    result = []
    for t in all_tables:
        base = strip_env_affixes(t)
        # Skip if base name matches a system pattern
        if any(re.match(p, base, re.IGNORECASE) for p in system_patterns):
            continue
        # Skip very short names (likely temp tables)
        if len(base) < 4:
            continue
        result.append(t)
    return result
