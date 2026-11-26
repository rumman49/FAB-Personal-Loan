# Progress tracker (the only one)

Labels: PROPOSED / APPROVED / PENDING / PASS / FAIL / BLOCKED / NOT TESTED. Last updated 2026-11-25 (multi-document library added).

## Milestones

| # | Milestone | Status |
|---|---|---|
| 1 | Discovery and Setup | **PASS** |
| 2 | PDF Data Engineering | **Built, UNVERIFIED.** Second-person review PENDING |
| 3 | RAG Research | Stages A, B, C done (PRELIMINARY, unverified labels). Owner chose e5 on "product cell -> whole row" for now. Stages D (rerankers), E (metadata filtering), F (best combination) not started |
| 4 | AI Development | **The assistant now runs end to end** (CLI + FastAPI). Groq answer model PASSED a live call (2026-11-25); backend serves the frontend's `/api/health` and `/api/chat` |
| 5 | Evaluation and Handover | NOT STARTED (needs verified facts and the owner's probe sets) |
| 4b | Multi-document library (owner request 2026-11-25) | **Built and tested** (below). Chunking for uploaded documents is PRELIMINARY (never benchmarked) |
| 6 | Web frontend (approved in scope) | NOT STARTED. A separate session will build it against `POST /ask` and `GET /health` |

Tests: **222 passed, 1 skipped, 1 expected failure** (`python -m pytest -q`). The skipped test is the LIVE Groq call (it only runs with FAB_LIVE_GROQ=1; it PASSED live on 2026-11-25).
The expected failure documents a known router weakness (below).

## What runs now (2026-11-25)

Question -> safety rules (lost card, fraud, refusal, out of scope) -> router (TF-IDF + logistic regression, a candidate) -> e5 retrieval (whole table row,
with row label and page) -> covered? -> [optional: facts must be verified] -> Groq answer -> guardrails + citation checks -> answer with a code-written
`Source:` line -> request log (`logs/requests.jsonl`, git-ignored).

| Piece | File | Status |
|---|---|---|
| CLI: `ask`, `chat`, `health`, `models`, `serve` | `fab/cli.py` | Run by hand: PASS |
| FastAPI: `GET /health`, `POST /ask`, docs at `/docs` | `fab/api.py` | Run over real HTTP: PASS (health, safety, no-key fallback, empty/blank question) |
| Assembly, settings, health report | `fab/assistant.py` | Tested |
| Groq adapter | `fab/llm.py` | 24 mock tests PASS and the LIVE test PASSED (harmless question, key from `.env`) |
| Pipeline | `fab/pipeline.py` | Tested end to end with the real e5 retriever, real router and real guardrails; only the model is scripted |
| Safety / refusal rules | `fab/safety.py` | DRAFT. 0 of 3,143 in-scope dataset questions wrongly blocked. Recall on real probes NOT TESTED (no probe set) |
| Guardrails + citation checks | `fab/guardrails.py`, `fab/citations.py` | Tested against the UNVERIFIED fact table |
| Retriever | `fab/retrieval_e5.py` | Preliminary choice, tested with the real model |
| Router candidates | `fab/router.py`, `fab/router_eval.py` | Compared; TF-IDF is plugged in as a replaceable candidate |

### Groq integration (owner decision 2026-11-25, final: Groq for answers; no Ollama, no local LLM)

- Adapter in `fab/llm.py`: key only from `GROQ_API_KEY` or the git-ignored `.env`; never logged or printed (a test checks replies, errors, health and API output); only `https://api.groq.com` (or loopback for tests) is allowed;
  30 s time-out; temperature 0; typed errors for missing key, rate limit (429), time-out, provider error, truncated and empty replies. Each becomes a safe fallback answer (`LLM_UNAVAILABLE` + reason), never a half answer.
- **A question is never sent without evidence:** the adapter refuses a prompt without an evidence block, and the pipeline calls it only when evidence was retrieved and covers the question.
- What goes to Groq: the question, the retrieved KFS text, the system rules. Nothing else. Use no real customer data while testing.
- Model: **`openai/gpt-oss-120b`** (override with `FAB_GROQ_MODEL`). Basis: Groq's own `/models` endpoint listed `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `qwen/qwen3.8-27b` (and audio/guard models) on 2026-11-24, and a real call to both gpt-oss models
  answered a harmless test question with a citation in about 0.5 s. That was done with the key that was later exposed and removed. **Re-check with `python -m fab.cli models` once a new key is set.** Free-tier limits and terms: NOT reviewed.
- `max_tokens` 1,200 is a ceiling that leaves room for hidden reasoning in some models; the real length limits are the 120-word prompt rule and the 150-word guardrail. **Not verified live.**
- Old Ollama code removed: `tools/ask.py`, `tools/embed_search.py`, `tools/evaluate.py` and their tests. Benchmark results, models and `Project-Guidance/` untouched. The nomic baseline was dropped (never run).
- Security: `.env` is git-ignored (checked); the repo has no commits; no file contains a key; `.env` is empty. **The owner must create a new key** (the old one was exposed in chat and was not reused).

### Decisions and checks added while building

- **Gap found and closed:** the first end-to-end test showed a model could cite evidence [1] (a page-1 row) for a figure that lives on page 5, and the Source line would say page 1. Citation checks only verified that the marker and page existed.
  New check: every figure in a sentence must appear in the evidence item that sentence cites (`number_not_in_cited_evidence`). It also catches real KFS figures taken from the wrong row (for example AED 7,000, the P1 minimum salary, offered as a fee).
- `FAB_REQUIRE_VERIFIED_FACTS=1` refuses to release answers while the fact table is unverified. Default is off (nothing is verified yet); every answer carries `facts_status: UNVERIFIED_DRAFT` and a notice.
- A warning `retrieval_product_mismatch` is raised when the question names a KFS product but no evidence sits under it.
- When a question names a product, the whole-row retriever often ranks other rows first (the fee row was rank 2 or 3 of 5). The model still sees all 5 items; not changed (no silent retrieval change).

## Router (candidate, not proven)

TF-IDF + logistic regression (word + character n-grams), trained on the `train` split only, nothing tuned on test (`data/results/router.md`):

| Router | train | test_template (672) | test_informal (627) |
|---|---|---|---|
| Rules | 100% | 100% | 87.6% (typos break them) |
| TF-IDF + logreg | 100% | 100% | 100% |

**Limit:** the dataset has only **26 distinct core questions** (20 of 23 intents have exactly one), so these groups test robustness to persona text and typos, **not new wording**.
It misroutes a natural new question: "What is the early settlement fee on the Fixed Deposit Loan?" -> `late_fee` (documented as an expected-failure test). The router only picks the prompt style
and the logged intent, so answers did not change in that case (both are PRODUCT_TERMS), but it is **not proven on independent questions** (criterion E2, the owner's 50, PENDING).
Replaceable: `FAB_ROUTER=tfidf|rules|none`. No tuning on test data.

## Milestone 1 (done)

PDF checksum matches the manifest (315,522 bytes, 6 pages). Python 3.12.15 venv. Bugs fixed and regression-tested: Windows `\` paths (and the archive filter that never matched on Windows), the RISK_BANKING import dependency,
and the missing answer-length limit (now enforced in the Groq adapter). Console-encoding crash fixed. Kept from the old tools: `tools/common.py` (BM25 for the benchmark), `tools/build_index.py`.

## Milestone 2 (built, UNVERIFIED, review PENDING)

`data/extraction/` (6 pages, 52 table rows with product columns by position), `data/fact_table_DRAFT.csv` (95 figures with page, product, qualifier, source text, hash), `data/relevance_labels_DRAFT.csv` (3,143 draft labels),
`docs/metadata-schema.md` (PROPOSED). Mechanical checks only: each quoted source text is on its page and every number in the PDF has a row. This does not prove the values are right. Rebuild: `python -m fab.extract`, `fab.facts`, `fab.labels`.
Disputed figures are stored as printed and flagged, never resolved (early settlement fee, cooling-off, late fee, processing fee/VAT).
Noticed, not resolved: the page-4 illustration uses a fixed 3.99% (below every "starting from" rate); P3 shows "Fixed interest rate of 12.75%" without "starting from"; fees (page 5) have no product column, so "applies to all five" is my reading.

## Benchmark results (all against UNVERIFIED labels; files in `data/results/`)

- Stage A (page level) and Stage B (figure level) compared chunkers with BM25: fixed windows cut figures (92-96% kept whole); table-row and product-cell chunkers keep 100%. Whole-page "wins" only by returning most of the document.
- Stage C (e5, mpnet, hybrid, BM25 variants on 4 chunkers): on product-cell -> whole-row chunks, e5 dense had the best rank-1 (33.5%) and MRR (0.517); hybrid e5+BM25 the best Hit@5 (83.7%); mpnet was worse and slower;
  a light stemmer improved BM25 (MRR 0.280 -> 0.330) with no model. e5: 45.8 ms/query, about 2 GB RAM, CPU only. Differences of a few points are not real (templated questions, unverified labels). No final winner declared.
- Not run: rerankers (D), metadata filtering (E, needs the product mapping), best-combination (F), semantic chunking (splitter model PENDING). Nomic baseline dropped.
- "Not covered" cannot rest on e5 similarity alone (AUC 0.79; at 0.86 it keeps 77.7% of answerable questions but refuses only 45% of silent ones). The retriever therefore has no threshold; `NOT_COVERED` comes from no evidence,
  and the model is told to say "not stated". An approved approach is still needed (`data/results/coverage.md`).
- Environment: sentence-transformers 6.3.0, torch 2.15.0 (CPU), fastapi 0.165.0, uvicorn 0.54.0, pinned in `requirements.txt`. e5 revision d1287505, 1,157 MB. Machine: Intel Core 7 150U, 15.7 GB RAM, no GPU.

## Still needs the owner or sponsor (never invented)

1. **Approved lost-card / fraud blocking instruction** and any official urgent-contact text: `data/sponsor_texts.json` is null, so a neutral placeholder is used and flagged (`sponsor_text_missing`).
2. **Mapping** of the two dataset product labels to the five KFS products. Until then questions with those labels are treated as "no product named".
3. **Independent verification** of the 95 figures and the labels. Until then every answer says the figures are an unverified draft; `FAB_REQUIRE_VERIFIED_FACTS=1` can hold answers back.
4. **The 50 independent questions and 40 out-of-scope probes** (written by someone else). Router, "not covered" and refusal scores cannot be trusted without them.
5. **A new Groq key** (in `.env`), review of Groq's free-tier terms and limits, and confirmation of the model id.
6. Licence check of the KFS; approval of the metadata/fact schema; semantic splitter model (only if semantic chunking is wanted); redefining criteria F1/F3 (answers now depend on an external service).
7. Final retrieval decision after validation with independent questions (current choice is preliminary).

## Frontend (approved in scope; NOT started)

React + TypeScript + Tailwind + shadcn/ui over this FastAPI backend (Groq for answers). Sections: Chat Assistant, Document Explorer, Fact Table, Evaluation Dashboard (real results only), System Settings.
The API contract it can rely on today: `GET /health`, `POST /ask` (fields listed in README.md). Built in a separate session; nothing here depends on it.

## Live Groq results (2026-11-25, model `openai/gpt-oss-120b`, key from `.env`)

The key lists: gpt-oss-120b, gpt-oss-20b, gpt-oss-safeguard-20b, qwen/qwen3.8-27b (plus audio/guard models). The live test passed. Then 12 real KFS questions went through the whole pipeline:
- Answered with the right page: early settlement fee (page 5), minimum salary (3), Fixed Deposit maximum amount (2), complaint time (6), Fixed Deposit rate "starting from 4.74%" (1), late fee (5), cooling-off (5). Wording and figures matched the KFS in each case; no answer was judged by a second person.
- Part payment and VAT: the model said "not stated in the Key Facts Statement" (the right answer, criterion C7). Status `NOT_STATED`.
- "Will I be approved?": refused by the safety rules, no model call.
- **First run blocked most answers because of my code, not the model**: gpt-oss writes citations as full-width brackets and uses markdown bold, and a correct "not stated" reply had no citation. Fixed (`normalise_draft`, `NOT_STATED` status) and covered by tests built from the real drafts.
- **The free tier rate-limited after about 10 fast calls (HTTP 429)** and the safe fallback worked. Added one bounded retry (only when Groq asks for 10 s or less). Free-tier limits and terms are still unreviewed. Two questions (cancel after signing, reschedule) were not re-run live after the retry was added.
- Small issues seen: answers sometimes add a generic sentence ("This rule applies to all customers...") that the KFS does not state in those words; the cooling-off answer quotes the KFS 5 days without flagging the known conflict with other project sources; "product P1" leaked into one answer (prompt now uses product names). Not yet fixed: the conflict flagging.

## Frontend connection (frontend built by the other session; nothing in `frontend/` was changed)

Backend `http://127.0.0.1:8000` also serves `GET /api/health` and `POST /api/chat` in the frontend contract's shapes (`supported`, `citations[{document_title, document_version, page}]`, `refusal_reason`, `latency_ms`).
Frontend dev server `http://localhost:5173` proxies `/api` to the backend; checked with a real question. `/api/document`, `/api/facts`, `/api/evaluation` and `/api/settings` are NOT built in the backend, so those sections use the frontend's snapshot data (as its contract allows).

## Multi-document library (2026-11-25; backend only, no frontend work)

The assistant is no longer limited to the FAB KFS. Documents can be uploaded, processed (text, tables, e5 embeddings), searched and cited, with the KFS untouched.
Code: `fab/library/` (registry, extraction, embedder, core, retrieval), `fab/api_documents.py`, `fab/scope.py`. Tests: `tests/test_library.py` (24), `tests/test_documents_api.py` (21).

**Architecture decisions**
- The KFS stays the default: a question with no `document_ids` runs exactly the old path (same prompts, fact-table guardrails, citations). Existing KFS tests pass unchanged apart from one additive field (`document_id`, null for the KFS) on citations.
- The KFS is a built-in registry entry (`fab-pl-kfs-v18-2026-11`): listed first, pages and text served, cannot be deleted or reprocessed through the API (it has its own KFS-specific pipeline).
- A question targets either the KFS or one or more uploaded documents, **not both** (`mixed_scope`, HTTP 400). Several uploaded documents in one question are allowed; evidence is merged by similarity and each citation names its own document, version and page.
- Uploaded-document scope (`fab/scope.py`): no fact table exists, so the fact-table, product and starting-rate checks are off; the **evidence check** carries the load (every figure must appear in the evidence it cites). Safety (lost card, fraud) and refusal rules stay on; the out-of-scope topic rules (other banks and products) are off. Answers carry `facts_status: NO_FACT_TABLE` and a notice. `FAB_REQUIRE_VERIFIED_FACTS=1` refuses all uploaded-document answers.
- Storage (`data/library/`, git-ignored): `originals/<id>/<sha256>.pdf` (read-only), `extracted/<id>/` (pages.json, text.txt, chunks.jsonl), `embeddings/<id>/` (vectors.npy, meta.json), `trash/`, `registry.json` (atomic writes). Originals are re-hashed before every reprocess.
- Document id = family + version + first 8 hash characters, so versions of one document are distinct and groupable (`?family=`). The same family and version label with different content is allowed but warned.
- Duplicate prevention by SHA-256 (also against the built-in KFS): HTTP 409 with the existing id. Validation (PDF header, size 25 MB, 300 pages, password, corrupt file) happens in memory before anything is stored.
- One background worker does extraction then embedding; progress (`stage`, `done`, `total`) and errors are visible in `/status`. A crash mid-processing is marked FAILED on restart. Failures keep the original and are reported; reprocess retries.
- Staleness: each document stores the exact processing config (extractor, chunker, e5 model and revision, prefixes). If it differs from the current config the document is `stale: true`; `POST .../reprocess` rebuilds from the stored original.
- Delete needs `?confirm=<id>`, refuses the KFS and anything still processing, and MOVES files to `trash/` (recoverable, not erased).
- Nothing uploaded is ever verified: `verification_status` UNVERIFIED, `review_status` PENDING and `licence_status` PENDING are fixed at upload and no endpoint can change them (PATCH and PUT return 405).

**Endpoints** (JSON; errors are `{"detail": {"error": code, "message": text}}`): `GET /api/documents` (`?family=`, `?status=`), `POST /api/documents/upload` (multipart: `file`, `doc_type`, `version`, `date`, `name`, `family`; 202 and a Location header), `GET /api/documents/{id}`, `/status`, `/pages` (`?page=`), `/text`, `POST .../reprocess` (202), `DELETE .../{id}?confirm={id}`.
Chat: optional `document_ids` on `POST /ask` and `POST /api/chat`. `/health` now has a `library` summary.

**Verified by tests:** every point above, including duplicate hash, bad, encrypted, corrupt and oversize files, page numbers and table rows preserved, scanned-page warnings, progress while processing, busy-document protection, failure and recovery, tampered original, staleness and reprocess, version separation, safe delete, scoped chat with the right document, version and page in citations, figures blocked when not in the cited evidence or taken from another version, and one test with the real e5 model.
**Run for real once** (backend over HTTP, live Groq): upload, processed, scoped answer with `Source: <document>, 1.0, page 1`, KFS default unchanged, duplicate 409, delete with confirmation.

**Bugs found by the tests and fixed:** a PyMuPDF file handle left open on garbage uploads (now validated from memory); a document could be deleted while still embedding (the busy check now covers embedding); an unknown document id returned 500 instead of 404 on `/ask`.

**Limits and open items**
- Chunking for uploaded documents (table rows with column headers, plus paragraph blocks) has NOT been benchmarked; the Stage B and C benchmark covered only the KFS. Retrieval has no "not covered" threshold.
- No OCR: scanned pages are reported and cannot be searched. Limits: 25 MB, 300 pages.
- Uploaded documents are not licence-checked. The owner must decide what may be uploaded (they are stored locally, and their text goes to Groq when questions are asked).
- The router, intent labels, product detection and the 95-figure fact table are KFS-only and are not used for uploaded documents.
- No approval workflow (verify, licence) exists by design; it needs a sponsor-defined process first.
- Frontend (Document Explorer and upload UI) not started; the other session can use the endpoints above.

**Owner decision (2026-11-25): uploads are open to anyone for now.** There is no login, no approval step and no licence gate before upload. This is deliberate and temporary. What still limits it today: the server listens on 127.0.0.1 only (so "anyone" means anyone using this machine or its local frontend), CORS allows only the localhost frontend ports, and files are checked (PDF only, 25 MB, 300 pages, no passwords). To revisit before any wider use: who may upload, a licence check per document, and authentication. Uploaded text goes to Groq when questions are asked.

## Answer formatting fix (2026-11-25, owner request)

Problems seen in real answers: internal product ids ("P1", "(P1, P2, P3, P4, P5)") shown to customers because evidence rows were labelled with ids; citation markers glued oddly or as "[1, 2]"; refusals showing technical codes ("no citation", "rate limited") and a misleading "no figures are shown" note on harmless "not stated" replies; the unverified-figures notice never reaching the screen.

Fixed: evidence rows sent to the model now carry product NAMES (`fab/retrieval_e5.py`; embeddings and Stage B/C scores unchanged); any id that still appears is replaced by the name before the checks run (`citations.normalise_draft`); `/api/chat` also returns `status` and `notice`; the frontend tidies markers, headings and stray markdown without changing wording or figures, shows plain titles per status, hints for rate limit or time-out, and the notice (`frontend/src/components/FormattedAnswer.tsx`, `src/pages/ChatPage.tsx`, `src/api/types.ts`, new `src/test/formatting.test.tsx`). Tests: backend 225 passed (1 skipped, 1 expected failure); frontend 82 passed, type check clean. Checked live through the frontend proxy. Not checked: a visual look in a browser (no screenshot taken).

## Multi-language answers and chat fixes (2026-11-25, owner requests)

**Chat:** "New chat" did nothing while an answer was loading (the page ignored clicks until the answer arrived). Each chat now tracks its own pending answer: you can start or switch chats at any time, and a late answer is saved into the chat it belongs to (frontend `ChatPage.tsx`; tests `newchat.test.tsx`).
**Layout (checked with real browser screenshots):** citation card icon beside the title, chips after the full stop and showing the page when the backend sends `evidence`, repeated chips collapsed, figures never split across lines ("1.05" / "%", "AED" / "525").

**Answers in the customer's language.** The question's language is detected (`fab/language.py`): English, Hinglish (Hindi in Roman letters), Hindi (Devanagari), Arabic. The answer must come back in it.
- `fab/localize.py` wraps the existing pipeline without changing it: `LanguageLLM` tells the model to reply in the customer's language and keep figures, AED, product names and [1] markers as they are; converts Hindi/Arabic digits to 0-9 BEFORE any check, so no figure can slip past; turns a "not stated" reply in any language into the canonical English sentence the pipeline recognises. `LanguageRouter` ignores the English-only intent classifier for non-English questions. `localize()` translates the assistant's OWN fixed texts (refusals, hand-overs, notices) from `fab/messages.py`. The model's own sentences are never rewritten.
- Safety: `fab/safety_multilingual.py` adds Hinglish, Hindi and Arabic keywords for lost card, fraud/shared OTP, loan decisions, other people's accounts and prompt probes. Verified: those now get the SAFETY/REFUSE path, and 10 ordinary fee/terms questions in these languages are not blocked.
- Retrieval (e5 is multilingual): 8 of 10 Hinglish/Hindi test questions found the right row in the top 3 (7 at rank 1). The two misses: a complaints question and "समय से पहले लोन बंद करने की फीस".
- Live check (Groq): Hinglish and Hindi questions got Hinglish/Hindi answers with page 5 cited; Hinglish VAT question -> "Yeh Key Facts Statement mein nahi bataya gaya hai"; "mera card kho gaya hai" -> translated safety hand-over; "mera loan approve hoga kya?" -> translated refusal. Tests: `tests/test_language.py` (76).
- **Open:** (1) all Hinglish/Hindi fixed texts are AI-written and NOT reviewed by a native speaker or the bank; they must be before customers see them. (2) Arabic: the model is told to answer in Arabic and safety words are covered, but the fixed texts stay English (no reviewed Arabic wording). (3) Other languages are untested. (4) The sponsor-approved lost-card text is English only so far and is never translated. (5) Hinglish spelling varies a lot; the keyword lists are drafts, criteria D2/D3 are NOT TESTED for these languages. (6) Long Hinglish answers were blocked on one question ("Agar main AED 100,000 ka personal loan leta hoon, toh processing fee kitni hogi?") because of in-progress changes to `pipeline.py` by another session (it logged a correct draft with [1] markers and still said "no citation"); reported to that session, re-test after it finishes. (7) The model sometimes wants to CALCULATE a fee for an amount the customer names; the number checks correctly block that.
- Coordination: another session is rewriting `pipeline.py`, `guardrails.py`, `citations.py`, `prompts.py` and `evidence_check.py` (RAG accuracy work). The language layer lives in new files and `assistant.py` so the two efforts do not collide.

**Update (later 2026-11-25):** the other session finished its pipeline rework; the Hinglish processing-fee question now returns ANSWERED, page 5, in Hinglish (chip shows p.5, the citation card quotes the KFS line). Arabic fixed texts added (AI-written, unreviewed). Per-language sponsor safety texts are supported (`<key>_hinglish/_hi/_ar` in `data/sponsor_texts.json`, all null until the sponsor supplies them; software never translates an approved text). The language rule now includes a placeholder-only shape example so replies stop mixing English sentences into Hinglish. `/health` warns that Hinglish/Hindi/Arabic texts are unreviewed. Arabic/RTL text renders right-to-left (`dir="auto"`). Tests: language 89, frontend 90. Still open: native or bank review of all translations; sponsor-approved lost-card/fraud text (any language); other languages untested; a fee for a customer-named amount is not calculated (the KFS gives the rate and the minimum and maximum, the assistant states those and says the exact fee is not stated).

## Real-question failures and fixes (2026-11-25, owner tests)

Method: read the request log (`logs/requests.jsonl` keeps every draft and the evidence ids), rebuilt the evidence the model saw, and replayed each step. Nothing was hard-coded for a question.

**Root causes (what was actually wrong)**

| # | Symptom | Real cause | Where |
|---|---|---|---|
| 1 | "Maximum AED 2,104" | **Not a wrong number in the backend.** The PDF text, the fact table (`late_payment_fee_maximum` = 210, page 5), the retrieved evidence ("minimum of AED 52.5 and maximum of AED 210") and the model's logged draft all say AED 210. The model wrote `AED 210[4]`; the citation marker `[4]` touched the figure and the page drew it as a raised digit, so it read as 2104. Groq did not change the number. | display + draft formatting |
| 1b | Hidden weakness behind it | The number check compared bare values only. A figure could keep its value but lose its unit (2.10 vs 2.10%) or swap minimum and maximum and still pass. | `guardrails.py` |
| 1c | Invented sentence in the same answer | "Missing a payment can also extend the loan's duration..." was cited to evidence [5], a loan **illustration** row. A sentence with no figure could cite any evidence. | citation check |
| 2 | Guarantee question refused | Not the router and not the safety rules (both let it through; retrieval found page 3 first). The **answer guardrail** matched the bare word "guarantee" and only looked for a "not" *before* it, so the correct draft "...a guarantee that the rate will never increase cannot be given" was blocked (`guaranteed_rate_claim`). | `guardrails.py` |
| 3 | Citations: page 1 and page 3 | The page-1 citation sat on an invented sentence ("This rule applies to the Salary Transfer Loan product ... [1]"). The old checks only tested figures, so a sentence without a figure could cite any page. | citation check |
| 4 | "This rule applies to ... all customers" | The POLICY prompt told the model to "state ... the product and customer group it applies to". The fees table has no product column, so the model invented a scope. In 12 of 81 real answered drafts it added such a sentence. | `prompts.py` |
| 5 | A question starting with ". " answered 2 of 5 times | Not the dot. The model sometimes replied "This is not stated... exact amount for a AED 100,000 loan". Because that reply repeated the customer's own 100,000, it was not recognised as a "not stated" answer, then failed "needs a citation" and was blocked. The model is also not fully repeatable. | `pipeline.py` |

**Fixes**
- `fab/evidence_check.py` (new): figures are compared with value, unit and minimum/maximum role (`check_figures`); every sentence is checked against the evidence it cites (`screen_sentences`: unsupported or scope-commentary or illustration-as-rule sentences are removed; a wrong citation number is repaired to the evidence item that really says it, never to an illustration row); `guarantee_claims` blocks the answer promising something ("we guarantee", "is guaranteed", "will never increase") but allows "cannot be guaranteed" / "not guaranteed"; non-English (Roman Hindi) sentences are not judged by English word overlap.
- `fab/citations.py`: markers are written as `AED 210 [4]`, never glued to a figure; each citation now carries the exact source span (`quote`).
- `fab/guardrails.py`: figure checks use the evidence; the guarantee rule above.
- `fab/pipeline.py`: one `judge()` step for a draft; one validated retry of a blocked draft with the reasons in plain words (same checks, never weaker; the rejected draft is only logged); a "not stated" reply may repeat the customer's own figures; stray leading punctuation is removed; `/api/chat` now also returns `evidence` (which page each [n] is) and `quote`.
- `fab/safety.py`: asking whether something is guaranteed is answered; asking the bank to promise an outcome ("guarantee me approval") is still refused.
- `fab/retrieval_e5.py`: heading-only stubs (for example "Interest rates") no longer use up an evidence slot. Ranking, model and chunking are unchanged (no approval needed).
- `fab/prompts.py`: answer yes/no questions directly; no scope or "applies to all" sentences; do not calculate (give printed rate, minimum and maximum); cite only the evidence item that says it.

**Tests (real e5 retriever, real fact table and guardrails; only the answer model is scripted, so these prove the checks, not the live model)**
- `tests/test_accuracy_fixes.py` (new, 40 tests) and `tests/test_rag_regressions.py` (other session, 47 tests). Covers: maximum late fee AED 210; minimum AED 52.5; variable can rise or fall and fixed stays fixed (retrieved page-3 text); guarantee question answerable and promises still blocked; employer-not-listed salary cites page 3 only; invented VAT figure not shown; products not mixed; universal claims removed; the "." question; retry.
- Calibration on real data: 88 real answered drafts from the log replayed through the new checks: the only sentences removed were scope sentences, illustration-as-rule sentences and one unsupported sentence; no figure-bearing fact was lost.
- Full suite: **401 passed, 1 skipped, 1 xfailed** (the xfail is the known router limit).

**Live re-run, real Groq model (`openai/gpt-oss-120b`), same code, 2026-11-25**

| Question | Before | After |
|---|---|---|
| 1 miss an instalment | maximum "AED 210[4]" read as 2,104; invented "extend the loan's duration" cited to an illustration; "applies to ... all customers" | "late-payment fee of 2.10 % ... minimum of AED 52.5 and a maximum of AED 210 [2]", page 5 only; the invented sentence was removed by the screen |
| 2 guarantee variable rate | blocked (`guaranteed_rate_claim`) | answered: "No. The KFS states that a variable interest rate could drop or rise ... subject to a minimum interest rate"; page 3 |
| 3 salary, employer not listed | correct figure, cited pages 1 and 3 | AED 10,000, cited page 3 only (the 9-month tenure condition was not repeated in this run; see limits) |
| 4 cooling-off period | "5 business days ... This rule applies to all FAB Personal Loan products" | "The cooling-off period is 5 business days", page 5 only |
| 5 ". If I borrow AED 100,000 ..." | with ". ": answered 2 of 7, blocked 3 (`no_citation`); the fee reply varied | with ". ": 7 of 7 answered (1 run lost to a Groq rate limit); without ". ": 3 of 3 answered (5 runs lost to the Groq rate limit). All answers give 1.05 %, minimum AED 525, maximum AED 2,625 and say the exact amount for AED 100,000 is not stated. None blocked. |
| 6 VAT | "not stated" (once blocked as `no_citation`) | "not stated", no figure invented |

**Remaining limits (honest)**
- The fact table is still an UNVERIFIED draft; passing the checks means "consistent with the draft", not "true". The fee table page has no product column; whether it applies to all five products is still a sponsor question, so the assistant no longer says it does.
- The support check compares words, which cannot catch every wrong sentence (a hallucinated sentence can share many words with the evidence). It is a second line behind the figure, unit, role, product, guarantee and universal-claim checks. Thresholds were tuned on 88 real drafts, not an independent set.
- Sentences not written in English (Roman Hindi, Hindi) are not word-checked; their figures and citations still are.
- The model is not perfectly repeatable: it can leave out a condition (question 3 dropped the 9-month tenure this time). The checks stop wrong or invented content; they do not force completeness.
- Groq rate limits: 6 of 16 question-5 runs got `LLM_UNAVAILABLE / rate_limited` and the customer saw the safe fallback. That is a provider quota issue, not a pipeline one; the retry does not apply to it.
- One retry means a blocked question can cost two Groq calls.
- Live test was 18 real model calls, not a benchmark; the independent 50 + 40 question sets are still missing.

## Retrieval and multilingual fixes (2026-11-25, owner request: basic retrieval first)

Advanced customer scenarios are paused. Scope: English and Hinglish first, Arabic added; retrieval, real-pipeline integration, a fair multilingual test. Same embedding model (intfloat/multilingual-e5-base, unchanged); no new documents; no safety rule weakened; no hard-coded answers.

### Root causes (each one measured, not guessed)
1. **Long Hinglish question with distractors.** Your processing-fee question won only narrowly (similarity 0.867 vs 0.844). Taken apart: "AED 100,000 ka personal loan" alone retrieves the *Maximum loan amount* row, "Minimum aur maximum charge" alone retrieves the late-fee row. A dense embedding averages the whole sentence, so loan-limit noise leaks into the result.
2. **Roman-letter Hindi with no English fee term** ("jaldi band karne"): e5 has almost no signal for it and returned random rows (page 2) instead of the early-settlement row.
3. **Exact words are missed by a dense-only search**: even English "complaint Sanadak" failed on its own.
4. **Arabic product association**: Arabic product names appear nowhere in the index and the product detector knew only English names, so the best-matching column was effectively random (correct 2 of 5) and the model got no product hint.
5. **"MOCK lookup" answers**: in the frontend, a chat request that failed with a network error, 404, 502, 503 or 504 silently switched to an offline keyword lookup. The backend legitimately returns 503 for about 10 s while it starts (and any slow answer can hit a proxy 502/504), so users saw fake answers. This is the most likely cause of the "MOCK" and "Arabic does not reach the real pipeline" reports (likely, not proven for every past case). Separately, the English-only "starting from" guardrail blocked a correct Arabic answer (found today).

### What was changed
- `fab/query.py`: reads the question for KFS concepts and products (general KFS vocabulary in English, Hinglish, Hindi, Arabic; Arabic spelling variants unified; digits to ASCII) and produces the canonical English KFS terms. The original question is always kept; figures, currencies and product names are never altered. `fab/products.py`: Arabic and Hindi product names (the dataset's two product labels still map to nothing).
- `fab/retrieval_hybrid.py` (now the live retriever): e5 dense search on the original question + BM25 over the same rows searched with the canonical terms, rank-fused; a "decisive heading match" rule (one row heading matches the concept at least 2.0x better than any other row -> it leads). Same chunks: every result keeps its row heading, all five product columns and its page. `Evidence.products` = the column the question asked about, so the answer is tied to the right product in any language.
- Frontend: chat never falls back to the mock. Any failure shows a plain explanation ("the backend is not reachable or still starting, your question was NOT answered, no offline or mock answer is shown"; timeout; no chat service). Groq down/rate-limited is reported from the backend status (hint text). The offline demo only exists if someone sets `VITE_DATA_MODE=snapshot` on purpose.
- `fab/guardrails.py`: the "starting from" qualifier is now recognised in Hinglish, Hindi and Arabic; a rate with no qualifier is still blocked in every language.

### Test set (`data/eval/multilingual_questions.json`, harness `fab/eval_multilingual.py`)
10 information needs asked in English, Hinglish and Arabic (same needs, so retrieval is compared fairly), plus a held-out set of 6 more needs written after the glossary design and not used to tune it. Ground truth = the real KFS (page, row label, figures printed in that row, product column), checked against the extraction by a test. **The questions were written by the AI assistant, not independently: this is a controlled instrument, not proof of customer performance.** Nothing here invents a score: every number below is counted from a run, and `tests/test_multilingual_eval.py` re-runs the main set and fails if the saved numbers no longer match.

### Results: retrieval only (rank of the correct row; 5 rows are shown to the answer model)
Main set (10 needs), baseline e5 -> new hybrid:

| | English | Hinglish | Arabic |
|---|---|---|---|
| correct row at rank 1 | 9/10 -> **10/10** | 6/10 -> **9/10** | 8/10 -> **9/10** |
| correct row in top 3 | 10/10 -> 10/10 | 8/10 -> **10/10** | 10/10 -> 10/10 |
| expected figures in top 3 | 10/10 -> 10/10 | 8/10 -> **10/10** | 10/10 -> 10/10 |
| correct product column | 5/5 -> 5/5 | 5/5 -> 5/5 | **2/5 -> 5/5** |

Cross-language consistency (correct row in the top 3 in all three languages): **8/10 -> 10/10** needs. Average top-3 overlap with English: Hinglish 0.57 -> 0.76, Arabic 0.58 -> 0.67.
Held-out set (6 needs), baseline -> hybrid: top 3 English 6/6 -> 6/6, Hinglish 5/6 -> **6/6**, Arabic 4/6 -> **6/6**; figures in top 3 Arabic 4/6 -> **6/6**; product column Arabic 1/2 -> **3/3**; consistency 3/6 -> **6/6**. Rank 1 on the held-out set is about equal (English 5/6 -> 5/6, Hinglish 5/6 -> 5/6, Arabic 3/6 -> 4/6).
Files: `data/results/multilingual_{baseline,hybrid}_{main,holdout}.md/.json`.

### Choices measured, including what did NOT help
- Extra dense queries (question + terms, terms only) did not beat the simple hybrid (Hinglish got slightly worse with all three combined): off.
- A higher BM25 weight **hurt** (English rank 1: 10/10 -> 8/10 at weight 1.5 or 2): it boosts every fee row because "fee" is in all of them. Weight stays 1.0.
- The decisive-heading rule fixed the one remaining Hinglish miss (N3) without any regression; it works at ratio 1.5 and 2.0 and stops working at 3.0. **Only one case triggers it so far**, so it is a thin evidence base; kept at the conservative 2.0.
- Mistake caught: I first put product names into the BM25 query; every row lists all five products, so they only added noise (held-out English rank 1 fell). Removed.

### Results: end to end (real pipeline + live Groq, 30 questions, `multilingual_answers_main.md`)
"Right answer" = ANSWERED, expected page cited, every expected number in the answer (language-neutral: "48 شهرًا" and "150 din" count). English **9/10**, Hinglish **9/10**, Arabic **8/10**; replies were in the question's language 30/30; "not stated although it exists in the PDF" 0/30; blocked 1 (Arabic); service down 2 (free-tier rate limit: N9 English and Hinglish). Re-asking those two later gave correct answers with page 5 cited, so with the service available English and Hinglish were 10/10 (that re-ask is not in the saved file).
The remaining misses: N8 Arabic was blocked by the English-only "starting from" check on a correct draft (fixed afterwards in `guardrails.py`, test added; **not yet re-run live**); N7 Arabic gave only the expatriate figure (90 days) and left out the UAE-national one (150 days): a partial answer.

### Bugs found by the tests and fixed
- The query normaliser squeezed repeated characters in numbers: **"100,000" became "100,00"** (only in the copy used to match concepts, never in the evidence or the answer). Now letters only.
- Arabic "شكواي" (my complaint) was not recognised. My first scorer demanded English unit words ("months"), wrongly failing correct Arabic and Hinglish answers; it is now number-based.
- 2 old frontend tests had been passing only because of the silent mock; they now stub a real chat reply, and new tests prove the mock cannot appear (backend 404/502/503/504, network failure, Groq down).

### Not done / open
- All questions are AI-written. The held-out set is not fully clean any more: I looked at its failures and added general vocabulary variants afterwards (largest/biggest, "how long have I worked", "kaam kiya", Arabic equivalents); the numbers above are after that fix.
- The glossary is incomplete by nature (Roman Hindi spelling varies endlessly). Languages other than English, Hinglish, Hindi and Arabic are untested.
- `/health` reports Groq as "reachable" only if a key is configured; it does not call Groq. Real outages show up as a plain status on the answer.
- A fee for a customer-named amount is still not calculated (see the earlier note). Product mapping, verified facts, licence and sponsor texts: unchanged and still open.
- Another session (3a) is building a larger "RAG v2" (rerank, corrective retrieval, more formats). It should be benchmarked against `fab/eval_multilingual.py` before replacing the hybrid.

## Chatbot behaviour: conversation memory, language, small talk (2026-11-25, owner request)

Problem (from the owner's screenshots): after "What is the maximum loan amount?" the follow-ups "kya hai ye" and "iske bare mai btao" ("what is this" / "tell me about this") were treated as brand-new questions. One got "Not stated in the document", the other searched for nothing useful and was answered in **Devanagari Hindi** although the customer wrote Hinglish.
Root causes: (1) every message was answered alone, with no memory of the chat; (2) the Hinglish word list did not know "iske", "mai", "btao", so the message was called English and nothing told the model to keep Roman letters.
Fixed (`fab/conversation.py`, `fab/language.py`, `fab/localize.py`, `fab/assistant.py`, `fab/api.py`, frontend `ChatPage.tsx`):
- The frontend sends what the customer typed earlier in THIS chat (last 6 messages, customer's words only; nothing from other chats, no earlier answers). The backend accepts `history` on `POST /api/chat` and `/ask` (max 12 turns, 600 characters each, validated).
- A follow-up (short, no KFS topic or product named, contains a reference word such as this/that/iske/ye/इसके/هذا) is tied to the customer's earlier question: the search and the answer model get the follow-up plus "[earlier question: ...]". Answers still come only from the KFS evidence and go through every check as before. Complete questions are never treated as follow-ups.
- Language: a very short Roman-letter message with no English function word inherits the conversation's language (Hinglish stays Hinglish); "What is the processing fee?" stays English whatever came before. The Hinglish rule now says "use ONLY Roman letters, do NOT use Devanagari"; every English prompt also says "same script as the question". More Hinglish spellings recognised.
- A follow-up with nothing to refer to ("kya hai ye" as the first message) gets a polite "which topic do you mean?" with examples (status CLARIFY), not a random search. Greetings, thanks, goodbye and "what can you do" get a friendly fixed reply (status SMALLTALK) in English, Hinglish, Hindi or Arabic. **Safety is checked first**: "hi my card is lost" is still a SAFETY message.
- No extra model call is used for any of this (no extra cost, delay or rate-limit risk).
Verified live (real Groq): "What is the maximum loan amount?" -> "kya hai ye" -> "iske bare mai btao" gave Hinglish (Roman letters) answers about the maximum amounts with page 2 cited; "hi" and "thanks" got Hinglish chat replies; "kya hai ye" with no history got the "which topic" question.
Tests: backend `tests/test_conversation.py` (52), frontend `conversation.test.tsx` (3): 106 frontend tests pass, tsc clean.
Limits: follow-up detection is a rule list (reference words), so unusual phrasings may be missed or a long follow-up may be treated as new; the context is the customer's earlier question only, so "what was my second question about?" style requests are not supported; the chat/clarify reply wording in Hinglish, Hindi and Arabic is AI-written and unreviewed.
Not mine, seen in the full run: 4 failures in `tests/test_library.py` come from another session's in-progress library work (OCR for scanned PDFs changed what those tests expected); two old citation-shape assertions in `test_app.py` were loosened for the new optional `locator` field.

## Server-side conversation memory and context-aware query rewriting (2026-11-25, owner request)

Problem: follow-ups such as "Aur P5 pe applicable hai kya?", "Why not?", "Iska charge kitna hai?" lost their topic. Root causes: (1) the backend was stateless: the browser re-sent only the customer's last 6 messages, nothing was saved server-side; (2) follow-up detection needed a reference word AND no product AND at most 8 words, and "P5" was never recognised as a product; "Why not?" has no reference word; (3) a message with a fee word ("charge") counted as a new topic, so it inherited nothing; (4) no product carry-over, no ambiguity handling, no trace of what was searched.
Built: `fab/memory.py` (SQLite sessions: user_questions, assistant_responses, evidence, request_traces, summary of topics older than the last 10 relevant turns; file `data/sessions/sessions.db`, env `FAB_SESSION_DB`), `fab/followup.py` (deterministic follow-up detection + rewriting EN/Hinglish/Hindi/Arabic, ambiguity -> clarification), wiring in `conversation.py`, `assistant.py`, `pipeline.py` (retrieved chunks), `api.py` (`session_id` on /ask and /api/chat, `POST/GET/DELETE /api/sessions`, `GET /api/debug/sessions/{id}/trace` only when `FAB_DEBUG_TOKEN` is set), frontend (`ChatPage.tsx`, `http.ts`, `types.ts`: conversation id = session id).
Rules kept: no model call for rewriting (nothing goes to Groq without evidence); only the customer's own words are context, never an earlier answer; same retrieval, reranking, Groq model, guardrails and citation checks.
Tests: `tests/test_multiturn.py` (49: tests A-G in English/Hinglish/Arabic, restart persistence, isolation, trace, detector). Backend 612 passed, 1 skipped, 1 xfailed; frontend 106 passed, tsc clean.
Limits: rule-based detection can miss unusual phrasings; Arabic/Hinglish coverage is the glossary's; the Arabic/Hinglish clarification texts are AI-written, not native-reviewed; a session id is not authenticated (local-only server); deleting a chat in the browser does not yet delete its server copy; the OpenAI-compatible /v1 API has no session id (it still uses the messages it is sent).

## Frontend clean-up, ingestion and retrieval audit (2026-11-25, owner request)

Frontend: sidebar is now New chat, Chat Assistant, Document Library, saved conversations, compact Knowledge Base card. Document Explorer is the "document viewer" reached from the library and from citations (no nav entry); Fact Table, Evaluation and System Settings (and the header "Status" link) exist only in a build made with `VITE_DEV_PAGES=1` (code and backend untouched). Fixed: a browser refresh now reopens the chat that was open; opening a saved chat from another page switches to the chat; "1 messages" wording; the chat can now be pointed at uploaded documents (`document_ids`; new "Answer from" picker, hidden until a document is uploaded) - before this the UI could only ever ask the built-in KFS; the Settings page said "Ollama". Tests: 127 frontend pass, tsc and build clean.
Backend bugs found by the new real-model suite `tests/test_e2e_ingestion_retrieval.py` (43 tests, real e5, real corpus incl. scanned PDF) and fixed: (1) an embedder returning the wrong number of vectors (or NaN) still marked a document COMPLETED/searchable (`fab/library/core.py`); (2) version/effective_on filters were silently ignored by the default dense document retriever, so versions could mix - now refused with a clear 400 unless FAB_DOC_RETRIEVER=rag (`fab/assistant.py`); (3) the cross-encoder reranker read only parent text, without the heading/document name, and ranked an unrelated "Annual fee" row above the right plan (`fab/rag/retriever.py`; reranker is off by default).
Backend: 655 passed, 1 skipped, 1 xfailed. Live Groq (openai/gpt-oss-120b) check: KFS and document answers cited correct pages/versions, A and B conversations kept their context, unsupported questions abstained; 2 calls were rate-limited and were re-run successfully.
Still true (not changed): defaults are the hybrid KFS retriever and the DENSE document retriever with no reranker; BM25, RRF, parents, metadata filters and corrective retrieval exist but are opt-in (FAB_DOC_RETRIEVER=rag, FAB_RERANKER); no abstention threshold is enabled, so "not stated" relies on the model and guardrails.
