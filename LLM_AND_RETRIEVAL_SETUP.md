# ERPForge — LLM & Retrieval Setup (Ollama, no API key)

ERPForge runs on a **local, key-free LLM** served by Ollama. No API key, no
per-minute rate limit, no external calls — the model runs on your own machine.
This guide gets you running on a modest machine (≈4 GB RAM), then shows how to
scale up for the final demo.

---

## 1. Why Ollama

- **No API key.** Nothing to sign up for; a fresh clone runs without any secret.
- **Unlimited.** No request caps — it's your own machine.
- **Offline.** Works with no internet once the model is pulled.

The trade-off on ~4 GB RAM is model size: you run a small (3B) model, so expect
more prompt-tuning and the occasional retry versus a large cloud model. On a
bigger machine you simply pull a larger model — one line in `.env`, no code
change (see section 7).

---

## 2. Install Ollama (one time)

1. Download and install from https://ollama.com/download (Windows/macOS/Linux).
   The desktop app runs a background server automatically — you do **not** need
   to run `ollama serve` manually.
2. Pull the model. **Use 3B on CPU-only hardware** — the binding constraint is
   compute, not RAM (measured: 3b = 2.85 tok/s vs 7b = 1.42 tok/s on 4 cores):
   ```bash
   ollama pull qwen2.5-coder:3b
   ```
   Too slow on your machine? Drop to the 1.5B (still code-tuned):
   ```bash
   ollama pull qwen2.5-coder:1.5b
   ```
   Then set `OLLAMA_MODEL=qwen2.5-coder:1.5b` in `backend/.env`.

Quick sanity check that Ollama works on its own:
```bash
ollama run qwen2.5-coder:3b "Write a T-SQL SELECT that returns the top 5 rows of a table called VENDTRANS"
```

Confirm the server is reachable (returns JSON listing your models):
```bash
curl http://localhost:11434/api/tags
```

---

## 3. Configure ERPForge

Copy the example env. The LLM section already points at Ollama — leave it as-is:

```bash
cd backend
cp .env.example .env
```

You only *must* edit the database section to run the full pipeline against SQL
Server. The retrieval and LLM demos below need no database.

---

## 4. Install Python dependencies

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install --upgrade pip
pip install -r requirements.txt
```

Notes for a 4 GB machine:
- `sentence-transformers` + `faiss-cpu` power the dense retrieval and the
  `bge-reranker`. They pull in torch (CPU) and take a few minutes.
- If that install is too heavy, set both `RETRIEVAL_USE_DENSE=false` and
  `RETRIEVAL_USE_RERANKER=false` in `.env`. The pipeline then runs **BM25-only**
  retrieval — still real retrieval, just without the neural re-ranker.

The bge models download automatically on first use:
- `BAAI/bge-small-en-v1.5` — embeddings, ~130 MB
- `BAAI/bge-reranker-base` — cross-encoder re-ranker, ~1.1 GB

First run is slower (downloading); afterwards they're cached on disk.

---

## 5. Verify — no database needed

From the folder that contains `backend/` (i.e. the `erpforge/` root):

```bash
# Retrieval quality: keyword vs bm25 vs hybrid vs rerank (Recall@k, MRR, nDCG)
python -m backend.evaluation.retrieval_eval --module AP --k 5

# Scalability: build time, memory, query latency vs schema size
python -m backend.evaluation.scalability --sizes 50,200,500
```

The retrieval eval prints which mode actually ran. If you installed
sentence-transformers + faiss, you'll see `hybrid+rerank`; if not, `bm25`.

---

## 6. Run the full pipeline (needs SQL Server + Ollama running)

1. Make sure Ollama is running and the model is pulled.
2. Fill in the `DB_*` values in `backend/.env`.
3. Start the backend:
   ```bash
   uvicorn backend.main:app --reload --port 8000
   ```
4. Start the frontend (separate terminal):
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
   Open http://localhost:5173.

When enrichment/generation runs, the logs show
`LLM provider=ollama model=qwen2.5-coder:3b (no API key needed)`.

---

## 7. Scaling up for the final demo

On a machine with more RAM, get better precision with **zero code changes** —
just pull a bigger model and set it in `backend/.env`:

```
OLLAMA_MODEL=qwen2.5-coder:7b      # 2x SLOWER than 3b on CPU — GPU recommended
OLLAMA_MODEL=qwen2.5-coder:32b     # best local SQL quality, needs a GPU to be usable
```

(`ollama pull qwen2.5-coder:7b` first.)

---

## 8. Troubleshooting

| Symptom | Fix |
|---|---|
| `langchain-ollama is not installed` | `pip install langchain-ollama` |
| `Connection refused` to :11434 | Ollama isn't running — open the app or run `ollama serve` |
| `model 'qwen2.5-coder:3b' not found` | `ollama pull qwen2.5-coder:3b` |
| Generation very slow / machine freezes | Use `qwen2.5-coder:1.5b`; close other apps; or use a machine with more RAM |
| Dense retrieval install too heavy | Set `RETRIEVAL_USE_DENSE=false` and `RETRIEVAL_USE_RERANKER=false` |
