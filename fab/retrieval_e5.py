"""Retriever adapter: dense e5 over "product cell found, whole row returned" chunks (owner choice 2026-11-25, PRELIMINARY: based on Stage C with
UNVERIFIED labels; to be re-tested with independent questions and the product mapping). Implements fab.retrieval.Retriever.

How it works: every table cell (with its row label and product name in front) and every text block is turned into a vector once. A question
is turned into a vector; the closest cell is found; the WHOLE ROW that cell belongs to is returned (so the customer-facing evidence keeps all
five product columns together), with the page. `products` on each Evidence lists the KFS product(s) of the best-matching cell in that row.

Local only: the model comes from the local cache (HF_HUB_OFFLINE=1), nothing is sent anywhere.

"Not covered": the retriever's `covered` flag uses `min_similarity`. It is None by default (covered whenever anything is found) because no threshold
has been approved; see fab/coverage_calibration.py for how well similarity separates answerable from unanswerable questions.
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Sequence

os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np  # noqa: E402

from . import config, stage_b as sb  # noqa: E402
from .models import MODELS  # noqa: E402
from .products import NAMES  # noqa: E402
from .retrieval import Evidence, RetrievalResult  # noqa: E402

CACHE = config.DATA_DIR / "cache"
MIN_EVIDENCE_CHARS = 30


class E5Retriever:
    def __init__(self, min_similarity: float | None = None, model=None):
        pages, rows = sb.load()
        self.units = sb.chunk_cell(pages, rows)
        self.parents = self._parents_with_labels(pages, rows)
        self.cfg = MODELS["e5"]
        self.min_similarity = min_similarity
        if model is None:
            from sentence_transformers import SentenceTransformer
            model = SentenceTransformer(self.cfg["repo"], device="cpu")
        self.model = model
        self.doc_vecs = self._doc_vectors()

    @staticmethod
    def _parents_with_labels(pages, rows):
        """Whole-row evidence for the LLM. Unlike the Stage B/C scoring helper, each row starts with its row label ("Early settlement fee: ..."),
        so the model can tell which fee or term it is reading. Document-wide rows (ALL) carry no product prefix."""
        parents = sb.parents_for_cells(pages, rows)
        for r in sb.table_rows(rows):
            cells = " | ".join((" and ".join(NAMES.get(p, p) for p in c["products"]) + ": " if c["products"] != ["ALL"] else "") + c["text"] for c in r["cells"])
            parents[f"T{r['page']}-{r['row_y']}"]["text"] = f"{r['row_label'].rstrip(' .') or 'continued row'}: {cells}"
        for pid in parents:       # the PDF extractor splits "AED" into "AE D" in some cells; clean it in what the model sees (embedded chunks are unchanged)
            parents[pid]["text"] = re.sub(r"\bAE\s?D\b", "AED", parents[pid]["text"])
        return parents

    def _enc(self, texts: Sequence[str], prefix: str) -> np.ndarray:
        return self.model.encode([prefix + t for t in texts], batch_size=32, normalize_embeddings=True, show_progress_bar=False)

    def _doc_vectors(self) -> np.ndarray:
        texts = [u["text"] for u in self.units]
        key = hashlib.sha256((self.cfg["repo"] + "|" + "\n".join(texts)).encode()).hexdigest()[:16]
        path = CACHE / f"docs_e5_{key}.npy"
        if path.exists():
            return np.load(path)
        v = self._enc(texts, self.cfg["passage_prefix"])
        CACHE.mkdir(parents=True, exist_ok=True)
        np.save(path, v)
        return v

    def similarities(self, question: str) -> np.ndarray:
        return self.doc_vecs @ self._enc([question], self.cfg["query_prefix"])[0]

    def search(self, question: str, k: int = 5, products: Sequence[str] = ()) -> RetrievalResult:
        sims = self.similarities(question)
        order = np.argsort(-sims)
        out: list[Evidence] = []
        seen: set[str] = set()
        for i in order:
            u = self.units[int(i)]
            pid = u["parent"]
            if pid in seen:
                continue
            seen.add(pid)
            if len(self.parents[pid]["text"].strip()) < MIN_EVIDENCE_CHARS:
                continue            # a bare heading such as "Interest rates" says nothing; it only wastes one of the k evidence slots
            out.append(Evidence(chunk_id=pid, text=self.parents[pid]["text"], page=u["page"], products=tuple(sorted(u.get("products") or ())), score=float(sims[i])))
            if len(out) == k:
                break
        covered = bool(out) and (self.min_similarity is None or out[0].score >= self.min_similarity)
        return RetrievalResult(out, covered)
