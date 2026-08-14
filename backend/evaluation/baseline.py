"""
Baseline configurations for A/B evaluation (SPEC Section 15, Tier 1).

  DirectLLMBaseline        — Baseline A: zero-shot, raw schema only.
  EnrichmentOnlyBaseline   — Baseline B: RAG + SLT targets, no schema graph,
                             no registry cross-validation.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable

from ..config import settings
from ..data.view_column_schemas import get_column_schema
from ..modules.doc_ingester import DocIngester
from ..modules.enricher import Enricher
from ..utils.logger import get_logger
from ..utils.sql_formatter import pretty_print, strip_markdown_fences


log = get_logger("baseline")


@dataclass
class BaselineResult:
    name: str
    module: str
    object_name: str
    view_sql: str
    raw_response: str = ""


def _default_llm() -> Runnable:
    from ..modules.llm_provider import get_llm
    return get_llm()


# --------------------------------------------------------------------------
# Baseline A — Zero-shot: raw schema, no enrichment, no SLT targets
# --------------------------------------------------------------------------
_ZERO_SHOT_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "You are a T-SQL expert. Return only raw SQL — no Markdown, no commentary."),
    ("human",
     "Generate a replication view named OT_D365FNO_{module}_VIEW for the {module} module.\n\n"
     "Source schema:\n{schema_json}\n\n"
     "Select all financially relevant columns. Return SQL only."),
])


class DirectLLMBaseline:
    """Baseline A — zero-shot LLM with raw schema only."""

    def __init__(self, llm: Optional[Runnable] = None) -> None:
        self.llm = llm or _default_llm()

    def generate(self, module: str, schema: dict) -> BaselineResult:
        module = module.upper()
        prompt = _ZERO_SHOT_PROMPT.format_messages(
            module=module,
            schema_json=json.dumps(schema, indent=2)[:12000],
        )
        response = self.llm.invoke(prompt)
        raw = response.content if hasattr(response, "content") else str(response)
        sql = pretty_print(strip_markdown_fences(raw), object_type="view")
        return BaselineResult(
            name="baseline_A_zero_shot",
            module=module,
            object_name=f"OT_D365FNO_{module}_VIEW",
            view_sql=sql,
            raw_response=raw,
        )


# --------------------------------------------------------------------------
# Baseline B — Enrichment + SLT targets, but no schema graph, no registry
# --------------------------------------------------------------------------
_ENRICHMENT_ONLY_PROMPT = ChatPromptTemplate.from_messages([
    ("system", "You are a T-SQL expert. Return only raw SQL — no Markdown, no commentary."),
    ("human",
     "Generate a replication view named OT_D365FNO_{module}_VIEW for the {module} module.\n\n"
     "Enriched column context:\n{enriched_mappings}\n\n"
     "Authoritative SLT target columns for this module:\n{column_schema}\n\n"
     "Use the business-readable aliases exactly as listed. "
     "Add inline comments showing the SLT mapping per column. "
     "Return SQL only."),
])


class EnrichmentOnlyBaseline:
    """Baseline B — RAG enrichment + SLT targets, no schema graph hints."""

    def __init__(self, llm: Optional[Runnable] = None) -> None:
        self.llm = llm or _default_llm()

    def generate(self, module: str, schema: dict) -> BaselineResult:
        module = module.upper()

        # Run the enricher (same as full pipeline) but pass no graph hints
        enricher = Enricher(DocIngester(), llm=self.llm)
        enrichment = enricher.enrich_module(schema, module)

        enriched_str = "\n".join(
            f"  {c.source_table}.{c.source_column} ({c.data_type})"
            f" -> {c.mapping.slt_field if c.mapping else 'unmapped'}"
            f" | {c.business_meaning[:80]}"
            for c in enrichment.columns[:80]
        )

        col_schema_str = "\n".join(
            f"  {col.alias} | {col.slt_field} | {col.sap_target}"
            for col in get_column_schema(module)
        )

        prompt = _ENRICHMENT_ONLY_PROMPT.format_messages(
            module=module,
            enriched_mappings=enriched_str,
            column_schema=col_schema_str,
        )
        response = self.llm.invoke(prompt)
        raw = response.content if hasattr(response, "content") else str(response)
        sql = pretty_print(strip_markdown_fences(raw), object_type="view")
        return BaselineResult(
            name="baseline_B_enrichment_only",
            module=module,
            object_name=f"OT_D365FNO_{module}_VIEW",
            view_sql=sql,
            raw_response=raw,
        )
