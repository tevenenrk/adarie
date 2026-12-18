"""Obrazy: eksport stron do plików graficznych, obrazy -> PDF, wyciąganie i
ponowna kompresja obrazów osadzonych w PDF."""

from __future__ import annotations

import io
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

import pymupdf
from PIL import Image, ImageOps

ProgressCb = Callable[[int, int], None] | None

# format -> (rozszerzenie, nazwa dla Pillow)
OUTPUT_FORMATS: dict[str, tuple[str, str]] = {
    "PNG": (".png", "PNG"),
    "JPG": (".jpg", "JPEG"),
    "WEBP": (".webp", "WEBP"),
    "TIFF": (".tif", "TIFF"),
    "BMP": (".bmp", "BMP"),
}

PAGE_SIZES_PT = {  # szerokość, wysokość w punktach (1/72 cala)
    "A4": (595.28, 841.89),
    "A5": (419.53, 595.28),
    "A3": (841.89, 1190.55),
    "Letter": (612.0, 792.0),
}


def pixmap_to_pil(pix: pymupdf.Pixmap) -> Image.Image:
    if pix.alpha:
        mode = "RGBA"
    elif pix.n == 1:
        mode = "L"
    else:
        mode = "RGB"
    if pix.colorspace and pix.colorspace.n == 4:  # CMYK
        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
        mode = "RGB"
    return Image.frombytes(mode, (pix.width, pix.height), pix.samples)


def save_pil(img: Image.Image, path: str, fmt: str, quality: int = 90, dpi: int | None = None) -> str:
    ext, pil_fmt = OUTPUT_FORMATS[fmt]
    params: dict = {}
    if pil_fmt in ("JPEG", "BMP") and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    if pil_fmt in ("JPEG", "WEBP"):
        params["quality"] = int(quality)
    if pil_fmt == "JPEG":
        params["optimize"] = True
    if pil_fmt == "TIFF":
        params["compression"] = "tiff_deflate"
    if dpi and pil_fmt in ("JPEG", "PNG", "TIFF"):
        params["dpi"] = (dpi, dpi)
    if not path.lower().endswith(ext) and not (fmt == "JPG" and path.lower().endswith(".jpeg")):
        path = os.path.splitext(path)[0] + ext
    img.save(path, pil_fmt, **params)
    return path


def render_page(page: pymupdf.Page, dpi: int = 150, gray: bool = False, alpha: bool = False) -> Image.Image:
    cs = pymupdf.csGRAY if gray else pymupdf.csRGB
    pix = page.get_pixmap(dpi=dpi, colorspace=cs, alpha=alpha)
    return pixmap_to_pil(pix)


def pages_to_images(src_path: str, out_dir: str, fmt: str = "PNG", dpi: int = 200,
                    quality: int = 90, gray: bool = False, pages: Sequence[int] | None = None,
                    progress: ProgressCb = None) -> list[str]:
    """Zapisuje strony PDF jako obrazy (PNG/JPG/WEBP/TIFF/BMP)."""
    os.makedirs(out_dir, exist_ok=True)
    outputs = []
    with pymupdf.open(src_path) as doc:
        idx = list(pages) if pages is not None else list(range(doc.page_count))
        digits = max(2, len(str(doc.page_count)))
        stem = Path(src_path).stem
        for n, i in enumerate(idx):
            img = render_page(doc[i], dpi=dpi, gray=gray)
            out = os.path.join(out_dir, f"{stem}_str{i + 1:0{digits}d}")
            outputs.append(save_pil(img, out, fmt, quality, dpi))
            if progress:
                progress(n + 1, len(idx))
    return outputs


def pages_to_multipage_tiff(src_path: str, out_path: str, dpi: int = 200, gray: bool = False,
                            progress: ProgressCb = None) -> str:
    frames = []
    with pymupdf.open(src_path) as doc:
        for i, page in enumerate(doc):
            frames.append(render_page(page, dpi=dpi, gray=gray))
            if progress:
                progress(i + 1, doc.page_count)
    if not frames:
        raise ValueError("Dokument nie ma stron.")
    frames[0].save(out_path, "TIFF", save_all=True, append_images=frames[1:],
                   compression="tiff_deflate", dpi=(dpi, dpi))
    return out_path


def load_image(path: str) -> Image.Image:
    """Wczytuje obraz z uwzględnieniem orientacji EXIF (zdjęcia z telefonu)."""
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        im.load()
        return im.copy()


def images_to_pdf(image_paths: Sequence[str], out_path: str, page_size: str = "fit",
                  margin_mm: float = 0.0, jpeg_quality: int = 85, max_dpi: int | None = 300,
                  progress: ProgressCb = None) -> str:
    """Tworzy PDF z obrazów; page_size: 'fit' (strona = obraz) albo A4/A5/A3/Letter."""
    images = []
    for p in image_paths:
        images.append(load_image(p))
    return pil_images_to_pdf(images, out_path, page_size, margin_mm, jpeg_quality, max_dpi, progress)


def pil_images_to_pdf(images: Sequence[Image.Image], out_path: str, page_size: str = "fit",
                      margin_mm: float = 0.0, jpeg_quality: int = 85, max_dpi: int | None = 300,
                      progress: ProgressCb = None, assumed_dpi: int = 200) -> str:
    if not images:
        raise ValueError("Brak obrazów.")
    doc = pymupdf.open()
    margin = margin_mm / 25.4 * 72
    for n, img in enumerate(images):
        if page_size == "fit":
            w_pt = img.width / assumed_dpi * 72
            h_pt = img.height / assumed_dpi * 72
            page = doc.new_page(width=w_pt + 2 * margin, height=h_pt + 2 * margin)
        else:
            pw, ph = PAGE_SIZES_PT[page_size]
            if img.width > img.height:  # poziomy obraz -> pozioma strona
                pw, ph = ph, pw
            page = doc.new_page(width=pw, height=ph)
        area = page.rect + (margin, margin, -margin, -margin)
        data = _encode_for_pdf(img, area, jpeg_quality, max_dpi)
        page.insert_image(area, stream=data, keep_proportion=True)
        if progress:
            progress(n + 1, len(images))
    doc.save(out_path, garbage=3, deflate=True)
    doc.close()
    return out_path


def _encode_for_pdf(img: Image.Image, area: pymupdf.Rect, quality: int, max_dpi: int | None) -> bytes:
    if max_dpi:
        scale = min(area.width / img.width, area.height / img.height)  # pt na piksel
        dpi = 72 / scale
        if dpi > max_dpi:
            f = max_dpi / dpi
            img = img.resize((max(1, round(img.width * f)), max(1, round(img.height * f))), Image.LANCZOS)
    buf = io.BytesIO()
    if img.mode == "1" or (img.mode == "L" and _is_bitonal(img)):
        img.convert("1").save(buf, "PNG", optimize=True)  # czarno-białe: bezstratnie i mało
    elif img.mode in ("RGBA", "LA", "P"):
        img.convert("RGBA").save(buf, "PNG", optimize=True)
    else:
        img.convert("L" if img.mode == "L" else "RGB").save(buf, "JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def _is_bitonal(img: Image.Image) -> bool:
    colors = img.getcolors(maxcolors=2)
    return colors is not None


# --------------------------------------------------------------------------- osadzone obrazy

@dataclass
class EmbeddedImage:
    xref: int
    page: int
    width: int
    height: int
    ext: str
    size_bytes: int
    colorspace: str


def list_images(src_path: str) -> list[EmbeddedImage]:
    result = []
    seen = set()
    with pymupdf.open(src_path) as doc:
        for pno in range(doc.page_count):
            for info in doc.get_page_images(pno, full=True):
                xref = info[0]
                if xref in seen:
                    continue
                seen.add(xref)
                try:
                    length = len(doc.xref_stream_raw(xref) or b"")
                except Exception:
                    length = 0
                result.append(EmbeddedImage(xref, pno, info[2], info[3],
                                            _filter_to_ext(info[8] if len(info) > 8 else ""),
                                            length, info[5]))
    return result


def _filter_to_ext(flt: str) -> str:
    return {"DCTDecode": "jpg", "JPXDecode": "jp2", "CCITTFaxDecode": "tiff",
            "JBIG2Decode": "jb2", "FlateDecode": "png"}.get(flt, "png")


def extract_images(src_path: str, out_dir: str, fmt: str | None = None, quality: int = 90,
                   min_size: int = 16, progress: ProgressCb = None) -> list[str]:
    """Wyciąga obrazy osadzone w PDF. fmt=None zachowuje oryginalny format."""
    os.makedirs(out_dir, exist_ok=True)
    outputs = []
    stem = Path(src_path).stem
    with pymupdf.open(src_path) as doc:
        xrefs: list[tuple[int, int, int]] = []
        seen = set()
        for pno in range(doc.page_count):
            for info in doc.get_page_images(pno, full=True):
                if info[0] not in seen:
                    seen.add(info[0])
                    xrefs.append((pno, info[0], info[1]))
        for n, (pno, xref, smask) in enumerate(xrefs):
            pix = pymupdf.Pixmap(doc, xref)
            if pix.width < min_size or pix.height < min_size:
                continue
            base = os.path.join(out_dir, f"{stem}_str{pno + 1}_obraz{n + 1}")
            if fmt is None:
                raw = doc.extract_image(xref)
                path = f"{base}.{raw['ext']}"
                with open(path, "wb") as f:
                    f.write(raw["image"])
                outputs.append(path)
            else:
                if pix.colorspace and pix.colorspace.n not in (1, 3):
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                if smask:
                    try:
                        mask = pymupdf.Pixmap(doc, smask)
                        pix = pymupdf.Pixmap(pix, mask)
                    except Exception:
                        pass
                outputs.append(save_pil(pixmap_to_pil(pix), base, fmt, quality))
            if progress:
                progress(n + 1, len(xrefs))
    return outputs


@dataclass
class CompressResult:
    out_path: str
    size_before: int
    size_after: int

    @property
    def ratio(self) -> float:
        return self.size_after / self.size_before if self.size_before else 1.0


def recompress_images(src_path: str, out_path: str, quality: int = 75, target_dpi: int = 150,
                      to_gray: bool = False, progress: ProgressCb = None) -> CompressResult:
    """Przekodowuje obrazy w PDF do JPEG z zadaną jakością; obrazy o rozdzielczości
    wyższej niż target_dpi są zmniejszane (target_dpi=0 – bez zmiany rozdzielczości).
    Obraz jest podmieniany tylko wtedy, gdy wynik jest mniejszy od oryginału."""
    before = os.path.getsize(src_path)
    with pymupdf.open(src_path) as doc:
        usage: dict[int, tuple[int, float, int]] = {}  # xref -> (strona, max szerokość w pt, smask)
        for pno in range(doc.page_count):
            page = doc[pno]
            for info in page.get_images(full=True):
                xref, smask = info[0], info[1]
                try:
                    rects = page.get_image_rects(xref)
                except Exception:
                    rects = []
                width_pt = max((r.width for r in rects), default=0.0)
                prev = usage.get(xref)
                if prev is None or width_pt > prev[1]:
                    usage[xref] = (pno, width_pt, smask)
        items = list(usage.items())
        for n, (xref, (pno, width_pt, smask)) in enumerate(items):
            if progress:
                progress(n + 1, len(items))
            if smask:
                continue  # obrazy z przezroczystością zostawiamy bez zmian
            try:
                pix = pymupdf.Pixmap(doc, xref)
            except Exception:
                continue
            if pix.width < 16 or pix.height < 16 or not pix.colorspace:
                continue
            raw_len = len(doc.xref_stream_raw(xref) or b"")
            if pix.colorspace.n not in (1, 3) or pix.alpha:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                if pix.alpha:
                    pix = pymupdf.Pixmap(pix, 0)
            img = pixmap_to_pil(pix)
            if to_gray and img.mode != "L":
                img = img.convert("L")
            if target_dpi and width_pt > 0:
                dpi = img.width / (width_pt / 72.0)
                if dpi > target_dpi * 1.05:
                    f = target_dpi / dpi
                    img = img.resize((max(1, round(img.width * f)), max(1, round(img.height * f))),
                                     Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=int(quality), optimize=True)
            data = buf.getvalue()
            if len(data) < raw_len:
                doc[pno].replace_image(xref, stream=data)
        doc.save(out_path, garbage=4, deflate=True, clean=True)
    after = os.path.getsize(out_path)
    return CompressResult(out_path, before, after)
