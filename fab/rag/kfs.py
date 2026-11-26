"""The built-in KFS as a ChunkIndex. It reuses the EXISTING e5 units (product cell = child) and parents (whole row, row label first) and the cached e5 vectors:
nothing is re-chunked, nothing is re-embedded, the embedding model is unchanged. Only metadata is added so the same filters work for the KFS and for uploads.
"""
from __future__ import annotations

import re

from .. import config
from ..retrieval_e5 import E5Retriever
from .index import ChunkIndex

KFS_FAMILY = "fab-personal-loan-kfs"
KFS_EFFECTIVE = "2026-11"


def build_kfs_index(e5: E5Retriever) -> ChunkIndex:
    children, parents = [], {}
    for i, u in enumerate(e5.units):
        pid = u["parent"]
        ptext = e5.parents[pid]["text"]
        label = ptext.split(":", 1)[0].strip() if pid.startswith("T") else ""
        children.append(dict(chunk_id=f"kfs:{u['id']}", parent_id=pid, document_id=config.DOC_ID, version=config.DOC_VERSION, family=KFS_FAMILY,
                             effective_date=KFS_EFFECTIVE, page=u["page"], locator=f"page {u['page']}", section=u.get("heading") or "",
                             kind="table_cell" if pid.startswith("T") else "text", table_id=pid if pid.startswith("T") else None, row_label=label,
                             column=None, products=sorted(u.get("products") or ()), text=u["text"]))
        if pid in parents:
            parents[pid]["products"] = sorted(set(parents[pid]["products"]) | set(u.get("products") or ()))      # a row's products = the union of its cells
        else:
            parents[pid] = dict(parent_id=pid, text=re.sub(r"\bAE\s?D\b", "AED", ptext), page=u["page"], locator=f"page {u['page']}", section=u.get("heading") or "",
                                row_label=label, document_id=config.DOC_ID, version=config.DOC_VERSION, family=KFS_FAMILY, effective_date=KFS_EFFECTIVE,
                                kind="table_row" if pid.startswith("T") else "text", ocr=False, products=sorted(u.get("products") or ()))
    return ChunkIndex(children, parents, e5.doc_vecs, product_namespace="kfs")
