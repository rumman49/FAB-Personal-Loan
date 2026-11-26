"""Milestone 2 checks. They do NOT verify the figures (that is the second person's job); they check mechanical things a
machine can prove: every quoted source text really is on its page, every row is marked UNVERIFIED/PENDING, product columns
are assigned correctly, and no number in the PDF is left without a fact row."""
import re

import pymupdf
import pytest

from fab import config
from fab.extract import extract_all
from fab.facts import COLUMNS, build_rows

pytestmark = pytest.mark.skipif(not config.PDF_PATH.exists(), reason="PDF not found; set FAB_PDF")


def squash(s: str) -> str:
    """Remove every space so PDF artefacts such as 'AE D 7,000' or 'AED\\n 5' still match the quoted text."""
    return re.sub(r"\s+", "", s).replace("’", "'")


@pytest.fixture(scope="module")
def pages():
    with pymupdf.open(config.PDF_PATH) as doc:
        return [squash(p.get_text("text")) for p in doc]


@pytest.fixture(scope="module")
def rows():
    return build_rows()


@pytest.fixture(scope="module")
def extraction():
    return extract_all()


def test_every_row_is_unverified_and_pending_with_no_reviewer(rows):
    for r in rows:
        assert r["extraction_status"] == "UNVERIFIED"
        assert r["review_status"] == "PENDING"
        assert r["reviewer"] == "" and r["reviewer_notes"] == ""


def test_schema_columns_and_ids(rows):
    assert all(set(r) == set(COLUMNS) for r in rows)
    ids = [r["fact_id"] for r in rows]
    assert len(ids) == len(set(ids))
    assert all(r["document_version"] == config.DOC_VERSION and r["source_hash"] == config.EXPECTED_SHA256 for r in rows)
    assert all(r["product_id"] in {"P1", "P2", "P3", "P4", "P5", "ALL", "ILLUSTRATION"} for r in rows)
    assert all(1 <= r["page_number"] <= 6 for r in rows)


def test_every_source_text_is_on_its_cited_page(rows, pages):
    missing = [(r["fact_id"], r["page_number"], r["source_text"]) for r in rows if squash(r["source_text"]) not in pages[r["page_number"] - 1]]
    assert not missing, missing


def test_every_numeric_value_appears_in_its_source_text(rows):
    bad = []
    for r in rows:
        v = r["value_numeric"]
        src = r["source_text"].replace(",", "")
        forms = {str(v), f"{v:.2f}", f"{v:g}"}
        if v in (5000000, 2000000):
            forms |= {"5 million", "2 million"}
        if v == 9:
            forms.add("nine")                        # the PDF writes "first nine months" in words
        if not any(f in src for f in forms):
            bad.append((r["fact_id"], v, r["source_text"]))
    assert not bad, bad


def test_starting_from_rates_are_never_presented_as_guaranteed(rows):
    starting = [r for r in rows if r["operator"] == "starting_from"]
    assert len(starting) == 7
    assert all("not guaranteed" in r["validity_scope"] for r in starting)


def test_illustration_rows_are_not_tied_to_a_product(rows):
    ill = [r for r in rows if r["fact_name"].startswith("illustration_")]
    assert ill and all(r["product_id"] == "ILLUSTRATION" and r["flag"] == "ILLUSTRATIVE_NOT_A_PRODUCT_RATE" for r in ill)
    assert not any(r["product_id"] == "ILLUSTRATION" for r in rows if not r["fact_name"].startswith("illustration_"))


def test_known_product_associations(rows):
    def get(pid, name, seg=""):
        return [r["value_numeric"] for r in rows if r["product_id"] == pid and r["fact_name"] == name and (not seg or r["customer_segment"] == seg)]
    assert get("P1", "fixed_interest_rate", "UAE Nationals") == [5.40]
    assert get("P2", "fixed_interest_rate", "UAE Nationals") == [8.99]
    assert get("P3", "fixed_interest_rate") == [12.75]
    assert get("P5", "fixed_interest_rate") == [4.74]
    assert get("P2", "maximum_loan_amount") == [500000]
    assert get("P3", "maximum_loan_amount") == [600000]
    assert get("P1", "minimum_salary") == [7000] and get("P2", "minimum_salary") == [10000] and get("P3", "minimum_salary") == [10000]
    assert get("P4", "minimum_salary") == [] and get("P5", "minimum_salary") == []
    assert sorted(get("P4", "variable_rate_margin_over_base_rate")) == [2, 3]
    assert [r["product_id"] for r in rows if r["fact_name"] == "maximum_loan_period" and r["value_numeric"] == 60] == ["P1", "P2", "P3"]


# ---- extraction: product columns by position ----------------------------------------------------
def test_extraction_has_six_pages_with_page_numbers_and_unverified_status(extraction):
    assert [p["page"] for p in extraction["pages"]] == [1, 2, 3, 4, 5, 6]
    assert extraction["meta"]["extraction_status"] == "UNVERIFIED" and extraction["meta"]["review_status"] == "PENDING"
    assert extraction["meta"]["source_hash"] == config.EXPECTED_SHA256


def _cell(extraction, page, label, product):
    for r in extraction["table_rows"]:
        if r["page"] == page and r["row_label"] == label:
            for c in r["cells"]:
                if product in c["products"]:
                    return c["text"]
    return None


def test_product_columns_follow_position_not_text_order(extraction):
    assert "5.40%" in _cell(extraction, 1, "Interest rate", "P1")
    assert "8.99%" in _cell(extraction, 1, "Interest rate", "P2")
    assert "12.75%" in _cell(extraction, 1, "Interest rate", "P3")
    assert "Base Rate + 2%" in _cell(extraction, 1, "Interest rate", "P4")
    assert "4.74%" in _cell(extraction, 1, "Interest rate", "P5")
    assert "500,000" in _cell(extraction, 2, "Maximum loan amount", "P2")
    assert "600,000" in _cell(extraction, 2, "Maximum loan amount", "P3")
    assert _cell(extraction, 2, "Salary transfer to FAB", "P5") == "Not required"
    assert _cell(extraction, 2, "Employer listed with FAB", "P2") == "Not required"
    assert _cell(extraction, 3, "Eligibility", "P5") == "Not applicable"
    assert _cell(extraction, 2, "Insurance", "P5") == "Not applicable"


# ---- coverage: every number in the PDF has a fact row -------------------------------------------
# Numbers that are not figures about the loan: page furniture, the version stamp, the bank's PO box, web addresses.
NOT_FIGURES = {"2026", "18", "6316"}


def test_every_number_in_the_pdf_is_covered_by_a_fact_row(rows):
    with pymupdf.open(config.PDF_PATH) as doc:
        text = "\n".join(p.get_text("text") for p in doc)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\S+@\S+", " ", text)
    text = text.replace("AE\n D", "AED").replace("AE D", "AED")
    found = {n.rstrip(",.") for n in re.findall(r"\d[\d,]*\.?\d*", text)} - NOT_FIGURES
    covered = squash(" ".join(r["source_text"] for r in rows)).replace(",", "")
    # million forms: "5 million" is covered by the row source text containing "5million"
    uncovered = sorted(n for n in found if n.replace(",", "").rstrip(".") not in covered)
    assert not uncovered, f"numbers in the PDF with no fact row: {uncovered}"
