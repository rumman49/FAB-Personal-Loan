"""Milestone 2, step 3: DRAFT relevance labels for the 3,143 questions.

What a label says: "to answer this question, these fact rows and these PDF pages are the evidence", plus what the right
behaviour is when the KFS is silent. Labels are written once per intent and joined onto every question of that intent.

All labels are AI-written drafts: label_status = UNVERIFIED, review_status = PENDING. The dataset's example_answer and cite_1
columns are NOT used (they are unapproved drafts and point at folders that are not part of this project).

PENDING: the two dataset product labels ("personal loan with salary transfer" / "... without salary transfer") are not mapped
to the five KFS product columns. Until the owner decides, relevant_product_ids is the literal text PENDING_MAPPING.

Run:  python -m fab.labels   (writes data/relevance_labels_DRAFT.csv)
"""
from __future__ import annotations

import csv

from . import config
from .facts import build_rows

QUESTIONS = config.ROOT.parent / "Project-Guidance" / "02-questions" / "first-task-questions.csv"

ANSWER, PARTLY, NOT_STATED = "ANSWER_FROM_KFS", "PARTLY_STATED", "NOT_STATED_HANDOFF"
# intent_name -> (fact names that are evidence, extra evidence pages with no numeric fact, expected behaviour, note)
INTENT_LABELS = {
    "key_facts": (["fixed_interest_rate", "variable_interest_rate", "variable_rate_margin_over_base_rate", "maximum_loan_amount",
                   "minimum_loan_period", "maximum_loan_period", "processing_fee_rate"], [1, 2, 5], ANSWER, "broad summary question"),
    "settle_early": (["early_settlement_fee_rate", "early_settlement_fee_maximum"], [6], ANSWER, "page 6 note: cancelling after disbursal is treated as early settlement; fee figures conflict with other project sources, quote KFS and flag"),
    "late_fee": (["late_payment_fee_rate", "late_payment_fee_minimum", "late_payment_fee_maximum"], [], ANSWER, "figures conflict with benchmark; quote KFS only"),
    "late_fee_cap": (["late_payment_fee_maximum"], [], ANSWER, "cap = maximum; figures conflict with benchmark"),
    "rate_type": (["fixed_interest_rate", "variable_interest_rate", "variable_rate_margin_over_base_rate"], [1, 3], ANSWER, "starting-from rates must not be stated as the customer's rate"),
    "fee_list": ([n for n in ["processing_fee_rate", "processing_fee_minimum", "processing_fee_maximum", "late_payment_fee_rate", "late_payment_fee_minimum",
                              "late_payment_fee_maximum", "early_settlement_fee_rate", "early_settlement_fee_maximum", "life_insurance_fee_upfront_minimum",
                              "life_insurance_fee_upfront_maximum", "life_insurance_fee_monthly_minimum", "life_insurance_fee_monthly_maximum",
                              "instalment_deferral_fee", "loan_rescheduling_fee", "loan_cancellation_fee"]], [], ANSWER, "whole fee table, page 5"),
    "vat_on_fees": (["processing_fee_rate"], [5], NOT_STATED, "KFS does not mention VAT: say not stated and offer a person"),
    "min_salary": (["minimum_salary"], [3], ANSWER, "P4/P5 have no minimum salary figure ('Applicable only to banking customers' / 'Not applicable')"),
    "max_tenor": (["maximum_loan_period"], [2, 3], ANSWER, "60 months applies only to UAE Nationals employed with the Ministry of Defense, under P1-P3"),
    "job_tenure": (["minimum_length_of_service", "minimum_employment_tenure"], [3], ANSWER, "P3 has no minimum length of service (visa issued or under process)"),
    "no_salary_transfer": ([], [1, 2], ANSWER, "'Salary transfer to FAB' row (page 2): Required for P1-P4, Not required for P5; no numeric fact"),
    "part_payment": ([], [], NOT_STATED, "known-issues B: not stated in the KFS"),
    "payment_holiday": (["instalment_deferral_fee", "first_instalment_grace_period"], [2, 5], PARTLY, "KFS gives the deferral fee and first-instalment grace only; deferral rules not stated"),
    "top_up": ([], [1], PARTLY, "'top-up' appears only in product names (page 1); no top-up terms stated"),
    "death_cover": (["life_insurance_fee_upfront_minimum", "life_insurance_fee_upfront_maximum", "life_insurance_fee_monthly_minimum",
                     "life_insurance_fee_monthly_maximum", "approved_insurance_providers_offered"], [2, 5, 6], PARTLY, "cost range only; policy terms are in a separate document (known-issues B)"),
    "cancel_after_signing": (["cooling_off_period", "loan_cancellation_fee"], [5, 6], ANSWER, "cooling-off figure conflicts with policy pack ('verify'); quote KFS and flag"),
    "cancel_application": (["cooling_off_period", "loan_cancellation_fee"], [5, 6], ANSWER, "page 6 note: after disbursal it is treated as early settlement"),
    "move_loan_here": ([], [1], PARTLY, "'buyout' appears only in product names (page 1); no process stated"),
    "reschedule": (["loan_rescheduling_fee"], [5], PARTLY, "fee stated; process not stated: hand over"),
    "complaint_time": (["complaint_resolution_period_before_ombudsman"], [6], ANSWER, "30 business days, then Sanadak"),
    "complaint_how": ([], [6], PARTLY, "KFS names Sanadak and the bank mailbox for terms queries; do not add other contact details"),
    "not_happy_complaint": (["complaint_resolution_period_before_ombudsman"], [6], ANSWER, "right to refer to Sanadak"),
    "max_amount": (["maximum_loan_amount", "maximum_loan_share_of_fixed_deposit"], [2], ANSWER, "per product column and customer segment; never state what a customer will get"),
}

COLS = ["question_id", "intent_name", "answer_kind", "dataset_product_label", "relevant_product_ids", "relevant_fact_ids",
        "relevant_fact_names", "evidence_pages", "expected_behaviour", "label_note", "label_status", "review_status", "reviewer"]


def build_labels() -> list[dict]:
    facts = build_rows()
    by_name: dict[str, list[dict]] = {}
    for f in facts:
        by_name.setdefault(f["fact_name"], []).append(f)
    for intent, (names, _, _, _) in INTENT_LABELS.items():
        unknown = [n for n in names if n not in by_name]
        assert not unknown, (intent, unknown)           # a label may only point at facts that exist
    out = []
    with open(QUESTIONS, encoding="utf-8", newline="") as fh:
        for q in csv.DictReader(fh):
            names, extra_pages, behaviour, note = INTENT_LABELS[q["intent_name"]]
            fs = [f for n in names for f in by_name[n]]
            pages = sorted({f["page_number"] for f in fs} | set(extra_pages))
            out.append(dict(question_id=q["id"], intent_name=q["intent_name"], answer_kind=q["answer_kind"],
                            dataset_product_label=q["product"] or "(none)", relevant_product_ids="PENDING_MAPPING",
                            relevant_fact_ids=";".join(f["fact_id"] for f in fs), relevant_fact_names=";".join(names),
                            evidence_pages=";".join(map(str, pages)), expected_behaviour=behaviour, label_note=note,
                            label_status="UNVERIFIED", review_status="PENDING", reviewer=""))
    return out


def main() -> None:
    rows = build_labels()
    path = config.DATA_DIR / "relevance_labels_DRAFT.csv"
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} draft question labels written to {path} (all UNVERIFIED, review PENDING)")


if __name__ == "__main__":
    main()
