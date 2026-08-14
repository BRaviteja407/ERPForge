"""
Module 4 — Object Generator.

Combines the schema graph, the enriched mappings, the business-readable
column schema, and the LINE_TYPE routing into a LangChain prompt and calls
The configured LLM provider (Ollama by default) via the shared llm_provider
 factory. Returns a structured
``GenerationResult`` containing both the T-SQL artefacts (view + procedure)
and the field mapping registry JSON that the validator uses for cross-checks.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from langchain_core.runnables import Runnable

from ..config import settings
from ..data import (
    LINE_TYPE_ROUTING,
    SLT_TARGETS,
    VIEW_COLUMN_SCHEMAS,
    get_targets_for_module,
)
from ..data.slt_targets import MODULE_TARGETS
from ..data.view_column_schemas import get_unified_columns, is_native
from ..prompts.templates import (
    DEFAULT_DATE_COLUMN,
    LOADER_PROCEDURE_GENERATION_PROMPT,
    REPLICATION_VIEW_GENERATION_PROMPT,
    SOURCE_STAGING_TABLE,
    derive_procedure_name,
    get_predefined_requirement,
    resolve_document_id_column,
    resolve_view_name,
)
from ..utils import call_counter
from ..utils.logger import get_logger
from ..utils.llm_retry import llm_call_with_retry
from ..utils.sql_formatter import detect_object_type, pretty_print, strip_markdown_fences
from .enricher import EnrichmentResult
from .schema_graph import SchemaGraph


log = get_logger("generator")
sql_log = get_logger("sql")


@dataclass
class GenerationResult:
    module: str
    object_name: str
    procedure_name: str
    view_sql: str
    procedure_sql: str
    registry: Dict
    raw_view_response: str = ""
    raw_procedure_response: str = ""
    notes: List[str] = field(default_factory=list)


class ObjectGenerator:
    """Drive the LLM to emit a replication view and matching loader procedure."""

    def __init__(self, llm: Optional[Runnable] = None) -> None:
        self.llm = llm or self._default_llm()

    @staticmethod
    def _default_llm() -> Runnable:
        from .llm_provider import get_llm
        return get_llm()

    # ------------------------------------------------------------------
    # Streaming invocation with live progress logging
    # ------------------------------------------------------------------
    def _stream_generate(self, prompt, *, label: str, run_log=None, run_id: str = "") -> str:
        """
        Call the LLM in streaming mode and accumulate the full text, logging
        progress every few seconds so the UI/log shows the model is actively
        working instead of appearing frozen for many minutes.

        The streaming call is wrapped in ``llm_call_with_retry``. This matters:
        run_26f25b67b58a.log died with an httpx.RemoteProtocolError ~1397s into a
        stream, and the retry helper previously only guarded the blocking
        fallback path — so the failure that actually happens in practice had no
        retry at all. A retried attempt discards the partial text and restarts,
        which is the correct semantics for a truncated generation.

        Falls back to a single blocking invoke() only if the provider does not
        support streaming.
        """
        import time

        def _emit(text: str):
            log.info(text)
            if run_log:
                run_log.info(text)

        def _stream_once() -> str:
            chunks: List[str] = []
            char_count = 0
            last_log = time.monotonic()
            start = last_log
            _emit(f"GEN: streaming {label} (live progress every ~5s)...")

            for chunk in self.llm.stream(prompt):
                piece = chunk.content if hasattr(chunk, "content") else str(chunk)
                if piece:
                    chunks.append(piece)
                    char_count += len(piece)
                now = time.monotonic()
                if now - last_log >= 5.0:
                    elapsed = int(now - start)
                    _emit(f"GEN: {label} — {char_count} chars so far ({elapsed}s elapsed)")
                    last_log = now

            total_elapsed = int(time.monotonic() - start)
            _emit(f"GEN: {label} complete — {char_count} chars in {total_elapsed}s")
            return "".join(chunks)

        try:
            text = llm_call_with_retry(
                _stream_once, label=label, max_retries=max(1, settings.llm_max_retries),
            )
        except (AttributeError, NotImplementedError):
            # Provider doesn't support .stream() — fall back to blocking call
            _emit(f"GEN: {label} (streaming unavailable, using blocking call)...")
            resp = llm_call_with_retry(
                lambda: self.llm.invoke(prompt), label=label,
                max_retries=max(1, settings.llm_max_retries),
            )
            text = resp.content if hasattr(resp, "content") else str(resp)

        call_counter.incr_llm(run_id)
        return text

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------
    def generate(
        self,
        module: str,
        schema: dict,
        graph: SchemaGraph,
        enrichment: EnrichmentResult,
        *,
        object_name: Optional[str] = None,
        procedure_name: Optional[str] = None,
        requirement: str = "",
        run_log=None,
        run_id: str = "",
    ) -> GenerationResult:
        module = module.upper()

        # Use the caller's requirement when supplied, otherwise the module's
        # predefined requirement. Either way the prompt text is what names the
        # view — see prompts/templates.py.
        effective_requirement = requirement.strip() or get_predefined_requirement(module)

        # The view name is resolved FROM THE PROMPT, not from a hardcoded
        # per-module constant. Whatever is resolved here becomes the single
        # source of truth threaded through generation and validation.
        object_name = object_name or resolve_view_name(effective_requirement, module=module)
        procedure_name = procedure_name or derive_procedure_name(object_name)

        # The loader's document-id filter column likewise comes from the prompt,
        # defaulting to JE_HEADER_ID.
        doc_column = resolve_document_id_column(effective_requirement)

        column_schema_str = self._format_column_schema(module)
        source_tables_str = self._format_source_tables(schema)
        join_hints_str = self._format_join_hints(graph, module)
        enriched_mappings_str = self._format_enrichment(enrichment)
        line_types_str = self._format_line_types_for_module(module)

        view_prompt = REPLICATION_VIEW_GENERATION_PROMPT.format_messages(
            module=module,
            object_name=object_name,
            requirement=effective_requirement,
            column_schema=column_schema_str,
            source_tables=source_tables_str,
            join_hints=join_hints_str,
            enriched_mappings=enriched_mappings_str,
            line_types=line_types_str,
        )
        msg = f"GEN: Calling LLM to generate view {object_name}"
        log.info(msg)
        if run_log: run_log.info(msg)
        view_raw = self._stream_generate(
            view_prompt, label=f"view {object_name}", run_log=run_log, run_id=run_id,
        )
        view_sql = pretty_print(strip_markdown_fences(view_raw), object_type="view")

        # --- 2. Loader procedure ---
        proc_prompt = LOADER_PROCEDURE_GENERATION_PROMPT.format_messages(
            view_name=object_name,
            procedure_name=procedure_name,
            module=module,
            staging_table=SOURCE_STAGING_TABLE,
            date_column=DEFAULT_DATE_COLUMN,
            doc_column=doc_column,
        )
        msg = f"GEN: Calling LLM to generate procedure {procedure_name}"
        log.info(msg)
        if run_log: run_log.info(msg)
        proc_raw = self._stream_generate(
            proc_prompt, label=f"procedure {procedure_name}", run_log=run_log, run_id=run_id,
        )
        proc_sql = pretty_print(strip_markdown_fences(proc_raw), object_type="procedure")

        # Record the emitted artefacts in the SQL log (SPEC Section 9).
        sql_log.info(
            "GENERATED_VIEW | module=%s | object=%s | chars=%d\n%s",
            module, object_name, len(view_sql or ""), view_sql,
        )
        sql_log.info(
            "GENERATED_PROCEDURE | module=%s | object=%s | target=%s | chars=%d\n%s",
            module, procedure_name, SOURCE_STAGING_TABLE, len(proc_sql or ""), proc_sql,
        )

        # --- 3. Field mapping registry (deterministic, derived from inputs) ---
        registry = self._build_registry(module, enrichment, object_name)

        return GenerationResult(
            module=module,
            object_name=object_name,
            procedure_name=procedure_name,
            view_sql=view_sql,
            procedure_sql=proc_sql,
            registry=registry,
            raw_view_response=view_raw,
            raw_procedure_response=proc_raw,
        )

    # ------------------------------------------------------------------
    # Prompt-context builders
    # ------------------------------------------------------------------
    def _format_column_schema(self, module: str) -> str:
        """
        Render the unified 52-column shape, marking which columns this module
        genuinely sources and which it must emit as NULL padding.
        """
        lines = []
        for col in get_unified_columns():
            native = is_native(module, col.alias)
            tag = "SOURCE " if native else "NULL-PAD"
            required = "REQUIRED" if (col.required and native) else "optional"
            line = (f"  [{tag}] {col.alias:<28} | {col.slt_field:<40} | "
                    f"{col.sap_target:<25} | {required}")
            if native and col.type_safe_pattern:
                line += f"\n      type-safe source pattern: {col.type_safe_pattern}"
            lines.append(line)
        return "\n".join(lines)

    def _format_source_tables(self, schema: dict) -> str:
        """
        Format ALL source tables for the LLM prompt.
        The LLM identifies which are relevant — we do not pre-filter.
        """
        system_skip = {
            "RECVERSION", "PARTITION", "DATAAREAID_COPY",
            "DEFINITIONGROUP", "EXECUTIONID", "ISSELECTED",
            "TRANSFERSTATUS", "INSTANCERELATIONTYPE",
            "SYNCSTARTDATETIME", "ROWVERSION",
        }
        lines = []
        for canonical, table in schema.get("tables", {}).items():
            actual = table.get("actual_name", canonical)
            cols = table.get("columns", [])
            col_names = [c["name"] for c in cols
                         if c["name"].upper() not in system_skip]
            col_str = ", ".join(col_names[:60])
            suffix = f" ... (+{len(col_names)-60} more)" if len(col_names) > 60 else ""
            lines.append(f"  {canonical} (db: {actual}) | {col_str}{suffix}")
        return "\n".join(lines)


    def _format_join_hints(self, graph: SchemaGraph, module: str) -> str:
        # Pick a sensible anchor per module; this guides the planner.
        anchors = {"AP": "VENDINVOICEJOUR", "AR": "CUSTINVOICEJOUR", "GL": "GENERALJOURNALENTRY"}
        anchor = anchors.get(module)
        if not anchor or anchor not in graph.graph:
            return "  (no join hints — generator should plan from foreign keys directly)"
        lines = [f"  Anchor table: {anchor}"]
        for neighbour in graph.neighbours(anchor):
            edge = graph.graph[anchor][neighbour]
            lines.append(
                f"  {anchor}.{edge['from_column']} -> {neighbour}.{edge['to_column']}"
            )
        return "\n".join(lines)

    def _format_enrichment(self, enrichment: EnrichmentResult) -> str:
        lines = []
        for col in enrichment.columns[:80]:    # cap to keep prompt size sensible
            mapping = (
                f"{col.mapping.slt_field} -> {col.mapping.sap_target}"
                if col.mapping else "no_mapping"
            )
            lines.append(f"  - {col.source_table}.{col.source_column} ({col.data_type}) -> {mapping}")
        return "\n".join(lines)

    def _format_line_types_for_module(self, module: str) -> str:
        """Module-relevant LINE_TYPE values."""
        per_module = {
            "AP": ["LINE", "CREDIT", "PRDTAX", "WHTAX", "CLEARING", "WHT_CLEARING", "DOC_CHANGE"],
            "AR": ["LINE", "DEBIT", "PRDTAX", "CLEARING", "DOC_CHANGE"],
            "GL": ["LINE", "COPA", "DOC_CHANGE"],
        }
        types = per_module.get(module, list(LINE_TYPE_ROUTING.keys()))
        return ", ".join(types)

    # ------------------------------------------------------------------
    # Field mapping registry construction
    # ------------------------------------------------------------------
    def _build_registry(
        self,
        module: str,
        enrichment: EnrichmentResult,
        view_name: str,
    ) -> Dict:
        mappings = []
        for col in enrichment.columns:
            if col.mapping is None:
                continue
            mappings.append({
                "d365_source": f"{col.source_table}.{col.source_column}",
                "d365_data_type": col.data_type,
                "view_alias": col.mapping.d365_column,
                "slt_field": col.mapping.slt_field,
                "sap_target": col.mapping.sap_target,
                "confidence": col.mapping.confidence,
                "rationale": col.mapping.rationale,
                "sources_used": col.sources_used,
            })
        return {
            "module": module,
            "view_name": view_name,
            "generated_at_utc": None,    # filled in by storage layer
            "mapping_count": len(mappings),
            "mappings": mappings,
        }
