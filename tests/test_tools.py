"""Regression tests for the two old-tool bugs that still apply (bug 3, the missing answer-length limit, is now enforced in fab/llm.py and tested there).
Each test runs the real script in a subprocess so import-time behaviour is tested too."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent / "tools"


def run(script, *args, env_extra=None, code=None):
    env = {k: v for k, v in os.environ.items() if k not in ("RISK_BANKING", "FAB_INDEX_DIR")}
    env["PYTHONUTF8"] = "1"
    env.update(env_extra or {})
    cmd = [sys.executable, "-c", code] if code else [sys.executable, str(TOOLS / script), *args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", env=env, cwd=TOOLS, timeout=60)


@pytest.fixture
def rb(tmp_path):
    """A tiny stand-in for the old Risk-Banking folder, with one file to index and one that must be skipped."""
    root = tmp_path / "Risk-Banking"
    (root / "credit-policy-uae" / "archive").mkdir(parents=True)
    (root / "credit-policy-uae" / "fees.md").write_text("# Fees\nEarly settlement fee 1.05 percent\n", encoding="utf-8")
    (root / "credit-policy-uae" / "archive" / "old.md").write_text("# Old\nshould be skipped\n", encoding="utf-8")
    return root


# ---- Bug 1: Windows path separators
def test_bug1_index_paths_use_forward_slashes_and_skip_archive(rb, tmp_path):
    idx = tmp_path / "idx"
    r = run("build_index.py", env_extra={"RISK_BANKING": str(rb), "FAB_INDEX_DIR": str(idx)})
    assert r.returncode == 0, r.stderr
    chunks = [json.loads(ln) for ln in (idx / "chunks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert chunks, "nothing was indexed"
    assert all("\\" not in c["path"] for c in chunks), [c["path"] for c in chunks]
    assert all(c["path"].startswith("Risk-Banking/credit-policy-uae/") for c in chunks)
    assert not any("archive" in c["path"] for c in chunks), "the archive folder must be skipped on Windows too"


# ---- Bug 2: dependency on the old Risk-Banking folder
def test_bug2_common_imports_without_the_risk_banking_folder():
    """tools/common.py (used by the benchmark's BM25) must import even when the old folder does not exist."""
    r = run("", code="import common; print('ok', common.RB)", env_extra={"RISK_BANKING": ""})
    assert r.returncode == 0, r.stderr
    assert r.stdout.startswith("ok")


def test_bug2_index_builder_stops_with_clear_message_not_traceback(tmp_path):
    r = run("build_index.py", env_extra={"RISK_BANKING": str(tmp_path / "does-not-exist")})
    assert r.returncode != 0
    assert "Risk-Banking" in r.stderr and "Traceback" not in r.stderr
