# ERPForge — Enhancement Requirements Specification

**Purpose.** This document lists the requirements for the ERPForge enhancement
round triggered by (a) the sense that the pipeline was "plug-and-play" and (b)
two explicit evaluator comments. Each requirement has an ID, a rationale, an
acceptance criterion, and a build status. Requirements marked **[BUILT]** are
delivered and tested in the `erpforge_retrieval_upgrade/` bundle; **[PENDING]**
items are scoped for the next round.

The two evaluator comments driving this round:

> **C1.** Include comparisons with recent state-of-the-art Text-to-SQL, RAG, and
> agentic code generation frameworks to better establish the novelty and
> performance of ERPForge.
>
> **C2.** Strengthen scalability and deployment analysis by evaluating execution
> time, resource utilization, robustness under complex schemas, and long-term
> performance in production-scale ERP migration.

---

## Group A — Make the RAG real (root cause of the "plug-and-play" feel)

The original enrichment was a substring scan of a Python dict plus one LLM call.
There was no corpus, no index, no ranking, no re-ranker. This group makes the
central novelty claim ("Structured Semantification RAG") actually true.

| ID | Requirement | Rationale | Acceptance criterion | Status |
|----|-------------|-----------|----------------------|--------|
| A1 | Build a retrievable corpus from SLT targets, FK relationships, and consultant docs | Retrieval needs something to retrieve from | Corpus builder returns N>0 passages with provenance + trust from real `slt_targets.py` | **[BUILT]** — 171 passages for AP (132 SLT + 39 FK) |
| A2 | Sparse retrieval (BM25) over the corpus | Catches exact cryptic ERP tokens (AMOUNTMST, DATAAREAID) | BM25 returns correct SLT field for description queries | **[BUILT]** |
| A3 | Dense retrieval via sentence embeddings + FAISS | Catches meaning ("local currency amount" ↔ AMOUNTMST) that BM25 misses | Dense index builds; cosine top-k returns semantically related fields | **[BUILT]** (activates when sentence-transformers+faiss installed) |
| A4 | Hybrid fusion of sparse + dense (Reciprocal Rank Fusion) | Combining lexical + semantic beats either alone | RRF merges two disagreeing ranked lists into one order | **[BUILT]** — verified with unit test |
| A5 | **Cross-encoder re-ranker** as second stage | Bi-encoders score query/passage separately (lossy); cross-encoder reads the pair jointly for high precision | Re-ranker reorders fused candidates; ordering changes measurably | **[BUILT]** — verified with unit test |
| A6 | Graceful degradation ladder | Heavy deps (torch) won't always install; must stay functional | With zero optional deps, pipeline still returns results (keyword mode); mode is reported honestly | **[BUILT]** — tested at every rung |
| A7 | Per-hit provenance (stages, ranks, scores, source trust) | Ties retrieval to the existing registry cross-validation quality gate | Every hit carries bm25_rank, dense_rank, fused_score, rerank_score, trust | **[BUILT]** |
| A8 | Retrieval-grounded enrichment wired into `enricher.py` with fallback | The production pipeline must actually use retrieval | `enrich_module()` uses retriever when available, keyword otherwise; no behaviour regression | **[BUILT]** |

---

## Group B — SOTA comparison (evaluator comment C1)

| ID | Requirement | Rationale | Acceptance criterion | Status |
|----|-------------|-----------|----------------------|--------|
| B1 | Retrieval-quality evaluation: Recall@k, MRR, nDCG | Prove the re-ranker/hybrid helps, don't assert it | Harness reports the three metrics across keyword/bm25/hybrid/rerank on a labelled gold set | **[BUILT]** — `retrieval_eval.py` |
| B2 | Ablation across retrieval configurations | Show the contribution of each stage | Single run produces a 4-row comparison table (keyword→rerank) | **[BUILT]** |
| B3 | Positioning table vs DIN-SQL, C3, TAG, GPT-4o direct prompting | Evaluator explicitly asked for SOTA comparison | Dissertation table comparing problem setting, retrieval, target, and why direct benchmark transfer is/ isn't valid | **[PENDING]** — methodology drafted below; needs write-up |
| B4 | One honest quantitative axis of comparison (execution-valid SQL rate) | A fair, runnable comparison point vs a direct-LLM baseline | Extend existing Tier-1 A/B (`run_benchmark.py`) with a SOTA-style zero-shot config already present as Baseline A | **[PARTIAL]** — Baseline A exists; label + framing pending |

**B3 methodology (for the dissertation, no new code required):**
ERPForge is compared *conceptually* against Spider/BIRD-era systems (DIN-SQL, C3)
and agentic graph systems (TAG) on axes where the comparison is meaningful:
problem setting (undocumented legacy ERP schema vs documented benchmark DB),
output (multi-scenario UNION-ALL view + procedure + registry vs single query),
retrieval (hybrid+rerank grounding vs schema-in-prompt), and target alignment
(SLT `/1LT/CF_E_*` vs none). Direct Spider/BIRD execution-accuracy comparison is
explicitly scoped as not valid (different task) — the honest position examiners
prefer over a strained head-to-head.

---

## Group C — Scalability & deployment analysis (evaluator comment C2)

| ID | Requirement | Rationale | Acceptance criterion | Status |
|----|-------------|-----------|----------------------|--------|
| C1 | Per-stage execution-time profiling | C2 asks for execution time | Profiler records wall-clock per stage | **[BUILT]** — `scalability.py` `profile_stage` |
| C2 | Resource-utilisation measurement (memory; CPU if available) | C2 asks for resource utilization | Reports peak Python memory (tracemalloc) always; RSS + CPU% when psutil present | **[BUILT]** |
| C3 | Robustness under complex schemas | C2 asks for robustness under complex schemas | Synthetic scaler builds 50→2000-table schemas and profiles each | **[BUILT]** |
| C4 | Scaling characterisation (how cost grows with schema size) | Needed for "production-scale" claim | Auto-generated interpretation paragraph reporting build-time and query-latency growth shape | **[BUILT]** — e.g. "10× schema → 4.5× build (sub-linear)" |
| C5 | Long-term / production considerations write-up | C2 asks for production-scale performance | Dissertation subsection: caching, rate limits, concurrency, cost per run | **[PENDING]** — inputs now measurable via C1–C4 |

---

## Group D — Novelty reinforcement (optional, low cost)

| ID | Requirement | Rationale | Acceptance criterion | Status |
|----|-------------|-----------|----------------------|--------|
| D1 | Confidence-weighted retrieval fusion | Surfaces per-mapping confidence into outputs | Trust prior nudges final score; confidence emitted per column | **[BUILT]** |
| D2 | Retrieval provenance in the field-mapping registry | Explains *why* each mapping was chosen | Registry entries optionally carry retrieval provenance | **[PENDING]** — hook exposed (`enricher._retrieval_provenance`); generator wiring pending |

---

## Out of scope for this round (unchanged from SPEC.md)

- GNN-based learned schema embeddings (locked out in EI-4; NetworkX traversal stays).
- ETL/ACDOCA transformation downstream of CF_E_* staging.
- Full Oracle/Infor adapter implementations (stubs remain).
- Master-data replication.

---

## Traceability summary

| Evaluator comment | Requirements addressing it | Round status |
|-------------------|----------------------------|--------------|
| "plug-and-play" feel | A1–A8 | **Built** |
| C1 — SOTA comparison | B1, B2 (built); B3, B4 (write-up pending) | Partly built |
| C2 — scalability/deployment | C1–C4 (built); C5 (write-up pending) | Mostly built |

The **[PENDING]** items are all dissertation write-ups whose *inputs are now
measurable* because the harnesses exist — no further engineering is required to
produce them, only running the harnesses and writing up results in your
dissertation/PPT format (to be supplied).
