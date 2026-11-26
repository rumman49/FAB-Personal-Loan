"""Build the source library index: split the bank's primary documents into citable chunks.
Primary documents only: policy manuals, parameter sheets, rule packs, regulator pack, regulatory research,
source register, platform docs. NOT the question bank, research notes or red-team files (those are AI output).
Run: python3 assistant/build_index.py
Output: assistant/index/chunks.jsonl and assistant/index/sources.csv"""
import collections
import csv
import glob
import json
import os
import re

from common import INDEX_DIR, RB, RM, require_rb

SOURCES = [  # (glob under Risk-Banking, category)
    ("credit-policy-uae/*.md", "policy-islamic-bank"),
    ("credit-policy-uae/manual/*.md", "policy-manual"),
    ("credit-policy-uae-conventional/*.md", "policy-conventional-bank"),
    ("credit-policy-uae-conventional/market-position/*.md", "policy-conventional-bank"),
    ("credit-policy-uae-finance-company/*.md", "policy-finance-company"),
    ("credit-policy-uae-finance-company/**/*.md", "policy-finance-company"),
    ("risk-platform/packs/**/*.yaml", "rule-pack"),
    ("risk-platform/packs/**/README.md", "rule-pack"),
    ("docs/regulatory/**/*.md", "regulatory-research"),
    ("docs/sources/**/*.md", "source-register"),
    ("risk-platform/docs/**/*.md", "platform-doc"),
    ("risk-platform/REFERENCES.md", "platform-doc"),
]
SKIP = re.compile(r"/(archive|\.venv|node_modules|_bmad|config-MOVED)")
MAX_LINES = 45

def md_chunks(lines):
    """Split on headings; parameter-sheet style table rows with an ID become their own chunk."""
    out, crumbs, start, buf, header = [], [], 0, [], None
    def flush(end):
        if any(ln.strip() for ln in buf):
            for s in range(0, len(buf), MAX_LINES):
                part = buf[s:s + MAX_LINES]
                if any(ln.strip() for ln in part):
                    out.append((start + s + 1, start + s + len(part), " > ".join(crumbs), "".join(part)))
    for i, ln in enumerate(lines):
        m = re.match(r"^(#{1,4})\s+(.*)", ln)
        idrow = re.match(r"^\|\s*([A-Z]{1,4}-\d+[a-z]?|[A-Z]+\.[A-Z0-9_.]+)\s*\|", ln)
        if ln.startswith("|") and re.match(r"^\|[\s\-:|]+\|\s*$", lines[i + 1] if i + 1 < len(lines) else ""):
            header = ln
        if m:
            flush(i); buf = []; start = i
            lvl = len(m.group(1)); crumbs[:] = crumbs[:lvl - 1] + [m.group(2).strip()]
            buf.append(ln)
        elif idrow:
            flush(i); buf = []
            out.append((i + 1, i + 1, " > ".join(crumbs + [idrow.group(1)]), (header or "") + ln))
            start = i + 1
        else:
            buf.append(ln)
    flush(len(lines))
    return out

def yaml_chunks(lines):
    """Split at top-level keys and at list items that carry an id/ref (rules, checks, reasons)."""
    out, start, head, sub = [], 0, "", ""
    def emit(a, b):
        part = lines[a:b]
        if any(ln.strip() and not ln.strip().startswith("#") for ln in part):
            for s in range(0, len(part), MAX_LINES):
                p = part[s:s + MAX_LINES]
                out.append((a + s + 1, a + s + len(p), " > ".join(x for x in (head, sub) if x), "".join(p)))
    for i, ln in enumerate(lines):
        top = re.match(r"^([A-Za-z_][\w\-]*):", ln)
        item = re.match(r"^\s{0,6}-\s*\{?\s*(id|ref|code|key)\s*:\s*\"?([\w.\-]+)", ln)
        sec = re.match(r"^  ([A-Za-z_][\w\-]*):\s*$", ln)
        if top or item or sec:
            emit(start, i); start = i
            if top: head, sub = top.group(1), ""
            elif sec: sub = sec.group(1)
            else: sub = item.group(2)
    emit(start, len(lines))
    return out

def main():
    require_rb()
    files = {}
    for pat, cat in SOURCES:
        for f in glob.glob(os.path.join(RB, pat), recursive=True):
            if not SKIP.search(f.replace(os.sep, "/")) and f not in files: files[f] = cat   # FIX: SKIP uses / and never matched on Windows
    os.makedirs(INDEX_DIR, exist_ok=True)
    n, inv = 0, []
    with open(os.path.join(INDEX_DIR, "chunks.jsonl"), "w", encoding="utf-8", newline="\n") as fh:
        for f, cat in sorted(files.items()):
            lines = open(f, encoding="utf-8", errors="replace").readlines()
            chunks = yaml_chunks(lines) if f.endswith((".yaml", ".yml")) else md_chunks(lines)
            rel = os.path.relpath(f, RM).replace(os.sep, "/")   # FIX (bug 1): always forward slashes
            for a, b, h, t in chunks:
                n += 1
                fh.write(json.dumps(dict(id=f"C{n:05d}", path=rel, category=cat, line_start=a, line_end=b,
                                         heading=h, text=t[:6000]), ensure_ascii=False) + "\n")
            inv.append((rel, cat, len(lines), len(chunks)))
    with open(os.path.join(INDEX_DIR, "sources.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh); w.writerow(["path", "category", "lines", "chunks"]); w.writerows(inv)
    cats = collections.Counter(c for _, c, _, _ in inv)
    print(f"{len(inv)} files, {n} chunks"); print(dict(cats))

if __name__ == "__main__":
    main()
