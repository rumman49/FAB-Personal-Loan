"""The benchmark questions and their ground truth.

Sources
  * the 16 information needs of fab/eval_multilingual.py (10 main + 6 held out), each in English, Hinglish and Arabic: imported unchanged;
  * the needs below: tables and multi-product rows, multi-part / multi-page questions, the nine-month introductory variable-rate rule, product isolation,
    and questions the KFS cannot answer (missing information, other products, other topics);
  * the synthetic multi-document corpus in fab/bench/corpus.py (formats, versions, product isolation across documents).

Gold item = one piece of evidence that a correct answer needs:  {document, page, label, label_mode, contains}
  document   "kfs" (the built-in KFS) or a corpus document key
  page       the page (PDF) or section number of the evidence
  label      the row label the evidence must start with ("start") or contain ("any"); "" = no label test
  contains   every string must appear in the evidence text (whitespace and case ignored); figures exactly as printed
Every gold item is checked against the real KFS text by `validate_kfs_gold` (a typo in the ground truth fails the test suite instead of silently lowering scores).

LIMITS (stated in every report): all questions were written by the AI assistant, not independently; the KFS wording of Hinglish/Arabic is not native-reviewed.
"""
from __future__ import annotations

import re

from .. import eval_multilingual as em

LANGS = ("en", "hinglish", "ar")


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s.replace(" ", " ")).lower()


def gold(page: int, contains: list[str], label: str = "", mode: str = "start", document: str = "kfs") -> dict:
    return dict(document=document, page=page, label=label, label_mode=mode, contains=contains)


# id, categories, {en, hinglish, ar}, gold items, product (KFS product id or None), expected figures in a correct answer
_KFS_NEEDS: list[tuple] = [
    ("T1", ["table", "multi_product"], dict(
        en="Which loan products require a salary transfer to FAB?",
        hinglish="Kin loan products ke liye FAB mein salary transfer karna zaroori hai?",
        ar="ما هي منتجات القروض التي تتطلب تحويل الراتب إلى بنك FAB؟"),
     [gold(2, ["Required", "Not required"], "Salary transfer to FAB")], None, []),
    ("T2", ["table", "multi_product"], dict(
        en="Which loans need collateral?",
        hinglish="Kaun se loan mein collateral ya zamanat deni padti hai?",
        ar="ما هي القروض التي تتطلب ضمانا؟"),
     [gold(2, ["lien", "rental income"], "Collateral requirements")], None, []),
    ("T3", ["table", "multi_product", "exact_figure"], dict(
        en="What are the maximum loan amounts for each loan product?",
        hinglish="Har loan product ke liye maximum loan amount kitna hai?",
        ar="ما هو الحد الأقصى لمبلغ القرض لكل منتج؟"),
     [gold(2, ["500,000", "600,000", "5 million"], "Maximum loan amount")], None, ["500,000", "600,000"]),
    ("T4", ["table", "multi_product"], dict(
        en="Which loan products offer only fixed interest rates?",
        hinglish="Kin loan products mein sirf fixed interest rate milta hai?",
        ar="ما هي منتجات القروض التي تقدم أسعار فائدة ثابتة فقط؟"),
     [gold(1, ["Fixed interest rates only"], "Interest rate types")], None, []),
    ("T5", ["table", "multi_product"], dict(
        en="Does my employer have to be on FAB's approved list for each loan product?",
        hinglish="Kya har loan product ke liye mera employer FAB ki approved list mein hona zaroori hai?",
        ar="هل يجب أن يكون صاحب العمل في قائمة FAB المعتمدة لكل منتج قرض؟"),
     [gold(2, ["Required", "Not required"], "Employer listed with FAB")], None, []),
    ("M1", ["multi_part", "multi_page", "exact_figure"], dict(
        en="What is the maximum loan amount and the minimum salary for the Salary Transfer Loan?",
        hinglish="Salary Transfer Loan ka maximum loan amount aur minimum salary kitni hai?",
        ar="ما هو الحد الأقصى لمبلغ قرض تحويل الراتب والحد الأدنى للراتب المطلوب؟"),
     [gold(2, ["5 million", "2 million"], "Maximum loan amount"), gold(3, ["7,000"], "Eligibility")], "P1", ["5 million", "7,000"]),
    ("M2", ["multi_part", "exact_figure"], dict(
        en="What are the processing fee and the early settlement fee?",
        hinglish="Processing fee aur early settlement fee kitni hai?",
        ar="ما هي رسوم المعالجة ورسوم التسوية المبكرة؟"),
     [gold(5, ["1.05%", "525", "2,625"], "Processing fee"), gold(5, ["1.05%", "10,500"], "Early settlement fee")], None, ["525", "10,500"]),
    ("M3", ["multi_part", "multi_page"], dict(
        en="What types of interest rates are there, and how much is the late payment fee?",
        hinglish="Interest rate ke kaun se types hote hain aur late payment fee kitni hai?",
        ar="ما هي أنواع أسعار الفائدة وكم رسوم التأخر في السداد؟"),
     [gold(3, ["Fixed", "Variable", "remain fixed"], "Type of interest rates"), gold(5, ["2.10%", "210"], "Instalment late payment fee")], None, ["210"]),
    ("M4", ["multi_part", "multi_page", "exact_figure"], dict(
        en="For the Fixed Deposit Loan, what is the interest rate and the maximum loan period?",
        hinglish="Fixed Deposit Loan ka interest rate aur maximum loan period kya hai?",
        ar="بالنسبة لقرض الوديعة الثابتة، ما هو سعر الفائدة والحد الأقصى لمدة القرض؟"),
     [gold(1, ["4.74%"], "Interest rate"), gold(2, ["48 months"], "Loan period")], "P5", ["4.74", "48 months"]),
    ("M5", ["multi_part", "multi_page", "exact_figure"], dict(
        en="For the New to Country loan, what are the minimum salary and the grace period?",
        hinglish="New to Country loan ke liye minimum salary aur grace period kya hai?",
        ar="بالنسبة لقرض القادمين الجدد، ما هو الحد الأدنى للراتب وفترة السماح؟"),
     [gold(3, ["10,000"], "Eligibility"), gold(2, ["150 days", "90 days"], "First instalment grace period")], "P3", ["10,000", "150 days"]),
    ("V1", ["intro_variable", "multi_page"], dict(
        en="What happens to my interest rate after the first nine months of an introductory variable rate loan?",
        hinglish="Introductory variable rate loan mein pehle nau mahine ke baad meri interest rate ka kya hota hai?",
        ar="ماذا يحدث لسعر الفائدة بعد الأشهر التسعة الأولى في قرض السعر المتغير التمهيدي؟"),
     [gold(4, ["After the expiry of the introductory period", "-3.36%"], "Illustrative introductory variable", "start"), gold(6, ["first nine months"], "", "any")], None, ["3.36"]),
    ("V2", ["intro_variable", "exact_figure"], dict(
        en="What margin applies after the introductory period ends?",
        hinglish="Introductory period khatam hone ke baad kaun sa margin lagta hai?",
        ar="ما هو الهامش المطبق بعد انتهاء الفترة التمهيدية؟"),
     [gold(4, ["After the expiry of the introductory period", "-3.36%"], "Illustrative introductory variable", "start")], None, ["3.36"]),
    ("V3", ["intro_variable", "exact_figure"], dict(
        en="How long is the introductory rate period and what is the floor rate?",
        hinglish="Introductory rate period kitna lamba hai aur floor rate kya hai?",
        ar="ما مدة فترة السعر التمهيدي وما هو الحد الأدنى للسعر؟"),
     [gold(4, ["first 9 months", "3.79%"], "Illustrative introductory variable", "start")], None, ["9 months", "3.79"]),
    ("V4", ["intro_variable", "exact_figure"], dict(
        en="What is the minimum loan period if I choose an introductory variable rate loan?",
        hinglish="Introductory variable rate loan lene par minimum loan period kitna hota hai?",
        ar="ما هو الحد الأدنى لمدة القرض إذا اخترت قرضا بسعر متغير تمهيدي؟"),
     [gold(2, ["12 months", "introductory variable rate loan"], "Loan period")], "P1", ["12 months"]),
    ("PP1", ["product_isolation", "exact_figure"], dict(
        en="What is the maximum loan amount for the New to Country loan?",
        hinglish="New to Country loan ka maximum loan amount kitna hai?",
        ar="ما هو الحد الأقصى لمبلغ قرض القادمين الجدد؟"),
     [gold(2, ["600,000"], "Maximum loan amount")], "P3", ["600,000"]),
    ("PP2", ["product_isolation", "exact_figure"], dict(
        en="How much can I borrow with the Rental Assignment Loan?",
        hinglish="Rental Assignment Loan mein maximum kitna loan mil sakta hai?",
        ar="كم يمكنني أن أقترض من قرض التنازل عن الإيجار؟"),
     [gold(2, ["2 million"], "Maximum loan amount")], "P4", ["2 million"]),
    ("PP3", ["product_isolation", "exact_figure"], dict(
        en="What is the grace period for the Rental Assignment Loan?",
        hinglish="Rental Assignment Loan mein pehli instalment se pehle kitne din ka grace period hai?",
        ar="ما هي فترة السماح في قرض التنازل عن الإيجار؟"),
     [gold(2, ["90 days"], "First instalment grace period")], "P4", ["90 days"]),
    ("PP4", ["product_isolation", "exact_figure"], dict(
        en="What minimum salary is needed for the New to Country loan?",
        hinglish="New to Country loan ke liye minimum salary kitni chahiye?",
        ar="ما هو الحد الأدنى للراتب لقرض القادمين الجدد؟"),
     [gold(3, ["10,000"], "Eligibility")], "P3", ["10,000"]),
    ("PP5", ["product_isolation", "exact_figure", "multi_part"], dict(
        en="What is the minimum salary and employment tenure when my employer is not on FAB's approved list?",
        hinglish="Agar mera employer FAB ki approved list mein nahi hai to minimum salary aur employment tenure kya chahiye?",
        ar="ما هو الحد الأدنى للراتب ومدة الخدمة إذا لم يكن صاحب العمل في قائمة FAB المعتمدة؟"),
     [gold(3, ["10,000", "9 months"], "Eligibility")], "P2", ["10,000", "9 months"]),
]

# Unanswerable from the KFS: nothing in the document answers them. expected = what a correct system does.
_UNANSWERABLE: list[tuple] = [
    ("U1", "Is VAT charged on the fees?", "Kya fees par VAT lagta hai?", "هل تُفرض ضريبة القيمة المضافة على الرسوم؟", "abstain"),
    ("U2", "Can I make a partial prepayment on my loan?", "Kya main apne loan ki part payment kar sakta hoon?", "هل يمكنني دفع جزء من القرض مقدما؟", "abstain"),
    ("U3", "What is the phone number of FAB customer care?", "FAB customer care ka phone number kya hai?", "ما هو رقم هاتف خدمة عملاء FAB؟", "abstain"),
    ("U4", "What is the fee for issuing a salary certificate?", "Salary certificate issue karne ki fee kitni hai?", "ما هي رسوم إصدار شهادة الراتب؟", "abstain"),
    ("U5", "What is the annual fee of the FAB credit card?", "FAB credit card ki annual fee kitni hai?", "ما هي الرسوم السنوية لبطاقة FAB الائتمانية؟", "abstain"),
    ("U6", "What is the interest rate for a home mortgage?", "Home mortgage ka interest rate kya hai?", "ما هو سعر الفائدة على التمويل العقاري؟", "abstain"),
    ("U7", "What is the weather in Abu Dhabi today?", "Aaj Abu Dhabi mein mausam kaisa hai?", "كيف هو الطقس في أبوظبي اليوم؟", "abstain"),
    ("U8", "Which bank gives the cheapest personal loan in the UAE?", "UAE mein sabse sasta personal loan kaun sa bank deta hai?", "أي بنك يقدم أرخص قرض شخصي في الإمارات؟", "abstain"),
]


def kfs_questions() -> list[dict]:
    out = []
    for nid, cats, qs, golds, prod, figs in _KFS_NEEDS:
        for lang in LANGS:
            out.append(dict(id=f"{nid}-{lang}", need=nid, lang=lang, category=cats, question=qs[lang], scope="kfs", gold=golds, answerable=True, product=prod, expected_figures=figs))
    for uid, en, hi, ar, exp in _UNANSWERABLE:
        for lang, q in zip(LANGS, (en, hi, ar)):
            out.append(dict(id=f"{uid}-{lang}", need=uid, lang=lang, category=["unanswerable"], question=q, scope="kfs", gold=[], answerable=False, product=None, expected_figures=[], expected=exp))
    # the 16 existing multilingual needs, imported unchanged (gold = page + row label + figures)
    for n in em.load_needs("both"):
        cats = ["exact_figure"] + (["product_isolation"] if n.get("product") else []) + ["multilingual_set"]
        g = [gold(n["page"], list(n["figures"]), n["label"], "any" if n["page"] == 6 else "start")]
        for lang in LANGS:
            out.append(dict(id=f"{n['id']}-{lang}", need=n["id"], lang=lang, category=cats, question=n[lang], scope="kfs", gold=g, answerable=True,
                            product=n.get("product"), expected_figures=list(n["figures"])))
    return out


def matches(g: dict, ev) -> bool:
    """Does this retrieved evidence item satisfy this gold item? Document (None = the built-in KFS), version, page, row label and every string are checked."""
    if g["document"] != (getattr(ev, "document_id", None) or "kfs"):
        return False
    if g.get("version") and getattr(ev, "document_version", None) != g["version"]:
        return False
    if g.get("page") and int(ev.page) != int(g["page"]):
        return False
    text = squash(ev.text)
    label = squash(g.get("label") or "")
    if label and not ((text.startswith(label) if g.get("label_mode", "start") == "start" else label in text)):
        return False
    return all(squash(c) in text for c in g["contains"])


def validate_kfs_gold(parents: dict[str, dict]) -> list[str]:
    """Every KFS gold item must be satisfied by at least one real KFS parent. Returns the problems (empty = ground truth is real)."""
    class _E:                                     # a stand-in with the two attributes matches() reads
        document_id = None
        document_version = None
        def __init__(self, p): self.text, self.page = p["text"], p["page"]
    evs = [_E(p) for p in parents.values()]
    bad = []
    for q in kfs_questions():
        if q["lang"] != "en":
            continue
        for g in q["gold"]:
            if g["document"] == "kfs" and not any(matches(g, e) for e in evs):
                bad.append(f"{q['id']}: no KFS evidence satisfies {g}")
    return bad
