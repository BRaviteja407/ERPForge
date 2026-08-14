"""
Bridge between the retrieval subsystem and the enrichment stage.

`enricher.py` used to build SLT context with a raw substring scan of a Python
dict (`_slt_context`). This bridge replaces that with genuine retrieval:

    * builds the corpus once per module (cached),
    * for each D365 column, forms a natural-language query from the column name
      + table + any business meaning,
    * retrieves and re-ranks the most relevant SLT/consultant passages,
    * returns a compact, high-signal context block for the LLM prompt PLUS a
      structured provenance record for the field-mapping registry.

The whole thing is optional: `RetrievalContext.available` tells the caller
whether real retrieval is active. If the retriever cannot be built (e.g. corpus
empty), the caller keeps using its existing keyword path unchanged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from ...utils.logger import get_logger
from .corpus import CorpusBuilder
from .retriever import HybridRetriever, RetrievalConfig, RetrievedHit

log = get_logger("retrieval_bridge")

# module-level cache so we build the index once per (module) per process
_RETRIEVER_CACHE: Dict[str, "RetrievalContext"] = {}


def _humanize_column(table: str, column: str) -> str:
    """Turn VENDTRANS.AMOUNTMST into a query the retriever can reason about."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", column)
    words = words.replace("_", " ")
    return f"{words} field in {table} — what SLT staging field and SAP target does it map to"


@dataclass
class ColumnGrounding:
    """Retrieval result for a single column — feeds both the prompt and registry."""

    column: str
    table: str
    context_block: str
    top_slt_field: Optional[str] = None
    top_sap_target: Optional[str] = None
    retrieval_confidence: float = 0.0
    provenance: List[dict] = None

    def __post_init__(self):
        if self.provenance is None:
            self.provenance = []


class RetrievalContext:
    """Holds a built retriever for one module and answers per-column queries."""

    def __init__(self, module: str, retriever: Optional[HybridRetriever]) -> None:
        self.module = module
        self.retriever = retriever

    @property
    def available(self) -> bool:
        return self.retriever is not None and bool(self.retriever.passages)

    @property
    def mode(self) -> str:
        return self.retriever.active_mode if self.retriever else "keyword"

    def ground_column(self, table: str, column: str, k: int = 4) -> ColumnGrounding:
        if not self.available:
            return ColumnGrounding(column=column, table=table, context_block="")

        query = _humanize_column(table, column)
        hits: List[RetrievedHit] = self.retriever.search(query, k=k)

        lines: List[str] = []
        provenance: List[dict] = []
        top_slt = top_sap = None
        top_conf = 0.0

        for i, h in enumerate(hits):
            meta = h.passage.meta or {}
            slt_field = meta.get("slt_field")
            sap_target = meta.get("sap_target")
            if i == 0:
                top_slt, top_sap = slt_field, sap_target
                # normalise a rerank/fused score into a rough 0..1 confidence
                top_conf = _confidence_from_hit(h)
            tag = slt_field or meta.get("kind") or h.passage.source
            lines.append(f"  - {tag}: {h.passage.text[:180]}")
            provenance.append(h.as_dict())

        return ColumnGrounding(
            column=column,
            table=table,
            context_block="\n".join(lines),
            top_slt_field=top_slt,
            top_sap_target=top_sap,
            retrieval_confidence=round(top_conf, 4),
            provenance=provenance,
        )


def _confidence_from_hit(hit: RetrievedHit) -> float:
    """
    Map a hit's score to a 0..1 confidence for the registry. Cross-encoder
    logits are unbounded, so we squash with a logistic; RRF/keyword scores are
    already small positives, so we clamp.
    """
    if hit.rerank_score is not None:
        return 1.0 / (1.0 + pow(2.718281828, -hit.rerank_score))
    return max(0.0, min(1.0, hit.fused_score * 5.0))


def _config_from_settings() -> RetrievalConfig:
    """Build a RetrievalConfig from the app settings (models + strict flag)."""
    try:
        from ...config import settings
        return RetrievalConfig(
            embed_model=settings.embedding_model,
            reranker_model=settings.reranker_model,
            use_dense=settings.retrieval_use_dense,
            use_reranker=settings.retrieval_use_reranker,
            strict=settings.retrieval_strict,
        )
    except Exception:
        # If settings can't be read for some reason, default to strict.
        return RetrievalConfig(strict=True)


def get_retrieval_context(module: str, doc_ingester=None, config: Optional[RetrievalConfig] = None) -> RetrievalContext:
    """
    Build (or reuse) a RetrievalContext for a module.

    Strict-mode contract: if the advanced retrieval stack (dense + rerank) is
    requested but cannot load, RetrievalStrictError propagates to the caller —
    it is NOT swallowed into a keyword fallback. This guarantees the pipeline
    never silently misrepresents which retrieval technique produced its results.
    Only genuinely benign conditions (e.g. an empty corpus) yield an unavailable
    context.
    """
    if module in _RETRIEVER_CACHE:
        return _RETRIEVER_CACHE[module]

    if config is None:
        config = _config_from_settings()

    passages = CorpusBuilder(module=module, doc_ingester=doc_ingester).build()
    if not passages:
        # No corpus is a real, benign edge case (e.g. unknown module) — not a
        # fabrication risk, so we return an unavailable context here.
        ctx = RetrievalContext(module, None)
        _RETRIEVER_CACHE[module] = ctx
        return ctx

    # HybridRetriever.from_corpus raises RetrievalStrictError in strict mode if
    # dense/rerank cannot load. We deliberately let it propagate.
    retriever = HybridRetriever.from_corpus(passages, config)
    log.info(
        "Retrieval index built for %s: %d passages, mode=%s",
        module, len(passages), retriever.active_mode,
    )
    ctx = RetrievalContext(module, retriever)
    _RETRIEVER_CACHE[module] = ctx
    return ctx
