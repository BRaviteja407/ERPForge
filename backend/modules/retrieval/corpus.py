"""
Corpus construction for ERPForge retrieval.

Retrieval needs a corpus. ERPForge's knowledge is spread across three sources,
and this module normalises all of them into a single flat list of `Passage`
objects that the retriever can index:

    1. Authoritative SLT targets   (data/slt_targets.py)  — high-trust
    2. D365 FK relationships       (data/d365_relationships.py) — structural
    3. Consultant documents        (docs/ folder, any format) — variable trust

Each passage carries:
    * text       — the searchable content
    * source     — provenance label ("slt" | "relationship" | "consultant")
    * trust      — a prior weight in [0,1] used later for confidence weighting
    * meta       — structured fields (slt_table, slt_field, sap_target, ...)

Keeping provenance and a trust prior on every passage is what lets the
generator's field-mapping registry later record *why* a mapping was chosen and
*how confident* the retrieval was — tying the re-ranker to the existing
registry cross-validation quality gate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


# Trust priors per source. These are deliberately conservative and explainable:
# the internal SLT mapping document is authoritative; FK relationships are
# structural fact; consultant docs are useful but vary in quality.
TRUST_SLT = 1.0
TRUST_RELATIONSHIP = 0.9
TRUST_CONSULTANT = 0.6


@dataclass
class Passage:
    """A single retrievable unit of knowledge."""

    text: str
    source: str                       # "slt" | "relationship" | "consultant"
    trust: float = 0.5
    meta: Dict[str, str] = field(default_factory=dict)
    passage_id: str = ""

    def __post_init__(self) -> None:
        if not self.passage_id:
            # Stable-ish id for provenance in the registry
            self.passage_id = f"{self.source}:{abs(hash(self.text)) % (10**10)}"


class CorpusBuilder:
    """
    Builds a passage corpus from ERPForge's reference data + consultant docs.

    Usage:
        passages = CorpusBuilder(module="AP", doc_ingester=di).build()
    """

    def __init__(self, module: str, doc_ingester=None) -> None:
        self.module = module.upper()
        self.doc_ingester = doc_ingester

    # ------------------------------------------------------------------ SLT
    def _slt_passages(self) -> List[Passage]:
        """
        One passage per SLT target field. The text is written in natural
        language so dense embeddings have real semantics to latch onto, while
        still containing the exact tokens (COMP_CODE, BUKRS) that BM25 needs.
        """
        from ...data import SLT_TARGETS

        passages: List[Passage] = []
        for slt_table, fields in SLT_TARGETS.items():
            for f in fields:
                req = "required" if f.required else "optional"
                note = f" Note: {f.notes}" if getattr(f, "notes", None) else ""
                text = (
                    f"SLT staging field {f.slt_field} in table {slt_table} "
                    f"({f.slt_description}) is a {req} field that maps to SAP "
                    f"target {f.sap_target_table}.{f.sap_target_field}.{note}"
                )
                passages.append(
                    Passage(
                        text=text,
                        source="slt",
                        trust=TRUST_SLT,
                        meta={
                            "slt_table": slt_table,
                            "slt_field": f.slt_field,
                            "slt_description": f.slt_description,
                            "sap_target": f"{f.sap_target_table}.{f.sap_target_field}",
                            "required": str(bool(f.required)),
                        },
                    )
                )
        return passages

    # ---------------------------------------------------------- relationships
    def _relationship_passages(self) -> List[Passage]:
        """One passage per known D365 FK relationship (structural grounding)."""
        try:
            from ...data import D365_RELATIONSHIPS
        except Exception:
            return []

        passages: List[Passage] = []
        rels = D365_RELATIONSHIPS
        # D365_RELATIONSHIPS may be a dict or list depending on the data file;
        # handle both without assuming a shape.
        items = rels.items() if isinstance(rels, dict) else enumerate(rels)
        for _key, rel in items:
            text = self._describe_relationship(rel)
            if text:
                passages.append(
                    Passage(text=text, source="relationship", trust=TRUST_RELATIONSHIP,
                            meta={"kind": "foreign_key"})
                )
        return passages

    @staticmethod
    def _describe_relationship(rel) -> str:
        """Best-effort natural-language rendering of a relationship record."""
        if isinstance(rel, dict):
            frm = rel.get("from_table") or rel.get("from") or rel.get("child")
            to = rel.get("to_table") or rel.get("to") or rel.get("parent")
            on = rel.get("on") or rel.get("column") or rel.get("fk_column")
            if frm and to:
                on_txt = f" on column {on}" if on else ""
                return f"Table {frm} joins to table {to}{on_txt} via a foreign-key relationship."
        elif isinstance(rel, (list, tuple)) and len(rel) >= 2:
            return f"Table {rel[0]} joins to table {rel[1]} via a foreign-key relationship."
        return ""

    # ------------------------------------------------------------ consultant
    def _consultant_passages(self) -> List[Passage]:
        """
        Chunk consultant documents into passages. Reuses the existing
        DocIngester (which already reads PDF/DOCX/XLSX/CSV/etc.) and splits
        each document's text into overlapping windows so retrieval is granular.
        """
        if self.doc_ingester is None:
            return []
        try:
            docs = self.doc_ingester.ingest_all()
        except Exception:
            return []

        passages: List[Passage] = []
        for d in docs or []:
            raw = getattr(d, "text", None) or (d.get("text") if isinstance(d, dict) else "")
            src_name = getattr(d, "source", None) or (d.get("source") if isinstance(d, dict) else "consultant_doc")
            for chunk in _chunk_text(raw, size=500, overlap=100):
                passages.append(
                    Passage(text=chunk, source="consultant", trust=TRUST_CONSULTANT,
                            meta={"doc": str(src_name)})
                )
        return passages

    # ------------------------------------------------------------------ build
    def build(self) -> List[Passage]:
        """Assemble the full corpus. SLT is always present; the rest is additive."""
        passages: List[Passage] = []
        passages.extend(self._slt_passages())
        passages.extend(self._relationship_passages())
        passages.extend(self._consultant_passages())
        return passages


def _chunk_text(text: str, *, size: int = 500, overlap: int = 100) -> List[str]:
    """
    Split text into overlapping character windows on word boundaries.

    Overlap keeps a mapping sentence that straddles a boundary retrievable from
    either side. Character windows (not token windows) keep this dependency-free.
    """
    if not text:
        return []
    text = " ".join(text.split())  # normalise whitespace
    if len(text) <= size:
        return [text]

    chunks: List[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(start + size, n)
        # extend to the next space to avoid cutting a word
        if end < n:
            nxt = text.find(" ", end)
            if nxt != -1 and nxt - end < 40:
                end = nxt
        chunks.append(text[start:end].strip())
        if end >= n:
            break
        start = end - overlap
    return [c for c in chunks if c]
