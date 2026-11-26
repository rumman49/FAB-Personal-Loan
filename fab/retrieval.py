"""The retrieval INTERFACE. No retrieval method is chosen here.

The embedding model, chunking, reranker and retrieval settings are undecided: the owner has the Stage C results and has not yet picked
(see docs/PROGRESS.md). The pipeline only needs this contract; an adapter for the chosen method is written after approval, and it must
return, for every piece of evidence, the page and the product columns it sits under (the extraction already carries both).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, Sequence


@dataclass(frozen=True)
class Evidence:
    chunk_id: str
    text: str
    page: int                              # 1-6, a page of the KFS
    products: tuple[str, ...] = ()         # KFS product ids this text sits under; () = document-wide or unknown
    score: float = 0.0
    # Set only for uploaded documents. None means "the built-in FAB KFS", so every existing KFS code path is unchanged.
    document_id: str | None = None
    document_title: str | None = None
    document_version: str | None = None
    # Provenance added by retrieval v2 (all optional, so every existing code path is unchanged).
    locator: str | None = None             # readable place for formats without pages, e.g. "Sheet Fees, rows 2-9" or "Section 3: Fees"
    section: str | None = None             # heading path, e.g. "Fees and charges > Late fee"
    row_label: str | None = None           # first column of a table row ("Processing fee")
    effective_date: str | None = None      # ISO date or year-month of the document version
    ocr: bool = False                      # True when the text was read by OCR (figures may be misread)


@dataclass
class RetrievalResult:
    evidence: list[Evidence] = field(default_factory=list)
    covered: bool = False                  # the retriever's own "this question is answered by the document" decision
    trace: dict = field(default_factory=dict)   # how the evidence was found (stages, filters, scores); for logs and the benchmark, never shown to customers


class Retriever(Protocol):
    def search(self, question: str, k: int = 5, products: Sequence[str] = ()) -> RetrievalResult:
        """Best evidence first. `products` is a hint (product ids named in the question); using it as a filter is a later, approved choice."""
        ...


class StaticRetriever:
    """For tests only: returns fixed evidence whenever the question contains a trigger word."""

    def __init__(self, table: dict[str, list[Evidence]]):
        self.table = table

    def search(self, question: str, k: int = 5, products: Sequence[str] = ()) -> RetrievalResult:
        for trigger, ev in self.table.items():
            if trigger in question.lower():
                return RetrievalResult(ev[:k], True)
        return RetrievalResult([], False)
