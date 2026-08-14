"""
Storage layer.

In-process registry of pipeline runs. Holds metadata in memory and on disk so
the FastAPI endpoints can serve listing, status, and artefact-fetch requests.

Persistence is JSON files in ``output/runs/`` — each run gets its own folder,
and the index file ``output/runs/index.json`` lists everything that has been
recorded. We deliberately avoid pulling in SQLAlchemy here because the SPEC
treats runs as ephemeral artefacts and a relational store would be overkill.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Dict, List, Optional

from .config import settings
from .utils.logger import get_logger


log = get_logger("storage")


@dataclass
class RunRecord:
    run_id: str
    module: str
    status: str
    started_at: str
    finished_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    object_name: Optional[str] = None
    procedure_name: Optional[str] = None
    artefact_paths: Dict[str, str] = field(default_factory=dict)
    error: Optional[str] = None
    validation_summary: Optional[Dict] = None
    registry_summary: Optional[Dict] = None
    steps_completed: List[str] = field(default_factory=list)
    # Live progress signals for the UI. current_step is the stage running right
    # now; the two counters let the operator distinguish "working" from "hung"
    # during the long enrichment stage.
    current_step: Optional[str] = None
    llm_calls: int = 0
    search_calls: int = 0


class RunStore:
    """Thread-safe storage for pipeline run records."""

    def __init__(self) -> None:
        self._runs: Dict[str, RunRecord] = {}
        self._lock = Lock()
        self._runs_dir = settings.output_path / "runs"
        self._runs_dir.mkdir(parents=True, exist_ok=True)
        self._index_path = self._runs_dir / "index.json"
        self._load_index()

    def _load_index(self) -> None:
        if not self._index_path.exists():
            return
        try:
            data = json.loads(self._index_path.read_text(encoding="utf-8"))
            for entry in data.get("runs", []):
                rec = RunRecord(**entry)
                self._runs[rec.run_id] = rec
            log.info("Loaded %d existing run records from index.", len(self._runs))
        except Exception as exc:    # noqa: BLE001
            log.warning("Could not parse run index: %s", exc)

    def _persist_index(self) -> None:
        data = {"updated_at": datetime.now(timezone.utc).isoformat(),
                "runs": [asdict(r) for r in self._runs.values()]}
        self._index_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    def create(self, module: str) -> RunRecord:
        from uuid import uuid4
        run_id = uuid4().hex[:12]
        rec = RunRecord(
            run_id=run_id,
            module=module.upper(),
            status="pending",
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        with self._lock:
            self._runs[run_id] = rec
            self._persist_index()
        return rec

    def update(self, run_id: str, **fields) -> Optional[RunRecord]:
        with self._lock:
            rec = self._runs.get(run_id)
            if rec is None:
                return None
            for k, v in fields.items():
                setattr(rec, k, v)
            self._persist_index()
            return rec

    def get(self, run_id: str) -> Optional[RunRecord]:
        return self._runs.get(run_id)

    def list_all(self, *, limit: int = 50) -> List[RunRecord]:
        return sorted(self._runs.values(), key=lambda r: r.started_at, reverse=True)[:limit]

    def list_by_module(self, module: str, *, limit: int = 50) -> List[RunRecord]:
        module = module.upper()
        return [r for r in self.list_all(limit=limit * 5) if r.module == module][:limit]


# Module-level singleton.
run_store = RunStore()
