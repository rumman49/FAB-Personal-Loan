"""Generic PDF extraction and chunking for UPLOADED documents (the KFS keeps its own, product-column-aware extraction in fab/extract.py).

Extraction keeps what a reader needs to cite: page numbers, text blocks with positions, and tables as rows of cells with their position.
Chunking is deliberately plain and PRELIMINARY: it has NOT been benchmarked (the Stage B/C benchmark covered only the KFS). It follows the table-aware
idea that did best on the KFS: a table row is one chunk with its column headers in front, running text is split into paragraph-sized chunks.
Scanned pages (no text layer) are reported, not silently skipped; there is no OCR.
"""
from __future__ import annotations

import re
from typing import Callable

import pymupdf

from .registry import LibraryError

EXTRACTION_VERSION = "generic-2"      # multi-format extractors (fab/ingest), OCR for scanned pages, heading paths
CHUNKER_VERSION = "generic-2"        # hierarchical table-aware parent-child chunks (fab/ingest/chunker.py); older documents are reported STALE
MAX_WORDS = 180          # longest text chunk
MIN_WORDS = 25           # shorter blocks are merged with their neighbours
MAX_PAGES = 300


def clean(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").replace(" ", " ").replace(" ", " ")).strip()


def _inside(box, tables) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(t[0] <= cx <= t[2] and t[1] <= cy <= t[3] for t in tables)


def open_pdf(path=None, data: bytes | None = None) -> pymupdf.Document:
    """Open from a file path, or from bytes in memory (used to validate an upload before anything is written to disk)."""
    try:
        doc = pymupdf.open(stream=data, filetype="pdf") if data is not None else pymupdf.open(path)
    except Exception:
        raise LibraryError("unreadable_pdf", "The file could not be opened as a PDF.", 422) from None
    if doc.needs_pass or doc.is_encrypted:
        doc.close()
        raise LibraryError("encrypted_pdf", "The PDF is password protected. Upload an unprotected copy.", 422)
    if doc.page_count == 0:
        doc.close()
        raise LibraryError("empty_pdf", "The PDF has no pages.", 422)
    if doc.page_count > MAX_PAGES:
        n = doc.page_count
        doc.close()
        raise LibraryError("too_many_pages", f"The PDF has {n} pages; the limit is {MAX_PAGES}.", 413)
    return doc


def extract_pdf(path, progress: Callable[[int, int], None] | None = None) -> dict:
    """pages: [{page, text, blocks:[{bbox,text}], tables:[{table_id,bbox,rows}]}]; plus warnings and the list of pages with no text."""
    doc = open_pdf(path)
    pages, warnings, no_text = [], [], []
    try:
        for i, page in enumerate(doc, 1):
            tables = []
            try:
                found = page.find_tables().tables
            except Exception as e:  # noqa: BLE001  (a page whose table detection fails still keeps its text)
                found = []
                warnings.append(f"page {i}: table detection failed ({type(e).__name__}); its text was still extracted")
            for n, t in enumerate(found, 1):
                rows = [[clean(c) for c in r] for r in t.extract()]
                rows = [r for r in rows if any(r)]
                if rows:
                    tables.append(dict(table_id=f"p{i}-t{n}", bbox=[round(v, 1) for v in t.bbox], rows=rows))
            boxes = [t["bbox"] for t in tables]
            blocks = [dict(bbox=[round(v, 1) for v in b[:4]], text=clean(b[4])) for b in page.get_text("blocks")
                      if b[6] == 0 and clean(b[4]) and not _inside(b[:4], boxes)]
            text = page.get_text("text")
            if not clean(text):
                no_text.append(i)
            pages.append(dict(page=i, text=text, blocks=blocks, tables=tables))
            if progress:
                progress(i, doc.page_count)
    finally:
        doc.close()
    if no_text:
        warnings.append(f"no text layer on page(s) {no_text}: scanned or image-only pages. OCR is not supported, so those pages cannot be searched")
    if len(no_text) == len(pages):
        raise LibraryError("no_text", "The PDF has no extractable text (it looks scanned). OCR is not supported.", 422)
    return dict(pages=pages, warnings=warnings, no_text_pages=no_text)


def _table_chunks(doc_id: str, page: int, t: dict, counter: list[int]) -> list[dict]:
    rows = t["rows"]
    header = rows[0] if len(rows) > 1 else None
    body = rows[1:] if header else rows
    out = []
    for r_i, r in enumerate(body, 1):
        if header and len(header) == len(r):
            text = " | ".join(f"{h}: {v}" if h and v else (v or h) for h, v in zip(header, r) if h or v)
        else:
            text = " | ".join(v for v in r if v)
        if text:
            counter[0] += 1
            out.append(dict(chunk_id=f"{doc_id}:c{counter[0]:04d}", document_id=doc_id, page=page, kind="table_row", table_id=t["table_id"],
                            row_index=r_i, text=text, bbox=t["bbox"]))
    return out


def make_chunks(doc_id: str, pages: list[dict]) -> list[dict]:
    chunks: list[dict] = []
    counter = [0]
    for p in pages:
        for t in p["tables"]:
            chunks += _table_chunks(doc_id, p["page"], t, counter)
        buf, words = [], 0

        def flush():
            nonlocal buf, words
            if buf:
                text = " ".join(b["text"] for b in buf)
                toks = text.split()
                for s in range(0, len(toks), MAX_WORDS):
                    counter[0] += 1
                    chunks.append(dict(chunk_id=f"{doc_id}:c{counter[0]:04d}", document_id=doc_id, page=p["page"], kind="text", table_id=None,
                                       row_index=None, text=" ".join(toks[s:s + MAX_WORDS]), bbox=buf[0]["bbox"]))
            buf, words = [], 0
        for b in p["blocks"]:
            buf.append(b)
            words += len(b["text"].split())
            if words >= MIN_WORDS:
                flush()
        flush()
    return chunks
