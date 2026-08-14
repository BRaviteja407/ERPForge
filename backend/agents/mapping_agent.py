"""Mapping Agent — wraps the Registry Validator."""

from __future__ import annotations

from typing import Dict

from ..modules.registry_validator import validate_registry
from .base import Agent, AgentResult


class MappingAgent(Agent):
    name = "mapping"

    def run(self, *, view_sql: str, registry: Dict, **_) -> AgentResult:
        try:
            report = validate_registry(view_sql, registry)
            return AgentResult(
                name=self.name,
                success=True,
                payload=report,
                metrics={
                    "aligned": report.aligned,
                    "aliases_in_registry": report.aliases_in_registry,
                    "aliases_in_sql": report.aliases_in_sql,
                    "missing_from_sql_count": len(report.missing_from_sql),
                    "missing_from_registry_count": len(report.missing_from_registry),
                },
            )
        except Exception as exc:    # noqa: BLE001
            return AgentResult(name=self.name, success=False, error=str(exc))
