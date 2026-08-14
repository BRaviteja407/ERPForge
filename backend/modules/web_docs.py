"""
Microsoft-published D365 F&O table documentation retrieval.

The enricher previously relied entirely on the local model's parametric knowledge
of D365 table semantics plus the hand-maintained SLT registry. That is the weakest
link in the mapping chain: a 3B model has essentially no reliable recall of what
``VendTrans.AMOUNTMST`` means. This module grounds enrichment in the real published
schema instead.

Source selection (this was determined empirically, see SPEC.md Section 8 Module 3):

  * **Primary — the Common Data Model (CDM) schema repository.** Microsoft publishes
    the authoritative D365 F&O table definitions as ``*.cdm.json`` under
    ``microsoft/CDM``. One un-truncated request to the ``Tables`` subtree indexes
    ~29k tables; each table's schema then yields its canonical entity name, its
    business category path (e.g. ``Finance > AccountsPayable > Transaction``) and its
    full documented column inventory. This is deterministic and not rate-limited.
  * **Citation — learn.microsoft.com.** The CDM path maps 1:1 onto the public Learn
    URL, so every retrieved table carries a real documentation link.
  * **Fallback — DuckDuckGo.** Retained for tables absent from CDM. Note that the
    pinned ``duckduckgo-search`` release is aggressively rate-limited in practice and
    usually returns nothing; it is a genuine fallback, not the main path.

Design constraints that matter:

  * **One lookup per distinct table, never per column.** A 900-column run performs
    ~25 table lookups, not 900.
  * **Cached on disk.** Results are written to ``schema_cache/webdocs/`` and reused
    across runs, so a repeat run issues zero network calls. Transient failures are
    deliberately NOT cached, so a rate-limit or offline blip does not poison the
    cache permanently.
  * **Never fatal.** Grounding is best-effort context. Any failure degrades to "no
    documentation" and the pipeline continues.

Table names are canonicalised (environment prefixes/suffixes stripped) before lookup
and caching, so ``ISWVendTransStaging`` and ``VendTrans`` share one entry.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from ..config import settings
from ..utils.logger import get_logger

log = get_logger("web_docs")


_GITHUB_TREE_URL = (
    "https://api.github.com/repos/microsoft/CDM/git/trees/"
    "master:schemaDocuments/core/operationsCommon/Tables?recursive=1"
)
_CDM_RAW_BASE = (
    "https://raw.githubusercontent.com/microsoft/CDM/master/"
    "schemaDocuments/core/operationsCommon/Tables/"
)
_LEARN_BASE = (
    "https://learn.microsoft.com/en-us/common-data-model/schema/core/"
    "operationscommon/tables/"
)

_SUFFIX = ".cdm.json"
_MAX_CACHED_CHARS = 4000
_MAX_ATTRS_LISTED = 90
# Polite delay between DuckDuckGo fallback searches.
_SEARCH_DELAY_SECONDS = 1.5


@dataclass
class TableDoc:
    """Documentation retrieved for a single source table."""

    table: str
    found: bool = False
    title: str = ""
    url: str = ""
    text: str = ""
    category: str = ""
    columns: List[str] = field(default_factory=list)
    fetched_at: str = ""
    source: str = ""
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "TableDoc":
        return cls(
            table=data.get("table", ""),
            found=bool(data.get("found", False)),
            title=data.get("title", ""),
            url=data.get("url", ""),
            text=data.get("text", ""),
            category=data.get("category", ""),
            columns=list(data.get("columns", []) or []),
            fetched_at=data.get("fetched_at", ""),
            source=data.get("source", ""),
            notes=list(data.get("notes", []) or []),
        )

    def context_block(self, max_chars: int = 700) -> str:
        """Render a compact prompt fragment for this table."""
        if not self.found:
            return ""
        parts = [f"{self.table} — Microsoft documented entity '{self.title or self.table}'"]
        if self.category:
            parts.append(f"  business area: {self.category}")
        if self.url:
            parts.append(f"  source: {self.url}")
        if self.text:
            body = self.text.strip()
            if len(body) > max_chars:
                body = body[:max_chars].rsplit(" ", 1)[0] + " ..."
            parts.append(f"  {body}")
        if self.columns:
            shown = self.columns[:_MAX_ATTRS_LISTED]
            more = "" if len(self.columns) <= _MAX_ATTRS_LISTED else \
                f" (+{len(self.columns) - _MAX_ATTRS_LISTED} more)"
            parts.append(f"  documented columns: {', '.join(shown)}{more}")
        return "\n".join(parts)


def _canonical(table_name: str) -> str:
    """Strip environment affixes so staging variants share one cache entry."""
    try:
        from ..utils.fuzzy_matcher import strip_env_affixes

        return strip_env_affixes(table_name).upper()
    except Exception:  # noqa: BLE001
        return table_name.upper()


def _safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", name)[:120]


def _learn_url_for(cdm_path: str) -> str:
    """Map a CDM repo path onto its public learn.microsoft.com URL."""
    stem = cdm_path[: -len(_SUFFIX)] if cdm_path.endswith(_SUFFIX) else cdm_path
    return _LEARN_BASE + stem.lower()


def _category_for(cdm_path: str) -> str:
    """Turn ``Finance/AccountsPayable/Transaction/VendTrans.cdm.json`` into a label."""
    segments = cdm_path.split("/")[:-1]
    return " > ".join(segments) if segments else ""


class WebDocProvider:
    """
    Cache-first provider of per-table D365 documentation.

    Thread-safe and idempotent: repeated requests for the same table resolve to a
    single network lookup, and results persist across runs.
    """

    def __init__(self, cache_dir: Optional[Path] = None) -> None:
        self._cache_dir = cache_dir or (settings.schema_cache_path / "webdocs")
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not create web-doc cache dir %s: %s", self._cache_dir, exc)
        self._memory: Dict[str, TableDoc] = {}
        self._lock = threading.RLock()
        self._index: Optional[Dict[str, str]] = None
        self._index_failed = False
        self._last_search_at = 0.0
        self.searches_performed = 0     # DuckDuckGo fallback queries only
        self.network_lookups = 0        # any outbound doc lookup (CDM or search)
        self.cache_hits = 0

    # ── CDM index ────────────────────────────────────────────────────────────
    @property
    def _index_path(self) -> Path:
        return self._cache_dir / "_cdm_index.json"

    def _get_index(self) -> Dict[str, str]:
        """
        Return the UPPERCASE table-name -> CDM path index, building it once.

        Cached to disk; an empty dict means the index is unavailable this run.
        """
        if self._index is not None:
            return self._index
        if self._index_failed:
            return {}

        # Disk cache first.
        try:
            if self._index_path.exists():
                data = json.loads(self._index_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("tables"):
                    self._index = data["tables"]
                    log.info("CDM index loaded from cache (%d tables).", len(self._index))
                    return self._index
        except Exception as exc:  # noqa: BLE001
            log.warning("Ignoring unreadable CDM index cache: %s", exc)

        try:
            import httpx
        except Exception as exc:  # noqa: BLE001
            log.warning("httpx unavailable (%s); CDM grounding disabled.", exc)
            self._index_failed = True
            return {}

        try:
            log.info("Building CDM table index from microsoft/CDM (one-time)...")
            with httpx.Client(timeout=60.0, follow_redirects=True) as client:
                resp = client.get(
                    _GITHUB_TREE_URL,
                    headers={
                        "User-Agent": "ERPForge/1.0 (dissertation research tool)",
                        "Accept": "application/vnd.github+json",
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not build CDM index (%s: %s); falling back to search.",
                        type(exc).__name__, exc)
            self._index_failed = True
            return {}

        if payload.get("truncated"):
            # Should not happen for this subtree, but report it rather than
            # silently serving a partial index.
            log.warning("CDM subtree response was truncated — index may be incomplete.")

        tables: Dict[str, str] = {}
        for entry in payload.get("tree", []) or []:
            path = entry.get("path", "")
            if entry.get("type") == "blob" and path.endswith(_SUFFIX):
                tables[path.rsplit("/", 1)[-1][: -len(_SUFFIX)].upper()] = path

        self._index = tables
        log.info("CDM index built: %d table schemas.", len(tables))
        try:
            self._index_path.write_text(
                json.dumps(
                    {"built_at": datetime.now(timezone.utc).isoformat(), "tables": tables},
                    indent=0,
                ),
                encoding="utf-8",
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not persist CDM index: %s", exc)
        return tables

    # ── cache I/O ────────────────────────────────────────────────────────────
    def _cache_path(self, canonical: str) -> Path:
        return self._cache_dir / f"{_safe_filename(canonical)}.json"

    def _load_cached(self, canonical: str) -> Optional[TableDoc]:
        if canonical in self._memory:
            return self._memory[canonical]
        path = self._cache_path(canonical)
        if not path.exists():
            return None
        try:
            doc = TableDoc.from_dict(json.loads(path.read_text(encoding="utf-8")))
            self._memory[canonical] = doc
            return doc
        except Exception as exc:  # noqa: BLE001
            log.warning("Ignoring unreadable web-doc cache %s: %s", path.name, exc)
            return None

    def _store(self, doc: TableDoc, *, persist: bool = True) -> None:
        """
        Record a result. ``persist=False`` keeps it for this process only —
        used for transient failures so a blip never poisons the on-disk cache.
        """
        self._memory[doc.table] = doc
        if not persist:
            return
        try:
            self._cache_path(doc.table).write_text(
                json.dumps(doc.to_dict(), indent=2), encoding="utf-8"
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not write web-doc cache for %s: %s", doc.table, exc)

    # ── CDM fetch ────────────────────────────────────────────────────────────
    def _from_cdm(self, canonical: str) -> Optional[TableDoc]:
        """Build a TableDoc from the CDM schema, or None if unavailable."""
        index = self._get_index()
        path = index.get(canonical)
        if not path:
            return None

        try:
            import httpx

            with httpx.Client(timeout=settings.web_search_timeout_seconds,
                              follow_redirects=True) as client:
                resp = client.get(
                    _CDM_RAW_BASE + path,
                    headers={"User-Agent": "ERPForge/1.0 (dissertation research tool)"},
                )
                resp.raise_for_status()
                schema = resp.json()
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not fetch CDM schema for %s (%s)", canonical, type(exc).__name__)
            return None

        self.network_lookups += 1
        entities = [
            d for d in (schema.get("definitions") or [])
            if isinstance(d, dict) and d.get("entityName")
        ]
        if not entities:
            return None
        entity = entities[0]

        columns = [
            a["name"] for a in (entity.get("hasAttributes") or [])
            if isinstance(a, dict) and a.get("name")
        ]
        description = (entity.get("description") or "").strip()
        category = _category_for(path)

        text = description or (
            f"D365 Finance & Operations table {entity.get('entityName')} "
            f"in the {category.replace(' > ', ' / ')} area, with "
            f"{len(columns)} documented columns."
        )

        return TableDoc(
            table=canonical,
            found=True,
            title=entity.get("entityName", canonical),
            url=_learn_url_for(path),
            text=text[:_MAX_CACHED_CHARS],
            category=category,
            columns=columns,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            source="common-data-model",
        )

    # ── DuckDuckGo fallback ──────────────────────────────────────────────────
    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_search_at
        if self._last_search_at and elapsed < _SEARCH_DELAY_SECONDS:
            time.sleep(_SEARCH_DELAY_SECONDS - elapsed)
        self._last_search_at = time.monotonic()

    def _from_search(self, canonical: str) -> Optional[TableDoc]:
        """Last-resort web search. Often rate-limited; returns None on failure."""
        try:
            from duckduckgo_search import DDGS  # type: ignore
        except Exception:  # noqa: BLE001
            return None

        query = (
            f"{canonical} table Dynamics 365 finance operations "
            f"site:learn.microsoft.com"
        )
        self._throttle()
        self.searches_performed += 1
        self.network_lookups += 1
        try:
            with DDGS() as ddgs:
                results = list(
                    ddgs.text(query, max_results=max(1, settings.web_search_max_results))
                ) or []
        except Exception as exc:  # noqa: BLE001
            log.warning("Fallback web search failed for %s (%s)", canonical, type(exc).__name__)
            return None

        if not results:
            return None

        top = results[0]
        return TableDoc(
            table=canonical,
            found=bool((top.get("body") or "").strip()),
            title=(top.get("title") or "").strip(),
            url=(top.get("href") or "").strip(),
            text=(top.get("body") or "").strip()[:_MAX_CACHED_CHARS],
            fetched_at=datetime.now(timezone.utc).isoformat(),
            source="duckduckgo",
            notes=["search snippet"],
        )

    # ── public API ───────────────────────────────────────────────────────────
    def get(self, table_name: str) -> TableDoc:
        """
        Return documentation for a table, using the disk cache when available.

        Never raises. A table with no usable documentation yields ``found=False``.
        Definitive misses are cached; transient failures are not.
        """
        canonical = _canonical(table_name)

        with self._lock:
            cached = self._load_cached(canonical)
            if cached is not None:
                self.cache_hits += 1
                return cached

            if not settings.web_search_enabled:
                doc = TableDoc(
                    table=canonical,
                    found=False,
                    fetched_at=datetime.now(timezone.utc).isoformat(),
                    notes=["grounding disabled (WEB_SEARCH_ENABLED=false)"],
                )
                self._store(doc, persist=False)
                return doc

            doc = self._from_cdm(canonical)
            if doc is not None:
                self._store(doc)
                return doc

            doc = self._from_search(canonical)
            if doc is not None:
                self._store(doc)
                return doc

            # No documentation found. Only treat this as definitive — and so
            # cache it — when the CDM index was actually available to consult.
            index_available = bool(self._index)
            doc = TableDoc(
                table=canonical,
                found=False,
                fetched_at=datetime.now(timezone.utc).isoformat(),
                notes=(
                    ["not present in CDM schema and no search result"]
                    if index_available
                    else ["lookup unavailable this run (transient) — not cached"]
                ),
            )
            self._store(doc, persist=index_available)
            return doc

    def context_for_tables(self, table_names, *, max_chars_per_table: int = 700) -> str:
        """
        Build a combined documentation block for a set of tables.

        Deduplicates by canonical name so each distinct table costs at most one
        lookup regardless of how many physical variants reference it.
        """
        seen: set = set()
        blocks: List[str] = []
        for name in table_names:
            canonical = _canonical(name)
            if canonical in seen:
                continue
            seen.add(canonical)
            block = self.get(name).context_block(max_chars=max_chars_per_table)
            if block:
                blocks.append(block)
        return "\n\n".join(blocks)

    def stats(self) -> Dict[str, int]:
        return {
            "network_lookups": self.network_lookups,
            "searches_performed": self.searches_performed,
            "cache_hits": self.cache_hits,
            "indexed_tables": len(self._index or {}),
        }
