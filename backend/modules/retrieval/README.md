# ERPForge Retrieval Subsystem

This package turns ERPForge's enrichment stage into a **real** Retrieval-Augmented
Generation pipeline. Previously "RAG" meant a substring scan of a Python dict plus
one LLM call — no corpus, no index, no ranking. This subsystem replaces that with
a modern two-stage retrieve-then-rerank architecture.

## Why this exists

An examiner reading the old `enricher.py` would see there was no retrieval to
speak of, which undercut the project's central novelty claim ("Structured
Semantification RAG"). This package makes the claim true and measurable.

## Architecture

```
                 ┌────────────────────────────────────────────┐
   query  ──────▶│  Stage 1: BM25 (sparse, lexical)           │──┐
 (column +       │  catches exact cryptic tokens: AMOUNTMST    │  │
  table +        └────────────────────────────────────────────┘  │
  meaning)       ┌────────────────────────────────────────────┐  │   ┌─────────┐
          ──────▶│  Stage 2: Dense embeddings (semantic)      │──┼──▶│  RRF    │
                 │  catches meaning: "local currency amount"   │  │   │ fusion  │
                 └────────────────────────────────────────────┘  │   └────┬────┘
                                                                  │        │
                                                                  │        ▼
                                                    ┌─────────────────────────────┐
                                                    │ Stage 3: Cross-encoder      │
                                                    │ re-ranker — reads (query,   │
                                                    │ passage) jointly, re-scores │
                                                    └──────────────┬──────────────┘
                                                                   ▼
                                                       top-k grounded passages
                                                       (+ full provenance)
```

## Graceful degradation ladder

Chosen automatically at runtime based on what is installed:

| Mode            | Needs                              | Behaviour |
|-----------------|------------------------------------|-----------|
| `hybrid+rerank` | sentence-transformers + faiss      | Full pipeline (best precision) |
| `hybrid`        | sentence-transformers + faiss      | BM25 + dense, RRF fused (no rerank) |
| `bm25`          | rank-bm25                          | Sparse retrieval only |
| `keyword`       | nothing                            | Token-overlap fallback (old behaviour) |

The pipeline **never crashes** on a missing dependency. `capabilities.py` probes
imports without importing the heavy libraries, and every stage is guarded.

## Files

| File | Responsibility |
|------|----------------|
| `capabilities.py` | Detect which optional deps are installed (cached) |
| `corpus.py` | Build a passage corpus from SLT targets + FK relationships + consultant docs |
| `retriever.py` | BM25 + dense + RRF fusion + cross-encoder rerank |
| `enrichment_bridge.py` | Per-column grounding + provenance for the enricher/registry |

## Running the evaluations

```bash
# Retrieval quality — compares keyword / bm25 / hybrid / rerank
#   (Recall@k, MRR, nDCG). Reports which mode was actually active.
python -m backend.evaluation.retrieval_eval --module AP --k 5 --out retrieval_ap.json

# Scalability — index build time, peak memory, query latency vs schema size
python -m backend.evaluation.scalability --sizes 50,200,500,1000 --out scaling.json
```

To unlock `hybrid+rerank` locally:

```bash
pip install sentence-transformers==3.3.1 faiss-cpu==1.9.0
```

## How provenance ties into the registry

Every retrieved hit records which stages touched it (`bm25`, `dense`, `reranker`),
its rank in each list, the fused score, the rerank score, and a source-trust
prior. The enricher stores this per column, so the field-mapping registry can
answer *why* a mapping was chosen and *how confident retrieval was* — feeding the
existing registry-vs-SQL cross-validation quality gate.
