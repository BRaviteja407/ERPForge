"""
ERPForge retrieval subsystem.

This package turns ERPForge's enrichment stage into a *real* Retrieval-Augmented
Generation pipeline. Before this package existed, "RAG" in ERPForge meant a
keyword scan of a Python dictionary plus one LLM call — there was no corpus,
no index, no ranking, and no re-ranker.

The pipeline has three retrieval stages, each of which degrades gracefully if
its optional dependency is unavailable:

    Stage 1  Sparse retrieval (BM25)          — always available (pure Python)
    Stage 2  Dense retrieval (embeddings)     — needs sentence-transformers+faiss
    Stage 3  Cross-encoder re-ranking         — needs sentence-transformers

Fusion of Stage 1 + Stage 2 uses Reciprocal Rank Fusion (RRF). The re-ranker
then re-scores the fused candidate set by reading (query, passage) jointly.

Degradation ladder (best → simplest), chosen automatically at runtime:

    hybrid + rerank   →  hybrid (RRF)   →  BM25 only   →  keyword fallback

Public API:

    from .retrieval import HybridRetriever, RetrievalConfig, Passage

    retriever = HybridRetriever.from_corpus(passages)
    hits = retriever.search("local currency amount for a vendor invoice", k=5)
"""

from .corpus import CorpusBuilder, Passage
from .retriever import HybridRetriever, RetrievalConfig, RetrievedHit, RetrievalStrictError
from .capabilities import retrieval_capabilities

__all__ = [
    "CorpusBuilder",
    "Passage",
    "HybridRetriever",
    "RetrievalConfig",
    "RetrievedHit",
    "RetrievalStrictError",
    "retrieval_capabilities",
]
