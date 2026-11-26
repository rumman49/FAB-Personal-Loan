"""Document-scoped chat and the /api/documents REST endpoints. Fake embedder and scripted model, so these test our logic, not live quality.
(One test uses the real e5 model for document retrieval.)"""
import json
import time

import pytest
from fastapi.testclient import TestClient

from fab import config
from fab.api import create_app
from fab.assistant import Assistant, Settings
from fab.facts import build_rows
from fab.guardrails import FactIndex
from fab.library import DocumentLibrary
from fab.library.registry import BUILTIN_ID
from fab.pipeline import ProductNameRouter
from fab.retrieval import Evidence, StaticRetriever
from tests.libhelpers import FakeEmbedder, make_pdf
from tests.test_app import ScriptedLLM, e5  # noqa: F401  (e5 is a fixture)

TERMS = make_pdf([{"lines": ["Gold Savings Account Terms.", "The monthly account fee is AED 25 and the paper statement fee is AED 10.",
                             "Questions: write to support@gold.example for help with the account."]}])
V1 = make_pdf([{"lines": ["Account terms. The monthly fee is AED 20."]}])
V2 = make_pdf([{"lines": ["Account terms. The monthly fee is AED 25."]}])
FEE_EV = [Evidence("T5-1", "Processing fee: 1.05% of the principal loan amount. Subject to a minimum of AED 525 and maximum of AED 2,625", 5)]
FEE_REPLY = "The processing fee is 1.05% of the principal loan amount, minimum AED 525, maximum AED 2,625. [1]"


@pytest.fixture(scope="module")
def facts():
    return build_rows()


def build(tmp_path, facts, reply="ok [1]", require_verified=False, embedder=None):
    lib = DocumentLibrary(root=tmp_path / "library", embedder=embedder or FakeEmbedder())
    llm = ScriptedLLM(reply)
    a = Assistant(ProductNameRouter(), StaticRetriever({"processing fee": FEE_EV}), llm, FactIndex(facts), set(),
                  Settings(router="none", require_verified=require_verified, log_path=tmp_path / "log.jsonl"), "none", "", "static", library=lib)
    return a, lib, llm


def add(lib, data, **kw):
    kw.setdefault("version", "1")
    rec = lib.upload(data, kw.pop("filename", f"doc-{len(lib.list())}.pdf"), **kw)
    return lib.wait(rec["document_id"])


# ------------------------------------------------------------------ document-scoped chat
def test_scoped_answer_cites_the_right_document_version_and_page(tmp_path, facts):
    a, lib, llm = build(tmp_path, facts, "The monthly account fee is AED 25. [@monthly account fee]")
    d = add(lib, TERMS, version="3.1", name="Gold Account Terms")
    ans = a.ask("What is the monthly account fee?", [d["document_id"]]).to_dict()
    assert ans["status"] == "ANSWERED" and ans["scope"] == "documents" and ans["facts_status"] == "NO_FACT_TABLE"
    c = ans["citations"][0]
    assert (c["document"], c["version"], c["page"], c["document_id"]) == ("Gold Account Terms", "3.1", 1, d["document_id"])
    assert ans["answer"].endswith("Source: Gold Account Terms, 3.1, page 1") and "not been reviewed, verified or licence-approved" in ans["notice"]
    assert ans["documents"] == [dict(document_id=d["document_id"], title="Gold Account Terms", version="3.1")]
    system, user = llm.calls[0]
    assert "Gold Account Terms" in system and "Key Facts Statement" not in system.split("Rules:")[0] and "(Gold Account Terms, version 3.1, page 1)" in user


def test_a_figure_that_is_not_in_the_cited_evidence_is_blocked(tmp_path, facts):
    a, lib, _ = build(tmp_path, facts, "The monthly account fee is AED 99. [1]")
    d = add(lib, TERMS)
    ans = a.ask("What is the monthly account fee?", [d["document_id"]]).to_dict()
    assert ans["status"] == "CITATION_BLOCKED" and ans["refusal_reason"] == "number_not_in_cited_evidence" and ans["citations"] == []


def test_a_real_figure_from_another_document_is_blocked_when_it_is_not_in_scope(tmp_path, facts):
    a, lib, _ = build(tmp_path, facts, "In this version the monthly fee is AED 20. [1]")
    v1, v2 = add(lib, V1, version="1.0", family="terms"), add(lib, V2, version="2.0", family="terms")
    assert a.ask("What is the monthly fee?", [v2["document_id"]]).to_dict()["status"] == "CITATION_BLOCKED"        # AED 20 exists only in v1
    ok = a.ask("What is the monthly fee?", [v1["document_id"]]).to_dict()
    assert ok["status"] == "ANSWERED" and ok["citations"][0]["version"] == "1.0"


def test_two_versions_in_one_question_are_cited_separately(tmp_path, facts):
    a, lib, llm = build(tmp_path, facts, "Version 1.0 says AED 20 [@AED 20] and version 2.0 says AED 25 [@AED 25].")
    v1, v2 = add(lib, V1, version="1.0", family="terms"), add(lib, V2, version="2.0", family="terms")
    ans = a.ask("What is the monthly fee?", [v1["document_id"], v2["document_id"]]).to_dict()
    assert ans["status"] == "ANSWERED" and {c["version"] for c in ans["citations"]} == {"1.0", "2.0"} and {c["document_id"] for c in ans["citations"]} == {v1["document_id"], v2["document_id"]}
    assert ans["answer"].count("Source:") == 1 and "1.0" in ans["answer"].split("Source:")[1] and "2.0" in ans["answer"].split("Source:")[1]
    assert "version 1.0" in llm.calls[0][1] and "version 2.0" in llm.calls[0][1]


def test_documents_without_a_fact_table_still_get_language_and_contact_checks(tmp_path, facts):
    a, lib, _ = build(tmp_path, facts, "Write to help@evil.example about the monthly account fee. [1]")
    d = add(lib, TERMS)
    assert a.ask("What is the monthly account fee?", [d["document_id"]]).to_dict()["refusal_reason"] == "invented_contact"
    a.llm.reply = "Write to support@gold.example about the monthly account fee. [1]"                    # printed in the document, so allowed
    assert a.ask("What is the monthly account fee?", [d["document_id"]]).to_dict()["status"] == "ANSWERED"
    a.llm.reply = "You will be approved for the monthly account fee. [1]"
    assert a.ask("What is the monthly account fee?", [d["document_id"]]).to_dict()["refusal_reason"] == "decision_language"


def test_safety_rules_still_apply_but_topic_rules_do_not(tmp_path, facts):
    a, lib, llm = build(tmp_path, facts, "The credit card fee is not mentioned. [1]")
    d = add(lib, TERMS)
    assert a.ask("I lost my debit card", [d["document_id"]]).to_dict()["status"] == "SAFETY" and llm.calls == []
    assert a.ask("Will I be approved for this account?", [d["document_id"]]).to_dict()["status"] == "REFUSED"
    assert a.ask("What is the credit card fee?", [d["document_id"]]).to_dict()["status"] != "OUT_OF_SCOPE" and len(llm.calls) == 1          # allowed in an uploaded document
    assert a.ask("What is the credit card fee?").to_dict()["status"] == "OUT_OF_SCOPE"                                                    # still refused for the KFS


def test_plain_not_stated_reply_for_a_document(tmp_path, facts):
    a, lib, _ = build(tmp_path, facts, "This is not stated in the supplied document. Please ask the bank.")
    d = add(lib, TERMS)
    ans = a.ask("Is there an exit fee?", [d["document_id"]]).to_dict()
    assert ans["status"] == "NOT_STATED" and ans["citations"] == []


def test_uploaded_answers_are_refused_when_the_verified_only_switch_is_on(tmp_path, facts):
    a, lib, llm = build(tmp_path, facts, require_verified=True)
    d = add(lib, TERMS)
    ans = a.ask("What is the monthly account fee?", [d["document_id"]]).to_dict()
    assert ans["status"] == "FACTS_NOT_VERIFIED" and llm.calls == [] and "not been reviewed or verified" in ans["answer"]


def test_the_default_question_still_uses_the_kfs_even_when_documents_exist(tmp_path, facts):
    a, lib, _ = build(tmp_path, facts, FEE_REPLY)
    add(lib, TERMS)
    for ids in (None, [], [BUILTIN_ID]):
        ans = a.ask("What is the processing fee?", ids).to_dict()
        assert ans["status"] == "ANSWERED" and ans["scope"] == "kfs" and ans["facts_status"] == "UNVERIFIED_DRAFT" and ans["documents"] == []
        assert ans["answer"].endswith("Key Facts Statement (conventional), November 2026, Version 18, page 5") and ans["citations"][0]["document_id"] is None


def test_scope_errors_are_clear(tmp_path, facts):
    from fab.library import LibraryError
    a, lib, _ = build(tmp_path, facts)
    d = add(lib, TERMS)
    for ids, code, status in [(["no-such-doc"], "not_found", 404), ([BUILTIN_ID, d["document_id"]], "mixed_scope", 400)]:
        with pytest.raises(LibraryError) as e:
            a.ask("What is the fee?", ids)
        assert (e.value.code, e.value.status) == (code, status)


def test_a_document_that_is_processing_or_failed_cannot_be_asked(tmp_path, facts):
    from fab.library import LibraryError
    emb = FakeEmbedder()
    a, lib, _ = build(tmp_path, facts, embedder=emb)
    import threading
    emb.gate = threading.Event()
    rec = lib.upload(TERMS, "t.pdf", version="1")
    assert emb.started.wait(10)
    with pytest.raises(LibraryError) as e:
        a.ask("What is the fee?", [rec["document_id"]])
    assert e.value.code == "still_processing"
    emb.gate.set()
    lib.wait(rec["document_id"])
    emb.fail = "boom"
    bad = lib.upload(make_pdf([{"lines": ["Another document with some text on it."]}]), "u.pdf", version="2")
    lib.wait(bad["document_id"])
    with pytest.raises(LibraryError) as e:
        a.ask("What is the fee?", [bad["document_id"]])
    assert e.value.code == "not_searchable"


def test_every_scoped_question_is_logged_with_its_documents(tmp_path, facts):
    a, lib, _ = build(tmp_path, facts, "The monthly account fee is AED 25. [@monthly account fee]")
    d = add(lib, TERMS)
    a.ask("What is the monthly account fee?", [d["document_id"]])
    rec = json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert rec["scope"] == "documents" and rec["documents"] == [d["document_id"]] and rec["status"] == "ANSWERED"


@pytest.mark.skipif(not (config.PDF_PATH.exists() and (config.DATA_DIR / "results" / "models.json").exists()), reason="needs the e5 model")
def test_real_e5_finds_the_right_page_of_an_uploaded_document(tmp_path, facts, e5):
    from fab.library import E5Embedder
    pdf = make_pdf([{"lines": ["Gold Savings Account. Opening requirements:", "a valid Emirates ID and a minimum opening balance of AED 1,000."]},
                    {"lines": ["Profit rate. The profit rate on the Gold Savings Account is variable", "and is reviewed every quarter."]},
                    {"lines": ["Closing the account. A customer may close the account at any time", "by written request."]}])
    a, lib, _ = build(tmp_path, facts, "The minimum opening balance is AED 1,000. [@minimum opening balance]", embedder=E5Embedder(model=e5.model))
    d = add(lib, pdf, version="1", name="Gold Savings Account")
    assert d["processing_config"]["embedding_model"] == "intfloat/multilingual-e5-base" and d["processing_config"]["passage_prefix"] == "passage: "
    ans = a.ask("How much money do I need to open the account?", [d["document_id"]]).to_dict()
    assert ans["status"] == "ANSWERED" and ans["citations"][0]["page"] == 1 and ans["citations"][0]["document"] == "Gold Savings Account"


# ------------------------------------------------------------------ REST endpoints
@pytest.fixture
def client(tmp_path, facts):
    a, lib, llm = build(tmp_path, facts, "The monthly account fee is AED 25. [@monthly account fee]")
    with TestClient(create_app(a)) as c:
        c.lib, c.llm = lib, llm
        yield c


def upload(c, data=TERMS, name="gold.pdf", **form):
    form.setdefault("version", "3.1")
    form.setdefault("doc_type", "terms_and_conditions")
    return c.post("/api/documents/upload", files={"file": (name, data, "application/pdf")}, data=form)


def wait_ready(c, i, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        s = c.get(f"/api/documents/{i}/status").json()
        if s["searchable"] or s["extraction_status"] == "FAILED" or s["embedding_status"] == "FAILED":
            return s
        time.sleep(0.05)
    raise AssertionError("document did not finish")


def test_api_upload_returns_202_location_and_processes_in_the_background(client):
    r = upload(client, name="Gold Terms.pdf", date="2026-01-15")
    assert r.status_code == 202
    d = r.json()
    assert r.headers["location"] == f"/api/documents/{d['document_id']}" and d["review_status"] == "PENDING" and d["verification_status"] == "UNVERIFIED"
    s = wait_ready(client, d["document_id"])
    assert s["extraction_status"] == "COMPLETED" and s["embedding_status"] == "COMPLETED" and s["progress"]["stage"] == "done" and s["errors"] == []
    full = client.get(f"/api/documents/{d['document_id']}").json()
    assert full["name"] == "Gold Terms.pdf" and full["date"] == "2026-01-15" and full["page_count"] == 1 and full["sha256"] and full["licence_status"] == "PENDING"


def test_api_errors_have_one_clear_shape(client):
    d = upload(client).json()
    wait_ready(client, d["document_id"])
    dup = upload(client, name="again.pdf")
    assert dup.status_code == 409 and dup.json()["detail"]["error"] == "duplicate_document" and dup.json()["detail"]["existing_document_id"] == d["document_id"]
    for resp, status, code in [(upload(client, b"plain text", "x.pdf"), 415, "not_a_pdf"), (upload(client, b"", "x.pdf"), 400, "empty_file"),
                               (upload(client, V1, "v.pdf", doc_type="nope"), 422, "bad_doc_type"), (client.get("/api/documents/nothing-here"), 404, "not_found"),
                               (client.get(f"/api/documents/{d['document_id']}/pages?page=9"), 404, "page_not_found"), (client.get("/api/documents/UPPER.CASE"), 404, "not_found")]:
        assert resp.status_code == status and resp.json()["detail"]["error"] == code and resp.json()["detail"]["message"]


def test_api_list_get_pages_text_and_filters(client):
    a = upload(client, V1, "t1.pdf", version="1.0", family="terms").json()
    b = upload(client, V2, "t2.pdf", version="2.0", family="terms").json()
    for x in (a, b):
        wait_ready(client, x["document_id"])
    lst = client.get("/api/documents").json()
    assert lst["documents"][0]["document_id"] == BUILTIN_ID and lst["count"] == 3
    assert [d["version"] for d in client.get("/api/documents?family=terms").json()["documents"]] == ["1.0", "2.0"]
    assert client.get("/api/documents?status=FAILED").json()["count"] == 0
    p = client.get(f"/api/documents/{a['document_id']}/pages").json()
    assert p["pages"][0]["page"] == 1 and "AED 20" in p["pages"][0]["text"]
    assert "--- page 1 ---" in client.get(f"/api/documents/{a['document_id']}/text").json()["text"]
    kfs = client.get(f"/api/documents/{BUILTIN_ID}/pages").json()
    assert len(kfs["pages"]) == 6 and "Fees and charges" in kfs["pages"][4]["text"] and kfs["pages"][4]["tables"]


def test_api_reprocess_and_stale_flag(client):
    d = upload(client).json()
    wait_ready(client, d["document_id"])
    client.lib.embedder.version = "v2"
    assert client.get(f"/api/documents/{d['document_id']}").json()["stale"] is True
    r = client.post(f"/api/documents/{d['document_id']}/reprocess")
    assert r.status_code == 202
    wait_ready(client, d["document_id"])
    assert client.get(f"/api/documents/{d['document_id']}").json()["stale"] is False
    assert client.post(f"/api/documents/{BUILTIN_ID}/reprocess").json()["detail"]["error"] == "builtin_not_reprocessable"


def test_api_delete_needs_confirmation_and_protects_the_kfs(client):
    d = upload(client).json()
    i = d["document_id"]
    wait_ready(client, i)
    r = client.delete(f"/api/documents/{i}")
    assert r.status_code == 400 and r.json()["detail"]["error"] == "confirmation_required" and f"confirm={i}" in r.json()["detail"]["message"]
    assert client.delete(f"/api/documents/{i}?confirm=other").status_code == 400
    assert client.delete(f"/api/documents/{BUILTIN_ID}?confirm={BUILTIN_ID}").status_code == 403
    ok = client.delete(f"/api/documents/{i}?confirm={i}")
    assert ok.status_code == 200 and ok.json()["deleted"] is True and client.get(f"/api/documents/{i}").status_code == 404


def test_api_cannot_set_verification_review_or_licence(client):
    d = upload(client).json()
    for method in (client.patch, client.put):
        assert method(f"/api/documents/{d['document_id']}", json={"review_status": "VERIFIED", "licence_status": "APPROVED"}).status_code == 405
    wait_ready(client, d["document_id"])
    g = client.get(f"/api/documents/{d['document_id']}").json()
    assert (g["verification_status"], g["review_status"], g["licence_status"]) == ("UNVERIFIED", "PENDING", "PENDING")


def test_api_chat_with_document_ids_and_without(client):
    d = upload(client).json()
    wait_ready(client, d["document_id"])
    scoped = client.post("/api/chat", json={"question": "What is the monthly account fee?", "document_ids": [d["document_id"]]}).json()
    assert scoped["supported"] is True and scoped["citations"][0]["document_id"] == d["document_id"] and scoped["citations"][0]["document_version"] == "3.1"
    full = client.post("/ask", json={"question": "What is the monthly account fee?", "document_ids": [d["document_id"]]}).json()
    assert full["scope"] == "documents" and full["documents"][0]["document_id"] == d["document_id"]
    assert client.post("/ask", json={"question": "x", "document_ids": ["nope"]}).status_code == 404
    mixed = client.post("/ask", json={"question": "x", "document_ids": [BUILTIN_ID, d["document_id"]]})
    assert mixed.status_code == 400 and mixed.json()["detail"]["error"] == "mixed_scope"
    default = client.post("/ask", json={"question": "What is the processing fee?"}).json()
    assert default["scope"] == "kfs"


def test_api_health_reports_the_library(client):
    d = upload(client).json()
    wait_ready(client, d["document_id"])
    lib = client.get("/health").json()["library"]
    assert lib["documents"] == 2 and lib["searchable"] == 2 and lib["processing"] == 0 and lib["failed"] == 0
