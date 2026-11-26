"""Stage A: the baseline chunkers must keep page numbers and lose no text; the run must be reproducible."""
import pytest

from fab import config
from fab.stage_a import chunks_fixed, chunks_page, load_pages, run

pytestmark = pytest.mark.skipif(not (config.DATA_DIR / "extraction" / "pages.jsonl").exists(), reason="run python -m fab.extract first")


def test_chunkers_keep_pages_and_all_words():
    pages = load_pages()
    for chunks in (chunks_page(pages), chunks_fixed(pages)):
        for p in pages:
            words = " ".join(c["text"] for c in chunks if c["page"] == p["page"]).split()
            assert words == p["text"].split()
    assert len(chunks_page(pages)) == 6


def test_run_is_reproducible_and_beats_random_at_page_level():
    a, b = run(), run()
    assert a["results"] == b["results"]
    rnd, page = a["results"][0], a["results"][1]
    assert page["page_hit@3"] > rnd["page_hit@3"]
    assert a["label_status"].startswith("UNVERIFIED")
