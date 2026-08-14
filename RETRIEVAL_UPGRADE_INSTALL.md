# ERPForge Retrieval Upgrade — Integration Guide

This bundle upgrades ERPForge's enrichment stage from a keyword lookup into a
real hybrid RAG pipeline with a cross-encoder re-ranker, and adds two evaluation
harnesses the evaluator asked for (retrieval quality + scalability/resource
profiling).

Everything degrades gracefully: with no optional deps it runs BM25 (or keyword),
and it never crashes on a missing library.

## What's in this bundle

```
backend/
├── modules/
│   ├── retrieval/                 ← NEW package (drop in whole)
│   │   ├── __init__.py            public API
│   │   ├── capabilities.py        runtime dep detection
│   │   ├── corpus.py              builds passages from SLT + FKs + consultant docs
│   │   ├── retriever.py           BM25 + dense + RRF + cross-encoder rerank
│   │   ├── enrichment_bridge.py   per-column grounding + provenance
│   │   └── README.md              architecture + how to run
│   └── enricher.py                ← MODIFIED (retrieval-grounded SLT context + fallback)
├── evaluation/
│   ├── retrieval_eval.py          ← NEW  Recall@k / MRR / nDCG across configs
│   └── scalability.py             ← NEW  time + memory + query latency vs schema size
└── requirements.txt               ← MODIFIED (adds rank-bm25 + optional deps)
```

## How to integrate into your existing project

1. Copy the `backend/modules/retrieval/` folder into your project's
   `backend/modules/` directory.
2. Copy `backend/evaluation/retrieval_eval.py` and
   `backend/evaluation/scalability.py` into your `backend/evaluation/` directory.
3. Replace `backend/modules/enricher.py` with the one in this bundle. The only
   change is the SLT-context block inside `enrich_module()`: it now prefers the
   retriever and falls back to the original keyword path. All other behaviour
   (batching, 429 retry, keyword fallback) is unchanged.
4. Merge the new lines at the bottom of `requirements.txt`.

## Install

Minimum (sparse retrieval — always works, pure Python):

```bash
pip install rank-bm25==0.2.2
```

Full pipeline (dense retrieval + cross-encoder re-ranking):

```bash
pip install sentence-transformers==3.3.1 faiss-cpu==1.9.0
```

Optional richer resource metrics in the profiler:

```bash
pip install psutil==6.1.0
```

## Verify

```bash
# From the backend/ directory's parent, as a module:
python -m backend.evaluation.retrieval_eval --module AP --k 5
python -m backend.evaluation.scalability --sizes 50,200,500
```

The retrieval eval prints a table comparing `keyword` / `bm25` / `hybrid` /
`rerank` and — importantly — reports the `mode` that was actually active, so the
numbers are never misleading about what ran.

## Behaviour by environment

| Installed | enricher SLT context uses | eval `rerank` row runs as |
|-----------|---------------------------|---------------------------|
| nothing extra | keyword fallback (old behaviour) | keyword |
| rank-bm25 | BM25 retrieval | bm25 |
| + sentence-transformers + faiss-cpu | hybrid + cross-encoder rerank | hybrid+rerank |

No configuration flags are required — the pipeline detects capabilities at
runtime and self-selects the richest available mode.

## Note on the enricher change

The retriever exposes `self._retrieval_provenance` on the `Enricher` instance
after `enrich_module()` runs: a dict of `"TABLE.COLUMN" -> [scored hits]`. If you
want the field-mapping registry to record retrieval provenance (which stages
fired, rerank score, source trust) per column, read that dict in the generator
after enrichment and attach it to each registry entry. This is optional and does
not affect current registry cross-validation.
