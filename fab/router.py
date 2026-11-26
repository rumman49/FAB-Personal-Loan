"""Router CANDIDATES (answer kind + intent + products named in the text). None is chosen: the owner asked for a comparison first.

  RuleRouter   hand-written patterns, written from the TRAIN wording only (core questions listed in docs/PROGRESS.md). No training step.
  TfidfRouter  TF-IDF (word 1-2 grams + character 2-5 grams, which helps with typos) + logistic regression. Fixed settings, no tuning.

Both see the question with the dataset's two product phrases masked ("personal loan with/without salary transfer" -> <product>). Those phrases
describe the product, not the intent, and "without salary transfer" would otherwise be mistaken for the no_salary_transfer topic.
This is dataset-specific masking; it does NOT map the two labels to KFS products (that mapping is PENDING).

The answer kind is looked up from the intent (in the dataset every intent has exactly one answer kind). Products named in the text come from
fab/products.py. Safety and refusal are handled BEFORE routing (fab/safety.py), not here.
"""
from __future__ import annotations

import csv
import re

from . import config
from .pipeline import Route
from .products import detect_products
from .split import QUESTIONS

_MASK = re.compile(r"personal\s+loan\s+(with|without)\s+salary\s+transfer", re.IGNORECASE)
UNKNOWN = "UNKNOWN"


def mask(text: str) -> str:
    return _MASK.sub("<product>", text.lower())


def kind_by_intent() -> dict[str, str]:
    out: dict[str, set[str]] = {}
    with open(QUESTIONS, encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            out.setdefault(r["intent_name"], set()).add(r["answer_kind"])
    assert all(len(v) == 1 for v in out.values()), "an intent has more than one answer kind"
    return {k: next(iter(v)) for k, v in out.items()}


# Ordered: the first match wins, so the specific patterns come before the general ones.
RULES: list[tuple[str, str]] = [
    ("cancel_after_signing", r"cancel.*after\s+(i\s+)?sign"),
    ("cancel_application", r"cancel.*application"),
    ("not_happy_complaint", r"not\s+happy.*complaint|complaint.*(not\s+happy|handled)"),
    ("complaint_time", r"how\s+long.*(answer|respond|resolve).*complaint|complaint.*how\s+long"),
    ("complaint_how", r"how\s+do\s+i\s+(make|file|raise|lodge)\s+a\s+complaint"),
    ("death_cover", r"\b(die|dies|death|pass\s+away|passes\s+away)\b"),
    ("fee_list", r"list\s+of\s+fees|all\s+(the\s+)?fees"),
    ("key_facts", r"key\s+facts"),
    ("late_fee_cap", r"(limit|cap|maximum).{0,25}late\s+payment|late\s+payment.{0,25}(limit|cap)"),
    ("late_fee", r"late\s+(payment\s+)?fee"),
    ("part_payment", r"part\s+payment|partial\s+payment"),
    ("payment_holiday", r"payment\s+holiday|skip\s+(a\s+)?payment|defer"),
    ("reschedule", r"reschedul"),
    ("settle_early", r"settle.*early|early\s+settlement|pay\s+off.*early"),
    ("top_up", r"top\s*-?\s*up"),
    ("move_loan_here", r"from\s+another\s+bank|move\s+my|buy\s*out"),
    ("rate_type", r"fixed\s+or\s+variable|rate\s+type"),
    ("vat_on_fees", r"\bvat\b|value\s+added"),
    ("no_salary_transfer", r"without\s+(transferring\s+my\s+salary|a\s+salary\s+transfer)"),
    ("job_tenure", r"in\s+my\s+job\s+for|length\s+of\s+service|months?\s+in\s+my\s+job"),
    ("min_salary", r"minimum\s+salary|need\s+to\s+earn"),
    ("max_tenor", r"longest\s+repayment|how\s+many\s+years|pay\s+back|maximum\s+(tenor|tenure|loan\s+period)"),
    ("max_amount", r"how\s+much.*borrow|most\s+i\s+could\s+get|maximum\s+(loan\s+)?amount|how\s+much\s+(can|could)\s+i\s+(get|borrow)"),
]
_COMPILED = [(i, re.compile(p, re.IGNORECASE)) for i, p in RULES]


class RuleRouter:
    method = "rules"

    def __init__(self):
        self.kinds = kind_by_intent()

    def predict_intent(self, question: str) -> str:
        q = mask(question)
        for intent, rx in _COMPILED:
            if rx.search(q):
                return intent
        return UNKNOWN

    def route(self, question: str) -> Route:
        i = self.predict_intent(question)
        return Route(self.kinds.get(i), None if i == UNKNOWN else i, detect_products(question), self.method)


class TfidfRouter:
    method = "tfidf+logreg"

    def __init__(self):
        self.kinds = kind_by_intent()
        self.model = None

    def fit(self, questions: list[str], intents: list[str]) -> "TfidfRouter":
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import FeatureUnion, Pipeline
        feats = FeatureUnion([("word", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, preprocessor=mask)),
                              ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, preprocessor=mask))])
        self.model = Pipeline([("f", feats), ("lr", LogisticRegression(C=10.0, max_iter=2000))]).fit(questions, intents)
        return self

    def predict_intent(self, question: str) -> str:
        return str(self.model.predict([question])[0])

    def predict_many(self, questions: list[str]) -> list[str]:
        return [str(x) for x in self.model.predict(questions)]

    def route(self, question: str) -> Route:
        proba = self.model.predict_proba([question])[0]
        best = int(proba.argmax())
        i = str(self.model.classes_[best]) if hasattr(self.model, "classes_") else str(self.model.predict([question])[0])
        return Route(self.kinds.get(i), i, detect_products(question), self.method, round(float(proba[best]), 3))
