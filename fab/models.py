"""Local embedding models for Stage C. Weights are downloaded once from the Hugging Face hub (nothing of ours is sent), then everything
runs from the local cache. The exact revision (commit hash) of each model is recorded in data/results/models.json.

Run:  python -m fab.models   (downloads both models and records their revisions and sizes)
"""
from __future__ import annotations

import json
import os

from . import config

MODELS = {
    "e5": dict(repo="intfloat/multilingual-e5-base", query_prefix="query: ", passage_prefix="passage: "),
    "mpnet": dict(repo="sentence-transformers/paraphrase-multilingual-mpnet-base-v2", query_prefix="", passage_prefix=""),
}
# The nomic-embed-text baseline was dropped by the owner (2026-11-25); e5 stays the current retriever embedding candidate.


def fetch() -> dict:
    from huggingface_hub import snapshot_download
    info = {}
    for key, m in MODELS.items():
        path = snapshot_download(m["repo"], allow_patterns=["*.json", "*.txt", "*.model", "*.safetensors", "modules.json", "1_Pooling/*", "sentencepiece*", "tokenizer*"])
        size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs)
        info[key] = dict(repo=m["repo"], revision=os.path.basename(path), local_path=path, size_mb=round(size / 1e6), **{k: v for k, v in m.items() if k != "repo"})
    return info


def main() -> None:
    info = fetch()
    out = config.DATA_DIR / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / "models.json").write_text(json.dumps(info, indent=1), encoding="utf-8", newline="\n")
    for k, v in info.items():
        print(k, v["repo"], v["revision"], f"{v['size_mb']} MB")


if __name__ == "__main__":
    main()
