"""
Hybrid retriever with cross-encoder re-ranking.

This is the core of ERPForge's upgraded RAG. It implements the classic modern
retrieval stack and — crucially — lets each stage fall back cleanly:

    Stage 1  BM25 (sparse)      lexical overlap; catches exact cryptic tokens
                                like AMOUNTMST, DATAAREAID, LINE_TYPE.
    Stage 2  Dense (embeddings) semantic similarity; catches meaning like
                                "amount in local currency" ↔ AMOUNTMST.
    Fusion   RRF                Reciprocal Rank Fusion merges the two ranked
                                lists without needing comparable scores.
    Stage 3  Cross-encoder      re-reads (query, passage) jointly and produces
             re-ranker          a precise relevance score for the top candidates.

Why a re-ranker matters (viva-ready explanation)
------------------------------------------------
Bi-encoders (the dense embedding model) encode the query and each passage
*separately*, then compare vectors. That is fast and scalable but lossy — the
model never sees the query and passage together. A cross-encoder encodes the
*pair* in a single forward pass, so it can weigh fine-grained interactions
("does THIS passage actually answer THIS query?"). It is too slow to run over a
whole corpus, which is exactly why it is used as a second-stage re-ranker over
a small fused candidate set. This two-stage retrieve-then-rerank design is the
standard high-precision RAG architecture, and applying it to ERP schema
semantification is novel — no prior ERP-to-CFIN tool does grounded retrieval,
let alone re-ranked retrieval.

Everything heavy is imported lazily and guarded, so importing this module never
fails, and a machine with none of the optional deps still gets working BM25 (or
keyword) retrieval.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .capabilities import retrieval_capabilities
from .corpus import Passage


class RetrievalStrictError(RuntimeError):
    """
    Raised when strict mode is on and the advanced retrieval stack (dense
    embeddings and/or cross-encoder re-ranker) cannot be loaded. In strict mode
    the pipeline refuses to silently degrade to a weaker method, because doing so
    would misrepresent which technique actually produced the results.
    """


# ----------------------------------------------------------------------------- config
@dataclass
class RetrievalConfig:
    """Tunable knobs for the retrieval pipeline."""

    # bge-small-en-v1.5 is the strongest small CPU embedding model (~130 MB);
    # bge-reranker-base is its matching cross-encoder. Both fit a 4 GB budget.
    embed_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "BAAI/bge-reranker-base"
    candidate_k: int = 20          # how many to pull from each retriever before fusion
    rrf_k: int = 60                # RRF damping constant (standard default)
    final_k: int = 5               # how many to return after re-ranking
    use_dense: bool = True         # allow callers to force BM25-only
    use_reranker: bool = True      # allow callers to disable re-ranking
    trust_weight: float = 0.15     # how much source-trust nudges the final score
    strict: bool = True            # if True, raise when dense/rerank cannot load
                                   # instead of silently degrading to bm25


@dataclass
class RetrievedHit:
    """A passage plus the scores that got it here — full provenance."""

    passage: Passage
    bm25_rank: Optional[int] = None
    dense_rank: Optional[int] = None
    fused_score: float = 0.0
    rerank_score: Optional[float] = None
    final_score: float = 0.0
    stages: List[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "passage_id": self.passage.passage_id,
            "source": self.passage.source,
            "trust": self.passage.trust,
            "text": self.passage.text,
            "meta": self.passage.meta,
            "bm25_rank": self.bm25_rank,
            "dense_rank": self.dense_rank,
            "fused_score": round(self.fused_score, 6),
            "rerank_score": None if self.rerank_score is None else round(self.rerank_score, 6),
            "final_score": round(self.final_score, 6),
            "stages": self.stages,
        }


# ----------------------------------------------------------------------------- tokenizer
def _tokenize(text: str) -> List[str]:
    """
    Lightweight tokenizer that also splits ERP-style identifiers so BM25 can
    match sub-tokens: AMOUNTMST → ['amountmst','amount','mst'] where sensible.
    Pure Python — no NLTK dependency.
    """
    import re

    raw = re.findall(r"[A-Za-z0-9_/]+", text.lower())
    out: List[str] = []
    for tok in raw:
        out.append(tok)
        # split snake_case and slashes
        for part in re.split(r"[_/]+", tok):
            if part and part != tok:
                out.append(part)
    return out


# ----------------------------------------------------------------------------- retriever
class HybridRetriever:
    """
    Build once from a corpus, then call `.search(query, k)` many times.

    Construct via `HybridRetriever.from_corpus(passages)` so index construction
    (which may load models) happens explicitly and can be timed by the profiler.
    """

    def __init__(self, passages: Sequence[Passage], config: Optional[RetrievalConfig] = None) -> None:
        self.passages: List[Passage] = list(passages)
        self.config = config or RetrievalConfig()
        self.caps = retrieval_capabilities()

        self._bm25 = None
        self._embed_model = None
        self._faiss_index = None
        self._doc_embeddings = None
        self._reranker = None

        self._active_stages: List[str] = []

    # ------------------------------------------------------------------ factory
    @classmethod
    def from_corpus(cls, passages: Sequence[Passage], config: Optional[RetrievalConfig] = None) -> "HybridRetriever":
        inst = cls(passages, config)
        inst._build_indexes()
        return inst

    # ------------------------------------------------------------------ build
    def _build_indexes(self) -> None:
        """Construct whatever indexes the environment supports."""
        texts = [p.text for p in self.passages]

        # --- BM25 (sparse) ---
        if self.caps.bm25 and texts:
            try:
                from rank_bm25 import BM25Okapi

                self._bm25 = BM25Okapi([_tokenize(t) for t in texts])
                self._active_stages.append("bm25")
            except Exception:
                self._bm25 = None

        # --- Dense (embeddings + FAISS) ---
        # In strict mode we do NOT swallow errors: if dense retrieval is
        # requested but cannot load, we raise so the failure is visible and the
        # pipeline never silently fabricates a weaker (bm25) result.
        if self.config.use_dense and self.caps.dense and texts:
            try:
                self._build_dense(texts)
                self._active_stages.append("dense")
            except Exception as exc:  # noqa: BLE001
                if self.config.strict:
                    raise RetrievalStrictError(
                        f"Dense retrieval failed to load (embedding model "
                        f"'{self.config.embed_model}'). This is usually because the "
                        f"model is not cached locally and could not be downloaded "
                        f"from Hugging Face on this network.\n"
                        f"Fix: run  python -m backend.evaluation.download_models  "
                        f"once on a network that can reach huggingface.co, then re-run.\n"
                        f"Underlying error: {type(exc).__name__}: {exc}"
                    ) from exc
                self._faiss_index = None
        elif self.config.use_dense and not self.caps.dense:
            if self.config.strict:
                raise RetrievalStrictError(
                    "Dense retrieval requested but sentence-transformers/faiss are "
                    "not installed. Fix: pip install sentence-transformers faiss-cpu"
                )

        # --- Cross-encoder re-ranker ---
        if self.config.use_reranker and self.caps.reranker:
            try:
                from sentence_transformers import CrossEncoder

                self._reranker = CrossEncoder(self.config.reranker_model)
                self._active_stages.append("reranker")
            except Exception as exc:  # noqa: BLE001
                if self.config.strict:
                    raise RetrievalStrictError(
                        f"Cross-encoder re-ranker failed to load (model "
                        f"'{self.config.reranker_model}'). Usually the model is not "
                        f"cached locally and could not be downloaded from Hugging Face.\n"
                        f"Fix: run  python -m backend.evaluation.download_models  once, "
                        f"then re-run.\n"
                        f"Underlying error: {type(exc).__name__}: {exc}"
                    ) from exc
                self._reranker = None
        elif self.config.use_reranker and not self.caps.reranker:
            if self.config.strict:
                raise RetrievalStrictError(
                    "Re-ranker requested but sentence-transformers is not installed. "
                    "Fix: pip install sentence-transformers"
                )

    def _build_dense(self, texts: List[str]) -> None:
        import faiss  # type: ignore
        import numpy as np
        from sentence_transformers import SentenceTransformer

        self._embed_model = SentenceTransformer(self.config.embed_model)
        emb = self._embed_model.encode(
            texts, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False
        ).astype("float32")
        self._doc_embeddings = emb
        index = faiss.IndexFlatIP(emb.shape[1])   # inner product on normalised = cosine
        index.add(emb)
        self._faiss_index = index

    # ------------------------------------------------------------------ mode
    @property
    def active_mode(self) -> str:
        if self._reranker and self._faiss_index is not None:
            return "hybrid+rerank"
        if self._faiss_index is not None and self._bm25 is not None:
            return "hybrid"
        if self._bm25 is not None:
            return "bm25"
        return "keyword"

    # ------------------------------------------------------------------ search
    def search(self, query: str, k: Optional[int] = None) -> List[RetrievedHit]:
        """Return up to k re-ranked hits for the query."""
        k = k or self.config.final_k
        if not self.passages:
            return []

        bm25_order = self._bm25_search(query)
        dense_order = self._dense_search(query)

        if not bm25_order and not dense_order:
            if self.config.strict:
                raise RetrievalStrictError(
                    "Retrieval produced no candidates from bm25 or dense stages. "
                    "Refusing to fall back to raw keyword overlap in strict mode."
                )
            return self._keyword_fallback(query, k)

        fused = self._rrf_fuse(bm25_order, dense_order)
        candidates = fused[: self.config.candidate_k]

        if self._reranker is not None and candidates:
            candidates = self._rerank(query, candidates)

        # trust nudge + final sort
        for hit in candidates:
            base = hit.rerank_score if hit.rerank_score is not None else hit.fused_score
            hit.final_score = base + self.config.trust_weight * hit.passage.trust
        candidates.sort(key=lambda h: h.final_score, reverse=True)
        return candidates[:k]

    # ------------------------------------------------------------------ stage 1
    def _bm25_search(self, query: str) -> List[int]:
        if self._bm25 is None:
            return []
        scores = self._bm25.get_scores(_tokenize(query))
        ranked = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        return [i for i in ranked[: self.config.candidate_k] if scores[i] > 0]

    # ------------------------------------------------------------------ stage 2
    def _dense_search(self, query: str) -> List[int]:
        if self._faiss_index is None or self._embed_model is None:
            return []
        import numpy as np

        q = self._embed_model.encode(
            [query], convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False
        ).astype("float32")
        _scores, idx = self._faiss_index.search(q, self.config.candidate_k)
        return [int(i) for i in idx[0] if i >= 0]

    # ------------------------------------------------------------------ fusion
    def _rrf_fuse(self, bm25_order: List[int], dense_order: List[int]) -> List[RetrievedHit]:
        """
        Reciprocal Rank Fusion: score(d) = Σ 1/(rrf_k + rank_i(d)).

        RRF needs only the *rank* of a document in each list, not its raw score,
        so it fuses BM25 (unbounded scores) and cosine (0..1) without any
        normalisation headaches. This is the standard, robust fusion method.
        """
        rrf_k = self.config.rrf_k
        scores: Dict[int, float] = {}
        bm25_rank: Dict[int, int] = {}
        dense_rank: Dict[int, int] = {}

        for rank, doc in enumerate(bm25_order):
            scores[doc] = scores.get(doc, 0.0) + 1.0 / (rrf_k + rank)
            bm25_rank[doc] = rank
        for rank, doc in enumerate(dense_order):
            scores[doc] = scores.get(doc, 0.0) + 1.0 / (rrf_k + rank)
            dense_rank[doc] = rank

        order = sorted(scores.keys(), key=lambda d: scores[d], reverse=True)
        hits: List[RetrievedHit] = []
        for doc in order:
            stages = []
            if doc in bm25_rank:
                stages.append("bm25")
            if doc in dense_rank:
                stages.append("dense")
            hits.append(
                RetrievedHit(
                    passage=self.passages[doc],
                    bm25_rank=bm25_rank.get(doc),
                    dense_rank=dense_rank.get(doc),
                    fused_score=scores[doc],
                    stages=stages,
                )
            )
        return hits

    # ------------------------------------------------------------------ stage 3
    def _rerank(self, query: str, candidates: List[RetrievedHit]) -> List[RetrievedHit]:
        pairs = [[query, h.passage.text] for h in candidates]
        try:
            scores = self._reranker.predict(pairs)
        except Exception:
            return candidates
        for h, s in zip(candidates, scores):
            h.rerank_score = float(s)
            if "reranker" not in h.stages:
                h.stages.append("reranker")
        return candidates

    # ------------------------------------------------------------------ fallback
    def _keyword_fallback(self, query: str, k: int) -> List[RetrievedHit]:
        """
        Last resort when no retriever is available at all: rank passages by
        raw token-overlap count. Guarantees `search()` always returns something
        useful even on a bare-bones environment.
        """
        q_tokens = set(_tokenize(query))
        scored = []
        for p in self.passages:
            overlap = len(q_tokens & set(_tokenize(p.text)))
            if overlap:
                scored.append((overlap, p))
        scored.sort(key=lambda x: x[0], reverse=True)
        hits = []
        for overlap, p in scored[:k]:
            hits.append(
                RetrievedHit(
                    passage=p,
                    fused_score=float(overlap),
                    final_score=float(overlap) + self.config.trust_weight * p.trust,
                    stages=["keyword"],
                )
            )
        return hits
