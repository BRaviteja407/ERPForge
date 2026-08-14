"""
Runtime capability detection for the retrieval subsystem.

Every heavy dependency (rank-bm25, sentence-transformers, faiss) is optional.
This module probes what is actually importable *once*, caches the result, and
lets the rest of the pipeline choose the richest strategy the environment can
support — without ever crashing on a missing package.

This is the mechanism behind "build it to degrade gracefully": nothing here
imports a heavy library at module load time; it only checks availability.
"""

from __future__ import annotations

import functools
import importlib.util
from dataclasses import dataclass


def _installed(module_name: str) -> bool:
    """True if `import module_name` would succeed, without importing it."""
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        return False


@dataclass(frozen=True)
class RetrievalCapabilities:
    """Snapshot of which retrieval features the current environment supports."""

    bm25: bool          # rank_bm25 installed  → sparse retrieval
    dense: bool         # sentence-transformers + faiss  → dense retrieval
    reranker: bool      # sentence-transformers  → cross-encoder re-ranking

    @property
    def best_mode(self) -> str:
        """Human-readable label for the richest available strategy."""
        if self.dense and self.reranker:
            return "hybrid+rerank"
        if self.dense:
            return "hybrid"
        if self.bm25:
            return "bm25"
        return "keyword"

    def as_dict(self) -> dict:
        return {
            "bm25": self.bm25,
            "dense": self.dense,
            "reranker": self.reranker,
            "best_mode": self.best_mode,
        }


@functools.lru_cache(maxsize=1)
def retrieval_capabilities() -> RetrievalCapabilities:
    """
    Detect capabilities once and cache. Safe to call anywhere, any number of
    times. faiss ships as either `faiss` (GPU/manual) or `faiss-cpu` (which
    still imports as `faiss`), so we only check the import name.
    """
    has_st = _installed("sentence_transformers")
    has_faiss = _installed("faiss")
    return RetrievalCapabilities(
        bm25=_installed("rank_bm25"),
        dense=has_st and has_faiss,
        reranker=has_st,
    )
