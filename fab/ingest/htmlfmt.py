"""HTML (standard library parser). h1-h6 give the section path (h1/h2 start a new ordinal section), p/li/div text becomes blocks, table/tr/th/td become table rows.
script, style, nav, header, footer and aside content is ignored."""
from __future__ import annotations

from html.parser import HTMLParser

from . import IngestError, clean, decode_text, page_shape

_SKIP = {"script", "style", "nav", "header", "footer", "aside", "noscript", "svg"}
_BLOCK = {"p", "li", "div", "section", "article", "blockquote", "pre", "dd", "dt"}


class _P(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip = 0
        self.sections: list[dict] = [dict(title="Document", blocks=[], tables=[], text=[])]
        self.stack: list[tuple[int, str]] = []
        self.buf: list[str] = []
        self.head_lvl = 0
        self.head_buf: list[str] = []
        self.table: list[list[str]] | None = None
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.tcount = 0
        self.title = ""
        self.in_title = False

    @property
    def cur(self):
        return self.sections[-1]

    def _flush(self):
        t = clean(" ".join(self.buf))
        self.buf = []
        if t:
            self.cur["blocks"].append(dict(text=t, section=" > ".join(x for _, x in self.stack)))
            self.cur["text"].append(t)

    def handle_starttag(self, tag, attrs):
        if tag in _SKIP:
            self.skip += 1
            return
        if self.skip:
            return
        if tag == "title":
            self.in_title = True
        if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456":
            self._flush()
            self.head_lvl, self.head_buf = int(tag[1]), []
        elif tag == "table":
            self._flush()
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in _BLOCK and self.table is None:
            self._flush()
        elif tag == "br" and self.table is None:
            self.buf.append(" ")

    def handle_endtag(self, tag):
        if tag in _SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip:
            return
        if tag == "title":
            self.in_title = False
        if self.head_lvl and tag == f"h{self.head_lvl}":
            title = clean(" ".join(self.head_buf))
            lvl, self.head_lvl = self.head_lvl, 0
            if title:
                self.stack[:] = [x for x in self.stack if x[0] < lvl] + [(lvl, title)]
                if lvl <= 2:
                    if self.cur["blocks"] or self.cur["tables"] or len(self.sections) > 1:
                        self.sections.append(dict(title=title, blocks=[], tables=[], text=[]))
                    else:
                        self.cur["title"] = title
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(clean(" ".join(self.cell)))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            if any(self.row):
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            if self.table:
                w = max(len(r) for r in self.table)
                rows = [r + [""] * (w - len(r)) for r in self.table]
                self.tcount += 1
                self.cur["tables"].append(dict(table_id=f"t{self.tcount}", section=" > ".join(x for _, x in self.stack), rows=rows))
                self.cur["text"].append(" ".join(" ".join(r) for r in rows))
            self.table = None
        elif tag in _BLOCK and self.table is None:
            self._flush()

    def handle_data(self, data):
        if self.skip:
            return
        if self.in_title:
            self.title += data
        elif self.head_lvl:
            self.head_buf.append(data)
        elif self.cell is not None:
            self.cell.append(data)
        elif self.table is None:
            self.buf.append(data)


def extract_html(path) -> dict:
    p = _P()
    p.feed(decode_text(open(path, "rb").read()))
    p._flush()
    pages = []
    for n, s in enumerate((s for s in p.sections if s["blocks"] or s["tables"]), 1):
        pages.append(page_shape(n, f"Section {n}: {s['title']}" if s["title"] != "Document" else f"Section {n}", "\n".join(s["text"]), s["blocks"], s["tables"]))
    if not pages:
        raise IngestError("no_text", "The HTML file has no readable text.", 422)
    return dict(format="html", method="html.parser", pages=pages, warnings=[], ocr_pages=[], title=clean(p.title) or None)
