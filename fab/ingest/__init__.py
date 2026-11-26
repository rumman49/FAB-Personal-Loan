"""Multi-format ingestion (ADR-0004). Every extractor returns the same shape, so one chunker and one index serve every format:

  {format, method, pages:[{page, locator, text, blocks:[{text, section}], tables:[{table_id, section, rows:[[cell,...],...]}], ocr}], warnings, ocr_pages, title}

`page` is a real page for PDFs and an ordinal SECTION for formats without pages (DOCX, HTML, Markdown, TXT: by top-level heading; XLSX: one per sheet; CSV: one).
`locator` is the readable place a citation shows ("page 3", "Section 2: Fees", "Sheet Rates"). Headings become the section path of everything under them.
Nothing is silently skipped: pages without text, unreadable tables and OCR use are reported in `warnings`.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable

SUPPORTED = {".pdf": "pdf", ".docx": "docx", ".txt": "txt", ".md": "md", ".markdown": "md", ".html": "html", ".htm": "html", ".xlsx": "xlsx", ".csv": "csv"}
MAX_BYTES_TEXT = 25 * 1024 * 1024


class IngestError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def detect_format(filename: str, data: bytes) -> str:
    """Format by extension, confirmed by the first bytes (a renamed file is rejected, not misread)."""
    ext = Path(filename or "").suffix.lower()
    fmt = SUPPORTED.get(ext)
    if fmt is None:
        raise IngestError("unsupported_format", f"Unsupported file type '{ext or 'none'}'. Supported: {', '.join(sorted(set(SUPPORTED.values())))}.", 415)
    head = data.lstrip()[:8]
    if fmt == "pdf" and not data.lstrip()[:5] == b"%PDF-":
        raise IngestError("not_a_pdf", "The file does not start with %PDF-: it is not a PDF.", 415)
    if fmt in ("docx", "xlsx") and not data[:2] == b"PK":
        raise IngestError("bad_office_file", f"The file is not a valid {fmt.upper()} (it is not a zip container).", 415)
    if fmt in ("txt", "md", "html", "csv") and b"\x00" in data[:4096]:
        raise IngestError("binary_file", f"The file looks binary, not {fmt.upper()} text.", 415)
    del head
    return fmt


def decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1256", "cp1252"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return data.decode("utf-8", errors="replace")


def clean(s) -> str:
    return re.sub(r"\s+", " ", str(s if s is not None else "").replace(" ", " ")).strip()


def extract_any(path: str | os.PathLike, fmt: str | None = None, progress: Callable[[int, int], None] | None = None, ocr: bool = True) -> dict:
    path = Path(path)
    fmt = fmt or SUPPORTED.get(path.suffix.lower())
    if fmt == "pdf":
        from .pdf import extract_pdf_v2
        return extract_pdf_v2(path, progress, ocr)
    if fmt == "docx":
        from .docxfmt import extract_docx
        return extract_docx(path)
    if fmt == "xlsx":
        from .sheets import extract_xlsx
        return extract_xlsx(path)
    if fmt == "csv":
        from .sheets import extract_csv
        return extract_csv(path)
    if fmt in ("md", "txt"):
        from .textfmt import extract_text
        return extract_text(path, fmt)
    if fmt == "html":
        from .htmlfmt import extract_html
        return extract_html(path)
    raise IngestError("unsupported_format", f"No extractor for format {fmt!r}.", 415)


def page_shape(page: int, locator: str, text: str, blocks: list[dict], tables: list[dict], ocr: bool = False) -> dict:
    return dict(page=page, locator=locator, text=text, blocks=blocks, tables=tables, ocr=ocr)
