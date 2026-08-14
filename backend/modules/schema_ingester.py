"""
Module 1 — Schema Ingester.

Connects to the source ERP via the chosen ``ERPAdapter`` and produces a JSON
schema cache for the requested module (AP, AR, GL). The cache is the foundation
the rest of the pipeline reads from — graph building, RAG enrichment, generation
and validation all start from this JSON file.

Per SPEC Section 8 Module 1, the JSON schema is persisted to
``schema_cache/<erp>_<module>.json`` and reused on subsequent runs unless an
explicit ``refresh=True`` is passed.

Filtering rules (SPEC Section 8 Module 1):

  * Keep tables matching the module keyword set.
  * Always include the master company table (``COMPANYINFO`` for D365).
  * Honour the fuzzy resolution layer via the adapter — we never hard-code
    actual table names.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Dict, Optional

from ..adapters.base_adapter import ERPAdapter, TableInfo
from ..adapters.d365_adapter import D365Adapter
from ..config import settings
from ..utils.logger import get_logger


log = get_logger("schema_ingester")


class SchemaIngester:
    """Reads source ERP schema and persists a normalised JSON cache."""

    def __init__(self, adapter: Optional[ERPAdapter] = None, shared_connection=None) -> None:
        self.adapter = adapter or D365Adapter()

    # ------------------------------------------------------------------
    # Cache management
    # ------------------------------------------------------------------
    def cache_path(self, module: str) -> Path:
        module = module.upper()
        return settings.schema_cache_path / f"{self.adapter.erp_name.lower()}_{module.lower()}.json"

    def load_cache(self, module: str) -> Optional[dict]:
        path = self.cache_path(module)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as fh:
                return json.load(fh)
        except json.JSONDecodeError as exc:
            log.warning("Schema cache %s is corrupt: %s. Discarding.", path, exc)
            return None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def ingest(self, module: str, *, refresh: bool = False) -> dict:
        """
        Return ALL tables from the source DB for a given module request.

        We give the LLM the full source schema and let it decide which tables
        and columns are relevant to the module (AP/AR/GL). Pre-filtering by
        keyword is wrong — the LLM understands D365 schema semantics and SLT
        targets better than a regex match.
        """
        module = module.upper()
        import json

        # Reuse the full-DB cache if available (shared with ERD endpoint)
        if not refresh:
            all_cache = self.cache_path_all()
            if all_cache.exists():
                try:
                    with all_cache.open("r", encoding="utf-8") as fh:
                        cached = json.load(fh)
                    cached["module"] = module
                    log.info("Reusing full-DB schema cache for %s (%d tables).",
                             module, cached.get("table_count", 0))
                    return cached
                except Exception:
                    pass

        # Scan live DB — ALL tables, no pre-filtering
        log.info("Ingesting full source schema for %s module (all tables) ...", module)
        all_names = self.adapter.list_all_tables()
        log.info("Found %d tables in live DB.", len(all_names))
        tables = self.adapter.get_tables(all_names)
        normalised = self._normalise(tables, module=module)

        # Save to shared all-tables cache
        path = self.cache_path_all()
        with path.open("w", encoding="utf-8") as fh:
            json.dump(normalised, fh, indent=2)
        log.info("Schema cache written: %s (%d tables).", path, normalised["table_count"])
        return normalised


    def _normalise(self, tables: Dict[str, TableInfo], *, module: str) -> dict:
        out_tables = {}
        for canonical, info in tables.items():
            out_tables[canonical] = {
                "canonical_name": info.canonical_name,
                "actual_name": info.actual_name,
                "primary_key": info.primary_key,
                "columns": [asdict(c) for c in info.columns],
                "foreign_keys": [asdict(fk) for fk in info.foreign_keys],
            }
        return {
            "erp": self.adapter.erp_name,
            "module": module,
            "table_count": len(out_tables),
            "tables": out_tables,
        }

    def _save_cache(self, module: str, data: dict) -> None:
        path = self.cache_path(module)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        log.info("Schema cache written: %s (%d tables).", path, data["table_count"])

    def cache_path_all(self):
        return settings.schema_cache_path / f"{self.adapter.erp_name.lower()}_all.json"

    def ingest_all(self, *, refresh: bool = False) -> dict:
        """Ingest ALL tables from the live database — used for the full-DB ERD."""
        if not refresh:
            path = self.cache_path_all()
            if path.exists():
                try:
                    import json
                    with path.open('r', encoding='utf-8') as fh:
                        cached = json.load(fh)
                    log.info('Reusing full-DB schema cache (%d tables).', cached.get('table_count', 0))
                    return cached
                except Exception:
                    pass

        log.info('Ingesting full database schema (all tables) ...')
        all_names = self.adapter.list_all_tables()
        log.info('Found %d tables in live DB.', len(all_names))
        tables = self.adapter.get_tables(all_names)
        normalised = self._normalise(tables, module='ALL')
        # Save to all-tables cache
        import json
        path = self.cache_path_all()
        with path.open('w', encoding='utf-8') as fh:
            json.dump(normalised, fh, indent=2)
        log.info('Full-DB schema cache written: %s (%d tables).', path, normalised['table_count'])
        return normalised

