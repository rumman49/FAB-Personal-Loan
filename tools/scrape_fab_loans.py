"""Scrape FAB loan-product web pages (HTML only; robots.txt does not block /en-ae/ pages).

Text is kept VERBATIM (no summarising). Output per page:
  data/scraped_loans/text/<slug>.json   blocks + provenance (url, retrieved_utc, html sha256)
  data/scraped_loans/pdf/<slug>.pdf     rendering of the same blocks, for the document library
Usage: python -I tools/scrape_fab_loans.py
"""
import hashlib, html, json, re, sys, time, datetime as dt
from pathlib import Path
import httpx, lxml.html
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "scraped_loans"
BASE = "https://www.bankfab.com"
UA = {"User-Agent": "Mozilla/5.0 (research; FAB loan assistant project)"}

# (url path, family) -- families kept separate: the project must never mix loan categories.
PAGES = [
 ("personal/loans/personal-loans", "personal-loan"),
 ("personal/loans/personal-loans/personal-loan", "personal-loan"),
 ("personal/loans/personal-loans/buyout-loans", "personal-loan"),
 ("personal/loans/personal-loans/landlord-loans", "personal-loan"),
 ("personal/loans/personal-loans/national-loans-scheme", "personal-loan"),
 ("personal/loans/personal-loans/new-to-country-employment-loans", "personal-loan"),
 ("personal/loans/personal-loans/non-listed-company-personal-loan", "personal-loan"),
 ("personal/loans/personal-loans/secured-loans", "personal-loan"),
 ("personal/elite/elite-personal-loan", "personal-loan"),
 ("personal/loans/car-loans", "car-loan"),
 ("personal/loans/car-loans/car-loans-for-salaried-individuals", "car-loan"),
 ("personal/loans/car-loans/car-loans-for-self-employed-individuals", "car-loan"),
 ("personal/mortgages", "mortgage"),
 ("personal/mortgages/first-time-homeowner", "mortgage"),
 ("personal/mortgages/existing-homeowner", "mortgage"),
 ("personal/mortgages/mortgage-loan-for-non-uae-residents", "mortgage"),
 ("personal/mortgages/mortgage-loan-for-residences-investment-in-uae", "mortgage"),
 ("personal/mortgages/mortgage-loan-for-small-buildings", "mortgage"),
 ("personal/mortgages/green-mortgage", "mortgage"),
 ("personal/elite/mortgage", "mortgage"),
 ("personal/national-housing-loan", "national-housing-loan"),
 ("personal/national-housing-loan/subsidized-additional-home-finance", "national-housing-loan"),
 ("personal/national-housing-loan/barakatna-home-service", "national-housing-loan"),
 ("personal/national-housing-loan/customers", "national-housing-loan"),
 ("personal/national-housing-loan/emi-calculation", "national-housing-loan"),
 ("personal/national-housing-loan/manage-loan-payments", "national-housing-loan"),
 ("personal/national-housing-loan/sheikh-zayed-housing-programme", "national-housing-loan"),
 ("islamic-banking/personal-islamic-banking/islamic-finances", "islamic-finance"),
 ("islamic-banking/elite-islamic-banking/elite-islamic-finances", "islamic-finance"),
 ("islamic-banking/elite-islamic-banking/elite-home-finance", "islamic-finance"),
 ("personal/help-and-support/faqs/mortgage-first-time-homeowner", "mortgage"),
 ("personal/help-and-support/faqs/mortgage-existing-homeowner", "mortgage"),
 ("personal/help-and-support/faqs/islamic-finance-first-time-homeowner", "islamic-finance"),
 ("personal/help-and-support/faqs/islamic-finance-existing-homeowner", "islamic-finance"),
 ("business-banking/loans", "business-loan"),
 ("business-banking/mortgages", "business-loan"),
 ("business-banking/trade-finance", "business-loan"),
]
PUA = re.compile(r"[-​‌‍﻿]")
HEAD = {"h1", "h2", "h3", "h4", "h5", "h6"}


def clean(s):
    return re.sub(r"\s+", " ", PUA.sub("", s)).strip()


def blocks_of(root):
    out = []
    def add(kind, text):
        text = clean(text) if isinstance(text, str) else text
        # slider/calculator readouts ("0", "7,000", "12.75") carry no meaning without their widget
        if isinstance(text, str) and re.fullmatch(r"[\d,.\s%]+", text):
            return
        if text and (not out or out[-1] != (kind, text)):
            out.append((kind, text))
    def walk(e):
        tag = e.tag if isinstance(e.tag, str) else ""
        cls = e.get("class") or "" if tag else ""
        # layout dividers ("OR" between bullet cards) are decoration, not page wording
        if "separator" in cls:
            return
        if e.get("role") == "tabpanel":
            lab = e.get("aria-labelledby") or ""
            el = e.getroottree().getroot().xpath(f"//*[@id='{lab}']") if lab else []
            label = clean(el[0].text_content()) if el and clean(el[0].text_content()) else                 re.sub(r"^panel-", "", (e.get("id") or "").split("---")[0]).replace("-", " ").capitalize()
            if label: add("h3", label)
        if tag in ("script", "style", "noscript", "svg", "form", "button", "select", "nav", "footer", "header"):
            return
        if tag in HEAD:
            add("h" + tag[1], e.text_content()); return
        if tag == "table":
            rows = []
            for tr in e.iter("tr"):
                cells = [clean(c.text_content()) for c in tr if c.tag in ("td", "th")]
                if any(cells): rows.append(cells)
            if rows: out.append(("table", rows))
            return
        if tag == "li":
            add("li", e.text_content()); return
        if tag == "p":
            add("p", e.text_content()); return
        kids = [c for c in e if isinstance(c.tag, str)]
        if not kids or all(c.tag in ("a", "span", "strong", "b", "em", "i", "br", "sup", "sub") for c in kids):
            add("p", e.text_content()); return
        if e.text and clean(e.text): add("p", e.text)
        for c in kids:
            walk(c)
            if c.tail and clean(c.tail): add("p", c.tail)
    walk(root)
    return out


def to_html(title, url, when, blocks):
    h = [f"<h1>{html.escape(title)}</h1><p>Source: {html.escape(url)}<br/>Retrieved (UTC): {when}<br/>"
         "Scraped verbatim from the public FAB website. Not reviewed or verified by FAB.</p>"]
    for k, v in blocks:
        if k == "table":
            h.append("<table border='1' cellpadding='3'>" + "".join(
                "<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in v) + "</table>")
        elif k == "li": h.append(f"<p>&bull; {html.escape(v)}</p>")
        elif k.startswith("h"): h.append(f"<h{min(int(k[1])+1,6)}>{html.escape(v)}</h{min(int(k[1])+1,6)}>")
        else: h.append(f"<p>{html.escape(v)}</p>")
    return "\n".join(h)


def render_pdf(htm, path):
    story = pymupdf.Story(htm, user_css="body{font-family:sans-serif;font-size:10pt} td{font-size:9pt}")
    w = pymupdf.DocumentWriter(str(path))
    mediabox = pymupdf.paper_rect("a4"); where = mediabox + (40, 40, -40, -40)
    more = 1
    while more:
        dev = w.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev); w.end_page()
    w.close()


def main():
    (OUT / "text").mkdir(parents=True, exist_ok=True); (OUT / "pdf").mkdir(exist_ok=True)
    manifest = []
    with httpx.Client(headers=UA, follow_redirects=True, timeout=40) as c:
        for path, fam in PAGES:
            url = f"{BASE}/en-ae/{path}"; slug = path.replace("/", "__")
            try:
                r = c.get(url)
            except Exception as ex:
                print("FAIL", url, ex); manifest.append({"url": url, "status": "error"}); continue
            if r.status_code != 200:
                print(r.status_code, url); manifest.append({"url": url, "status": r.status_code}); continue
            doc = lxml.html.fromstring(r.text)
            main_el = (doc.xpath("//main") or [doc.body])[0]
            title = clean((doc.xpath("//h1") or doc.xpath("//title"))[0].text_content())
            blocks = blocks_of(main_el)
            when = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M")
            chars = sum(len(v) if isinstance(v, str) else sum(len(x) for rr in v for x in rr) for _, v in blocks)
            rec = {"url": url, "final_url": str(r.url), "family": fam, "title": title, "retrieved_utc": when,
                   "html_sha256": hashlib.sha256(r.content).hexdigest(), "chars": chars, "blocks": blocks}
            (OUT / "text" / f"{slug}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), "utf-8")
            if chars < 400:
                print("THIN", chars, url); manifest.append({"url": url, "status": "thin", "chars": chars}); continue
            render_pdf(to_html(title, url, when, blocks), OUT / "pdf" / f"{slug}.pdf")
            manifest.append({"url": url, "slug": slug, "family": fam, "title": title, "chars": chars, "status": "ok"})
            print("ok", chars, url); time.sleep(1)
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=1), "utf-8")


if __name__ == "__main__":
    main()
