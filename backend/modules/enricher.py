"""
Module 3 — RAG Enricher (batched per-table mode).

Instead of one LLM call per column (which exhausts a hosted free-tier
20 req/min quota for a 700-column table), we send ONE call per table with
all columns listed together. This reduces 706 calls → 5 calls for a typical
AP run — well under any rate limit.

Source priority (SPEC Section 8 Module 3):
  1. JSON schema cache        — column name + data type from the live DB
  2. data/slt_targets.py      — authoritative SLT/SAP field reference
  3. Consultant documents     — uploaded PDFs, DOCX, XLSX, etc.
  4. DuckDuckGo web search    — DISABLED by default (rate-limited to 20/min,
                                 adds minimal value for standard D365 columns)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from langchain_core.output_parsers import JsonOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from ..config import settings
from ..data import SLT_TARGETS
from ..utils import call_counter
from ..utils.llm_retry import llm_call_with_retry
from ..utils.logger import get_logger
from .doc_ingester import DocIngester

# NOTE: retrieval deps are declared in requirements.txt (rank-bm25 required;
# sentence-transformers + faiss-cpu optional for dense + rerank).
# Retrieval subsystem (hybrid BM25 + dense + cross-encoder rerank). Optional —
# if the package or its deps are unavailable, enrichment silently falls back to
# the legacy keyword _slt_context() path below.
try:
    from .retrieval.enrichment_bridge import get_retrieval_context
    from .retrieval.capabilities import retrieval_capabilities
    _RETRIEVAL_IMPORTABLE = True
except Exception:  # noqa: BLE001
    _RETRIEVAL_IMPORTABLE = False


# Columns that are D365 system/infrastructure fields — never mapped to SLT
# Skipping these reduces prompt size by ~40% without losing any mapping quality
_SYSTEM_COLUMNS = {
    'RECID', 'RECVERSION', 'PARTITION', 'DATAAREAID_COPY',
    'DEFINITIONGROUP', 'EXECUTIONID', 'ISSELECTED', 'TRANSFERSTATUS',
    'INSTANCERELATIONTYPE', 'SYNCSTARTDATETIME', 'ROWVERSION',
    'MODIFIEDDATETIME', 'MODIFIEDBY', 'CREATEDDATETIME', 'CREATEDBY',
    'DEL_MODIFIEDTIME', 'DEL_CREATEDTIME',
}

# For these large support tables, only enrich key financial columns
# not every localization field (JP, MX, RU, SA, etc.)
_TABLE_MAX_COLS = {
    'COMPANYINFO': 15,           # We only use DATAAREAID, NAME, CURRENCYCODE etc.
    'DIMENSIONATTRIBUTEVALUECOMBINATION': 10,
    'DIMENSIONATTRIBUTE': 10,
    'DIMENSIONATTRIBUTEVALUESET': 10,
    'MAINACCOUNT': 20,
    'LEDGER': 15,
    'FISCALCALENDAR': 10,
    'FISCALCALENDARPERIOD': 10,
    'LEDGERPERIOD': 10,
}


log = get_logger("enricher")


# ── Pydantic schema ───────────────────────────────────────────────────────────
class FieldMapping(BaseModel):
    d365_column: str = Field(..., description="The D365 column name being mapped.")
    slt_field: Optional[str] = Field(None, description="SLT staging field, e.g. /1LT/CF_E_HEADER.COMP_CODE")
    sap_target: Optional[str] = Field(None, description="SAP target table.field, e.g. BKPF.BUKRS")
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    rationale: str = Field("")


class EnrichedColumn(BaseModel):
    source_table: str
    source_column: str
    data_type: str = ""
    business_meaning: str = ""
    mapping: Optional[FieldMapping] = None
    related_context: List[str] = Field(default_factory=list)
    sources_used: List[str] = Field(default_factory=list)


@dataclass
class EnrichmentResult:
    module: str
    columns: List[EnrichedColumn]


# ── SLT context helper ────────────────────────────────────────────────────────
def _slt_context(col_name: str, module: str) -> str:
    kw = col_name.upper()
    hits = []
    for tbl, fields in SLT_TARGETS.items():
        for f in fields:
            if kw in f.slt_field.upper() or kw in f.sap_target_field.upper():
                hits.append(
                    f"  {tbl}.{f.slt_field} → {f.sap_target_table}.{f.sap_target_field}"
                    f" ({f.slt_description})"
                )
    return "\n".join(hits[:5]) if hits else "(no direct keyword match)"


def _consultant_context(doc_ingester: DocIngester, table: str, col: str) -> str:
    try:
        passages = doc_ingester.ingest_all()
        if not passages:
            return "(none)"
        # Simple keyword filter — find passages mentioning the table or col
        kw = table.upper()
        relevant = [p for p in passages if kw in p.text.upper()][:2]
        if not relevant:
            relevant = passages[:2]
        return "\n".join(p.text[:200] for p in relevant)
    except Exception:
        return "(none)"


# ── Batch enricher ────────────────────────────────────────────────────────────
class Enricher:
    """
    Enriches all columns of a table in a single LLM call.
    One LLM call per table, not one per column — stays within free tier limits.
    """

    def __init__(self, doc_ingester: Optional[DocIngester] = None):
        self.doc_ingester = doc_ingester or DocIngester()
        self._llm = None
        self._chain = None

    def _get_llm(self):
        if self._llm is None:
            from .llm_provider import get_llm
            self._llm = get_llm()
        return self._llm

    def _get_chain(self):
        if self._chain is None:
            llm = self._get_llm()
            parser = JsonOutputParser()
            prompt = ChatPromptTemplate.from_messages([
                ("system",
                 "You are an expert in Microsoft Dynamics 365 Finance & Operations (D365 F&O) "
                 "schema semantics and SAP Central Finance SLT field mappings.\n\n"
                 "You will receive a list of columns from a D365 table. "
                 "Return a JSON ARRAY — one object per column — with this structure:\n"
                 "[\n"
                 "  {\n"
                 "    \"source_column\": \"<column name>\",\n"
                 "    \"business_meaning\": \"<plain English description>\",\n"
                 "    \"slt_field\": \"<e.g. /1LT/CF_E_HEADER.COMP_CODE or null>\",\n"
                 "    \"sap_target\": \"<e.g. BKPF.BUKRS or null>\",\n"
                 "    \"confidence\": <0.0-1.0>,\n"
                 "    \"rationale\": \"<one sentence>\"\n"
                 "  }\n"
                 "]\n\n"
                 "Rules:\n"
                 "- Output ONLY the JSON array. No markdown, no prose, no code fences.\n"
                 "- Include ALL columns provided, in the same order.\n"
                 "- If a column has no clear SLT/SAP mapping, set slt_field and sap_target to null.\n"
                 "- Confidence 1.0 = authoritative SLT registry match, 0.0 = no idea."),
                ("human",
                 "Module: {module}\n"
                 "Table: {table_name}\n\n"
                 "Columns to enrich (name | sql_type):\n{column_list}\n\n"
                 "Authoritative SLT targets for this module (reference):\n{slt_summary}\n\n"
                 "Consultant context:\n{consultant_ctx}\n\n"
                 "Return the JSON array now."),
            ])
            self._chain = prompt | llm | parser
        return self._chain

    def enrich_table(self, table_name: str, columns: list, module: str) -> List[EnrichedColumn]:
        """Enrich all columns of one table in a single LLM call, with 429 retry."""
        if not columns:
            return []

        col_lines = []
        col_meta = {}
        for c in columns:
            name = c["name"] if isinstance(c, dict) else c
            dtype = (c.get("data_type", "") or c.get("type", "")) if isinstance(c, dict) else ""
            col_lines.append(f"  {name} | {dtype or 'UNKNOWN'}")
            col_meta[name] = dtype

        key_cols = [c["name"] if isinstance(c, dict) else c for c in columns[:20]]
        slt_hits = []
        for col in key_cols:
            ctx = _slt_context(col, module)
            if "no direct" not in ctx:
                slt_hits.append(f"{col}: {ctx}")

        slt_summary = "\n".join(slt_hits[:15]) if slt_hits else "(none found)"
        consultant_ctx = _consultant_context(self.doc_ingester, table_name, "financial data")

        sources = ["schema_cache", "slt_targets"]
        if consultant_ctx != "(none)":
            sources.append("consultant_docs")

        for attempt in range(3):
            try:
                chain = self._get_chain()
                raw = chain.invoke({
                    "module": module,
                    "table_name": table_name,
                    "column_list": "\n".join(col_lines),
                    "slt_summary": slt_summary,
                    "consultant_ctx": consultant_ctx,
                })

                raw_list = raw if isinstance(raw, list) else []
                raw_map = {r.get("source_column", ""): r for r in raw_list if isinstance(r, dict)}

                results = []
                for c in columns:
                    name = c["name"] if isinstance(c, dict) else c
                    dtype = col_meta.get(name, "")
                    r = raw_map.get(name, {})
                    mapping = None
                    if r.get("slt_field"):
                        mapping = FieldMapping(
                            d365_column=name,
                            slt_field=r.get("slt_field"),
                            sap_target=r.get("sap_target"),
                            confidence=float(r.get("confidence", 0.5)),
                            rationale=r.get("rationale", ""),
                        )
                    results.append(EnrichedColumn(
                        source_table=table_name,
                        source_column=name,
                        data_type=dtype,
                        business_meaning=r.get("business_meaning", f"{table_name}.{name}"),
                        mapping=mapping,
                        related_context=[slt_summary[:200]],
                        sources_used=sources,
                    ))
                log.info("Enriched table %s: %d columns in 1 LLM call.", table_name, len(results))
                return results

            except Exception as exc:
                err = str(exc)
                if ("429" in err or "quota" in err.lower()) and attempt < 2:
                    # Extract retry_delay from a rate-limit (429) error message
                    import re as _re
                    m = _re.search(r"seconds:\s*(\d+)", err)
                    wait = int(m.group(1)) + 5 if m else 65
                    log.warning(
                        "Rate limited on %s (attempt %d/3). Waiting %ds...",
                        table_name, attempt + 1, wait,
                    )
                    time.sleep(wait)
                    continue
                log.warning("Enrichment failed for %s (%s); keyword fallback.", table_name, exc)
                return self._keyword_fallback(table_name, columns, col_meta, module, sources)

        return self._keyword_fallback(table_name, columns, col_meta, module, sources)


    def _keyword_fallback(self, table_name, columns, col_meta, module, sources):
        """Pure keyword fallback — no LLM call, no quota used."""
        results = []
        for c in columns:
            name = c["name"] if isinstance(c, dict) else c
            dtype = col_meta.get(name, "")
            ctx = _slt_context(name, module)
            mapping = None
            if "no direct" not in ctx:
                parts = ctx.strip().split("→")
                if len(parts) == 2:
                    slt = parts[0].strip().split(".")[-1] if "." in parts[0] else parts[0].strip()
                    sap = parts[1].strip().split("(")[0].strip()
                    mapping = FieldMapping(
                        d365_column=name,
                        slt_field=slt,
                        sap_target=sap,
                        confidence=0.5,
                        rationale="Keyword match from SLT targets registry",
                    )
            results.append(EnrichedColumn(
                source_table=table_name,
                source_column=name,
                data_type=dtype,
                business_meaning=f"{table_name}.{name}",
                mapping=mapping,
                related_context=[ctx],
                sources_used=["slt_targets"],
            ))
        return results


    def _get_all_tables_chain(self):
        """Chain for batching all tables in one call — JSON items include source_table."""
        if hasattr(self, '_all_tables_chain') and self._all_tables_chain:
            return self._all_tables_chain
        from langchain_core.output_parsers import JsonOutputParser
        from langchain_core.prompts import ChatPromptTemplate
        llm = self._get_llm()
        parser = JsonOutputParser()
        prompt = ChatPromptTemplate.from_messages([
            ("system",
             "You are a D365 F&O and SAP Central Finance expert. "
             "You receive a combined list of columns from MULTIPLE tables, "
             "each row in format: TABLE | COLUMN | SQL_TYPE. "
             "Return a JSON ARRAY with one object per column:\n"
             "[\n"
             "  {{\n"
             "    \"source_table\": \"<table name>\",\n"
             "    \"source_column\": \"<column name>\",\n"
             "    \"business_meaning\": \"<plain English>\",\n"
             "    \"slt_field\": \"<e.g. /1LT/CF_E_HEADER.COMP_CODE or null>\",\n"
             "    \"sap_target\": \"<e.g. BKPF.BUKRS or null>\",\n"
             "    \"confidence\": 0.0\n"
             "  }}\n"
             "]\n\n"
             "Rules:\n"
             "- Output ONLY the JSON array. No markdown, no prose, no code fences.\n"
             "- Include ALL columns in the same order.\n"
             "- Focus SLT mappings on columns relevant to financial extraction.\n"
             "- System columns (RECID, PARTITION, DATAAREAID, RECVERSION) set slt_field to null."),
            ("human",
             "Module: {module}\nTables: {table_name}\n\n"
             "Columns (TABLE | COLUMN | TYPE):\n{column_list}\n\n"
             "=== OFFICIAL D365 F&O TABLE DOCUMENTATION (retrieved from "
             "learn.microsoft.com) ===\n"
             "Use this as the authoritative description of what each table and "
             "column means. Prefer it over your own recollection:\n{doc_context}\n\n"
             "SLT reference:\n{slt_summary}\n\n"
             "Consultant context:\n{consultant_ctx}\n\n"
             "Return the JSON array now."),
        ])
        self._all_tables_chain = prompt | llm | parser
        return self._all_tables_chain

    def enrich_module(self, schema: dict, module: str, run_log=None,
                      run_id: str = "") -> EnrichmentResult:
        """
        Enrich ALL tables in ONE single LLM call.
        AP: 14 tables → 1 call (was 14).
        Total per run: 1 enrichment + 1 view + 1 procedure = 3 LLM calls.
        """
        tables = schema.get("tables", {})
        if not tables:
            return EnrichmentResult(module=module, columns=[])

        # ── Table filtering ─────────────────────────────────────────────────
        # The ingester returns ALL tables in the database, including SQL Server
        # Change-Data-Capture artefacts (CDC_* tables, __$* columns) and other
        # system tables. Those are not business data and must not be enriched or
        # grounded. We keep only tables that match the configured naming
        # convention (e.g. prefix=ISW, suffix=Staging) and always drop CDC/system
        # tables. If no prefix/suffix is configured, we still drop CDC/system.
        from ..config import settings as _settings
        _prefix = (_settings.table_prefix or "").strip().upper()
        _suffix = (_settings.table_suffix or "").strip().upper()

        # Module-relevant table keywords: cap processing to the tables a given
        # financial module actually needs, instead of the whole database. This is
        # the single biggest workload cut on CPU-only hardware. Configurable via
        # MODULE_TABLE_KEYWORDS (comma-separated) to override per environment.
        import os as _os0
        _MODULE_KEYWORDS = {
            "AP": ["VEND", "INVOICE", "PAYM", "LEDGERJOURNAL", "TAXWITHHOLD", "COMPANYINFO", "LEDGER", "GENERALJOURNAL", "ACCOUNTINGDISTRIBUTION"],
            "AR": ["CUST", "INVOICE", "PAYM", "LEDGERJOURNAL", "COMPANYINFO", "LEDGER", "GENERALJOURNAL", "ACCOUNTINGDISTRIBUTION"],
            "GL": ["LEDGER", "GENERALJOURNAL", "MAINACCOUNT", "DIMENSION", "FISCAL", "COMPANYINFO", "ACCOUNTINGDISTRIBUTION", "TRIALBALANCE"],
        }
        _env_kw = (_os0.environ.get("MODULE_TABLE_KEYWORDS") or "").strip()
        if _env_kw:
            _mod_keywords = [k.strip().upper() for k in _env_kw.split(",") if k.strip()]
        else:
            _mod_keywords = _MODULE_KEYWORDS.get(module.upper(), [])

        def _matches_module(name: str) -> bool:
            if not _mod_keywords:
                return True  # no keyword list => don't restrict by module
            u = name.upper()
            return any(k in u for k in _mod_keywords)

        def _is_wanted_table(name: str) -> bool:
            u = name.upper()
            # Always exclude CDC and system schemas
            if u.startswith("CDC_") or u.startswith("CDC.") or "__$" in u:
                return False
            if u.startswith("SYS") or u.startswith("DBO.SYS") or u.startswith("MSCDC"):
                return False
            # If a convention is configured, require it
            if _prefix and not (u.startswith(_prefix) or ("." in u and u.split(".", 1)[1].startswith(_prefix))):
                return False
            if _suffix and not u.endswith(_suffix):
                return False
            # Cap to tables the module actually needs
            if not _matches_module(u):
                return False
            return True

        _all_count = len(tables)
        tables = {t: v for t, v in tables.items() if _is_wanted_table(t)}
        _fmsg = (f"RAG: table filter — kept {len(tables)}/{_all_count} tables "
                 f"(prefix='{_prefix or '-'}', suffix='{_suffix or '-'}', "
                 f"module={module} keywords={len(_mod_keywords)}, CDC/system excluded)")
        log.info(_fmsg)
        if run_log: run_log.info(_fmsg)
        if not tables:
            wmsg = ("RAG: no tables matched filters — relaxing module keyword filter "
                    "(keeping ISW/CDC rules).")
            log.warning(wmsg)
            if run_log: run_log.warning(wmsg)
            # Relax only the module-keyword constraint, keep prefix/suffix/CDC rules
            def _relaxed(name):
                u = name.upper()
                if u.startswith("CDC_") or "__$" in u or u.startswith("SYS"):
                    return False
                if _prefix and not u.startswith(_prefix):
                    return False
                if _suffix and not u.endswith(_suffix):
                    return False
                return True
            tables = {t: v for t, v in schema.get("tables", {}).items() if _relaxed(t)}

        total_cols = sum(len(t.get("columns", [])) for t in tables.values())
        msg = f"RAG: Enriching {len(tables)} tables ({total_cols} columns) via batched LLM calls"
        log.info(msg)
        if run_log: run_log.info(msg)

        # Combined column list: TABLE | COLUMN | TYPE
        # Skip system columns and cap large support tables to reduce prompt size
        combined_lines = []
        col_meta = {}
        skipped = 0
        for table_name, table in tables.items():
            tbl_upper = table_name.upper()
            # Strip env affixes to get canonical name for lookup
            from ..utils.fuzzy_matcher import strip_env_affixes
            canonical = strip_env_affixes(table_name).upper()
            max_cols = _TABLE_MAX_COLS.get(canonical, 9999)
            col_count = 0
            for c in table.get("columns", []):
                name = c["name"] if isinstance(c, dict) else c
                dtype = (c.get("data_type", "") or c.get("type", "")) if isinstance(c, dict) else ""
                # Skip pure system columns
                if name.upper() in _SYSTEM_COLUMNS:
                    skipped += 1
                    col_meta[f"{table_name}.{name}"] = dtype
                    continue
                # Cap large support tables
                if col_count >= max_cols:
                    skipped += 1
                    col_meta[f"{table_name}.{name}"] = dtype
                    continue
                combined_lines.append(f"  {table_name} | {name} | {dtype or 'UNKNOWN'}")
                col_meta[f"{table_name}.{name}"] = dtype
                col_count += 1
        if skipped:
            msg2 = (f"RAG: {skipped} system/support columns excluded — "
                    f"{len(combined_lines)} business columns are candidates for enrichment")
            log.info(msg2)
            if run_log: run_log.info(msg2)

        # SLT context for key columns
        # ── SLT context: prefer real retrieval (hybrid + rerank), else keyword ──
        # `self._retrieval_provenance` maps "TABLE.COLUMN" -> list of scored hits
        # so the generator/registry can later record WHY each mapping was chosen.
        self._retrieval_provenance = {}
        retrieval_ctx = None
        if _RETRIEVAL_IMPORTABLE:
            # In strict mode, a RetrievalStrictError must NOT be swallowed — it
            # means the advanced retrieval could not load, and silently using a
            # keyword fallback would misrepresent the pipeline. Let it propagate.
            from .retrieval.retriever import RetrievalStrictError
            try:
                retrieval_ctx = get_retrieval_context(module, doc_ingester=self.doc_ingester)
            except RetrievalStrictError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("Retrieval context init failed (%s); using keyword SLT context.", exc)
                retrieval_ctx = None

        slt_hits = []
        if retrieval_ctx is not None and retrieval_ctx.available:
            mode = retrieval_ctx.mode
            msg = f"RAG: retrieval-grounded enrichment active (mode={mode})"
            log.info(msg)
            if run_log: run_log.info(msg)
            # Cap total grounding calls: each ground_column runs the cross-encoder
            # re-ranker, which is CPU-heavy. Grounding a bounded sample keeps the
            # SLT context representative without adding minutes on large schemas.
            import os as _os, time as _gt
            _max_ground = int(_os.environ.get("RETRIEVAL_MAX_GROUND", "20"))
            _grounded = 0
            _g_start = _gt.monotonic()
            gstart_msg = f"RAG: grounding up to {_max_ground} columns via {mode} (cross-encoder rerank; CPU-bound)..."
            log.info(gstart_msg)
            if run_log: run_log.info(gstart_msg)
            for table_name, table in tables.items():
                if _grounded >= _max_ground:
                    break
                for c in (table.get("columns", []) or []):
                    if _grounded >= _max_ground:
                        break
                    name = c["name"] if isinstance(c, dict) else c
                    # Skip system/support columns — grounding them wastes CPU-heavy
                    # cross-encoder calls on non-business fields.
                    if name.upper() in _SYSTEM_COLUMNS or name.startswith("__$") or name.upper().endswith("RECID"):
                        continue
                    _c0 = _gt.monotonic()
                    grounding = retrieval_ctx.ground_column(table_name, name, k=3)
                    _grounded += 1
                    _cd = _gt.monotonic() - _c0
                    # Log the first few calls and then every 10th, with timing,
                    # so a slow cross-encoder is immediately visible.
                    if _grounded <= 3 or _grounded % 10 == 0:
                        tmsg = f"RAG: grounded {_grounded}/{_max_ground} ({table_name}.{name}) last call {_cd:.2f}s"
                        log.info(tmsg)
                        if run_log: run_log.info(tmsg)
                    if grounding.context_block:
                        slt_hits.append(
                            f"{table_name}.{name} (top={grounding.top_slt_field}, "
                            f"conf={grounding.retrieval_confidence}):\n{grounding.context_block}"
                        )
                        self._retrieval_provenance[f"{table_name}.{name}"] = grounding.provenance
            _g_elapsed = _gt.monotonic() - _g_start
            gmsg = f"RAG: grounded {_grounded} representative columns via {mode} in {_g_elapsed:.1f}s"
            log.info(gmsg)
            if run_log: run_log.info(gmsg)
            sources = ["retrieval:" + mode, "slt_targets"]
        else:
            # Legacy keyword fallback — unchanged behaviour
            for table_name, table in tables.items():
                for c in (table.get("columns", []) or [])[:10]:
                    name = c["name"] if isinstance(c, dict) else c
                    ctx = _slt_context(name, module)
                    if "no direct" not in ctx:
                        slt_hits.append(f"{table_name}.{name}: {ctx}")
            sources = ["schema_cache", "slt_targets"]

        slt_summary = "\n".join(slt_hits[:20]) if slt_hits else "(none found)"
        consultant_ctx = _consultant_context(self.doc_ingester, "", "financial data")

        # ── Column de-duplication ───────────────────────────────────────────
        # Near-identical staging tables and CDC shadow tables repeat the same
        # logical columns. Enriching every physical copy separately multiplies
        # LLM cost for zero extra information, so we enrich one representative
        # per (canonical_table, column) signature and fan the answer back out to
        # every physical column that shares it.
        from ..utils.fuzzy_matcher import strip_env_affixes as _strip

        col_entries = []   # (physical_table, column, dtype, signature)
        specs: Dict[str, dict] = {}   # signature -> {canonical, column, dtype}
        _per_table_kept: Dict[str, int] = {}

        for table_name, table in tables.items():
            canonical_tbl = _strip(table_name).upper()
            max_cols = _TABLE_MAX_COLS.get(canonical_tbl, 9999)
            for c in (table.get("columns", []) or []):
                name = c["name"] if isinstance(c, dict) else c
                dtype = col_meta.get(f"{table_name}.{name}", "")
                sig = f"{canonical_tbl}.{name.upper()}"
                col_entries.append((table_name, name, dtype, sig))

                if sig in specs or name.upper() in _SYSTEM_COLUMNS:
                    continue
                # Respect the per-table cap for large localisation-heavy tables.
                kept = _per_table_kept.get(canonical_tbl, 0)
                if kept >= max_cols:
                    continue
                _per_table_kept[canonical_tbl] = kept + 1
                specs[sig] = {
                    "canonical": canonical_tbl,
                    "column": name,
                    "dtype": dtype or "UNKNOWN",
                }

        msg = (f"RAG: {len(col_entries)} physical columns collapse to {len(specs)} "
               f"distinct (table, column) signatures needing enrichment "
               f"({len(col_entries) - len(specs)} duplicate/system/capped columns skipped)")
        log.info(msg)
        if run_log: run_log.info(msg)

        # ── Persistent enrichment cache ─────────────────────────────────────
        # Signatures already enriched on a previous run are never re-sent to the
        # LLM. This is what pays for the much smaller batch size below.
        cache_path = settings.schema_cache_path / f"enrichment_cache_{module.lower()}.json"
        cache: Dict[str, dict] = {}
        try:
            if cache_path.exists():
                loaded = json.loads(cache_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    cache = loaded
        except Exception as exc:  # noqa: BLE001
            log.warning("Ignoring unreadable enrichment cache %s: %s", cache_path.name, exc)
            cache = {}

        pending = [s for s in specs if s not in cache]
        if cache:
            msg = (f"RAG: enrichment cache hit for {len(specs) - len(pending)}/{len(specs)} "
                   f"signatures — {len(pending)} still need an LLM call")
            log.info(msg)
            if run_log: run_log.info(msg)

        # ── Microsoft Learn grounding (one search per DISTINCT table) ───────
        doc_provider = None
        if settings.web_search_enabled and pending:
            try:
                from .web_docs import WebDocProvider

                doc_provider = WebDocProvider()
                distinct_tables = sorted({specs[s]["canonical"] for s in pending})
                msg = (f"RAG: retrieving D365 F&O documentation for "
                       f"{len(distinct_tables)} distinct tables "
                       f"(one search per table, cached across runs)...")
                log.info(msg)
                if run_log: run_log.info(msg)
                for tbl in distinct_tables:
                    before = doc_provider.network_lookups
                    doc_provider.get(tbl)
                    if doc_provider.network_lookups > before:
                        call_counter.incr_search(run_id)
                st = doc_provider.stats()
                msg = (f"RAG: documentation ready — {st['network_lookups']} live lookups, "
                       f"{st['cache_hits']} served from cache "
                       f"({st['indexed_tables']} tables in CDM index)")
                log.info(msg)
                if run_log: run_log.info(msg)
                if "web:learn.microsoft.com" not in sources:
                    sources.append("web:learn.microsoft.com")
            except Exception as exc:  # noqa: BLE001
                log.warning("Web grounding unavailable (%s); continuing without it.", exc)
                doc_provider = None
        elif not settings.web_search_enabled:
            msg = "RAG: web grounding disabled (WEB_SEARCH_ENABLED=false)"
            log.info(msg)
            if run_log: run_log.info(msg)

        # ── Batched enrichment ──────────────────────────────────────────────
        # A 3B CPU model cannot reliably emit a well-formed 250-element JSON
        # array — every recorded run returned 0 mappings because the output was
        # truncated and JsonOutputParser silently yielded nothing. Batches are
        # therefore small (default 10), parse failures are reported explicitly,
        # and a failed batch is retried column-by-column rather than discarded.
        import os, time as _time

        batch_size = max(1, int(os.environ.get("ENRICH_BATCH_SIZE", "10")))
        n_batches = (len(pending) + batch_size - 1) // batch_size if pending else 0
        parse_failures = 0
        chain = self._get_all_tables_chain()

        if pending:
            msg = (f"RAG: enriching {len(pending)} columns in {n_batches} batches of "
                   f"{batch_size} (small batches keep the JSON parseable on a 3B model)")
            log.info(msg)
            if run_log: run_log.info(msg)

        def _invoke(sig_list, label):
            """
            One LLM call for a set of signatures.

            Returns a dict of signature -> record, or None when the model's reply
            could not be parsed as a JSON array (an explicit, reported failure —
            never a silent empty result).
            """
            lines = [
                f"  {specs[s]['canonical']} | {specs[s]['column']} | {specs[s]['dtype']}"
                for s in sig_list
            ]
            docs_ctx = ""
            if doc_provider is not None:
                docs_ctx = doc_provider.context_for_tables(
                    {specs[s]["canonical"] for s in sig_list}, max_chars_per_table=600,
                )
            payload = {
                "module": module,
                "table_name": label,
                "column_list": "\n".join(lines),
                "doc_context": docs_ctx or "(no external documentation retrieved)",
                "slt_summary": slt_summary,
                "consultant_ctx": consultant_ctx,
            }
            raw = llm_call_with_retry(
                lambda: chain.invoke(payload),
                label=f"enrich {label}",
                max_retries=max(1, settings.llm_max_retries),
            )
            call_counter.incr_llm(run_id)

            if not isinstance(raw, list):
                return None

            # Match on column name rather than table — small models frequently
            # echo the table name back mangled, and the batch is already scoped.
            by_col = {}
            for r in raw:
                if isinstance(r, dict) and r.get("source_column"):
                    by_col[str(r["source_column"]).strip().upper()] = r
            return {
                s: by_col[specs[s]["column"].upper()]
                for s in sig_list
                if specs[s]["column"].upper() in by_col
            }

        for b in range(n_batches):
            chunk = pending[b * batch_size:(b + 1) * batch_size]
            label = f"BATCH {b+1}/{n_batches}"
            t0 = _time.monotonic()

            try:
                got = _invoke(chunk, label)
            except Exception as exc:  # noqa: BLE001
                got = None
                wmsg = (f"RAG: {label} LLM call failed "
                        f"({type(exc).__name__}: {str(exc)[:120]})")
                log.warning(wmsg)
                if run_log: run_log.warning(wmsg)

            if got is None:
                parse_failures += 1
                wmsg = (f"RAG: {label} returned unparseable JSON — retrying its "
                        f"{len(chunk)} columns individually")
                log.warning(wmsg)
                if run_log: run_log.warning(wmsg)
                got = {}
                for s in chunk:
                    try:
                        single = _invoke([s], f"{label} col {specs[s]['column']}")
                    except Exception as exc:  # noqa: BLE001
                        single = None
                        log.warning("RAG: retry failed for %s (%s)", s, type(exc).__name__)
                    if single:
                        got.update(single)
                    else:
                        parse_failures += 1
                        wmsg = (f"RAG: no usable LLM mapping for {s} after individual "
                                f"retry — will fall back to keyword match")
                        log.warning(wmsg)
                        if run_log: run_log.warning(wmsg)

            for sig, rec in (got or {}).items():
                cache[sig] = rec

            secs = _time.monotonic() - t0
            done = min((b + 1) * batch_size, len(pending))
            mapped_here = sum(1 for r in (got or {}).values() if r.get("slt_field"))
            pmsg = (f"RAG: {label} done in {secs:.1f}s — {len(got or {})}/{len(chunk)} "
                    f"parsed, {mapped_here} with an SLT mapping "
                    f"({done}/{len(pending)} pending columns)")
            log.info(pmsg)
            if run_log: run_log.info(pmsg)

        # Persist the cache so the next run of this module skips these columns.
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not persist enrichment cache: %s", exc)

        if parse_failures:
            wmsg = (f"RAG: {parse_failures} JSON parse failure(s) during enrichment. "
                    f"These were reported and retried — they are not silent empty mappings.")
            log.warning(wmsg)
            if run_log: run_log.warning(wmsg)

        # ── Fan the enriched signatures back out to every physical column ───
        results = []
        llm_mapped = 0
        keyword_mapped = 0
        for table_name, name, dtype, sig in col_entries:
            rec = cache.get(sig) or {}
            mapping = None

            if rec.get("slt_field"):
                mapping = FieldMapping(
                    d365_column=name,
                    slt_field=rec.get("slt_field"),
                    sap_target=rec.get("sap_target"),
                    confidence=float(rec.get("confidence", 0.5) or 0.5),
                    rationale=rec.get("rationale", ""),
                )
                llm_mapped += 1
            else:
                # Keyword fallback per column, so a failed LLM mapping degrades to
                # a registry match rather than to nothing at all.
                ctx = _slt_context(name, module)
                if "no direct" not in ctx:
                    parts = ctx.strip().split("→")
                    if len(parts) == 2:
                        slt = parts[0].strip().split(".")[-1] if "." in parts[0] else parts[0].strip()
                        sap = parts[1].strip().split("(")[0].strip()
                        mapping = FieldMapping(
                            d365_column=name,
                            slt_field=slt,
                            sap_target=sap,
                            confidence=0.4,
                            rationale="Keyword match from SLT targets registry "
                                      "(no LLM mapping produced)",
                        )
                        keyword_mapped += 1

            results.append(EnrichedColumn(
                source_table=table_name,
                source_column=name,
                data_type=dtype,
                business_meaning=rec.get("business_meaning", f"{table_name}.{name}"),
                mapping=mapping,
                related_context=[slt_summary[:200]],
                sources_used=sources,
            ))

        mapped = llm_mapped + keyword_mapped
        pct = 100 * mapped // max(1, len(results))
        msg = (f"RAG: Enrichment complete — {len(results)} columns across {len(tables)} "
               f"tables; {mapped} mapped ({pct}%): {llm_mapped} from LLM, "
               f"{keyword_mapped} from keyword fallback")
        log.info(msg)
        if run_log: run_log.info(msg)
        if mapped == 0:
            wmsg = ("RAG: WARNING — zero SLT mappings produced. Check the parse-failure "
                    "warnings above and the model's output format.")
            log.warning(wmsg)
            if run_log: run_log.warning(wmsg)

        return EnrichmentResult(module=module, columns=results)


    def to_json(self, result: EnrichmentResult) -> str:
        return json.dumps(
            {"module": result.module, "columns": [c.model_dump() for c in result.columns]},
            indent=2,
        )