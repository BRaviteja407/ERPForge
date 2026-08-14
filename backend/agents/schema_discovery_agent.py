"""Schema Discovery Agent — wraps the SchemaIngester."""

from __future__ import annotations

from ..modules.schema_ingester import SchemaIngester
from .base import Agent, AgentResult


class SchemaDiscoveryAgent(Agent):
    name = "schema_discovery"

    def __init__(self, ingester: SchemaIngester | None = None) -> None:
        self.ingester = ingester or SchemaIngester()

    def run(self, *, module: str, refresh: bool = False, **_) -> AgentResult:
        try:
            schema = self.ingester.ingest(module, refresh=refresh)
            return AgentResult(
                name=self.name,
                success=True,
                payload=schema,
                metrics={"table_count": schema.get("table_count", 0)},
            )
        except Exception as exc:    # noqa: BLE001
            return AgentResult(name=self.name, success=False, error=str(exc))
