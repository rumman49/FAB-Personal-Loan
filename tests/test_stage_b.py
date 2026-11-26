"""Stage B building blocks: chunkers and figure-level scoring. (The full run takes about a minute and is run by hand: python -m fab.stage_b.)"""
import pytest

from fab import config
from fab.facts import build_rows
from fab.stage_b import chunk_cell, chunk_row, covers, load, squash, table_rows

pytestmark = pytest.mark.skipif(not (config.DATA_DIR / "extraction" / "tables.json").exists(), reason="run python -m fab.extract first")


@pytest.fixture(scope="module")
def data():
    pages, rows = load()
    facts = build_rows()
    for f in facts:
        f["_sq"] = squash(f["source_text"])
    return pages, rows, facts


def test_fee_table_rows_keep_label_and_value_together(data):
    _, rows, _ = data
    fee = {r["row_label"].rstrip(" ."): r["cells"][0]["text"] for r in rows if r["page"] == 5}
    assert len(fee) == 7
    assert "262.5" in fee["Loan rescheduling fee"]
    assert "525" in fee["Processing fee"] and "2,625" in fee["Processing fee"]


def test_header_rows_are_not_chunked(data):
    _, rows, _ = data
    labels = [r["row_label"] for r in table_rows(rows)]
    assert "Personal Loan" not in labels
    assert not any("Approved List" in c["text"] for r in table_rows(rows) for c in r["cells"])


def test_every_product_fact_is_held_whole_by_a_cell_of_its_own_product(data):
    pages, rows, facts = data
    chunks = chunk_cell(pages, rows)
    missing = [f["fact_id"] for f in facts if not any(covers(c, f) for c in chunks)]
    assert not missing, missing


def test_product_check_stops_credit_to_the_wrong_column(data):
    pages, rows, facts = data
    p2_min_period = next(f for f in facts if f["product_id"] == "P2" and f["fact_name"] == "minimum_loan_period")
    cells = [c for c in chunk_cell(pages, rows) if c["products"] and c["products"] == {"P1"} and "Loan period" in c["text"]]
    assert cells and not any(covers(c, p2_min_period) for c in cells)       # same words, wrong product: no credit
    assert any(covers(c, p2_min_period) for c in chunk_cell(pages, rows) if c["products"] == {"P2"})


def test_row_chunker_holds_every_fact(data):
    pages, rows, facts = data
    chunks = chunk_row(pages, rows)
    assert all(any(covers(c, f) for c in chunks) for f in facts)
