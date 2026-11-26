"""Project paths and the source-integrity guard. The original PDF is read in place and never copied, changed or moved."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_SHA256 = "c1ca6cddf9d8ee77c33618391be7b6dc195e1c925e29a21ece118314926d29bb"   # from 03-source/manifest-row.csv
EXPECTED_BYTES = 315522
EXPECTED_PAGES = 6
DOC_ID = "FAB-PL-KFS-V18-2026-11"
DOC_TITLE = "FAB Personal Loan: Key Facts Statement (conventional)"
DOC_VERSION = "November 2026, Version 18"

# The package folder sits next to this project; FAB_PDF overrides it.
DEFAULT_PDF = ROOT.parent / "Project-Guidance" / "03-source" / "personal-loan-en.pdf"
PDF_PATH = Path(os.environ.get("FAB_PDF") or DEFAULT_PDF)
DATA_DIR = ROOT / "data"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify_pdf(path: Path | None = None) -> str:
    """Return the checksum if it matches the manifest; raise if not. Call before and after any work on the PDF (criterion A1)."""
    path = Path(path or PDF_PATH)
    actual = sha256_of(path)
    if actual != EXPECTED_SHA256:
        raise RuntimeError(f"PDF checksum mismatch for {path}: expected {EXPECTED_SHA256}, got {actual}. Stop; do not continue.")
    return actual
