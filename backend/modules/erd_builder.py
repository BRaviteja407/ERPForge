"""
ERD Builder.

Thin convenience layer that converts a SchemaGraph into a frontend-ready
JSON payload, and writes it to disk for use by the React ERD viewer. The
heavy lifting lives in ``SchemaGraph.to_erd_json``; this module exists to
keep the public API surface clean.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from ..config import settings
from ..utils.logger import get_logger
from .schema_graph import SchemaGraph


log = get_logger("erd_builder")


class ERDBuilder:

    def __init__(self, graph: SchemaGraph) -> None:
        self.graph = graph

    def build(self) -> dict:
        return self.graph.to_erd_json()

    def save(self, module: str, *, path: Optional[Path] = None) -> Path:
        out_path = path or (settings.output_path / f"erd_{module.lower()}.json")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(self.build(), fh, indent=2)
        log.info("ERD JSON written: %s", out_path)
        return out_path
