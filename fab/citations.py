"""Citations: build them from retrieved evidence, and check the ones an LLM writes.

Rule: the model may only point at the numbered evidence it was given ([1], [2], ...). The authoritative "Source:" line (document, version, page)
is written by this code from the evidence, never by the model. A page the model names that is not in the evidence is a violation.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import config, evidence_check
from .products import NAMES

_MARK = re.compile(r"\[(\d+)\]")
_PAGE = re.compile(r"\bpages?\s+(\d+(?:\s*(?:,|and|-|–)\s*\d+)*)", re.IGNORECASE)


@dataclass(frozen=True)
class Citation:
    document_title: str
    version: str
    page: int
    document_id: str | None = None      # set for uploaded documents; None = the built-in KFS
    quote: str = ""                     # the source span (table cell / clause) that supports the sentence; "" when not computed
    locator: str = ""                   # readable place ("page 3", "Sheet Fees, table row 2 (Cheque book)"); "" = just "page N"

    def __str__(self) -> str:
        return f"{self.document_title}, {self.version}, {self.locator or f'page {self.page}'}"


_PRODUCT_ID = re.compile(r"\bP[1-5]\b")


def normalise_draft(text: str) -> str:
    """Make a model's reply checkable. Seen from the live Groq model (openai/gpt-oss-120b): full-width citation brackets, markdown bold,
    narrow no-break spaces and non-breaking hyphens. Without this a correct, cited answer is blocked and the '1' is read as a figure."""
    t = re.sub("[\u3010\u3014\uff3b]\\s*(\\d+)\\s*[\u3011\u3015\uff3d]", r"[\1]", text)       # full-width brackets around a number -> [n]
    t = t.replace("**", "").replace("__", "")
    t = _PRODUCT_ID.sub(lambda m: NAMES[m.group(0)], t)               # internal ids (P1..P5) are never shown to customers
    t = t.replace("\u202f", " ").replace("\u00a0", " ").replace("\u2011", "-").replace("\u2010", "-")
    t = re.sub(r"[ \t]+", " ", t)
    # A citation marker must never look like part of a figure: "AED 210[4]" is shown as "AED 210 [4]" (a reader saw "2104" in the real run).
    t = re.sub(r"(?<=\S)(?=\[\d+\])", " ", t)
    t = re.sub(r"(\[\d+\])\s+(?=\[\d+\])", r"\1", t)                      # but "[1][3]" stays together
    return t.strip()


def citations_for(pages: list[int]) -> list[Citation]:
    return [Citation(config.DOC_TITLE, config.DOC_VERSION, p) for p in sorted(set(pages))]


def source_line(pages: list[int]) -> str:
    cites = citations_for(pages)
    if not cites:
        return ""
    pages_txt = ", ".join(str(c.page) for c in cites)
    return f"Source: {config.DOC_TITLE}, {config.DOC_VERSION}, page{'s' if len(cites) > 1 else ''} {pages_txt}"


def used_markers(answer: str) -> list[int]:
    return sorted({int(m) for m in _MARK.findall(answer)})


def named_pages(answer: str) -> set[int]:
    out = set()
    for m in _PAGE.findall(answer):
        out |= {int(n) for n in re.findall(r"\d+", m)}
    return out


def validate(answer: str, evidence_pages: list[int]) -> list[dict]:
    """Violations (empty list = fine). evidence_pages[i] is the page of evidence number i+1."""
    problems = []
    marks = used_markers(answer)
    if not marks:
        problems.append(dict(code="no_citation", detail="the answer cites no evidence number like [1]"))
    for n in marks:
        if not 1 <= n <= len(evidence_pages):
            problems.append(dict(code="citation_out_of_range", detail=f"[{n}] but only {len(evidence_pages)} evidence items were given"))
    allowed = set(evidence_pages)
    for p in sorted(named_pages(answer) - allowed):
        problems.append(dict(code="page_not_in_evidence", detail=f"the answer names page {p}, which is not in the evidence"))
    return problems


_MARKER_ONLY = re.compile(r"^(\s*\[\d+\])+[\s.]*$")


def _statements(answer: str) -> list[str]:
    """Sentences, with a trailing citation like '. [1]' kept together with the sentence it belongs to."""
    out: list[str] = []
    for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\[])|\n+", answer):
        if s.strip() and out and _MARKER_ONLY.match(s):
            out[-1] += " " + s.strip()
        elif s.strip():
            out.append(s.strip())
    return out


def validate_support(answer: str, evidence_texts: list[str], question: str = "") -> list[dict]:
    """Every figure in a sentence must appear in the evidence item that sentence cites (any evidence item if it cites none).
    Catches a correct-looking figure pinned on the wrong evidence, and so on the wrong page. Figures typed by the customer are allowed."""
    from .guardrails import numbers_in
    ev_numbers = [set(numbers_in(t)) for t in evidence_texts]
    q_numbers = set(numbers_in(question))
    problems = []
    for st in _statements(answer):
        marks = [m for m in used_markers(st) if 1 <= m <= len(evidence_texts)]
        pool = set().union(*(ev_numbers[m - 1] for m in marks)) if marks else set().union(*ev_numbers) if ev_numbers else set()
        for n in numbers_in(st):
            if not any(abs(n - x) <= 1e-9 * max(1.0, abs(x)) for x in pool | q_numbers):
                where = f"evidence {marks}" if marks else "any evidence"
                problems.append(dict(code="number_not_in_cited_evidence", detail=f"{n:g} is not in {where} (sentence: {st[:70]!r})"))
    return problems


def pages_cited(answer: str, evidence_pages: list[int]) -> list[int]:
    """Pages of the evidence items the answer actually cites (the Source line lists these, not everything retrieved)."""
    return sorted({evidence_pages[n - 1] for n in used_markers(answer) if 1 <= n <= len(evidence_pages)})


def evidence_citations(answer: str, evidence) -> list[Citation]:
    """Citations for the evidence items an answer actually cites, each naming ITS document, version and page (for uploaded documents)."""
    out, seen = [], set()
    for n in used_markers(answer):
        if 1 <= n <= len(evidence):
            e = evidence[n - 1]
            key = (e.document_id, e.locator or e.page)
            if key not in seen:
                seen.add(key)
                out.append(Citation(e.document_title or config.DOC_TITLE, e.document_version or config.DOC_VERSION, e.page, e.document_id, "", e.locator or ""))
    return sorted(out, key=lambda c: (c.document_title, c.version, c.page, c.locator))


def source_line_docs(cites: list[Citation]) -> str:
    """'Source: Title, version, pages 2, 5; Other, version, page 1' (documents grouped, pages sorted)."""
    if not cites:
        return ""
    groups: dict[tuple, list[Citation]] = {}
    for c in cites:
        groups.setdefault((c.document_title, c.version), []).append(c)
    parts = []
    for (t, v), cs in groups.items():
        if all(not c.locator or c.locator.startswith("page ") for c in cs):            # PDFs: the usual "pages 2, 5"
            pages = sorted({c.page for c in cs})
            parts.append(f"{t}, {v}, page{'s' if len(pages) > 1 else ''} {', '.join(str(x) for x in pages)}")
        else:                                                                           # other formats: the readable places
            parts.append(f"{t}, {v}, " + "; ".join(dict.fromkeys(c.locator or f"page {c.page}" for c in cs)))
    return "Source: " + "; ".join(parts)


def span_citations(answer: str, evidence) -> list[Citation]:
    """One citation per page that really supports the answer, each with the source span (table cell / clause) that matches the sentence best.
    A page appears only if a sentence cites its evidence item (screening has already removed sentences the evidence does not support)."""
    best: dict[tuple, tuple[float, Citation]] = {}
    for st in evidence_check.split_statements(answer):
        for n in evidence_check.markers_in(st, len(evidence)):
            e = evidence[n - 1]
            sup = evidence_check.support_of(st, e.text)
            c = Citation(e.document_title or config.DOC_TITLE, e.document_version or config.DOC_VERSION, e.page, e.document_id, evidence_check.best_span(st, e.text), e.locator or "")
            key = (e.document_id, e.locator or e.page)
            if key not in best or sup > best[key][0]:
                best[key] = (sup, c)
    return sorted((c for _, c in best.values()), key=lambda c: (c.document_title, c.version, c.page, c.locator))
