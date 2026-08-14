"""
ERPForge FastAPI application.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .config import settings
from .db import connection_status, get_connection
from .modules.coordinator import Coordinator
from .storage import run_store
from .utils.logger import configure_logging, get_logger


configure_logging()
log = get_logger("api")


app = FastAPI(
    title="ERPForge",
    description=(
        "RAG-augmented automated database object generation for legacy ERP financial "
        "data extraction targeting SAP Central Finance."
    ),
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Open the shared connection as soon as the server starts
# so the first health-check and the first generate call are instant
@app.on_event("startup")
def _startup():
    from .utils.logger import register_sse_queue_getter
    register_sse_queue_getter(get_run_log_queue)
    try:
        get_connection()
        log.info("Startup DB connection OK.")
    except Exception as exc:
        log.warning("Startup DB connection failed (will retry on first request): %s", exc)

    # Fast Ollama probe at startup so a missing model is visible immediately
    # rather than ~90 seconds into the first pipeline run.
    try:
        from .modules.llm_provider import check_ollama_health

        health = check_ollama_health()
        if health.ok:
            log.info("Startup Ollama check OK: %s", health.detail)
        else:
            log.warning("Startup Ollama check FAILED: %s", health.detail)
    except Exception as exc:  # noqa: BLE001
        log.warning("Startup Ollama check could not run: %s", exc)


# ── Pydantic models ───────────────────────────────────────────────────────────
class GenerateRequest(BaseModel):
    module: str = Field(..., description="AP, AR, or GL")
    refresh_schema: bool = Field(False)
    requirement: str = Field("")


class GenerateResponse(BaseModel):
    run_id: str
    status: str
    module: str
    started_at: str


# ── Background runner ─────────────────────────────────────────────────────────
def _execute_pipeline(run_id: str, module: str, refresh_schema: bool, requirement: str = "") -> None:
    run_store.update(run_id, status="running")
    log.info("Background task starting: run_id=%s module=%s", run_id, module)

    # Pass the shared connection into the coordinator — no new connect() call
    q = get_run_log_queue(run_id)
    def log_to_queue(msg: str):
        try: q.put_nowait(msg)
        except Exception: pass

    coord = Coordinator(db_connection=get_connection(), log_callback=log_to_queue)
    result = coord.run(module=module, refresh_schema=refresh_schema, requirement=requirement, run_id=run_id)
    try: q.put_nowait("__DONE__")
    except Exception: pass

    run_store.update(
        run_id,
        status=result.status,
        finished_at=result.finished_at,
        duration_seconds=result.duration_seconds,
        object_name=result.object_name,
        procedure_name=result.procedure_name,
        artefact_paths=result.artefact_paths,
        error=result.error,
        validation_summary={
            "passed": result.validation.get("passed") if result.validation else None,
            "coverage_percent": result.validation.get("coverage_percent") if result.validation else None,
            "missing_columns": result.validation.get("missing_columns", []) if result.validation else [],
            "findings_count": len(result.validation.get("findings", [])) if result.validation else 0,
        } if result.validation else None,
        registry_summary=result.registry_report,
        steps_completed=result.steps_completed,
    )
    log.info("Background task complete: run_id=%s status=%s", run_id, result.status)


# ── Endpoints ─────────────────────────────────────────────────────────────────
@app.get("/api/healthz")
def healthz():
    """
    Combined health probe for the UI status indicators.

    Both checks are fast and non-raising: the database check reuses the shared
    connection, and the LLM check hits Ollama's /api/tags with a short timeout to
    confirm the server is up AND the configured model is actually pulled.
    """
    from .modules.llm_provider import check_ollama_health

    db_ok, db_detail = connection_status()
    llm = check_ollama_health()
    return {
        "status": "ok",
        "time": datetime.now(timezone.utc).isoformat(),
        "db_connected": db_ok,
        "db_detail": db_detail,
        "llm_model": llm.model,
        "llm_connected": llm.ok,
        "llm_detail": llm.detail,
        "llm_base_url": llm.base_url,
    }


@app.post("/api/generate", response_model=GenerateResponse)
def generate(req: GenerateRequest, background_tasks: BackgroundTasks):
    module = req.module.upper()
    if module not in ("AP", "AR", "GL"):
        raise HTTPException(status_code=400, detail=f"Unknown module: {req.module}. Valid: AP, AR, GL.")
    rec = run_store.create(module=module)
    background_tasks.add_task(_execute_pipeline, rec.run_id, module, req.refresh_schema, req.requirement)
    return GenerateResponse(run_id=rec.run_id, status=rec.status, module=rec.module, started_at=rec.started_at)


@app.get("/api/runs")
def list_runs(module: Optional[str] = None, limit: int = 50):
    runs = run_store.list_by_module(module, limit=limit) if module else run_store.list_all(limit=limit)
    return [r.__dict__ for r in runs]


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    rec = run_store.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    return rec.__dict__


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    rec = run_store.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    if rec.status not in ("pending", "running"):
        raise HTTPException(status_code=400, detail=f"Run is already {rec.status}.")
    run_store.update(run_id, status="cancelled", error="Cancelled by user.")
    return {"run_id": run_id, "status": "cancelled"}


@app.get("/api/runs/{run_id}/files")
def list_run_files(run_id: str):
    rec = run_store.get(run_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Run not found.")
    files = []
    for label, path in rec.artefact_paths.items():
        p = Path(path)
        if p.exists():
            try:
                rel = str(p.relative_to(settings.output_path))
            except ValueError:
                rel = str(p)
            files.append({
                "label": label,
                "path": rel,
                "filename": p.name,
                "size_bytes": p.stat().st_size,
                "extension": p.suffix.lstrip("."),
            })
    return files


@app.get("/api/files/{relative_path:path}")
def get_file(relative_path: str):
    base = settings.output_path
    target = (base / relative_path).resolve()
    if not str(target).startswith(str(base)):
        raise HTTPException(status_code=400, detail="Invalid path.")
    if not target.exists():
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(target)


@app.get("/api/schema/{module}")
def get_schema(module: str):
    from .modules.schema_ingester import SchemaIngester
    cached = SchemaIngester(shared_connection=get_connection()).load_cache(module.upper())
    if cached is None:
        raise HTTPException(status_code=404, detail="Schema not cached. Run a generation first.")
    return cached


@app.get("/api/erd")
def get_full_erd(refresh: bool = False):
    cache_path = settings.output_path / "erd_all.json"
    if not refresh and cache_path.exists():
        return JSONResponse(content=json.loads(cache_path.read_text(encoding="utf-8")))

    from .modules.schema_graph import SchemaGraph
    from .modules.schema_ingester import SchemaIngester
    from .utils.fuzzy_matcher import filter_d365_tables, strip_env_affixes
    from .data import D365_RELATIONSHIPS

    # Verify DB is connected before trying to scan
    db_ok, db_detail = connection_status()
    if not db_ok:
        raise HTTPException(status_code=503,
            detail=f"Database not connected: {db_detail}. Check your .env credentials.")

    ingester = SchemaIngester(shared_connection=get_connection())
    schema = ingester.ingest_all(refresh=refresh)

    # Filter to D365 application tables only (strip system tables)
    all_table_names = list(schema.get("tables", {}).keys())
    d365_tables = filter_d365_tables(all_table_names)
    filtered_schema = {
        "erp": schema.get("erp"),
        "table_count": len(d365_tables),
        "tables": {t: schema["tables"][t] for t in d365_tables if t in schema["tables"]},
    }

    graph = SchemaGraph(filtered_schema)
    erd = graph.to_erd_json()

    # Build authoritative FK edges from D365_RELATIONSHIPS
    # Match canonical names against actual table names using fuzzy strip
    actual_names = list(filtered_schema["tables"].keys())
    # Build canonical→actual mapping
    canonical_map = {}
    for actual in actual_names:
        canonical = strip_env_affixes(actual).upper()
        canonical_map[canonical] = actual

    auth_edges = []
    existing = set()
    for parent, parent_col, child, child_col, desc in D365_RELATIONSHIPS:
        parent_actual = canonical_map.get(parent.upper())
        child_actual = canonical_map.get(child.upper())
        if parent_actual and child_actual:
            key = f"{parent_actual}|{child_actual}|{parent_col}|{child_col}"
            if key not in existing:
                existing.add(key)
                auth_edges.append({
                    "source": parent_actual,
                    "target": child_actual,
                    "source_column": parent_col,
                    "target_column": child_col,
                    "description": desc,
                    "source_type": "d365_erd_documentation",
                })

    erd["edges"] = auth_edges
    log.info("Full-DB ERD built: %d D365 tables, %d documented FK edges.",
             len(erd["nodes"]), len(auth_edges))

    cache_path.write_text(json.dumps(erd, indent=2), encoding="utf-8")
    return JSONResponse(content=erd)


@app.get("/api/erd/{module}")
def get_erd(module: str):
    path = settings.output_path / f"erd_{module.lower()}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail="ERD not built. Run a generation first.")
    return JSONResponse(content=json.loads(path.read_text(encoding="utf-8")))



@app.get("/api/prompts")
def get_prompts():
    """
    Canonical predefined requirement text and contractual object names per module.

    Held backend-side so the exact-naming contract cannot drift with the frontend.
    The UI uses this to prefill the requirement box on the Generate page.
    """
    from .prompts.templates import (
        DEFAULT_DATE_COLUMN,
        PREDEFINED_REQUIREMENTS,
        SOURCE_STAGING_TABLE,
        derive_procedure_name,
        resolve_document_id_column,
        resolve_view_name,
    )

    modules = []
    for m in ("AP", "AR", "GL"):
        requirement = PREDEFINED_REQUIREMENTS[m]
        # Names are parsed back out of the template text — the same resolution
        # path a custom user prompt takes.
        view_name = resolve_view_name(requirement, module=m)
        modules.append({
            "module": m,
            "view_name": view_name,
            "procedure_name": derive_procedure_name(view_name),
            "document_id_column": resolve_document_id_column(requirement),
            "requirement": requirement,
        })

    return {
        "staging_table": SOURCE_STAGING_TABLE,
        "date_column": DEFAULT_DATE_COLUMN,
        "modules": modules,
    }


@app.get("/api/settings")
def get_settings_endpoint():
    return {
        "llm_provider": settings.llm_provider,
        "llm_model": settings.ollama_model,
        "table_prefix": settings.table_prefix,
        "table_suffix": settings.table_suffix,
        "table_separator": settings.table_separator,
    }


@app.post("/api/settings")
def save_settings_endpoint(body: dict):
    """
    Write updated settings back to .env file so they persist across restarts.
    The backend must be restarted for changes to take effect.
    """
    env_path = Path(__file__).parent / ".env"
    env_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []

    def set_env(lines, key, value):
        for i, line in enumerate(lines):
            if line.startswith(f"{key}="):
                lines[i] = f"{key}={value}"
                return
        lines.append(f"{key}={value}")

    mapping = {
        "llm_model": "OLLAMA_MODEL",
        "table_prefix": "TABLE_PREFIX",
        "table_suffix": "TABLE_SUFFIX",
        "table_separator": "TABLE_SEPARATOR",
    }
    for field, env_key in mapping.items():
        if field in body:
            set_env(env_lines, env_key, body[field])

    env_path.write_text("\n".join(env_lines) + "\n", encoding="utf-8")
    return {"status": "saved", "note": "Restart backend to apply changes."}



from fastapi.responses import StreamingResponse
import queue as _queue

# Per-run log queues for SSE streaming
_run_log_queues: dict = {}

def get_run_log_queue(run_id: str) -> _queue.Queue:
    if run_id not in _run_log_queues:
        _run_log_queues[run_id] = _queue.Queue(maxsize=500)
    return _run_log_queues[run_id]


@app.get("/api/runs/{run_id}/logs")
def stream_run_logs(run_id: str):
    """Server-Sent Events stream of live log messages for a run."""
    import time

    def generate():
        q = get_run_log_queue(run_id)
        yield f"data: Connected to log stream for run {run_id}\n\n"
        timeout_count = 0
        while True:
            try:
                msg = q.get(timeout=1.0)
                if msg == "__DONE__":
                    yield "data: [Pipeline complete]\n\n"
                    break
                yield f"data: {msg}\n\n"
                timeout_count = 0
            except _queue.Empty:
                timeout_count += 1
                yield "data: \n\n"  # keepalive
                if timeout_count > 300:  # 5 minute timeout
                    break

    return StreamingResponse(generate(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@app.get("/api/runs/{run_id}/logfile")
def get_run_logfile(run_id: str):
    """Return the saved log file for a completed run as plain text lines."""
    log_path = settings.logs_path / f"run_{run_id}.log"
    if not log_path.exists():
        return JSONResponse(content={"lines": [], "note": "Log file not yet written."})
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
        lines = [l for l in text.splitlines() if l.strip()]
        return JSONResponse(content={"lines": lines})
    except Exception as exc:
        return JSONResponse(content={"lines": [], "error": str(exc)})

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host=settings.host, port=settings.port,
                log_level=settings.log_level.lower(), reload=False)