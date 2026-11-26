"""PDF extraction v2: the existing table-aware extractor (fab/library/extract.py) plus heading detection and OCR for pages with no text layer."""
from __future__ import annotations

import re
from statistics import median
from typing import Callable

import pymupdf

from . import IngestError, clean, page_shape
from .ocr import OcrUnavailable, ocr_page_png

OCR_DPI = 200


def _headings(doc: pymupdf.Document) -> dict[int, list[tuple[float, str, int]]]:
    """Per page: [(y, heading text, level)] for short, larger or bold lines. Level 1 = largest. A heuristic: no PDF outline is trusted."""
    sizes: list[float] = []
    lines: list[tuple[int, float, float, str, bool]] = []
    for pno, page in enumerate(doc, 1):
        try:
            d = page.get_text("dict")
        except Exception:  # noqa: BLE001
            continue
        for b in d.get("blocks", []):
            for ln in b.get("lines", []):
                spans = [s for s in ln.get("spans", []) if clean(s.get("text"))]
                if not spans:
                    continue
                txt = clean(" ".join(s["text"] for s in spans))
                size = max(s["size"] for s in spans)
                bold = all((s.get("flags", 0) & 16) or "bold" in s.get("font", "").lower() for s in spans)
                lines.append((pno, ln["bbox"][1], size, txt, bool(bold)))
                sizes += [s["size"] for s in spans for _ in range(len(s["text"]))]
    if not sizes:
        return {}
    body = median(sizes)
    big = sorted({round(s, 1) for _, _, s, t, _ in lines if s >= body * 1.18 and len(t) <= 90})
    out: dict[int, list[tuple[float, str, int]]] = {}
    for pno, y, size, txt, bold in lines:
        is_big = size >= body * 1.18 and len(txt) <= 90 and not txt.endswith((".", ",", ";"))
        is_bold_short = bold and len(txt) <= 60 and size >= body * 0.98 and not txt.endswith((".", ",", ";")) and not re.search(r"\d{3,}", txt)
        if is_big or is_bold_short:
            level = 1 + (len(big) - 1 - big.index(round(size, 1)) if round(size, 1) in big else len(big))
            out.setdefault(pno, []).append((y, txt, min(level, 4)))
    return out


def extract_pdf_v2(path, progress: Callable[[int, int], None] | None = None, ocr: bool = True) -> dict:
    from ..library.extract import extract_pdf            # the existing, tested table-aware extractor
    from ..library.registry import LibraryError
    try:
        base = extract_pdf(path, progress)
    except LibraryError as e:
        if e.code != "no_text":
            raise IngestError(e.code, e.message, e.status) from None
        base = None
    doc = pymupdf.open(path)
    try:
        if base is None:                                  # every page is an image: build empty page records, OCR fills them below
            base = dict(pages=[dict(page=i, text="", blocks=[], tables=[]) for i in range(1, doc.page_count + 1)], warnings=[], no_text_pages=list(range(1, doc.page_count + 1)))
        heads = _headings(doc)
        pages, warnings, ocr_pages, engine_used = [], list(base["warnings"]), [], None
        warnings = [w for w in warnings if not w.startswith("no text layer")]
        stack: list[tuple[int, str]] = []
        for p in base["pages"]:
            n = p["page"]
            is_ocr = False
            text, blocks, tables = p["text"], p["blocks"], p["tables"]
            if not clean(text) and not tables:
                if not ocr:
                    warnings.append(f"page {n}: no text layer (scanned); OCR is switched off")
                else:
                    try:
                        png = doc[n - 1].get_pixmap(dpi=OCR_DPI).tobytes("png")
                        text, engine_used = ocr_page_png(png)
                        is_ocr = True
                        ocr_pages.append(n)
                        blocks = [dict(bbox=None, text=clean(t)) for t in re.split(r"\n\s*\n|\n", text) if clean(t)]
                        # merge OCR lines into paragraph-sized blocks
                        merged, buf = [], []
                        for b in blocks:
                            buf.append(b["text"])
                            if sum(len(x) for x in buf) > 350:
                                merged.append(dict(bbox=None, text=" ".join(buf)))
                                buf = []
                        if buf:
                            merged.append(dict(bbox=None, text=" ".join(buf)))
                        blocks = merged
                    except OcrUnavailable as e:
                        warnings.append(f"page {n}: no text layer (scanned) and OCR is unavailable: {e}")
            # attach headings: a block takes the heading path in force at its position; headings on the page update the stack
            hs = sorted(heads.get(n, []))
            out_blocks = []
            for b in blocks:
                y = b["bbox"][1] if b.get("bbox") else 0
                while hs and hs[0][0] <= y + 1:
                    _, htxt, lvl = hs.pop(0)
                    stack[:] = [x for x in stack if x[0] < lvl] + [(lvl, htxt)]
                    if clean(b["text"]) == htxt:
                        break
                if b.get("bbox") and any(clean(b["text"]) == t for _, t, _ in heads.get(n, [])):
                    continue                                    # the heading line itself is not a paragraph
                out_blocks.append(dict(text=b["text"], section=" > ".join(t for _, t in stack)))
            for _, htxt, lvl in hs:
                stack[:] = [x for x in stack if x[0] < lvl] + [(lvl, htxt)]
            section = " > ".join(t for _, t in stack)
            ptables = [dict(table_id=t["table_id"], section=section, rows=t["rows"]) for t in tables]
            pages.append(page_shape(n, f"page {n}", text, out_blocks, ptables, is_ocr))
        if ocr_pages:
            warnings.append(f"OCR ({engine_used}) was used for page(s) {ocr_pages}: figures read by OCR can be misread; check them against the original")
        if not any(clean(p["text"]) or p["tables"] for p in pages):
            raise IngestError("no_text", "The PDF has no readable text. It looks scanned and OCR could not read it (" + "; ".join(warnings[-1:]) + ").", 422)
        return dict(format="pdf", method="pymupdf" + (f"+ocr:{engine_used}" if ocr_pages else ""), pages=pages, warnings=warnings, ocr_pages=ocr_pages, title=None)
    finally:
        doc.close()
