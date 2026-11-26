"""Markdown and plain text. Markdown: ATX headings (# ..), pipe tables, paragraphs, lists. A level-1 or level-2 heading starts a new ordinal section.
Plain text has no structure: paragraphs separated by blank lines, grouped into sections of about 3,000 characters ("Part n")."""
from __future__ import annotations

import re

from . import IngestError, clean, decode_text, page_shape

_HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _cells(line: str) -> list[str]:
    return [clean(c) for c in line.strip().strip("|").split("|")]


def extract_text(path, fmt: str) -> dict:
    text = decode_text(open(path, "rb").read()).replace("\r\n", "\n")
    if not text.strip():
        raise IngestError("no_text", "The file is empty.", 422)
    return _markdown(text) if fmt == "md" else _plain(text)


def _plain(text: str) -> dict:
    paras = [clean(p) for p in re.split(r"\n\s*\n", text) if clean(p)]
    pages, buf, size = [], [], 0
    for p in paras + [None]:
        if p is None or (size + len(p) > 3000 and buf):
            n = len(pages) + 1
            pages.append(page_shape(n, f"Part {n}", "\n".join(buf), [dict(text=b, section="") for b in buf], []))
            buf, size = [], 0
        if p is not None:
            buf.append(p)
            size += len(p)
    return dict(format="txt", method="text", pages=pages, warnings=[], ocr_pages=[], title=None)


def _markdown(text: str) -> dict:
    lines = text.split("\n")
    sections: list[dict] = []
    stack: list[tuple[int, str]] = []

    def new(title):
        s = dict(title=title, blocks=[], tables=[], text=[])
        sections.append(s)
        return s

    cur = new("Document")
    para: list[str] = []
    tcount = 0

    def flush():
        nonlocal para
        if para:
            t = clean(" ".join(para))
            cur["blocks"].append(dict(text=t, section=" > ".join(x for _, x in stack)))
            cur["text"].append(t)
            para = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        m = _HEAD.match(ln)
        if m:
            flush()
            lvl, title = len(m.group(1)), clean(m.group(2))
            stack[:] = [x for x in stack if x[0] < lvl] + [(lvl, title)]
            if lvl <= 2 and (cur["blocks"] or cur["tables"] or len(sections) > 1):
                cur = new(title)
            elif lvl <= 2:
                cur["title"] = title
            i += 1
            continue
        if "|" in ln and i + 1 < len(lines) and _SEP.match(lines[i + 1]):
            flush()
            rows = [_cells(ln)]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            tcount += 1
            w = max(len(r) for r in rows)
            rows = [r + [""] * (w - len(r)) for r in rows]
            cur["tables"].append(dict(table_id=f"t{tcount}", section=" > ".join(x for _, x in stack), rows=rows))
            cur["text"].append(" ".join(" ".join(r) for r in rows))
            continue
        if not ln.strip():
            flush()
        else:
            para.append(re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", ln))
        i += 1
    flush()
    pages = []
    for n, s in enumerate((s for s in sections if s["blocks"] or s["tables"]), 1):
        pages.append(page_shape(n, f"Section {n}: {s['title']}" if s["title"] != "Document" else f"Section {n}", "\n".join(s["text"]), s["blocks"], s["tables"]))
    if not pages:
        raise IngestError("no_text", "The Markdown file has no text.", 422)
    return dict(format="md", method="markdown", pages=pages, warnings=[], ocr_pages=[], title=None)
