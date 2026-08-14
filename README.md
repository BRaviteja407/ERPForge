# ERPForge

**RAG-Augmented Automated Database Object Generation for Legacy ERP Financial Data
Extraction Targeting SAP Central Finance.**

BITS Pilani M.Tech (AI/ML) dissertation — Raviteja Bonu (2024AA05407).

ERPForge connects to a live Microsoft Dynamics 365 Finance & Operations SQL Server,
derives a schema graph, semantically enriches every column with its SAP SLT
`/1LT/CF_E_*` target using a retrieval-augmented chain on a local Ollama model, then
generates a T-SQL replication view plus a loader procedure and validates both against
the live database.

`SPEC.md` is the authoritative specification. This file is how you run it.

---

## 1. What it produces

For a chosen module (AP, AR, or GL):

| Artefact | Description |
|---|---|
| Replication view | `CREATE OR ALTER VIEW <name>` — one `UNION ALL` branch per business scenario, emitting a unified 52-column shape |
| Loader procedure | `INSERT INTO source_stg SELECT * FROM <view> WHERE <date range> AND <document id>` |
| Field mapping registry | JSON record of every D365 column → SLT field → SAP target, with confidence |
| Validation report | Six-stage report including a live server-side `NOEXEC` parse |
| ERD | NetworkX-derived FK graph as JSON |

The **view name comes from the prompt**, not from a hardcoded constant. Predefined
AP/AR/GL prompts state their name in the prompt text; a custom prompt states whatever
name you want. Either way the emitted `CREATE VIEW` is checked against it and the run
fails on mismatch.

---

## 2. Requirements

| Component | Requirement |
|---|---|
| Python | 3.11+ (3.13 in use) |
| Node | 18+ (for the frontend) |
| Database | SQL Server reachable from this machine, with **ODBC Driver 18** installed |
| LLM | [Ollama](https://ollama.com/download) running locally |
| RAM | 8 GB minimum; 32 GB comfortable |
| GPU | Optional but **strongly** recommended — see Section 6 |

---

## 3. Setup

### 3.1 Backend

```powershell
cd C:\BITSProject\erpforge
python -m venv backend\.venv
.\backend\.venv\Scripts\pip install -r backend\requirements.txt
```

### 3.2 Ollama

```powershell
ollama serve                      # if not already running as a service
ollama pull qwen2.5-coder:3b
```

### 3.3 Configuration

Copy the example env file and fill in **your own** database credentials:

```powershell
Copy-Item backend\.env.example backend\.env
```

Then edit `backend\.env`:

```ini
DB_SERVER=your-sql-server-hostname-or-ip
DB_DATABASE=your-d365-database-name
DB_USER=your-sql-login
DB_PASSWORD=your-password
```

ERPForge **fails fast with a clear message** if these are left as placeholders.
`backend/.env` is git-ignored and must never be committed with real credentials.

**If your database uses affixed table names** (e.g. `ISWVendTransStaging`), set:

```ini
TABLE_PREFIX=ISW
TABLE_SUFFIX=Staging
TABLE_SEPARATOR=_
```

This is used to resolve and strip real database table names. Both the separated
(`ISW_VendTrans_Staging`) and concatenated (`ISWVendTransStaging`) conventions work.
Getting this wrong silently degrades documentation grounding, column de-duplication,
and per-table column caps — so set it if your environment uses affixes.

### 3.4 Frontend

```powershell
cd frontend
npm install
```

---

## 4. Running

Two terminals:

```powershell
# Terminal 1 — backend
cd C:\BITSProject\erpforge
.\backend\.venv\Scripts\python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

```powershell
# Terminal 2 — frontend
cd C:\BITSProject\erpforge\frontend
npm run dev
```

Then open the URL Vite prints (usually <http://localhost:5173>).

There are also `start.bat` and `start_debug.bat` at the repo root.

### Health check

`GET http://localhost:8000/api/healthz` reports both dependencies:

```json
{
  "db_connected": true,  "db_detail": "…",
  "llm_connected": true, "llm_detail": "model qwen2.5-coder:3b available",
  "llm_model": "qwen2.5-coder:3b"
}
```

The UI shows these as green/red dots. **Generation is blocked until both are green** —
this is deliberate, so a run cannot fail 90 seconds in because the model was not pulled.

---

## 5. Using it

1. Open **Generate**.
2. Pick a module (AP / AR / GL).
3. Choose **predefined** or **write your own**.
   - A custom prompt **must name the view**, e.g.
     *"create a view named `MY_AP_EXTRACT` that …"*.
   - It may also name the loader's document-id filter column, e.g.
     *"filter on `VOUCHER_NUM` column"* (default is `JE_HEADER_ID`).
4. Click **Generate** and watch the pipeline step indicator and the LLM/search call
   counters — these are how you tell "working" from "hung" during enrichment.
5. Open **Run detail** for validation badges and artefacts, and **Registry** for the
   field-mapping table with its coverage percentage.

Pipeline stages, in order:

```
llm_preflight → db_connect → schema_ingest → schema_graph
              → enrichment → generation → validation → registry_alignment
```

---

## 6. Performance — read this before demoing

ERPForge runs a local model on whatever hardware you give it. **On CPU-only hardware
it is slow, and no configuration change fixes that.**

Measured on the reference box — 32 GB RAM, **no GPU**, 4 cores @ 2.1 GHz, warm
(model already resident):

| Model | Throughput | Relative |
|---|---|---|
| `qwen2.5-coder:3b` | **2.85 tokens/sec** | baseline |
| `qwen2.5-coder:7b` | **1.42 tokens/sec** | 2× slower |

What that means in practice:

| Operation | Approx. output | `3b` | `7b` |
|---|---|---|---|
| One 10-column enrichment batch | ~700 tokens | ~4 min | ~8 min |
| One view generation | ~3000 tokens | ~17 min | ~35 min |

These extrapolations match the recorded historical runs (view generation observed at
1000–1400s on 3b), so treat them as realistic rather than optimistic.

**The constraint is CPU, not RAM.** 32 GB would comfortably hold a 14b model, but it
would run near ~0.7 tok/s and a single view would take over an hour. `qwen2.5-coder:3b`
is the recommended default on CPU-only hardware — not because it is the best model, but
because it is the largest that finishes in demo-tolerable time. **Move above 3b only on
a machine with a GPU.**

### Making a live demo viable

In rough order of impact:

1. **Warm the caches.** Run each module once beforehand. Enrichment results are cached
   per `(table, column)` signature in `backend/schema_cache/`, and D365 documentation is
   cached in `backend/schema_cache/webdocs/`. A repeat run of the same module sends
   **zero** already-enriched columns to the model and makes **zero** network lookups.
   This is by far the biggest lever. It is a cache, not a bypass — the run is still real.
2. **Exclude Ollama from Windows Defender.** On the reference box `MsMpEng` had consumed
   1673 CPU-seconds competing with inference on the same 4 cores:
   ```powershell
   Add-MpPreference -ExclusionPath "$env:USERPROFILE\.ollama"
   Add-MpPreference -ExclusionProcess "ollama.exe"
   Add-MpPreference -ExclusionProcess "llama-server.exe"
   ```
3. **Keep the model resident** so it is not reloaded between calls:
   ```powershell
   $env:OLLAMA_KEEP_ALIVE = "30m"
   ```
4. **Close other CPU consumers** — browsers, IDE indexers, antivirus scans.
5. **Use a GPU box if one is available.** This changes the picture more than everything
   above combined.

---

## 7. Logs and artefacts

| Path | Contents |
|---|---|
| `backend/logs/app.log` | General application events |
| `backend/logs/audit.log` | Run lifecycle: `PIPELINE_START`, `STEP_START/END`, `PIPELINE_END` |
| `backend/logs/sql.log` | Every statement sent to SQL Server, plus generated artefacts |
| `backend/logs/run_<id>.log` | Full per-run trace (also streamed live to the UI) |
| `backend/output/` | Generated `.sql`, registry JSON, validation JSON, ERD JSON |
| `backend/schema_cache/` | Ingested schema, enrichment cache, CDM documentation cache |

---

## 8. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `DB_SERVER is still a placeholder` | Fill in real credentials in `backend/.env`. |
| LLM dot is red, "model not pulled" | `ollama pull qwen2.5-coder:3b`. |
| LLM dot is red, "cannot reach Ollama" | `ollama serve`, and check `OLLAMA_BASE_URL`. |
| Run seems frozen during enrichment | Check the LLM call counter on Generate. If it is still incrementing it is working — see Section 6. |
| Enrichment reports 0% mappings | Check the run log for JSON parse-failure warnings. Reduce `ENRICH_BATCH_SIZE`. |
| `ReadTimeout` during enrichment | Raise `OLLAMA_READ_TIMEOUT_SECONDS`; on slow CPUs a batch can exceed the default 300s. |
| Documentation grounding finds nothing | Set `TABLE_PREFIX`/`TABLE_SUFFIX` so affixed names canonicalise (Section 3.3). |
| ODBC driver errors | Install **ODBC Driver 18 for SQL Server**. |

---

## 9. Repository layout

```
erpforge/
  SPEC.md              authoritative specification
  README.md            this file
  RUNNING.md           extended run notes
  REQUIREMENTS.md      earlier retrieval-upgrade round
  backend/             FastAPI app, pipeline modules, data contracts
  frontend/            React + Vite UI
```
