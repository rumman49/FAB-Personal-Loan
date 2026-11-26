"""XLSX (openpyxl) and CSV (standard library). A sheet or a CSV file is ONE ordinal section ("page") holding ONE table: the first non-empty row is the header, every other
row is a table row. Cell values are read as displayed text (formulas are read as their cached values); a sheet with merged or empty header cells keeps what is there."""
from __future__ import annotations

import csv
import io

from . import IngestError, clean, decode_text, page_shape

MAX_ROWS = 20000


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return clean(v)


def _table(rows: list[list[str]], tid: str, section: str) -> dict:
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    return dict(table_id=tid, section=section, rows=rows)


def extract_xlsx(path) -> dict:
    try:
        import openpyxl
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise IngestError("unreadable_xlsx", f"The XLSX file could not be read ({type(e).__name__}).", 422) from None
    pages, warnings = [], []
    try:
        for ws in wb.worksheets:
            rows = []
            for i, r in enumerate(ws.iter_rows(values_only=True)):
                if i >= MAX_ROWS:
                    warnings.append(f"sheet {ws.title!r}: only the first {MAX_ROWS} rows were read")
                    break
                vals = [_fmt(v) for v in r]
                if any(vals):
                    rows.append(vals)
            if not rows:
                warnings.append(f"sheet {ws.title!r} is empty and was skipped")
                continue
            n = len(pages) + 1
            t = _table(rows, f"s{n}", f"Sheet {ws.title}")
            pages.append(page_shape(n, f"Sheet {ws.title}", "\n".join(" | ".join(r) for r in t["rows"]), [], [t]))
    finally:
        wb.close()
    if not pages:
        raise IngestError("no_text", "The workbook has no data.", 422)
    return dict(format="xlsx", method="openpyxl", pages=pages, warnings=warnings, ocr_pages=[], title=None)


def extract_csv(path) -> dict:
    text = decode_text(open(path, "rb").read())
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [[clean(c) for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    rows = [r for r in rows if any(r)][:MAX_ROWS]
    if not rows:
        raise IngestError("no_text", "The CSV file has no data.", 422)
    t = _table(rows, "c1", "CSV data")
    return dict(format="csv", method="csv", pages=[page_shape(1, "CSV data", "\n".join(" | ".join(r) for r in t["rows"]), [], [t])], warnings=[], ocr_pages=[], title=None)
