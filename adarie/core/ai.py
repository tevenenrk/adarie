"""Funkcje AI (Gemini): tłumaczenie, poprawianie stron poleceniem, pytania do dokumentu."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np
import pymupdf

from . import ocr, text_edit
from .gemini import GeminiClient, GeminiError, Image
from .images import render_page

ProgressCb = Callable[[int, int], None] | None

# nazwa wyświetlana -> nazwa dla modelu
LANGUAGES = {
    "polski": "Polish", "niemiecki": "German", "angielski": "English", "ukraiński": "Ukrainian",
    "rosyjski": "Russian", "francuski": "French", "hiszpański": "Spanish", "włoski": "Italian",
    "czeski": "Czech", "niderlandzki": "Dutch", "litewski": "Lithuanian", "słowacki": "Slovak",
}

PRIVACY_NOTE = ("Uwaga: treść wybranych stron (obraz i tekst) zostanie wysłana do Google Gemini. "
                "Nie wysyłaj dokumentów, których nie możesz udostępnić.")


# ------------------------------------------------------------------ dane stron

def page_image(page: pymupdf.Page, dpi: int = 150) -> Image:
    return Image.from_pil(render_page(page, dpi=dpi), max_side=2000)


def page_payload(page: pymupdf.Page, dpi: int = 150, with_image: bool = True) -> tuple[list[Image], str]:
    text = page.get_text("text", sort=True).strip()
    images = [page_image(page, dpi)] if with_image or not text else []
    return images, text


# ------------------------------------------------------------------ tłumaczenie

TRANSLATE_SYSTEM = (
    "You are a professional document translator. You translate faithfully and completely, "
    "keep numbers, names, dates, amounts and codes unchanged, and preserve the document structure.")

ALLOWED_TAGS = "h1, h2, h3, p, ul, ol, li, table, thead, tbody, tr, th, td, b, i, u, br"


def translate_page(client: GeminiClient, page: pymupdf.Page, target: str, with_image: bool = True,
                   dpi: int = 150) -> str:
    """Tłumaczy stronę; zwraca fragment HTML (gotowy do złożenia w PDF)."""
    images, text = page_payload(page, dpi, with_image)
    if not images and not text:
        return ""
    prompt = (f"Translate the full content of this document page into {LANGUAGES.get(target, target)}.\n"
              f"Return ONLY an HTML body fragment using these tags: {ALLOWED_TAGS}. Reproduce headings, "
              "paragraphs, lists and tables. No markdown, no code fences, no explanations. "
              "If the page contains no text, return an empty string.")
    if text:
        prompt += f"\n\nText layer extracted from the page (may be incomplete or in wrong order):\n{text}"
    return clean_html(client.generate(prompt, images=images, system=TRANSLATE_SYSTEM, temperature=0.1))


def translate_pages(client: GeminiClient, src: pymupdf.Document, pages: Sequence[int], target: str,
                    with_image: bool = True, progress: ProgressCb = None) -> list[str]:
    out = []
    for n, i in enumerate(pages):
        out.append(translate_page(client, src[i], target, with_image))
        if progress:
            progress(n + 1, len(pages))
    return out


def translate_text(client: GeminiClient, text: str, target: str) -> str:
    prompt = (f"Translate the following text into {LANGUAGES.get(target, target)}. Keep line breaks and "
              f"formatting. Return only the translation.\n\n{text}")
    return client.generate(prompt, system=TRANSLATE_SYSTEM, temperature=0.1).strip()


def clean_html(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^```(?:html)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    m = re.search(r"<body[^>]*>(.*)</body>", t, re.S | re.I)
    if m:
        t = m.group(1)
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", t, flags=re.S | re.I)
    if t and "<" not in t:  # zwykły tekst -> akapity
        t = "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>" for p in re.split(r"\n\s*\n", t))
    return t.strip()


def html_to_text(fragment: str) -> str:
    t = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    t = re.sub(r"</(p|h\d|table|ul|ol)>", "\n\n", t, flags=re.I)
    t = re.sub(r"</(li|tr)>", "\n", t, flags=re.I)
    t = re.sub(r"<li[^>]*>", "• ", t, flags=re.I)
    t = re.sub(r"</t[dh]>", "\t", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


PDF_CSS = """
body { font-family: sans-serif; font-size: 10.5pt; line-height: 1.35; }
h1 { font-size: 16pt; } h2 { font-size: 13.5pt; } h3 { font-size: 12pt; }
table { border-collapse: collapse; width: 100%; }
td, th { border: 0.6px solid #888; padding: 2px 4px; font-size: 9.5pt; }
th { background: #eeeeee; }
"""


def html_pages_to_pdf(fragments: Sequence[str], out_path: str, page_size: str = "a4",
                      margin_pt: float = 50) -> str:
    """Składa PDF z fragmentów HTML; każdy fragment zaczyna się na nowej stronie."""
    writer = pymupdf.DocumentWriter(out_path)
    mediabox = pymupdf.paper_rect(page_size)
    where = mediabox + (margin_pt, margin_pt, -margin_pt, -margin_pt)
    any_page = False
    for frag in fragments:
        story = pymupdf.Story(html=frag or "<p></p>", user_css=PDF_CSS)
        more = 1
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
            any_page = True
    if not any_page:
        writer.begin_page(mediabox)
        writer.end_page()
    writer.close()
    return out_path


# ------------------------------------------------------------------ poprawianie strony

EDIT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "edits": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"id": {"type": "INTEGER"}, "new_text": {"type": "STRING"}},
                "required": ["id", "new_text"],
            },
        },
        "comment": {"type": "STRING"},
    },
    "required": ["edits", "comment"],
}

EDIT_SYSTEM = (
    "You edit the text of an existing PDF page. You get the page image and its numbered text lines. "
    "Apply the user's instruction by changing the text of existing lines only. Rules: change only the "
    "lines that must change; keep every changed line about the same length so it fits the same place; "
    "do not merge, split or add lines; to remove a line's text return an empty new_text; keep the "
    "document language unless the instruction says otherwise. In 'comment' explain briefly, in Polish, "
    "what you changed or why the instruction could not be applied.")


@dataclass
class PageLines:
    lines: list[text_edit.TextLine]
    scanned: bool  # linie z OCR (strona-obraz)


@dataclass
class ProposedEdit:
    line_id: int
    old: str
    new: str


def page_lines(page: pymupdf.Page, ocr_lang: str = "pol", dpi: int = 300) -> PageLines:
    """Linie tekstu strony; dla skanów – z OCR."""
    lines = [l for l in text_edit.get_lines(page) if l.horizontal]
    if lines or not ocr.available_languages():
        return PageLines(lines, False)
    tp = ocr.ocr_textpage(page, ocr_lang, dpi)
    return PageLines([l for l in text_edit.get_lines(page, textpage=tp) if l.horizontal], True)


def propose_edits(client: GeminiClient, page: pymupdf.Page, pl: PageLines, instruction: str) -> tuple[
        list[ProposedEdit], str]:
    if not pl.lines:
        raise GeminiError("Na tej stronie nie znaleziono tekstu do zmiany.")
    numbered = "\n".join(f"{i}: {l.text.strip()}" for i, l in enumerate(pl.lines))
    prompt = f"Instruction: {instruction}\n\nNumbered lines of the page:\n{numbered}"
    data = client.generate_json(prompt, EDIT_SCHEMA, images=[page_image(page)], system=EDIT_SYSTEM,
                                temperature=0.1)
    edits = []
    for e in data.get("edits", []) if isinstance(data, dict) else []:
        try:
            i = int(e["id"])
            new = str(e.get("new_text", ""))
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= i < len(pl.lines) and new.strip() != pl.lines[i].text.strip():
            edits.append(ProposedEdit(i, pl.lines[i].text.strip(), new))
    comment = str(data.get("comment", "")) if isinstance(data, dict) else ""
    return edits, comment


def _background_color(page: pymupdf.Page, rect: pymupdf.Rect) -> tuple[float, float, float]:
    """Kolor tła wokół linii (mediana pikseli z obrzeża prostokąta)."""
    r = (rect + (-3, -3, 3, 3)) & page.rect
    try:
        pix = page.get_pixmap(dpi=72, clip=r, colorspace=pymupdf.csRGB, alpha=False)
        arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
        border = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])
        med = np.median(border, axis=0) / 255.0
        return float(med[0]), float(med[1]), float(med[2])
    except Exception:  # noqa: BLE001
        return 1.0, 1.0, 1.0


def apply_edits(page: pymupdf.Page, pl: PageLines, edits: Sequence[ProposedEdit]) -> int:
    """Wprowadza zmiany na stronę. Zwraca liczbę zmienionych linii."""
    count = 0
    if not pl.scanned:
        for e in edits:
            text_edit.replace_line(page, pl.lines[e.line_id], e.new, fit_width=True)
            count += 1
        return count
    # skan: zamalowanie kolorem tła i wpisanie nowego tekstu
    jobs = []
    for e in edits:
        line = pl.lines[e.line_id]
        jobs.append((line, e.new, _background_color(page, line.bbox)))
    for line, new, bg in jobs:
        text_edit.whiteout(page, line.bbox + (-1, -1, 1, 1), color=bg)
        if new.strip():
            style = text_edit.TextStyle(size=max(4.0, line.style.size), color=(0.08, 0.08, 0.08),
                                        font=line.style.font)
            text_edit.write_text(page, line.origin, new, style, max_width=max(line.bbox.width, 20) * 1.05)
        count += 1
    return count


# ------------------------------------------------------------------ pytania do dokumentu

PRESETS = {
    "Streszczenie": "Streść ten dokument po polsku w kilku punktach: czego dotyczy, najważniejsze ustalenia, "
                    "kwoty, terminy i to, co trzeba zrobić.",
    "Wyciągnij dane do tabeli (CSV)": "Wyciągnij najważniejsze dane z dokumentu (np. dla faktury: numer, daty, "
                                      "sprzedawca, nabywca, NIP, pozycje z ilością i cenami, netto, VAT, brutto, "
                                      "termin i forma płatności). Zwróć WYŁĄCZNIE CSV z separatorem średnikiem "
                                      "i nagłówkiem w pierwszym wierszu, bez komentarzy i bez ```.",
    "Przepisz tekst (OCR przez AI)": "Przepisz dokładnie cały tekst widoczny na stronach (również pismo ręczne), "
                                     "zachowując podział na akapity i kolejność czytania. Nie tłumacz i nie "
                                     "poprawiaj. Między stronami wstaw linię '----- strona N -----'.",
    "Popraw błędy w tekście": "Wypisz cały tekst dokumentu z poprawionymi błędami ortograficznymi, "
                              "interpunkcyjnymi i błędami rozpoznawania (OCR). Nie zmieniaj sensu.",
    "Własne pytanie": "",
}


def ask_document(client: GeminiClient, doc: pymupdf.Document, pages: Sequence[int], question: str,
                 with_images: bool = True, progress: ProgressCb = None) -> str:
    if not question.strip():
        raise GeminiError("Wpisz pytanie lub polecenie.")
    images: list[Image] = []
    texts = []
    for n, i in enumerate(pages):
        imgs, text = page_payload(doc[i], 120, with_images)
        images += imgs
        texts.append(f"--- strona {i + 1} ---\n{text}" if text else f"--- strona {i + 1} --- (brak warstwy tekstu)")
        if progress:
            progress(n + 1, len(pages) + 1)
    prompt = (f"{question}\n\nDokument ma {len(pages)} stron(y). Obrazy stron są dołączone w kolejności. "
              f"Warstwa tekstowa (może być niepełna):\n" + "\n".join(texts))
    answer = client.generate(prompt, images=images,
                             system="Odpowiadasz rzeczowo i precyzyjnie na podstawie dokumentu. Domyślnie po polsku.")
    if progress:
        progress(len(pages) + 1, len(pages) + 1)
    return answer.strip()
