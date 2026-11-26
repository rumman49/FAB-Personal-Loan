"""Hierarchical, table-aware chunking (generic-2; ADR-0001 and ADR-0004).

PARENT = what the answer model reads and what is cited:
  table row       the whole row, every column kept together with its column header:  "Annual fee: Classic: AED 300 | Gold: AED 600 | Platinum: AED 1,200"
  text paragraph  consecutive paragraphs of the same section up to about 150 words
CHILD = what is embedded and BM25-indexed (small, precise), with its context in front:
  table cell      "section | row label | column header: value"      (one per cell, so a figure is findable on its own and still knows its row and column)
  text window     "section | two or three sentences"
Every child points at its parent and carries the document id, version, effective date, page or locator, section path, table id, row label, column header and OCR flag.
Nothing is summarised or rewritten: parent text is the extracted text.
"""
from __future__ import annotations

import re

from . import clean

CHUNKER_VERSION = "generic-2"
MAX_PARENT_WORDS = 150
WINDOW_WORDS = 60
_GENERIC_COLUMNS = frozenset("fee fees amount rate rates description notes note conditions condition type value details date year month total service item name price "
                             "tier limit limits charge charges cost minimum maximum min max period term terms remarks comments".split())
_SENT = re.compile(r"(?<=[.!?؟।])\s+")


def _is_number(s: str) -> bool:
    """A value cell: digits make up at least 40% of its letters and digits ("AED 300", "1.5 GB", "09:00-17:00", "3.25%"). Words like "Classic" are not."""
    core = re.sub(r"[\W_]+", "", s or "")
    return bool(core) and sum(c.isdigit() for c in core) >= 0.4 * len(core)


def looks_like_header(row: list[str]) -> bool:
    cells = [c for c in row if c]
    return len(cells) >= 2 and sum(1 for c in cells if _is_number(c)) <= len(cells) // 3 and len(set(cells)) == len(cells)


def _words(s: str) -> int:
    return len(s.split())


def build_chunks(doc: dict, extracted: dict) -> tuple[list[dict], dict[str, dict]]:
    """doc = {document_id, version, family, effective_date, title}. Returns (children, parents by id)."""
    did = doc["document_id"]
    base = dict(document_id=did, version=doc.get("version"), family=doc.get("family"), effective_date=doc.get("effective_date"))
    children: list[dict] = []
    parents: dict[str, dict] = {}
    n_child = [0]

    def add_parent(pid, text, page, locator, section, kind, row_label="", ocr=False, products=()):
        parents[pid] = dict(parent_id=pid, text=text, page=page, locator=locator, section=section, row_label=row_label, kind=kind, ocr=ocr, products=list(products),
                            document_title=doc.get("title"), **base)

    def add_child(pid, text, page, locator, section, kind, table_id=None, row_label="", column=None, products=(), ocr=False):
        n_child[0] += 1
        children.append(dict(chunk_id=f"{did}:c{n_child[0]:05d}", parent_id=pid, page=page, locator=locator, section=section, kind=kind, table_id=table_id, row_label=row_label,
                             column=column, products=list(products), text=text, ocr=ocr, **base))

    for pg in extracted["pages"]:
        page, loc, ocr = pg["page"], pg["locator"], bool(pg.get("ocr"))
        # ---------------- tables: one parent per row, one child per cell
        for t in pg["tables"]:
            rows = [[clean(c) for c in r] for r in t["rows"]]
            if not rows:
                continue
            header = rows[0] if len(rows) >= 2 and looks_like_header(rows[0]) else None
            body = rows[1:] if header else rows
            width = max(len(r) for r in rows)
            sec = t.get("section") or ""
            product_cols = header is not None and width >= 3
            for r_i, row in enumerate(body, 1):
                row = row + [""] * (width - len(row))
                label = row[0] if (header or width > 1) else ""
                if header:
                    parts = [f"{h}: {v}" if h and v else v for h, v in zip(header[1:], row[1:]) if v]
                    ptext = f"{label}: " + " | ".join(parts) if parts else label
                else:
                    ptext = " | ".join(v for v in row if v)
                if not clean(ptext):
                    continue
                pid = f"{did}:{t['table_id']}:r{r_i}"
                rloc = f"{loc}, table row {r_i + (1 if header else 0)}" + (f" ({label})" if label else "")
                add_parent(pid, ptext, page, rloc, sec, "table_row", label, ocr)
                made = False
                if header and width >= 2:
                    for h, v in zip(header[1:], row[1:]):
                        if v:
                            prod = [h.lower()] if product_cols and h and h.lower() not in _GENERIC_COLUMNS else []
                            add_child(pid, " | ".join(x for x in (sec, label, f"{h}: {v}" if h else v) if x), page, rloc, sec, "table_cell", t["table_id"], label, h, prod, ocr)
                            made = True
                if not made:
                    add_child(pid, " | ".join(x for x in (sec, ptext) if x), page, rloc, sec, "table_row", t["table_id"], label, None, (), ocr)
        # ---------------- text: paragraphs grouped per section into parents, sentence windows as children
        groups: list[tuple[str, list[str]]] = []
        for b in pg["blocks"]:
            txt, sec = clean(b["text"]), b.get("section") or ""
            if not txt:
                continue
            if groups and groups[-1][0] == sec and _words(" ".join(groups[-1][1])) + _words(txt) <= MAX_PARENT_WORDS:
                groups[-1][1].append(txt)
            else:
                groups.append((sec, [txt]))
        for g_i, (sec, paras) in enumerate(groups, 1):
            ptext = " ".join(paras)
            for piece_i, piece in enumerate(_split_long(ptext), 1):
                pid = f"{did}:p{page}:g{g_i}" + (f".{piece_i}" if piece_i > 1 else "")
                add_parent(pid, piece, page, loc, sec, "text", "", ocr)
                sents = [s for s in _SENT.split(piece) if s.strip()]
                if _words(piece) <= WINDOW_WORDS + 20 or len(sents) <= 1:
                    add_child(pid, " | ".join(x for x in (sec, piece) if x), page, loc, sec, "text", None, "", None, (), ocr)
                else:
                    win: list[str] = []
                    for s in sents + [None]:
                        if s is None or (win and _words(" ".join(win)) + _words(s) > WINDOW_WORDS):
                            if win:
                                add_child(pid, " | ".join(x for x in (sec, " ".join(win)) if x), page, loc, sec, "text", None, "", None, (), ocr)
                            win = []
                        if s is not None:
                            win.append(s)
    return children, parents


def _split_long(text: str, limit: int = MAX_PARENT_WORDS * 2) -> list[str]:
    """A single huge paragraph is cut at sentence ends into parents of at most `limit` words (a parent must stay readable)."""
    if _words(text) <= limit:
        return [text]
    out, cur = [], []
    for s in _SENT.split(text):
        if cur and _words(" ".join(cur)) + _words(s) > limit:
            out.append(" ".join(cur))
            cur = []
        cur.append(s)
    if cur:
        out.append(" ".join(cur))
    return out


def known_columns(children: list[dict]) -> set[str]:
    """Product-like column headers of a document (used to detect a product named in a question)."""
    return {p for c in children for p in (c.get("products") or ())}
