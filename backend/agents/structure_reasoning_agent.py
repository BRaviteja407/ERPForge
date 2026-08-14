"""Structure Reasoning Agent — wraps the SchemaGraph + ERDBuilder."""

from __future__ import annotations

from ..modules.erd_builder import ERDBuilder
from ..modules.schema_graph import SchemaGraph
from .base import Agent, AgentResult


class StructureReasoningAgent(Agent):
    name = "structure_reasoning"

    def run(self, *, schema: dict, module: str, **_) -> AgentResult:
        try:
            graph = SchemaGraph(schema)
            erd = ERDBuilder(graph).build()
            return AgentResult(
                name=self.name,
                success=True,
                payload={"graph": graph, "erd": erd},
                metrics={
                    "node_count": graph.graph.number_of_nodes(),
                    "edge_count": graph.graph.number_of_edges(),
                },
            )
        except Exception as exc:    # noqa: BLE001
            return AgentResult(name=self.name, success=False, error=str(exc))
