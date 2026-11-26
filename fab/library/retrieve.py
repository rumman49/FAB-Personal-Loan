"""Document-scoped retrieval over UPLOADED documents, with the same e5 model and cosine similarity as the KFS retriever.

Scope is explicit: you pass the document ids to search, and nothing outside them can be returned. Every piece of evidence carries its document id,
title, version and page, so citations name the right document and version. Results from several documents are merged by similarity (same model,
so scores are comparable). No "not covered" threshold exists (none is approved): `covered` is True whenever something is found, and the model is
told to say "not stated" when the evidence does not answer.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

from ..retrieval import Evidence, RetrievalResult
from .core import DocumentLibrary


class DocumentRetriever:
    def __init__(self, library: DocumentLibrary, document_ids: Sequence[str]):
        if not document_ids:
            raise ValueError("document_ids must not be empty")
        self.library, self.ids = library, list(dict.fromkeys(document_ids))
        self.loaded = [library.chunks_and_vectors(i) for i in self.ids]      # raises a clear LibraryError if a document is not ready

    def search(self, question: str, k: int = 5, products: Sequence[str] = ()) -> RetrievalResult:
        q = self.library.embedder.encode_query(question)
        scored = []
        for chunks, vecs, doc in self.loaded:
            sims = vecs @ q
            for i in np.argsort(-sims)[:k]:
                scored.append((float(sims[i]), chunks[int(i)], doc))
        scored.sort(key=lambda t: -t[0])
        ev = [Evidence(chunk_id=c["chunk_id"], text=c["text"], page=c["page"], products=(), score=s, document_id=d["document_id"],
                       document_title=d["display_name"], document_version=d["version"]) for s, c, d in scored[:k]]
        return RetrievalResult(ev, bool(ev))
