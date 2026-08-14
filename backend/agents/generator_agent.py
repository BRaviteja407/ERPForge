"""Generator Agent — wraps the ObjectGenerator."""

from __future__ import annotations

from ..modules.enricher import EnrichmentResult
from ..modules.generator import ObjectGenerator
from ..modules.schema_graph import SchemaGraph
from .base import Agent, AgentResult


class GeneratorAgent(Agent):
    name = "generator"

    def __init__(self, generator: ObjectGenerator | None = None) -> None:
        self.generator = generator

    def run(
        self,
        *,
        module: str,
        schema: dict,
        graph: SchemaGraph,
        enrichment: EnrichmentResult,
        **_,
    ) -> AgentResult:
        try:
            if self.generator is None:
                self.generator = ObjectGenerator()
            gen = self.generator.generate(
                module=module, schema=schema, graph=graph, enrichment=enrichment,
            )
            return AgentResult(
                name=self.name,
                success=True,
                payload=gen,
                metrics={
                    "view_chars": len(gen.view_sql),
                    "procedure_chars": len(gen.procedure_sql),
                    "registry_mappings": gen.registry.get("mapping_count", 0),
                },
            )
        except Exception as exc:    # noqa: BLE001
            return AgentResult(name=self.name, success=False, error=str(exc))
