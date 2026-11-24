"""Copy REAL project data (read-only) into frontend/public/snapshot/ for the offline "snapshot" mode.

Reads from ../data and ../../Project-Guidance. Never writes outside frontend/public/snapshot.
Nothing is invented: files are converted as they are. Uses only the standard library.
Run: npm run snapshot
"""
import csv, hashlib, json, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]          # FAB-Personal-Loan/
OUT = Path(__file__).resolve().parents[1] / "public" / "snapshot"
OUT.mkdir(parents=True, exist_ok=True)

# 1. Fact table (all 95 draft rows, every column kept)
with open(ROOT / "data" / "fact_table_DRAFT.csv", encoding="utf-8", newline="") as f:
    facts = list(csv.DictReader(f))
(OUT / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")

# 2. Pages (text only; drop bounding boxes to keep it small)
pages = []
meta = {}
with open(ROOT / "data" / "extraction" / "pages.jsonl", encoding="utf-8") as f:
    for line in f:
        p = json.loads(line)
        meta = {k: p[k] for k in ("document_id", "document_version", "source_hash", "extraction_method", "products", "extraction_status", "review_status")}
        pages.append({"page": p["page"], "text": p["text"]})
(OUT / "pages.json").write_text(json.dumps({"meta": meta, "pages": pages}, ensure_ascii=False, indent=1), encoding="utf-8")

# 3. Benchmark results, unchanged
for s in ("stage_A", "stage_B", "stage_C"):
    shutil.copyfile(ROOT / "data" / "results" / f"{s}.json", OUT / f"{s}.json")

# 4. The original PDF, copied byte-for-byte (original is never touched). Verify the hash.
pdf = ROOT.parent / "Project-Guidance" / "03-source" / "personal-loan-en.pdf"
expected = "c1ca6cddf9d8ee77c33618391be7b6dc195e1c925e29a21ece118314926d29bb"
actual = hashlib.sha256(pdf.read_bytes()).hexdigest()
assert actual == expected, f"PDF hash mismatch: {actual}"
shutil.copyfile(pdf, OUT / "personal-loan-en.pdf")
print(f"snapshot written to {OUT} (facts={len(facts)}, pages={len(pages)}, pdf sha256 OK)")

# 5. Settings snapshot: only what project documents (CLAUDE.md, docs/PROGRESS.md, data/results/models.json) say.
models = json.loads((ROOT / "data" / "results" / "models.json").read_text(encoding="utf-8"))
settings = {
    "source": "CLAUDE.md, docs/PROGRESS.md and data/results/models.json (documents, not a live system)",
    "llm": {"name": "Qwen 2.5 7B", "runtime": "Ollama", "host": "127.0.0.1:11434", "status": "APPROVED",
            "note": "Owner decision 2026-11-24. Ollama is not installed on this machine, so the model call is NOT TESTED."},
    "embedding": {"status": "CANDIDATES_ONLY", "library": "sentence-transformers (approved, CPU-only PyTorch)",
                  "note": "No final embedding model is approved. Two candidates were benchmarked in Stage C (preliminary).",
                  "candidates": [{"key": k, "repo": v["repo"], "revision": v["revision"], "size_mb": v["size_mb"]} for k, v in models.items()]},
    "index": {"status": "NOT_BUILT", "note": "No final retrieval or chunking strategy is approved, so no final index is built."},
    "pending": ["Final retrieval strategy", "Final chunking strategy", "Final embedding model", "Product mapping of dataset labels",
                "Independent verification of fact table and gold labels", "Licence check", "Sponsor lost-card instruction"],
}
(OUT / "settings.json").write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
print("settings.json written")
