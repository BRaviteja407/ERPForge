# ERPForge — Functional & Technical Specification

**Project.** ERPForge — RAG-Augmented Automated Database Object Generation for
Legacy ERP Financial Data Extraction Targeting SAP Central Finance.

**Context.** BITS Pilani M.Tech (AI/ML) dissertation.
Student: Raviteja Bonu (2024AA05407).

**Status of this document.** This file is the source of truth for architecture,
module responsibilities, data contracts, and locked decisions. It was authored in
the August 2026 hardening pass and reflects the code as it stands after that pass.
Where this pass changed a previously-assumed decision, the change is recorded
explicitly in **Section 18**. `REQUIREMENTS.md` remains the record of the earlier
retrieval-upgrade round and its evaluator comments; it is complementary, not
superseded.

---

## 1. Problem statement

Migrating a legacy ERP onto SAP Central Finance (CFIN) requires extracting
financial transactions from the source system and landing them in SAP's SLT
staging structures (`/1LT/CF_E_*`). In practice this is done by consultants who
hand-write replication views against an undocumented source schema, guided by
tribal knowledge of which source column feeds which SAP field.

ERPForge automates that step for Microsoft Dynamics 365 Finance & Operations
(D365 F&O). It reads the live source schema, derives the relationship graph,
semantically enriches each column with its likely SLT/SAP target using a
retrieval-augmented chain, and generates the T-SQL replication view plus its
loader procedure — then validates the result against the live database.

The hard part is not SQL generation. It is **semantic grounding**: deciding that
`VendTrans.AMOUNTMST` is the local-currency amount that feeds `BSEG.DMBTR`. That
is what the retrieval layer exists to solve.

---

## 2. System overview

```
                    ┌───────────────────────────────────────────┐
                    │  Live D365 F&O SQL Server (read-only)      │
                    └────────────────────┬──────────────────────┘
                                         │ pyodbc
   ┌─────────────────────────────────────▼──────────────────────────────────┐
   │  1. Schema Ingester      discover tables/columns/FKs, cache to disk      │
   │  2. Schema Graph + ERD   NetworkX graph, join paths, ERD JSON            │
   │  3. RAG Enricher         hybrid retrieval + CDM docs + LLM → mappings    │
   │  4. Object Generator     LLM → replication view + loader procedure       │
   │  5. Validator            6-stage validation incl. live NOEXEC parse      │
   │  6. Registry Validator   registry ↔ SQL cross-check, GL-coupling warning │
   └─────────────────────────────────────┬──────────────────────────────────┘
                                         │
                    ┌────────────────────▼──────────────────────┐
                    │  Artefacts: view.sql, procedure.sql,       │
                    │  registry.json, validation.json, ERD, logs │
                    └───────────────────────────────────────────┘
```

Orchestrated by **Module 6 — Coordinator**, exposed over FastAPI, driven by a
React/Vite frontend.

---

## 3. Technology stack

| Concern | Choice | Notes |
|---|---|---|
| Backend | FastAPI + uvicorn | `backend/main.py` |
| Frontend | React + Vite | `frontend/src` |
| Source DB | SQL Server via `pyodbc` | ODBC Driver 18 |
| LLM | **Ollama only**, local | `qwen2.5-coder:3b` default |
| Orchestration | LangChain core | prompts, output parsers |
| Sparse retrieval | `rank-bm25` | required |
| Dense retrieval | `sentence-transformers` + `faiss-cpu` | optional |
| Re-ranking | cross-encoder (`bge-reranker-base`) | optional |
| Graph | NetworkX | FK traversal only |
| SQL lint | `sqlfluff` (tsql dialect) | Stage 1 |
| Doc grounding | Common Data Model schema | Section 13 |

There is no hosted LLM provider and no API key anywhere in the system.

---

## 4. Repository layout

```
erpforge/
  SPEC.md                     this document
  REQUIREMENTS.md             prior retrieval-upgrade round
  backend/
    main.py                   FastAPI app + endpoints
    config.py                 pydantic-settings, single source of config
    db.py                     shared pyodbc connection
    storage.py                run records (in-memory + JSON index)
    data/
      slt_targets.py          authoritative SLT/SAP field registry
      view_column_schemas.py  required output columns per module
      line_type_routing.py    LINE_TYPE vocabulary (reference only, §11)
      d365_relationships.py   documented FK edges
    prompts/templates.py      prompts + contractual object names (§11)
    modules/
      schema_ingester.py      Module 1
      schema_graph.py         Module 2
      erd_builder.py          Module 2
      enricher.py             Module 3
      web_docs.py             Module 3 — CDM documentation retrieval
      retrieval/              Module 3 — BM25 / dense / rerank
      generator.py            Module 4
      validator.py            Module 5
      registry_validator.py   Module 5
      coordinator.py          Module 6
      llm_provider.py         Ollama client + health
    utils/
      logger.py               layered logging (§9)
      llm_retry.py            connection-aware retry
      call_counter.py         per-run LLM/search counters
      fuzzy_matcher.py        env-affix canonicalisation
      execution_plan.py       NOEXEC + STATISTICS capture
      sql_formatter.py, type_safety.py
    evaluation/               benchmark + scalability harnesses
```

---

## 5. Scope

### In scope

- Read-only connection to a **live** D365 F&O SQL Server.
- Schema discovery, caching, and FK graph construction.
- Retrieval-grounded semantic enrichment of source columns to SLT/SAP targets.
- Generation of one replication view and one loader procedure per module.
- Modules **AP**, **AR**, **GL**.
- Six-stage validation including a live server-side `NOEXEC` parse.
- Registry ↔ SQL cross-validation and a GL-coupling advisory.
- Layered logging and per-run artefacts.

### Out of scope

- **Mock, synthetic, demo, or offline schema modes.** ERPForge only ever runs
  against the live database. See Section 18, Decision 8.
- ETL/transformation downstream of the `source_stg` landing table.
- Master-data replication.
- GNN-based learned schema embeddings (NetworkX traversal only).
- Full Oracle/Infor adapter implementations (stubs remain in `adapters/`).
- Write access of any kind to the source database.

---

## 6. Novelty claims

1. **Structured Semantification RAG.** Column-level semantic mapping grounded in a
   purpose-built corpus (SLT registry + FK relationships + consultant documents +
   Microsoft's published CDM schema), retrieved by hybrid BM25 + dense search and
   re-ranked by a cross-encoder — rather than schema-in-prompt.
2. **Target-aligned generation.** Output is aligned to a concrete downstream
   contract (SLT `/1LT/CF_E_*` semantics), not free-form SQL.
3. **Registry cross-validation as a quality gate.** A deterministic field-mapping
   registry is produced alongside the SQL and the two are cross-checked, making
   mapping coverage a measurable metric rather than an assertion.

Claims 1 and 3 depend on non-zero mapping coverage; Section 15 treats coverage as
the primary metric for exactly this reason.

---

## 7. Data contracts

- **`data/slt_targets.py`** — the authoritative SLT/SAP field registry, keyed by
  CF_E_* table, each entry carrying `slt_field`, `sap_target_table`,
  `sap_target_field`, and a description. This is the retrieval corpus's trust
  anchor.
- **`data/view_column_schemas.py`** — the required output columns per module, with
  alias, SLT field, SAP target, `required` flag, and an optional type-safe source
  pattern. Drives validation Stage 3.
- **`data/d365_relationships.py`** — documented FK edges used for join hints and
  the full-database ERD.
- **`data/line_type_routing.py`** — the LINE_TYPE vocabulary. See Section 11.

---

## 8. Module responsibilities

### Module 1 — Schema Ingester (`schema_ingester.py`)
Discovers tables, columns, data types, and foreign keys from the live database and
caches the result under `schema_cache/`. Honours the configured table
prefix/suffix/separator convention. There is no mock schema path.

### Module 2 — Schema Graph + ERD (`schema_graph.py`, `erd_builder.py`)
Builds a NetworkX graph of tables and FK edges, exposes neighbour lookup and join
paths, and emits ERD JSON per module and for the whole database.

### Module 3 — RAG Enricher (`enricher.py`, `web_docs.py`, `retrieval/`)
Produces an `EnrichedColumn` per source column: business meaning, and where one
can be established, a `FieldMapping` to an SLT field and SAP target with a
confidence score and rationale.

Source priority:
1. JSON schema cache — column name and data type from the live DB.
2. `data/slt_targets.py` — authoritative SLT/SAP reference.
3. **Microsoft CDM schema** — canonical entity name, business-area path, and full
   documented column inventory per table (Section 13).
4. Consultant documents — uploaded PDF/DOCX/XLSX under `docs/`.

Cost discipline (Section 14) is a first-class concern here: small batches, column
de-duplication, and a persistent cache.

### Module 4 — Object Generator (`generator.py`)
Assembles the schema, join hints, enriched mappings, and required column schema
into the generation prompts and drives the LLM in streaming mode. Emits the view
SQL, the loader procedure SQL, and a deterministic field-mapping registry derived
from the enrichment (not from the model's prose).

### Module 5 — Validator (`validator.py`, `registry_validator.py`)
Six validation stages (Section 12) plus the registry cross-check and GL-coupling
advisory.

### Module 6 — Coordinator (`coordinator.py`)
Runs the pipeline end to end, writes artefacts, maintains the run record, emits
audit entries, and publishes live progress (`current_step`, `llm_calls`,
`search_calls`) for the UI.

Pipeline step keys, in order:

```
llm_preflight → db_connect → schema_ingest → schema_graph
              → enrichment → generation → validation → registry_alignment
```

`llm_preflight` runs **before** any database or schema work so a missing Ollama
model fails in seconds rather than ~90 seconds into a run.

---

## 9. Logging

Four streams, configured in `utils/logger.py`:

| Stream | File | Rotation | Content |
|---|---|---|---|
| app | `logs/app.log` | rotating | general application events, console mirror |
| audit | `logs/audit.log` | append-only | run lifecycle and per-step outcomes |
| sql | `logs/sql.log` | rotating | every statement sent to SQL Server, plus generated artefacts |
| run | `logs/run_<id>.log` | per run | full forensic trace, also streamed to the UI over SSE |

Audit records: `PIPELINE_START`, `STEP_START`, `STEP_END` (with per-step detail
such as table counts and mapping coverage), `PIPELINE_ABORT`, `PIPELINE_END`.

SQL records: `NOEXEC` statements, `VALIDATE` / `VALIDATE_RESULT`,
`NOEXEC_SKIPPED`, `GENERATED_VIEW`, `GENERATED_PROCEDURE`.

---

## 10. Configuration

All configuration flows through `backend/config.py` (pydantic-settings) and is set
in `backend/.env`. `backend/.env.example` carries placeholders and is the file that
ships. `backend/.env` is git-ignored and must never contain real credentials in the
distributed project.

Selected keys:

| Key | Default | Purpose |
|---|---|---|
| `OLLAMA_MODEL` | `qwen2.5-coder:3b` | local model |
| `OLLAMA_NUM_CTX` | `8192` | context window |
| `OLLAMA_CONNECT_TIMEOUT_SECONDS` | `10` | connect/write/pool timeout |
| `OLLAMA_READ_TIMEOUT_SECONDS` | `120` | gap allowed **between streamed chunks** |
| `ENRICH_BATCH_SIZE` | `10` | columns per enrichment LLM call |
| `WEB_SEARCH_ENABLED` | `true` | CDM/documentation grounding |
| `RETRIEVAL_STRICT` | `true` | fail loudly if dense/rerank cannot load |
| `TABLE_PREFIX` / `TABLE_SUFFIX` / `TABLE_SEPARATOR` | empty / empty / `_` | environment naming convention |
| `DB_SERVER` / `DB_DATABASE` / `DB_USER` / `DB_PASSWORD` | — | required, no mock fallback |

`config.py` fails fast with an actionable message if `DB_*` still holds the
placeholder values from `.env.example`.

**Operational note.** If the environment uses affixed table names, set
`TABLE_PREFIX` and `TABLE_SUFFIX`. Both the separated (`ISW_VendTrans_Staging`)
and concatenated (`ISWVendTransStaging`) conventions are supported. Leaving these
unset when the database uses affixes degrades documentation grounding, column
de-duplication, and per-table column caps.

---

## 11. Generated object contract

### 11.1 Object naming — resolved from the prompt

**The view name comes from the prompt, not from a hardcoded per-module constant.**
There is no enforced name anywhere in the pipeline.

Two routes, one mechanism:

- A **predefined AP/AR/GL template** states one specific view name *in its own
  template text* (e.g. the AP template literally reads "Create a view named
  `OT_D365FNO_AP_VIEW` that …").
- A **free-form user prompt** states whichever name the user wants (e.g. "create
  a view named `MY_AP_EXTRACT` that …").

`prompts/templates.resolve_view_name()` parses the name out of the prompt text in
both cases, so a custom prompt is a first-class path rather than a special case.
The resolved string becomes the single source of truth: it is threaded into
generation, carried on `GenerationResult.object_name`, and passed to the validator
as `required_view_name`.

`validator.py` contains **no hardcoded name and performs no module lookup** — it
compares the emitted `CREATE VIEW` name against the name it was given. Comparison
is case-insensitive and tolerant of bracket/quote/schema qualification, so
`[dbo].[MY_VIEW]` matches `MY_VIEW` while `MY_VIEW_2` does not.

The loader-procedure name is derived from the resolved view name
(`derive_procedure_name`: `*_VIEW` → `*_LOAD`).

Default names written into the predefined templates:

| Module | View | Loader procedure |
|---|---|---|
| AP | `OT_D365FNO_AP_VIEW` | `OT_D365FNO_AP_LOAD` |
| AR | `OT_D365FNO_AR_VIEW` | `OT_D365FNO_AR_LOAD` |
| GL | `OT_D365FNO_GL_VIEW` | `OT_D365FNO_GL_LOAD` |

These are defaults belonging to the template text — change the template text and
the resolved name changes with it.

### 11.2 View structure

**Unified 52-column shape.** Every module view emits the *same* 52 columns, in the
same order — the union of the shared core and all three modules' extras
(`data/view_column_schemas.UNIFIED_VIEW_COLUMNS`). Columns a module does not
source are emitted as `NULL AS <alias>`.

This exists because the loader is `INSERT INTO source_stg SELECT * FROM <view>`
against one shared staging table, and `SELECT *` requires a single fixed shape.
The native shapes differ — AP 45, AR 36, GL 33 columns, with only 28 common — so
padding to the 52-column union is what makes one shared `source_stg` possible.

`get_required_columns(module)` stays **native-only**: a GL view is not required to
populate `VENDOR_NUMBER`, since it emits that column as padding.

Structure:

- `CREATE OR ALTER VIEW <resolved name> AS`
- `UNION ALL` of one `SELECT` branch per business scenario
- Every branch selects all 52 columns in the unified order
- `VIEW_DEFINITION` — descriptive literal per branch (also identifies the module)
- `LINE_TYPE` — literal per branch, from the module's vocabulary
- `COMPANY_CODE` = `UPPER(<DATAAREAID source>)`
- `JE_HEADER_ID` = voucher key + `DATAAREAID`, with explicit `CAST`
- Inline mapping comment on every column
- Terminated with `GO`

LINE_TYPE vocabulary per module:

| Module | LINE_TYPE values |
|---|---|
| AP | `LINE`, `CREDIT`, `PRDTAX`, `WHTAX`, `CLEARING`, `WHT_CLEARING`, `DOC_CHANGE` |
| AR | `LINE`, `DEBIT`, `PRDTAX`, `CLEARING`, `DOC_CHANGE` |
| GL | `LINE`, `COPA`, `DOC_CHANGE` |

### 11.3 Loader procedure — `source_stg`

The loader is a **single filtered INSERT ... SELECT \*** from the module view into
a shared staging table named `source_stg`:

```sql
CREATE OR ALTER PROCEDURE <resolved name>_LOAD
    @FromDate    DATETIME2     = NULL,
    @ToDate      DATETIME2     = NULL,
    @DocumentId  NVARCHAR(100) = NULL
AS
BEGIN
    SET XACT_ABORT ON; SET NOCOUNT ON;
    BEGIN TRY
        INSERT INTO source_stg
        SELECT * FROM <resolved view name>
        WHERE (@FromDate   IS NULL OR POSTED_DATE  >= @FromDate)
          AND (@ToDate     IS NULL OR POSTED_DATE  <= @ToDate)
          AND (@DocumentId IS NULL OR JE_HEADER_ID  = @DocumentId);
    END TRY
    BEGIN CATCH
        -- RAISERROR severity 16, re-raising the original message
    END CATCH
END
GO
```

Contract:

- **All three parameters are optional and nullable.** A NULL parameter disables
  its filter, so the procedure runs unfiltered, date-range-only, id-only, or both.
- **Date filter** applies to `POSTED_DATE`, the view's effective posting date.
- **Document-id filter** defaults to `JE_HEADER_ID`, unless the prompt explicitly
  names a different column — `resolve_document_id_column()` parses that from the
  prompt text, the same way the view name is resolved.
- **`SELECT *` is used deliberately.** It is safe precisely because every view
  emits the identical 52-column shape (Section 11.2).
- `source_stg` is **shared** by AP, AR, and GL and has **no module discriminator
  column**. The originating module is implied by `VIEW_DEFINITION`.
- `LINE_TYPE` is carried through as an ordinary column.
- **No LINE_TYPE branching, and no fan-out to `/1LT/CF_E_*` tables.**

#### LINE_TYPE → CF_E_* routing is out of scope

`data/line_type_routing.py` is retained as **reference metadata only**. The
`LINE_TYPE → /1LT/CF_E_*` map documents where each line type is ultimately
destined once downstream ETL consumes `source_stg`; `HEADER_TARGET` is unused.
Routing rows into the CF_E_* tables is explicitly **not** ERPForge's
responsibility under this design — it belongs to downstream ETL.

The LINE_TYPE *vocabulary* remains authoritative: each view branch must still emit
one of its literal values, which is what preserves the SAP CFIN target alignment
behind novelty claim 2.

---

## 12. Validation stages

| # | Stage | Check | Failure |
|---|---|---|---|
| 1 | Syntactic | `sqlfluff` parse against tsql | hard (tooling failure is non-blocking) |
| 2 | NOEXEC | server-side parse under `SET NOEXEC ON` against the live DB | hard |
| 3 | Coverage | every `required` column from the module schema appears | hard |
| 4 | Type safety | no naked numeric+string concatenation | hard |
| 5 | Plan health | logical reads under `LOGICAL_READS_WARN_THRESHOLD` | soft |
| 6 | Object name | emitted `CREATE VIEW` name equals the name resolved from the prompt | hard |

`ValidationReport.passed` is the conjunction of all six. The report also carries
`coverage_percent`, `missing_columns`, `emitted_view_name`, `required_view_name`,
and a list of findings `{stage, severity, code, message, line}`.

**Registry cross-validation** (`registry_validator.py`) compares the aliases in
the generated registry against the aliases actually present in the SQL, reporting
`aligned`, `aliases_in_registry`, `aliases_in_sql`, `missing_from_sql`,
`missing_from_registry`, and `notes`. The **GL-coupling advisory** surfaces in
`notes` when GL is generated without its AP/AR counterparts.

Run status is `success` only when validation passes **and** the registry is
aligned; otherwise `partial`; `failure` on exception.

---

## 13. Retrieval and documentation grounding

### 13.1 Hybrid retrieval (`modules/retrieval/`)

Corpus built from the SLT registry, FK relationships, and consultant documents.
Sparse BM25 and dense embedding retrieval are fused by Reciprocal Rank Fusion and
re-ranked by a cross-encoder. Every hit carries provenance (bm25 rank, dense rank,
fused score, rerank score, source trust). With `RETRIEVAL_STRICT=true`, failure to
load the dense/rerank stack raises rather than silently degrading, so the reported
retrieval mode is always honest.

Cross-encoder grounding is CPU-bound, so it is applied to a bounded representative
sample of columns (`RETRIEVAL_MAX_GROUND`, default 20) whose results shape the SLT
context for the whole run.

### 13.2 Microsoft documentation grounding (`modules/web_docs.py`)

Grounds enrichment in Microsoft's published D365 F&O schema rather than the
model's parametric recall.

**Primary source — Common Data Model.** Microsoft publishes authoritative D365 F&O
table definitions as `*.cdm.json` in `microsoft/CDM`. One request to the `Tables`
subtree indexes ~29,000 table schemas; each table then yields its canonical entity
name, its business-area path (e.g. `Finance > AccountsPayable > Transaction`), and
its full documented column inventory. Deterministic and not rate-limited.

**Citation.** The CDM path maps 1:1 onto the public `learn.microsoft.com` URL, so
every grounded table carries a real documentation link.

**Fallback — DuckDuckGo.** Retained for tables absent from CDM. In practice the
pinned `duckduckgo-search` release is aggressively rate-limited and usually
returns nothing; it is a genuine fallback, not the main path.

Rules:
- One lookup per **distinct** table, never per column.
- Results cached under `schema_cache/webdocs/`; the CDM index is cached as
  `_cdm_index.json`. A repeat run issues zero network calls.
- Transient failures are **not** cached, so a rate-limit or offline blip cannot
  permanently poison the cache.
- Never fatal — any failure degrades to "no documentation" and the run continues.

---

## 14. Cost discipline

Small batches are necessary for correctness on a 3B model but multiply call
counts. Four mechanisms keep the total bounded:

1. **Table filtering.** Only module-relevant tables are enriched; CDC and system
   tables are excluded.
2. **System-column exclusion and per-table caps.** Infrastructure columns
   (`RECID`, `PARTITION`, …) are never sent; large localisation-heavy tables are
   capped via `_TABLE_MAX_COLS`.
3. **Signature de-duplication.** Columns are enriched once per
   `(canonical_table, column)` signature and fanned back out to every physical
   column that shares it, so environment variants of the same logical table cost
   one enrichment.
4. **Persistent enrichment cache.** `schema_cache/enrichment_cache_<module>.json`
   stores every enriched signature. A repeat run for the same module sends **zero**
   already-enriched columns to the LLM.

The same discipline applies to documentation lookups (Section 13.2).

---

## 15. Evaluation

**Primary metric — registry mapping coverage.** The percentage of enriched columns
carrying an SLT/SAP mapping. This is the metric that substantiates novelty claims 1
and 3; a zero result invalidates them, which is why zero coverage is escalated as
an explicit warning in the run log, the audit trail, and the UI rather than passing
silently.

Supporting metrics:
- **Retrieval quality** — Recall@k, MRR, nDCG across keyword / BM25 / hybrid /
  rerank configurations (`evaluation/retrieval_eval.py`).
- **Execution-valid SQL rate** — does the generated view survive Stage 2 NOEXEC
  against the live database (`evaluation/run_benchmark.py`).
- **Validation pass rate** — proportion of the six stages passing.
- **Scalability** — per-stage wall-clock and peak memory across synthetic schemas
  of 50–2000 tables (`evaluation/scalability.py`).

Reported alongside these: LLM call count, documentation lookup count, cache hit
rate, and end-to-end wall-clock, all of which the run record now captures directly.

---

## 16. Operational runbook

**Preconditions**
1. Ollama running with the configured model pulled:
   `ollama serve` then `ollama pull qwen2.5-coder:3b`.
2. Network reachability to the D365 SQL Server, with real credentials in
   `backend/.env`.
3. Retrieval models cached locally (`python -m backend.evaluation.download_models`)
   if `RETRIEVAL_STRICT=true`.

**Health checks.** `GET /api/healthz` reports `db_connected` / `db_detail` and
`llm_connected` / `llm_detail` / `llm_model` / `llm_base_url`. The LLM check hits
Ollama's `/api/tags` and confirms the configured model is actually pulled.

**Warming the caches before a live demo.** Running each module once populates the
CDM index, the per-table documentation cache, and the enrichment cache. Subsequent
runs of the same module skip all already-enriched columns and issue no network
lookups. This is the supported way to make a live run fast — it is a cache, not a
bypass: every run still executes the real pipeline against the real database and
the real model.

---

## 17. Known limitations

1. **DuckDuckGo fallback is effectively unavailable.** `duckduckgo-search==6.3.0`
   is rate-limited on first request in current testing. Tables absent from the CDM
   index therefore receive no documentation grounding.
2. **CDM coverage is not universal.** Custom or ISV tables with no CDM entry get no
   documentation context.
3. **Cross-encoder grounding is sampled, not exhaustive**, to stay within CPU
   budget on the target hardware.
4. **Enrichment quality is bounded by the local model, and model size is bounded by
   CPU.** Measured warm throughput on the reference box (32 GB RAM, no GPU, 4 cores
   @ 2.1 GHz): `qwen2.5-coder:3b` 2.85 tok/s, `qwen2.5-coder:7b` 1.42 tok/s. A larger
   model would improve mapping quality, and 32 GB of RAM would hold one, but at
   ~0.7 tok/s a 14b model needs over an hour per view. 3b is the recommended default
   on CPU-only hardware for throughput reasons, not quality reasons; a GPU changes
   this conclusion entirely.
5. **First run is slow by design.** Cold caches plus a CPU-only model mean the
   first run of a module is the expensive one.

---

## 18. Locked decisions

| # | Decision | Status |
|---|---|---|
| 1 | Single LLM provider: local Ollama, no API keys | locked |
| 2 | NetworkX FK traversal; no learned graph embeddings | locked |
| 3 | Read-only access to the source database | locked |
| 4 | SLT registry (`data/slt_targets.py`) is the trust anchor for mappings | locked |
| 5 | Registry cross-validation is a quality gate, not advisory | locked |
| 6 | `RETRIEVAL_STRICT` defaults true — never silently degrade retrieval | locked |
| 7 | Modules limited to AP, AR, GL | locked |
| 8 | **No mock/demo/offline mode — live database only** | **changed, see below** |
| 9 | Validation includes a live server-side NOEXEC parse | locked |
| 10 | View name is resolved from the prompt and machine-enforced | added this pass |
| 11 | Loader target is `source_stg`, shared, no discriminator | added this pass |
| 12 | Every view emits the unified 52-column shape, NULL-padded | added this pass |
| 13 | LINE_TYPE → CF_E_* routing is out of scope (downstream ETL) | added this pass |

### Changes made in the August 2026 pass

These contradict earlier assumptions and are recorded here deliberately.

**Decision 8 — mock mode removed.** Earlier drafts treated a mock-schema mode as
in scope and as a demo fallback. It is now removed entirely: there is no
`MOCK_MODE`, no `MOCK_D365_SCHEMA`, no demo mode, no cached canned run, and no
fast path that bypasses the real database or the real model. Every run is a
genuine live execution. Rationale: a demo path that does not exercise the real
pipeline cannot evidence the dissertation's claims, and a divergent second code
path is a liability during a viva. Consequence: **the exam demo now requires
working VPN/database access and a running Ollama.** The supported mitigation is
cache warming (Section 16), which speeds up a real run without faking one.

**Decision 11 — `source_stg` replaces CF_E_* routing.** The loader previously
fanned view rows out across the nine `/1LT/CF_E_*` staging tables by `LINE_TYPE`,
with de-duplicated headers into `/1LT/CF_E_HEADER`. It now performs a single
INSERT into a shared `source_stg` table. `LINE_TYPE` survives as an ordinary
column; `data/line_type_routing.py` becomes reference metadata and `HEADER_TARGET`
is unused. The `LINE_TYPE` vocabulary remains authoritative for view generation.

**Decision 10 — view naming is prompt-resolved and machine-enforced.** An earlier
revision of this pass hardcoded one legal name per module and had the validator
look it up. That was replaced: the name is now parsed from the prompt text
(`resolve_view_name`), and `validator.py` holds no name and performs no lookup —
it checks the emitted SQL against the name it is handed. This makes a custom
user-written prompt ("create a view named `MY_THING` …") enforced exactly as
strictly as a predefined template, which the hardcoded design could not do.

**Decision 12 — unified 52-column view shape.** Measured native shapes were AP 45,
AR 36, GL 33 columns with only 28 in common. `INSERT INTO source_stg SELECT *`
against a single shared table is impossible with three different shapes, so all
views now emit the 52-column union and NULL-pad what they do not source.
Required-column validation remains native-only so padding is never mistaken for
coverage.

**Decision 13 — CF_E_* routing out of scope.** The loader no longer branches on
LINE_TYPE or writes the nine CF_E_* tables; that is downstream ETL's job. The
LINE_TYPE vocabulary is still emitted by the view and still authoritative.

---

## 19. Change log

**August 2026 — hardening pass.**

- Removed mock mode and demo mode entirely (Decision 8).
- Removed live credentials from `backend/.env`; added fail-fast placeholder
  detection in `config.py`.
- Fixed enrichment returning 0% SLT coverage: batch size 250 → 10, explicit JSON
  validation, per-column retry on parse failure, and explicit parse-failure
  logging instead of silent empty mappings.
- Added signature de-duplication and a persistent per-module enrichment cache.
- Added Microsoft CDM documentation grounding with per-table disk caching
  (`modules/web_docs.py`); enabled `WEB_SEARCH_ENABLED` by default.
- Rewrote `utils/llm_retry.py` to retry on connection-level failures
  (`RemoteProtocolError`, connection errors, timeouts) with exponential backoff,
  replacing 429-only logic that Ollama never triggers.
- Applied that retry to the **streaming** generation path, which previously had no
  retry at all — the exact path that died in `run_26f25b67b58a.log`.
- Added explicit client-side Ollama timeouts via `client_kwargs`
  (`ChatOllama` has no `timeout` field).
- Added an Ollama `/api/tags` preflight as pipeline step 0 and surfaced LLM health
  through `/api/healthz`.
- Wired `audit.log` and `sql.log`, which were 0 bytes across every recorded run.
- Enforced exact view names (Decision 10) with a new validation stage.
- Retargeted the loader procedure to `source_stg` (Decision 11).
- Added `current_step`, `llm_calls`, and `search_calls` to run records, and a new
  `GET /api/prompts` endpoint serving canonical per-module requirement text.
- Fixed `strip_env_affixes` to treat the separator as optional, so concatenated
  names such as `ISWVendTransStaging` canonicalise correctly. This bug silently
  disabled grounding, de-duplication, and per-table caps on the live environment.
- Fixed two latent reporting bugs in `coordinator.py`: a registry-count lookup
  using the wrong key (`column_mappings` instead of `mappings`, always reporting
  0) and a validation-error lookup using a non-existent `errors` key, which meant
  validation errors were never surfaced.

**Outstanding.** The frontend improvements scoped in this pass (pipeline-step
indicator, LLM status dot, live call counters, validation badges, registry
filtering) are **not implemented**. The backend contract they depend on is in
place and documented above.
