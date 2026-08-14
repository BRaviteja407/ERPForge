"""
Structural similarity scoring.

A reference view (e.g. ``OT_D365FNO_AP_VIEW.sql`` produced by a senior
consultant) is compared against a generated view to measure how close the
LLM-derived structure is. The score is a weighted combination of:

  * Alias-set Jaccard similarity
  * Join-pattern overlap (LEFT/INNER JOIN clauses)
  * UNION-branch count parity
  * CAST/concatenation correctness

This is dissertation evaluation code — speed is not a concern, clarity is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Set


@dataclass
class StructuralScore:
    alias_jaccard: float
    join_overlap: float
    union_branch_delta: int
    cast_count_delta: int
    weighted: float


def _aliases(sql: str) -> Set[str]:
    return {m.group(1).upper() for m in re.finditer(r"\bAS\s+([A-Z_][A-Z0-9_]*)\b", sql, re.IGNORECASE)}


def _joins(sql: str) -> Set[str]:
    out = set()
    for m in re.finditer(
        r"((?:LEFT|INNER|RIGHT|FULL)?\s*JOIN)\s+([A-Z0-9_.]+)",
        sql, re.IGNORECASE,
    ):
        out.add(m.group(2).upper())
    return out


def _union_branches(sql: str) -> int:
    return len(re.findall(r"\bUNION\s+ALL\b", sql, re.IGNORECASE)) + 1


def _casts(sql: str) -> int:
    return len(re.findall(r"\bCAST\s*\(", sql, re.IGNORECASE))


def compute_score(reference_sql: str, candidate_sql: str) -> StructuralScore:
    ref_a, cand_a = _aliases(reference_sql), _aliases(candidate_sql)
    union_ref = ref_a.union(cand_a)
    jaccard = (len(ref_a & cand_a) / len(union_ref)) if union_ref else 0.0

    ref_j, cand_j = _joins(reference_sql), _joins(candidate_sql)
    union_j = ref_j.union(cand_j)
    join_overlap = (len(ref_j & cand_j) / len(union_j)) if union_j else 0.0

    branch_delta = _union_branches(candidate_sql) - _union_branches(reference_sql)
    cast_delta = _casts(candidate_sql) - _casts(reference_sql)

    weighted = round(0.5 * jaccard + 0.4 * join_overlap + 0.1 * (1.0 if branch_delta == 0 else 0.0), 4)

    return StructuralScore(
        alias_jaccard=round(jaccard, 4),
        join_overlap=round(join_overlap, 4),
        union_branch_delta=branch_delta,
        cast_count_delta=cast_delta,
        weighted=weighted,
    )


def compare_files(reference_path: Path, candidate_path: Path) -> StructuralScore:
    return compute_score(
        reference_path.read_text(encoding="utf-8"),
        candidate_path.read_text(encoding="utf-8"),
    )
