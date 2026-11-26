# Metadata schema (PROPOSED, not approved)

Status: **PROPOSED.** Only the *fact table* and *relevance label* layouts below are built, as UNVERIFIED drafts, so the owner can
review them. Clause metadata is not built, because no chunking strategy is approved.

## 1. Document metadata (checked against the real PDF)

| Field | Value | Source / note |
|---|---|---|
| document_id | FAB-PL-KFS-V18-2026-11 | our own ID |
| bank_name | First Abu Dhabi Bank PJSC | page 1 header |
| document_title | FAB Personal Loan: Key Facts Statement (conventional) | page 1 |
| document_version | November 2026, Version 18 | page header on every page |
| document_date | only "November 2026" is printed | PDF file date 2026-11-05 is file metadata, not printed text |
| language / pages | English / 6 | checked |
| source_hash | c1ca6cdd…d29bb | matches manifest; checked by `fab.config.verify_pdf` |
| licence_status | **PENDING** | owner/sponsor decision; never set by us |

## 2. Product metadata (read from table position; link to dataset labels is PENDING)

| ID | Column in the KFS | Salary transfer | Employer on FAB list | Collateral |
|---|---|---|---|---|
| P1 | Salary Transfer Loan (fresh, buyout or top-up) | Required | Required | Not required |
| P2 | Same, employer NOT on approved list | Required | Not required | Not required |
| P3 | New to Country / Employment | Required | Required | Not required |
| P4 | Rental Assignment | Required | Required | Assignment of rental income |
| P5 | Fixed Deposit | Not required | Not required | Fixed deposit under lien |

Customer segments printed in the document: UAE Nationals, Expatriates (and "both"). Fees (page 5) and notes (page 6) have **no
product columns**, so they are tagged `ALL`. Page-4 illustrations are tagged `ILLUSTRATION`.

## 3. Fact table: `data/fact_table_DRAFT.csv` (95 rows)

`fact_id, product_id, product_name, fact_name, value_numeric, value_text, unit, operator, qualifier, condition,
customer_segment, validity_scope, applies_to_products, page_number, table_id, source_text, document_id, document_version,
source_hash, flag, extraction_status, review_status, reviewer, reviewer_notes`

Changes against the master prompt's list, and why:
- added `operator` values `starting_from`, `up_to`, `minimum`, `maximum`, `range_minimum/maximum`: keeps "starting from" rates from
  becoming guaranteed rates;
- added `applies_to_products` and `flag`: fee rows apply document-wide; flags point to known-issues items without resolving them;
- `extraction_status` is always UNVERIFIED and `review_status` always PENDING; `reviewer` stays empty until a second person acts.

## 4. Relevance labels: `data/relevance_labels_DRAFT.csv` (3,143 rows)

One row per question: `relevant_fact_ids`, `evidence_pages`, `expected_behaviour` (ANSWER_FROM_KFS / PARTLY_STATED /
NOT_STATED_HANDOFF), `relevant_product_ids` (= PENDING_MAPPING). Written per intent, so they are drafts of the *intent*, not
a judgement on each wording.

## 5. Clause metadata (PROPOSED, not built)

`chunk_id, parent_chunk_id, document_id, product_id, topic, section_name, clause_type, page_start, page_end, table_id, row_id,
column_id, source_bbox, extraction_method, source_hash`. The extraction output (`data/extraction/tables.json`) already carries
page, table_id, row label, product ids and bbox for every cell, so these fields can be filled once chunking is approved.
