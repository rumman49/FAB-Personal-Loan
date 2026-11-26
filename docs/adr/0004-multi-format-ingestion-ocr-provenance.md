# ADR-0004: Multi-format ingestion, OCR and provenance

Status: ACCEPTED. New dependencies are listed and justified; each is required by a format the owner asked for.

**Formats and libraries.** PDF: PyMuPDF (already used; tables via `find_tables`). DOCX: `python-docx` (paragraph styles give the heading path; tables give rows and headers). XLSX: `openpyxl` (one section per sheet; the first non-empty row is the header). CSV, TXT, Markdown, HTML: Python standard library only (`csv`, `html.parser`), no extra dependency.

**OCR.** Scanned PDFs have no text layer. Pages with no text are rendered to images and read by an OCR engine behind one small interface. Engines tried in order: Tesseract (if installed, languages eng+ara+hin), then EasyOCR (`ar`, `en`; pip-only, uses the already-installed torch). OCR text is flagged (`ocr_used`, `extraction_method = ocr:<engine>`) on every chunk, because OCR can misread figures; answers drawn from OCR text carry that flag in the evidence map. If no engine is available the document is reported FAILED with a clear reason, never silently skipped. OCR accuracy for Arabic and Hindi is measured on a rendered-scan test, not assumed.

**Provenance.** Each chunk keeps document id, version, effective date, page or locator, table id, row label and column header, extraction method and OCR flag. Citations are built from this, not from model output (existing rule).

**Versions.** A document belongs to a `family` and has a `version` and an `effective_date`. Two files with the same family and version but different content raise a warning (existing). A question can be restricted to a version or to "as of" a date.

**Pages without pages.** Formats with no pages use an ordinal section number plus a readable locator; the citation shows the locator. Nothing is labelled "page" that is not a page.

**Consequences.** `CHUNKER_VERSION` changes to `generic-2`, so documents processed earlier become STALE and can be reprocessed from the stored original (existing mechanism). The stored originals stay read-only.
