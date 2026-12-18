"""Operacje na stronach: rozdzielanie, łączenie, obracanie, usuwanie, zmiana kolejności."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import pymupdf

ProgressCb = Callable[[int, int], None] | None

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif", ".jxr", ".pnm"}
PDF_EXTENSIONS = {".pdf"}
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | PDF_EXTENSIONS | {".xps", ".epub", ".cbz", ".svg"}


def is_image(path: str | os.PathLike) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def open_as_pdf(path: str | os.PathLike) -> pymupdf.Document:
    """Otwiera PDF albo obraz/inny dokument i zawsze zwraca dokument PDF."""
    doc = pymupdf.open(str(path))
    if doc.is_pdf:
        return doc
    try:
        pdf_bytes = doc.convert_to_pdf()
    finally:
        doc.close()
    return pymupdf.open("pdf", pdf_bytes)


@dataclass
class PageRef:
    """Wskazanie na pojedynczą stronę w pliku źródłowym (model organizera stron)."""

    source: str
    index: int
    rotation: int = 0  # dodatkowy obrót w stopniach (wielokrotność 90)

    def label(self) -> str:
        return f"{Path(self.source).name} – str. {self.index + 1}"


class SourceCache:
    """Trzyma otwarte dokumenty źródłowe, żeby nie otwierać ich wielokrotnie."""

    def __init__(self) -> None:
        self._docs: dict[str, pymupdf.Document] = {}

    def get(self, path: str) -> pymupdf.Document:
        key = os.path.abspath(path)
        doc = self._docs.get(key)
        if doc is None or doc.is_closed:
            doc = open_as_pdf(key)
            self._docs[key] = doc
        return doc

    def close(self) -> None:
        for doc in self._docs.values():
            if not doc.is_closed:
                doc.close()
        self._docs.clear()

    def __enter__(self) -> "SourceCache":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def page_refs_for(path: str, cache: SourceCache | None = None) -> list[PageRef]:
    own = cache is None
    cache = cache or SourceCache()
    try:
        doc = cache.get(path)
        return [PageRef(os.path.abspath(path), i) for i in range(doc.page_count)]
    finally:
        if own:
            cache.close()


def build_pdf(pages: Sequence[PageRef], out_path: str, progress: ProgressCb = None,
              cache: SourceCache | None = None) -> str:
    """Składa nowy PDF z listy stron (łączenie, wyciąganie, zmiana kolejności)."""
    if not pages:
        raise ValueError("Brak stron do zapisania.")
    own = cache is None
    cache = cache or SourceCache()
    out = pymupdf.open()
    try:
        for n, ref in enumerate(pages):
            src = cache.get(ref.source)
            out.insert_pdf(src, from_page=ref.index, to_page=ref.index)
            if ref.rotation % 360:
                page = out[-1]
                page.set_rotation((page.rotation + ref.rotation) % 360)
            if progress:
                progress(n + 1, len(pages))
        _save(out, out_path)
    finally:
        out.close()
        if own:
            cache.close()
    return out_path


def merge_files(paths: Iterable[str], out_path: str, progress: ProgressCb = None) -> str:
    """Łączy całe pliki (PDF i obrazy) w jeden PDF."""
    with SourceCache() as cache:
        refs: list[PageRef] = []
        for p in paths:
            refs.extend(page_refs_for(p, cache))
        return build_pdf(refs, out_path, progress, cache)


def parse_ranges(text: str, page_count: int) -> list[list[int]]:
    """Zamienia np. "1-3, 5, 8-" na listę grup indeksów (od zera).

    Każda grupa oddzielona przecinkiem lub średnikiem to osobny plik wynikowy.
    Obsługuje: "n", "a-b", "a-" (do końca), "-b" (od początku), "b-a" (odwrotnie).
    """
    groups: list[list[int]] = []
    for raw in re.split(r"[;,]", text):
        part = raw.strip().replace(" ", "")
        if not part:
            continue
        m = re.fullmatch(r"(\d*)-(\d*)", part)
        if m:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else page_count
        elif part.isdigit():
            a = b = int(part)
        else:
            raise ValueError(f"Niepoprawny zakres: '{raw.strip()}'")
        for v in (a, b):
            if not 1 <= v <= page_count:
                raise ValueError(f"Strona {v} poza zakresem 1–{page_count}")
        step = 1 if b >= a else -1
        groups.append([i - 1 for i in range(a, b + step, step)])
    if not groups:
        raise ValueError("Nie podano żadnego zakresu stron.")
    return groups


def split_every_page(src_path: str, out_dir: str, prefix: str | None = None,
                     progress: ProgressCb = None) -> list[str]:
    """Rozbija dokument na pojedyncze strony (osobny plik na każdą stronę)."""
    with SourceCache() as cache:
        doc = cache.get(src_path)
        groups = [[i] for i in range(doc.page_count)]
        return _split_groups(src_path, groups, out_dir, prefix, progress, cache)


def split_by_ranges(src_path: str, ranges: str, out_dir: str, prefix: str | None = None,
                    progress: ProgressCb = None) -> list[str]:
    with SourceCache() as cache:
        doc = cache.get(src_path)
        groups = parse_ranges(ranges, doc.page_count)
        return _split_groups(src_path, groups, out_dir, prefix, progress, cache)


def split_every_n(src_path: str, n: int, out_dir: str, prefix: str | None = None,
                  progress: ProgressCb = None) -> list[str]:
    if n < 1:
        raise ValueError("Liczba stron w części musi być ≥ 1")
    with SourceCache() as cache:
        doc = cache.get(src_path)
        idx = list(range(doc.page_count))
        groups = [idx[i:i + n] for i in range(0, len(idx), n)]
        return _split_groups(src_path, groups, out_dir, prefix, progress, cache)


def _split_groups(src_path: str, groups: list[list[int]], out_dir: str, prefix: str | None,
                  progress: ProgressCb, cache: SourceCache) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    prefix = prefix or Path(src_path).stem
    digits = max(2, len(str(max(max(g) for g in groups) + 1)))
    outputs = []
    for n, group in enumerate(groups):
        first, last = group[0] + 1, group[-1] + 1
        suffix = f"{first:0{digits}d}" if len(group) == 1 else f"{first:0{digits}d}-{last:0{digits}d}"
        out = os.path.join(out_dir, f"{prefix}_str{suffix}.pdf")
        refs = [PageRef(os.path.abspath(src_path), i) for i in group]
        build_pdf(refs, out, cache=cache)
        outputs.append(out)
        if progress:
            progress(n + 1, len(groups))
    return outputs


def _save(doc: pymupdf.Document, out_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    doc.save(out_path, garbage=3, deflate=True)


def save_document(doc: pymupdf.Document, out_path: str) -> pymupdf.Document:
    """Zapisuje dokument. Przy nadpisywaniu pliku źródłowego zapisuje przez plik
    tymczasowy i zwraca ponownie otwarty dokument (stary obiekt jest zamykany)."""
    same = bool(doc.name) and os.path.abspath(doc.name) == os.path.abspath(out_path)
    if not same:
        _save(doc, out_path)
        return doc
    tmp = out_path + ".adarie-tmp"
    doc.save(tmp, garbage=3, deflate=True)
    doc.close()
    os.replace(tmp, out_path)
    return pymupdf.open(out_path)
