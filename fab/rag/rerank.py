"""Cross-encoder reranking (ADR-0002). A cross-encoder reads the question and one candidate TOGETHER and returns a relevance score, which is far more precise than
comparing two separate vectors, but slower: it is therefore run only on the few candidates the cheap stages found (default 20).

The model is multilingual (the questions are English, Hinglish and Arabic and the documents may be too). It runs locally on CPU; no text leaves the machine.
Scores for the same (question, text) pair are cached, so the benchmark and repeated questions do not pay twice.
"""
from __future__ import annotations

import os
import time

# Models that were measured for this project (see docs/adr/0002-cross-encoder-reranker.md). Any sentence-transformers CrossEncoder id can be passed.
CANDIDATES = {
    "mmarco-mminilm": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",     # about 118M parameters, multilingual (mMARCO)
    "bge-m3": "BAAI/bge-reranker-v2-m3",                                  # about 568M parameters, multilingual, strongest and slowest
}
DEFAULT_MODEL = CANDIDATES["mmarco-mminilm"]


class NullReranker:
    name = "none"

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [0.0] * len(texts)


class CrossEncoderReranker:
    def __init__(self, model: str = DEFAULT_MODEL, max_length: int = 384, batch_size: int = 8):
        self.model_name = CANDIDATES.get(model, model)
        self.name = self.model_name
        self.max_length, self.batch_size = max_length, batch_size
        self._model = None
        self._cache: dict[tuple[str, str], float] = {}
        self.calls = 0
        self.seconds = 0.0

    @property
    def model(self):
        if self._model is None:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")               # local cache only unless the operator turned downloads on
            from sentence_transformers import CrossEncoder
            self._model = CrossEncoder(self.model_name, max_length=self.max_length, device="cpu")
        return self._model

    def score(self, query: str, texts: list[str]) -> list[float]:
        todo = [t for t in dict.fromkeys(texts) if (query, t) not in self._cache]
        if todo:
            t0 = time.perf_counter()
            preds = self.model.predict([(query, t[:2000]) for t in todo], batch_size=self.batch_size, show_progress_bar=False)
            self.seconds += time.perf_counter() - t0
            self.calls += 1
            for t, p in zip(todo, preds):
                self._cache[(query, t)] = float(p)
        return [self._cache[(query, t)] for t in texts]
