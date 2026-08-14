"""Retrieval Agent — wraps the RAG Enricher."""

from __future__ import annotations

from ..modules.enricher import Enricher
from .base import Agent, AgentResult


class RetrievalAgent(Agent):
    name = "retrieval"

    def __init__(self, enricher: Enricher | None = None) -> None:
        self.enricher = enricher or Enricher()

    def run(self, *, schema: dict, module: str, **_) -> AgentResult:
        try:
            enrichment = self.enricher.enrich_module(schema, module)
            mapped = sum(1 for c in enrichment.columns if c.mapping is not None)
            return AgentResult(
                name=self.name,
                success=True,
                payload=enrichment,
                metrics={
                    "columns_enriched": len(enrichment.columns),
                    "columns_with_mapping": mapped,
                },
            )
        except Exception as exc:    # noqa: BLE001
            return AgentResult(name=self.name, success=False, error=str(exc))
