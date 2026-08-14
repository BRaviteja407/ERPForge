"""
LINE_TYPE → /1LT/CF_E_* target staging table mapping.

REFERENCE ONLY — this mapping no longer drives code generation.

Generated loader procedures now perform a single set-based INSERT from the module
view into the shared ``source_stg`` staging table (see
``prompts/templates.py::SOURCE_STAGING_TABLE``). LINE_TYPE is carried through as
an ordinary column rather than being used to fan rows out across the
``/1LT/CF_E_*`` tables, and ``HEADER_TARGET`` is consequently unused.

This module is retained because the LINE_TYPE vocabulary is still authoritative:
the replication view must emit one of these literal values per UNION ALL branch,
and the mapping documents where each line type is ultimately destined once
downstream ETL consumes ``source_stg``. See SPEC.md Section 11.
"""

from __future__ import annotations

from typing import Dict


LINE_TYPE_ROUTING: Dict[str, str] = {
    "LINE":          "/1LT/CF_E_ACCT",       # standard accounting line item
    "DEBIT":         "/1LT/CF_E_DEBIT",      # customer / AR debit
    "CREDIT":        "/1LT/CF_E_CREDIT",     # vendor / AP credit, liability, freight
    "PRDTAX":        "/1LT/CF_E_PRDTAX",     # product tax line
    "WHTAX":         "/1LT/CF_E_WHTAX",      # withholding tax line
    "CLEARING":      "/1LT/CF_E_CLRITM",     # clearing line
    "WHT_CLEARING":  "/1LT/CF_E_CLRWHT",     # WHT clearing line
    "COPA":          "/1LT/CF_E_COPA",       # CO-PA characteristic line
    "DOC_CHANGE":    "/1LT/CF_E_DOCCHG",     # document field change
}

# Historic header destination. UNUSED by the current loader contract, which writes
# every row — headers included — into source_stg in one INSERT. Retained for
# downstream/ETL reference only.
HEADER_TARGET = "/1LT/CF_E_HEADER"


def get_target_table_for_line_type(line_type: str) -> str:
    """Resolve a LINE_TYPE value to its CF_E_* target staging table."""
    upper = line_type.upper()
    if upper not in LINE_TYPE_ROUTING:
        raise ValueError(
            f"Unknown LINE_TYPE {line_type!r}. Valid: {sorted(LINE_TYPE_ROUTING)}"
        )
    return LINE_TYPE_ROUTING[upper]


def all_line_types() -> list[str]:
    return sorted(LINE_TYPE_ROUTING)
