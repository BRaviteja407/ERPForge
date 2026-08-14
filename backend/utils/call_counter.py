"""
Per-run counters for LLM and web-search calls.

The enrichment stage can run for many minutes with no visible output. Without a
progress signal the UI is indistinguishable from a hung process, which is exactly
the failure mode observed in the recorded runs. These counters are incremented at
each outbound call site and pushed straight into the run store so the frontend can
show live "LLM calls / search calls" figures.

Counters are keyed by run_id so concurrent runs never share state.
"""

from __future__ import annotations

import threading
from typing import Dict

_lock = threading.Lock()
_counts: Dict[str, Dict[str, int]] = {}


def _blank() -> Dict[str, int]:
    return {"llm_calls": 0, "search_calls": 0}


def reset(run_id: str) -> None:
    """Start a fresh count for a run. Safe to call more than once."""
    if not run_id:
        return
    with _lock:
        _counts[run_id] = _blank()
    _push(run_id)


def _push(run_id: str) -> None:
    """Mirror the current counts into the run store for the UI to poll."""
    try:
        from ..storage import run_store

        with _lock:
            snapshot = dict(_counts.get(run_id) or {})
        if snapshot:
            run_store.update(run_id, **snapshot)
    except Exception:  # noqa: BLE001
        # Counters are diagnostics — never let them break a pipeline run.
        pass


def _incr(run_id: str, key: str, n: int) -> None:
    if not run_id or n <= 0:
        return
    with _lock:
        bucket = _counts.setdefault(run_id, _blank())
        bucket[key] = bucket.get(key, 0) + n
    _push(run_id)


def incr_llm(run_id: str, n: int = 1) -> None:
    """Record ``n`` completed LLM calls for this run."""
    _incr(run_id, "llm_calls", n)


def incr_search(run_id: str, n: int = 1) -> None:
    """Record ``n`` completed web-search calls for this run."""
    _incr(run_id, "search_calls", n)


def get(run_id: str) -> Dict[str, int]:
    """Return the current counts for a run (zeros if unknown)."""
    with _lock:
        return dict(_counts.get(run_id) or _blank())


def discard(run_id: str) -> None:
    """Drop a finished run's counters so the dict does not grow without bound."""
    with _lock:
        _counts.pop(run_id, None)
