"""Validator Agent — wraps the Validator."""

from __future__ import annotations

from ..modules.validator import Validator
from .base import Agent, AgentResult


class ValidatorAgent(Agent):
    name = "validator"

    def __init__(self, validator: Validator | None = None) -> None:
        self.validator = validator or Validator()

    def run(self, *, sql: str, module: str, object_name: str, **_) -> AgentResult:
        try:
            report = self.validator.validate(sql, module=module, object_name=object_name)
            return AgentResult(
                name=self.name,
                success=True,
                payload=report,
                metrics={
                    "passed": report.passed,
                    "coverage_percent": report.coverage_percent,
                    "finding_count": len(report.findings),
                },
            )
        except Exception as exc:    # noqa: BLE001
            return AgentResult(name=self.name, success=False, error=str(exc))
