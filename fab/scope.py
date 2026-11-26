"""What a question is allowed to use: the built-in FAB KFS (the default, exactly as before) or one or more UPLOADED documents.

The scope changes wording and which checks apply, nothing else:
  KFS_SCOPE        fact-table guardrails (every figure must be in the fact table, product columns, "starting from" rates), KFS safety replies.
  documents_scope  no fact table exists for uploaded documents, so the fact-table checks are off and the evidence check carries the load: every figure in
                   an answer must appear in the evidence it cites. Out-of-scope topic rules (other products, other banks) are off because an uploaded
                   document may be about anything. Safety (lost card, fraud) and refusal rules (loan decisions, other people's accounts, prompt probes) stay on.
Uploaded documents are never verified, so answers carry a notice and the "require verified" switch refuses them.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import config

KFS_LABEL = f"the {config.DOC_TITLE.split(' (')[0].replace('FAB Personal Loan: ', 'FAB Personal Loan ')} (KFS), November 2026, Version 18"


@dataclass(frozen=True)
class Scope:
    name: str = "kfs"
    label: str = KFS_LABEL
    not_stated_text: str = "This is not stated in the Key Facts Statement."
    not_covered_text: str = "This is not stated in the Key Facts Statement I have, so I can't answer it. Please ask the bank."
    unverified_text: str = "I can't release figures yet: the fact table behind my answers has not been independently verified. Please ask the bank."
    check_facts: bool = True
    facts_status: str | None = None          # None = use the fact index's own status
    notice: str = ""                         # None/"" = the standard KFS notice is added by the pipeline when facts are unverified
    safety_scope: str = "kfs"
    documents: tuple = field(default_factory=tuple)     # ({document_id, title, version}, ...) for uploaded-document scopes


KFS_SCOPE = Scope()


def documents_scope(docs: list[dict]) -> Scope:
    desc = "; ".join(f"{d['display_name']} (version {d['version']})" for d in docs)
    return Scope(name="documents", label=f"the uploaded document(s): {desc}",
                 not_stated_text="This is not stated in the supplied document.",
                 not_covered_text="This is not stated in the supplied document(s), so I can't answer it.",
                 unverified_text="I can't release answers from uploaded documents yet: they have not been reviewed or verified.",
                 check_facts=False, facts_status="NO_FACT_TABLE",
                 notice="This answer is based on an uploaded document that has not been reviewed, verified or licence-approved.",
                 safety_scope="documents", documents=tuple(dict(document_id=d["document_id"], title=d["display_name"], version=d["version"]) for d in docs))
