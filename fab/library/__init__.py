"""Multi-document library: registry, ingestion, embeddings and document-scoped retrieval. See fab/library/core.py."""
from .core import DocumentLibrary
from .embedder import E5Embedder
from .registry import BUILTIN_ID, LibraryError
from .retrieve import DocumentRetriever

__all__ = ["DocumentLibrary", "E5Embedder", "BUILTIN_ID", "LibraryError", "DocumentRetriever"]
