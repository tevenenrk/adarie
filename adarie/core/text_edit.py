"""Modyfikacja tekstu w PDF: edycja linii, wyszukaj-i-zamień, dodawanie tekstu.

PDF nie jest edytorem tekstu – zmiana polega na usunięciu oryginalnych znaków
(redakcja bez wypełnienia, tło i grafika zostają) i wpisaniu nowego tekstu w tym
samym miejscu, tym samym rozmiarem i kolorem, czcionką możliwie najbliższą oryginałowi.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pymupdf

from .fonts import FontStyle, get_font, style_from_span


@dataclass
class TextStyle:
    size: float = 11.0
    color: tuple[float, float, float] = (0.0, 0.0, 0.0)
    font: FontStyle = field(default_factory=FontStyle)


@dataclass
class TextLine:
    page: int
    bbox: pymupdf.Rect
    origin: pymupdf.Point
    text: str
    style: TextStyle
    spans: list[dict]
    horizontal: bool = True


def int_to_rgb(c: int) -> tuple[float, float, float]:
    return (((c >> 16) & 255) / 255.0, ((c >> 8) & 255) / 255.0, (c & 255) / 255.0)


def _span_style(span: dict) -> TextStyle:
    return TextStyle(size=float(span["size"]), color=int_to_rgb(span["color"]),
                     font=style_from_span(span["font"], span["flags"]))


def get_lines(page: pymupdf.Page, textpage: pymupdf.TextPage | None = None) -> list[TextLine]:
    """Zwraca linie tekstu strony (w kolejności czytania). textpage – np. wynik OCR."""
    out = []
    data = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP,
                         textpage=textpage)
    for block in data["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            spans = [s for s in line["spans"] if s["text"]]
            text = "".join(s["text"] for s in spans)
            if not text.strip():
                continue
            main = max(spans, key=lambda s: len(s["text"].strip()))
            dx, dy = line["dir"]
            out.append(TextLine(
                page=page.number, bbox=pymupdf.Rect(line["bbox"]),
                origin=pymupdf.Point(spans[0]["origin"]), text=text,
                style=_span_style(main), spans=spans,
                horizontal=abs(dy) < 1e-3 and dx > 0))
    return out


def line_at(page: pymupdf.Page, point: pymupdf.Point) -> TextLine | None:
    best, best_d = None, 1e9
    for ln in get_lines(page):
        r = ln.bbox
        if r.contains(point):
            return ln
        # tolerancja kilku punktów
        dx = max(r.x0 - point.x, 0, point.x - r.x1)
        dy = max(r.y0 - point.y, 0, point.y - r.y1)
        d = (dx * dx + dy * dy) ** 0.5
        if d < best_d:
            best, best_d = ln, d
    return best if best_d <= 4 else None


def _erase_rect(origin: pymupdf.Point, bbox: pymupdf.Rect, size: float) -> pymupdf.Rect:
    """Prostokąt do usunięcia znaków – zawężony w pionie, by nie naruszyć sąsiednich linii."""
    y0 = max(bbox.y0, origin.y - size * 0.72)
    y1 = min(bbox.y1, origin.y + size * 0.12)
    if y1 <= y0:
        y0, y1 = bbox.y0, bbox.y1
    return pymupdf.Rect(bbox.x0 + 0.2, y0, bbox.x1 - 0.2, y1)


def erase_areas(page: pymupdf.Page, rects: list[pymupdf.Rect], fill: tuple | None = None) -> None:
    """Usuwa tekst z obszarów (grafika i obrazy pozostają nietknięte)."""
    for r in rects:
        page.add_redact_annot(r, fill=fill if fill is not None else False, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                          text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def write_text(page: pymupdf.Page, origin: pymupdf.Point, text: str, style: TextStyle,
               max_width: float | None = None, line_spacing: float = 1.2) -> pymupdf.Rect:
    """Wpisuje (wielolinijkowy) tekst od punktu bazowego. Zwraca obszar tekstu.

    Jeśli podano max_width, rozmiar czcionki jest zmniejszany, by najdłuższa linia się zmieściła.
    """
    font = get_font(style.font)
    size = style.size
    lines = text.split("\n")
    if max_width:
        widest = max(font.text_length(ln, fontsize=1.0) for ln in lines) or 1
        if widest * size > max_width:
            size = max(3.0, max_width / widest)
    tw = pymupdf.TextWriter(page.rect)
    y = origin.y
    for ln in lines:
        tw.append((origin.x, y), ln, font=font, fontsize=size)
        y += size * line_spacing
    tw.write_text(page, color=style.color)
    return tw.text_rect


def replace_line(page: pymupdf.Page, line: TextLine, new_text: str, style: TextStyle | None = None,
                 fit_width: bool = False) -> None:
    """Zastępuje całą linię nowym tekstem."""
    style = style or line.style
    erase_areas(page, [_erase_rect(line.origin, line.bbox, line.style.size)])
    if new_text.strip():
        write_text(page, line.origin, new_text, style, max_width=line.bbox.width if fit_width else None)


def add_text(page: pymupdf.Page, point: pymupdf.Point, text: str, style: TextStyle) -> pymupdf.Rect:
    """Dodaje nowy tekst; point to lewy-górny róg (przeliczany na linię bazową)."""
    origin = pymupdf.Point(point.x, point.y + style.size * 0.8)
    return write_text(page, origin, text, style)


def whiteout(page: pymupdf.Page, rect: pymupdf.Rect, color=(1, 1, 1)) -> None:
    """Zamalowuje obszar kolorem (np. ukrycie fragmentu) – również obrazy pod spodem."""
    page.add_redact_annot(rect, fill=color, cross_out=False)
    page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                          graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)


def _make_pattern(find: str, match_case: bool, whole_word: bool) -> re.Pattern:
    pat = re.escape(find)
    if whole_word:
        pat = rf"(?<!\w){pat}(?!\w)"
    return re.compile(pat, 0 if match_case else re.IGNORECASE)


def count_matches(doc: pymupdf.Document, find: str, match_case: bool = False, whole_word: bool = False,
                  pages: list[int] | None = None) -> int:
    if not find:
        return 0
    rx = _make_pattern(find, match_case, whole_word)
    total = 0
    for pno in pages if pages is not None else range(doc.page_count):
        for ln in get_lines(doc[pno]):
            for sp in ln.spans:
                total += len(rx.findall(sp["text"]))
    return total


def find_replace(doc: pymupdf.Document, find: str, replace: str, match_case: bool = False,
                 whole_word: bool = False, pages: list[int] | None = None) -> int:
    """Wyszukaj i zamień w całym dokumencie. Zwraca liczbę zamian.

    Zamiana odbywa się w obrębie fragmentu tekstu o jednolitym stylu (span), z
    zachowaniem rozmiaru, koloru i pozycji. Tekst po zamianie we fragmencie jest
    przepisywany w całości, aby odstępy pozostały spójne.
    """
    if not find:
        return 0
    rx = _make_pattern(find, match_case, whole_word)
    total = 0
    for pno in pages if pages is not None else range(doc.page_count):
        page = doc[pno]
        jobs = []
        for ln in get_lines(page):
            if not ln.horizontal:
                continue
            for sp in ln.spans:
                new, n = rx.subn(lambda _m: replace, sp["text"])
                if n:
                    total += n
                    jobs.append((sp, new))
        if not jobs:
            continue
        rects = [_erase_rect(pymupdf.Point(sp["origin"]), pymupdf.Rect(sp["bbox"]), sp["size"])
                 for sp, _ in jobs]
        erase_areas(page, rects)
        for sp, new in jobs:
            if new.strip():
                write_text(page, pymupdf.Point(sp["origin"]), new, _span_style(sp))
    return total


def search(doc: pymupdf.Document, find: str, pages: list[int] | None = None) -> list[tuple[int, pymupdf.Rect]]:
    hits = []
    for pno in pages if pages is not None else range(doc.page_count):
        for r in doc[pno].search_for(find):
            hits.append((pno, r))
    return hits
