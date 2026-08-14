"""
ERPForge pipeline modules.

  1. Schema Ingester   — schema_ingester.py
  2. Schema Graph/ERD  — schema_graph.py, erd_builder.py
  3. RAG Enricher      — enricher.py, doc_ingester.py
  4. Object Generator  — generator.py
  5. Validator         — validator.py, registry_validator.py
  6. Coordinator       — coordinator.py
"""

from .schema_ingester import SchemaIngester
from .schema_graph import SchemaGraph

__all__ = ["SchemaIngester", "SchemaGraph"]
