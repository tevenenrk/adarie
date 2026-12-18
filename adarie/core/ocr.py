"""Rozpoznawanie tekstu (OCR) i wyciąganie tekstu ze stron.

OCR korzysta z silnika Tesseract wbudowanego w bibliotekę MuPDF – potrzebne są
tylko pliki językowe *.traineddata (folder „tessdata” dołączany do programu).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Callable, Sequence

import pymupdf

from .fonts import FontStyle, get_font

ProgressCb = Callable[[int, int], None] | None

LANGUAGE_NAMES = {
    "pol": "polski", "eng": "angielski", "deu": "niemiecki", "ukr": "ukraiński",
    "rus": "rosyjski", "fra": "francuski", "spa": "hiszpański", "ita": "włoski",
    "ces": "czeski", "slk": "słowacki", "lit": "litewski", "nld": "niderlandzki",
}


def app_base_dirs() -> list[str]:
    dirs = []
    if getattr(sys, "frozen", False):
        dirs.append(os.path.dirname(sys.executable))
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(meipass)
    dirs.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    return dirs


def find_tessdata() -> str | None:
    """Szuka folderu z danymi językowymi Tesseract."""
    candidates = []
    env = os.environ.get("TESSDATA_PREFIX")
    if env:
        candidates += [env, os.path.join(env, "tessdata")]
    for base in app_base_dirs():
        candidates.append(os.path.join(base, "tessdata"))
    if sys.platform.startswith("win"):
        for pf in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                   os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                   os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
            candidates.append(os.path.join(pf, "Tesseract-OCR", "tessdata"))
    else:
        candidates += ["/usr/share/tesseract-ocr/5/tessdata", "/usr/share/tesseract-ocr/4.00/tessdata",
                       "/usr/share/tessdata", "/usr/local/share/tessdata", "/opt/homebrew/share/tessdata"]
    for c in candidates:
        if c and os.path.isdir(c) and any(f.endswith(".traineddata") for f in os.listdir(c)):
            return c
    try:
        found = pymupdf.get_tessdata()
        if found and os.path.isdir(found):
            return found
    except Exception:
        pass
    return None


def available_languages(tessdata: str | None = None) -> list[str]:
    tessdata = tessdata or find_tessdata()
    if not tessdata:
        return []
    langs = sorted(f[:-12] for f in os.listdir(tessdata) if f.endswith(".traineddata"))
    return [l for l in langs if l not in ("osd", "equ")]


def language_options(tessdata: str | None = None) -> list[tuple[str, str]]:
    """Pozycje listy wyboru języka OCR: (etykieta, kod), łącznie z kombinacjami."""
    langs = available_languages(tessdata)
    opts = []
    combos = [("pol+eng", "polski + angielski"), ("pol+deu", "polski + niemiecki"),
              ("deu+eng", "niemiecki + angielski"), ("pol+eng+deu", "polski + angielski + niemiecki")]
    for code, label in combos:
        if all(c in langs for c in code.split("+")):
            opts.append((label, code))
    for l in langs:
        opts.append((LANGUAGE_NAMES.get(l, l), l))
    return opts


def ensure_ocr(lang: str) -> str:
    tessdata = find_tessdata()
    if not tessdata:
        raise RuntimeError("Nie znaleziono danych OCR (folder „tessdata” obok programu).")
    missing = [l for l in lang.split("+") if not os.path.isfile(os.path.join(tessdata, f"{l}.traineddata"))]
    if missing:
        raise RuntimeError(f"Brak danych językowych OCR: {', '.join(missing)} (w {tessdata}).")
    return tessdata


def page_has_text(page: pymupdf.Page, min_chars: int = 25) -> bool:
    return len(page.get_text("text").strip()) >= min_chars


def ocr_textpage(page: pymupdf.Page, lang: str = "pol", dpi: int = 300) -> pymupdf.TextPage:
    tessdata = ensure_ocr(lang)
    return page.get_textpage_ocr(language=lang, dpi=dpi, full=True, tessdata=tessdata)


def page_text(page: pymupdf.Page, mode: str = "auto", lang: str = "pol", dpi: int = 300,
              clip: pymupdf.Rect | None = None) -> str:
    """mode: 'text' – tylko warstwa tekstowa, 'ocr' – zawsze OCR, 'auto' – OCR gdy brak tekstu."""
    use_ocr = mode == "ocr" or (mode == "auto" and not page_has_text(page))
    if use_ocr:
        tp = ocr_textpage(page, lang, dpi)
        return page.get_text("text", textpage=tp, clip=clip, sort=True)
    return page.get_text("text", clip=clip, sort=True)


def extract_text(src_path: str, mode: str = "auto", lang: str = "pol", dpi: int = 300,
                 pages: Sequence[int] | None = None, progress: ProgressCb = None) -> list[str]:
    with pymupdf.open(src_path) as doc:
        idx = list(pages) if pages is not None else list(range(doc.page_count))
        out = []
        for n, i in enumerate(idx):
            out.append(page_text(doc[i], mode, lang, dpi))
            if progress:
                progress(n + 1, len(idx))
        return out


@dataclass
class SearchableResult:
    out_path: str
    ocr_pages: int
    skipped_pages: int
    words: int


def add_text_layer(page: pymupdf.Page, tp: pymupdf.TextPage) -> int:
    """Dodaje niewidoczną warstwę tekstu (z OCR) – strona wygląda tak samo,
    ale tekst można zaznaczać, kopiować i wyszukiwać."""
    font = get_font(FontStyle("sans"))
    words = page.get_text("words", textpage=tp)
    if not words:
        return 0
    tw = pymupdf.TextWriter(page.rect)
    count = 0
    for x0, y0, x1, y1, word, *_ in words:
        if not word.strip():
            continue
        w = font.text_length(word, fontsize=1.0)
        if w <= 0:
            continue
        height = y1 - y0
        size = min((x1 - x0) / w, height * 1.1)
        if size < 1:
            continue
        tw.append((x0, y1 - height * 0.2), word + " ", font=font, fontsize=size)
        count += 1
    if count:
        tw.write_text(page, render_mode=3)
    return count


def make_searchable(src_path: str, out_path: str, lang: str = "pol", dpi: int = 300,
                    skip_pages_with_text: bool = True, progress: ProgressCb = None) -> SearchableResult:
    """Tworzy PDF z warstwą tekstową (przeszukiwalny), zachowując wygląd stron."""
    ensure_ocr(lang)
    ocr_pages = skipped = words = 0
    with pymupdf.open(src_path) as doc:
        if not doc.is_pdf:
            pdf = pymupdf.open("pdf", doc.convert_to_pdf())
        else:
            pdf = doc
        for i, page in enumerate(pdf):
            if skip_pages_with_text and page_has_text(page):
                skipped += 1
            else:
                tp = ocr_textpage(page, lang, dpi)
                words += add_text_layer(page, tp)
                ocr_pages += 1
            if progress:
                progress(i + 1, pdf.page_count)
        pdf.save(out_path, garbage=3, deflate=True)
        if pdf is not doc:
            pdf.close()
    return SearchableResult(out_path, ocr_pages, skipped, words)
