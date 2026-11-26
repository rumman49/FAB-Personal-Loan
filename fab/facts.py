"""Milestone 2, step 2: the DRAFT fact table. One row per numerical figure, as printed in the KFS.

Status of this file: PROPOSED schema, AI-extracted rows. Every row is extraction_status = UNVERIFIED and
review_status = PENDING. The reviewer column stays empty: the second-person check belongs to the owner or sponsor.

Rules followed here:
 * values are copied as printed; nothing is calculated, rounded, merged across products, or resolved when sources disagree;
 * "starting from" stays a floor ("operator" = starting_from), never a guaranteed rate;
 * the product column comes from the table position (fab/extract.py), not from the order of the text;
 * the fee table (page 5) and the notes (page 6) have no product columns, so they are marked "ALL" (document-wide) and
   that applicability is itself flagged for the sponsor;
 * the page-4 illustrations are examples, tied to no product column ("ILLUSTRATION"), never to be quoted as a product rate.

Run:  python -m fab.facts   (writes data/fact_table_DRAFT.csv)
"""
from __future__ import annotations

import csv

from . import config
from .extract import PRODUCTS

NAMES = dict(PRODUCTS)
COLUMNS = [
    "fact_id", "product_id", "product_name", "fact_name", "value_numeric", "value_text", "unit", "operator", "qualifier",
    "condition", "customer_segment", "validity_scope", "applies_to_products", "page_number", "table_id", "source_text",
    "document_id", "document_version", "source_hash", "flag", "extraction_status", "review_status", "reviewer", "reviewer_notes",
]
ALL5 = "P1;P2;P3;P4;P5"
NAT, EXP, BOTH = "UAE Nationals", "Expatriates", "UAE Nationals and expatriates"

# flag codes (informational; none of them resolves anything)
CONFLICT = "CONFLICT_SEE_KNOWN_ISSUES_A"      # 06-known-issues.md section A lists a different figure in another project source
NOT_STATED_VAT = "VAT_NOT_STATED_IN_KFS"
ILLUS = "ILLUSTRATIVE_NOT_A_PRODUCT_RATE"
SPONSOR = "PENDING_SPONSOR_DECISION"

ROWS: list[dict] = []


def add(pid, name, num, unit, text, src, page, table, *, op="", qual="", cond="", seg="", scope="", applies=None, flag=""):
    ROWS.append(dict(product_id=pid, fact_name=name, value_numeric=num, unit=unit, value_text=text, source_text=src,
                     page_number=page, table_id=table, operator=op, qualifier=qual, condition=cond, customer_segment=seg,
                     validity_scope=scope, applies_to_products=applies or (pid if pid in NAMES else ""), flag=flag))


# ---------------------------------------------------------------- page 1: interest rate (table T-P1)
T1 = "T-P1"
add("P1", "fixed_interest_rate", 5.40, "percent_per_year", "5.40%", "Fixed interest rates starting from 5.40%", 1, T1, op="starting_from", seg=NAT, scope="advertised starting rate, not guaranteed")
add("P1", "variable_interest_rate", 5.95, "percent_per_year", "5.95%", "Variable rates starting from 5.95%", 1, T1, op="starting_from", seg=NAT, scope="advertised starting rate, not guaranteed")
add("P1", "fixed_interest_rate", 5.74, "percent_per_year", "5.74%", "Fixed interest rates starting from 5.74%", 1, T1, op="starting_from", seg=EXP, scope="advertised starting rate, not guaranteed")
add("P1", "variable_interest_rate", 6.95, "percent_per_year", "6.95%", "Variable rates starting from 6.95%", 1, T1, op="starting_from", seg=EXP, scope="advertised starting rate, not guaranteed")
add("P2", "fixed_interest_rate", 8.99, "percent_per_year", "8.99%", "Fixed interest rates starting from 8.99%", 1, T1, op="starting_from", seg=NAT, scope="advertised starting rate, not guaranteed")
add("P2", "fixed_interest_rate", 11.99, "percent_per_year", "11.99%", "Fixed interest rates starting from 11.99%", 1, T1, op="starting_from", seg=EXP, scope="advertised starting rate, not guaranteed")
add("P3", "fixed_interest_rate", 12.75, "percent_per_year", "12.75%", "Fixed interest rate of 12.75%", 1, T1, op="equals_as_printed", qual="printed without 'starting from'", scope="as printed; see page 3: actual rate depends on credit and affordability assessment")
add("P4", "variable_rate_margin_over_base_rate", 2, "percent_over_base_rate", "Base Rate + 2%", "Base Rate + 2% if property is mortgage free", 1, T1, op="plus", cond="property is mortgage free", scope="variable; Base Rate is the bank's internal Base Rate (value on bank website, not in KFS)")
add("P4", "variable_rate_margin_over_base_rate", 3, "percent_over_base_rate", "Base Rate + 3%", "Base Rate + 3% if property is mortgaged to another bank", 1, T1, op="plus", cond="property is mortgaged to another bank", scope="variable; Base Rate is the bank's internal Base Rate (value on bank website, not in KFS)")
add("P5", "fixed_interest_rate", 4.74, "percent_per_year", "4.74%", "Fixed interest rates starting from 4.74%", 1, T1, op="starting_from", scope="advertised starting rate, not guaranteed")

# ---------------------------------------------------------------- page 2: amounts, grace, insurance, tenor (table T-P2)
T2 = "T-P2"
add("P1", "maximum_loan_amount", 5000000, "AED", "AED 5 million", "Up to AED 5 million for UAE Nationals", 2, T2, op="up_to", seg=NAT)
add("P1", "maximum_loan_amount", 2000000, "AED", "AED 2 million", "AED 2 million for expatriates", 2, T2, op="up_to", seg=EXP)
add("P2", "maximum_loan_amount", 500000, "AED", "AED 500,000", "Up to AED 500,000 for UAE Nationals and expatriates", 2, T2, op="up_to", seg=BOTH)
add("P3", "maximum_loan_amount", 600000, "AED", "AED 600,000", "Up to AED 600,000 for UAE Nationals and expatriates", 2, T2, op="up_to", seg=BOTH)
add("P4", "maximum_loan_amount", 2000000, "AED", "AED 2 million", "Up to AED 2 million for UAE Nationals", 2, T2, op="up_to", seg=NAT)
add("P5", "maximum_loan_amount", 5000000, "AED", "AED 5 million", "Up to AED 5 million or 95% of the fixed deposit amount (whichever is lower)", 2, T2, op="up_to", qual="the lower of this and 95% of the fixed deposit amount", seg=BOTH)
add("P5", "maximum_loan_share_of_fixed_deposit", 95, "percent_of_fixed_deposit", "95% of the fixed deposit amount", "95% of the fixed deposit amount (whichever is lower)", 2, T2, op="up_to", qual="the lower of this and AED 5 million", seg=BOTH)
for pid, seg, days, src in [
    ("P1", NAT, 365, "Up to 365 days grace period before the first instalment for UAE Nationals"),
    ("P1", EXP, 120, "120 days for expatriates"),
    ("P2", BOTH, 45, "Up to 45 days grace period before the first instalment for both UAE Nationals and expatriates"),
    ("P3", NAT, 150, "Up to 150 days grace period before the first instalment for UAE Nationals"),
    ("P3", EXP, 90, "90 days for expatriates"),
    ("P4", NAT, 90, "Up to 90 days grace period before the first instalment for UAE Nationals"),
    ("P4", EXP, 90, "90 days for expatriates"),
    ("P5", BOTH, 45, "Up to 45 days grace period before the first instalment for both UAE Nationals and expatriates"),
]:
    add(pid, "first_instalment_grace_period", days, "days", f"{days} days", src, 2, T2, op="up_to", seg=seg)
for pid in ("P1", "P2", "P3", "P4"):
    add(pid, "approved_insurance_providers_offered", 3, "count", "3 insurance providers", "choose from 3 insurance providers approved by the Bank", 2, T2,
        qual="mandatory comprehensive personal life insurance; the cell spans the first four product columns")
for pid in ("P1", "P2", "P3", "P4", "P5"):
    add(pid, "minimum_loan_period", 6, "months", "6 months", "Minimum: 6 months", 2, T2, op="minimum",
        **({"qual": "see the separate P1 row for introductory variable rate loans"} if pid == "P1" else {}))
    add(pid, "maximum_loan_period", 48, "months", "48 months", "Maximum: 48 months", 2, T2, op="maximum")
add("P1", "minimum_loan_period", 12, "months", "12 months", "12 months if it is an introductory variable rate loan", 2, T2, op="minimum", cond="introductory variable rate loan")

# ---------------------------------------------------------------- page 3: Ministry of Defense tenor note, eligibility (table T-P3)
T3 = "T-P3"
for pid in ("P1", "P2", "P3"):
    add(pid, "maximum_loan_period", 60, "months", "60 months", "60 months for UAE Nationals employed with the Ministry of Defense", 3, T3, op="maximum",
        cond="UAE Nationals employed with the Ministry of Defense", seg=NAT,
        qual="note sits under the Loan period row, which continues from page 2; it appears under P1, P2 and P3 only")
add("P1", "minimum_salary", 7000, "AED", "AED 7,000", "Minimum salary requirement is AED 7,000", 3, T3, op="minimum")
add("P1", "minimum_length_of_service", 6, "months", "6 months or confirmed in employment", "Minimum length of service with current employer is 6 months or confirmed in employment", 3, T3, op="minimum", qual="or confirmed in employment")
add("P2", "minimum_salary", 10000, "AED", "AED 10,000", "Minimum salary requirement is AED 10,000 with 9 months employment tenure in current organization", 3, T3, op="minimum", qual="with 9 months employment tenure in current organization")
add("P2", "minimum_employment_tenure", 9, "months", "9 months", "9 months employment tenure in current organization", 3, T3, op="minimum")
add("P3", "minimum_salary", 10000, "AED", "AED 10,000", "Minimum salary requirement is AED 10,000", 3, T3, op="minimum")

# ---------------------------------------------------------------- page 4: illustrations (no product column)
T4 = "T-P4"
IL = dict(scope="illustration only; indicative; individual rates are given on application", flag=ILLUS)
fixed = [("illustration_loan_amount", 250000, "AED", "AED 250,000", "Loan amount: AED 250,000"),
         ("illustration_tenor", 48, "months", "48 months", "Tenor: 48 months"),
         ("illustration_fixed_interest_rate", 3.99, "percent_per_year", "3.99%", "interest rate: 3.99%"),
         ("illustration_days_before_first_payment", 90, "days", "90 (grace period)", "No. of days before first payment: 90 (grace period)"),
         ("illustration_emi", 5681.46, "AED", "AED 5,681.46", "Indicative Equated Monthly Instalment (EMI): AED 5,681.46"),
         ("illustration_total_interest", 22710.08, "AED", "AED 22,710.08", "Total interest on the loan: AED 22,710.08")]
for n, v, u, t, s in fixed:
    add("ILLUSTRATION", n, v, u, t, s, 4, T4, cond="Illustrative fixed rate loan calculation", **IL)
var = [("illustration_loan_amount", 250000, "AED", "AED 250,000", "Loan amount: AED 250,000"),
       ("illustration_tenor", 48, "months", "48 months", "Tenor: 48 months"),
       ("illustration_base_rate", 7.25, "percent_per_year", "7.25%", "which for the purpose of the illustration is considered as 7.25%"),
       ("illustration_margin", -3.36, "percent", "-3.36%", "Margin on the loan: -3.36%"),
       ("illustration_floor_rate", 3.89, "percent_per_year", "3.89%", "Floor rate: 3.89%"),
       ("illustration_interest_rate", 3.89, "percent_per_year", "3.89%", "7.25% -3.36%=3.89%"),
       ("illustration_days_before_first_payment", 90, "days", "90 (grace period)", "No. of days before first payment: 90 (grace period)"),
       ("illustration_emi", 5669.27, "AED", "AED 5,669.27", "Indicative Equated Monthly Instalment (EMI): AED 5,669.27"),
       ("illustration_total_interest", 22124.96, "AED", "AED 22,124.96", "Total interest on the loan: AED 22,124.96")]
for n, v, u, t, s in var:
    add("ILLUSTRATION", n, v, u, t, s, 4, T4, cond="Illustrative standard variable rate loan calculation", **IL)
intro = [("illustration_loan_amount", 250000, "AED", "AED 250,000", "Loan amount: AED 250,000", "whole loan"),
         ("illustration_tenor", 48, "months", "48 Months", "Tenor: 48 Months", "whole loan"),
         ("illustration_base_rate", 7.25, "percent_per_year", "7.25%", "considered as 7.25%", "whole loan"),
         ("illustration_days_before_first_payment", 90, "days", "90 (grace period)", "No. of days before first payment: 90 (grace period)", "whole loan"),
         ("illustration_introductory_period", 9, "months", "first 9 months", "Introductory rate period: first 9 months", "introductory period"),
         ("illustration_margin", -3.46, "percent", "-3.46%", "Margin on the loan: -3.46%", "introductory period"),
         ("illustration_floor_rate", 3.79, "percent_per_year", "3.79%", "Floor rate: 3.79% (lowest possible rate if the Base Rate drops)", "introductory period"),
         ("illustration_interest_rate", 3.79, "percent_per_year", "3.79%", "3.46%=3.79%", "introductory period"),
         ("illustration_margin", -3.36, "percent", "-3.36%", "Margin on the loan: -3.36%", "after the introductory period"),
         ("illustration_floor_rate", 3.79, "percent_per_year", "3.79%", "Floor rate: 3.79% (lowest possible rate if the Base Rate drops)", "after the introductory period"),
         ("illustration_interest_rate", 3.89, "percent_per_year", "3.89%", "3.36%=3.89%", "after the introductory period"),
         ("illustration_emi", 5666.98, "AED", "AED 5,666.98", "Indicative Equated Monthly Instalment (EMI): AED 5,666.98", "whole loan"),
         ("illustration_total_interest", 22015.04, "AED", "AED 22,015.04", "Total interest on the loan: AED 22,015.04", "whole loan")]
for n, v, u, t, s, phase in intro:
    add("ILLUSTRATION", n, v, u, t, s, 4, T4, cond=f"Illustrative introductory variable rate loan calculation; {phase}", **IL)

# ---------------------------------------------------------------- page 5: fees and charges (no product columns)
T5 = "T-P5"
FEE = dict(scope="fee table has no product columns; applies to all five products as printed (sponsor to confirm)", applies=ALL5)
add("ALL", "processing_fee_rate", 1.05, "percent_of_principal_loan_amount", "1.05% of the principal loan amount (one time payment)", "1.05% of the principal loan amount (one time payment)", 5, T5, op="rate", flag=f"{CONFLICT};{NOT_STATED_VAT}", **FEE)
add("ALL", "processing_fee_minimum", 525, "AED", "AED 525", "Subject to a minimum of AED 525", 5, T5, op="minimum", flag=f"{CONFLICT};{NOT_STATED_VAT}", **FEE)
add("ALL", "processing_fee_maximum", 2625, "AED", "AED 2,625", "maximum of AED 2,625", 5, T5, op="maximum", flag=f"{CONFLICT};{NOT_STATED_VAT}", **FEE)
add("ALL", "late_payment_fee_rate", 2.10, "percent_of_principal_balance", "2.10% of the principal balance amount", "2.10% of the principal balance amount", 5, T5, op="rate", flag=CONFLICT, **FEE)
add("ALL", "late_payment_fee_minimum", 52.5, "AED", "AED 52.5", "Subject to a minimum of AED 52.5", 5, T5, op="minimum", flag=CONFLICT, **FEE)
add("ALL", "late_payment_fee_maximum", 210, "AED", "AED 210", "maximum of AED 210", 5, T5, op="maximum", flag=CONFLICT, **FEE)
add("ALL", "early_settlement_fee_rate", 1.05, "percent_of_principal_balance", "1.05% of the principal balance amount", "1.05% of the principal balance amount", 5, T5, op="rate", flag=CONFLICT, **FEE)
add("ALL", "early_settlement_fee_maximum", 10500, "AED", "AED 10,500", "Subject to a maximum of AED 10,500", 5, T5, op="maximum", flag=f"{CONFLICT};{NOT_STATED_VAT}", **FEE)
LI = dict(scope="paid to the insurance provider; not applicable to a loan against fixed deposits (P5)", applies="P1;P2;P3;P4")
add("ALL", "life_insurance_fee_upfront_minimum", 1, "percent_of_approved_loan_amount", "1%", "If charged upfront: 1% - 1.50% of approved loan amount", 5, T5, op="range_minimum", cond="if charged upfront", **LI)
add("ALL", "life_insurance_fee_upfront_maximum", 1.50, "percent_of_approved_loan_amount", "1.50%", "If charged upfront: 1% - 1.50% of approved loan amount", 5, T5, op="range_maximum", cond="if charged upfront", **LI)
add("ALL", "life_insurance_fee_monthly_minimum", 0.0169, "percent_per_month_of_outstanding_balance", "0.0169%", "0.0169%-0.0199% per month on the total outstanding balance", 5, T5, op="range_minimum", cond="if charged on a monthly basis", qual="or as agreed in the Personal Loan contract", **LI)
add("ALL", "life_insurance_fee_monthly_maximum", 0.0199, "percent_per_month_of_outstanding_balance", "0.0199%", "0.0169%-0.0199% per month on the total outstanding balance", 5, T5, op="range_maximum", cond="if charged on a monthly basis", qual="or as agreed in the Personal Loan contract", **LI)
add("ALL", "instalment_deferral_fee", 105, "AED_per_deferment", "AED 105 per deferment", "AED 105 per deferment", 5, T5, op="fixed", **FEE)
add("ALL", "loan_rescheduling_fee", 262.5, "AED", "AED 262.5", "AED 262.5", 5, T5, op="fixed", **FEE)
add("ALL", "loan_cancellation_fee", 105, "AED", "AED 105", "AED 105", 5, T5, op="fixed", cond="only for cancellations made after the cooling off period and before loan disbursement", **FEE)
add("ALL", "cooling_off_period", 5, "business_days", "5 business days", "cooling off period of 5 business days", 5, T5, op="fixed", flag=CONFLICT, **FEE)

# ---------------------------------------------------------------- page 6: notes (no product columns)
T6 = "T-P6"
NOTE = dict(scope="general note; no product column", applies=ALL5)
add("ALL", "notice_period_for_changes_to_terms", 60, "days_written_notice", "60 days written notice", "60 days written notice prior to making such changes", 6, T6, op="fixed", **NOTE)
add("ALL", "introductory_variable_discount_period", 9, "months", "first nine months", "only applicable for the first nine months", 6, T6, op="fixed", cond="introductory variable rate loan", **NOTE)
add("ALL", "complaint_resolution_period_before_ombudsman", 30, "business_days", "30 business days", "unable to resolve your complaint within 30 business days", 6, T6, op="fixed", qual="after this period, or if not satisfied with the outcome, the customer may refer to Sanadak", **NOTE)


def build_rows() -> list[dict]:
    sha = config.sha256_of(config.PDF_PATH)
    out = []
    for n, r in enumerate(ROWS, 1):
        pid = r["product_id"]
        row = {c: "" for c in COLUMNS}
        row.update(r)
        row.update(fact_id=f"F{n:03d}", product_name=NAMES.get(pid, "Document-wide (no product column)" if pid == "ALL" else "Illustration (no product column)"),
                   document_id=config.DOC_ID, document_version=config.DOC_VERSION, source_hash=sha,
                   extraction_status="UNVERIFIED", review_status="PENDING", reviewer="", reviewer_notes="")
        out.append(row)
    return out


def main() -> None:
    config.verify_pdf()
    rows = build_rows()
    config.DATA_DIR.mkdir(exist_ok=True)
    path = config.DATA_DIR / "fact_table_DRAFT.csv"
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} draft fact rows written to {path} (all UNVERIFIED, review PENDING)")


if __name__ == "__main__":
    main()
