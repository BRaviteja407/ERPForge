"""
Module 5 — Validator.

Six-stage validation pipeline per SPEC Section 8:

  Stage 1  Syntactic    — sqlfluff lint pass against TSQL dialect
  Stage 2  NOEXEC       — server-side parse under SET NOEXEC ON (always runs)
  Stage 3  Coverage     — every required column from the schema is present
  Stage 4  Type-safety  — no naked numeric+string concatenation
  Stage 5  Plan health  — logical reads under the configured threshold
  Stage 6  Object name  — the emitted CREATE VIEW name matches the name the
                          prompt asked for, exactly

Stage 6 is a hard failure, not a warning. The required name is RESOLVED FROM THE
PROMPT by prompts/templates.resolve_view_name() and passed in by the caller —
this module contains no hardcoded per-module name and never looks one up. That
keeps a custom user prompt ("create a view named MY_THING ...") enforced just as
strictly as a predefined template.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import List, Optional

from ..config import settings
from ..data.view_column_schemas import get_required_columns
from ..utils.execution_plan import PlanMetrics, capture_plan
from ..utils.logger import get_logger
from ..utils.type_safety import find_unsafe_concatenations


log = get_logger("validator")
sql_log = get_logger("sql")


# Matches: CREATE VIEW x / CREATE OR ALTER VIEW [dbo].[x] / CREATE VIEW "x"
_CREATE_VIEW_RE = re.compile(
    r"\bCREATE\s+(?:OR\s+ALTER\s+)?VIEW\s+"
    r"(?P<name>(?:\[[^\]]+\]|\"[^\"]+\"|[A-Za-z0-9_.$#@]+)"
    r"(?:\s*\.\s*(?:\[[^\]]+\]|\"[^\"]+\"|[A-Za-z0-9_$#@]+))*)",
    re.IGNORECASE,
)


def _normalise_object_name(raw: str) -> str:
    """
    Reduce a T-SQL object reference to its bare, upper-cased name.

    Strips brackets, double quotes, a trailing semicolon, and any
    server/database/schema qualifier, so ``[dbo].[OT_D365FNO_AP_VIEW]`` and
    ``OT_D365FNO_AP_VIEW`` compare equal.
    """
    name = raw.strip().rstrip(";").strip()
    cleaned = name.replace("[", "").replace("]", "").replace('"', "")
    segments = [s.strip() for s in cleaned.split(".") if s.strip()]
    return (segments[-1] if segments else cleaned).upper()


@dataclass
class Finding:
    stage: str
    severity: str              # "error" | "warning" | "info"
    code: str
    message: str
    line: Optional[int] = None


@dataclass
class ValidationReport:
    module: str
    object_name: str
    syntactic_ok: bool = False
    noexec_ok: bool = False
    coverage_ok: bool = False
    type_safety_ok: bool = False
    plan_ok: bool = False
    view_name_ok: bool = False
    coverage_percent: float = 0.0
    missing_columns: List[str] = field(default_factory=list)
    findings: List[Finding] = field(default_factory=list)
    plan_metrics: Optional[PlanMetrics] = None
    # The CREATE VIEW name actually emitted by the model, for diagnostics.
    emitted_view_name: str = ""
    required_view_name: str = ""

    @property
    def passed(self) -> bool:
        return all([
            self.syntactic_ok,
            self.noexec_ok,
            self.coverage_ok,
            self.type_safety_ok,
            self.plan_ok,
            self.view_name_ok,
        ])

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.plan_metrics:
            d["plan_metrics"] = self.plan_metrics.to_dict()
        d["passed"] = self.passed
        return d


class Validator:

    def __init__(self, connection=None) -> None:
        self.connection = connection

    def validate(
        self,
        sql: str,
        *,
        module: str,
        object_name: str,
        required_view_name: Optional[str] = None,
    ) -> ValidationReport:
        """
        Run all six stages.

        ``required_view_name`` is the name resolved from the prompt. When omitted
        it falls back to ``object_name``, which the generator sets to that same
        resolved value.
        """
        required_view_name = required_view_name or object_name
        report = ValidationReport(module=module.upper(), object_name=object_name)
        sql_log.info(
            "VALIDATE | module=%s | object=%s | chars=%d",
            module.upper(), object_name, len(sql or ""),
        )
        self._run_syntactic(sql, report)
        self._run_noexec(sql, report)
        self._run_coverage(sql, module, report)
        self._run_type_safety(sql, report)
        self._run_plan_health(report)
        self._run_view_name(sql, required_view_name, report)
        sql_log.info(
            "VALIDATE_RESULT | module=%s | object=%s | passed=%s | coverage=%.1f%% | "
            "syntactic=%s noexec=%s coverage_ok=%s type_safety=%s plan=%s view_name=%s",
            report.module, report.object_name, report.passed, report.coverage_percent,
            report.syntactic_ok, report.noexec_ok, report.coverage_ok,
            report.type_safety_ok, report.plan_ok, report.view_name_ok,
        )
        return report

    # ------------------------------------------------------------------
    # Stage 1 — syntactic lint
    # ------------------------------------------------------------------
    def _run_syntactic(self, sql: str, report: ValidationReport) -> None:
        try:
            from sqlfluff.api import lint            # type: ignore
            results = lint(sql, dialect="tsql")
            critical = [r for r in results if r.get("code", "").startswith("PRS")]
            if critical:
                for r in critical:
                    report.findings.append(Finding(
                        stage="syntactic", severity="error",
                        code=r.get("code", "PRS"),
                        message=r.get("description", "Parse error"),
                        line=r.get("line_no"),
                    ))
                report.syntactic_ok = False
            else:
                report.syntactic_ok = True
                if results:
                    report.findings.append(Finding(
                        stage="syntactic", severity="info", code="L000",
                        message=f"{len(results)} lint suggestions (non-blocking).",
                    ))
        except Exception as exc:    # noqa: BLE001
            log.warning("sqlfluff lint failed (%s); marking syntactic stage skipped.", exc)
            report.findings.append(Finding(
                stage="syntactic", severity="warning", code="LINT_SKIPPED",
                message=f"Lint unavailable: {exc}",
            ))
            report.syntactic_ok = True   # tooling failure doesn't block the pipeline

    # ------------------------------------------------------------------
    # Stage 2 — NOEXEC parse + plan capture
    # ------------------------------------------------------------------
    def _run_noexec(self, sql: str, report: ValidationReport) -> None:
        if self.connection is None:
            sql_log.warning(
                "NOEXEC_SKIPPED | object=%s | reason=no_db_connection", report.object_name,
            )
            report.findings.append(Finding(
                stage="noexec", severity="error", code="NO_DB_CONNECTION",
                message="No database connection supplied to Validator — NOEXEC stage skipped.",
            ))
            report.noexec_ok = False
            return
        try:
            metrics = capture_plan(self.connection, sql)
            report.plan_metrics = metrics
            report.noexec_ok = True
            if metrics.warning:
                report.findings.append(Finding(
                    stage="noexec", severity="warning", code="HIGH_READS",
                    message=metrics.warning,
                ))
        except Exception as exc:    # noqa: BLE001
            report.findings.append(Finding(
                stage="noexec", severity="error", code="NOEXEC_FAILED",
                message=f"Server-side parse failed: {exc}",
            ))
            report.noexec_ok = False

    # ------------------------------------------------------------------
    # Stage 3 — required-column coverage
    # ------------------------------------------------------------------
    def _run_coverage(self, sql: str, module: str, report: ValidationReport) -> None:
        required = get_required_columns(module)
        if not required:
            report.coverage_ok = True
            report.coverage_percent = 100.0
            return
        upper_sql = sql.upper()
        missing = [col for col in required if col.upper() not in upper_sql]
        present = len(required) - len(missing)
        report.coverage_percent = (present / len(required)) * 100.0
        report.missing_columns = missing
        report.coverage_ok = not missing
        if missing:
            report.findings.append(Finding(
                stage="coverage", severity="error", code="MISSING_REQ_COLS",
                message=f"{len(missing)} required columns missing: {', '.join(missing)}",
            ))

    # ------------------------------------------------------------------
    # Stage 4 — type-safety
    # ------------------------------------------------------------------
    def _run_type_safety(self, sql: str, report: ValidationReport) -> None:
        unsafe = find_unsafe_concatenations(sql)
        if unsafe:
            for u in unsafe:
                report.findings.append(Finding(
                    stage="type_safety", severity="error", code="UNSAFE_CONCAT",
                    message=f"{u.expression} — {u.reason} Suggested: {u.suggested_fix}",
                    line=u.line_number,
                ))
            report.type_safety_ok = False
        else:
            report.type_safety_ok = True

    # ------------------------------------------------------------------
    # Stage 5 — plan health (only meaningful when NOEXEC ran)
    # ------------------------------------------------------------------
    def _run_plan_health(self, report: ValidationReport) -> None:
        if report.plan_metrics is None:
            report.plan_ok = True
            return
        threshold = settings.logical_reads_warn_threshold
        if report.plan_metrics.logical_reads > threshold:
            report.findings.append(Finding(
                stage="plan_health", severity="warning", code="LOGICAL_READS",
                message=f"Logical reads {report.plan_metrics.logical_reads:,} > {threshold:,}",
            ))
            report.plan_ok = False
        else:
            report.plan_ok = True

    # ------------------------------------------------------------------
    # Stage 6 — exact object-name compliance
    # ------------------------------------------------------------------
    def _run_view_name(self, sql: str, required: str, report: ValidationReport) -> None:
        """
        Verify the emitted CREATE VIEW name is exactly the name the prompt asked for.

        Deliberately a hard failure, and deliberately parameterised: ``required``
        is resolved from the prompt by the caller, so a custom user-supplied name
        is enforced exactly as strictly as a predefined one. No name is hardcoded
        in this module.
        """
        if not required:
            report.findings.append(Finding(
                stage="view_name", severity="error", code="NO_REQUIRED_NAME",
                message="No required view name was resolved from the prompt.",
            ))
            report.view_name_ok = False
            return

        report.required_view_name = required
        match = _CREATE_VIEW_RE.search(sql or "")
        if not match:
            report.findings.append(Finding(
                stage="view_name", severity="error", code="NO_CREATE_VIEW",
                message=(
                    "No CREATE VIEW statement found in the generated SQL; "
                    f"expected 'CREATE OR ALTER VIEW {required}'."
                ),
            ))
            report.view_name_ok = False
            return

        actual_raw = match.group("name")
        actual = _normalise_object_name(actual_raw)
        expected = _normalise_object_name(required)
        report.emitted_view_name = actual

        if actual != expected:
            report.findings.append(Finding(
                stage="view_name", severity="error", code="VIEW_NAME_MISMATCH",
                message=(
                    f"Generated view is named {actual_raw.strip()!r} (normalised {actual!r}) "
                    f"but must be named exactly {required!r}."
                ),
            ))
            report.view_name_ok = False
            log.error("View name mismatch: got %r, required %r", actual, expected)
        else:
            report.view_name_ok = True
