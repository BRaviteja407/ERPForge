"""
Type-safe concatenation enforcement for generated T-SQL.

T-SQL silently coerces numeric values added to NVARCHAR when both sides are
numeric, but raises a conversion error when one side is a string literal and
the other is NUMERIC/BIGINT/INT — exactly the cases that show up most often
in extraction views (RECID + ':' + DATAAREAID, BIGINT + '_' + NVARCHAR, etc.).

This module performs two related checks:

  * `find_unsafe_concatenations` — heuristic scan of generated SQL for places
    where ``+`` is used with mixed-looking operands and no enclosing CAST.
  * `wrap_in_cast` — small helper to suggest a CAST patch.

The validator's NOEXEC pass is still the source of truth — these heuristics
exist to surface likely issues before the database round trip.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List


# Tokens that strongly suggest a numeric value (would need CAST before concat).
NUMERIC_HINTS = (
    "RECID", "RECID,", "RECID )", "RECID)",   # bigint surrogate keys
    ".RECID", "_ID", "_NO", "BIGINT", "INT,",
)

# Tokens that strongly suggest already-string content.
STRING_HINTS = (
    "DATAAREAID", "ACCOUNTNUM", "VOUCHER", "INVOICEACCOUNT",
    "DESCRIPTION", "TXT", "_NAME", "NVARCHAR",
)


@dataclass
class UnsafeExpression:
    line_number: int
    expression: str
    reason: str
    suggested_fix: str


def _looks_numeric(token: str) -> bool:
    upper = token.upper().strip(" (),")
    if not upper:
        return False
    if any(hint in upper for hint in NUMERIC_HINTS):
        return True
    # Bare numeric literal
    return upper.isdigit() or re.fullmatch(r"-?\d+(\.\d+)?", upper) is not None


def _looks_string(token: str) -> bool:
    upper = token.upper().strip(" (),")
    if not upper:
        return False
    if upper.startswith("'") or upper.endswith("'"):
        return True
    if "CAST" in upper and "NVARCHAR" in upper:
        return True
    return any(hint in upper for hint in STRING_HINTS)


def wrap_in_cast(expression: str) -> str:
    """Wrap a raw expression in ``CAST(... AS NVARCHAR(MAX))`` for safe concatenation."""
    cleaned = expression.strip()
    return f"CAST({cleaned} AS NVARCHAR(MAX))"


def find_unsafe_concatenations(sql: str) -> List[UnsafeExpression]:
    """
    Scan generated SQL line-by-line for concatenation expressions that mix a
    likely-numeric operand with a likely-string operand without a CAST.

    This is a heuristic and will produce some false positives; the validator
    relies on NOEXEC for the definitive verdict.
    """
    findings: List[UnsafeExpression] = []
    pattern = re.compile(r"([^,()\s]+(?:\s*\.\s*[^,()\s]+)?)\s*\+\s*('[^']*'|[^,()\s]+)")

    for line_number, line in enumerate(sql.splitlines(), start=1):
        for match in pattern.finditer(line):
            left, right = match.group(1), match.group(2)

            # Skip if the surrounding expression already contains CAST
            window_start = max(0, match.start() - 20)
            context = line[window_start: match.end() + 20].upper()
            if "CAST(" in context and "NVARCHAR" in context:
                continue

            left_num = _looks_numeric(left)
            right_str = _looks_string(right)
            right_num = _looks_numeric(right)
            left_str = _looks_string(left)

            if (left_num and right_str) or (left_str and right_num):
                findings.append(UnsafeExpression(
                    line_number=line_number,
                    expression=f"{left} + {right}",
                    reason="Mixed numeric/string operands without explicit CAST.",
                    suggested_fix=(
                        f"{wrap_in_cast(left)} + {right}" if left_num
                        else f"{left} + {wrap_in_cast(right)}"
                    ),
                ))

    return findings
