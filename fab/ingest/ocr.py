"""OCR for scanned pages (ADR-0004). One small interface, two engines tried in order:

  tesseract   the `tesseract` program if it is installed (languages eng+ara+hin, whichever are available)
  easyocr     pip-only, runs on the already installed torch (Arabic + English reader; Hindi + English reader on request)

If no engine works, scanned pages are reported as unreadable (the document fails with a clear reason); nothing is silently skipped. OCR text is flagged on every
chunk (`ocr=True`) because OCR can misread digits: the evidence map tells the reader and the answer checks still require every figure to be in the evidence.
OCR output is plain lines of text. Table structure of a scanned page is NOT reconstructed (stated limitation); the numbers on the page stay searchable.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile


class OcrUnavailable(Exception):
    pass


class TesseractEngine:
    name = "tesseract"

    def __init__(self, langs: str = "eng+ara+hin"):
        self.exe = shutil.which("tesseract")
        if not self.exe:
            raise OcrUnavailable("tesseract is not installed")
        have = subprocess.run([self.exe, "--list-langs"], capture_output=True, text=True, timeout=30).stdout.split()
        self.langs = "+".join(l for l in langs.split("+") if l in have) or "eng"

    def read(self, png: bytes) -> str:
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "page.png")
            open(p, "wb").write(png)
            r = subprocess.run([self.exe, p, "stdout", "-l", self.langs, "--psm", "6"], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise OcrUnavailable(f"tesseract failed: {r.stderr[:120]}")
        return r.stdout


class EasyOcrEngine:
    name = "easyocr"

    def __init__(self, langs: tuple[str, ...] = ("en", "ar")):
        try:
            import easyocr  # noqa: F401
        except Exception as e:  # noqa: BLE001
            raise OcrUnavailable(f"easyocr is not installed ({type(e).__name__})") from None
        self.langs = list(langs)
        self._reader = None

    @property
    def reader(self):
        if self._reader is None:
            import easyocr
            self._reader = easyocr.Reader(self.langs, gpu=False, verbose=False)
        return self._reader

    def read(self, png: bytes) -> str:
        import numpy as np
        from PIL import Image
        import io
        img = np.array(Image.open(io.BytesIO(png)).convert("RGB"))
        items = self.reader.readtext(img, detail=1, paragraph=False)
        # group boxes into lines by their vertical centre, left to right (Arabic lines right to left)
        rows: list[list[tuple[float, float, str]]] = []
        for box, text, _conf in sorted(items, key=lambda t: (sum(p[1] for p in t[0]) / 4)):
            cy = sum(p[1] for p in box) / 4
            cx = sum(p[0] for p in box) / 4
            h = max(p[1] for p in box) - min(p[1] for p in box)
            if rows and abs(rows[-1][0][0] - cy) <= max(8.0, 0.6 * h):
                rows[-1].append((cy, cx, text))
            else:
                rows.append([(cy, cx, text)])
        arabic = re.compile(r"[؀-ۿ]")
        lines = []
        for r in rows:
            r.sort(key=lambda t: t[1], reverse=any(arabic.search(t[2]) for t in r))
            lines.append(" ".join(t[2] for t in r))
        return "\n".join(lines)


_engine = None


def get_engine():
    """First engine that works, cached. Set FAB_OCR=off to disable, FAB_OCR=tesseract|easyocr to force one."""
    global _engine
    if _engine is not None:
        return _engine
    want = os.environ.get("FAB_OCR", "auto").lower()
    if want == "off":
        raise OcrUnavailable("OCR is switched off (FAB_OCR=off)")
    errors = []
    for cls in ([TesseractEngine, EasyOcrEngine] if want == "auto" else [TesseractEngine] if want == "tesseract" else [EasyOcrEngine]):
        try:
            _engine = cls()
            return _engine
        except OcrUnavailable as e:
            errors.append(str(e))
    raise OcrUnavailable("; ".join(errors))


def ocr_page_png(png: bytes) -> tuple[str, str]:
    """(text, engine name). Raises OcrUnavailable if no engine works."""
    eng = get_engine()
    return eng.read(png), eng.name
