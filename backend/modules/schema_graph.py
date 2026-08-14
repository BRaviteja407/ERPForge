"""
Module 2 — Schema Graph.

Builds a NetworkX ``DiGraph`` from the ingested schema and exposes the graph
operations the rest of the pipeline depends on: shortest-path search between
two tables, neighbour expansion, ERD JSON export for the frontend, and DOT
export for documentation.

Per SPEC the chosen graph library is NetworkX, not a GNN-based learnt
representation, because the relationships available from ``INFORMATION_SCHEMA``
are exact, not noisy, and the graph is small enough (tens of tables) that
classic graph algorithms are both faster and more reliable than learnt
embeddings.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Set

import networkx as nx

from ..utils.logger import get_logger


log = get_logger("schema_graph")


@dataclass
class PathStep:
    from_table: str
    from_column: str
    to_table: str
    to_column: str


class SchemaGraph:
    """Wraps a NetworkX ``DiGraph`` of the source schema."""

    def __init__(self, schema_dict: dict) -> None:
        self.schema = schema_dict
        self.graph: nx.DiGraph = nx.DiGraph()
        self._build()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build(self) -> None:
        for canonical, table in self.schema.get("tables", {}).items():
            cols_raw = table.get("columns", [])
            col_names = [c["name"] if isinstance(c, dict) else c for c in cols_raw]
            col_types = [
                {"name": c["name"], "type": c.get("data_type", "")}
                if isinstance(c, dict) else {"name": c, "type": ""}
                for c in cols_raw
            ]
            self.graph.add_node(
                canonical,
                actual_name=table.get("actual_name"),
                primary_key=table.get("primary_key", []),
                column_count=len(col_names),
                columns=col_names,
                col_types=col_types,
            )

        for canonical, table in self.schema.get("tables", {}).items():
            for fk in table.get("foreign_keys", []):
                referenced = fk["referenced_table"]
                if referenced not in self.graph:
                    # Add a lightweight node so the edge still resolves.
                    self.graph.add_node(referenced, actual_name=referenced)
                self.graph.add_edge(
                    canonical,
                    referenced,
                    from_column=fk["column"],
                    to_column=fk["referenced_column"],
                )

        log.info(
            "Schema graph built: %d nodes, %d edges.",
            self.graph.number_of_nodes(), self.graph.number_of_edges(),
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def tables(self) -> List[str]:
        return sorted(self.graph.nodes())

    def neighbours(self, table: str) -> List[str]:
        """Direct out-neighbours of a table (tables it references)."""
        return list(self.graph.successors(table))

    def reverse_neighbours(self, table: str) -> List[str]:
        """Tables that reference this one."""
        return list(self.graph.predecessors(table))

    def shortest_path(self, source: str, target: str) -> Optional[List[PathStep]]:
        """Return the shortest join path between two tables, or None if disconnected."""
        if source not in self.graph or target not in self.graph:
            return None
        try:
            path = nx.shortest_path(self.graph.to_undirected(), source, target)
        except nx.NetworkXNoPath:
            return None

        steps: List[PathStep] = []
        for from_table, to_table in zip(path[:-1], path[1:]):
            # Edge could be in either direction.
            if self.graph.has_edge(from_table, to_table):
                edge = self.graph[from_table][to_table]
                steps.append(PathStep(
                    from_table=from_table,
                    from_column=edge["from_column"],
                    to_table=to_table,
                    to_column=edge["to_column"],
                ))
            else:
                edge = self.graph[to_table][from_table]
                steps.append(PathStep(
                    from_table=from_table,
                    from_column=edge["to_column"],
                    to_table=to_table,
                    to_column=edge["from_column"],
                ))
        return steps

    def reachable_from(self, source: str, max_depth: int = 2) -> Set[str]:
        """Set of tables reachable from ``source`` within ``max_depth`` hops."""
        if source not in self.graph:
            return set()
        return set(nx.single_source_shortest_path_length(
            self.graph.to_undirected(), source, cutoff=max_depth,
        ).keys())

    # ------------------------------------------------------------------
    # Export formats
    # ------------------------------------------------------------------
    def to_erd_json(self) -> dict:
        """Return a frontend-friendly ERD JSON document."""
        return {
            "nodes": [
                {
                    "id": n,
                    "actual_name": data.get("actual_name", n),
                    "primary_key": data.get("primary_key", []),
                    "column_count": data.get("column_count", 0),
                    "columns": data.get("columns", []),
                    "col_types": data.get("col_types", []),
                }
                for n, data in self.graph.nodes(data=True)
            ],
            "edges": [
                {
                    "source": u,
                    "target": v,
                    "source_column": data["from_column"],
                    "target_column": data["to_column"],
                }
                for u, v, data in self.graph.edges(data=True)
            ],
        }

    def to_dot(self) -> str:
        """Render a Graphviz DOT representation for documentation use."""
        lines = ['digraph schema {', '  rankdir=LR;', '  node [shape=box];']
        for node, data in self.graph.nodes(data=True):
            actual = data.get("actual_name", node)
            label = node if actual == node else f"{node}\\n({actual})"
            lines.append(f'  "{node}" [label="{label}"];')
        for u, v, data in self.graph.edges(data=True):
            lines.append(
                f'  "{u}" -> "{v}" [label="{data["from_column"]} → {data["to_column"]}"];'
            )
        lines.append("}")
        return "\n".join(lines)
