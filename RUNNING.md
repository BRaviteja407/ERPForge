# ERPForge — Running Guide

ERPForge runs on a **local, key-free LLM by default** (Ollama). No API key is
required. The model runs locally through Ollama, configured in
`backend\.env`.

---

## Prerequisites (install once, before anything else)

| Item | Download |
|---|---|
| Python 3.11+ | https://python.org |
| Node.js 20+ | https://nodejs.org |
| ODBC Driver 18 for SQL Server | https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server |
| Ollama (local LLM — no API key) | https://ollama.com/download |

---

## Step 0 — Set up Ollama (one time)

The LLM runs locally through Ollama, so there is no key and no per-minute limit.

1. Install the Ollama desktop app from https://ollama.com/download.
   (If you already have it, e.g. the desktop app, it runs a background server
   automatically — you do not need to run `ollama serve` manually.)
2. Pull the model. Use the 3B coder model — on CPU-only hardware the limit is
   compute, not RAM (measured: 3b = 2.85 tok/s, 7b = 1.42 tok/s on 4 cores @ 2.1 GHz):
   ```
   ollama pull qwen2.5-coder:3b
   ```
   On a tight machine, use the smaller one and set `OLLAMA_MODEL=qwen2.5-coder:1.5b`
   in `backend\.env`:
   ```
   ollama pull qwen2.5-coder:1.5b
   ```
3. Confirm it works:
   ```
   ollama run qwen2.5-coder:3b "Write a T-SQL SELECT of the top 5 rows from VENDTRANS"
   ```
   If it prints SQL, Ollama is ready.

Verify the server is reachable (should return JSON listing your models):
```
curl http://localhost:11434/api/tags
```

---

## First time setup

### Step 1 — Fill in your .env file

Copy the template:
```
copy backend\.env.example backend\.env
```

Open `backend\.env`. The LLM section already defaults to Ollama — leave it as-is:
```
LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen2.5-coder:3b
OLLAMA_BASE_URL=http://localhost:11434
```

Then fill in your database values:
```
DB_SERVER=10.72.128.138
DB_DATABASE=TESTFNODB
DB_USER=your-sql-login
DB_PASSWORD=your-password
```

No API key is needed. (To use a larger local model, see "Using a bigger model"
below.)

### Step 2 — Double-click start.bat

`start.bat` in the `erpforge/` folder handles the rest automatically:

- Creates the Python virtual environment (first time only, ~30 sec)
- Installs Python packages — `pip install -r requirements.txt` (first time only)
- Installs frontend packages — `npm install` (first time only)
- Checks your database details are filled in — exits with instructions if not
- Starts the backend on port 8000
- Starts the frontend on port 5173

Open **http://localhost:5173** in your browser.

> First run also downloads the retrieval models the first time enrichment runs:
> `BAAI/bge-small-en-v1.5` (~130 MB) and `BAAI/bge-reranker-base` (~1.1 GB).
> They are cached on disk afterwards. If this is too heavy for your machine, set
> `RETRIEVAL_USE_DENSE=false` and `RETRIEVAL_USE_RERANKER=false` in `.env` to run
> lightweight BM25-only retrieval.

---

## Every time after the first

1. Make sure Ollama is running (desktop app open, or `ollama serve`)
2. Double-click `start.bat`
3. Open http://localhost:5173

Dependencies are cached — subsequent runs skip the install steps and start in
~5 seconds.

---

## Checking it works

In the browser at http://localhost:5173:

- Top-right shows a **green pulsing dot** + "D365 Finance & Operations — connected"
- The model indicator shows your Ollama model (e.g. **qwen2.5-coder:3b**)

If the dot is red: check ODBC Driver 18 is installed and your DB credentials are
correct in `.env`.

If generation fails immediately with a connection error to port 11434: Ollama
isn't running. Open the Ollama app (or run `ollama serve`) and try again.

---

## Using a bigger model (optional)

Everything is one line in `backend\.env` — no code change. On a machine with
more RAM, pull a larger Ollama model for better SQL quality, then set it:

```
OLLAMA_MODEL=qwen2.5-coder:7b     # 2x SLOWER than 3b on CPU — GPU recommended
OLLAMA_MODEL=qwen2.5-coder:32b    # best quality, but unusable without a GPU
```

Remember to pull it first, e.g. `ollama pull qwen2.5-coder:7b`.

---

## Optional — table prefix/suffix

If your D365 tables have environment prefixes like `ISW_VendTrans_Staging`
instead of plain `VendTrans`, add these to `backend\.env`:

```
TABLE_PREFIX=ISW
TABLE_SEPARATOR=_
TABLE_SUFFIX=Staging
```

Leave blank if your tables use plain D365 names.
You can also change these from the **Settings** page in the dashboard.

---

## Running a generation

1. Click **Generate** in the sidebar
2. Select AP, AR, or GL
3. Choose a predefined prompt or write your own
4. Click **Generate**
5. Watch the live log panel — shows what each agent is doing in real time
6. When status shows **success**, download artefacts from the Artefacts section

Expected time (MEASURED on 4 cores @ 2.1 GHz, no GPU, warm): one 10-column
enrichment batch takes ~4 minutes on 3b and one view generation ~17 minutes.
Warm the caches with a prior run to skip already-enriched columns entirely —
see README.md Section 6. Do not be alarmed by pauses
while the model runs on CPU. For a faster demo, use a machine with more RAM and a larger model, or run Ollama on a GPU box.

---

## Verify the new retrieval work — no database needed

From a terminal in `erpforge/`:

```
backend\.venv\Scripts\activate
python -m backend.evaluation.retrieval_eval --module AP --k 5
python -m backend.evaluation.scalability --sizes 50,200,500
```

The retrieval eval prints a keyword / bm25 / hybrid / rerank comparison and
reports which mode actually ran (`hybrid+rerank` if the bge models loaded,
otherwise `bm25`).

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `start.bat` says DB_SERVER not filled | Open `backend\.env`, fill in your SQL Server details |
| Generation fails: connection refused to :11434 | Ollama isn't running — open the Ollama app or run `ollama serve` |
| `model 'qwen2.5-coder:3b' not found` | Run `ollama pull qwen2.5-coder:3b` |
| Generation very slow / machine freezes | Use `qwen2.5-coder:1.5b`; close other apps; or run on a machine with more RAM |
| `langchain-ollama is not installed` | Delete `backend\.venv`, run `start.bat` again (reinstalls deps) |
| Retrieval model download too heavy | Set `RETRIEVAL_USE_DENSE=false` and `RETRIEVAL_USE_RERANKER=false` in `.env` |
| `start.bat` closes immediately | Right-click → Run as administrator |
| Green dot not showing | ODBC Driver 18 not installed, or wrong DB credentials |

| `ModuleNotFoundError` | Delete `backend\.venv` folder, run `start.bat` again |
| Blank white page | Press F12 → Console tab → share the red error |
| Port 8000 already in use | Close whatever is using port 8000 and try again |

---

## Screenshots for the report

After a successful AP run:

- **Figure 3** — Sidebar → ERD → screenshot the table graph with FK arrows
- **Figure 4** — Runs → AP run → Artefacts → Preview "Replication View SQL" → screenshot
- **Figure 5** — Sidebar → Registry → select AP run → screenshot the mapping table
- **Figure 6** — Runs → AP run → screenshot the four stat cards at the top

---

## A/B benchmark

Open a terminal in `erpforge/`, then:

```
backend\.venv\Scripts\activate
python -m backend.evaluation.run_benchmark --module AP --join-correctness-a 44 --join-correctness-b 73 --join-correctness-full 100
```
