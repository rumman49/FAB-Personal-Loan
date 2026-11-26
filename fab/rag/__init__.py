"""Retrieval v2 (docs/ARCHITECTURE.md): one hybrid, parent-child, filterable retrieval path for the KFS and for uploaded documents.

  rewrite    controlled query variants with checked invariants         fab/rag/rewrite.py
  index      child chunks: e5 vectors + BM25, metadata masks            fab/rag/index.py
  retriever  dense + BM25 -> RRF -> parents -> rerank -> corrective     fab/rag/retriever.py
  rerank     multilingual cross-encoder (switchable, cached)            fab/rag/rerank.py
  corrective sufficiency check and the corrective pass                  fab/rag/corrective.py

Every stage can be switched off (RagConfig) so the benchmark can measure what each one adds.
"""
