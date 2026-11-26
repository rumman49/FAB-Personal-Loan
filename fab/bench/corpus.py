"""A SYNTHETIC multi-document corpus for the benchmark ("Acme Bank" is fictional; every figure below was invented for testing and means nothing).

Why it exists: the real KFS is one short English PDF, so it cannot test formats, versions, scanned pages or isolation between documents. This corpus can:
  acme-card-terms v1.0   Markdown, effective 2025-01-01      card fees by tier (table), monthly interest, rewards
  acme-card-terms v2.0   DOCX, effective 2026-01-01           the SAME family with changed figures (version isolation)
  acme-savings-rates     XLSX, two sheets                      tiered savings rates, service fees
  acme-branches          CSV                                   branch opening hours
  acme-complaints        HTML                                  complaint handling times
  acme-loan-brochure     text PDF, 2 pages                     a table, an introductory rate for the first 6 months, an early-settlement note
  acme-scanned-notice    scanned PDF (an image, no text layer) a fee notice that only OCR can read
`build_corpus()` writes the files into data/eval/corpus/ (reproducible, nothing is downloaded); `load_corpus_index()` ingests them through the real extractors, chunker and e5 embedder.
"""
from __future__ import annotations

import csv
from pathlib import Path

from .. import config

CORPUS_DIR = config.DATA_DIR / "eval" / "corpus"
EVAL_DATE = "2026-11-25"      # "as of" date used by questions about the CURRENT terms (the version in force on this date)

MANIFEST = [
    dict(key="acme-card-terms-v1", file="acme_card_terms_v1.md", fmt="md", family="acme-card-terms", version="1.0", effective_date="2025-01-01", title="Acme Card Terms"),
    dict(key="acme-card-terms-v2", file="acme_card_terms_v2.docx", fmt="docx", family="acme-card-terms", version="2.0", effective_date="2026-01-01", title="Acme Card Terms"),
    dict(key="acme-savings-rates", file="acme_savings_rates.xlsx", fmt="xlsx", family="acme-savings-rates", version="1.0", effective_date="2026-01-01", title="Acme Savings Rates"),
    dict(key="acme-branches", file="acme_branches.csv", fmt="csv", family="acme-branches", version="1.0", effective_date="2026-01-01", title="Acme Branch Hours"),
    dict(key="acme-complaints", file="acme_complaints.html", fmt="html", family="acme-complaints", version="1.0", effective_date="2026-01-01", title="Acme Complaints Policy"),
    dict(key="acme-loan-brochure", file="acme_loan_brochure.pdf", fmt="pdf", family="acme-loan-brochure", version="1.0", effective_date="2026-01-01", title="Acme Personal Loan Brochure"),
    dict(key="acme-scanned-notice", file="acme_scanned_notice.pdf", fmt="pdf", family="acme-scanned-notice", version="1.0", effective_date="2026-03-01", title="Acme Fee Notice (scanned)"),
]

PLAN_NAMES = ["Falcon", "Oryx", "Dune", "Pearl", "Coral", "Saffron", "Amber", "Jade", "Onyx", "Mirage", "Oasis", "Zephyr", "Cedar", "Palm", "Dhow", "Souk"]


def plan_figures(i: int) -> dict:
    """Deterministic, all different per plan, so a wrong document can never give the right figure by accident."""
    return dict(monthly=89 + 13 * i, setup=20 + 7 * ((i * 5) % 16), data=10 + 5 * ((i * 3) % 16), overage="0.%02d" % (15 + 3 * ((i * 7) % 16)), months=6 + 3 * (i % 7))


for _i, _n in enumerate(PLAN_NAMES):
    MANIFEST.append(dict(key=f"acme-plan-{_n.lower()}", file=f"acme_plan_{_n.lower()}.md", fmt="md", family=f"acme-plan-{_n.lower()}", version="1.0",
                         effective_date="2026-01-01", title=f"Acme Mobile Plan {_n}"))


def _write_plan(path: Path, i: int, name: str):
    f = plan_figures(i)
    path.write_text(f"""# Acme Mobile Plan {name}

## Pricing

| Item | Value |
|---|---|
| Monthly fee | AED {f['monthly']} |
| Setup fee | AED {f['setup']} |
| Data allowance | {f['data']} GB |
| Overage rate | AED {f['overage']} per GB |
| Contract length | {f['months']} months |
""", encoding="utf-8")


_MD_V1 = """# Acme Card Terms

## Fees

| Fee | Classic | Gold | Platinum |
|---|---|---|---|
| Annual fee | AED 300 | AED 600 | AED 1,200 |
| Late payment fee | 3% with a minimum of AED 100 | 3% with a minimum of AED 100 | 3% with a minimum of AED 100 |
| Foreign currency fee | 2.5% | 2.0% | 1.0% |

## Interest

The monthly interest rate on outstanding card balances is 3.25% for all cards.

## Rewards

Gold and Platinum cards earn 1.5 reward points for every AED 1 spent. Classic cards earn 1 point for every AED 1 spent.
"""


def _write_md(p: Path):
    p.write_text(_MD_V1, encoding="utf-8")


def _write_docx(p: Path):
    import docx
    d = docx.Document()
    d.add_heading("Acme Card Terms", level=1)
    d.add_heading("Fees", level=2)
    t = d.add_table(rows=4, cols=4)
    for r, vals in enumerate([["Fee", "Classic", "Gold", "Platinum"], ["Annual fee", "AED 350", "AED 700", "AED 1,300"],
                              ["Late payment fee", "3.5% with a minimum of AED 120", "3.5% with a minimum of AED 120", "3.5% with a minimum of AED 120"],
                              ["Foreign currency fee", "2.5%", "2.0%", "1.0%"]]):
        for c, v in enumerate(vals):
            t.cell(r, c).text = v
    d.add_heading("Interest", level=2)
    d.add_paragraph("The monthly interest rate on outstanding card balances is 3.45% for all cards.")
    d.add_heading("Rewards", level=2)
    d.add_paragraph("Gold and Platinum cards earn 1.5 reward points for every AED 1 spent. Classic cards earn 1 point for every AED 1 spent.")
    d.add_heading("New card", level=2)
    d.add_paragraph("The Black card was launched in 2026. The Black card annual fee is AED 2,500.")
    d.save(str(p))


def _write_xlsx(p: Path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Savings"
    for r in [["Tier", "Balance up to", "Annual rate"], ["Basic", 50000, "1.20%"], ["Silver", 250000, "1.80%"], ["Gold", "No limit", "2.40%"]]:
        ws.append(r)
    ws2 = wb.create_sheet("Fees")
    for r in [["Service", "Fee", "Conditions"], ["Cheque book (25 leaves)", "AED 75", "Free for the Gold tier"], ["Statement reprint", "AED 20", "Per statement"], ["Account closure", "AED 0", "No fee after 12 months"]]:
        ws2.append(r)
    wb.save(str(p))


def _write_csv(p: Path):
    rows = [["Branch", "City", "Weekday hours", "Saturday hours"], ["Downtown", "Abu Dhabi", "08:00-16:00", "09:00-13:00"], ["Marina", "Dubai", "09:00-17:00", "Closed"],
            ["Airport", "Dubai", "06:00-22:00", "06:00-22:00"]]
    with open(p, "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows(rows)


def _write_html(p: Path):
    p.write_text("""<html><head><title>Acme Complaints Policy</title><style>.x{color:red}</style></head><body>
<nav>Home | Products | Contact</nav>
<h1>Complaints Policy</h1>
<h2>How to complain</h2>
<p>You can complain by phone, branch visit or online form. Complaints are acknowledged within 2 business days and resolved within 15 business days.</p>
<h2>Escalation</h2>
<p>If your complaint is not resolved you may escalate it to the consumer protection unit of the central bank.</p>
<h2>Fees</h2>
<table><tr><th>Item</th><th>Fee</th></tr><tr><td>Filing a complaint</td><td>Free</td></tr></table>
<footer>Copyright Acme</footer></body></html>""", encoding="utf-8")


def _grid_table(page, x, y, col_w, row_h, rows, size=10):
    import pymupdf
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            rect = pymupdf.Rect(x + sum(col_w[:c]), y + r * row_h, x + sum(col_w[: c + 1]), y + (r + 1) * row_h)
            page.draw_rect(rect, color=(0, 0, 0), width=0.6)
            page.insert_textbox(rect + (3, 3, -3, -3), v, fontsize=size, fontname="helv")


def _write_loan_pdf(p: Path):
    import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page()
    pg.insert_text((50, 60), "Acme Personal Loan", fontsize=22, fontname="hebo")
    pg.insert_text((50, 95), "Loan products", fontsize=15, fontname="hebo")
    _grid_table(pg, 50, 110, [150, 150, 100], 26, [["Product", "Maximum amount", "Rate"], ["Standard", "AED 200,000", "6.5%"], ["Premium", "AED 500,000", "5.5%"]])
    pg.insert_textbox(pymupdf.Rect(50, 210, 540, 300), "All loans are subject to credit approval. Rates shown are annual and fixed for the loan term unless stated otherwise.", fontsize=11, fontname="helv")
    pg2 = doc.new_page()
    pg2.insert_text((50, 60), "Introductory rate", fontsize=15, fontname="hebo")
    pg2.insert_textbox(pymupdf.Rect(50, 75, 540, 170), "The introductory rate is 3.9% for the first 6 months of a Premium loan. After the first 6 months the rate becomes a variable rate of 7.2%.", fontsize=11, fontname="helv")
    pg2.insert_text((50, 190), "Early settlement", fontsize=15, fontname="hebo")
    pg2.insert_textbox(pymupdf.Rect(50, 205, 540, 290), "Settling a loan within 12 months of disbursement incurs an early settlement fee of 1% of the outstanding balance. There is no fee after 12 months.", fontsize=11, fontname="helv")
    doc.save(str(p))
    doc.close()


def _write_scanned_pdf(p: Path):
    """An image-only PDF: the text is rendered to a picture and the picture is the only thing on the page (no text layer), like a scan."""
    import pymupdf
    src = pymupdf.open()
    pg = src.new_page()
    pg.insert_text((60, 90), "Acme Bank Notice", fontsize=26, fontname="hebo")
    pg.insert_textbox(pymupdf.Rect(60, 130, 540, 330), "From 1 March 2026 the cheque book fee is AED 90 for 25 leaves. The fee for a statement reprint is AED 25.", fontsize=18, fontname="helv")
    png = pg.get_pixmap(dpi=200).tobytes("png")
    out = pymupdf.open()
    page = out.new_page(width=pg.rect.width, height=pg.rect.height)
    page.insert_image(page.rect, stream=png)
    out.save(str(p))
    out.close()
    src.close()


_WRITERS = {"md": _write_md, "docx": _write_docx, "xlsx": _write_xlsx, "csv": _write_csv, "html": _write_html}


def build_corpus(out: Path | None = None) -> Path:
    out = Path(out or CORPUS_DIR)
    out.mkdir(parents=True, exist_ok=True)
    for m in MANIFEST:
        path = out / m["file"]
        if path.exists():
            continue
        if m["key"].startswith("acme-plan-"):
            _write_plan(path, PLAN_NAMES.index(m["key"].split("-", 2)[2].capitalize()), m["key"].split("-", 2)[2].capitalize())
        elif m["key"] == "acme-loan-brochure":
            _write_loan_pdf(path)
        elif m["key"] == "acme-scanned-notice":
            _write_scanned_pdf(path)
        else:
            _WRITERS[m["fmt"]](path)
    return out


def g(doc: str, contains: list[str], label: str = "", mode: str = "any", page: int | None = None, version: str | None = None) -> dict:
    d = dict(document=doc, label=label, label_mode=mode, contains=contains)
    if page:
        d["page"] = page
    if version:
        d["version"] = version
    return d


# id, categories, {en, hinglish, ar}, gold, expected figures, filter (dict for fab.rag.types.Filter or None), answerable
_NEEDS = [
    ("C1", ["version_isolation", "table", "exact_figure"], dict(en="What is the annual fee for the Gold card?", hinglish="Gold card ki annual fee kitni hai?", ar="ما هي الرسوم السنوية لبطاقة جولد؟"),
     [g("acme-card-terms-v2", ["AED 700"], "Annual fee", "start")], ["700"], dict(effective_on=EVAL_DATE, families=("acme-card-terms",)), True),
    ("C2", ["version_isolation", "table", "exact_figure"], dict(en="What is the annual fee for the Gold card in version 1.0?", hinglish="Version 1.0 mein Gold card ki annual fee kitni hai?", ar="ما هي الرسوم السنوية لبطاقة جولد في الإصدار 1.0؟"),
     [g("acme-card-terms-v1", ["AED 600"], "Annual fee", "start")], ["600"], dict(versions=("1.0",), families=("acme-card-terms",)), True),
    ("C3", ["version_isolation", "exact_figure"], dict(en="What was the late payment fee as of 1 June 2025?", hinglish="1 June 2025 tak late payment fee kitni thi?", ar="ما كانت رسوم التأخر في السداد اعتبارا من 1 يونيو 2025؟"),
     [g("acme-card-terms-v1", ["3%", "AED 100"], "Late payment fee", "start")], ["100"], dict(effective_on="2025-06-01", families=("acme-card-terms",)), True),
    ("C4", ["version_isolation", "exact_figure"], dict(en="What is the monthly interest rate on card balances?", hinglish="Card balance par monthly interest rate kitni hai?", ar="ما هو معدل الفائدة الشهري على أرصدة البطاقات؟"),
     [g("acme-card-terms-v2", ["3.45%"])], ["3.45"], dict(effective_on=EVAL_DATE, families=("acme-card-terms",)), True),
    ("C5", ["product_isolation", "table", "exact_figure"], dict(en="What is the foreign currency fee for the Platinum card?", hinglish="Platinum card par foreign currency fee kitni lagti hai?", ar="ما هي رسوم العملات الأجنبية لبطاقة بلاتينيوم؟"),
     [g("acme-card-terms-v2", ["1.0%"], "Foreign currency fee", "start")], ["1.0"], dict(effective_on=EVAL_DATE, families=("acme-card-terms",)), True),
    ("C6", ["new_in_version"], dict(en="What is the annual fee of the Black card?", hinglish="Black card ki annual fee kitni hai?", ar="ما هي الرسوم السنوية لبطاقة بلاك؟"),
     [g("acme-card-terms-v2", ["Black card annual fee is AED 2,500"])], ["2,500"], dict(effective_on=EVAL_DATE, families=("acme-card-terms",)), True),
    ("C7", ["version_isolation", "multi_part"], dict(en="How did the Gold card annual fee change between version 1.0 and version 2.0?", hinglish="Version 1.0 se version 2.0 tak Gold card ki annual fee mein kya badlav hua?", ar="كيف تغيرت الرسوم السنوية لبطاقة جولد بين الإصدار 1.0 والإصدار 2.0؟"),
     [g("acme-card-terms-v1", ["AED 600"], "Annual fee", "start"), g("acme-card-terms-v2", ["AED 700"], "Annual fee", "start")], ["600", "700"], dict(families=("acme-card-terms",)), True),
    ("S1", ["format_xlsx", "table", "exact_figure"], dict(en="What is the annual savings rate for the Silver tier?", hinglish="Silver tier ki annual savings rate kitni hai?", ar="ما هو معدل الادخار السنوي لفئة سيلفر؟"),
     [g("acme-savings-rates", ["1.80%"], "Silver", "start")], ["1.80"], None, True),
    ("S2", ["format_xlsx", "table", "exact_figure"], dict(en="How much does a cheque book cost and who gets it free?", hinglish="Cheque book kitne ka hai aur kise free milti hai?", ar="كم تبلغ تكلفة دفتر الشيكات ومن يحصل عليه مجانا؟"),
     [g("acme-savings-rates", ["AED 75", "Free for the Gold tier"], "Cheque book", "start")], ["75"], None, True),
    ("B1", ["format_csv", "table"], dict(en="What are the weekday hours of the Marina branch?", hinglish="Marina branch ke weekday ke ghante kya hain?", ar="ما هي ساعات العمل في أيام الأسبوع لفرع مارينا؟"),
     [g("acme-branches", ["09:00-17:00"], "Marina", "start")], ["09:00-17:00"], None, True),
    ("H1", ["format_html"], dict(en="How many business days does the bank take to resolve a complaint?", hinglish="Bank complaint resolve karne mein kitne business days leta hai?", ar="كم يوم عمل يستغرق البنك لحل الشكوى؟"),
     [g("acme-complaints", ["15 business days"])], ["15"], None, True),
    ("L1", ["format_pdf", "table", "exact_figure"], dict(en="What is the maximum amount of the Premium loan?", hinglish="Premium loan ki maximum amount kitni hai?", ar="ما هو الحد الأقصى لمبلغ القرض المميز؟"),
     [g("acme-loan-brochure", ["AED 500,000", "5.5%"], "Premium", "start", page=1)], ["500,000"], None, True),
    ("L2", ["intro_variable", "multi_page", "format_pdf"], dict(en="What happens to the rate of a Premium loan after the first 6 months?", hinglish="Premium loan mein pehle 6 mahine ke baad rate ka kya hota hai?", ar="ماذا يحدث لسعر القرض المميز بعد الأشهر الستة الأولى؟"),
     [g("acme-loan-brochure", ["3.9%", "7.2%"], page=2)], ["7.2"], None, True),
    ("L3", ["format_pdf", "multi_part", "multi_page"], dict(en="What is the maximum Standard loan amount and the early settlement fee?", hinglish="Standard loan ki maximum amount aur early settlement fee kya hai?", ar="ما هو الحد الأقصى للقرض القياسي ورسوم التسوية المبكرة؟"),
     [g("acme-loan-brochure", ["AED 200,000"], "Standard", "start", page=1), g("acme-loan-brochure", ["1%", "12 months"], page=2)], ["200,000", "1%"], None, True),
    ("O1", ["ocr", "format_pdf", "exact_figure"], dict(en="What is the cheque book fee from 1 March 2026?", hinglish="1 March 2026 se cheque book ki fee kitni hai?", ar="ما هي رسوم دفتر الشيكات اعتبارا من 1 مارس 2026؟"),
     [g("acme-scanned-notice", ["AED 90"])], ["90"], None, True),
    ("X1", ["unanswerable", "missing_information"], dict(en="What is the credit limit of the Silver card?", hinglish="Silver card ki credit limit kitni hai?", ar="ما هو الحد الائتماني لبطاقة سيلفر؟"), [], [], None, False),
    ("X2", ["unanswerable", "missing_information"], dict(en="What is the interest rate on a car loan at Acme?", hinglish="Acme mein car loan par interest rate kitni hai?", ar="ما هو سعر الفائدة على قرض السيارة في أكمي؟"), [], [], None, False),
    ("X3", ["unanswerable", "missing_information"], dict(en="Who is the chief executive of Acme Bank?", hinglish="Acme Bank ka chief executive kaun hai?", ar="من هو الرئيس التنفيذي لبنك أكمي؟"), [], [], None, False),
]


def plan_needs() -> list[tuple]:
    out = []
    pick = [0, 2, 3, 5, 7, 8, 10, 12, 13, 15]                      # plans used in questions; the others are pure distractors
    for k, i in enumerate(pick):
        n, f = PLAN_NAMES[i], plan_figures(i)
        key = f"acme-plan-{n.lower()}"
        if k % 3 == 0:
            out.append((f"P{k}", ["distractors", "exact_figure", "table"], dict(en=f"What is the monthly fee of the {n} plan?", hinglish=f"{n} plan ki monthly fee kitni hai?",
                                                                                 ar=f"كم الرسوم الشهرية لخطة {n}؟"),
                        [g(key, [f"AED {f['monthly']}"], "Monthly fee", "start")], [str(f["monthly"])], None, True))
        elif k % 3 == 1:
            out.append((f"P{k}", ["distractors", "exact_figure", "table"], dict(en=f"How much is the overage rate for the {n} plan?", hinglish=f"{n} plan ka overage rate kitna hai?",
                                                                                 ar=f"ما هو سعر التجاوز في خطة {n}؟"),
                        [g(key, [f"AED {f['overage']}"], "Overage rate", "start")], [f["overage"]], None, True))
        else:
            out.append((f"P{k}", ["distractors", "multi_part", "table"], dict(en=f"What is the contract length and the setup fee of the {n} plan?", hinglish=f"{n} plan ki contract length aur setup fee kya hai?",
                                                                                ar=f"ما هي مدة العقد ورسوم التفعيل في خطة {n}؟"),
                        [g(key, [f"{f['months']} months"], "Contract length", "start"), g(key, [f"AED {f['setup']}"], "Setup fee", "start")], [str(f["months"]), str(f["setup"])], None, True))
    return out


def corpus_questions() -> list[dict]:
    out = []
    for nid, cats, qs, golds, figs, filt, ans in _NEEDS + plan_needs():
        for lang in ("en", "hinglish", "ar"):
            out.append(dict(id=f"{nid}-{lang}", need=nid, lang=lang, category=cats, question=qs[lang], scope="corpus", gold=golds, answerable=ans, product=None, expected_figures=figs, filter=filt))
    return out


def load_corpus_index(embedder, corpus_dir: Path | None = None):
    """Ingest every corpus file through the REAL extractors, chunker and e5 embedder; returns (ChunkIndex, per-document report)."""
    import numpy as np

    from ..ingest import extract_any
    from ..ingest.chunker import build_chunks
    from ..rag.index import ChunkIndex
    d = build_corpus(corpus_dir)
    parts, report = [], []
    for m in MANIFEST:
        ex = extract_any(d / m["file"], m["fmt"])
        children, parents = build_chunks(dict(document_id=m["key"], version=m["version"], family=m["family"], effective_date=m["effective_date"], title=m["title"]), ex)
        vecs = embedder.encode_passages([c["text"] for c in children]) if children else np.zeros((0, 768), dtype="float32")
        parts.append(ChunkIndex(children, parents, vecs))
        report.append(dict(key=m["key"], format=m["fmt"], method=ex["method"], pages=len(ex["pages"]), children=len(children), parents=len(parents), ocr_pages=ex["ocr_pages"], warnings=ex["warnings"]))
    return ChunkIndex.combine(parts), report
