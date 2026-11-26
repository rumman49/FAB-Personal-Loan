"""Helpers for the document-library tests: generated PDFs and a fast, deterministic fake embedder (no model download)."""
from __future__ import annotations

import hashlib
import re
import threading

import numpy as np
import pymupdf


def make_pdf(pages: list[dict]) -> bytes:
    """Each page: {"lines": [text lines], "table": [[cell, ...], ...] or None}. Tables are drawn with ruling lines so they can be detected."""
    doc = pymupdf.open()
    for p in pages:
        page = doc.new_page()
        y = 72
        for line in p.get("lines", []):
            page.insert_text((72, y), line, fontsize=11)
            y += 18
        t = p.get("table")
        if t:
            y += 20
            for r, row in enumerate(t):
                for c, val in enumerate(row):
                    rect = pymupdf.Rect(72 + c * 160, y + r * 24, 72 + (c + 1) * 160, y + (r + 1) * 24)
                    page.draw_rect(rect)
                    page.insert_text((rect.x0 + 4, rect.y1 - 7), val, fontsize=10)
    out = doc.tobytes()
    doc.close()
    return out


def encrypted_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "secret text", fontsize=11)
    out = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="userpw", owner_pw="ownerpw")
    doc.close()
    return out


class FakeEmbedder:
    """Word-hash vectors: texts that share words are similar. Same interface as E5Embedder. `gate` can hold encoding so tests can watch progress."""

    def __init__(self, dim: int = 256):
        self.dim, self.version, self.gate, self.fail = dim, "v1", None, None
        self.started = threading.Event()

    def config(self) -> dict:
        return dict(extraction="generic-1", chunker=self.version, embedding_model="fake", embedding_revision="0", passage_prefix="", query_prefix="", normalized=True)

    def config_hash(self) -> str:
        return hashlib.sha256(repr(sorted(self.config().items())).encode()).hexdigest()[:12]

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype="float32")
        for w in re.findall(r"[a-z0-9]+", text.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def encode_passages(self, texts, progress=None, batch: int = 16) -> np.ndarray:
        self.started.set()
        if self.gate is not None:
            self.gate.wait(30)
        if self.fail:
            raise RuntimeError(self.fail)
        out = []
        for i, t in enumerate(texts, 1):
            out.append(self._vec(t))
            if progress and (i % batch == 0 or i == len(texts)):
                progress(i, len(texts))
        return np.vstack(out)

    def encode_query(self, q: str) -> np.ndarray:
        return self._vec(q)
