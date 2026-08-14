"""
Module 3 (RAG part 1) — Consultant Document Ingester.

Reads consultant-uploaded documents in any common format and emits a list of
plain-text passages that the Enricher can search over. The SPEC mandates
support for PDF, DOCX, XLSX, CSV, HTML, JSON, and YAML.

This module does no semantic ranking — it is purely an I/O adapter. Ranking,
filtering, and merging happen in ``enricher.py``.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List

import yaml
from bs4 import BeautifulSoup

from ..config import settings
from ..utils.logger import get_logger


log = get_logger("doc_ingester")


@dataclass
class Passage:
    source_file: str
    section: str
    text: str


# Centralise extension handling.
_SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".csv", ".html", ".htm", ".json", ".yaml", ".yml", ".txt", ".md"}


class DocIngester:

    def __init__(self, docs_dir: Path = None) -> None:
        self.docs_dir = docs_dir or settings.docs_path

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------
    def ingest_all(self) -> List[Passage]:
        passages: List[Passage] = []
        if not self.docs_dir.exists():
            log.info("Docs directory %s does not exist; returning no passages.", self.docs_dir)
            return []
        for path in sorted(self.docs_dir.rglob("*")):
            if path.is_file() and path.suffix.lower() in _SUPPORTED_EXTENSIONS:
                try:
                    passages.extend(self.ingest_file(path))
                except Exception as exc:    # noqa: BLE001
                    log.warning("Failed to ingest %s: %s", path, exc)
        log.info("Ingested %d passages from %s", len(passages), self.docs_dir)
        return passages

    def ingest_file(self, path: Path) -> List[Passage]:
        suffix = path.suffix.lower()
        if suffix == ".pdf":
            return list(self._ingest_pdf(path))
        if suffix == ".docx":
            return list(self._ingest_docx(path))
        if suffix == ".xlsx":
            return list(self._ingest_xlsx(path))
        if suffix == ".csv":
            return list(self._ingest_csv(path))
        if suffix in (".html", ".htm"):
            return list(self._ingest_html(path))
        if suffix == ".json":
            return list(self._ingest_json(path))
        if suffix in (".yaml", ".yml"):
            return list(self._ingest_yaml(path))
        if suffix in (".txt", ".md"):
            return list(self._ingest_text(path))
        log.warning("No ingester for %s", path)
        return []

    # ------------------------------------------------------------------
    # Format-specific readers
    # ------------------------------------------------------------------
    def _ingest_pdf(self, path: Path) -> Iterable[Passage]:
        # Use pdfplumber for layout-aware extraction, fall back to pypdf.
        try:
            import pdfplumber                       # type: ignore
            with pdfplumber.open(path) as pdf:
                for i, page in enumerate(pdf.pages, start=1):
                    text = page.extract_text() or ""
                    if text.strip():
                        yield Passage(str(path), f"page {i}", text)
        except Exception as exc:    # noqa: BLE001
            log.warning("pdfplumber failed on %s (%s); falling back to pypdf.", path, exc)
            import pypdf                            # type: ignore
            reader = pypdf.PdfReader(str(path))
            for i, page in enumerate(reader.pages, start=1):
                text = page.extract_text() or ""
                if text.strip():
                    yield Passage(str(path), f"page {i}", text)

    def _ingest_docx(self, path: Path) -> Iterable[Passage]:
        from docx import Document                   # type: ignore
        doc = Document(str(path))
        # Paragraphs grouped under their preceding heading.
        current_section = "body"
        buffer: List[str] = []
        for p in doc.paragraphs:
            text = p.text.strip()
            if not text:
                continue
            if p.style and p.style.name and p.style.name.startswith("Heading"):
                if buffer:
                    yield Passage(str(path), current_section, "\n".join(buffer))
                    buffer = []
                current_section = text
            else:
                buffer.append(text)
        if buffer:
            yield Passage(str(path), current_section, "\n".join(buffer))

    def _ingest_xlsx(self, path: Path) -> Iterable[Passage]:
        from openpyxl import load_workbook          # type: ignore
        wb = load_workbook(str(path), data_only=True, read_only=True)
        for sheet_name in wb.sheetnames:
            sheet = wb[sheet_name]
            rows: List[str] = []
            for row in sheet.iter_rows(values_only=True):
                row_str = " | ".join("" if v is None else str(v) for v in row)
                if row_str.strip():
                    rows.append(row_str)
            if rows:
                yield Passage(str(path), f"sheet {sheet_name}", "\n".join(rows))

    def _ingest_csv(self, path: Path) -> Iterable[Passage]:
        with path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))
        if rows:
            text = "\n".join(" | ".join(row) for row in rows)
            yield Passage(str(path), "csv", text)

    def _ingest_html(self, path: Path) -> Iterable[Passage]:
        soup = BeautifulSoup(path.read_text(encoding="utf-8", errors="ignore"), "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
        cleaned = "\n".join(line.strip() for line in text.splitlines() if line.strip())
        if cleaned:
            yield Passage(str(path), "html", cleaned)

    def _ingest_json(self, path: Path) -> Iterable[Passage]:
        data = json.loads(path.read_text(encoding="utf-8"))
        yield Passage(str(path), "json", json.dumps(data, indent=2))

    def _ingest_yaml(self, path: Path) -> Iterable[Passage]:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        yield Passage(str(path), "yaml", yaml.safe_dump(data, sort_keys=False))

    def _ingest_text(self, path: Path) -> Iterable[Passage]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        if text.strip():
            yield Passage(str(path), path.suffix.lstrip("."), text)
