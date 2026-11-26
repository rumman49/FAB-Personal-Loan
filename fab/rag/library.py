"""Retrieval v2 over UPLOADED documents. Same RagRetriever as the KFS, built from the library's parent-child chunks and e5 vectors.

Scope is explicit and a HARD filter: only the given document ids can be returned. Optional `version`, `effective_on` and `families` narrow it further.
The combined index of a set of documents is cached until one of their vector files changes.
"""
from __future__ import annotations

import threading

from .index import ChunkIndex
from .retriever import RagRetriever
from .types import Filter, RagConfig

_CACHE: dict[tuple, ChunkIndex] = {}
_LOCK = threading.Lock()


def library_index(library, document_ids) -> ChunkIndex:
    ids = tuple(dict.fromkeys(document_ids))
    sig = tuple((i, library._dir("embeddings", i).joinpath("vectors.npy").stat().st_mtime_ns) for i in ids)     # raises if a document has no vectors yet
    with _LOCK:
        if (ids, sig) in _CACHE:
            return _CACHE[(ids, sig)]
    parts = []
    for i in ids:
        children, parents, vecs, _doc = library.index_parts(i)           # raises a clear LibraryError if the document is not ready
        parts.append(ChunkIndex(children, parents, vecs))
    index = ChunkIndex.combine(parts)
    with _LOCK:
        for k in [k for k in _CACHE if k[0] == ids]:
            del _CACHE[k]
        _CACHE[(ids, sig)] = index
    return index


class LibraryRagRetriever(RagRetriever):
    def __init__(self, library, document_ids, reranker=None, config: RagConfig | None = None, *, version: str | None = None,
                 effective_on: str | None = None, families: tuple[str, ...] = ()):
        ids = tuple(dict.fromkeys(document_ids))
        super().__init__(library_index(library, ids), library.embedder, reranker, config, builtin=False,
                         default_filter=Filter(document_ids=ids, versions=(version,) if version else (), families=tuple(families), effective_on=effective_on))
