"""Source integrity (acceptance criterion A1): the original PDF is the expected, unchanged, six-page file."""
import pymupdf
import pytest

from fab.config import EXPECTED_BYTES, EXPECTED_PAGES, EXPECTED_SHA256, PDF_PATH, sha256_of, verify_pdf

pytestmark = pytest.mark.skipif(not PDF_PATH.exists(), reason=f"PDF not found at {PDF_PATH}; set FAB_PDF")


def test_pdf_checksum_matches_manifest():
    assert verify_pdf() == EXPECTED_SHA256


def test_pdf_size_and_pages():
    assert PDF_PATH.stat().st_size == EXPECTED_BYTES
    with pymupdf.open(PDF_PATH) as doc:
        assert doc.page_count == EXPECTED_PAGES


def test_verify_detects_a_changed_file(tmp_path):
    bad = tmp_path / "copy.pdf"
    bad.write_bytes(PDF_PATH.read_bytes() + b"x")
    assert sha256_of(bad) != EXPECTED_SHA256
    with pytest.raises(RuntimeError, match="checksum mismatch"):
        verify_pdf(bad)
