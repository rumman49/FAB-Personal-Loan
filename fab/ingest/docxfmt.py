"""DOCX extraction (python-docx). Body elements are read in document order. Paragraph styles "Title", "Heading 1..9" give the section path; a Heading 1 (or Title)
starts a new ordinal section ("page"). Tables keep their rows; merged cells are repeated by python-docx, so adjacent identical cells in a row are collapsed."""
from __future__ import annotations

import re

from . import IngestError, clean, page_shape


def _level(style: str) -> int | None:
    s = (style or "").lower()
    if s == "title":
        return 1
    m = re.match(r"heading\s*(\d)", s)
    return int(m.group(1)) if m else None


def extract_docx(path) -> dict:
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        d = docx.Document(str(path))
    except Exception as e:  # noqa: BLE001
        raise IngestError("unreadable_docx", f"The DOCX file could not be read ({type(e).__name__}).", 422) from None
    sections: list[dict] = []
    stack: list[tuple[int, str]] = []
    cur = None
    tcount = 0

    def new_section(title: str):
        nonlocal cur
        cur = dict(title=title, blocks=[], tables=[], text=[])
        sections.append(cur)

    new_section("Document")
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(el, d)
            txt = clean(p.text)
            if not txt:
                continue
            lvl = _level(p.style.name if p.style is not None else "")
            if lvl:
                stack[:] = [x for x in stack if x[0] < lvl] + [(lvl, txt)]
                if lvl <= 2:                                  # same rule as Markdown: a level 1 or 2 heading starts a new ordinal section
                    if cur["blocks"] or cur["tables"]:
                        new_section(txt)
                    else:
                        cur["title"] = txt
                continue
            cur["blocks"].append(dict(text=txt, section=" > ".join(t for _, t in stack)))
            cur["text"].append(txt)
        elif tag == "tbl":
            t = Table(el, d)
            rows = []
            for r in t.rows:
                cells = []
                for c in r.cells:
                    v = clean(c.text)
                    if not cells or v != cells[-1] or not v:
                        cells.append(v)
                if any(cells):
                    rows.append(cells)
            if rows:
                tcount += 1
                cur["tables"].append(dict(table_id=f"t{tcount}", section=" > ".join(t for _, t in stack), rows=rows))
                cur["text"].append(" ".join(" ".join(r) for r in rows))
    pages = []
    for i, s in enumerate((s for s in sections if s["blocks"] or s["tables"]), 1):
        pages.append(page_shape(i, f"Section {i}: {s['title']}" if s["title"] != "Document" else f"Section {i}", "\n".join(s["text"]), s["blocks"], s["tables"]))
    if not pages:
        raise IngestError("no_text", "The DOCX file has no text.", 422)
    return dict(format="docx", method="python-docx", pages=pages, warnings=[], ocr_pages=[], title=d.core_properties.title or None)
