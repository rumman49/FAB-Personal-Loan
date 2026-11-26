"""Milestone 2, step 1: extract the six PDF pages, keeping page numbers, table rows and product columns.

Run:  python -m fab.extract        (writes data/extraction/pages.jsonl and data/extraction/tables.json)

Why not trust PyMuPDF's table grid directly: on pages 1-3 its grid has merged and empty columns, so "column 3" is not
"product 3". Instead each cell is given to a product by where it sits on the page (its horizontal span against the five
header columns). A cell that spans several columns (for example the insurance text) is given to every product it covers.

Everything written here is machine extraction: extraction_status = UNVERIFIED, review_status = PENDING.
"""
from __future__ import annotations

import json
from collections import defaultdict

import pymupdf

from . import config

# Five product columns of the KFS, left to right. IDs are PROPOSED names; the link to the question dataset's two product
# labels is PENDING (owner decision) and is deliberately not made here.
PRODUCTS = [
    ("P1", "Salary Transfer Loan (fresh, buyout or top-up) for UAE Nationals and expatriates"),
    ("P2", "Salary Transfer Loan (fresh, buyout or top-up) for UAE Nationals and expatriates - Employer not on Approved List"),
    ("P3", "New to Country/ Employment Loans"),
    ("P4", "Rental Assignment Loan"),
    ("P5", "Fixed Deposit Loan"),
]
# Left/right edge (PDF points) of each product column, read from the header row's ruling lines on page 1; checked in tests.
BANDS = [(157.0, 291.0), (291.0, 405.0), (405.0, 518.0), (518.0, 638.0), (638.0, 765.0)]
LABEL_BAND = (0.0, 157.0)
TABLE_PAGES = (1, 2, 3)          # pages with the five-column table
STATUS = {"extraction_status": "UNVERIFIED", "review_status": "PENDING"}


def products_covered(x0: float, x1: float) -> list[str]:
    """Products whose column the cell overlaps by more than half of that column's width."""
    out = []
    for (pid, _), (b0, b1) in zip(PRODUCTS, BANDS):
        overlap = min(x1, b1) - max(x0, b0)
        if overlap > 0.5 * (b1 - b0):
            out.append(pid)
    return out


def clean(text: str) -> str:
    """Join lines. PyMuPDF splits the AED symbol onto its own line as 'AED\\n'; keep the characters, just normalise spaces."""
    return " ".join(text.split())


def extract_pages(doc) -> list[dict]:
    pages = []
    for i, page in enumerate(doc, 1):
        blocks = [dict(bbox=[round(v, 1) for v in b[:4]], text=clean(b[4]))
                  for b in page.get_text("blocks") if b[6] == 0 and clean(b[4])]
        pages.append(dict(page=i, width=page.rect.width, height=page.rect.height,
                          text=page.get_text("text"), blocks=blocks))
    return pages


def extract_five_column_rows(page) -> list[dict]:
    """Rows of the five-column table on one page, each cell tied to the products it sits under."""
    finder = page.find_tables()
    if not finder.tables:
        return []
    table = finder.tables[0]
    rows = defaultdict(list)
    for cell in table.cells:                       # (x0, y0, x1, y1)
        if cell is None:
            continue
        rows[round(cell[1])].append(cell)
    out = []
    for top in sorted(rows):
        cells = sorted(rows[top], key=lambda c: c[0])
        label, items = "", []
        for c in cells:
            text = clean(page.get_text("text", clip=pymupdf.Rect(c)))
            if not text:
                continue
            if c[2] <= LABEL_BAND[1] + 1:
                label = text
            else:
                prods = products_covered(c[0], c[2])
                if prods:
                    items.append(dict(products=prods, text=text, bbox=[round(v, 1) for v in c]))
        if items or label:
            out.append(dict(row_y=top, row_label=label, cells=items))
    return out


def extract_fee_rows(page) -> list[dict]:
    """Page 5: the fees table has two columns (fee name, text) and no product columns, so its rows are tagged ALL (document-wide)."""
    finder = page.find_tables()
    if not finder.tables:
        return []
    rows = defaultdict(list)
    for cell in finder.tables[0].cells:
        if cell is not None:
            rows[round(cell[1])].append(cell)
    out = []
    for top in sorted(rows):
        label, value = "", []
        for c in sorted(rows[top], key=lambda c: c[0]):
            text = clean(page.get_text("text", clip=pymupdf.Rect(c)))
            if not text or (c[0] <= 30 and c[2] >= 700):          # empty cell, or a full-width cell such as the section title
                continue
            if c[2] <= 200:
                label = text
            else:
                value.append(dict(products=["ALL"], text=text, bbox=[round(v, 1) for v in c]))
        if label and value:
            out.append(dict(row_y=top, row_label=label, cells=value))
    return out


def extract_all(pdf_path=None) -> dict:
    sha = config.verify_pdf(pdf_path)               # stop at once if the PDF is not the expected file
    with pymupdf.open(pdf_path or config.PDF_PATH) as doc:
        assert doc.page_count == config.EXPECTED_PAGES
        pages = extract_pages(doc)
        tables = []
        for pno in TABLE_PAGES:
            for r in extract_five_column_rows(doc[pno - 1]):
                tables.append(dict(table_id=f"T-P{pno}", page=pno, **r))
        tables += [dict(table_id="T-P5", page=5, **r) for r in extract_fee_rows(doc[4])]
        # page 4 (three illustrations) and page 6 (notes) are read as text blocks
    meta = dict(document_id=config.DOC_ID, document_version=config.DOC_VERSION, source_hash=sha,
                extraction_method="pymupdf-1.x find_tables+cell clip, product by x-position",
                products=[dict(product_id=p, name=n) for p, n in PRODUCTS], **STATUS)
    return dict(meta=meta, pages=pages, table_rows=tables)


def main() -> None:
    result = extract_all()
    out = config.DATA_DIR / "extraction"
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "pages.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for p in result["pages"]:
            fh.write(json.dumps(dict(result["meta"] | p), ensure_ascii=False) + "\n")
    with open(out / "tables.json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(dict(meta=result["meta"], rows=result["table_rows"]), fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    config.verify_pdf()                              # and check again afterwards (criterion A1: before and after)
    print(f"pages: {len(result['pages'])}, five-column table rows: {len(result['table_rows'])}; PDF checksum verified before and after")


if __name__ == "__main__":
    main()
