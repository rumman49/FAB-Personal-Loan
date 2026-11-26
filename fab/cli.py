"""Command line for the FAB Personal Loan KFS assistant.

  python -m fab.cli ask "What is the early settlement fee?"     one question (add --json for the full structured answer)
  python -m fab.cli chat                                        keep asking (empty line or Ctrl+C to stop)
  python -m fab.cli health                                      what is configured and what is still unverified
  python -m fab.cli models                                      list the model ids your Groq key can use (calls Groq; sends no project data)
  python -m fab.cli serve [--port 8000]                         start the API on 127.0.0.1

Use no real customer data while testing: questions and the retrieved KFS text are sent to Groq.
"""
from __future__ import annotations

import argparse
import json
import sys

from .assistant import build_assistant
from .llm import GroqLLM, LLMError


def _utf8() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass


def render(d: dict) -> str:
    lines = [d["answer"], ""]
    meta = [f"status: {d['status']}"]
    if d["refusal_reason"]:
        meta.append(f"reason: {d['refusal_reason']}")
    if d["intent"]:
        meta.append(f"intent: {d['intent']} ({d['answer_kind']})")
    meta.append("product: " + (", ".join(d["product"]["ids"]) if d["product"]["specified"] else "not named in the question"))
    lines.append("  |  ".join(meta))
    if d["notice"]:
        lines.append("note: " + d["notice"])
    for w in d["warnings"]:
        lines.append(f"warning: {w['code']}: {w['detail']}")
    if d["flags"]:
        lines.append("flags: " + ", ".join(d["flags"]))
    lines.append(f"({d['seconds']} s, model: {d['model'] or 'none used'})")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    _utf8()
    ap = argparse.ArgumentParser(prog="fab.cli", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask"); a.add_argument("question"); a.add_argument("--json", action="store_true")
    sub.add_parser("chat")
    sub.add_parser("health")
    sub.add_parser("models")
    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=8000)
    args = ap.parse_args(argv)

    if args.cmd == "models":
        try:
            for m in GroqLLM().list_models():
                print(m)
            return 0
        except LLMError as e:
            print(f"Could not list models: {e}", file=sys.stderr)
            return 2
    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("fab.api:app", host="127.0.0.1", port=args.port)
        return 0

    try:
        assistant = build_assistant()
    except Exception as e:  # noqa: BLE001
        print(f"Could not start the assistant: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
        return 2
    if args.cmd == "health":
        print(json.dumps(assistant.health(), indent=2))
        return 0
    if args.cmd == "ask":
        try:
            d = assistant.ask(args.question).to_dict()
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 1
        print(json.dumps(d, indent=2, ensure_ascii=False) if args.json else render(d))
        return 0
    # chat
    print("Ask a question about the FAB Personal Loan Key Facts Statement. Empty line to stop. (No real customer data, please.)")
    while True:
        try:
            q = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q:
            break
        try:
            print(render(assistant.ask(q).to_dict()))
        except ValueError as e:
            print(e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
