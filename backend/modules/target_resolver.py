"""
Target-driven column resolution.

This inverts the enrichment question.

The original enricher asked, for each of ~723 live database columns, "what SLT
field might this be?" — and threw every one at the LLM. Most columns map to
nothing, so ~95% of that work was discarded, and on CPU-only hardware a cold GL
run took roughly ten hours.

This module asks the opposite, and far cheaper, question. For each column the
view is actually *required* to emit:

    AMT_DOCUMENT_CURR  (/1LT/CF_E_ACCT.AMT_DOC_CURR -> ACDOCA.WSL)

it searches the live database's column inventory — enriched with Microsoft's
published CDM descriptions — and brings back the nearest applicable source
column:

    GENERALJOURNALACCOUNTENTRY.TRANSACTIONCURRENCYAMOUNT

That is 33 lookups for GL instead of 723 LLM calls, and it puts the retrieval
stack (BM25 + dense embeddings + cross-encoder rerank) on the critical path
doing the actual matching, rather than decorating a prompt.

Only tables present in the LIVE database are ever candidates. CDM/Learn
documentation is used to *describe* those tables, never to invent them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from ..data.view_column_schemas import ViewColumn, get_native_columns
from ..utils.logger import get_logger
from .retrieval.corpus import Passage
from .retrieval.retriever import HybridRetriever, RetrievalConfig

log = get_logger("target_resolver")


# Columns that are literal/derived in the view and have no source column at all.
DERIVED_ALIASES = {
    "VIEW_DEFINITION", "LINE_TYPE", "FI_MODULE",
    "OBJECT_KEY", "OBJECT_KEY_REVERSAL",
}

# Infrastructure columns that can never be a legitimate business mapping.
_NON_CANDIDATE = {
    "RECVERSION", "PARTITION", "DATAAREAID_COPY", "DEFINITIONGROUP",
    "EXECUTIONID", "ISSELECTED", "TRANSFERSTATUS", "INSTANCERELATIONTYPE",
    "SYNCSTARTDATETIME", "ROWVERSION", "DEL_MODIFIEDTIME", "DEL_CREATEDTIME",
}


def _split_identifier(name: str) -> str:
    """AMOUNTCURDEBIT / AmountCurDebit / AMT_DOC_CURR -> spaced words."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return spaced.replace("_", " ").strip()


# ERP abbreviation lexicon. The SLT/view vocabulary is abbreviated
# (AMT_DOC_CURR) while D365 spells things out (TransactionCurrencyAmount), so
# without this expansion a lexical match never fires on the pairs that matter.
_ABBREV = {
    "AMT": "AMOUNT", "CURR": "CURRENCY", "DOC": "DOCUMENT", "COMP": "COMPANY",
    "ACCT": "ACCOUNT", "NO": "NUMBER", "NUM": "NUMBER", "DESC": "DESCRIPTION",
    "QTY": "QUANTITY", "TRANS": "TRANSACTION", "REF": "REFERENCE",
    "PCT": "PERCENT", "MST": "ACCOUNTING", "CUR": "CURRENCY", "YR": "YEAR",
    "PER": "PERIOD", "TAX": "TAX", "JE": "JOURNAL", "LOC": "LOCAL",
}


def _expand_tokens(*texts: str) -> set:
    """Tokenise and expand ERP abbreviations into a comparable token set."""
    out: set = set()
    for text in texts:
        if not text or text == "n/a":
            continue
        for raw in re.split(r"[^A-Za-z0-9]+", _split_identifier(text).upper()):
            if len(raw) < 2:
                continue
            out.add(raw)
            if raw in _ABBREV:
                out.add(_ABBREV[raw])
    return out


def _lexical_score(tokens: set, column: str) -> float:
    """
    Fraction of the target's meaningful tokens that appear in the column name.

    Length-weighted so matching CURRENCY counts for more than matching ID.
    """
    col = column.upper()
    meaningful = [t for t in tokens if len(t) >= 4]
    if not meaningful:
        return 0.0
    total = sum(len(t) for t in meaningful)
    hit = sum(len(t) for t in meaningful if t in col)
    return hit / total if total else 0.0


@dataclass
class Candidate:
    """One scored source-column candidate for a target."""

    table: str
    column: str
    data_type: str = ""
    score: float = 0.0
    stages: List[str] = field(default_factory=list)

    @property
    def qualified(self) -> str:
        return f"{self.table}.{self.column}"

    def to_dict(self) -> dict:
        return {
            "table": self.table,
            "column": self.column,
            "data_type": self.data_type,
            "score": round(self.score, 4),
            "stages": self.stages,
        }


@dataclass
class TargetMatch:
    """Resolution outcome for one required view column."""

    alias: str
    description: str
    slt_field: str
    sap_target: str
    required: bool
    derived: bool = False
    source_table: Optional[str] = None
    source_column: Optional[str] = None
    data_type: str = ""
    confidence: float = 0.0
    rationale: str = ""
    hint: Optional[str] = None
    candidates: List[Candidate] = field(default_factory=list)

    @property
    def resolved(self) -> bool:
        return self.derived or bool(self.source_column)

    def to_dict(self) -> dict:
        return {
            "view_alias": self.alias,
            "description": self.description,
            "slt_field": self.slt_field,
            "sap_target": self.sap_target,
            "required": self.required,
            "derived": self.derived,
            "resolved": self.resolved,
            "d365_source": (
                f"{self.source_table}.{self.source_column}"
                if self.source_column else None
            ),
            "d365_data_type": self.data_type,
            "confidence": round(self.confidence, 4),
            "rationale": self.rationale,
            "hint": self.hint,
            "candidates": [c.to_dict() for c in self.candidates],
        }


class TargetResolver:
    """
    Resolves each required view column to a column in the LIVE database.

    Args:
        module:       AP / AR / GL
        schema:       the ingested live schema dict (``{"tables": {...}}``)
        doc_provider: optional WebDocProvider supplying CDM descriptions
    """

    def __init__(self, module: str, schema: dict, doc_provider=None,
                 adjudicate: bool = True, run_id: str = "") -> None:
        self.module = module.upper()
        self.schema = schema or {}
        self.doc_provider = doc_provider
        self.adjudicate = adjudicate
        self.run_id = run_id
        self._retriever: Optional[HybridRetriever] = None
        self._candidate_count = 0
        self._llm = None
        self._all_columns: List[Candidate] = []

    # ── LLM adjudication ─────────────────────────────────────────────────────
    def _get_llm(self):
        if self._llm is None:
            from .llm_provider import get_llm
            self._llm = get_llm()
        return self._llm

    def _adjudicate(self, target: ViewColumn, candidates: List[Candidate]):
        """
        Ask the LLM to choose among a SHORTLIST.

        Retrieval alone could not separate 'document currency' from 'accounting
        currency' — the cross-encoder returned near-zero logits for both. This is
        the step that supplies the domain judgement, and because it only ever
        sees ~10 pre-filtered candidates it costs one small call per target
        rather than one per database column.

        Returns (index or None, confidence, rationale).
        """
        if not candidates:
            return None, 0.0, "No candidates to adjudicate."

        listing = "\n".join(
            f"{i}. {c.table}.{c.column} ({c.data_type or 'unknown type'})"
            for i, c in enumerate(candidates, 1)
        )
        prompt = (
            "You are a D365 Finance & Operations to SAP Central Finance migration expert.\n"
            "Choose which ONE source column best supplies the target field.\n\n"
            f"TARGET COLUMN : {target.alias}\n"
            f"MEANING       : {target.description}\n"
            f"SLT FIELD     : {target.slt_field}\n"
            f"SAP TARGET    : {target.sap_target}\n"
            + (f"TYPICAL SOURCE: {target.typical_source}\n" if target.typical_source else "")
            + f"\nCANDIDATES:\n{listing}\n\n"
            "Reply with JSON only, no prose, no code fences:\n"
            '{"choice": <number 1-' + str(len(candidates)) + ' or 0 if none fit>, '
            '"confidence": <0.0-1.0>, "rationale": "<one short sentence>"}'
        )

        try:
            from ..utils import call_counter
            from ..utils.llm_retry import llm_call_with_retry
            from ..config import settings

            resp = llm_call_with_retry(
                lambda: self._get_llm().invoke(prompt),
                label=f"adjudicate {target.alias}",
                max_retries=max(1, settings.llm_max_retries),
            )
            call_counter.incr_llm(self.run_id)
            text = resp.content if hasattr(resp, "content") else str(resp)
        except Exception as exc:  # noqa: BLE001
            log.warning("Adjudication failed for %s (%s)", target.alias, type(exc).__name__)
            return None, 0.0, f"Adjudication failed ({type(exc).__name__})."

        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            log.warning("Adjudicator returned unparseable output for %s", target.alias)
            return None, 0.0, "Adjudicator returned unparseable output."
        try:
            import json as _json
            data = _json.loads(match.group(0))
        except Exception:  # noqa: BLE001
            log.warning("Adjudicator JSON invalid for %s", target.alias)
            return None, 0.0, "Adjudicator returned invalid JSON."

        try:
            choice = int(data.get("choice", 0))
        except Exception:  # noqa: BLE001
            choice = 0
        if choice < 1 or choice > len(candidates):
            return None, 0.0, str(data.get("rationale") or "Adjudicator found no suitable column.")
        try:
            conf = float(data.get("confidence", 0.6))
        except Exception:  # noqa: BLE001
            conf = 0.6
        return choice - 1, max(0.0, min(1.0, conf)), str(data.get("rationale") or "")

    # ── lexical shortlist ────────────────────────────────────────────────────
    def _all_live_columns(self) -> List[Candidate]:
        if self._all_columns:
            return self._all_columns
        out: List[Candidate] = []
        for table, tdef in (self.schema.get("tables") or {}).items():
            for col in (tdef.get("columns") or []):
                name = col["name"] if isinstance(col, dict) else col
                if name.upper() in _NON_CANDIDATE:
                    continue
                dtype = ((col.get("data_type") or col.get("type") or "")
                         if isinstance(col, dict) else "")
                out.append(Candidate(table=table, column=name, data_type=dtype))
        self._all_columns = out
        return out

    def _lexical_candidates(self, target: ViewColumn, n: int = 6) -> List[Candidate]:
        """
        Name-similarity shortlist, independent of the neural retriever.

        This exists because the correct answer for NATURAL_ACCOUNT
        (MAINACCOUNT.MAINACCOUNTID) did not appear in the reranker's top 5 at
        all — adjudication cannot rescue a candidate that was never shortlisted.
        """
        tokens = _expand_tokens(
            target.alias, target.description,
            target.slt_field.split(".")[-1] if target.slt_field else "",
            target.sap_target.split(".")[-1] if target.sap_target else "",
        )
        scored = []
        for cand in self._all_live_columns():
            s = _lexical_score(tokens, cand.column)
            if s > 0:
                scored.append((s, cand))
        scored.sort(key=lambda x: -x[0])
        picked = []
        for s, cand in scored[:n]:
            picked.append(Candidate(table=cand.table, column=cand.column,
                                    data_type=cand.data_type, score=s,
                                    stages=["lexical"]))
        return picked

    # ── candidate corpus: the live database's columns ────────────────────────
    def _column_passages(self) -> List[Passage]:
        """
        One passage per live database column.

        Text is written as natural language so dense embeddings have real
        semantics to work with, and includes the CDM business-area path when
        available so 'Finance > Ledger > TransactionLine' is searchable.
        """
        passages: List[Passage] = []
        for table, tdef in (self.schema.get("tables") or {}).items():
            doc = None
            if self.doc_provider is not None:
                try:
                    doc = self.doc_provider.get(table)
                except Exception:  # noqa: BLE001
                    doc = None
            area = (doc.category if doc and doc.found else "") or ""
            entity = (doc.title if doc and doc.found else "") or table

            for col in (tdef.get("columns") or []):
                name = col["name"] if isinstance(col, dict) else col
                if name.upper() in _NON_CANDIDATE:
                    continue
                dtype = (
                    (col.get("data_type") or col.get("type") or "")
                    if isinstance(col, dict) else ""
                )
                words = _split_identifier(name)
                text = (
                    f"{words} — column {name} of type {dtype or 'unknown'} "
                    f"in D365 Finance & Operations table {entity}"
                )
                if area:
                    text += f", business area {area.replace(' > ', ' / ')}"
                passages.append(
                    Passage(
                        text=text,
                        source=f"livedb:{table}",
                        meta={
                            "kind": "livedb_column",
                            "table": table,
                            "column": name,
                            "data_type": dtype,
                        },
                    )
                )
        return passages

    def _ensure_retriever(self) -> Optional[HybridRetriever]:
        if self._retriever is not None:
            return self._retriever
        passages = self._column_passages()
        self._candidate_count = len(passages)
        if not passages:
            log.warning("No live-DB columns available to resolve against.")
            return None
        from ..config import settings

        config = RetrievalConfig(
            embed_model=settings.embedding_model,
            reranker_model=settings.reranker_model,
            use_dense=settings.retrieval_use_dense,
            use_reranker=settings.retrieval_use_reranker,
            strict=settings.retrieval_strict,
        )
        self._retriever = HybridRetriever.from_corpus(passages, config)
        log.info(
            "Target resolver index built for %s: %d live-DB columns, mode=%s",
            self.module, len(passages), self._retriever.active_mode,
        )
        return self._retriever

    # ── query construction ───────────────────────────────────────────────────
    @staticmethod
    def _query_for(target: ViewColumn) -> str:
        """Turn a required view column into a natural-language search query."""
        parts = [_split_identifier(target.alias), target.description]
        if target.slt_field and target.slt_field != "n/a":
            parts.append(f"SLT staging field {target.slt_field}")
        if target.sap_target and target.sap_target != "n/a":
            parts.append(f"SAP target {target.sap_target}")
        if target.typical_source:
            parts.append(target.typical_source)
        return ". ".join(p for p in parts if p)

    @staticmethod
    def _hint_source(target: ViewColumn) -> Optional[str]:
        """
        Extract an explicit source column from a curated type-safe pattern.

        e.g. UPPER(GE.SUBLEDGERVOUCHERDATAAREAID) -> SUBLEDGERVOUCHERDATAAREAID.
        These curated hints outrank retrieval — they are known-good.
        """
        pattern = target.type_safe_pattern
        if not pattern:
            return None
        names = re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\.([A-Z][A-Z0-9_]{3,})\b", pattern)
        return names[0] if names else None

    # ── resolution ───────────────────────────────────────────────────────────
    def resolve_all(self, *, k: int = 8, run_log=None) -> List[TargetMatch]:
        """Resolve every column this module's view must emit."""
        retriever = self._ensure_retriever()
        targets = get_native_columns(self.module)

        msg = (f"RESOLVE: {len(targets)} target columns for {self.module} against "
               f"{self._candidate_count} live-DB columns "
               f"(mode={retriever.active_mode if retriever else 'unavailable'})")
        log.info(msg)
        if run_log:
            run_log.info(msg)

        results: List[TargetMatch] = []
        for target in targets:
            match = TargetMatch(
                alias=target.alias,
                description=target.description,
                slt_field=target.slt_field,
                sap_target=target.sap_target,
                required=target.required,
            )

            if target.alias in DERIVED_ALIASES:
                match.derived = True
                match.confidence = 1.0
                match.rationale = "Literal/derived in the view — no source column."
                results.append(match)
                continue

            match.hint = self._hint_source(target)

            # Shortlist = neural retrieval UNION lexical name match. The union
            # matters: the correct column is sometimes absent from the
            # reranker's top-k, and adjudication cannot rescue a candidate that
            # was never shortlisted.
            if retriever is not None:
                hits = retriever.search(self._query_for(target), k=k)
                for h in hits:
                    meta = h.passage.meta or {}
                    match.candidates.append(Candidate(
                        table=meta.get("table", ""),
                        column=meta.get("column", ""),
                        data_type=meta.get("data_type", ""),
                        score=(h.rerank_score if h.rerank_score is not None
                               else h.fused_score),
                        stages=list(h.stages or []),
                    ))
            seen = {c.qualified.upper() for c in match.candidates}
            for cand in self._lexical_candidates(target):
                if cand.qualified.upper() not in seen:
                    seen.add(cand.qualified.upper())
                    match.candidates.append(cand)

            # 1. A curated hint wins outright if it exists in the live schema.
            chosen: Optional[Candidate] = None
            if match.hint:
                for cand in match.candidates:
                    if cand.column.upper() == match.hint.upper():
                        chosen = cand
                        match.rationale = "Curated type-safe pattern, confirmed in live schema."
                        match.confidence = 0.95
                        break
                if chosen is None:
                    hit = self._find_in_schema(match.hint)
                    if hit:
                        chosen = hit
                        match.rationale = "Curated type-safe pattern, located in live schema."
                        match.confidence = 0.9

            # 2. Otherwise let the LLM adjudicate the shortlist.
            if chosen is None and match.candidates and self.adjudicate:
                idx, conf, why = self._adjudicate(target, match.candidates)
                if idx is not None:
                    chosen = match.candidates[idx]
                    match.confidence = conf
                    match.rationale = (
                        f"LLM adjudication over {len(match.candidates)} "
                        f"shortlisted candidates: {why}"
                    )
                else:
                    # Deliberately do NOT fall back to the top retrieval hit.
                    # Reporting an arbitrary near-zero-score match as 'resolved'
                    # is what made the previous run look like 33/33 success.
                    match.rationale = why or "Adjudicator rejected all candidates."

            # 3. Retrieval-only mode (adjudication disabled).
            if chosen is None and match.candidates and not self.adjudicate:
                chosen = match.candidates[0]
                match.confidence = _normalise(chosen.score)
                match.rationale = (
                    f"Top retrieval match for '{target.alias}' "
                    f"(score {chosen.score:.3f})."
                )

            if chosen is not None:
                match.source_table = chosen.table
                match.source_column = chosen.column
                match.data_type = chosen.data_type
            else:
                match.rationale = "No candidate found in the live database."

            results.append(match)

        resolved = sum(1 for r in results if r.resolved)
        req = [r for r in results if r.required]
        req_resolved = sum(1 for r in req if r.resolved)
        msg = (f"RESOLVE: {resolved}/{len(results)} target columns resolved; "
               f"required {req_resolved}/{len(req)}")
        log.info(msg)
        if run_log:
            run_log.info(msg)
        return results

    def _find_in_schema(self, column_name: str) -> Optional[Candidate]:
        """Locate a column by exact name anywhere in the live schema."""
        for table, tdef in (self.schema.get("tables") or {}).items():
            for col in (tdef.get("columns") or []):
                name = col["name"] if isinstance(col, dict) else col
                if name.upper() == column_name.upper():
                    dtype = (
                        (col.get("data_type") or col.get("type") or "")
                        if isinstance(col, dict) else ""
                    )
                    return Candidate(table=table, column=name, data_type=dtype,
                                     score=1.0, stages=["curated_hint"])
        return None


def _normalise(score: float) -> float:
    """Squash an unbounded rerank logit (or small fused score) into 0..1."""
    try:
        return round(1.0 / (1.0 + pow(2.718281828, -score)), 4)
    except Exception:  # noqa: BLE001
        return 0.0
