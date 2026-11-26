"""The embedding step for uploaded documents: the currently approved e5 configuration (intfloat/multilingual-e5-base, "passage: " / "query: "
prefixes, normalised vectors, CPU, local cache only). The same loaded model is shared with the KFS retriever so it is not loaded twice.

config() describes exactly how vectors were made. It is stored next to every document's vectors; if it changes (new model revision, new prefix, new
chunker or extractor version) the document is reported as STALE and can be reprocessed.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Callable

os.environ.setdefault("HF_HUB_OFFLINE", "1")

import numpy as np  # noqa: E402

from .. import config as project_config  # noqa: E402
from ..models import MODELS  # noqa: E402
from .extract import CHUNKER_VERSION, EXTRACTION_VERSION  # noqa: E402


class E5Embedder:
    def __init__(self, model=None):
        self._model = model
        self.cfg = MODELS["e5"]

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(self.cfg["repo"], device="cpu")
        return self._model

    def revision(self) -> str:
        try:
            return json.loads((project_config.DATA_DIR / "results" / "models.json").read_text(encoding="utf-8"))["e5"]["revision"]
        except Exception:  # noqa: BLE001
            return "unknown"

    def config(self) -> dict:
        return dict(extraction=EXTRACTION_VERSION, chunker=CHUNKER_VERSION, embedding_model=self.cfg["repo"], embedding_revision=self.revision(),
                    passage_prefix=self.cfg["passage_prefix"], query_prefix=self.cfg["query_prefix"], normalized=True)

    def config_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.config(), sort_keys=True).encode()).hexdigest()[:12]

    def encode_passages(self, texts: list[str], progress: Callable[[int, int], None] | None = None, batch: int = 16) -> np.ndarray:
        out = []
        for s in range(0, len(texts), batch):
            out.append(self.model.encode([self.cfg["passage_prefix"] + t for t in texts[s:s + batch]], batch_size=batch, normalize_embeddings=True, show_progress_bar=False))
            if progress:
                progress(min(s + batch, len(texts)), len(texts))
        return np.vstack(out).astype("float32") if out else np.zeros((0, 768), dtype="float32")

    def encode_query(self, question: str) -> np.ndarray:
        return self.model.encode([self.cfg["query_prefix"] + question], normalize_embeddings=True, show_progress_bar=False)[0]
